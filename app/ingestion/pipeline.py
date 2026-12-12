from __future__ import annotations

import argparse
import asyncio
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from app.ai.classifier import build_job_embed_text, enrich_and_classify_job
from app.ai.client import AIClient
from app.config import Settings, get_settings
from app.db import Database
from app.ingestion.apply_backfill import backfill_direct_apply_links
from app.ingestion.ats import fetch_all_live_ats_jobs
from app.ingestion.dedup import dedupe_jobs, job_fingerprint
from app.ingestion.seed_sea import get_sea_seed_jobs
from app.ingestion.source_utils import api_key_is_set, demand_search_terms, source_is_due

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
    # Aggregator-sourced jobs (``source_url`` set) by how they can be applied to:
    # "<source>:direct" (careers/ATS/form link found), ":email" (HR email only),
    # ":aggregator" (only the repost).
    apply_links: dict[str, int] = field(default_factory=dict)
    # Older promoter-linked rows re-resolved this run (see apply_backfill.py).
    apply_link_backfill: dict[str, int] = field(default_factory=dict)


def apply_link_kind(job) -> str:
    """"direct" | "email" | "aggregator" for an aggregator-sourced job, "" otherwise."""
    if not job.source_url:
        return ""
    if job.apply_url.startswith("mailto:") or (job.apply_url == job.source_url and "@" in (job.recruiter_contact or "")):
        return "email"
    if job.apply_url and job.apply_url != job.source_url:
        return "direct"
    return "aggregator"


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
    link_kinds: Counter[str] = Counter()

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

    # 3. Upsert into SQLite in a single transaction.
    for enriched in eligible_jobs:
        accepted += 1
        countries[enriched.country or "SEA"] += 1
        sources[enriched.source.split(":")[0]] += 1
        kind = apply_link_kind(enriched)
        if kind:
            link_kinds[f"{enriched.source.split(':')[0]}:{kind}"] += 1
    inserted, updated = db.upsert_jobs_batch(eligible_jobs)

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
        apply_links=dict(sorted(link_kinds.items())),
    )
    logger.info("Ingestion complete: %s", summary)
    return summary


def quota_source_configured(prefix: str, cfg: Settings) -> bool:
    """True when a quota-limited source has the key it needs (and is enabled)."""
    if prefix == "jsearch:":
        return api_key_is_set(cfg.rapidapi_key)
    if prefix == "activejobs:":
        return cfg.active_jobs_enabled and api_key_is_set(cfg.rapidapi_key)
    if prefix == "fantastic:":
        return api_key_is_set(cfg.fantastic_jobs_api_key)
    if prefix == "jooble:":
        return cfg.jooble_enabled and api_key_is_set(cfg.jooble_api_key)
    return False


def quota_source_gates(
    db: Database,
    cfg: Settings,
    now: Optional[datetime] = None,
) -> dict[str, bool]:
    """Which quota-limited sources may run now, based on DB-persisted cooldowns.

    Sources without a key are reported as not due, so they never count as "ran".
    """
    intervals = {
        "jsearch:": cfg.jsearch_interval_hours,
        "activejobs:": cfg.active_jobs_interval_hours,
        "fantastic:": cfg.fantastic_jobs_interval_hours,
        "jooble:": cfg.jooble_interval_hours,
    }
    gates: dict[str, bool] = {}
    for prefix, hours in intervals.items():
        if not quota_source_configured(prefix, cfg):
            gates[prefix] = False
            continue
        last = db.get_last_source_seen_at(prefix)
        due = source_is_due(last, hours, now=now)
        if not due and last is not None:
            age_h = ((now or datetime.now(timezone.utc)) - last).total_seconds() / 3600.0
            logger.info("Skipping %s (cooldown %dh active; last run %.1fh ago).", prefix.rstrip(":"), hours, age_h)
        gates[prefix] = due
    return gates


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
        demand_roles = demand_search_terms(db.list_active_target_roles(limit=16), limit=8)
        if demand_roles:
            logger.info("Demand-driven ingestion roles: %s", demand_roles)

        gates = quota_source_gates(db, cfg)
        live = await fetch_all_live_ats_jobs(
            settings=cfg,
            extra_queries=demand_roles,
            include_jsearch=gates["jsearch:"],
            include_active_jobs=gates["activejobs:"],
            include_fantastic=gates["fantastic:"],
            include_jooble=gates["jooble:"],
        )
        # Anchor each called source's cooldown even if it returned nothing keepable
        # (or failed auth), so restarts and empty runs never re-spend its quota.
        for prefix, ran in gates.items():
            if ran:
                db.mark_source_run(prefix)
        raw_jobs.extend(live)

    summary = await asyncio.to_thread(ingest_jobs, db, ai, raw_jobs)

    if include_live_ats and clear_seed_on_live and summary.accepted_fresh_grad > 0 and not include_seed:
        cleared = db.delete_jobs_by_source("curated_sea")
        summary.seed_cleared = cleared
        if cleared:
            logger.info("Cleared %d demo seed jobs after live ingestion.", cleared)

    if include_live_ats:
        try:
            summary.apply_link_backfill = await backfill_direct_apply_links(db)
        except Exception as exc:  # never fail an ingestion run over link upgrades
            logger.warning("Apply-link backfill failed: %s", exc)

    if include_live_ats and summary.accepted_fresh_grad > 0:
        pruned = await asyncio.to_thread(db.prune_stale_jobs, 14)
        if pruned:
            logger.info("Pruned %d stale/expired unmatched jobs.", pruned)

    if include_live_ats and not cfg.jooble_enabled:
        removed_jooble = await asyncio.to_thread(db.delete_unmatched_jobs_by_source_prefix, "jooble:")
        if removed_jooble:
            logger.info("Removed %d unmatched Jooble jobs (jooble_enabled=False).", removed_jooble)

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
    print(f"Apply links         : {summary.apply_links}")

    sample_jobs = db.list_unmatched_fresh_grad_jobs(user_id=-1)[:8]
    if sample_jobs:
        print("\nSample live fresh-grad roles:")
        for j in sample_jobs:
            skills = ", ".join(j.skills_required[:5]) or "General"
            print(f"  - [{j.country}] {j.title} @ {j.company} ({skills})")
            print(f"    {j.apply_url}")


if __name__ == "__main__":
    asyncio.run(_cli_main())
