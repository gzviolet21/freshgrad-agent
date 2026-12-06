"""Quota-free Indonesian regional & national job portals (Jabodetabek + Solo/Jogja + Nationwide).

All four portals were live-verified HTTP 200 with zero Cloudflare WAF:
  1. Loker.id       — city pages (`/lokasi-pekerjaan/{city}`) + Schema.org `JobPosting` JSON-LD
  2. Lokerjogja.id  — `/lowongan/` listings + Schema.org `JobPosting` JSON-LD (DIY & Soloraya)
  3. Disnakerja.com — WP REST JSON API (`/wp-json/wp/v2/posts`) — corporate/FMCG/manufacturing/BUMN
  4. LokerBUMN.com  — WP REST JSON API (`/wp-json/wp/v2/posts`) — BUMN, banking & energy recruitments
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

import httpx

from app.ai.classifier import extract_skills_from_text
from app.ai.id_extract import extract_deadline, extract_salary_text, format_salary_range
from app.ingestion.ats import _strip_html
from app.ingestion.source_utils import (
    is_indonesia_location,
    parse_iso_datetime,
    passes_fresh_grad_prefilter,
    title_is_excluded,
)
from app.models import Job

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html, */*",
}

LOKER_ID_BASE = "https://www.loker.id"
LOKERJOGJA_BASE = "https://www.lokerjogja.id"
DISNAKERJA_WP_URL = "https://www.disnakerja.com/wp-json/wp/v2/posts"
LOKERBUMN_WP_URL = "https://www.lokerbumn.com/wp-json/wp/v2/posts"
BURSAKERJA_WP_URL = "https://bursakerjadepnaker.com/wp-json/wp/v2/posts"

DEFAULT_LOKER_ID_CITIES: tuple[str, ...] = (
    "jakarta",
    "bekasi",
    "tangerang",
    "bogor",
    "depok",
    "yogyakarta",
    "surakarta",
    "semarang",
    "surabaya",
    "malang",
    "medan",
    "palembang",
    "batam",
    "denpasar",
    "makassar",
    "balikpapan",
)

# Manual / frontline / domestic roles that clutter regional Indonesian boards for D3/S1 fresh grads.
_MANUAL_TITLE_RE = re.compile(
    r"\b(operator|driver|sopir|supir|kurir|courier|satpam|security|cleaning|cleaner|"
    r"office\s*boy|ob|helper|waiter|waitress|pramusaji|pramuniaga|crew|barista|cook|baker|"
    r"juru\s*masak|koki|tukang|buruh|kuli|kenek|gudang|picker|packer|packing|loader|"
    r"spg|spb|sales\s*promotion|kasir|cashier|housekeeping|room\s*attendant|steward|"
    r"penjahit|jahit|asisten\s*rumah\s*tangga|\bart\b|baby\s*sitter|pengasuh|cuci\s*mobil|"
    r"mekanik\s*motor|montir|capster|terapis|therapist|penjaga\s*toko|jaga\s*toko)\b",
    re.IGNORECASE,
)
_NON_FULLTIME_RE = re.compile(r"\b(part[\s-]*time|intern|internship|magang|freelance|daily\s*worker|volunteer)\b", re.I)
_DEGREE_RE = re.compile(r"\b(d-?3|d-?4|diploma|s-?1|sarjana|bachelor'?s?|strata\s*1|fresh\s*grad)\b", re.I)
_SMA_ONLY_RE = re.compile(r"\b(sma|smk|slta|smp|sd)\b", re.I)
_LDJSON_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.S | re.I,
)
_NON_JOB_WP_RE = re.compile(
    r"\b(cara\s+membuat|tips\s+|panduan|medical\s+check\s+up|kartu\s+kuning|skck|contoh\s+cv)\b",
    re.I,
)
_KNOWN_ID_CITIES_RE = re.compile(
    r"\b(jakarta(?:\s+(?:selatan|pusat|barat|timur|utara))?|jabodetabek|bogor|depok|tangerang|bekasi|"
    r"cikarang|karawang|cilegon|serang|bandung|cimahi|cirebon|surabaya|sidoarjo|gresik|pasuruan|kediri|jember|"
    r"semarang|salatiga|kudus|purwokerto|tegal|"
    r"yogyakarta|jogja|sleman|bantul|surakarta|solo|sukoharjo|karanganyar|boyolali|klaten|"
    r"malang|medan|pekanbaru|padang|lampung|makassar|manado|balikpapan|samarinda|banjarmasin|pontianak|"
    r"palembang|batam|bali|denpasar|lombok|mataram)\b",
    re.I,
)


def _is_white_collar_fresh_grad(title: str, description: str, edu_text: str = "") -> bool:
    if not title or title_is_excluded(title):
        return False
    if _MANUAL_TITLE_RE.search(title):
        return False
    if _NON_FULLTIME_RE.search(title):
        return False
    # Reject SMA/SMK-only postings when no D3/S1/fresh-grad requirement is mentioned.
    combined_edu = f"{edu_text} {description[:1200]}"
    if _SMA_ONLY_RE.search(edu_text) and not _DEGREE_RE.search(combined_edu):
        return False
    return passes_fresh_grad_prefilter(title, description)


def extract_jobposting_jsonld(html_text: str) -> list[dict[str, Any]]:
    """Extract Schema.org JobPosting JSON-LD dicts (tolerating raw newlines inside strings)."""
    found: list[dict[str, Any]] = []
    for match in _LDJSON_RE.finditer(html_text or ""):
        raw = match.group(1).strip()
        if not raw:
            continue
        try:
            data = json.loads(raw, strict=False)
        except Exception:
            continue
        candidates: list[Any] = []
        if isinstance(data, list):
            candidates.extend(data)
        elif isinstance(data, dict):
            if isinstance(data.get("@graph"), list):
                candidates.extend(data["@graph"])
            else:
                candidates.append(data)
        for item in candidates:
            if not isinstance(item, dict):
                continue
            typ = item.get("@type")
            if typ == "JobPosting" or (isinstance(typ, list) and "JobPosting" in typ):
                found.append(item)
    return found


def _jsonld_location(item: dict[str, Any], fallback_location: str) -> str:
    loc = item.get("jobLocation")
    if isinstance(loc, list):
        loc = loc[0] if loc else {}
    addr = loc.get("address") if isinstance(loc, dict) else {}
    if isinstance(addr, str):
        return addr.strip() or fallback_location
    if isinstance(addr, dict):
        parts = [
            str(addr.get("addressLocality") or "").strip(),
            str(addr.get("addressRegion") or "").strip(),
        ]
        parts = [p for p in parts if p]
        if parts:
            loc_text = ", ".join(parts)
            return loc_text if "indonesia" in loc_text.lower() else f"{loc_text}, Indonesia"
    return fallback_location


def _jsonld_salary(item: dict[str, Any]) -> str:
    sal = item.get("baseSalary")
    if not isinstance(sal, dict):
        return ""
    val = sal.get("value")
    if isinstance(val, dict):
        lo = val.get("minValue")
        hi = val.get("maxValue")
        single = val.get("value")
        try:
            if lo and hi:
                return format_salary_range(int(float(lo)), int(float(hi)))
            if single:
                return format_salary_range(int(float(single)), int(float(single)))
        except (TypeError, ValueError):
            return ""
    return ""


def _jsonld_text_field(val: Any) -> str:
    if isinstance(val, str):
        return _strip_html(val)
    if isinstance(val, list):
        return " ".join(_jsonld_text_field(v) for v in val if v)
    if isinstance(val, dict):
        return " ".join(str(v) for v in val.values() if isinstance(v, str))
    return ""


def jobposting_jsonld_to_job(
    item: dict[str, Any],
    *,
    source: str,
    apply_url: str,
    fallback_location: str,
    max_age_days: int = 45,
    now: Optional[datetime] = None,
) -> Optional[Job]:
    """Normalize a Schema.org JobPosting JSON-LD object into a fresh-grad Job."""
    title = html.unescape(str(item.get("title") or "")).strip()
    if not title or not apply_url:
        return None

    emp_type = _jsonld_text_field(item.get("employmentType")).lower()
    if emp_type and any(w in emp_type for w in ("part", "intern", "temp", "volunteer", "freelance")):
        return None

    posted_at = parse_iso_datetime(item.get("datePosted"))
    ref = now or datetime.now(timezone.utc)
    if posted_at is not None and max_age_days > 0 and (ref - posted_at) > timedelta(days=max_age_days):
        return None

    deadline_at = parse_iso_datetime(item.get("validThrough"))
    if deadline_at is not None and deadline_at < ref:
        return None

    org = item.get("hiringOrganization")
    company = html.unescape(str(org.get("name") if isinstance(org, dict) else (org or ""))).strip() or "Employer"
    location = _jsonld_location(item, fallback_location)
    if not is_indonesia_location(location):
        return None

    edu_text = _jsonld_text_field(item.get("educationRequirements"))
    exp_text = _jsonld_text_field(item.get("experienceRequirements"))
    desc_parts = [
        _strip_html(str(item.get("description") or "")),
        _jsonld_text_field(item.get("responsibilities")),
        _jsonld_text_field(item.get("qualifications")),
        exp_text,
        edu_text,
    ]
    description = "\n".join(p for p in desc_parts if p).strip()
    if not _is_white_collar_fresh_grad(title, description, edu_text=edu_text):
        return None

    salary_text = _jsonld_salary(item) or extract_salary_text(description)
    if deadline_at is None:
        deadline_at = extract_deadline(description, now=posted_at or ref)

    ident = item.get("identifier")
    ext_id = ""
    if isinstance(ident, dict):
        ext_id = str(ident.get("value") or "").strip()
    elif ident:
        ext_id = str(ident).strip()
    if not ext_id:
        ext_id = apply_url.rstrip("/").rsplit("/", 1)[-1]

    skills = extract_skills_from_text(f"{title} {description} {_jsonld_text_field(item.get('skills'))}")
    return Job(
        external_id=ext_id[:120],
        source=source,
        title=title,
        company=company,
        location=location,
        country="Indonesia",
        is_remote="remote" in f"{title} {location} {emp_type}".lower(),
        min_yoe=0,
        max_yoe=2,
        salary_text=salary_text,
        posted_at=posted_at,
        deadline_at=deadline_at,
        apply_url=apply_url,
        description_text=(description or f"{title} at {company} ({location}).")[:6000],
        skills_required=skills[:12],
    )


# ── 1. Loker.id ──────────────────────────────────────────────────────────


def extract_loker_id_links(html_text: str) -> list[str]:
    """Extract unique relative .html job detail URLs from a Loker.id city listing page."""
    rels = re.findall(r'href="(/[^"#?]+\.html)"', html_text or "")
    seen: set[str] = set()
    urls: list[str] = []
    for rel in rels:
        if rel.count("/") < 2 or rel in seen:
            continue
        # Skip obvious manual-labor URL slugs before spending a detail fetch.
        slug = rel.rsplit("/", 1)[-1].replace("-", " ")
        if _MANUAL_TITLE_RE.search(slug) or _NON_FULLTIME_RE.search(slug):
            continue
        seen.add(rel)
        urls.append(f"{LOKER_ID_BASE}{rel}")
    return urls


async def fetch_loker_id_jobs(
    cities: Iterable[str] = DEFAULT_LOKER_ID_CITIES,
    *,
    max_pages: int = 2,
    max_details_per_city: int = 12,
    timeout: float = 10.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch fresh-grad white-collar jobs across Loker.id city pages (Jabodetabek + Solo/Jogja)."""
    sem = asyncio.Semaphore(6)
    now = datetime.now(timezone.utc)

    async def _get(client: httpx.AsyncClient, url: str) -> str:
        async with sem:
            try:
                r = await client.get(url)
                return r.text if r.status_code == 200 else ""
            except Exception:
                return ""

    async def _fetch_city(client: httpx.AsyncClient, city: str) -> list[Job]:
        list_urls = [f"{LOKER_ID_BASE}/lokasi-pekerjaan/{city}"] + [
            f"{LOKER_ID_BASE}/lokasi-pekerjaan/{city}/page/{p}" for p in range(2, max_pages + 1)
        ]
        pages = await asyncio.gather(*(_get(client, u) for u in list_urls))
        links: list[str] = []
        seen: set[str] = set()
        for page_html in pages:
            for link in extract_loker_id_links(page_html):
                if link not in seen:
                    seen.add(link)
                    links.append(link)

        detail_htmls = await asyncio.gather(*(_get(client, u) for u in links[:max_details_per_city]))
        fallback_loc = f"{city.replace('-', ' ').title()}, Indonesia"
        out: list[Job] = []
        for url, d_html in zip(links[:max_details_per_city], detail_htmls):
            if not d_html:
                continue
            for jp in extract_jobposting_jsonld(d_html):
                job = jobposting_jsonld_to_job(
                    jp,
                    source=f"lokerid:{city}",
                    apply_url=url,
                    fallback_location=fallback_loc,
                    now=now,
                )
                if job:
                    out.append(job)
                    break
        return out

    jobs: list[Job] = []
    try:
        async with httpx.AsyncClient(
            timeout=timeout, headers=_HEADERS, follow_redirects=True, transport=transport
        ) as client:
            batches = await asyncio.gather(*(_fetch_city(client, c) for c in cities), return_exceptions=True)
        seen_urls: set[str] = set()
        for batch in batches:
            if not isinstance(batch, list):
                continue
            for job in batch:
                if job.apply_url not in seen_urls:
                    seen_urls.add(job.apply_url)
                    jobs.append(job)
    except Exception as exc:
        logger.warning("Loker.id fetch failed: %s", exc)
    logger.info("Loker.id: %d fresh-grad candidate roles fetched", len(jobs))
    return jobs


# ── 2. Lokerjogja.id ─────────────────────────────────────────────────────


def extract_lokerjogja_links(html_text: str) -> list[str]:
    """Extract unique /lowongan/... detail links from Lokerjogja listing pages."""
    raw = re.findall(r'href="(https://www\.lokerjogja\.id/lowongan/[^"#?]+)"', html_text or "")
    seen: set[str] = set()
    urls: list[str] = []
    for url in raw:
        norm = url.rstrip("/") + "/"
        if norm in seen or norm.endswith("/lowongan/"):
            continue
        slug = norm.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
        if _MANUAL_TITLE_RE.search(slug) or _NON_FULLTIME_RE.search(slug):
            continue
        seen.add(norm)
        urls.append(norm)
    return urls


async def fetch_lokerjogja_jobs(
    *,
    max_pages: int = 3,
    max_details: int = 30,
    timeout: float = 10.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch fresh-grad white-collar jobs in Yogyakarta / Sleman / Bantul / Solo from Lokerjogja.id."""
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
            list_urls = [f"{LOKERJOGJA_BASE}/"] + [
                f"{LOKERJOGJA_BASE}/page/{p}/" for p in range(2, max_pages + 1)
            ]
            pages = await asyncio.gather(*(_get(client, u) for u in list_urls))
            links: list[str] = []
            seen: set[str] = set()
            for page_html in pages:
                for link in extract_lokerjogja_links(page_html):
                    if link not in seen:
                        seen.add(link)
                        links.append(link)

            detail_htmls = await asyncio.gather(*(_get(client, u) for u in links[:max_details]))
            for url, d_html in zip(links[:max_details], detail_htmls):
                if not d_html:
                    continue
                for jp in extract_jobposting_jsonld(d_html):
                    job = jobposting_jsonld_to_job(
                        jp,
                        source="lokerjogja:id",
                        apply_url=url,
                        fallback_location="Yogyakarta, Indonesia",
                        now=now,
                    )
                    if job:
                        jobs.append(job)
                        break
    except Exception as exc:
        logger.warning("Lokerjogja fetch failed: %s", exc)
    logger.info("Lokerjogja.id: %d fresh-grad candidate roles fetched", len(jobs))
    return jobs


# ── 3. Disnakerja.com & LokerBUMN.com (WP REST JSON APIs) ────────────────


def wp_post_to_job(
    post: dict[str, Any],
    *,
    source: str,
    max_age_days: int = 30,
    now: Optional[datetime] = None,
) -> Optional[Job]:
    """Normalize a Disnakerja / LokerBUMN WordPress JSON post into a fresh-grad Job."""
    raw_title = html.unescape(_strip_html((post.get("title") or {}).get("rendered") or "")).strip()
    link = str(post.get("link") or "").strip()
    post_id = post.get("id")
    if not raw_title or not link or post_id is None:
        return None
    if _NON_JOB_WP_RE.search(raw_title):
        return None

    posted_at = parse_iso_datetime(post.get("date_gmt") or post.get("date"))
    ref = now or datetime.now(timezone.utc)
    if posted_at is not None and max_age_days > 0 and (ref - posted_at) > timedelta(days=max_age_days):
        return None

    body_html = (post.get("content") or {}).get("rendered") or ""
    description = html.unescape(_strip_html(body_html))
    if not description:
        return None
    if not _is_white_collar_fresh_grad(raw_title, description):
        return None

    # Disnakerja titles are often company names ("PT Yamazaki Indonesia"); LokerBUMN titles
    # start with "Rekrutmen ..." or "Lowongan Kerja ...".
    company = re.sub(
        r"^(?:info\s+)?(?:lowongan\s+kerja|rekrutmen|penerimaan)\s+",
        "",
        raw_title,
        flags=re.I,
    ).strip() or raw_title

    cities = list(dict.fromkeys(m.group(1).title() for m in _KNOWN_ID_CITIES_RE.finditer(f"{raw_title} {description[:2500]}")))
    location = f"{', '.join(cities[:2])}, Indonesia" if cities else "Indonesia"

    deadline_at = extract_deadline(description, now=posted_at or ref)
    if deadline_at is not None and deadline_at < ref:
        return None

    return Job(
        external_id=str(post_id),
        source=source,
        title=raw_title[:160],
        company=company[:120],
        location=location,
        country="Indonesia",
        is_remote="remote" in description[:1500].lower(),
        min_yoe=0,
        max_yoe=2,
        salary_text=extract_salary_text(description),
        posted_at=posted_at,
        deadline_at=deadline_at,
        apply_url=link,
        description_text=description[:6000],
        skills_required=extract_skills_from_text(f"{raw_title} {description}")[:12],
    )


async def fetch_wp_id_portal_jobs(
    *,
    per_page: int = 25,
    timeout: float = 12.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch fresh corporate/BUMN Indonesian vacancies from Disnakerja.com and LokerBUMN.com."""
    portals = (
        ("disnakerja:id", DISNAKERJA_WP_URL),
        ("lokerbumn:id", LOKERBUMN_WP_URL),
        ("bursakerja:id", BURSAKERJA_WP_URL),
    )
    now = datetime.now(timezone.utc)
    jobs: list[Job] = []

    async def _one(client: httpx.AsyncClient, source: str, url: str) -> list[Job]:
        try:
            r = await client.get(url, params={"per_page": per_page})
            if r.status_code != 200:
                return []
            items = r.json()
            if not isinstance(items, list):
                return []
            return [
                j
                for j in (wp_post_to_job(it, source=source, now=now) for it in items if isinstance(it, dict))
                if j is not None
            ]
        except Exception as exc:
            logger.debug("WP portal %s fetch failed: %s", source, exc)
            return []

    try:
        async with httpx.AsyncClient(
            timeout=timeout, headers=_HEADERS, follow_redirects=True, transport=transport
        ) as client:
            batches = await asyncio.gather(*(_one(client, src, url) for src, url in portals))
        for b in batches:
            jobs.extend(b)
    except Exception as exc:
        logger.warning("WP ID portals fetch failed: %s", exc)
    logger.info("Disnakerja + LokerBUMN: %d fresh-grad candidate roles fetched", len(jobs))
    return jobs


__all__ = [
    "DEFAULT_LOKER_ID_CITIES",
    "extract_jobposting_jsonld",
    "extract_loker_id_links",
    "extract_lokerjogja_links",
    "fetch_loker_id_jobs",
    "fetch_lokerjogja_jobs",
    "fetch_wp_id_portal_jobs",
    "jobposting_jsonld_to_job",
    "wp_post_to_job",
]
