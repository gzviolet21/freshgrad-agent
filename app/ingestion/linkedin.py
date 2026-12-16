"""LinkedIn Indonesia public guest job fetcher (designed for external/GitHub Actions runners).

LinkedIn aggressively rate-limits datacenter IPs (such as GCP VMs) with HTTP 429/999
or ``/authwall`` redirects. To keep the main ``e2-micro`` bot fast and unblocked,
this module is intended to run from external scheduled runners (e.g. GitHub Actions)
and push survivors to ``POST /api/ingest/jobs``.

Endpoints used:
  - Search cards: ``GET https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search``
  - Job detail  : ``GET https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{id}``
"""

from __future__ import annotations

import asyncio
import html
import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Iterable, Optional

import httpx

from app.ai.classifier import extract_skills_from_text
from app.ai.id_extract import extract_deadline, extract_salary_text
from app.ingestion.ats import _strip_html
from app.ingestion.source_utils import (
    is_indonesia_location,
    parse_iso_datetime,
    passes_fresh_grad_prefilter,
    title_is_excluded,
)
from app.models import Job

logger = logging.getLogger(__name__)

LINKEDIN_GUEST_SEARCH_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
LINKEDIN_GUEST_DETAIL_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting"
LINKEDIN_SOURCE_PREFIX = "linkedin:"

DEFAULT_LINKEDIN_QUERIES: tuple[tuple[str, str], ...] = (
    ("Fresh Graduate", "Indonesia"),
    ("Management Trainee", "Indonesia"),
    ("Junior Software Engineer", "Indonesia"),
    ("Data Analyst", "Jakarta, Indonesia"),
    ("Finance Accounting", "Jakarta, Indonesia"),
    ("Marketing", "Jakarta, Indonesia"),
    ("Human Resources", "Jakarta, Indonesia"),
    ("Supply Chain", "Indonesia"),
    ("Operations", "Jakarta, Indonesia"),
    ("Business Development", "Jakarta, Indonesia"),
    ("Engineer", "Tangerang, Indonesia"),
    ("Engineer", "Bekasi, Indonesia"),
    ("Staff", "Bandung, Indonesia"),
    ("Staff", "Surabaya, Indonesia"),
)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,id;q=0.8",
}

_BLOCK_STATUSES = {403, 429, 999}

_CARD_SPLIT_RE = re.compile(r"(?=<li\b[^>]*>)", re.IGNORECASE)
_URN_ID_RE = re.compile(r"urn:li:jobPosting:(\d+)")
_VIEW_ID_RE = re.compile(r"linkedin\.com/jobs/view/[^\"'?]*-(\d+)")
_TITLE_RE = re.compile(
    r'<h3[^>]*class="[^"]*base-search-card__title[^"]*"[^>]*>(.*?)</h3>',
    re.S | re.I,
)
_COMPANY_RE = re.compile(
    r'<h4[^>]*class="[^"]*base-search-card__subtitle[^"]*"[^>]*>(.*?)</h4>',
    re.S | re.I,
)
_LOCATION_RE = re.compile(
    r'<span[^>]*class="[^"]*job-search-card__location[^"]*"[^>]*>(.*?)</span>',
    re.S | re.I,
)
_SALARY_CARD_RE = re.compile(
    r'<span[^>]*class="[^"]*job-search-card__salary-info[^"]*"[^>]*>(.*?)</span>',
    re.S | re.I,
)
_LISTDATE_RE = re.compile(r'<time[^>]*datetime="([^"]+)"', re.I)

_DETAIL_DESC_RE = re.compile(
    r'<div[^>]*class="[^"]*show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>',
    re.S | re.I,
)
_CRITERIA_ITEM_RE = re.compile(
    r'<li[^>]*class="[^"]*description__job-criteria-item[^"]*"[^>]*>(.*?)</li>',
    re.S | re.I,
)
_CRITERIA_HEADER_RE = re.compile(
    r'<h3[^>]*class="[^"]*description__job-criteria-subheader[^"]*"[^>]*>(.*?)</h3>',
    re.S | re.I,
)
_CRITERIA_VAL_RE = re.compile(
    r'<span[^>]*class="[^"]*description__job-criteria-text[^"]*"[^>]*>(.*?)</span>',
    re.S | re.I,
)
_FRESH_GRAD_HINT_RE = re.compile(
    r"\b(fresh\s*grad(?:uate)?s?|lulusan\s+baru|management\s+trainee|entry[\s-]+level|"
    r"associate|officer\s+development\s+program|\bodp\b|\bmdp\b)\b",
    re.IGNORECASE,
)


@dataclass
class LinkedInCard:
    job_id: str
    title: str
    company: str
    location: str
    posted_at_raw: str = ""
    salary_text: str = ""


def _clean_text(raw_html: str) -> str:
    return " ".join(html.unescape(_strip_html(raw_html)).split()).strip()


def _is_authwall(resp: httpx.Response) -> bool:
    url_str = str(resp.url).lower()
    if "authwall" in url_str or "/uas/login" in url_str:
        return True
    head = resp.text[:1500].lower()
    return "authwall" in head or "sign in to linkedin" in head


def parse_linkedin_search_cards(page_html: str) -> list[LinkedInCard]:
    """Parse LinkedIn guest search HTML into lightweight card structs."""
    if not page_html:
        return []
    cards: list[LinkedInCard] = []
    seen: set[str] = set()
    for block in _CARD_SPLIT_RE.split(page_html):
        if "base-search-card" not in block and "job-search-card" not in block:
            continue
        urn_m = _URN_ID_RE.search(block) or _VIEW_ID_RE.search(block)
        if not urn_m:
            continue
        job_id = urn_m.group(1)
        if job_id in seen:
            continue

        title_m = _TITLE_RE.search(block)
        company_m = _COMPANY_RE.search(block)
        loc_m = _LOCATION_RE.search(block)
        if not title_m or not company_m:
            continue

        title = _clean_text(title_m.group(1))
        company = _clean_text(company_m.group(1))
        location = _clean_text(loc_m.group(1)) if loc_m else "Indonesia"
        if not title or not company:
            continue

        date_m = _LISTDATE_RE.search(block)
        sal_m = _SALARY_CARD_RE.search(block)

        seen.add(job_id)
        cards.append(
            LinkedInCard(
                job_id=job_id,
                title=title,
                company=company,
                location=location or "Indonesia",
                posted_at_raw=date_m.group(1).strip() if date_m else "",
                salary_text=_clean_text(sal_m.group(1)) if sal_m else "",
            )
        )
    return cards


def parse_linkedin_detail(detail_html: str) -> tuple[str, dict[str, str]]:
    """Extract (description_text, criteria_map) from LinkedIn guest jobPosting HTML."""
    desc_m = _DETAIL_DESC_RE.search(detail_html or "")
    description = html.unescape(_strip_html(desc_m.group(1))).strip() if desc_m else ""

    criteria: dict[str, str] = {}
    for item_html in _CRITERIA_ITEM_RE.findall(detail_html or ""):
        hdr_m = _CRITERIA_HEADER_RE.search(item_html)
        val_m = _CRITERIA_VAL_RE.search(item_html)
        if hdr_m and val_m:
            key = _clean_text(hdr_m.group(1)).lower()
            val = _clean_text(val_m.group(1))
            if key and val:
                criteria[key] = val
    return description, criteria


def linkedin_card_to_job(
    card: LinkedInCard,
    description_text: str = "",
    criteria: Optional[dict[str, str]] = None,
) -> Optional[Job]:
    """Normalize a LinkedIn card + optional detail into a Job (None if filtered out)."""
    if title_is_excluded(card.title):
        return None
    if not is_indonesia_location(card.location):
        return None

    crit = criteria or {}
    emp_type = (crit.get("employment type") or "").lower()
    if emp_type and "full-time" not in emp_type and "full time" not in emp_type:
        if any(bad in emp_type for bad in ("part-time", "internship", "contract", "temporary", "volunteer")):
            return None

    seniority = (crit.get("seniority level") or "").lower()
    if seniority and any(bad in seniority for bad in ("director", "executive", "mid-senior", "internship")):
        return None

    if not passes_fresh_grad_prefilter(card.title, description_text):
        return None

    industry = (crit.get("industries") or "").strip()
    salary_text = card.salary_text or extract_salary_text(description_text)
    deadline_at = extract_deadline(description_text)
    posted_at = parse_iso_datetime(card.posted_at_raw)
    combined = f"{card.title}\n{description_text}"
    skills = extract_skills_from_text(combined)

    lower_meta = f"{card.title} {card.location} {description_text[:400]}".lower()
    work_mode = ""
    if "remote" in lower_meta:
        work_mode = "remote"
    elif "hybrid" in lower_meta:
        work_mode = "hybrid"
    elif "on-site" in lower_meta or "onsite" in lower_meta:
        work_mode = "onsite"

    fg_hint = bool(
        _FRESH_GRAD_HINT_RE.search(combined)
        or "entry level" in seniority
    )

    return Job(
        external_id=card.job_id,
        source=f"{LINKEDIN_SOURCE_PREFIX}id",
        title=card.title,
        company=card.company,
        location=card.location,
        country="Indonesia",
        is_remote=work_mode == "remote",
        work_mode=work_mode,
        industry=industry,
        salary_text=salary_text,
        posted_at=posted_at,
        deadline_at=deadline_at,
        apply_url=f"https://www.linkedin.com/jobs/view/{card.job_id}",
        description_text=description_text,
        skills_required=skills,
        fresh_grad_hint=fg_hint,
    )


async def fetch_linkedin_id_jobs(
    queries: Iterable[tuple[str, str]] = DEFAULT_LINKEDIN_QUERIES,
    *,
    time_window: str = "r604800",
    max_pages_per_query: int = 1,
    fetch_details: bool = True,
    max_detail_fetches: int = 80,
    max_blocked_responses: int = 6,
    request_delay: float = 1.4,
    timeout: float = 15.0,
    proxy: Optional[str] = None,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch fresh-grad full-time Indonesian jobs from LinkedIn's public guest endpoints."""
    proxy_url = (
        proxy
        if proxy is not None
        else (os.getenv("LINKEDIN_PROXY_URL", "").strip() or os.getenv("JOBSTREET_PROXY_URL", "").strip())
    ) or None
    cards_by_id: dict[str, LinkedInCard] = {}
    blocked_count = 0
    aborted = False
    sem = asyncio.Semaphore(1)
    lock = asyncio.Lock()

    async def _get(client: httpx.AsyncClient, url: str, params: Optional[dict[str, str]] = None) -> Optional[str]:
        nonlocal blocked_count, aborted
        if aborted:
            return None
        async with sem:
            if aborted:
                return None
            if request_delay > 0:
                await asyncio.sleep(request_delay)
            try:
                resp = await client.get(url, params=params)
            except httpx.HTTPError as exc:
                logger.warning("LinkedIn request error (%s): %s", url, exc)
                return None

            if resp.status_code in _BLOCK_STATUSES or _is_authwall(resp):
                should_backoff = False
                async with lock:
                    blocked_count += 1
                    if blocked_count >= max_blocked_responses and not aborted:
                        aborted = True
                        logger.warning(
                            "LinkedIn blocked/rate-limited %d times (HTTP %s) — stopping sweep cleanly.",
                            blocked_count,
                            resp.status_code,
                        )
                    elif resp.status_code == 429 and request_delay > 0:
                        should_backoff = True
                if should_backoff:
                    await asyncio.sleep(min(10.0, 3.0 * blocked_count))
                return None
            if resp.status_code != 200:
                logger.warning("LinkedIn returned HTTP %s for %s", resp.status_code, url)
                return None
            return resp.text

    client_kw: dict[str, Any] = {
        "timeout": timeout,
        "headers": _HEADERS,
        "follow_redirects": True,
        "transport": transport,
    }
    if proxy_url and transport is None:
        client_kw["proxy"] = proxy_url
    async with httpx.AsyncClient(**client_kw) as client:
        for keywords, location in queries:
            if aborted:
                break
            for page_idx in range(max_pages_per_query):
                if aborted:
                    break
                params = {
                    "keywords": keywords,
                    "location": location,
                    "f_JT": "F",
                    "f_E": "2",
                    "f_TPR": time_window,
                    "start": str(page_idx * 25),
                }
                page_html = await _get(client, LINKEDIN_GUEST_SEARCH_URL, params=params)
                if not page_html:
                    break
                cards = parse_linkedin_search_cards(page_html)
                if not cards:
                    break
                for card in cards:
                    if card.job_id in cards_by_id:
                        continue
                    if title_is_excluded(card.title) or not is_indonesia_location(card.location):
                        continue
                    cards_by_id[card.job_id] = card

        results: list[Job] = []
        candidates = sorted(
            cards_by_id.values(),
            key=lambda c: 0 if _FRESH_GRAD_HINT_RE.search(c.title) else 1,
        )
        detail_budget = max_detail_fetches if fetch_details else 0
        detail_blocked = 0

        for idx, card in enumerate(candidates):
            desc = ""
            criteria: dict[str, str] = {}
            if idx < detail_budget and not aborted and detail_blocked < 3:
                detail_html = await _get(client, f"{LINKEDIN_GUEST_DETAIL_URL}/{card.job_id}")
                if detail_html:
                    desc, criteria = parse_linkedin_detail(detail_html)
                else:
                    detail_blocked += 1
            if fetch_details and not desc.strip() and not _FRESH_GRAD_HINT_RE.search(card.title):
                continue
            job = linkedin_card_to_job(card, description_text=desc, criteria=criteria)
            if job is not None:
                results.append(job)

    logger.info("LinkedIn Indonesia: %d fresh-grad candidate roles", len(results))
    return results
