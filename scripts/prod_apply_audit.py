"""Read-only production audit of aggregator apply links (run inside sharelok-app)."""
import asyncio, html, json, re, sqlite3, sys
from collections import Counter, defaultdict

import httpx

from app.ingestion.apply_links import email_apply_url, find_direct_apply, is_promoter_url
from app.ingestion.ats import _strip_html
from app.ingestion.id_portals import _HEADERS, DEFAULT_WP_PORTALS, extract_jobposting_jsonld

DB = "file:/data/freshgrad.db?mode=ro"
conn = sqlite3.connect(DB, uri=True)
conn.row_factory = sqlite3.Row

print("== scheduled_task_runs ==")
for r in conn.execute("SELECT * FROM scheduled_task_runs"):
    print(dict(r))

print("== apply-link state by source (live fresh-grad rows) ==")
rows = conn.execute(
    "SELECT id, source, external_id, title, company, apply_url, source_url, recruiter_contact, created_at, last_seen_at "
    "FROM jobs WHERE is_fresh_grad = 1"
).fetchall()
stats = defaultdict(Counter)
for r in rows:
    src = r["source"].split(":")[0]
    a, s = r["apply_url"], r["source_url"] or ""
    if a.startswith("mailto:"):
        k = "mailto"
    elif is_promoter_url(a):
        k = "promoter_unchecked" if not s else "promoter_checked"
    elif s:
        k = "direct_from_aggregator"
    else:
        k = "direct_source"
    stats[src][k] += 1
    stats["ALL"][k] += 1
for src in sorted(stats, key=lambda x: -sum(stats[x].values())):
    print(f"{src:16s} total={sum(stats[src].values()):5d} {dict(stats[src])}")

print("== specific jobs ==")
for r in conn.execute(
    "SELECT id, source, external_id, title, company, apply_url, source_url, recruiter_contact, created_at, last_seen_at FROM jobs "
    "WHERE company LIKE '%Merauke%' OR company LIKE '%Darya%' OR company LIKE '%Indolakto%'"
):
    print(dict(r))

# Live test of the rules on real promoter posts (no DB writes).
promo = [r for r in rows if is_promoter_url(r["apply_url"])]
promo.sort(key=lambda r: -r["id"])
wp = {p.source: p.url for p in DEFAULT_WP_PORTALS}
sample = promo[: int(sys.argv[1]) if len(sys.argv) > 1 else 40]


async def fetch(client, r):
    try:
        if r["source"] in wp and str(r["external_id"]).isdigit():
            resp = await client.get(f"{wp[r['source']]}/{r['external_id']}", params={"_fields": "content,link"})
            if resp.status_code != 200:
                return r, f"HTTP {resp.status_code}", ""
            return r, "ok", str((resp.json().get("content") or {}).get("rendered") or "")
        resp = await client.get(r["apply_url"])
        if resp.status_code != 200:
            return r, f"HTTP {resp.status_code}", ""
        items = extract_jobposting_jsonld(resp.text)
        body = "\n".join(str(i.get(k) or "") for i in items for k in ("description", "applicationContact", "url"))
        # Also keep the raw page so we can see links outside JSON-LD.
        return r, "ok", body + "\n<!--PAGE-->\n" + resp.text
    except Exception as e:
        return r, f"ERR {type(e).__name__}", ""


async def main():
    sem = asyncio.Semaphore(3)
    async with httpx.AsyncClient(timeout=15, headers=_HEADERS, follow_redirects=True) as client:
        async def one(r):
            async with sem:
                await asyncio.sleep(0.3)
                return await fetch(client, r)
        res = await asyncio.gather(*(one(r) for r in sample))
    outcome = Counter()
    for r, status, body in res:
        page_part = ""
        if "<!--PAGE-->" in body:
            body, page_part = body.split("<!--PAGE-->", 1)
        d = find_direct_apply(body, page_url=r["apply_url"], company=r["company"]) if body else None
        text = html.unescape(_strip_html(body)) if body else ""
        m, e = email_apply_url(text, title=r["title"]) if not d else ("", "")
        kind = "fetch_fail" if status != "ok" else ("direct" if d else "email" if m else "none")
        outcome[(r["source"].split(":")[0], kind)] += 1
        print(f"\n--- [{kind}] {r['source']} id={r['id']} {r['company'][:50]} | {r['apply_url']} | {status}")
        if d:
            print(f"    -> {d.kind} {d.score} {d.url}")
        elif m:
            print(f"    -> {m}")
        else:
            links = re.findall(r'href=["\']([^"\']+)["\']', body)
            ext = [l for l in links if not is_promoter_url(l)][:15]
            print("    body links:", ext)
            tail = re.sub(r"\s+", " ", text)[-700:]
            print("    body tail:", tail)
            if page_part:
                plinks = re.findall(r'href=["\'](https?://[^"\']+)["\']', page_part)
                plinks = [l for l in dict.fromkeys(plinks) if not is_promoter_url(l)][:25]
                print("    page ext links:", plinks)
    print("\n== live rule test outcome ==")
    for k, v in sorted(outcome.items()):
        print(k, v)

asyncio.run(main())
