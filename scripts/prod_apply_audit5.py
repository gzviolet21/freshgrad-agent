"""Read-only: what does a /download/?link=N page contain (the real link is in there somewhere)?"""
import asyncio, re
import httpx
from app.ingestion.id_portals import _HEADERS
from app.ingestion.apply_links import is_promoter_url

URLS = [
    "https://www.disnakerja.com/lowongan-kerja-merauke-sugar-group/download/?link=1",
    "https://www.disnakerja.com/pt-darya-varia-laboratoria-tbk/download/?link=1",
    "https://www.disnakerja.com/pt-mitra-talenta-grup-celerates/download/?link=1",
]

async def main():
    async with httpx.AsyncClient(timeout=20, headers={**_HEADERS, "Referer": "https://www.disnakerja.com/"}) as c:
        for u in URLS:
            r = await c.get(u, follow_redirects=False)
            t = r.text
            print(f"\n######## {u} HTTP {r.status_code} len {len(t)} set-cookie={'set-cookie' in r.headers}")
            # all absolute non-promoter URLs anywhere (attrs, scripts, data-*)
            urls = [x for x in dict.fromkeys(re.findall(r'https?://[^\s"\'<>\\)]+', t)) if not is_promoter_url(x)]
            urls = [x for x in urls if not re.search(r"googletag|googlesyndication|google-analytics|gstatic|googleapis|facebook|twitter|t\.me|tiktok|instagram|linkedin\.com/company|schema\.org|w3\.org|gravatar|wp\.com|cloudflare|jquery|fonts|doubleclick|adservice|play\.google|youtube", x)]
            print("  ext urls:", urls[:20])
            for kw in ("link=1", "countdown", "timer", "setTimeout", "data-href", "data-url", "atob(", "base64", "gmr-download", "redirect", "Tunggu", "Please wait", "Mohon tunggu", "Klik", "Lanjut"):
                for x in list(re.finditer(re.escape(kw), t))[:2]:
                    print(f"  KW[{kw}]:", re.sub(r"\s+", " ", t[max(0, x.start()-250): x.start()+450])[:700])
            # also show the main content region around "Link Apply" / "download"
            m = re.search(r'<main.*?</main>', t, re.S)
            if m:
                body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", m.group(0), flags=re.S)
                print("  MAIN text:", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))[:1200])
                print("  MAIN tags with href/onclick/data:", re.findall(r'<[^>]+(?:onclick|data-[a-z]+)=[^>]+>', m.group(0))[:10])

asyncio.run(main())
