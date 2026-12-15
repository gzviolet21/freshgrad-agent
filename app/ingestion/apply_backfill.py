"""Resolve the most direct apply link for promoter-sourced jobs against the live site.

Runs after every ingestion, for up to ``limit`` jobs that still open a promoter post
(Disnakerja, LokerBUMN, ...) or only an email found in it, and that were never
checked (``jobs.apply_checked_at`` NULL). For each job, in order:

1. the post body (WP ``/posts/{id}?_fields=content`` or Loker.id/Lokerjogja JSON-LD)
   through ``find_direct_apply`` (careers page / ATS / form linked in the text);
2. the promoter's own APPLY NOW button: ``{post}/download/`` lists one
   ``/download/?link=N`` per position and each of those pages JS-redirects to the
   employer's form or careers page (verified on production data 2026-12-07: this is
   where Disnakerja keeps the link for most posts, never in the post body);
3. an HR email in the post (``mailto:``);
4. otherwise the post itself.

A checked job is stamped and never fetched again; network errors retry next run.
Re-ingesting the same post later can't downgrade the link: ``merge_jobs`` keeps the
higher ``apply_url_score``.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from urllib.parse import urlparse
from collections import Counter
from datetime import datetime, timezone
from typing import Optional

import httpx

from app.db import Database
from app.ingestion.apply_links import (
    email_apply_url,
    extract_download_links,
    extract_redirect_target,
    classify_apply_url,
    find_direct_apply,
)
from app.ingestion.ats import _strip_html
from app.ingestion.id_portals import (
    _HEADERS,
    DEFAULT_WP_PORTALS,
    extract_jobposting_jsonld,
)
from app.models import Job

logger = logging.getLogger(__name__)

PROMOTER_URL_NEEDLES: tuple[str, ...] = (
    "disnakerja.com", "lokerbumn.com", "bursakerjadepnaker.com", "loker.id/", "lokerjogja.id",
)
_WP_URL_BY_SOURCE = {p.source: p.url for p in DEFAULT_WP_PORTALS}
MAX_BUTTONS = 4
# Links resolved before this time could be a plain company page picked from the post
# body ("Divisi Distribusi"); those rows are resolved once more with the current rules.
WEAK_LINK_RECHECK_BEFORE = "2026-12-12T13:00:00+00:00"
# Until 2026-12-15 a resolved Google Form (docs.google.com/forms) tied with the promoter
# post in ``apply_url_score``, so the next ingest of the post put the post back while the
# row stayed checked (Agrinas "Staf Human Capital": Lamar opened Disnakerja). Rows still on
# the post that were checked before this task first ran are resolved once more.
REVERTED_RECHECK_TASK = "apply_recheck_reverted_forms_v1"


def is_weak_apply_link(url: str, job: Job) -> bool:
    """True for an apply link that today's rules reject: a company profile / division page
    ("/id/info-perusahaan/divisi-distribusi") or a bare homepage. Other unknown hosts
    (e.g. a Lark form behind the APPLY button) are left alone."""
    u = (url or "").strip()
    if not u.lower().startswith(("http://", "https://")) or any(n in u for n in PROMOTER_URL_NEEDLES):
        return False
    kind = classify_apply_url(u, job.company)
    if kind is None:
        return True
    path = (urlparse(u).path or "/").rstrip("/").lower()
    return kind == "company" and path in ("", "/id", "/en", "/home", "/index.html", "/index.php")


def _reverted_recheck_anchor(db: Database) -> str:
    """ISO time of the first run with the one-time recheck (stored, so it never moves)."""
    anchor = db.get_task_last_run(REVERTED_RECHECK_TASK)
    if anchor is None:
        anchor = datetime.now(timezone.utc)
        db.mark_task_run(REVERTED_RECHECK_TASK, anchor)
    return anchor.astimezone(timezone.utc).isoformat()


class _Retry(Exception):
    """Transient fetch problem: leave the job unchecked for the next run."""


async def _get(client: httpx.AsyncClient, url: str, delay: float, **kw) -> httpx.Response:
    if delay > 0:
        await asyncio.sleep(delay)
    try:
        r = await client.get(url, **kw)
    except Exception as exc:
        raise _Retry(str(exc)) from exc
    if r.status_code == 429 or r.status_code >= 500:
        raise _Retry(f"HTTP {r.status_code}")
    return r


async def _fetch_body(client: httpx.AsyncClient, job: Job, page_url: str, delay: float) -> Optional[str]:
    """Post body HTML, or None when the post is gone (404/410)."""
    wp_url = _WP_URL_BY_SOURCE.get(job.source)
    post_id = job.external_id.split("-", 1)[0]  # "{post}-{n}" = n-th position of a multi-role post
    if wp_url and post_id.isdigit():
        r = await _get(client, f"{wp_url}/{post_id}", delay, params={"_fields": "content"}, follow_redirects=True)
        if r.status_code in (404, 410):
            return None
        if r.status_code != 200:
            raise _Retry(f"HTTP {r.status_code}")
        try:
            return str(((r.json() or {}).get("content") or {}).get("rendered") or "")
        except ValueError as exc:
            raise _Retry("bad JSON") from exc
    r = await _get(client, page_url, delay, follow_redirects=True)
    if r.status_code in (404, 410):
        return None
    if r.status_code != 200:
        raise _Retry(f"HTTP {r.status_code}")
    parts = [
        str(item[key])
        for item in extract_jsonld_safe(r.text)
        for key in ("description", "applicationContact", "url")
        if item.get(key)
    ]
    return "\n".join(parts)


def extract_jsonld_safe(text: str) -> list[dict]:
    try:
        return extract_jobposting_jsonld(text)
    except Exception:
        return []


def _label_overlap(label: str, title: str) -> int:
    words = lambda x: {w for w in re.findall(r"[a-z0-9]+", (x or "").lower()) if len(w) > 2}
    return len(words(label) & words(title))


async def _apply_button_target(client: httpx.AsyncClient, page_url: str, delay: float, title: str = "") -> str:
    """Follow the promoter's APPLY NOW button (``{post}/download/``) to the employer link.

    A multi-position post has one button per position, labelled with it: the button whose
    label shares the most words with ``title`` is tried first.
    """
    # No redirect following here: a 302 back to the post means "no apply button".
    r = await _get(client, page_url.rstrip("/") + "/download/", delay)
    if r.status_code in (301, 308) and "/download" in r.headers.get("location", ""):
        r = await _get(client, r.headers["location"], delay)  # http -> https / bare -> www
    if r.status_code != 200:  # 302 back to the post = no button; 404 = other theme
        return ""
    buttons = extract_download_links(r.text, base_url=page_url)
    if title:
        buttons.sort(key=lambda b: -_label_overlap(b[1], title))  # stable: ties keep page order
    for url, _label in buttons[:MAX_BUTTONS]:
        rr = await _get(client, url, delay)
        if rr.status_code != 200:
            continue
        target = extract_redirect_target(rr.text)
        if target:
            return target
    return ""


def _email_fallback(job: Job, body_html: str) -> tuple[str, str]:
    text = html.unescape(_strip_html(body_html)) if body_html else ""
    mailto, email = email_apply_url(text or job.description_text, title=job.title)
    if not mailto and job.apply_url.startswith("mailto:"):
        return job.apply_url, ""
    return mailto, email


def resolve_from_body(job: Job, body_html: str) -> tuple[str, str]:
    """``(apply_url, recruiter_email)`` from the post body alone (no button lookup)."""
    page_url = job.source_url or job.apply_url
    direct = find_direct_apply(body_html, page_url=page_url, company=job.company)
    if direct:
        return direct.url, ""
    mailto, email = _email_fallback(job, body_html)
    return (mailto or page_url), email


async def resolve_job(client: httpx.AsyncClient, job: Job, *, delay: float = 0.3) -> tuple[str, str, str]:
    """``(kind, apply_url, recruiter_email)``; raises ``_Retry`` on transient errors."""
    page_url = job.source_url or job.apply_url
    body = await _fetch_body(client, job, page_url, delay)
    if body is None:
        return "gone", job.apply_url, ""
    direct = find_direct_apply(body, page_url=page_url, company=job.company)
    if direct and direct.kind != "company":
        return "direct", direct.url, ""
    # A plain link to the employer's site is weaker than the post's own APPLY button,
    # which leads to the vacancy itself (e.g. temposcangroup.com/.../marketing-administration-staff).
    target = await _apply_button_target(client, page_url, delay, title=job.title)
    if target:
        return ("email" if target.startswith("mailto:") else "apply_button"), target, ""
    if direct:
        return "direct", direct.url, ""
    mailto, email = _email_fallback(job, body)
    if mailto:
        return "email", mailto, email
    return "aggregator", page_url, ""


async def backfill_direct_apply_links(
    db: Database,
    *,
    limit: int = 150,
    concurrency: int = 2,
    delay: float = 0.5,
    timeout: float = 12.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> dict[str, int]:
    """Resolve up to ``limit`` unchecked promoter jobs. Returns counts by outcome."""
    jobs = db.list_unchecked_promoter_jobs(PROMOTER_URL_NEEDLES, limit=limit)
    if len(jobs) < limit:
        jobs += db.list_promoter_jobs_on_post_checked_before(
            PROMOTER_URL_NEEDLES, _reverted_recheck_anchor(db), limit=limit - len(jobs)
        )
    if len(jobs) < limit:
        jobs += [
            j for j in db.list_promoter_jobs_checked_before(PROMOTER_URL_NEEDLES, WEAK_LINK_RECHECK_BEFORE, limit=limit * 4)
            if is_weak_apply_link(j.apply_url, j)
        ][: limit - len(jobs)]
    if not jobs:
        return {}
    counts: Counter[str] = Counter()
    sem = asyncio.Semaphore(concurrency)

    async with httpx.AsyncClient(
        timeout=timeout, headers=_HEADERS, follow_redirects=False, transport=transport
    ) as client:

        async def _one(job: Job) -> None:
            async with sem:
                try:
                    kind, apply_url, email = await resolve_job(client, job, delay=delay)
                except _Retry as exc:
                    logger.debug("Apply-link backfill retry for %s: %s", job.apply_url, exc)
                    counts["retry"] += 1
                    return
            counts[kind] += 1
            if "closedform" in apply_url:
                counts["closed_google_form"] += 1
            db.set_job_apply_link(
                job.id,
                apply_url=apply_url,
                source_url=job.source_url or (job.apply_url if not job.apply_url.startswith("mailto:") else ""),
                recruiter_contact=email or None,
            )

        await asyncio.gather(*(_one(j) for j in jobs if j.id is not None))

    result = dict(counts)
    logger.info("Apply-link backfill: %s", result)
    return result


__all__ = ["PROMOTER_URL_NEEDLES", "backfill_direct_apply_links", "resolve_from_body", "resolve_job"]
