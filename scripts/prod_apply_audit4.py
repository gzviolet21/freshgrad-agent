"""Read-only: resolve Disnakerja /download/?link=N apply buttons to the real target."""
import asyncio, re, sqlite3, html
from collections import Counter
import httpx
from app.ingestion.id_portals import _HEADERS
from app.ingestion.apply_links import is_promoter_url

conn = sqlite3.connect("file:/data/freshgrad.db?mode=ro", uri=True)
rows = conn.execute(
    "SELECT id, company, apply_url, source_url FROM jobs WHERE is_fresh_grad=1 AND source LIKE 'disnakerja:%' "
    "AND apply_url LIKE '%disnakerja.com%' ORDER BY id DESC"
).fetchall()
print("disnakerja rows still on the post:", len(rows))

async def main():
    out = Counter(); hosts = Counter(); nlinks = Counter()
    async with httpx.AsyncClient(timeout=20, headers=_HEADERS) as c:
        for jid, company, apply_url, source_url in rows[:40]:
            post = (source_url or apply_url).rstrip("/")
            await asyncio.sleep(0.4)
            try:
                r = await c.get(post + "/download/")
            except Exception as e:
                out["err"] += 1; print(jid, "ERR", e); continue
            if r.status_code != 200:
                out[f"download_{r.status_code}"] += 1; print(jid, company[:40], "download", r.status_code, r.headers.get("location", "")[:120]); continue
            items = re.findall(r'<a href="([^"]*?/download/\?link=\d+)"[^>]*>(.*?)</a>', r.text)
            nlinks[len(items)] += 1
            targets = []
            for href, label in items[:6]:
                u = href if href.startswith("http") else "https://www.disnakerja.com" + href
                await asyncio.sleep(0.3)
                try:
                    rr = await c.get(u, follow_redirects=False)
                except Exception as e:
                    targets.append(("ERR", repr(e)[:60])); continue
                loc = rr.headers.get("location", "")
                if not loc:
                    m = re.search(r'http-equiv=["\']refresh["\'][^>]*url=([^"\'>]+)', rr.text, re.I) or re.search(r'window\.location(?:\.href)?\s*=\s*["\']([^"\']+)', rr.text)
                    loc = ("META " + m.group(1)) if m else f"(no redirect, HTTP {rr.status_code}, len {len(rr.text)})"
                targets.append((html.unescape(re.sub(r"<[^>]+>", "", label)).strip()[:50], loc[:220]))
            kinds = set()
            for _, loc in targets:
                l = loc.replace("META ", "")
                if l.startswith("mailto:"): kinds.add("mailto")
                elif l.startswith("http") and not is_promoter_url(l):
                    kinds.add("external"); hosts[re.sub(r"^https?://(www\.)?", "", l).split("/")[0]] += 1
                else: kinds.add("other")
            k = "external" if "external" in kinds else "mailto" if "mailto" in kinds else "nothing" if not targets else "other"
            out[k] += 1
            print(f"\n## {jid} {company[:50]} [{k}] {len(items)} link(s)")
            for t in targets: print("   ", t)
    print("\n== outcome ==", dict(out)); print("links per post:", dict(nlinks)); print("hosts:", hosts.most_common(30))

asyncio.run(main())
