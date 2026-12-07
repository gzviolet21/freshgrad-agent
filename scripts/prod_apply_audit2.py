"""Read-only: where does Disnakerja put the apply link? Inspect raw WP JSON + page HTML."""
import asyncio, json, re, html as H
import httpx
from app.ingestion.id_portals import _HEADERS
from app.ingestion.apply_links import is_promoter_url

IDS = ["10521", "10957", "39191"]  # Merauke, Darya-Varia, Indolakto (control)
API = "https://www.disnakerja.com/wp-json/wp/v2/posts"

async def main():
    async with httpx.AsyncClient(timeout=20, headers=_HEADERS, follow_redirects=True) as c:
        latest = (await c.get(API, params={"per_page": 4, "_fields": "id"})).json()
        ids = IDS + [str(x["id"]) for x in latest]
        for pid in ids:
            r = await c.get(f"{API}/{pid}")
            print(f"\n######## post {pid} HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            j = r.json()
            print("keys:", sorted(j.keys()))
            for k, v in j.items():
                if k in ("content", "excerpt", "_links", "guid", "yoast_head", "yoast_head_json"):
                    continue
                s = json.dumps(v, ensure_ascii=False)
                if "http" in s or "@" in s or k in ("meta", "acf", "type", "template", "format", "class_list"):
                    print(f"  {k}: {s[:600]}")
            content = j["content"]["rendered"]
            print("  content len:", len(content), "| tail:", re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", content)))[-200:])
            link = j["link"]
            p = await c.get(link)
            page = p.text
            print("  page HTTP", p.status_code, "len", len(page))
            # Every non-promoter link with anchor text + context
            for m in re.finditer(r"<a\b([^>]*)>(.*?)</a>", page, re.S | re.I):
                attrs, text = m.group(1), re.sub(r"<[^>]+>|\s+", " ", m.group(2)).strip()
                href = re.search(r'href=["\']([^"\']+)', attrs)
                href = href.group(1) if href else ""
                low = (href + " " + text + " " + attrs).lower()
                if (href.startswith("http") and not is_promoter_url(href)) or re.search(r"lamar|apply|daftar|kirim|lowongan ini", low):
                    if any(s in href for s in ("facebook", "twitter", "instagram", "t.me", "whatsapp", "play.google", "linkedin.com/share", "pinterest")):
                        continue
                    print(f"  A: href={href[:200]} | text={text[:80]} | attrs={attrs.strip()[:160]}")
            for kw in ("How to apply", "Cara Melamar", "Cara melamar", "Lamar", "Apply", "apply_url", "application", "data-url", "onclick"):
                for m in list(re.finditer(re.escape(kw), page))[:3]:
                    snip = re.sub(r"\s+", " ", page[max(0, m.start()-200): m.start()+400])
                    print(f"  KW[{kw}]: {snip[:600]}")

asyncio.run(main())
