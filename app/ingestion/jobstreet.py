"""Direct fetcher for JobStreet Indonesia (``id.jobstreet.com`` / SEEK v5 search API).

JobStreet Indonesia is powered by SEEK's unified search API (``siteKey=ID-Main``)
which returns structured JSON without requiring authentication:

  GET https://id.jobstreet.com/api/jobsearch/v5/search
      ?siteKey=ID-Main&sourcesystem=houston&where=Jakarta&worktype=242&daterange=7

Requests are paced with a small semaphore and a circuit breaker on HTTP 403/429
so a Cloudflare challenge or rate-limit on a datacenter IP stops cleanly without
failing the rest of the ingestion pipeline.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import os
import re
from typing import Any, Iterable, Optional, Sequence

import httpx

from app.ai.classifier import extract_skills_from_text
from app.ai.id_extract import extract_deadline, extract_salary_text
from app.ingestion.source_utils import (
    is_indonesia_location,
    parse_iso_datetime,
    passes_fresh_grad_prefilter,
    title_is_excluded,
)
from app.models import Job

logger = logging.getLogger(__name__)

JOBSTREET_SEARCH_URL = "https://id.jobstreet.com/api/jobsearch/v5/search"
JOBSTREET_JOB_BASE_URL = "https://id.jobstreet.com/id/job"
JOBSTREET_SOURCE_PREFIX = "jobstreet:"

DEFAULT_JOBSTREET_LOCATIONS: tuple[str, ...] = (
    "Jakarta",
    "Tangerang",
    "Bekasi",
    "Depok",
    "Bogor",
    "Karawang",
    "Cikarang",
    "Bandung",
    "Surabaya",
    "Semarang",
    "Yogyakarta",
    "Surakarta",
    "Medan",
    "Makassar",
    "Balikpapan",
    "Denpasar",
)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://id.jobstreet.com/",
}

_FRESH_GRAD_HINT_RE = re.compile(
    r"\b(fresh\s*grad(?:uate)?s?|lulusan\s+baru|management\s+trainee|entry[\s-]+level|"
    r"officer\s+development\s+program|\bodp\b|\bmdp\b|\bmt\b)\b",
    re.IGNORECASE,
)
_BLOCK_STATUSES = {403, 429, 503}


def _extract_location(item: dict[str, Any]) -> str:
    """Extract a readable Indonesian location string from SEEK `locations[]`."""
    locs = item.get("locations")
    if isinstance(locs, list):
        labels: list[str] = []
        for entry in locs:
            if isinstance(entry, dict):
                label = (entry.get("label") or "").strip()
                if not label:
                    parts = [
                        (entry.get("suburb") or "").strip(),
                        (entry.get("region") or "").strip(),
                    ]
                    label = ", ".join(p for p in parts if p)
                if label:
                    labels.append(label)
            elif isinstance(entry, str) and entry.strip():
                labels.append(entry.strip())
        for label in labels:
            if is_indonesia_location(label):
                return label
        if labels:
            return labels[0]
    fallback = (item.get("jobLocation") or {}).get("label") if isinstance(item.get("jobLocation"), dict) else ""
    return (fallback or "Indonesia").strip()


def _extract_work_mode(item: dict[str, Any]) -> str:
    raw_single = item.get("workArrangement")
    if isinstance(raw_single, str) and raw_single.strip():
        text = raw_single.lower()
    else:
        wa = item.get("workArrangements")
        if isinstance(wa, dict):
            items = wa.get("data") or []
        elif isinstance(wa, list):
            items = wa
        else:
            items = []
        text = " ".join(
            str(entry.get("label", {}).get("text") if isinstance(entry.get("label"), dict) else entry.get("label") or "")
            for entry in items
            if isinstance(entry, dict)
        ).lower()
    if "remote" in text or "jarak jauh" in text:
        return "remote"
    if "hybrid" in text or "hibrida" in text:
        return "hybrid"
    if "on-site" in text or "onsite" in text or "di kantor" in text:
        return "onsite"
    return ""


def _is_fulltime(item: dict[str, Any]) -> bool:
    work_types = (
        item.get("workTypes")
        or item.get("employmentType")
        or item.get("jobType")
        or item.get("workType")
    )
    if not work_types:
        return True
    if isinstance(work_types, str):
        work_types = [work_types]
    joined = " ".join(str(w) for w in work_types).lower()
    if any(tok in joined for tok in ("full time", "full-time", "penuh waktu")):
        return True
    if any(tok in joined for tok in ("part time", "part-time", "intern", "magang", "casual", "contract", "kontrak")):
        return False
    return True


def _extract_salary_label(item: dict[str, Any]) -> str:
    raw_sal = item.get("salaryLabel") or item.get("salaryText") or item.get("salary")
    if isinstance(raw_sal, dict):
        txt = str(raw_sal.get("text") or "").strip()
        if txt:
            return txt
        lo, hi = raw_sal.get("min"), raw_sal.get("max")
        cur = str(raw_sal.get("currency") or "IDR").strip()
        if lo and hi:
            return f"{cur} {int(float(lo)):,} - {int(float(hi)):,}"
        if lo:
            return f"{cur} {int(float(lo)):,}"
        return ""
    return str(raw_sal or "").replace("\u00a0", " ").strip()


def _extract_industry(item: dict[str, Any]) -> str:
    classifications = item.get("classifications")
    if not isinstance(classifications, list):
        return ""
    for cls in classifications:
        if not isinstance(cls, dict):
            continue
        sub = cls.get("subclassification")
        top = cls.get("classification")
        if isinstance(top, dict) and top.get("description"):
            return str(top["description"]).strip()
        if isinstance(sub, dict) and sub.get("description"):
            return str(sub["description"]).strip()
    return ""


def jobstreet_item_to_job(item: dict[str, Any]) -> Optional[Job]:
    """Normalize one SEEK/JobStreet v5 or Apify item into a Job (None if unusable/non-FG)."""
    if item.get("isExpired") is True:
        return None
    job_id = str(item.get("id") or item.get("jobId") or item.get("job_id") or "").strip()
    apply_url = str(
        item.get("canonicalUrl")
        or item.get("jobUrl")
        or item.get("url")
        or item.get("link")
        or ""
    ).strip()
    if not job_id and apply_url:
        m = re.search(r"/job/(\d+)", apply_url)
        if m:
            job_id = m.group(1)
    title = str(item.get("title") or item.get("jobTitle") or "").strip()
    if not job_id or not title or title_is_excluded(title):
        return None
    if not _is_fulltime(item):
        return None

    advertiser = item.get("advertiser") if isinstance(item.get("advertiser"), dict) else {}
    raw_company = item.get("company")
    company_from_dict = (
        str(raw_company.get("name") or raw_company.get("description") or "").strip()
        if isinstance(raw_company, dict)
        else str(raw_company or "").strip()
    )
    company = (
        str(item.get("companyName") or "").strip()
        or company_from_dict
        or str(advertiser.get("description") or advertiser.get("name") or "").strip()
        or "Confidential"
    )

    raw_loc = item.get("location")
    location = raw_loc.strip() if isinstance(raw_loc, str) and raw_loc.strip() else _extract_location(item)
    if location != "Indonesia" and not is_indonesia_location(location):
        # SEEK ID-Main can occasionally surface overseas listings.
        locs = item.get("locations") or []
        country_codes = {
            str(entry.get("countryCode") or "").upper()
            for entry in locs
            if isinstance(entry, dict)
        }
        if (
            "ID" not in country_codes
            and str(item.get("country") or "").lower() != "id"
            and "id.jobstreet.com" not in apply_url.lower()
        ):
            return None

    teaser = str(item.get("description") or item.get("teaser") or "").strip()
    bullets = [str(b).strip() for b in (item.get("bulletPoints") or []) if str(b).strip()]
    industry = _extract_industry(item) or str(item.get("classification") or item.get("category") or "").strip()
    sub_cat = str(item.get("subCategory") or item.get("subClassification") or "").strip()
    desc_parts = [p for p in (teaser, "\n".join(f"- {b}" for b in bullets)) if p]
    if not desc_parts:
        # Synthesize compact context when actor omits full description text.
        meta_bits = [
            f"Category: {industry}" if industry else "",
            f"Subcategory: {sub_cat}" if sub_cat else "",
            f"Location: {location}" if location else "",
            f"Employment: {item.get('employmentType') or 'Full time'}",
        ]
        desc_parts = [" · ".join(b for b in meta_bits if b)]
    description_text = "\n\n".join(desc_parts)

    if not passes_fresh_grad_prefilter(title, description_text):
        return None

    salary_text = _extract_salary_label(item) or extract_salary_text(description_text)
    deadline_at = extract_deadline(description_text)
    posted_at = parse_iso_datetime(
        item.get("listingDate") or item.get("postedDate") or item.get("postedAt") or item.get("datePosted")
    )
    work_mode = _extract_work_mode(item)
    is_remote = work_mode == "remote" or "remote" in f"{title} {location}".lower()

    if not apply_url:
        apply_url = f"{JOBSTREET_JOB_BASE_URL}/{job_id}"

    skills = extract_skills_from_text(f"{title}\n{description_text}")
    fg_hint = bool(_FRESH_GRAD_HINT_RE.search(f"{title}\n{description_text}"))

    return Job(
        external_id=job_id,
        source=f"{JOBSTREET_SOURCE_PREFIX}id",
        title=title,
        company=company,
        location=location,
        country="Indonesia",
        is_remote=is_remote,
        work_mode=work_mode,
        industry=industry,
        salary_text=salary_text,
        posted_at=posted_at,
        deadline_at=deadline_at,
        apply_url=apply_url,
        description_text=description_text,
        skills_required=skills,
        fresh_grad_hint=fg_hint,
    )


DEFAULT_JOBSTREET_QUERIES: tuple[str, ...] = (
    "fresh graduate",
    "management trainee",
    "junior",
    "staff",
    "analyst",
    "engineer",
)

_JOBSTREET_LOCATION_SLOTS: tuple[tuple[str, ...], ...] = (
    ("Jakarta", "Tangerang", "Bekasi", "Depok", "Bogor", "Karawang"),
    ("Jakarta", "Bandung", "Surabaya", "Semarang", "Cikarang"),
    ("Jakarta", "Yogyakarta", "Surakarta", "Medan", "Makassar", "Balikpapan", "Denpasar"),
)


def jobstreet_rotating_locations(now: Optional[datetime] = None) -> tuple[str, ...]:
    """Pick one regional city bucket per 8-hour UTC slot so nationwide cities rotate cheaply."""
    ref = now or datetime.now(timezone.utc)
    slot = int(ref.timestamp() // (8 * 3600)) % len(_JOBSTREET_LOCATION_SLOTS)
    return _JOBSTREET_LOCATION_SLOTS[slot]


def jobstreet_queries_with_demand(demand_terms: Sequence[str] = (), max_extra: int = 3) -> list[str]:
    """Default fresh-grad queries plus up to ``max_extra`` user-demanded roles (deduped)."""
    queries = list(DEFAULT_JOBSTREET_QUERIES)
    seen = {q.lower() for q in queries}
    added = 0
    for term in demand_terms:
        clean = str(term).strip()
        if not clean or clean.lower() in seen:
            continue
        seen.add(clean.lower())
        queries.append(clean)
        added += 1
        if added >= max_extra:
            break
    return queries


async def fetch_jobstreet_apify_jobs(
    api_token: str,
    *,
    actor_id: str = "blackfalcondata~jobstreet-scraper",
    locations: Optional[Iterable[str]] = None,
    demand_terms: Sequence[str] = (),
    max_items: int = 80,
    incremental: bool = True,
    timeout: float = 420.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch JobStreet Indonesia jobs via an Apify actor (bypasses Cloudflare 403)."""
    token = (api_token or "").strip()
    if not token:
        return []
    url = f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
    chosen_locations = list(locations) if locations is not None else list(jobstreet_rotating_locations())
    payload = {
        "country": "ID",
        "queries": jobstreet_queries_with_demand(demand_terms),
        "locations": chosen_locations,
        "maxResults": max_items,
        "includeDetails": False,
        "incrementalMode": incremental,
        "proxyConfiguration": {
            "useApifyProxy": True,
        },
    }
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            resp = await client.post(url, params={"token": token}, json=payload)
            if resp.status_code not in (200, 201):
                logger.warning("JobStreet Apify actor returned HTTP %s: %s", resp.status_code, resp.text[:200])
                return []
            items = resp.json()
    except Exception as exc:
        logger.warning("JobStreet Apify request error: %s", exc)
        return []

    if not isinstance(items, list):
        return []
    seen: set[str] = set()
    results: list[Job] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        job = jobstreet_item_to_job(item)
        if job is None or job.external_id in seen:
            continue
        seen.add(job.external_id)
        results.append(job)
    if items and not results and isinstance(items[0], dict):
        logger.warning("JobStreet Apify returned %d raw items but 0 normalized; sample keys: %s", len(items), list(items[0].keys())[:15])
    logger.info("JobStreet Indonesia (Apify): %d fresh-grad candidate roles (from %d raw)", len(results), len(items))
    return results


async def fetch_jobstreet_id_jobs(
    locations: Iterable[str] = DEFAULT_JOBSTREET_LOCATIONS,
    *,
    keywords: str = "",
    demand_terms: Sequence[str] = (),
    max_pages_per_location: int = 2,
    page_size: int = 50,
    daterange: int = 7,
    max_blocked_responses: int = 3,
    request_delay: float = 0.45,
    timeout: float = 15.0,
    proxy: Optional[str] = None,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch fresh-grad full-time Indonesian jobs from JobStreet (id.jobstreet.com)."""
    if transport is None:
        apify_token = os.getenv("APIFY_API_TOKEN", "").strip()
        if apify_token and not apify_token.lower().startswith("your_"):
            actor_id = os.getenv("APIFY_JOBSTREET_ACTOR_ID", "").strip() or "blackfalcondata~jobstreet-scraper"
            return await fetch_jobstreet_apify_jobs(
                apify_token,
                actor_id=actor_id,
                locations=jobstreet_rotating_locations(),
                demand_terms=demand_terms,
            )

    proxy_url = (proxy if proxy is not None else os.getenv("JOBSTREET_PROXY_URL", "")).strip() or None
    seen_ids: set[str] = set()
    results: list[Job] = []
    blocked_count = 0
    aborted = False
    sem = asyncio.Semaphore(2)
    lock = asyncio.Lock()

    async def _fetch_page(client: httpx.AsyncClient, where: str, page: int) -> list[dict[str, Any]]:
        nonlocal blocked_count, aborted
        if aborted:
            return []
        params: dict[str, str] = {
            "siteKey": "ID-Main",
            "sourcesystem": "houston",
            "where": where,
            "worktype": "242",
            "daterange": str(daterange),
            "page": str(page),
            "pageSize": str(page_size),
        }
        if keywords.strip():
            params["keywords"] = keywords.strip()

        async with sem:
            if aborted:
                return []
            if request_delay > 0:
                await asyncio.sleep(request_delay)
            try:
                if transport is None:
                    try:
                        from curl_cffi.requests import AsyncSession  # type: ignore[import-not-found]
                    except ImportError:
                        AsyncSession = None
                    if AsyncSession is not None:
                        cffi_kw: dict[str, Any] = {"impersonate": "chrome", "timeout": timeout}
                        if proxy_url:
                            cffi_kw["proxies"] = {"http": proxy_url, "https": proxy_url}
                        async with AsyncSession(**cffi_kw) as cffi:
                            resp = await cffi.get(JOBSTREET_SEARCH_URL, params=params, headers=_HEADERS)
                    else:
                        resp = await client.get(JOBSTREET_SEARCH_URL, params=params)
                else:
                    resp = await client.get(JOBSTREET_SEARCH_URL, params=params)
            except Exception as exc:
                logger.warning("JobStreet request error (%s p%d): %s", where, page, exc)
                return []

            if resp.status_code in _BLOCK_STATUSES:
                async with lock:
                    blocked_count += 1
                    if blocked_count >= max_blocked_responses and not aborted:
                        aborted = True
                        logger.warning(
                            "JobStreet returned HTTP %s %d times — stopping sweep cleanly.",
                            resp.status_code,
                            blocked_count,
                        )
                return []
            if resp.status_code != 200:
                logger.warning("JobStreet returned HTTP %s for %s p%d", resp.status_code, where, page)
                return []
            try:
                payload = resp.json()
            except ValueError:
                logger.warning("JobStreet returned non-JSON for %s p%d", where, page)
                return []
            data = payload.get("data")
            return data if isinstance(data, list) else []

    client_kw: dict[str, Any] = {"timeout": timeout, "headers": _HEADERS, "transport": transport}
    if proxy_url and transport is None:
        client_kw["proxy"] = proxy_url
    async with httpx.AsyncClient(**client_kw) as client:
        for where in locations:
            if aborted:
                break
            for page in range(1, max_pages_per_location + 1):
                items = await _fetch_page(client, where, page)
                if not items:
                    break
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    job = jobstreet_item_to_job(item)
                    if job is None or job.external_id in seen_ids:
                        continue
                    seen_ids.add(job.external_id)
                    results.append(job)
                if len(items) < page_size:
                    break

    logger.info("JobStreet Indonesia: %d fresh-grad candidate roles", len(results))
    return results
