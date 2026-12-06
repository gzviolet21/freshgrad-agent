"""Direct fetchers for Indonesian job boards (Kalibrr + Dealls).

These boards are the highest-volume source of genuine Jabodetabek fresh-grad roles
(Tech, Data, MT/ODP, Finance, Ops, Marketing) and — unlike RapidAPI JSearch — they
have no free-tier quota, so they keep the beta funnel full on their own.

Both endpoints are the public, unauthenticated JSON APIs that the boards' own web
front-ends call, so no scraping or credentials are involved:
  * Kalibrr: GET https://www.kalibrr.com/kjs/job_board/search  (text search + offset paging)
  * Dealls : GET https://api.sejutacita.id/v1/explore-job/job   (employmentTypes + page paging)

Glints was evaluated and deliberately skipped: `glints.com/api/**` sits behind a
WAF that returns an HTML "Glints - Firewall" interstitial to non-browser clients.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

import httpx

from app.ai.id_extract import (
    classify_industry,
    extract_work_mode,
    format_salary_range as _format_salary_range,
)
from app.ingestion.ats import _detect_country, _is_sea_relevant, _strip_html
from app.models import Job

logger = logging.getLogger(__name__)

KALIBRR_SEARCH_URL = "https://www.kalibrr.com/kjs/job_board/search"
DEALLS_SEARCH_URL = "https://api.sejutacita.id/v1/explore-job/job"

# Both boards reject obvious bot clients; a plain browser UA is enough.
_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}

# Kalibrr encodes required experience as a coded band rather than a number:
# 100 = fresh grad / less than a year, 200 = 1-2 years, 300 = 2-4 years, 400+ = more.
# Anything above 200 would break our 0-2 YOE promise.
_KALIBRR_FRESH_GRAD_EXPERIENCE = 100
_KALIBRR_MAX_EXPERIENCE = 200

# Kalibrr `tenure` values include "Full time", "Contractual", "Part time", "Internship/OJT".
_FULL_TIME_TENURES = {"full time", "fulltime", "full-time"}

# Kalibrr's text search is keyword-based, so we sweep the role families a
# Jabodetabek fresh grad actually applies to instead of one generic query.
DEFAULT_KALIBRR_QUERIES: tuple[str, ...] = (
    "fresh graduate",
    "management trainee",
    "officer development program",
    "junior staff",
    "data analyst",
    "software engineer",
    "ui ux designer",
    "process engineer",
    "mechanical electrical",
    "civil engineer",
    "supply chain",
    "production engineer",
    "finance accounting staff",
    "banking analyst",
    "hr recruitment",
    "payroll hris",
    "legal compliance",
    "marketing admin",
    "apoteker farmasi",
    "bandung",
    "surabaya",
    "semarang",
    "yogyakarta",
    "solo",
    "medan",
    "bali",
    "makassar",
)


def merge_board_queries(
    defaults: Iterable[str],
    extra_queries: Iterable[str] = (),
    max_extra: int = 8,
) -> list[str]:
    """Merge default board queries with deduplicated user-demanded target roles."""
    seen: set[str] = set()
    merged: list[str] = []
    for q in defaults:
        key = q.strip().lower()
        if key not in seen:
            seen.add(key)
            merged.append(q.strip())

    added = 0
    for q in extra_queries:
        cleaned = " ".join(str(q).split()).strip()
        key = cleaned.lower()
        if not cleaned or key in seen:
            continue
        seen.add(key)
        merged.append(cleaned)
        added += 1
        if added >= max_extra:
            break
    return merged

# Dealls' `search` param matches narrowly, so we mostly page the full-time feed
# (which is already Indonesia-only) and add a few high-signal keyword sweeps.
DEFAULT_DEALLS_QUERIES: tuple[str, ...] = (
    "",  # broad full-time feed
    "fresh graduate",
    "management trainee",
    "junior",
    "staff",
)

_DEALLS_PAGE_SIZE = 50  # API hard-caps `limit` at 55
_DEALLS_MAX_PAGES = 18  # covers full ~900 active full-time Indonesian feed
_KALIBRR_BROAD_PAGES = 16  # 16 * 50 = 800 unfiltered 0-2 YOE Indonesia roles
_BOARD_CONCURRENCY = 6


def _parse_iso_datetime(raw: Optional[str]) -> Optional[datetime]:
    """Parse the ISO-8601 timestamps both boards emit (``+00:00`` and ``Z`` forms)."""
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed



# ---------------------------------------------------------------------------
# Kalibrr
# ---------------------------------------------------------------------------


def kalibrr_item_to_job(item: dict[str, Any]) -> Optional[Job]:
    """Normalize one Kalibrr `job_board/search` result into a Job (None if unusable)."""
    job_id = item.get("id")
    title = (item.get("name") or "").strip()
    if not job_id or not title:
        return None

    # Full-time only — this product never surfaces contract/part-time/OJT roles.
    tenure = (item.get("tenure") or "").strip().lower()
    if tenure and tenure not in _FULL_TIME_TENURES:
        return None

    # Drop roles whose own experience band already exceeds 0-2 YOE.
    experience = item.get("work_experience")
    if isinstance(experience, (int, float)) and experience > _KALIBRR_MAX_EXPERIENCE:
        return None

    company = item.get("company") or item.get("company_info") or {}
    company_name = (item.get("company_name") or "").strip() or "Employer"
    company_code = (company.get("code") or "").strip()

    # Kalibrr posts either an external redirect or its own hosted application page.
    apply_url = (item.get("apply_redirect_url") or "").strip()
    if not apply_url:
        slug = (item.get("slug") or "").strip()
        if not company_code or not slug:
            return None
        apply_url = f"https://www.kalibrr.com/c/{company_code}/jobs/{job_id}/{slug}"

    address = (item.get("google_location") or {}).get("address_components") or {}
    city = (address.get("city") or "").strip()
    region = (address.get("region") or "").strip()
    location = ", ".join(part for part in (city, region) if part) or "Indonesia"

    is_remote = bool(item.get("is_work_from_home"))
    if not _is_sea_relevant(location, is_remote):
        return None

    description = _strip_html(item.get("description") or "")
    qualifications = _strip_html(item.get("qualifications") or "")
    if qualifications:
        description = f"{description}\n\nQualifications: {qualifications}".strip()

    company_summary = _strip_html(company.get("description") or "")[:300]

    salary_text = ""
    if item.get("salary_shown"):
        salary_text = _format_salary_range(
            item.get("base_salary"),
            item.get("maximum_salary"),
            item.get("salary_currency") or "IDR",
            item.get("salary_interval") or "month",
        )

    fresh_grad_hint = bool(item.get("is_open_to_fresh_grads")) or (
        isinstance(experience, (int, float)) and experience <= _KALIBRR_FRESH_GRAD_EXPERIENCE
    )

    return Job(
        external_id=str(job_id),
        source="kalibrr:id",
        title=title,
        company=company_name,
        company_summary=company_summary,
        location=location,
        country=_detect_country(location) or "Indonesia",
        is_remote=is_remote,
        work_mode=extract_work_mode(description, is_remote=is_remote),
        industry=classify_industry(title, company_name, company_summary, description),
        min_yoe=0,
        max_yoe=1 if fresh_grad_hint else 2,
        fresh_grad_hint=fresh_grad_hint,
        salary_text=salary_text,
        posted_at=_parse_iso_datetime(item.get("activation_date") or item.get("created_at")),
        deadline_at=_parse_iso_datetime(item.get("application_end_date")),
        apply_url=apply_url,
        description_text=description[:6000],
    )


async def _fetch_kalibrr_page(
    client: httpx.AsyncClient,
    query: str,
    offset: int,
    limit: int,
    *,
    experience_bands: tuple[int, ...] = (),
    sem: Optional[asyncio.Semaphore] = None,
) -> list[Job]:
    params: list[tuple[str, str]] = [
        ("country", "Indonesia"),
        ("limit", str(limit)),
        ("offset", str(offset)),
        ("sort_direction", "DESC"),
    ]
    if query:
        params.append(("text", query))
    for band in experience_bands:
        params.append(("work_experience", str(band)))

    try:
        if sem is not None:
            async with sem:
                resp = await client.get(KALIBRR_SEARCH_URL, params=params)
        else:
            resp = await client.get(KALIBRR_SEARCH_URL, params=params)
        if resp.status_code != 200:
            logger.warning(
                "Kalibrr query '%s' (offset %d) returned HTTP %s", query, offset, resp.status_code
            )
            return []
        items = resp.json().get("jobs") or []
    except Exception as exc:
        logger.warning("Kalibrr query '%s' (offset %d) failed: %s", query, offset, exc)
        return []

    jobs: list[Job] = []
    for item in items:
        try:
            job = kalibrr_item_to_job(item)
        except Exception as exc:  # a single malformed posting must not kill the sweep
            logger.debug("Skipped malformed Kalibrr item: %s", exc)
            continue
        if job is not None:
            jobs.append(job)
    return jobs


async def fetch_kalibrr_id_jobs(
    queries: Iterable[str] = DEFAULT_KALIBRR_QUERIES,
    pages: int = 2,
    limit: int = 100,
    broad_pages: int = _KALIBRR_BROAD_PAGES,
    timeout: float = 25.0,
) -> list[Job]:
    """Fetch Indonesian (Jabodetabek-first) full-time 0-2 YOE roles from Kalibrr.

    Combines a deep unfiltered 0-2 YOE sweep (``work_experience=100,200``) with
    targeted role keyword sweeps so niche roles and high-volume general feeds are both covered.
    """
    sem = asyncio.Semaphore(_BOARD_CONCURRENCY)
    async with httpx.AsyncClient(
        timeout=timeout, headers=_BROWSER_HEADERS, follow_redirects=True
    ) as client:
        coros = [
            _fetch_kalibrr_page(
                client,
                "",
                page * 50,
                50,
                experience_bands=(_KALIBRR_FRESH_GRAD_EXPERIENCE, _KALIBRR_MAX_EXPERIENCE),
                sem=sem,
            )
            for page in range(max(0, broad_pages))
        ]
        coros.extend(
            _fetch_kalibrr_page(client, q, page * limit, limit, sem=sem)
            for q in queries
            for page in range(max(1, pages))
        )
        batches = await asyncio.gather(*coros, return_exceptions=True)

    jobs: list[Job] = []
    for batch in batches:
        if isinstance(batch, list):
            jobs.extend(batch)
        else:
            logger.warning("Kalibrr page error: %s", batch)
    logger.info("Kalibrr: %d full-time Indonesian candidate roles fetched", len(jobs))
    return jobs


# ---------------------------------------------------------------------------
# Dealls (api.sejutacita.id)
# ---------------------------------------------------------------------------


def dealls_item_to_job(item: dict[str, Any]) -> Optional[Job]:
    """Normalize one Dealls `explore-job/job` doc into a Job (None if unusable)."""
    job_id = item.get("id")
    title = (item.get("role") or "").strip()
    if not job_id or not title:
        return None
    if item.get("status") and item.get("status") != "active":
        return None
    if item.get("deletedAt"):
        return None

    # Full-time only; Dealls tags freelance/internship/contract on the same feed.
    employment_types = {str(t).lower() for t in (item.get("employmentTypes") or [])}
    if employment_types and "fulltime" not in employment_types:
        return None

    company = item.get("company") or {}
    company_name = (company.get("name") or "").strip() or "Employer"

    city = ((item.get("city") or {}).get("name") or "").strip()
    country_name = ((item.get("country") or {}).get("name") or "Indonesia").strip()
    location = ", ".join(part for part in (city, country_name) if part) or "Indonesia"

    workplace = str(item.get("workplaceType") or "").lower()
    is_remote = workplace == "remote"
    work_mode = "remote" if is_remote else ("hybrid" if "hybrid" in workplace else "onsite")
    if not _is_sea_relevant(location, is_remote):
        return None

    apply_url = (item.get("externalPlatformApplyUrl") or "").strip()
    if apply_url and not apply_url.startswith(("http://", "https://")):
        apply_url = f"https://{apply_url.lstrip('/')}"
    if not apply_url:
        slug = (item.get("slug") or "").strip()
        if not slug:
            return None
        comp_slug = (company.get("slug") or "").strip()
        apply_url = (
            f"https://dealls.com/loker/{slug}~{comp_slug}"
            if comp_slug
            else f"https://dealls.com/loker/{slug}"
        )

    skills = [
        (s.get("name") or "").strip()
        for s in (item.get("skills") or [])
        if isinstance(s, dict) and (s.get("name") or "").strip()
    ][:10]

    salary_range = item.get("salaryRange") or {}
    salary_text = _format_salary_range(
        salary_range.get("start"), salary_range.get("end"), "IDR", "month"
    )

    insight = company.get("insight") or {}
    benefits = [str(b).strip() for b in (insight.get("benefits") or []) if str(b).strip()]
    sector = (company.get("sector") or "").strip()

    # The public list endpoint carries no job description, so we synthesize one from
    # the structured fields it *does* return. This keeps skill extraction and the
    # CV-similarity embedding meaningful instead of title-only.
    description_parts = [
        f"{title} at {company_name}" + (f" ({sector})" if sector else "") + ".",
        f"Location: {location}. Work arrangement: {workplace or 'on-site'}. Full-time role.",
    ]
    if skills:
        description_parts.append(f"Required skills: {', '.join(skills)}.")
    if salary_text:
        description_parts.append(f"Salary: {salary_text}.")
    if benefits:
        description_parts.append(f"Benefits: {', '.join(benefits[:6])}.")
    description_parts.append("Full posting details are available on the Dealls listing page.")

    desc_text = " ".join(description_parts)[:6000]
    return Job(
        external_id=str(job_id),
        source="dealls:id",
        title=title,
        company=company_name,
        company_summary=sector,
        location=location,
        country=_detect_country(location) or "Indonesia",
        is_remote=is_remote,
        work_mode=work_mode,
        industry=classify_industry(title, company_name, sector, desc_text),
        salary_text=salary_text,
        posted_at=_parse_iso_datetime(item.get("publishedAt") or item.get("createdAt")),
        apply_url=apply_url,
        description_text=desc_text,
        skills_required=skills,
    )


async def _fetch_dealls_page(
    client: httpx.AsyncClient, query: str, page: int, limit: int
) -> list[Job]:
    params = {
        "limit": str(limit),
        "page": str(page),
        "employmentTypes": "fullTime",  # API is case-sensitive: fullTime, not FULLTIME
    }
    if query:
        params["search"] = query
    try:
        resp = await client.get(DEALLS_SEARCH_URL, params=params)
        if resp.status_code != 200:
            logger.warning(
                "Dealls query '%s' (page %d) returned HTTP %s", query, page, resp.status_code
            )
            return []
        payload = resp.json().get("data") or {}
        items = payload.get("docs") or []
    except Exception as exc:
        logger.warning("Dealls query '%s' (page %d) failed: %s", query, page, exc)
        return []

    jobs: list[Job] = []
    for item in items:
        try:
            job = dealls_item_to_job(item)
        except Exception as exc:
            logger.debug("Skipped malformed Dealls item: %s", exc)
            continue
        if job is not None:
            jobs.append(job)
    return jobs


async def fetch_dealls_id_jobs(
    queries: Iterable[str] = DEFAULT_DEALLS_QUERIES,
    pages: int = _DEALLS_MAX_PAGES,
    limit: int = _DEALLS_PAGE_SIZE,
    timeout: float = 25.0,
) -> list[Job]:
    """Fetch Indonesian full-time roles from Dealls' public explore-job API."""
    query_list = list(queries)
    # Only the broad feed is deep enough to page; keyword searches return few hits.
    requests = [
        (query, page)
        for query in query_list
        for page in range(1, (max(1, pages) if not query else 2) + 1)
    ]
    sem = asyncio.Semaphore(_BOARD_CONCURRENCY)

    async def _guarded(q: str, page: int) -> list[Job]:
        async with sem:
            return await _fetch_dealls_page(client, q, page, limit)

    async with httpx.AsyncClient(
        timeout=timeout, headers=_BROWSER_HEADERS, follow_redirects=True
    ) as client:
        batches = await asyncio.gather(
            *[_guarded(q, page) for q, page in requests],
            return_exceptions=True,
        )

    jobs: list[Job] = []
    for batch in batches:
        if isinstance(batch, list):
            jobs.extend(batch)
        else:
            logger.warning("Dealls page error: %s", batch)
    logger.info("Dealls: %d full-time Indonesian candidate roles fetched", len(jobs))
    return jobs


async def fetch_all_id_board_jobs(extra_queries: Iterable[str] = ()) -> list[Job]:
    """Concurrently fetch Kalibrr + Dealls Indonesian roles (including user-demanded roles)."""
    kalibrr_q = merge_board_queries(DEFAULT_KALIBRR_QUERIES, extra_queries)
    dealls_q = merge_board_queries(DEFAULT_DEALLS_QUERIES, extra_queries, max_extra=5)
    batches = await asyncio.gather(
        fetch_kalibrr_id_jobs(queries=kalibrr_q),
        fetch_dealls_id_jobs(queries=dealls_q),
        return_exceptions=True,
    )
    jobs: list[Job] = []
    for batch in batches:
        if isinstance(batch, list):
            jobs.extend(batch)
        else:
            logger.warning("Indonesian board source error: %s", batch)
    return jobs
