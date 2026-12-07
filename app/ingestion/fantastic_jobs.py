"""Fantastic.jobs direct API (``data.fantastic.jobs``) — Indonesia 0–2 YOE full-time ATS jobs.

This is Fantastic.jobs' own API (bearer key from dashboard.fantastic.jobs), not the
RapidAPI listing. The 2-week trial key stops working after it expires, so a
401/402/403 is logged once as a warning and the source simply returns ``[]``.

``GET {base}/active-ats`` (v1, see developer.fantastic.jobs/api/new-jobs):
``time_frame`` (1h|24h|7d|6m), ``location``, ``description_format=text``,
``ai_experience_level`` (``0-2``), ``ai_employment_type`` (``FULL_TIME``),
``limit`` (≤1000), ``offset``. The response is a JSON array of job objects.

Active Jobs DB on RapidAPI is the same dataset with the same v1 output fields, so
``fantastic_item_to_job()`` is shared with ``app/ingestion/active_jobs.py``.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

import httpx

from app.config import Settings, get_settings
from app.ingestion.ats import _strip_html
from app.ingestion.source_utils import (
    api_key_is_set,
    is_indonesia_location,
    parse_iso_datetime,
    passes_fresh_grad_prefilter,
    title_is_excluded,
)
from app.models import Job

logger = logging.getLogger(__name__)

FANTASTIC_SOURCE_PREFIX = "fantastic:"
_AUTH_FAILURE_STATUSES = {401, 402, 403}
_FRESH_GRAD_LEVELS = {"0-2"}


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if v not in (None, "")]
    return [str(value)] if str(value).strip() else []


def _level_name(value: Any) -> str:
    """A hierarchy level may be a plain string or an object like {"name": ..., "*_gid": ...}."""
    if isinstance(value, dict):
        value = value.get("name") or value.get("label") or ""
    return str(value or "").strip()


def _first_level(loc: dict[str, Any], keys: tuple[str, ...]) -> str:
    for k in keys:
        name = _level_name(loc.get(k))
        if name:
            return name
    return ""


def _structured_location_text(loc: dict[str, Any]) -> str:
    """'City, Region, Country' from one structured location object.

    Handles the GA ``locations_normalized_structured`` objects (borough/city/county up to
    continent, each level with a stable ``*_gid``) and the older schema.org-style
    ``addressLocality`` / ``addressRegion`` / ``addressCountry`` dicts.
    """
    city = _first_level(loc, ("city", "locality", "county", "addressLocality"))
    region = _first_level(loc, ("region", "state", "province", "addressRegion"))
    country = _first_level(loc, ("country", "country_name", "addressCountry"))
    return ", ".join(p for p in (city, region, country) if p)


# Fantastic.jobs made the normalized location fields GA on 2026-12-07:
# ``locations_normalized`` replaces ``locations_derived`` and ``locations_normalized_structured``
# replaces the beta ``locations_derived_structured`` (removed 2026-12-21). The old keys stay as
# fallbacks so older payloads (and the RapidAPI Active Jobs DB mirror) still parse.
LOCATION_KEYS = (
    "locations_normalized",
    "locations_normalized_structured",
    "locations_derived",
    "locations_alt",
    "locations",
)


def _location_text(item: dict[str, Any]) -> str:
    """Best human-readable location: normalized 'City, Region, Country' strings first."""
    for key in LOCATION_KEYS:
        vals = item.get(key)
        texts: list[str] = []
        for v in _as_list(vals) if not isinstance(vals, list) else vals:
            if isinstance(v, dict):
                text = _structured_location_text(v)
            else:
                text = str(v)
            if text.strip():
                texts.append(text.strip())
        if texts:
            # Prefer an Indonesian entry when a job lists several countries.
            for t in texts:
                if is_indonesia_location(t):
                    return t
            return texts[0]
    cities = _as_list(item.get("cities_derived"))
    countries = _as_list(item.get("countries_derived"))
    return ", ".join([*cities[:1], *countries[:1]])


def _salary_text(item: dict[str, Any]) -> str:
    lo = item.get("ai_salary_min_value")
    hi = item.get("ai_salary_max_value")
    val = item.get("ai_salary_value")
    cur = item.get("ai_salary_currency") or ""
    unit = (item.get("ai_salary_unit_text") or "").lower()
    try:
        if lo and hi:
            text = f"{cur} {int(float(lo)):,}–{int(float(hi)):,}".strip()
        elif val:
            text = f"{cur} {int(float(val)):,}".strip()
        else:
            return ""
    except (TypeError, ValueError):
        return ""
    return f"{text}/{unit}" if unit else text


def fantastic_item_to_job(item: dict[str, Any], source_prefix: str = FANTASTIC_SOURCE_PREFIX) -> Optional[Job]:
    """Normalize one Fantastic.jobs / Active Jobs DB v1 job into a Job, or None if not 0–2 YOE Indonesia full-time."""
    title = (item.get("title") or "").strip()
    url = (item.get("url") or "").strip()
    job_id = item.get("id")
    if not title or not url or job_id in (None, ""):
        return None
    if title_is_excluded(title):
        return None

    location = _location_text(item)
    countries = " ".join(_as_list(item.get("countries_derived")))
    if not (is_indonesia_location(location) or is_indonesia_location(countries)):
        return None

    levels = {lvl.strip() for lvl in _as_list(item.get("ai_experience_level"))}
    if levels and not levels & _FRESH_GRAD_LEVELS:
        return None

    emp_types = {t.strip().upper() for t in _as_list(item.get("ai_employment_type"))}
    emp_types |= {t.strip().upper() for t in _as_list(item.get("employment_type"))}
    if emp_types and not any("FULL" in t for t in emp_types):
        return None

    description = _strip_html(item.get("description_text") or item.get("description_html") or "")
    if not passes_fresh_grad_prefilter(title, description):
        return None
    if not description:
        summary = item.get("ai_requirements_summary") or ""
        description = f"{title} at {item.get('organization') or 'the company'} ({location}). {summary}".strip()

    if "indonesia" not in location.lower():
        location = f"{location}, Indonesia" if location else "Indonesia"
    arrangement = " ".join(_as_list(item.get("ai_work_arrangement"))).lower()
    ats = (item.get("source") or "ats").strip().lower().replace(" ", "_")

    return Job(
        external_id=str(job_id),
        source=f"{source_prefix}{ats}",
        title=title,
        company=(item.get("organization") or "Employer").strip(),
        location=location,
        country="Indonesia",
        is_remote="remote" in arrangement or str(item.get("location_type") or "").upper() == "TELECOMMUTE",
        min_yoe=0,
        max_yoe=2,
        salary_text=_salary_text(item),
        posted_at=parse_iso_datetime(item.get("date_posted")) or parse_iso_datetime(item.get("date_created")),
        deadline_at=parse_iso_datetime(item.get("date_valid_through")),
        apply_url=url,
        description_text=description[:6000],
        skills_required=[s for s in _as_list(item.get("ai_key_skills"))][:12],
    )


def parse_fantastic_payload(payload: Any, source_prefix: str = FANTASTIC_SOURCE_PREFIX) -> list[Job]:
    """Accept the v1 JSON array (or a ``{"jobs"|"data": [...]}`` wrapper) and normalize every keepable job."""
    if isinstance(payload, dict):
        payload = payload.get("jobs") or payload.get("data") or []
    if not isinstance(payload, list):
        return []
    jobs: list[Job] = []
    for item in payload:
        if isinstance(item, dict):
            job = fantastic_item_to_job(item, source_prefix=source_prefix)
            if job is not None:
                jobs.append(job)
    return jobs


def build_fantastic_params(limit: int, offset: int, time_frame: str = "7d") -> dict[str, str]:
    return {
        "time_frame": time_frame,
        "location": "Indonesia",
        "description_format": "text",
        "ai_experience_level": "0-2",
        "ai_employment_type": "FULL_TIME",
        "limit": str(limit),
        "offset": str(offset),
    }


async def fetch_fantastic_jobs_id(
    settings: Optional[Settings] = None,
    *,
    limit: int = 200,
    max_pages: int = 2,
    time_frame: str = "7d",
    timeout: float = 20.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch Indonesia 0–2 YOE full-time ATS jobs; ``[]`` when the key is unset, expired or the call fails."""
    cfg = settings or get_settings()
    if not api_key_is_set(cfg.fantastic_jobs_api_key):
        logger.info("Fantastic.jobs skipped: FANTASTIC_JOBS_API_KEY is not set.")
        return []

    url = f"{cfg.fantastic_jobs_base_url.rstrip('/')}/active-ats"
    headers = {"Authorization": f"Bearer {cfg.fantastic_jobs_api_key.strip()}", "Accept": "application/json"}
    jobs: list[Job] = []
    try:
        async with httpx.AsyncClient(timeout=timeout, headers=headers, transport=transport) as client:
            for page in range(max_pages):
                resp = await client.get(url, params=build_fantastic_params(limit, page * limit, time_frame))
                if resp.status_code in _AUTH_FAILURE_STATUSES:
                    logger.warning(
                        "Fantastic.jobs returned HTTP %s (key invalid or trial expired) — skipping this run.",
                        resp.status_code,
                    )
                    return jobs
                if resp.status_code != 200:
                    logger.warning("Fantastic.jobs returned HTTP %s: %s", resp.status_code, resp.text[:200])
                    return jobs
                payload = resp.json()
                batch = payload if isinstance(payload, list) else (payload.get("jobs") or payload.get("data") or [])
                jobs.extend(parse_fantastic_payload(batch))
                if len(batch) < limit:
                    break
    except Exception as exc:  # network errors, bad JSON: never break the pipeline
        logger.warning("Fantastic.jobs fetch failed: %s", exc)
    logger.info("Fantastic.jobs: %d Indonesia 0-2 YOE candidate roles", len(jobs))
    return jobs


__all__ = [
    "FANTASTIC_SOURCE_PREFIX",
    "build_fantastic_params",
    "fantastic_item_to_job",
    "fetch_fantastic_jobs_id",
    "parse_fantastic_payload",
]
