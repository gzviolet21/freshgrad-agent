"""Active Jobs DB (RapidAPI) — Indonesia ATS jobs, reusing ``RAPIDAPI_KEY``.

Active Jobs DB is Fantastic.jobs' dataset resold on RapidAPI. Its v1 refactor
renamed the query parameters, which is why the old ``location_filter`` /
``description_type`` names now get HTTP 400:

    location_filter  -> location        description_type -> description_format
    title_filter     -> title           date_filter      -> (removed)
    /active-ats-7d   -> /active-ats?time_frame=7d

We call the v1 shape first. If RapidAPI still answers 400 (plan or listing not yet
migrated), we retry once without the AI filter and finally with the legacy
``/active-ats-7d`` names, so a parameter change costs a single request rather than
the whole source. Output fields match Fantastic.jobs, so normalization is shared.

Free RapidAPI tiers are tiny, so the pipeline runs this at most once per
``active_jobs_interval_hours`` (24h, cooldown prefix ``activejobs:``) and each run
spends one request in the normal case.
"""

from __future__ import annotations

import logging
from typing import Optional

import httpx

from app.config import Settings, get_settings
from app.ingestion.fantastic_jobs import parse_fantastic_payload
from app.ingestion.source_utils import api_key_is_set
from app.models import Job

logger = logging.getLogger(__name__)

ACTIVE_JOBS_SOURCE_PREFIX = "activejobs:"
_AUTH_FAILURE_STATUSES = {401, 402, 403, 429}


def build_active_jobs_attempts(limit: int = 100, time_frame: str = "7d") -> list[tuple[str, dict[str, str]]]:
    """(path, params) attempts in order: v1 with AI filter, v1 plain, legacy names."""
    v1 = {
        "time_frame": time_frame,
        "location": "Indonesia",
        "description_format": "text",
        "limit": str(limit),
        "offset": "0",
    }
    legacy = {
        "location_filter": '"Indonesia"',
        "description_type": "text",
        "limit": str(limit),
        "offset": "0",
    }
    return [
        ("/active-ats", {**v1, "ai_experience_level": "0-2"}),
        ("/active-ats", v1),
        (f"/active-ats-{time_frame}", legacy),
    ]


async def fetch_active_jobs_id(
    settings: Optional[Settings] = None,
    *,
    limit: int = 100,
    time_frame: str = "7d",
    timeout: float = 20.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch Indonesia ATS jobs from Active Jobs DB; ``[]`` when disabled, keyless, or failing."""
    cfg = settings or get_settings()
    if not cfg.active_jobs_enabled:
        return []
    if not api_key_is_set(cfg.rapidapi_key):
        logger.info("Active Jobs DB skipped: RAPIDAPI_KEY is not set.")
        return []

    host = cfg.active_jobs_host
    headers = {
        "x-rapidapi-key": cfg.rapidapi_key.strip(),
        "x-rapidapi-host": host,
        "Accept": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout, headers=headers, transport=transport) as client:
            for path, params in build_active_jobs_attempts(limit, time_frame):
                resp = await client.get(f"https://{host}{path}", params=params)
                if resp.status_code == 400:
                    logger.warning("Active Jobs DB %s rejected params (400): %s", path, resp.text[:200])
                    continue
                if resp.status_code in _AUTH_FAILURE_STATUSES:
                    logger.warning(
                        "Active Jobs DB returned HTTP %s (not subscribed, key invalid or quota used) — skipping.",
                        resp.status_code,
                    )
                    return []
                if resp.status_code != 200:
                    logger.warning("Active Jobs DB returned HTTP %s: %s", resp.status_code, resp.text[:200])
                    return []
                jobs = parse_fantastic_payload(resp.json(), source_prefix=ACTIVE_JOBS_SOURCE_PREFIX)
                logger.info("Active Jobs DB: %d Indonesia 0-2 YOE candidate roles", len(jobs))
                return jobs
    except Exception as exc:
        logger.warning("Active Jobs DB fetch failed: %s", exc)
    return []
