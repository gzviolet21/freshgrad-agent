"""Live-verified Indonesian university career center fetchers (CDC UNS)."""

from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx

from app.ai.classifier import extract_skills_from_text
from app.ai.id_extract import extract_deadline, extract_hr_email, extract_salary_text
from app.ingestion.ats import _strip_html
from app.ingestion.id_portals import _is_white_collar_fresh_grad
from app.models import Job

logger = logging.getLogger(__name__)

CDC_UNS_LIST_URL = "https://cdc.uns.ac.id/lowongan/site/index"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,*/*",
}

_UNS_LINK_RE = re.compile(r'href="(https://cdc\.uns\.ac\.id/lowongan/site/(\d+)/[^"#?]+)"')
_UNS_H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.S | re.I)
_UNS_COMP_RE = re.compile(r'<a[^>]+href="https?://cdc\.uns\.ac\.id/lowongan/perusahaan/[^"]*"[^>]*>(.*?)</a>', re.S | re.I)
_UNS_LOC_RE = re.compile(r"fa-map-marker-alt[^>]*></i>\s*([^<\n]+)", re.S | re.I)
_UNS_POSTED_RE = re.compile(r"Diposting\s+(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", re.I)

_ID_MONTHS_SHORT: dict[str, int] = {
    "jan": 1, "januari": 1, "feb": 2, "februari": 2, "mar": 3, "maret": 3,
    "apr": 4, "april": 4, "mei": 5, "may": 5, "jun": 6, "juni": 6,
    "jul": 7, "juli": 7, "agu": 8, "agt": 8, "agustus": 8, "aug": 8,
    "sep": 9, "sept": 9, "september": 9, "okt": 10, "oktober": 10, "oct": 10,
    "nov": 11, "november": 11, "des": 12, "desember": 12, "dec": 12,
}
_WIB = timezone(timedelta(hours=7))


def extract_cdc_uns_links(html_text: str) -> list[str]:
    """Extract unique ``https://cdc.uns.ac.id/lowongan/site/{id}/{slug}`` links."""
    seen: set[str] = set()
    links: list[str] = []
    for url, _ in _UNS_LINK_RE.findall(html_text or ""):
        if url not in seen:
            seen.add(url)
            links.append(url)
    return links


def _parse_uns_posted(text: str) -> Optional[datetime]:
    m = _UNS_POSTED_RE.search(text or "")
    if not m:
        return None
    day, mon_raw, year = int(m.group(1)), m.group(2).lower(), int(m.group(3))
    month = _ID_MONTHS_SHORT.get(mon_raw)
    if month is None:
        return None
    try:
        return datetime(year, month, day, tzinfo=_WIB).astimezone(timezone.utc)
    except ValueError:
        return None


def parse_cdc_uns_detail(
    html_text: str,
    url: str,
    *,
    max_age_days: int = 45,
    now: Optional[datetime] = None,
) -> Optional[Job]:
    """Parse one CDC UNS vacancy detail page into a fresh-grad Job, or None if closed/out-of-scope."""
    if not html_text or "Lowongan Buka" not in html_text:
        return None

    m_id = _UNS_LINK_RE.search(f'href="{url}"')
    ext_id = m_id.group(2) if m_id else url.rstrip("/").rsplit("/", 1)[-1]

    m_title = _UNS_H1_RE.search(html_text)
    title = html.unescape(_strip_html(m_title.group(1))).strip() if m_title else ""
    if not title:
        return None

    m_comp = _UNS_COMP_RE.search(html_text)
    company = html.unescape(_strip_html(m_comp.group(1))).strip() if m_comp else "Employer"

    m_loc = _UNS_LOC_RE.search(html_text)
    location = html.unescape(_strip_html(m_loc.group(1))).strip() if m_loc else "Surakarta, Indonesia"
    if "indonesia" not in location.lower():
        location = f"{location}, Indonesia"

    ref = now or datetime.now(timezone.utc)
    posted_at = _parse_uns_posted(html_text)
    if posted_at is not None and max_age_days > 0 and (ref - posted_at) > timedelta(days=max_age_days):
        return None

    # Extract description starting at Deskripsi Lowongan if present
    cleaned_body = re.sub(r"<script[^>]*>.*?</script>|<style[^>]*>.*?</style>", " ", html_text, flags=re.S | re.I)
    plain = html.unescape(_strip_html(cleaned_body))
    idx = plain.find("Deskripsi Lowongan")
    if idx != -1:
        plain = plain[idx:]
    end_idx = plain.find("Lowongan Terkait")
    if end_idx != -1:
        plain = plain[:end_idx]
    description = re.sub(r"\s+", " ", plain).strip()

    if not _is_white_collar_fresh_grad(title, description):
        return None

    deadline_at = extract_deadline(description, now=posted_at or ref)
    if deadline_at is not None and deadline_at < ref:
        return None

    return Job(
        external_id=ext_id,
        source="cdc_uns:id",
        title=title,
        company=company,
        location=location,
        country="Indonesia",
        is_remote="remote" in f"{title} {description[:1000]}".lower(),
        min_yoe=0,
        max_yoe=2,
        salary_text=extract_salary_text(description),
        posted_at=posted_at,
        deadline_at=deadline_at,
        recruiter_contact=extract_hr_email(description),
        apply_url=url,
        description_text=(description or f"{title} at {company} ({location}).")[:6000],
        skills_required=extract_skills_from_text(f"{title} {description}")[:12],
    )


async def fetch_cdc_uns_jobs(
    *,
    max_pages: int = 3,
    max_details: int = 30,
    timeout: float = 12.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch open fresh-grad white-collar vacancies from CDC Universitas Sebelas Maret (Solo & nationwide)."""
    sem = asyncio.Semaphore(6)
    now = datetime.now(timezone.utc)

    async def _get(client: httpx.AsyncClient, url: str) -> str:
        async with sem:
            try:
                r = await client.get(url)
                return r.text if r.status_code == 200 else ""
            except Exception:
                return ""

    jobs: list[Job] = []
    try:
        async with httpx.AsyncClient(
            timeout=timeout, headers=_HEADERS, follow_redirects=True, transport=transport
        ) as client:
            list_urls = [f"{CDC_UNS_LIST_URL}?sl=TANGGAL_BUKA&page={p}" for p in range(1, max_pages + 1)]
            pages = await asyncio.gather(*(_get(client, u) for u in list_urls))
            seen: set[str] = set()
            links: list[str] = []
            for p_html in pages:
                for url in extract_cdc_uns_links(p_html):
                    if url not in seen:
                        seen.add(url)
                        links.append(url)
            detail_htmls = await asyncio.gather(*(_get(client, u) for u in links[:max_details]))
            for url, d_html in zip(links[:max_details], detail_htmls):
                job = parse_cdc_uns_detail(d_html, url, now=now)
                if job:
                    jobs.append(job)
    except Exception as exc:
        logger.warning("CDC UNS fetch failed: %s", exc)
    logger.info("CDC UNS: %d fresh-grad candidate roles fetched", len(jobs))
    return jobs


__all__ = ["extract_cdc_uns_links", "fetch_cdc_uns_jobs", "parse_cdc_uns_detail"]
