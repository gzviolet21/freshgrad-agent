"""Jooble REST API — Indonesia fresh-grad roles from Jooble's job aggregator.

``POST {JOOBLE_BASE_URL}/{JOOBLE_API_KEY}`` with JSON ``{"keywords", "location", "page",
"ResultOnPage"}``; the response is ``{"totalCount": n, "jobs": [{id, title, location,
snippet, salary, source, type, link, company, updated}]}``. A missing/invalid key is
HTTP 403, a used-up daily allowance HTTP 429.

The free key allows 100 requests per day and the pipeline only runs this every
``jooble_interval_hours`` (12h, cooldown prefix ``jooble:``). By default one run sends
``DEFAULT_JOOBLE_REQUESTS_PER_RUN`` (32) requests, ~64/day: a fixed Jabodetabek core
(fresh graduate / management trainee) plus a slice of the industry × region grid that
rotates every 12h, so HR, finance, legal, engineering, healthcare... across Medan,
Makassar, Balikpapan... are all covered every few days without spending more quota.
Passing explicit ``locations``/``keywords`` queries their full cross product instead. Snippets come back with ``<b>`` highlight tags and entities,
so they are HTML-stripped before classification.
"""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime, timezone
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
# Always queried (most users are in Jabodetabek).
JOOBLE_CORE_PAIRS: tuple[tuple[str, str], ...] = (
    ("fresh graduate", "Jakarta"),
    ("fresh graduate", "Bekasi"),
    ("fresh graduate", "Tangerang"),
    ("management trainee", "Jakarta"),
)
# Rotating grid: industries / functions × regions.
JOOBLE_INDUSTRY_KEYWORDS: tuple[str, ...] = (
    "fresh graduate",
    "management trainee",
    "staff accounting fresh graduate",
    "finance staff fresh graduate",
    "hr staff fresh graduate",
    "legal staff fresh graduate",
    "supply chain fresh graduate",
    "procurement staff fresh graduate",
    "civil engineer fresh graduate",
    "mechanical engineer fresh graduate",
    "electrical engineer fresh graduate",
    "industrial engineering fresh graduate",
    "process engineer fresh graduate",
    "quality control fresh graduate",
    "apoteker",
    "perawat fresh graduate",
    "analyst fresh graduate",
    "fmcg fresh graduate",
)
JOOBLE_REGIONS: tuple[str, ...] = (
    "Jakarta",
    "Bekasi",
    "Tangerang",
    "Bogor",
    "Karawang",
    "Bandung",
    "Semarang",
    "Yogyakarta",
    "Surakarta",
    "Surabaya",
    "Malang",
    "Medan",
    "Palembang",
    "Pekanbaru",
    "Batam",
    "Balikpapan",
    "Makassar",
    "Denpasar",
)
DEFAULT_JOOBLE_REQUESTS_PER_RUN = 32
_ROTATION_HOURS = 12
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


def jooble_query_plan(
    now: Optional[datetime] = None,
    max_requests: int = DEFAULT_JOOBLE_REQUESTS_PER_RUN,
    demand_keywords: Iterable[str] = (),
    max_demand: int = 4,
) -> list[tuple[str, str]]:
    """``(keyword, location)`` pairs for one run: the core pairs, up to ``max_demand`` searches
    for roles users actually hold (nationwide), then a 12h-rotating slice of the industry ×
    region grid (deterministic for a given time slot). Never more than ``max_requests``."""
    now = now or datetime.now(timezone.utc)
    core = list(JOOBLE_CORE_PAIRS)[:max_requests]
    for kw in list(dict.fromkeys(k.strip() for k in demand_keywords if k and k.strip()))[:max_demand]:
        if len(core) < max_requests:
            core.append((f"{kw} fresh graduate", "Indonesia"))
    # Fixed-seed shuffle so each slice mixes industries and regions.
    grid = [(kw, loc) for kw in JOOBLE_INDUSTRY_KEYWORDS for loc in JOOBLE_REGIONS if (kw, loc) not in core]
    random.Random(20261206).shuffle(grid)
    room = max(0, max_requests - len(core))
    if not grid or room == 0:
        return core
    slot = int(now.timestamp() // (_ROTATION_HOURS * 3600))
    start = (slot * room) % len(grid)
    rotated = [grid[(start + k) % len(grid)] for k in range(min(room, len(grid)))]
    return core + rotated


async def fetch_jooble_id_jobs(
    settings: Optional[Settings] = None,
    *,
    locations: Optional[Iterable[str]] = None,
    keywords: Optional[Iterable[str]] = None,
    demand_keywords: Iterable[str] = (),
    results_per_page: int = 50,
    now: Optional[datetime] = None,
    timeout: float = 10.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Query Jooble for Indonesian fresh-grad roles; ``[]`` when the key is unset or rejected.

    With no ``locations``/``keywords``, uses ``jooble_query_plan()`` (rotating industries ×
    regions). If only one is given, the other falls back to the legacy defaults.
    """
    cfg = settings or get_settings()
    if not api_key_is_set(cfg.jooble_api_key):
        logger.info("Jooble skipped: JOOBLE_API_KEY is not set.")
        return []

    url = f"{cfg.jooble_base_url.rstrip('/')}/{cfg.jooble_api_key.strip()}"
    if locations is None and keywords is None:
        pairs = jooble_query_plan(now, demand_keywords=demand_keywords)
    else:
        locs = tuple(locations) if locations is not None else DEFAULT_JOOBLE_LOCATIONS
        kws = tuple(keywords) if keywords is not None else DEFAULT_JOOBLE_KEYWORDS
        pairs = [(kw, loc) for loc in locs for kw in kws]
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
