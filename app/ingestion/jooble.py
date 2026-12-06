"""Jooble REST API — Indonesia fresh-grad roles from Jooble's job aggregator.

``POST {JOOBLE_BASE_URL}/{JOOBLE_API_KEY}`` with JSON ``{"keywords", "location", "page",
"ResultOnPage"}``; the response is ``{"totalCount": n, "jobs": [{id, title, location,
snippet, salary, source, type, link, company, updated}]}``. A missing/invalid key is
HTTP 403, a used-up daily allowance HTTP 429.

The free key allows 100 requests per day, so one run is
``len(locations) × len(keyword batches)`` = 6 × 4 = 24 requests, and the pipeline
only runs it every ``jooble_interval_hours`` (12h, cooldown prefix ``jooble:``),
i.e. ~48 requests/day. Snippets come back with ``<b>`` highlight tags and entities,
so they are HTML-stripped before classification.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Iterable, Optional

import httpx

from app.config import Settings, get_settings
from app.ingestion.ats import _strip_html
from app.ingestion.source_utils import (
    api_key_is_set,
    is_indonesia_location,
    parse_iso_datetime,
    passes_fresh_grad_prefilter,
)
from app.models import Job

logger = logging.getLogger(__name__)

JOOBLE_SOURCE_PREFIX = "jooble:"
DEFAULT_JOOBLE_LOCATIONS: tuple[str, ...] = (
    "Jakarta",
    "Bekasi",
    "Tangerang",
    "Bandung",
    "Surabaya",
    "Semarang",
    "Yogyakarta",
    "Surakarta",
    "Medan",
    "Makassar",
)
DEFAULT_JOOBLE_KEYWORDS: tuple[str, ...] = (
    "fresh graduate",
    "management trainee",
    "engineer supply chain fresh graduate",
    "hr finance analyst fresh graduate",
)
_NON_FULLTIME_TYPES = ("part", "intern", "magang", "temporary", "freelance", "volunteer")


def jooble_item_to_job(item: dict[str, Any], query_location: str = "") -> Optional[Job]:
    """Normalize one Jooble job; None for non-Indonesia, non-full-time, intern/senior or 3+ YOE postings."""
    title = _strip_html(item.get("title") or "")
    link = (item.get("link") or "").strip()
    if not title or not link:
        return None

    job_type = (item.get("type") or "").lower()
    if job_type and any(word in job_type for word in _NON_FULLTIME_TYPES):
        return None

    location = _strip_html(item.get("location") or "") or query_location
    if not is_indonesia_location(location):
        return None
    if "indonesia" not in location.lower():
        location = f"{location}, Indonesia"

    description = _strip_html(item.get("snippet") or "")
    if not passes_fresh_grad_prefilter(title, description):
        return None

    company = _strip_html(item.get("company") or "") or "Employer"
    return Job(
        external_id=str(item.get("id") or link),
        source=f"{JOOBLE_SOURCE_PREFIX}id",
        title=title,
        company=company,
        location=location,
        country="Indonesia",
        is_remote="remote" in f"{location} {job_type}".lower(),
        salary_text=_strip_html(item.get("salary") or ""),
        posted_at=parse_iso_datetime(item.get("updated")),
        apply_url=link,
        description_text=(description or f"{title} at {company} ({location}).")[:6000],
    )


async def fetch_jooble_id_jobs(
    settings: Optional[Settings] = None,
    *,
    locations: Iterable[str] = DEFAULT_JOOBLE_LOCATIONS,
    keywords: Iterable[str] = DEFAULT_JOOBLE_KEYWORDS,
    results_per_page: int = 50,
    timeout: float = 10.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Query Jooble for each (keyword batch, Indonesian city); ``[]`` when the key is unset or rejected."""
    cfg = settings or get_settings()
    if not api_key_is_set(cfg.jooble_api_key):
        logger.info("Jooble skipped: JOOBLE_API_KEY is not set.")
        return []

    url = f"{cfg.jooble_base_url.rstrip('/')}/{cfg.jooble_api_key.strip()}"
    pairs = [(kw, loc) for loc in locations for kw in keywords]
    sem = asyncio.Semaphore(4)
    stop = asyncio.Event()  # set on 403/429 so we don't burn the rest of the daily allowance

    async def _one(client: httpx.AsyncClient, keyword: str, location: str) -> list[Job]:
        if stop.is_set():
            return []
        async with sem:
            if stop.is_set():
                return []
            try:
                resp = await client.post(
                    url,
                    json={"keywords": keyword, "location": location, "page": 1, "ResultOnPage": results_per_page},
                )
            except Exception as exc:
                logger.debug("Jooble '%s' @ %s failed: %s", keyword, location, exc)
                return []
        if resp.status_code in (401, 403, 429):
            if not stop.is_set():
                logger.warning("Jooble returned HTTP %s (key invalid or daily limit reached) — skipping.", resp.status_code)
            stop.set()
            return []
        if resp.status_code != 200:
            logger.debug("Jooble '%s' @ %s returned HTTP %s", keyword, location, resp.status_code)
            return []
        try:
            items = resp.json().get("jobs") or []
        except Exception:
            return []
        return [j for j in (jooble_item_to_job(i, location) for i in items if isinstance(i, dict)) if j]

    jobs: list[Job] = []
    try:
        async with httpx.AsyncClient(
            timeout=timeout, headers={"Content-Type": "application/json"}, transport=transport
        ) as client:
            batches = await asyncio.gather(*[_one(client, kw, loc) for kw, loc in pairs], return_exceptions=True)
        seen: set[str] = set()
        for batch in batches:
            if not isinstance(batch, list):
                continue
            for job in batch:
                if job.external_id not in seen:
                    seen.add(job.external_id)
                    jobs.append(job)
    except Exception as exc:
        logger.warning("Jooble fetch failed: %s", exc)
    logger.info("Jooble: %d Indonesia fresh-grad candidate roles", len(jobs))
    return jobs
