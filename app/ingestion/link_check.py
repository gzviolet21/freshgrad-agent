"""Apply-link checks: never show a job whose "Lamar" button opens a dead page.

Vi's screen recording (Dec 2026) found two kinds of dead links:
- an expired aggregator page (Jooble: "Lowongan ini tidak lagi tersedia"), and
- a careers site that refuses the link outright (Indofood: "The requested URL was rejected",
  an F5 BIG-IP block page that a real phone browser got too).

``classify_response`` is pure so it can be tested offline. ``check_url`` fetches with a phone
browser User-Agent. Network errors, timeouts and bot walls we can't see past (403/429/5xx with
no telling body) are "unknown", never "dead": a check must not hide a working job because our
server was blocked.

Two callers:
- ``filter_dead_links`` runs at serve time on the few jobs about to be shown (short timeout,
  results cached in ``jobs.link_status`` / ``link_checked_at`` for ``RECHECK_HOURS``);
- ``check_pool_links`` runs every few hours over the active pool (main.py).
"""
from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional, TypeVar

import httpx

from app.models import Job

logger = logging.getLogger(__name__)

RECHECK_HOURS = 24
SERVE_TIMEOUT_SECONDS = 4.0
POOL_TIMEOUT_SECONDS = 8.0
MAX_BODY_BYTES = 300_000

_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Mobile Safari/537.36"
)

# Page text that means the posting is gone (EN + ID). Matched on visible-ish text, case-folded.
_DEAD_TEXT = re.compile(
    r"tidak lagi tersedia|sudah tidak tersedia|lowongan (?:ini )?(?:sudah )?(?:ditutup|tidak ditemukan|kedaluwarsa)"
    r"|lowongan (?:ini )?sudah (?:tidak aktif|berakhir)|pendaftaran (?:sudah )?ditutup"
    r"|(?:this |the )?job (?:posting |listing |ad )?(?:is |has )?(?:no longer available|expired|been removed|closed)"
    r"|(?:this |the )?(?:position|vacancy|posting|listing) (?:is |has )?(?:no longer available|been filled|expired|closed)"
    r"|no longer accepting applications|job not found|page not found|halaman tidak ditemukan"
    r"|the requested url was rejected",
    re.IGNORECASE,
)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<script.*?</script>|<style.*?</style>|<[^>]+>", re.IGNORECASE | re.DOTALL)

T = TypeVar("T")


def classify_response(status_code: int, body: str) -> str:
    """'ok', 'dead' or 'unknown' for one fetched apply page."""
    if status_code in (404, 410):
        return "dead"
    text = body or ""
    title = _TITLE_RE.search(text)
    # Only the title and the first part of the visible text: a footer link like
    # "Job not found? Contact us" deep in a live page must not count.
    visible = _TAG_RE.sub(" ", text)
    visible = " ".join(visible.split())[:3000]
    probe = f"{title.group(1) if title else ''} {visible}"
    if _DEAD_TEXT.search(probe):
        return "dead"
    if 200 <= status_code < 400:
        return "ok"
    return "unknown"


def check_url(url: str, timeout: float = SERVE_TIMEOUT_SECONDS) -> str:
    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return "ok"  # mailto: and other non-web apply routes can't be fetched
    try:
        with httpx.Client(
            follow_redirects=True,
            timeout=httpx.Timeout(timeout, connect=min(timeout, 3.0)),
            headers={"User-Agent": _UA, "Accept-Language": "id-ID,id;q=0.9,en;q=0.8"},
        ) as client:
            with client.stream("GET", url) as resp:
                chunks: list[bytes] = []
                size = 0
                for chunk in resp.iter_bytes():
                    chunks.append(chunk)
                    size += len(chunk)
                    if size >= MAX_BODY_BYTES:
                        break
                body = b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")
                return classify_response(resp.status_code, body)
    except Exception as exc:  # timeouts, TLS, DNS, proxy refusals
        logger.debug("link check failed for %s: %s", url, exc)
        return "unknown"


def _needs_check(checked_at: Optional[datetime], now: datetime) -> bool:
    if checked_at is None:
        return True
    if checked_at.tzinfo is None:
        checked_at = checked_at.replace(tzinfo=timezone.utc)
    return now - checked_at > timedelta(hours=RECHECK_HOURS)


def filter_dead_links(
    db,
    items: list[T],
    job_of: Callable[[T], Job],
    *,
    enabled: bool = True,
    timeout: float = SERVE_TIMEOUT_SECONDS,
    checker: Callable[[str, float], str] | None = None,
) -> list[T]:
    """Drop items whose job's apply link is dead, checking stale/unchecked links in parallel.

    ``items`` keeps its order. Jobs whose check doesn't finish within ``timeout`` stay (unknown).
    """
    if not items:
        return items
    alive = [it for it in items if job_of(it).link_status != "dead"]
    if not enabled:
        return alive
    check = checker or check_url
    now = datetime.now(timezone.utc)
    checked = db.link_checked_at([job_of(it).id for it in alive if job_of(it).id is not None])
    todo = [it for it in alive if job_of(it).id is not None and _needs_check(checked.get(job_of(it).id), now)]
    if not todo:
        return alive

    dead_ids: set[int] = set()
    pool = ThreadPoolExecutor(max_workers=min(8, len(todo)))
    futures = {pool.submit(check, job_of(it).apply_url, timeout): job_of(it) for it in todo}
    done, _pending = wait(futures, timeout=timeout + 1.0)
    pool.shutdown(wait=False, cancel_futures=True)
    for fut in done:
        job = futures[fut]
        try:
            status = fut.result()
        except Exception:
            status = "unknown"
        db.set_link_status(job.id, status)
        job.link_status = status
        if status == "dead":
            dead_ids.add(job.id)
            logger.info("Hiding job %s (%s @ %s): dead apply link %s", job.id, job.title, job.company, job.apply_url)
    return [it for it in alive if job_of(it).id not in dead_ids]


def check_pool_links(db, limit: int = 400, checker: Callable[[str, float], str] | None = None) -> dict[str, int]:
    """Background sweep over the active pool. Returns counts per verdict."""
    check = checker or check_url
    jobs = db.list_jobs_for_link_check(limit=limit, max_age_hours=RECHECK_HOURS)
    counts = {"ok": 0, "dead": 0, "unknown": 0}
    if not jobs:
        return counts
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=12) as pool:
        for job, status in zip(jobs, pool.map(lambda j: check(j.apply_url, POOL_TIMEOUT_SECONDS), jobs)):
            db.set_link_status(job.id, status)
            counts[status] = counts.get(status, 0) + 1
    logger.info("Apply-link sweep: %s in %.0fs", counts, time.monotonic() - started)
    return counts
