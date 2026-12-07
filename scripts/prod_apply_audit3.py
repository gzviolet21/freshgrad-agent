"""Read-only: what does Disnakerja's APPLY NOW (/download/) page contain? + Jooble reachability."""
import asyncio, re, sqlite3
from collections import Counter
import httpx
from app.ingestion.id_portals import _HEADERS
from app.ingestion.apply_links import find_direct_apply, email_apply_url, is_promoter_url

conn = sqlite3.connect("file:/data/freshgrad.db?mode=ro", uri=True)
rows = conn.execute(
    "SELECT id, company, title, apply_url, source_url, source FROM jobs WHERE is_fresh_grad=1 AND source LIKE 'disnakerja:%' ORDER BY id DESC LIMIT 25"
).fetchall()
jooble = conn.execute("SELECT apply_url FROM jobs WHERE source LIKE 'jooble:%' ORDER BY id DESC LIMIT 3").fetchall()

async def main():
    out = Counter()
    async with httpx.AsyncClient(timeout=20, headers=_HEADERS) as c:
        for i, (jid, company, title, apply_url, source_url, src) in enumerate(rows):
            post = source_url or apply_url
            url = post.rstrip("/") + "/download/"
            await asyncio.sleep(0.4)
            try:
                r = await c.get(url, follow_redirects=False)
            except Exception as e:
                print(f"\n## {jid} {company[:40]} ERR {e!r}"); out["err"] += 1; continue
            loc = r.headers.get("location", "")
            body = r.text
            d = find_direct_apply(body, page_url=post, company=company)
            m, em = email_apply_url(re.sub(r"<[^>]+>", " ", body), title=title)
            kind = "redirect" if loc else ("direct" if d else "email" if m else "none")
            out[kind] += 1
            print(f"\n## {jid} {company[:45]} | now={apply_url[:60]} | /download/ HTTP {r.status_code} loc={loc[:200]}")
            if d: print(f"   direct -> {d.kind} {d.score} {d.url[:200]}")
            if m: print(f"   email  -> {em}")
            if i < 4 or kind == "none":
                # show main content area of the download page
                mm = re.search(r'(<div[^>]+class="[^"]*(?:entry-content|download|gmr-download)[^"]*".*?)(?:<footer|dlpro-banner-aftercontent)', body, re.S | re.I)
                seg = mm.group(1) if mm else body
                links = [(h, re.sub(r"<[^>]+>|\s+", " ", t).strip()[:60]) for h, t in re.findall(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', seg, re.S)]
                links = [l for l in links if l[0].startswith("http") and not is_promoter_url(l[0]) and not re.search(r"facebook|twitter|t\.me|whatsapp|linkedin\.com/(company|share)|tiktok|instagram|play\.google|googlesyndication", l[0])]
                print("   ext links:", links[:12])
                for kw in ("in-single-download", "Lamar", "apply", "Apply", "mailto", "http-equiv", "window.location", "countdown"):
                    for x in list(re.finditer(re.escape(kw), body))[:2]:
                        print(f"   KW[{kw}]:", re.sub(r"\s+", " ", body[max(0, x.start()-150): x.start()+350])[:500])
        print("\n== /download/ outcome ==", dict(out))
        for (u,) in jooble:
            try:
                r = await c.get(u, follow_redirects=False)
                print("jooble", u[:80], r.status_code, r.headers.get("location", "")[:150], len(r.text))
            except Exception as e:
                print("jooble", u[:80], "ERR", repr(e))

asyncio.run(main())
