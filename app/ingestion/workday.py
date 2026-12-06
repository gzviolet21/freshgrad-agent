"""Corporate Workday CXS JSON fetcher for Indonesia physical-engineering, FMCG, chemical & energy employers.

Workday's public CXS endpoint (`POST /wday/cxs/{tenant}/{site}/jobs`) is used by
each company's own career portal — no API key, no WAF, direct corporate apply links.
Every board in `DEFAULT_WORKDAY_BOARDS` has been live-verified to return HTTP 200.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

import httpx

from app.ai.classifier import _INTERN_TITLE_RE, _SENIOR_TITLE_RE
from app.ingestion.ats import _strip_html
from app.models import Job

logger = logging.getLogger(__name__)

_WORKDAY_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0 Safari/537.36",
    "Accept": "application/json",
    "Content-Type": "application/json",
}

_POSTED_DAYS_RE = re.compile(r"posted\s+(\d+)\+?\s+days?\s+ago", re.IGNORECASE)
_ID_LOC_RE = re.compile(
    r"\b(indonesia|idn|jakarta|jabodetabek|cikarang|karawang|cilegon|serang|tangerang|bekasi|bogor|depok|bsd|serpong|"
    r"bandung|cimahi|cirebon|surabaya|sidoarjo|gresik|malang|semarang|yogyakarta|jogja|surakarta|solo|"
    r"medan|pekanbaru|padang|palembang|lampung|batam|makassar|manado|balikpapan|samarinda|banjarmasin|pontianak|"
    r"bali|denpasar|lombok)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class WorkdayBoard:
    slug: str
    company: str
    wd: str
    tenant: str
    site: str
    company_summary: str = ""

    @property
    def search_url(self) -> str:
        return f"https://{self.tenant}.{self.wd}.myworkdayjobs.com/wday/cxs/{self.tenant}/{self.site}/jobs"

    def detail_url(self, external_path: str) -> str:
        path = external_path if external_path.startswith("/") else f"/{external_path}"
        return f"https://{self.tenant}.{self.wd}.myworkdayjobs.com/wday/cxs/{self.tenant}/{self.site}{path}"

    def web_url(self, external_path: str) -> str:
        path = external_path if external_path.startswith("/") else f"/{external_path}"
        return f"https://{self.tenant}.{self.wd}.myworkdayjobs.com/{self.site}{path}"


# Live-verified HTTP 200 Workday CXS boards for Indonesia physical engineering, FMCG, chemical, energy & pharma
DEFAULT_WORKDAY_BOARDS: tuple[WorkdayBoard, ...] = (
    WorkdayBoard("pg", "Procter & Gamble (P&G)", "wd5", "pg", "1000", "Global FMCG & manufacturing · Jakarta Plant"),
    WorkdayBoard("mondelez", "Mondelez International", "wd3", "mdlz", "External", "Global food & FMCG · Cikarang & Jakarta"),
    WorkdayBoard("unilever", "Unilever Indonesia", "wd3", "unilever", "Unilever_Experienced_Professionals", "Global FMCG · Cikarang, Tangerang & Jakarta"),
    WorkdayBoard("unilever_early", "Unilever Indonesia", "wd3", "unilever", "Unilever_Early_Careers", "Global FMCG Early Careers · Indonesia"),
    WorkdayBoard("abb", "ABB", "wd3", "abb", "External_Career_Page", "Global electrification & automation engineering"),
    WorkdayBoard("bakerhughes", "Baker Hughes", "wd5", "bakerhughes", "BakerHughes", "Global energy technology & industrial engineering"),
    WorkdayBoard("dow", "Dow", "wd1", "dow", "ExternalCareers", "Global materials science & chemical engineering"),
    WorkdayBoard("shell", "Shell", "wd3", "shell", "ShellCareers", "Global energy & petrochemicals"),
    WorkdayBoard("chevron", "Chevron", "wd5", "chevron", "jobs", "Global energy & chemical engineering"),
    WorkdayBoard("sanofi", "Sanofi", "wd3", "sanofi", "SanofiCareers", "Global healthcare & pharma manufacturing"),
    WorkdayBoard("citi", "Citi Indonesia", "wd5", "citi", "2", "Global banking & financial services · Jakarta"),
    WorkdayBoard("pwc", "PwC Indonesia", "wd3", "pwc", "Global_Experienced_Careers", "Big 4 audit, tax & advisory · Jakarta & Surabaya"),
    WorkdayBoard("novartis", "Novartis", "wd3", "novartis", "Novartis_Careers", "Global healthcare & pharma · Indonesia"),
    WorkdayBoard("astrazeneca", "AstraZeneca", "wd3", "astrazeneca", "Careers", "Global biopharmaceuticals & healthcare · Indonesia"),
    WorkdayBoard("roche", "Roche", "wd3", "roche", "roche-ext", "Global diagnostics & pharma · Indonesia"),
    WorkdayBoard("maersk", "Maersk", "wd3", "maersk", "Maersk_Careers", "Global container logistics & supply chain · Indonesia"),
)


def parse_workday_posted_on(text: Optional[str], now: Optional[datetime] = None) -> Optional[datetime]:
    """Parse Workday's relative ``postedOn`` strings into a UTC datetime."""
    if not text:
        return None
    low = text.strip().lower()
    ref = now or datetime.now(timezone.utc)
    if "today" in low:
        return ref
    if "yesterday" in low:
        return ref - timedelta(days=1)
    m = _POSTED_DAYS_RE.search(low)
    if m:
        days = int(m.group(1))
        return ref - timedelta(days=days)
    return None


def _is_indonesia_location(loc: str) -> bool:
    return bool(_ID_LOC_RE.search(loc or ""))


def _extract_indonesia_location(item: dict[str, Any], detail: Optional[dict[str, Any]] = None) -> Optional[str]:
    """Return a clean Indonesia location string if this posting is in Indonesia, else None."""
    info = (detail or {}).get("jobPostingInfo") or {}
    candidates: list[str] = []
    if info.get("location"):
        candidates.append(str(info["location"]))
    for extra in info.get("additionalLocations") or []:
        if extra:
            candidates.append(str(extra))
    if item.get("locationsText"):
        candidates.append(str(item["locationsText"]))

    for loc in candidates:
        if _is_indonesia_location(loc):
            return loc.strip()
    return None


def workday_item_to_job(
    board: WorkdayBoard,
    item: dict[str, Any],
    detail: Optional[dict[str, Any]] = None,
    now: Optional[datetime] = None,
) -> Optional[Job]:
    """Normalize one Workday CXS posting (plus optional detail payload) into a Job."""
    title = (item.get("title") or "").strip()
    external_path = (item.get("externalPath") or "").strip()
    if not title or not external_path:
        return None
    if _INTERN_TITLE_RE.search(title) or _SENIOR_TITLE_RE.search(title):
        return None

    loc = _extract_indonesia_location(item, detail)
    if not loc:
        return None

    info = (detail or {}).get("jobPostingInfo") or {}
    job_req_id = (info.get("jobReqId") or (item.get("bulletFields") or [external_path])[0])
    apply_url = (info.get("externalUrl") or "").strip() or board.web_url(external_path)
    raw_desc = info.get("jobDescription") or ""
    description = _strip_html(raw_desc)[:6000] if raw_desc else f"{title} at {board.company} ({loc})."
    posted_at = parse_workday_posted_on(info.get("postedOn") or item.get("postedOn"), now=now)

    return Job(
        external_id=str(job_req_id),
        source=f"workday:{board.slug}",
        title=title,
        company=board.company,
        company_summary=board.company_summary,
        location=loc,
        country="Indonesia",
        is_remote="remote" in loc.lower(),
        posted_at=posted_at,
        apply_url=apply_url,
        description_text=description,
    )


async def _fetch_board_jobs(
    client: httpx.AsyncClient,
    board: WorkdayBoard,
    sem: asyncio.Semaphore,
    limit: int = 20,
) -> list[Job]:
    try:
        async with sem:
            resp = await client.post(
                board.search_url,
                json={"appliedFacets": {}, "limit": limit, "offset": 0, "searchText": "Indonesia"},
            )
        if resp.status_code != 200:
            return []
        postings = resp.json().get("jobPostings") or []
    except Exception as exc:
        logger.debug("Workday search skipped for %s: %s", board.slug, exc)
        return []

    # Pre-filter obvious interns/seniors before spending detail GET requests
    candidates = [
        p
        for p in postings
        if p.get("title")
        and p.get("externalPath")
        and not _INTERN_TITLE_RE.search(p["title"])
        and not _SENIOR_TITLE_RE.search(p["title"])
    ][:12]

    async def _fetch_one(item: dict[str, Any]) -> Optional[Job]:
        detail: Optional[dict[str, Any]] = None
        try:
            async with sem:
                d_resp = await client.get(board.detail_url(item["externalPath"]))
            if d_resp.status_code == 200:
                detail = d_resp.json()
        except Exception as exc:
            logger.debug("Workday detail skipped for %s: %s", board.slug, exc)
        return workday_item_to_job(board, item, detail=detail)

    results = await asyncio.gather(*[_fetch_one(p) for p in candidates], return_exceptions=True)
    return [j for j in results if isinstance(j, Job)]


async def fetch_workday_id_jobs(
    boards: Iterable[WorkdayBoard] = DEFAULT_WORKDAY_BOARDS,
    limit: int = 20,
    timeout: float = 12.0,
) -> list[Job]:
    """Concurrently fetch Indonesia corporate engineering/FMCG/energy roles from Workday CXS."""
    sem = asyncio.Semaphore(6)
    async with httpx.AsyncClient(
        timeout=timeout, headers=_WORKDAY_HEADERS, follow_redirects=True
    ) as client:
        batches = await asyncio.gather(
            *[_fetch_board_jobs(client, board, sem, limit=limit) for board in boards],
            return_exceptions=True,
        )
    jobs: list[Job] = []
    for batch in batches:
        if isinstance(batch, list):
            jobs.extend(batch)
    logger.info("Workday CXS: %d Indonesia corporate candidate roles fetched", len(jobs))
    return jobs
