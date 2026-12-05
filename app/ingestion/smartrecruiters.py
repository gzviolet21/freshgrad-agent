"""SmartRecruiters public Posting API — quota-free corporate boards hiring in Indonesia.

``GET https://api.smartrecruiters.com/v1/companies/{companyIdentifier}/postings?country=id``
needs no key and returns ``{"totalFound", "content": [...]}``; each item's ``ref`` is the
detail URL whose ``jobAd.sections`` hold the description/qualifications HTML and whose
``applyUrl`` / ``postingUrl`` are the employer's own apply pages.

Every board in ``DEFAULT_SMARTRECRUITERS_BOARDS`` was live-verified on 2026-12-05 to
return HTTP 200 with current Indonesia postings. Probed but left out: Siemens,
Schneider Electric, Danone, Nestle, Michelin, Henkel, Heineken, Philips, DHL and
~150 other identifiers (0 Indonesia postings), Alodokter (only 2021 postings still
listed), Wabtec/Expeditors (1 senior/sales posting each). SAP SuccessFactors was
skipped: there is no common public JSON/XML feed, every tenant needs its own scraping.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

import httpx

from app.ingestion.ats import _strip_html
from app.ingestion.source_utils import (
    is_indonesia_location,
    parse_iso_datetime,
    passes_fresh_grad_prefilter,
    title_is_excluded,
)
from app.models import Job

logger = logging.getLogger(__name__)

SMARTRECRUITERS_API = "https://api.smartrecruiters.com/v1/companies"
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; freshgrad-agent/1.0)",
    "Accept": "application/json",
}

# experienceLevel ids that are never 0-2 YOE / full-time.
_EXCLUDED_LEVELS = {"internship", "mid_senior_level", "director", "executive"}
# typeOfEmployment ids that are never a full-time role. "contract" (Indonesian PKWT) is
# kept only when the posting's own "Working hours" field says Full-time.
_EXCLUDED_EMPLOYMENT = {"intern", "part_time", "temporary", "freelance", "volunteer", "other"}
_SECTION_ORDER = ("jobDescription", "qualifications", "additionalInformation")


@dataclass(frozen=True)
class SmartRecruitersBoard:
    identifier: str
    company: str
    company_summary: str = ""


DEFAULT_SMARTRECRUITERS_BOARDS: tuple[SmartRecruitersBoard, ...] = (
    SmartRecruitersBoard("BoschGroup", "Bosch", "Automotive, power tools & industrial technology · Cikarang/Bekasi & Jakarta"),
    SmartRecruitersBoard("AveryDennison", "Avery Dennison", "Materials science & labeling manufacturing · Cikarang"),
    SmartRecruitersBoard("Grab", "Grab", "Southeast Asia super-app (mobility, deliveries, fintech) · Jakarta"),
    SmartRecruitersBoard("NielsenIQ", "NielsenIQ", "Consumer intelligence & FMCG retail analytics · Jakarta"),
    SmartRecruitersBoard("Accor", "Accor", "Global hospitality group · Jakarta & Bali"),
)


def _label(obj: Any) -> str:
    return str(obj.get("id") or "") if isinstance(obj, dict) else ""


def _working_hours(item: dict[str, Any]) -> str:
    for field in item.get("customField") or []:
        if isinstance(field, dict) and (field.get("fieldLabel") or "").lower() == "working hours":
            return (field.get("valueLabel") or "").lower()
    return ""


def _clean_location(item: dict[str, Any]) -> str:
    loc = item.get("location") or {}
    full = loc.get("fullLocation") or ""
    parts = [p.strip() for p in full.split(",") if p.strip()]
    if not parts:
        parts = [p for p in (loc.get("city"), loc.get("region")) if p]
        if (loc.get("country") or "").lower() == "id":
            parts.append("Indonesia")
    return ", ".join(parts)


def smartrecruiters_list_item_ok(
    item: dict[str, Any],
    now: Optional[datetime] = None,
    max_age_days: int = 90,
) -> bool:
    """Cheap list-level gate, applied before spending a detail request on a posting."""
    title = (item.get("name") or "").strip()
    if not title or not item.get("id") or title_is_excluded(title):
        return False
    if _label(item.get("experienceLevel")) in _EXCLUDED_LEVELS:
        return False
    employment = _label(item.get("typeOfEmployment"))
    if employment in _EXCLUDED_EMPLOYMENT:
        return False
    if employment == "contract" and "full" not in _working_hours(item):
        return False
    loc = item.get("location") or {}
    if (loc.get("country") or "").lower() != "id" and not is_indonesia_location(_clean_location(item)):
        return False
    released = parse_iso_datetime(item.get("releasedDate"))
    if released is not None and max_age_days > 0:
        ref = now or datetime.now(timezone.utc)
        if ref - released > timedelta(days=max_age_days):
            return False  # some boards keep years-old postings listed
    return True


def smartrecruiters_item_to_job(
    board: SmartRecruitersBoard,
    item: dict[str, Any],
    detail: Optional[dict[str, Any]] = None,
    now: Optional[datetime] = None,
    max_age_days: int = 90,
) -> Optional[Job]:
    """Normalize a SmartRecruiters posting (+ optional detail) into a Job, or None if it fails the filters."""
    if not smartrecruiters_list_item_ok(item, now=now, max_age_days=max_age_days):
        return None
    title = item["name"].strip()
    posting_id = str(item["id"])
    detail = detail or {}

    sections = ((detail.get("jobAd") or {}).get("sections")) or {}
    parts = [_strip_html((sections.get(key) or {}).get("text") or "") for key in _SECTION_ORDER]
    description = "\n".join(p for p in parts if p)
    if not passes_fresh_grad_prefilter(title, description):
        return None

    location = _clean_location(item)
    if "indonesia" not in location.lower():
        location = f"{location}, Indonesia" if location else "Indonesia"
    apply_url = (
        (detail.get("applyUrl") or "").strip()
        or (detail.get("postingUrl") or "").strip()
        or f"https://jobs.smartrecruiters.com/{board.identifier}/{posting_id}"
    )
    loc = item.get("location") or {}
    return Job(
        external_id=posting_id,
        source=f"smartrecruiters:{board.identifier.lower()}",
        title=title,
        company=board.company,
        company_summary=board.company_summary,
        location=location,
        country="Indonesia",
        is_remote=bool(loc.get("remote")),
        posted_at=parse_iso_datetime(item.get("releasedDate")),
        apply_url=apply_url,
        description_text=(description or f"{title} at {board.company} ({location}).")[:6000],
    )


async def _fetch_board(
    client: httpx.AsyncClient,
    board: SmartRecruitersBoard,
    sem: asyncio.Semaphore,
    max_details: int,
    max_age_days: int,
) -> list[Job]:
    try:
        async with sem:
            resp = await client.get(
                f"{SMARTRECRUITERS_API}/{board.identifier}/postings",
                params={"country": "id", "limit": 100},
            )
        if resp.status_code != 200:
            logger.debug("SmartRecruiters %s returned HTTP %s", board.identifier, resp.status_code)
            return []
        items = resp.json().get("content") or []
    except Exception as exc:
        logger.debug("SmartRecruiters list skipped for %s: %s", board.identifier, exc)
        return []

    candidates = [
        i for i in items if isinstance(i, dict) and smartrecruiters_list_item_ok(i, max_age_days=max_age_days)
    ][:max_details]

    async def _one(item: dict[str, Any]) -> Optional[Job]:
        detail: Optional[dict[str, Any]] = None
        ref = item.get("ref") or f"{SMARTRECRUITERS_API}/{board.identifier}/postings/{item['id']}"
        try:
            async with sem:
                d = await client.get(ref)
            if d.status_code == 200:
                detail = d.json()
        except Exception as exc:
            logger.debug("SmartRecruiters detail skipped for %s/%s: %s", board.identifier, item.get("id"), exc)
        return smartrecruiters_item_to_job(board, item, detail=detail, max_age_days=max_age_days)

    results = await asyncio.gather(*[_one(i) for i in candidates], return_exceptions=True)
    return [j for j in results if isinstance(j, Job)]


async def fetch_smartrecruiters_id_jobs(
    boards: Iterable[SmartRecruitersBoard] = DEFAULT_SMARTRECRUITERS_BOARDS,
    *,
    max_details: int = 25,
    max_age_days: int = 90,
    timeout: float = 10.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Concurrently fetch Indonesia 0–2 YOE candidates from the verified SmartRecruiters boards."""
    sem = asyncio.Semaphore(6)
    async with httpx.AsyncClient(
        timeout=timeout, headers=_HEADERS, follow_redirects=True, transport=transport
    ) as client:
        batches = await asyncio.gather(
            *[_fetch_board(client, b, sem, max_details, max_age_days) for b in boards], return_exceptions=True
        )
    jobs: list[Job] = []
    for batch in batches:
        if isinstance(batch, list):
            jobs.extend(batch)
    logger.info("SmartRecruiters: %d Indonesia candidate roles fetched", len(jobs))
    return jobs
