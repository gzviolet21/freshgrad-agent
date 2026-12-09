"""Indeed Indonesia fetcher via Apify (``misceres/indeed-scraper``).

Indeed Indonesia (``id.indeed.com``) blocks datacenter IPs behind Cloudflare,
so this module reuses ``APIFY_API_TOKEN`` from the external GitHub Actions runner.
When ``externalApplyLink`` is present on an item, it is promoted to ``Job.apply_url``
with the Indeed listing stored in ``Job.source_url``.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
import re
from typing import Any, Optional, Sequence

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

INDEED_SOURCE_PREFIX = "indeed:"
DEFAULT_INDEED_ACTOR_ID = "misceres~indeed-scraper"

DEFAULT_INDEED_POSITIONS: tuple[str, ...] = (
    "fresh graduate",
    "management trainee",
    "junior",
    "staff",
    "analyst",
    "engineer",
    "finance accounting",
    "marketing",
)


def indeed_rotating_position(
    demand_terms: Sequence[str] = (),
    now: Optional[datetime] = None,
) -> str:
    """Rotate one position keyword per 8-hour UTC slot (including user-demanded roles)."""
    pool = list(DEFAULT_INDEED_POSITIONS)
    seen = {p.lower() for p in pool}
    for term in demand_terms:
        clean = str(term).strip()
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            pool.append(clean)
    ref = now or datetime.now(timezone.utc)
    slot = int(ref.timestamp() // (8 * 3600)) % len(pool)
    return pool[slot]

_FRESH_GRAD_HINT_RE = re.compile(
    r"\b(fresh\s*grad(?:uate)?s?|lulusan\s+baru|management\s+trainee|entry[\s-]+level|"
    r"officer\s+development\s+program|\bodp\b|\bmdp\b|\bmt\b)\b",
    re.IGNORECASE,
)


def _is_fulltime(item: dict[str, Any]) -> bool:
    raw = item.get("jobType") or item.get("jobTypes") or item.get("employmentType")
    if not raw:
        return True
    if isinstance(raw, str):
        raw = [raw]
    joined = " ".join(str(x) for x in raw).lower()
    if any(tok in joined for tok in ("full-time", "full time", "penuh waktu", "permanent", "tetap")):
        return True
    if any(tok in joined for tok in ("part-time", "part time", "intern", "magang", "freelance", "temporary", "casual")):
        return False
    return True


def indeed_item_to_job(item: dict[str, Any]) -> Optional[Job]:
    """Normalize one ``misceres/indeed-scraper`` item into a Job (None if unusable/non-FG)."""
    if item.get("isExpired") is True:
        return None
    title = str(item.get("positionName") or item.get("title") or "").strip()
    indeed_url = str(item.get("url") or "").strip()
    job_id = str(item.get("id") or "").strip()
    if not job_id and indeed_url:
        m = re.search(r"[?&]jk=([a-zA-Z0-9]+)", indeed_url)
        if m:
            job_id = m.group(1)
    if not job_id or not title or title_is_excluded(title):
        return None
    if not _is_fulltime(item):
        return None

    company = str(item.get("company") or "").strip() or "Confidential"
    location = str(item.get("location") or "Indonesia").strip() or "Indonesia"
    if location != "Indonesia" and not is_indonesia_location(location):
        if "id.indeed.com" not in indeed_url.lower():
            return None

    description_text = str(item.get("description") or "").strip()
    if not passes_fresh_grad_prefilter(title, description_text):
        return None

    salary_text = str(item.get("salary") or "").replace("\u00a0", " ").strip() or extract_salary_text(description_text)
    deadline_at = extract_deadline(description_text)
    posted_at = parse_iso_datetime(item.get("postingDateParsed") or item.get("postedAt"))

    ext_apply = str(item.get("externalApplyLink") or "").strip()
    if not indeed_url:
        indeed_url = f"https://id.indeed.com/viewjob?jk={job_id}"
    if ext_apply and ext_apply.startswith(("http://", "https://")) and "indeed.com" not in ext_apply.lower():
        apply_url = ext_apply
        source_url = indeed_url
    else:
        apply_url = indeed_url
        source_url = ""

    lower_meta = f"{title} {location} {description_text[:400]}".lower()
    work_mode = ""
    if "remote" in lower_meta or "jarak jauh" in lower_meta:
        work_mode = "remote"
    elif "hybrid" in lower_meta or "hibrida" in lower_meta:
        work_mode = "hybrid"
    elif "on-site" in lower_meta or "onsite" in lower_meta or "wfo" in lower_meta:
        work_mode = "onsite"

    skills = extract_skills_from_text(f"{title}\n{description_text}")
    fg_hint = bool(_FRESH_GRAD_HINT_RE.search(f"{title}\n{description_text}"))

    return Job(
        external_id=job_id,
        source=f"{INDEED_SOURCE_PREFIX}id",
        title=title,
        company=company,
        location=location,
        country="Indonesia",
        is_remote=work_mode == "remote",
        work_mode=work_mode,
        salary_text=salary_text,
        posted_at=posted_at,
        deadline_at=deadline_at,
        apply_url=apply_url,
        source_url=source_url,
        description_text=description_text,
        skills_required=skills,
        fresh_grad_hint=fg_hint,
    )


async def fetch_indeed_id_jobs(
    api_token: Optional[str] = None,
    *,
    actor_id: Optional[str] = None,
    position: Optional[str] = None,
    demand_terms: Sequence[str] = (),
    location: str = "Indonesia",
    max_items: int = 50,
    fromage: int = 7,
    timeout: float = 300.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch fresh-grad full-time Indonesian jobs from Indeed via Apify."""
    token = (api_token if api_token is not None else os.getenv("APIFY_API_TOKEN", "")).strip()
    if not token or token.lower().startswith("your_"):
        logger.info("Indeed Indonesia skipped: APIFY_API_TOKEN is not set.")
        return []

    resolved_actor = (
        actor_id
        if actor_id is not None
        else (os.getenv("APIFY_INDEED_ACTOR_ID", "").strip() or DEFAULT_INDEED_ACTOR_ID)
    )
    chosen_position = (position or "").strip() or indeed_rotating_position(demand_terms)
    url = f"https://api.apify.com/v2/acts/{resolved_actor}/run-sync-get-dataset-items"
    payload = {
        "position": chosen_position,
        "country": "ID",
        "location": location,
        "maxItems": max_items,
        "fromage": fromage,
        "parseCompanyDetails": False,
        "saveOnlyUniqueItems": True,
        "followApplyRedirects": False,
    }
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            resp = await client.post(url, params={"token": token}, json=payload)
            if resp.status_code not in (200, 201):
                logger.warning("Indeed Apify actor returned HTTP %s: %s", resp.status_code, resp.text[:200])
                return []
            items = resp.json()
    except Exception as exc:
        logger.warning("Indeed Apify request error: %s", exc)
        return []

    if not isinstance(items, list):
        return []
    seen: set[str] = set()
    results: list[Job] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        job = indeed_item_to_job(item)
        if job is None or job.external_id in seen:
            continue
        seen.add(job.external_id)
        results.append(job)
    if items and not results and isinstance(items[0], dict):
        logger.warning("Indeed Apify returned %d raw items but 0 normalized; sample keys: %s", len(items), list(items[0].keys())[:15])
    logger.info("Indeed Indonesia (Apify): %d fresh-grad candidate roles (from %d raw)", len(results), len(items))
    return results
