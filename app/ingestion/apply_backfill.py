"""Upgrade jobs stored before direct-link extraction to their most direct apply link.

Rows ingested before ``source_url`` existed still point at the promoter post
(Disnakerja, LokerBUMN, ...). Their posts often drop out of the feeds we read
(latest pages + categories) before they expire, so the normal re-fetch never
reaches them. Each ingestion run re-reads a few of them:

- WordPress portals: ``GET /wp-json/wp/v2/posts/{id}`` (one small JSON request);
- Loker.id / Lokerjogja: the detail page's JSON-LD description;

then applies the same rules as ingestion (``find_direct_apply`` then HR email).
A checked row gets ``source_url`` set, so it is never fetched again; a network
error leaves it for the next run.
"""

from __future__ import annotations

import asyncio
import html
import logging
from collections import Counter
from typing import Optional

import httpx

from app.db import Database
from app.ingestion.apply_links import email_apply_url, find_direct_apply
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


async def _fetch_body(client: httpx.AsyncClient, job: Job) -> tuple[Optional[str], bool]:
    """Return ``(body_html, gone)``. ``body_html`` None means "try again later"."""
    wp_url = _WP_URL_BY_SOURCE.get(job.source)
    try:
        if wp_url and job.external_id.isdigit():
            r = await client.get(f"{wp_url}/{job.external_id}", params={"_fields": "content"})
            if r.status_code in (404, 410):
                return "", True
            if r.status_code != 200:
                return None, False
            return str(((r.json() or {}).get("content") or {}).get("rendered") or ""), False
        r = await client.get(job.apply_url)
        if r.status_code in (404, 410):
            return "", True
        if r.status_code != 200:
            return None, False
        parts: list[str] = []
        for item in extract_jobposting_jsonld(r.text):
            for key in ("description", "applicationContact", "url"):
                if item.get(key):
                    parts.append(str(item[key]))
        return "\n".join(parts), False
    except Exception as exc:  # network / JSON errors: retry next run
        logger.debug("Apply-link backfill fetch failed for %s: %s", job.apply_url, exc)
        return None, False


def resolve_from_body(job: Job, body_html: str) -> tuple[str, str]:
    """``(apply_url, recruiter_email)`` for a stored promoter job given its post body."""
    page_url = job.apply_url
    direct = find_direct_apply(body_html, page_url=page_url, company=job.company)
    if direct:
        return direct.url, ""
    text = html.unescape(_strip_html(body_html)) if body_html else ""
    mailto, email = email_apply_url(text or job.description_text, title=job.title)
    if not mailto and "@" in (job.recruiter_contact or ""):
        mailto, email = email_apply_url(job.recruiter_contact, title=job.title)
    return (mailto or page_url), email


async def backfill_direct_apply_links(
    db: Database,
    *,
    limit: int = 60,
    concurrency: int = 3,
    delay: float = 0.3,
    timeout: float = 12.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> dict[str, int]:
    """Re-resolve up to ``limit`` old promoter-linked jobs. Returns counts by outcome."""
    jobs = db.list_unchecked_promoter_jobs(PROMOTER_URL_NEEDLES, limit=limit)
    counts: Counter[str] = Counter()
    if not jobs:
        return {}
    sem = asyncio.Semaphore(concurrency)

    async with httpx.AsyncClient(
        timeout=timeout, headers=_HEADERS, follow_redirects=True, transport=transport
    ) as client:

        async def _one(job: Job) -> None:
            async with sem:
                if delay > 0:
                    await asyncio.sleep(delay)
                body, gone = await _fetch_body(client, job)
            if body is None:
                counts["retry"] += 1
                return
            apply_url, email = resolve_from_body(job, body) if not gone else (job.apply_url, "")
            kind = "gone" if gone else (
                "email" if apply_url.startswith("mailto:") else "direct" if apply_url != job.apply_url else "aggregator"
            )
            counts[kind] += 1
            db.set_job_apply_link(
                job.id,
                apply_url=apply_url,
                source_url=job.apply_url,
                recruiter_contact=email or None,
            )

        await asyncio.gather(*(_one(j) for j in jobs if j.id is not None))

    result = dict(counts)
    logger.info("Apply-link backfill: %s", result)
    return result


__all__ = ["PROMOTER_URL_NEEDLES", "backfill_direct_apply_links", "resolve_from_body"]
