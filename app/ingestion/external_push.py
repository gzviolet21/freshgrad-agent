"""External ingestion runner that scrapes IP-sensitive boards and pushes to ShareLok.

Designed to run from GitHub Actions (or any off-VM worker) so LinkedIn and
JobStreet scraping never competes with the ``e2-micro`` VM's 700 MB RAM limit
or datacenter IP reputation:

  python -m app.ingestion.external_push --sources linkedin,jobstreet
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
from typing import Optional, Sequence

import httpx

from app.ingestion.dedup import dedupe_jobs
from app.ingestion.indeed import fetch_indeed_id_jobs
from app.ingestion.jobstreet import fetch_jobstreet_id_jobs
from app.ingestion.linkedin import DEFAULT_LINKEDIN_QUERIES, fetch_linkedin_id_jobs
from app.models import Job

logger = logging.getLogger(__name__)


async def push_jobs_to_server(
    base_url: str,
    admin_token: str,
    jobs: Sequence[Job],
    *,
    source_prefix: str = "",
    batch_size: int = 25,
    timeout: float = 180.0,
    max_retries: int = 2,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> dict[str, int]:
    """POST normalized Job objects in small chunks to ``POST /api/ingest/jobs``."""
    totals = {
        "fetched": 0,
        "accepted_fresh_grad": 0,
        "inserted": 0,
        "updated": 0,
    }
    if not jobs:
        return totals

    endpoint = f"{base_url.rstrip('/')}/api/ingest/jobs"
    headers = {
        "Authorization": f"Bearer {admin_token.strip()}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=timeout, headers=headers, transport=transport) as client:
        for i in range(0, len(jobs), batch_size):
            chunk = jobs[i : i + batch_size]
            payload = {
                "jobs": [j.model_dump(mode="json") for j in chunk],
                "source_prefix": source_prefix if i == 0 else "",
            }
            resp: Optional[httpx.Response] = None
            for attempt in range(1, max_retries + 2):
                try:
                    resp = await client.post(endpoint, json=payload)
                    if resp.status_code in (502, 503, 504) and attempt <= max_retries:
                        await asyncio.sleep(3.0 * attempt)
                        continue
                    resp.raise_for_status()
                    break
                except (httpx.ReadTimeout, httpx.ConnectError):
                    if attempt > max_retries:
                        raise
                    await asyncio.sleep(3.0 * attempt)
            assert resp is not None
            data = resp.json()
            for key in totals:
                totals[key] += int(data.get(key, 0))
    return totals


async def fetch_demand_terms(
    base_url: str,
    admin_token: str,
    *,
    timeout: float = 20.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[str]:
    """Role keywords users actually hold, from ``GET /api/demand``; ``[]`` on any failure."""
    if not base_url.strip() or not admin_token.strip():
        return []
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            resp = await client.get(
                f"{base_url.rstrip('/')}/api/demand",
                headers={"Authorization": f"Bearer {admin_token.strip()}"},
            )
        if resp.status_code != 200:
            logger.warning("Demand terms unavailable (HTTP %s); using default queries.", resp.status_code)
            return []
        roles = resp.json().get("roles") or []
        return [str(r).strip() for r in roles if str(r).strip()]
    except Exception as exc:  # never fail a scrape over demand terms
        logger.warning("Demand terms unavailable (%s); using default queries.", type(exc).__name__)
        return []


def linkedin_queries_with_demand(
    demand_terms: Sequence[str], max_extra: int = 6
) -> list[tuple[str, str]]:
    """Default LinkedIn queries plus one nationwide search per demanded role (deduped)."""
    queries = list(DEFAULT_LINKEDIN_QUERIES)
    seen = {kw.lower() for kw, _ in queries}
    added = 0
    for term in demand_terms:
        key = term.lower()
        if key in seen:
            continue
        seen.add(key)
        queries.append((term, "Indonesia"))
        added += 1
        if added >= max_extra:
            break
    return queries


async def collect_external_jobs(sources: Sequence[str], demand_terms: Sequence[str] = ()) -> list[Job]:
    """Fetch from the requested external sources concurrently and dedupe in-batch."""
    normalized = {s.strip().lower() for s in sources if s.strip()}
    tasks = []
    if "linkedin" in normalized:
        tasks.append(fetch_linkedin_id_jobs(queries=linkedin_queries_with_demand(demand_terms)))
    if "jobstreet" in normalized:
        tasks.append(fetch_jobstreet_id_jobs(demand_terms=demand_terms))
    if "indeed" in normalized:
        tasks.append(fetch_indeed_id_jobs(demand_terms=demand_terms))
    if not tasks:
        return []

    batches = await asyncio.gather(*tasks, return_exceptions=True)
    raw: list[Job] = []
    for batch in batches:
        if isinstance(batch, list):
            raw.extend(batch)
        else:
            logger.warning("External source error: %s", batch)

    unique, deduped = dedupe_jobs(raw)
    if deduped:
        logger.info("External push dedup: collapsed %d duplicate postings", deduped)
    return unique


async def _cli_main() -> None:
    parser = argparse.ArgumentParser(description="Fetch external ID job boards and push to ShareLok.")
    parser.add_argument(
        "--sources",
        default="linkedin,jobstreet,indeed",
        help="Comma-separated sources to fetch: linkedin,jobstreet,indeed",
    )
    parser.add_argument(
        "--url",
        default=os.getenv("SHARELOK_BASE_URL", ""),
        help="Target ShareLok base URL (defaults to SHARELOK_BASE_URL env var)",
    )
    parser.add_argument(
        "--token",
        default=os.getenv("ADMIN_API_TOKEN", ""),
        help="Admin bearer token (defaults to ADMIN_API_TOKEN env var)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Fetch and print counts without pushing")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    sources = [s.strip().lower() for s in args.sources.split(",") if s.strip()]
    # Logs of this runner can be public: print only how many demand terms were used.
    demand_terms = await fetch_demand_terms(args.url, args.token)
    print(f"Demand-driven searches: {len(demand_terms)} role keywords from ShareLok users")
    jobs = await collect_external_jobs(sources, demand_terms)
    print(f"Collected {len(jobs)} unique candidate jobs from {sources}")

    if args.dry_run:
        return
    if not args.url.strip() or not args.token.strip():
        raise SystemExit("SHARELOK_BASE_URL and ADMIN_API_TOKEN are required unless --dry-run is set.")

    prefix = f"{sources[0]}:" if len(sources) == 1 else "external:"
    summary = await push_jobs_to_server(args.url, args.token, jobs, source_prefix=prefix)
    print(f"Push summary: {summary}")


if __name__ == "__main__":
    asyncio.run(_cli_main())
