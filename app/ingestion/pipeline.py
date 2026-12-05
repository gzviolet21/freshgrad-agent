from __future__ import annotations

import argparse
import asyncio
import logging
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from app.ai.classifier import enrich_and_classify_job
from app.ai.client import AIClient
from app.config import Settings, get_settings
from app.db import Database
from app.ingestion.ats import fetch_all_live_ats_jobs
from app.ingestion.dedup import dedupe_jobs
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
    by_country: dict[str, int] = field(default_factory=dict)
    by_source: dict[str, int] = field(default_factory=dict)


def ingest_jobs(
    db: Database,
    ai: AIClient,
    raw_jobs: list,
) -> IngestSummary:
    """Dedupe, classify (strict 0-2 YOE full-time), embed, and upsert jobs.

    Cross-source duplicates are merged *before* classification so the classifier and
    embedding see the richest description, and we don't pay to embed copies.
    Duplicates of rows already in the DB are merged by ``Database.upsert_job``.
    """
    accepted = 0
    inserted = 0
    updated = 0
    countries: Counter[str] = Counter()
    sources: Counter[str] = Counter()

    unique_jobs, deduped = dedupe_jobs(raw_jobs)
    if deduped:
        logger.info("Dedup: collapsed %d duplicate postings in this batch", deduped)

    for job in unique_jobs:
        enriched = enrich_and_classify_job(job, ai, use_llm=False)
        if not enriched.is_fresh_grad:
            continue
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
        demand_roles = db.list_active_target_roles(limit=8)
        if demand_roles:
            logger.info("Demand-driven ingestion roles: %s", demand_roles)
        live = await fetch_all_live_ats_jobs(settings=settings, extra_queries=demand_roles)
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
