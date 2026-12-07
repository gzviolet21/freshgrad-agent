"""Read-only dry run of the new resolver on every promoter-sourced production row (no DB writes)."""
import asyncio, sqlite3
from collections import Counter, defaultdict
import httpx
from app.db import Database
from app.ingestion.apply_backfill import PROMOTER_URL_NEEDLES, _Retry, resolve_job
from app.ingestion.id_portals import _HEADERS

conn = sqlite3.connect("file:/data/freshgrad.db?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
likes = " OR ".join(f"apply_url LIKE '%{h}%' OR source_url LIKE '%{h}%'" for h in PROMOTER_URL_NEEDLES)
rows = conn.execute(f"SELECT * FROM jobs WHERE is_fresh_grad = 1 AND ({likes}) ORDER BY id DESC").fetchall()
jobs = [Database._row_to_job(None, r) for r in rows]
print("promoter-sourced live rows:", len(jobs))

async def main():
    by = defaultdict(Counter)
    sem = asyncio.Semaphore(3)
    async with httpx.AsyncClient(timeout=15, headers=_HEADERS, follow_redirects=False) as c:
        async def one(j):
            async with sem:
                try:
                    return j, *(await resolve_job(c, j, delay=0.3))
                except _Retry as e:
                    return j, "retry", str(e), ""
        res = await asyncio.gather(*(one(j) for j in jobs))
    for j, kind, url, email in res:
        src = j.source.split(":")[0]
        before = "post" if any(h in j.apply_url for h in PROMOTER_URL_NEEDLES) else "mailto" if j.apply_url.startswith("mailto:") else "direct"
        by[src][f"{before}->{kind}"] += 1
        by["ALL"][kind] += 1
        print(f"{src:10s} {j.id:5d} {j.company[:38]:38s} {before:6s} -> {kind:12s} {url[:110]}")
    print("\n== dry-run outcome ==")
    for k, v in by.items():
        print(k, dict(v))

asyncio.run(main())
