from __future__ import annotations

import argparse
import asyncio
import logging
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from app.ai.classifier import build_job_embed_text, enrich_and_classify_job
from app.ai.client import AIClient
from app.config import Settings, get_settings
from app.db import Database
from app.ingestion.ats import fetch_all_live_ats_jobs
from app.ingestion.dedup import dedupe_jobs, job_fingerprint
from app.ingestion.seed_sea import get_sea_seed_jobs

logger = logging.getLogger(__name__)


@dataclass
class IngestSummary:
    fetched: int
    accepted_fresh_grad: int
    inserted: int
    updated: int
    seed_cleared: int = 0
    # Raw copies collapsed into another posting inside this batch (same fingerprint).
    deduped_in_batch: int = 0
    embedded_new: int = 0
    reused_cached_embeddings: int = 0
    by_country: dict[str, int] = field(default_factory=dict)
    by_source: dict[str, int] = field(default_factory=dict)


def ingest_jobs(
    db: Database,
    ai: AIClient,
    raw_jobs: list,
) -> IngestSummary:
    """Dedupe, classify (strict 0-2 YOE full-time), batch-embed new jobs, and upsert.

    Cross-source duplicates are merged *before* classification so the classifier and
    embedding see the richest description, and unchanged jobs already in SQLite
    reuse their cached embeddings (saving ~90% of embedding calls on refresh).
    """
    accepted = 0
    inserted = 0
    updated = 0
    reused_cached = 0
    countries: Counter[str] = Counter()
    sources: Counter[str] = Counter()

    unique_jobs, deduped = dedupe_jobs(raw_jobs)
    if deduped:
        logger.info("Dedup: collapsed %d duplicate postings in this batch", deduped)

    # 1. Classify all unique candidates without calling embed yet.
    eligible_jobs = []
    for job in unique_jobs:
        enriched = enrich_and_classify_job(job, ai, use_llm=False, compute_embed=False)
        if not enriched.is_fresh_grad:
            continue
        if not enriched.fingerprint:
            enriched.fingerprint = job_fingerprint(enriched)
        eligible_jobs.append(enriched)

    # 2. Reuse cached embeddings for unchanged existing jobs; batch-embed only new/richer ones.
    cached_by_key, cached_by_fp = db.get_cached_embeddings()
    to_embed = []
    for job in eligible_jobs:
        cached = cached_by_key.get((job.source, job.external_id))
        if cached is None and job.fingerprint:
            cached = cached_by_fp.get(job.fingerprint)
        if cached is not None and len(job.description_text) <= cached[0]:
            job.embedding = cached[1]
            reused_cached += 1
        else:
            to_embed.append(job)

    if to_embed:
        vectors = ai.embed_batch([build_job_embed_text(j) for j in to_embed])
        for job, vec in zip(to_embed, vectors):
            job.embedding = vec

    # 3. Upsert into SQLite.
    for enriched in eligible_jobs:
        accepted += 1
        countries[enriched.country or "SEA"] += 1
        sources[enriched.source.split(":")[0]] += 1
        _, is_new = db.upsert_job(enriched)
        if is_new:
            inserted += 1
        else:
            updated += 1

    summary = IngestSummary(
        fetched=len(raw_jobs),
        accepted_fresh_grad=accepted,
        inserted=inserted,
        updated=updated,
        deduped_in_batch=deduped,
        embedded_new=len(to_embed),
        reused_cached_embeddings=reused_cached,
        by_country=dict(countries),
        by_source=dict(sources),
    )
    logger.info("Ingestion complete: %s", summary)
    return summary


def ingest_seed_jobs(db: Database, ai: AIClient) -> IngestSummary:
    """Ingest the curated SEA fresh-grad seed dataset without requiring an event loop."""
    return ingest_jobs(db, ai, get_sea_seed_jobs())


async def run_ingestion(
    db: Database,
    ai: AIClient,
    *,
    include_seed: bool = True,
    include_live_ats: bool = False,
    clear_seed_on_live: bool = True,
    settings: Optional[Settings] = None,
) -> IngestSummary:
    """Ingest, classify (strict 0-2 YOE full-time), embed, and upsert jobs."""
    raw_jobs = []
    if include_seed:
        raw_jobs.extend(get_sea_seed_jobs())
    if include_live_ats:
        cfg = settings or get_settings()
        demand_roles = db.list_active_target_roles(limit=8)
        if demand_roles:
            logger.info("Demand-driven ingestion roles: %s", demand_roles)

        include_jsearch = True
        last_jsearch = db.get_last_source_seen_at("jsearch:")
        if last_jsearch is not None and cfg.jsearch_interval_hours > 0:
            from datetime import datetime, timedelta, timezone

            age = datetime.now(timezone.utc) - last_jsearch
            if age < timedelta(hours=cfg.jsearch_interval_hours):
                include_jsearch = False
                logger.info(
                    "Skipping JSearch (cooldown %dh active; last run %.1fh ago) — free boards still refreshing.",
                    cfg.jsearch_interval_hours,
                    age.total_seconds() / 3600.0,
                )

        live = await fetch_all_live_ats_jobs(
            settings=cfg,
            extra_queries=demand_roles,
            include_jsearch=include_jsearch,
        )
        raw_jobs.extend(live)

    summary = ingest_jobs(db, ai, raw_jobs)

    if include_live_ats and clear_seed_on_live and summary.accepted_fresh_grad > 0 and not include_seed:
        cleared = db.delete_jobs_by_source("curated_sea")
        summary.seed_cleared = cleared
        if cleared:
            logger.info("Cleared %d demo seed jobs after live ingestion.", cleared)

    return summary


async def _cli_main() -> None:
    parser = argparse.ArgumentParser(description="Run fresh-grad job ingestion.")
    parser.add_argument("--live", action="store_true", help="Fetch live SEA/APAC jobs from ATS & public APIs")
    parser.add_argument("--seed", action="store_true", help="Also include curated SEA seed jobs")
    parser.add_argument("--keep-seed", action="store_true", help="Keep demo seed jobs after live ingestion")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    settings = get_settings()
    db = Database(settings.db_path)
    ai = AIClient(settings)

    use_live = args.live or not args.seed
    summary = await run_ingestion(
        db,
        ai,
        include_seed=args.seed,
        include_live_ats=use_live,
        clear_seed_on_live=not args.keep_seed,
        settings=settings,
    )
    print("\n=== Live SEA Fresh-Grad Ingestion Summary ===")
    print(f"Fetched total       : {summary.fetched}")
    print(f"Verified 0-2 YOE FG : {summary.accepted_fresh_grad}")
    print(f"Deduped in batch    : {summary.deduped_in_batch}")
    print(f"Embedded / Cached   : {summary.embedded_new} / {summary.reused_cached_embeddings}")
    print(f"Inserted / Updated  : {summary.inserted} / {summary.updated}")
    print(f"Demo seed cleared   : {summary.seed_cleared}")
    print(f"By country          : {summary.by_country}")
    print(f"By source           : {summary.by_source}")

    sample_jobs = db.list_unmatched_fresh_grad_jobs(user_id=-1)[:8]
    if sample_jobs:
        print("\nSample live fresh-grad roles:")
        for j in sample_jobs:
            skills = ", ".join(j.skills_required[:5]) or "General"
            print(f"  - [{j.country}] {j.title} @ {j.company} ({skills})")
            print(f"    {j.apply_url}")


if __name__ == "__main__":
    asyncio.run(_cli_main())
