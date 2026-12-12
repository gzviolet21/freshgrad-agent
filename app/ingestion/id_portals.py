"""Quota-free Indonesian regional & national job portals (Jabodetabek + Solo/Jogja + Nationwide).

All four portals were live-verified HTTP 200 with zero Cloudflare WAF:
  1. Loker.id       — city pages (`/lokasi-pekerjaan/{city}`) + nationwide industry pages
                      (`/lowongan-kerja/{category}`) + Schema.org `JobPosting` JSON-LD.
                      Loker.id answers HTTP 429 to bursts, so requests are paced and the
                      whole sweep stops after repeated 429s (see ``_PoliteFetcher``).
  2. Lokerjogja.id  — `/lowongan/` listings + Schema.org `JobPosting` JSON-LD (DIY & Soloraya)
  3. Disnakerja.com — WP REST JSON API (`/wp-json/wp/v2/posts`) — corporate/FMCG/manufacturing/BUMN
  4. LokerBUMN.com  — WP REST JSON API (`/wp-json/wp/v2/posts`) — BUMN, banking & energy recruitments
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

import httpx

from app.ai.classifier import extract_skills_from_text
from app.ai.id_extract import extract_deadline, extract_salary_text, format_salary_range
from app.ingestion.apply_links import email_apply_url, find_direct_apply
from app.ingestion.ats import _strip_html
from app.ingestion.source_utils import (
    is_indonesia_location,
    parse_iso_datetime,
    passes_fresh_grad_prefilter,
    title_is_excluded,
)
from app.models import Job

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html, */*",
}

LOKER_ID_BASE = "https://www.loker.id"
LOKERJOGJA_BASE = "https://www.lokerjogja.id"
DISNAKERJA_WP_URL = "https://www.disnakerja.com/wp-json/wp/v2/posts"
LOKERBUMN_WP_URL = "https://www.lokerbumn.com/wp-json/wp/v2/posts"
BURSAKERJA_WP_URL = "https://bursakerjadepnaker.com/wp-json/wp/v2/posts"

# Jabodetabek first (most users), then Solo/Jogja, then the other big regional job markets.
# Every slug below was live-checked (HTTP 200 with job links) on 2026-12-06; note Loker.id
# uses ``bandung-kota`` (``bandung`` is a 404).
DEFAULT_LOKER_ID_CITIES: tuple[str, ...] = (
    "jakarta",
    "bekasi",
    "tangerang",
    "tangerang-selatan",
    "bogor",
    "depok",
    "cikarang",
    "karawang",
    "yogyakarta",
    "surakarta",
    "semarang",
    "bandung-kota",
    "surabaya",
    "sidoarjo",
    "malang",
    "serang",
    "medan",
    "palembang",
    "pekanbaru",
    "batam",
    "bandar-lampung",
    "balikpapan",
    "samarinda",
    "banjarmasin",
    "pontianak",
    "makassar",
    "denpasar",
)
# Loker.id cities that get the full per-city detail budget; the rest get a smaller one.
_LOKER_ID_PRIORITY_CITIES = frozenset(
    {"jakarta", "bekasi", "tangerang", "tangerang-selatan", "bogor", "depok", "cikarang", "karawang",
     "yogyakarta", "surakarta"}
)

# Nationwide industry pages (``/lowongan-kerja/{slug}``), all live-checked 2026-12-06.
# Restaurant / hotel / beauty / senior-exec / sales-heavy categories are left out on purpose.
DEFAULT_LOKER_ID_CATEGORIES: tuple[str, ...] = (
    "human-resources",
    "akuntansi-keuangan",
    "perbankan-jasa-finansial",
    "asuransi",
    "hukum-keamanan",
    "transportation-logistics",
    "teknik",
    "konstruksi-dan-bangunan",
    "pabrik-dan-manufaktur",
    "pertambangan-dan-energi",
    "kesehatan-dan-kedokteran",
    "research-development",
    "information-technology",
    "administrasi",
    "pemasaran",
    "agrikultur",
    "pendidikan-pelatihan",
    "seni-multimedia-komunikasi",
)

# Manual / frontline / domestic roles that clutter regional Indonesian boards for D3/S1 fresh grads.
_MANUAL_TITLE_RE = re.compile(
    r"\b(operator|driver|sopir|supir|kurir|courier|satpam|security|cleaning|cleaner|"
    r"office\s*boy|ob|helper|waiter|waitress|pramusaji|pramuniaga|crew|barista|cook|baker|"
    r"juru\s*masak|koki|tukang|buruh|kuli|kenek|gudang|picker|packer|packing|loader|"
    r"spg|spb|sales\s*promotion|kasir|cashier|housekeeping|room\s*attendant|steward|"
    r"penjahit|jahit|asisten\s*rumah\s*tangga|\bart\b|baby\s*sitter|pengasuh|cuci\s*mobil|"
    r"mekanik\s*motor|montir|capster|terapis|therapist|penjaga\s*toko|jaga\s*toko)\b",
    re.IGNORECASE,
)
# A manual-sounding word next to one of these is an office / professional role:
# "Admin Gudang", "Inventory Analyst", "Physiotherapist", "Terapis Wicara".
_WHITE_COLLAR_QUALIFIER_RE = re.compile(
    r"\b(admin|administrasi|administration|analyst|analis|engineer|planner|controller|"
    r"specialist|accounting|akuntan|apoteker|pharmacist)\b|"
    r"\b(physio|physical|occupational|speech|respiratory)\s*therapist\b|"
    r"\b(fisio)?terapis\s+(wicara|okupasi)\b|\bfisioterapis\b",
    re.IGNORECASE,
)
_NON_FULLTIME_RE = re.compile(r"\b(part[\s-]*time|intern|internship|magang|freelance|daily\s*worker|volunteer)\b", re.I)
_DEGREE_RE = re.compile(r"\b(d-?3|d-?4|diploma|s-?1|sarjana|bachelor'?s?|strata\s*1|fresh\s*grad)\b", re.I)
_SMA_ONLY_RE = re.compile(r"\b(sma|smk|slta|smp|sd|high\s*school)\b", re.I)
_LDJSON_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.S | re.I,
)
_NON_JOB_WP_RE = re.compile(
    r"\b(cara\s+membuat|tips\s+|panduan|medical\s+check\s+up|kartu\s+kuning|skck|contoh\s+cv)\b",
    re.I,
)
_KNOWN_ID_CITIES_RE = re.compile(
    r"\b(jakarta(?:\s+(?:selatan|pusat|barat|timur|utara))?|jabodetabek|bogor|depok|tangerang|bekasi|"
    r"cikarang|karawang|cilegon|serang|bandung|cimahi|cirebon|surabaya|sidoarjo|gresik|pasuruan|kediri|jember|"
    r"semarang|salatiga|kudus|purwokerto|tegal|"
    r"yogyakarta|jogja|sleman|bantul|surakarta|solo|sukoharjo|karanganyar|boyolali|klaten|"
    r"malang|medan|makassar|balikpapan|palembang|batam|bali|denpasar|"
    r"pekanbaru|padang|jambi|lampung|bandar\s+lampung|pontianak|samarinda|banjarmasin|"
    r"manado|kendari|palu|ambon|jayapura|kupang|mataram|cirebon|tegal|kudus|purwokerto|"
    r"kediri|pasuruan|mojokerto|jember|morowali|weda|halmahera|lombok|salatiga)\b",
    re.I,
)


def is_manual_title(title: str) -> bool:
    """Manual / frontline title, unless an office qualifier makes it professional ("Admin Gudang")."""
    return bool(_MANUAL_TITLE_RE.search(title or "")) and not _WHITE_COLLAR_QUALIFIER_RE.search(title or "")


def _is_white_collar_fresh_grad(title: str, description: str, edu_text: str = "") -> bool:
    if not title or title_is_excluded(title):
        return False
    if is_manual_title(title):
        return False
    if _NON_FULLTIME_RE.search(title):
        return False
    # Reject SMA/SMK-only postings when no D3/S1/fresh-grad requirement is mentioned.
    combined_edu = f"{edu_text} {description[:1200]}"
    if _SMA_ONLY_RE.search(edu_text) and not _DEGREE_RE.search(combined_edu):
        return False
    return passes_fresh_grad_prefilter(title, description)


def extract_jobposting_jsonld(html_text: str) -> list[dict[str, Any]]:
    """Extract Schema.org JobPosting JSON-LD dicts (tolerating raw newlines inside strings)."""
    found: list[dict[str, Any]] = []
    for match in _LDJSON_RE.finditer(html_text or ""):
        raw = match.group(1).strip()
        if not raw:
            continue
        try:
            data = json.loads(raw, strict=False)
        except Exception:
            continue
        candidates: list[Any] = []
        if isinstance(data, list):
            candidates.extend(data)
        elif isinstance(data, dict):
            if isinstance(data.get("@graph"), list):
                candidates.extend(data["@graph"])
            else:
                candidates.append(data)
        for item in candidates:
            if not isinstance(item, dict):
                continue
            typ = item.get("@type")
            if typ == "JobPosting" or (isinstance(typ, list) and "JobPosting" in typ):
                found.append(item)
    return found


def _jsonld_location(item: dict[str, Any], fallback_location: str) -> str:
    loc = item.get("jobLocation")
    if isinstance(loc, list):
        loc = loc[0] if loc else {}
    addr = loc.get("address") if isinstance(loc, dict) else {}
    if isinstance(addr, str):
        return addr.strip() or fallback_location
    if isinstance(addr, dict):
        parts = [
            str(addr.get("addressLocality") or "").strip(),
            str(addr.get("addressRegion") or "").strip(),
        ]
        parts = [p for p in parts if p]
        if parts:
            loc_text = ", ".join(parts)
            return loc_text if "indonesia" in loc_text.lower() else f"{loc_text}, Indonesia"
    return fallback_location


def _jsonld_salary(item: dict[str, Any]) -> str:
    sal = item.get("baseSalary")
    if not isinstance(sal, dict):
        return ""
    val = sal.get("value")
    if isinstance(val, dict):
        lo = val.get("minValue")
        hi = val.get("maxValue")
        single = val.get("value")
        try:
            if lo and hi:
                return format_salary_range(int(float(lo)), int(float(hi)))
            if single:
                return format_salary_range(int(float(single)), int(float(single)))
        except (TypeError, ValueError):
            return ""
    return ""


def _jsonld_experience_months(val: Any) -> Optional[int]:
    """``experienceRequirements.monthsOfExperience`` (Loker.id sends it as a number)."""
    items = val if isinstance(val, list) else [val]
    months: list[int] = []
    for it in items:
        if isinstance(it, dict) and it.get("monthsOfExperience") not in (None, ""):
            try:
                months.append(int(float(it["monthsOfExperience"])))
            except (TypeError, ValueError):
                continue
    return max(months) if months else None


def _jsonld_text_field(val: Any) -> str:
    if isinstance(val, str):
        return _strip_html(val)
    if isinstance(val, list):
        return " ".join(_jsonld_text_field(v) for v in val if v)
    if isinstance(val, dict):
        return " ".join(str(v) for v in val.values() if isinstance(v, str))
    return ""


def jobposting_jsonld_to_job(
    item: dict[str, Any],
    *,
    source: str,
    apply_url: str,
    fallback_location: str,
    max_age_days: int = 45,
    now: Optional[datetime] = None,
) -> Optional[Job]:
    """Normalize a Schema.org JobPosting JSON-LD object into a fresh-grad Job."""
    title = html.unescape(str(item.get("title") or "")).strip()
    if not title or not apply_url:
        return None

    emp_type = _jsonld_text_field(item.get("employmentType")).lower()
    if emp_type and any(w in emp_type for w in ("part", "intern", "temp", "volunteer", "freelance")):
        return None

    posted_at = parse_iso_datetime(item.get("datePosted"))
    ref = now or datetime.now(timezone.utc)
    if posted_at is not None and max_age_days > 0 and (ref - posted_at) > timedelta(days=max_age_days):
        return None

    deadline_at = parse_iso_datetime(item.get("validThrough"))
    if deadline_at is not None and deadline_at < ref:
        return None

    org = item.get("hiringOrganization")
    company = html.unescape(str(org.get("name") if isinstance(org, dict) else (org or ""))).strip() or "Employer"
    location = _jsonld_location(item, fallback_location)
    if not is_indonesia_location(location):
        return None

    edu_text = _jsonld_text_field(item.get("educationRequirements"))
    exp_raw = item.get("experienceRequirements")
    exp_months = _jsonld_experience_months(exp_raw)
    if exp_months is not None and exp_months > 24:
        return None
    exp_text = _jsonld_text_field(exp_raw) if not isinstance(exp_raw, dict) else ""
    if exp_months:
        # Spell it out so the classifier's YOE parser sees the structured requirement.
        exp_text = f"{exp_text} Pengalaman minimal {max(1, round(exp_months / 12))} tahun.".strip()
    desc_parts = [
        _strip_html(str(item.get("description") or "")),
        _jsonld_text_field(item.get("responsibilities")),
        _jsonld_text_field(item.get("qualifications")),
        exp_text,
        edu_text,
    ]
    description = "\n".join(p for p in desc_parts if p).strip()
    if not _is_white_collar_fresh_grad(title, description, edu_text=edu_text):
        return None

    salary_text = _jsonld_salary(item) or extract_salary_text(description)
    if deadline_at is None:
        deadline_at = extract_deadline(description, now=posted_at or ref)

    ident = item.get("identifier")
    ext_id = ""
    if isinstance(ident, dict):
        ext_id = str(ident.get("value") or "").strip()
    elif ident:
        ext_id = str(ident).strip()
    if not ext_id:
        ext_id = apply_url.rstrip("/").rsplit("/", 1)[-1]

    skills = extract_skills_from_text(f"{title} {description} {_jsonld_text_field(item.get('skills'))}")
    page_url = apply_url
    direct = find_direct_apply(
        "\n".join(str(item.get(k) or "") for k in ("description", "applicationContact", "url")),
        page_url=page_url,
        company=company,
    )
    mailto, hr_email = ("", "") if direct else email_apply_url(description, title=title)
    return Job(
        external_id=ext_id[:120],
        source=source,
        title=title,
        company=company,
        location=location,
        country="Indonesia",
        is_remote="remote" in f"{title} {location} {emp_type}".lower(),
        min_yoe=0,
        max_yoe=2,
        salary_text=salary_text,
        posted_at=posted_at,
        deadline_at=deadline_at,
        apply_url=direct.url if direct else (mailto or page_url),
        source_url=page_url,
        recruiter_contact=hr_email,
        description_text=(description or f"{title} at {company} ({location}).")[:6000],
        skills_required=skills[:12],
    )


# ── 1. Loker.id ──────────────────────────────────────────────────────────


def extract_loker_id_links(html_text: str) -> list[str]:
    """Extract unique relative .html job detail URLs from a Loker.id city listing page."""
    rels = re.findall(r'href="(/[^"#?]+\.html)"', html_text or "")
    seen: set[str] = set()
    urls: list[str] = []
    for rel in rels:
        if rel.count("/") < 2 or rel in seen:
            continue
        # Skip obvious manual-labor URL slugs before spending a detail fetch.
        slug = rel.rsplit("/", 1)[-1].replace("-", " ")
        if is_manual_title(slug) or _NON_FULLTIME_RE.search(slug):
            continue
        seen.add(rel)
        urls.append(f"{LOKER_ID_BASE}{rel}")
    return urls


class _PoliteFetcher:
    """Paced GETs for boards that rate-limit bursts (Loker.id answers HTTP 429).

    At most ``concurrency`` requests in flight, ``delay`` seconds between request starts,
    one retry per URL after a 429, and after ``max_429`` rate-limit answers the rest of
    the sweep is skipped (returns ``""``) instead of hammering the site.
    """

    def __init__(self, client: httpx.AsyncClient, *, concurrency: int = 3, delay: float = 0.35, max_429: int = 4):
        self._client = client
        self._sem = asyncio.Semaphore(concurrency)
        self._delay = delay
        self._lock = asyncio.Lock()
        self._max_429 = max_429
        self.rate_limited = 0

    @property
    def tripped(self) -> bool:
        return self.rate_limited >= self._max_429

    async def get(self, url: str) -> str:
        for attempt in range(2):
            if self.tripped:
                return ""
            async with self._sem:
                if self._delay > 0:
                    async with self._lock:
                        await asyncio.sleep(self._delay)
                if self.tripped:
                    return ""
                try:
                    r = await self._client.get(url)
                except Exception:
                    return ""
            if r.status_code == 200:
                return r.text
            if r.status_code != 429:
                return ""
            self.rate_limited += 1
            if attempt == 0 and not self.tripped:
                await asyncio.sleep(max(self._delay, 0.01) * 8)
        return ""


async def fetch_loker_id_jobs(
    cities: Iterable[str] = DEFAULT_LOKER_ID_CITIES,
    *,
    categories: Iterable[str] = (),
    max_pages: int = 2,
    max_details_per_city: int = 16,
    max_details_per_regional_city: int = 6,
    max_details_per_category: int = 8,
    request_delay: float = 0.3,
    timeout: float = 10.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch fresh-grad white-collar jobs from Loker.id city pages and nationwide industry pages.

    Jabodetabek + Solo/Jogja cities get ``max_details_per_city`` detail fetches (and
    ``max_pages`` listing pages); other regional cities get one listing page and
    ``max_details_per_regional_city``; each industry category gets one listing page and
    ``max_details_per_category``. A job URL seen on several listings is fetched once.
    """
    now = datetime.now(timezone.utc)
    cities = tuple(cities)
    categories = tuple(categories)

    # (source, fallback location, listing urls, detail budget)
    plans: list[tuple[str, str, list[str], int]] = []
    for city in cities:
        priority = city in _LOKER_ID_PRIORITY_CITIES
        pages = max_pages if priority else 1
        urls = [f"{LOKER_ID_BASE}/lokasi-pekerjaan/{city}"] + [
            f"{LOKER_ID_BASE}/lokasi-pekerjaan/{city}/page/{p}" for p in range(2, pages + 1)
        ]
        label = city.replace("-kota", "").replace("-", " ").title()
        plans.append(
            (f"lokerid:{city}", f"{label}, Indonesia", urls,
             max_details_per_city if priority else max_details_per_regional_city)
        )
    for cat in categories:
        plans.append((f"lokerid:{cat}", "Indonesia", [f"{LOKER_ID_BASE}/lowongan-kerja/{cat}"], max_details_per_category))

    jobs: list[Job] = []
    try:
        async with httpx.AsyncClient(
            timeout=timeout, headers=_HEADERS, follow_redirects=True, transport=transport
        ) as client:
            fetcher = _PoliteFetcher(client, delay=request_delay)
            listing_urls = list(dict.fromkeys(u for plan in plans for u in plan[2]))
            listing_html = dict(zip(listing_urls, await asyncio.gather(*(fetcher.get(u) for u in listing_urls))))

            # Assign each detail URL to the first plan (city before category) that lists it.
            claimed: set[str] = set()
            detail_plan: list[tuple[str, str, str]] = []  # (url, source, fallback_loc)
            for source, fallback_loc, urls, budget in plans:
                links: list[str] = []
                for u in urls:
                    for link in extract_loker_id_links(listing_html.get(u, "")):
                        if link not in claimed and link not in links:
                            links.append(link)
                for link in links[:budget]:
                    claimed.add(link)
                    detail_plan.append((link, source, fallback_loc))

            detail_htmls = await asyncio.gather(*(fetcher.get(u) for u, _, _ in detail_plan))
            for (url, source, fallback_loc), d_html in zip(detail_plan, detail_htmls):
                if not d_html:
                    continue
                for jp in extract_jobposting_jsonld(d_html):
                    job = jobposting_jsonld_to_job(
                        jp, source=source, apply_url=url, fallback_location=fallback_loc, now=now
                    )
                    if job:
                        jobs.append(job)
                        break
            if fetcher.tripped:
                logger.warning("Loker.id rate-limited us (%d x HTTP 429); sweep cut short.", fetcher.rate_limited)
    except Exception as exc:
        logger.warning("Loker.id fetch failed: %s", exc)
    logger.info("Loker.id: %d fresh-grad candidate roles fetched", len(jobs))
    return jobs


# ── 2. Lokerjogja.id ─────────────────────────────────────────────────────


def extract_lokerjogja_links(html_text: str) -> list[str]:
    """Extract unique /lowongan/... detail links from Lokerjogja listing pages."""
    raw = re.findall(r'href="(https://www\.lokerjogja\.id/lowongan/[^"#?]+)"', html_text or "")
    seen: set[str] = set()
    urls: list[str] = []
    for url in raw:
        norm = url.rstrip("/") + "/"
        if norm in seen or norm.endswith("/lowongan/"):
            continue
        slug = norm.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
        if is_manual_title(slug) or _NON_FULLTIME_RE.search(slug):
            continue
        seen.add(norm)
        urls.append(norm)
    return urls


async def fetch_lokerjogja_jobs(
    *,
    max_pages: int = 3,
    max_details: int = 30,
    timeout: float = 10.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch fresh-grad white-collar jobs in Yogyakarta / Sleman / Bantul / Solo from Lokerjogja.id."""
    sem = asyncio.Semaphore(6)
    now = datetime.now(timezone.utc)

    async def _get(client: httpx.AsyncClient, url: str) -> str:
        async with sem:
            try:
                r = await client.get(url)
                return r.text if r.status_code == 200 else ""
            except Exception:
                return ""

    jobs: list[Job] = []
    try:
        async with httpx.AsyncClient(
            timeout=timeout, headers=_HEADERS, follow_redirects=True, transport=transport
        ) as client:
            list_urls = [f"{LOKERJOGJA_BASE}/"] + [
                f"{LOKERJOGJA_BASE}/page/{p}/" for p in range(2, max_pages + 1)
            ]
            pages = await asyncio.gather(*(_get(client, u) for u in list_urls))
            links: list[str] = []
            seen: set[str] = set()
            for page_html in pages:
                for link in extract_lokerjogja_links(page_html):
                    if link not in seen:
                        seen.add(link)
                        links.append(link)

            detail_htmls = await asyncio.gather(*(_get(client, u) for u in links[:max_details]))
            for url, d_html in zip(links[:max_details], detail_htmls):
                if not d_html:
                    continue
                for jp in extract_jobposting_jsonld(d_html):
                    job = jobposting_jsonld_to_job(
                        jp,
                        source="lokerjogja:id",
                        apply_url=url,
                        fallback_location="Yogyakarta, Indonesia",
                        now=now,
                    )
                    if job:
                        jobs.append(job)
                        break
    except Exception as exc:
        logger.warning("Lokerjogja fetch failed: %s", exc)
    logger.info("Lokerjogja.id: %d fresh-grad candidate roles fetched", len(jobs))
    return jobs


# ── 3. Disnakerja.com & LokerBUMN.com (WP REST JSON APIs) ────────────────


# A WP post's own title is often just the company ("PT Tempo Scan Pacific Tbk"); the
# positions sit in the body as headings / bold lines ("Marketing Administration Staff",
# "1. QC Staff") or as "Posisi: ..." text. A card without a role name can't be trusted.
_POSITION_BLOCK_RE = re.compile(
    r"<(h[2-5])\b[^>]*>(.*?)</\1\s*>"
    r"|<(p|li)\b[^>]*>\s*(?:<span\b[^>]*>\s*)?<(strong|b)\b[^>]*>(.*?)</\4\s*>\s*(?:</span>\s*)?:?\s*</\3\s*>",
    re.I | re.S,
)
_POSITION_TEXT_RE = re.compile(
    r"(?:\bposisi|\bposition|\bjabatan|\bformasi)(?:\s+yang\s+dibutuhkan)?\s*(?:sebagai\s+)?[:\-–]\s*([^\n.;]{3,70})",
    re.I,
)
_ROLE_WORD_RE = re.compile(
    r"\b(?:staff?|officer|engineer|engineering|admin|administra(?:si|tion|tor)|analyst|analis|specialist|"
    r"executive|assistant|asisten|trainee|programmer|developer|accountant|akuntan|accounting|apoteker|"
    r"pharmacist|perawat|nurse|bidan|operator|technician|teknisi|designer|desainer|coordinator|koordinator|"
    r"sales|marketing|cashier|kasir|drafter|surveyor|inspector|auditor|consultant|representative|associate|"
    r"clerk|supervisor|leader|crew|helper|driver|guru|teacher|dokter|doctor|programmer|researcher|"
    r"scientist|chemist|planner|ppic|qc|qa|hse|k3|hrd?|recruiter|legal|finance|tax|pajak|"
    r"customer service|cs|telemarketing|copywriter|editor|writer|content|frontliner|teller|collector|"
    r"management trainee|odp|mt|development program|graduate program)\b",
    re.I,
)
_NOT_POSITION_RE = re.compile(
    r"\b(?:kualifikasi|persyaratan|syarat|requirements?|qualifications?|deskripsi|description|tanggung\s+jawab|"
    r"responsibilit|job\s*desc|benefits?|fasilitas|cara\s+(?:melamar|mendaftar|daftar)|how\s+to\s+apply|"
    r"tentang|about|profil|informasi|info\b|catatan|note|perhatian|batas|deadline|"
    r"pendaftaran|dokumen|berkas|lowongan\s+kerja|loker\b|rekrutmen|penerimaan|tahapan|seleksi|jadwal|"
    r"gaji|salary|keterangan|ketentuan|disclaimer|waspada|penipuan|daftar\s+di|apply\s+now|klik)\b",
    re.I,
)
_POSITION_PREFIX_RE = re.compile(r"^\s*(?:\(?\d{1,2}[.)]|[-–•*]|posisi\s*\d*\s*[:\-–]?)\s*", re.I)
MAX_POSITIONS_PER_POST = 6


def _clean_position(raw: str) -> str:
    text = " ".join(html.unescape(_strip_html(raw)).split())
    text = _POSITION_PREFIX_RE.sub("", text)
    text = re.sub(r"\s*\((?:kode|code)[^)]*\)\s*$", "", text, flags=re.I)
    return text.strip(" :–-|")


def _looks_like_position(text: str, company: str) -> bool:
    if not (3 <= len(text) <= 70) or len(text.split()) > 9:
        return False
    if _NOT_POSITION_RE.search(text) or not _ROLE_WORD_RE.search(text):
        return False
    low = text.lower()
    comp = (company or "").lower()
    return not (comp and (low == comp or low in comp))


def extract_wp_positions(body_html: str, company: str = "") -> list[tuple[str, str]]:
    """``[(position_title, section_text)]`` found in a promoter post body, in order.

    ``section_text`` is the plain text from that position's heading up to the next one
    (its own requirements), so each position can be judged and matched on its own.
    """
    if not body_html:
        return []
    marks: list[tuple[int, int, str]] = []
    for m in _POSITION_BLOCK_RE.finditer(body_html):
        title = _clean_position(m.group(2) if m.group(1) else m.group(5))
        if _looks_like_position(title, company):
            marks.append((m.start(), m.end(), title))
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    if marks:
        for i, (start, end, title) in enumerate(marks):
            if title.lower() in seen:
                continue
            seen.add(title.lower())
            stop = marks[i + 1][0] if i + 1 < len(marks) else len(body_html)
            out.append((title, html.unescape(_strip_html(body_html[end:stop]))))
        return out[:MAX_POSITIONS_PER_POST]
    text = html.unescape(_strip_html(body_html))
    for m in _POSITION_TEXT_RE.finditer(text):
        for part in re.split(r"\s*(?:,|/|\bdan\b|&)\s*", m.group(1)):
            title = _clean_position(part)
            if _looks_like_position(title, company) and title.lower() not in seen:
                seen.add(title.lower())
                out.append((title, ""))
    return out[:MAX_POSITIONS_PER_POST]


def wp_post_to_jobs(
    post: dict[str, Any],
    *,
    source: str,
    max_age_days: int = 30,
    now: Optional[datetime] = None,
    fresh_grad_category_ids: Iterable[int] = (),
    excluded_category_ids: Iterable[int] = (),
    full_time_category_ids: Iterable[int] = (),
) -> list[Job]:
    """Normalize a Disnakerja / LokerBUMN WordPress JSON post into fresh-grad Jobs.

    One Job per position named in the body (``extract_wp_positions``), titled with the
    position, not the post title (which is often just the company). The first position
    keeps ``external_id = post id`` so re-ingesting fixes rows stored before the split;
    the others get ``"{post id}-{n}"``. A post with no recognisable position keeps its own
    title (the matcher hides cards whose title is only the company name).

    ``fresh_grad_category_ids``: the portal's own "fresh graduate" / MT / ODP categories;
    a post tagged with one sets ``Job.fresh_grad_hint`` (like Kalibrr's flag).
    ``excluded_category_ids``: internship / part-time / freelance categories; a post in one
    is dropped unless it is also in a fresh-grad or ``full_time_category_ids`` category
    (Disnakerja files multi-position posts under both "internship" and "full-time").
    """
    raw_title = html.unescape(_strip_html((post.get("title") or {}).get("rendered") or "")).strip()
    link = str(post.get("link") or "").strip()
    post_id = post.get("id")
    if not raw_title or not link or post_id is None:
        return []
    if _NON_JOB_WP_RE.search(raw_title):
        return []
    post_cats = {c for c in (post.get("categories") or []) if isinstance(c, int)}
    excluded = set(excluded_category_ids)
    fresh_cats = set(fresh_grad_category_ids)
    keep = fresh_cats | set(full_time_category_ids)
    if excluded and post_cats & excluded and not (post_cats & keep):
        return []

    posted_at = parse_iso_datetime(post.get("date_gmt") or post.get("date"))
    ref = now or datetime.now(timezone.utc)
    if posted_at is not None and max_age_days > 0 and (ref - posted_at) > timedelta(days=max_age_days):
        return []

    body_html = (post.get("content") or {}).get("rendered") or ""
    description = html.unescape(_strip_html(body_html))
    if not description:
        return []

    # Disnakerja titles are often company names ("PT Yamazaki Indonesia"); LokerBUMN titles
    # start with "Rekrutmen ..." or "Lowongan Kerja ...".
    company = re.sub(
        r"^(?:info\s+)?(?:lowongan\s+kerja|rekrutmen|penerimaan)\s+",
        "",
        raw_title,
        flags=re.I,
    ).strip() or raw_title

    deadline_at = extract_deadline(description, now=posted_at or ref)
    if deadline_at is not None and deadline_at < ref:
        return []

    positions = extract_wp_positions(body_html, company)
    if positions:
        first_heading = description.find(positions[0][0])
        intro = description[: first_heading if first_heading > 0 else 0][:600].strip()
    else:
        positions, intro = [(raw_title, "")], ""

    direct = find_direct_apply(body_html, page_url=link, company=company)
    jobs: list[Job] = []
    for n, (title, section) in enumerate(positions):
        role_text = f"{intro}\n\n{title}\n{section}".strip() if section else description
        if not _is_white_collar_fresh_grad(title, role_text):
            continue
        cities = list(
            dict.fromkeys(m.group(1).title() for m in _KNOWN_ID_CITIES_RE.finditer(f"{title} {role_text[:2500]} {description[:2500]}"))
        )
        location = f"{', '.join(cities[:2])}, Indonesia" if cities else "Indonesia"
        mailto, hr_email = ("", "") if direct else email_apply_url(description, title=title)
        jobs.append(
            Job(
                external_id=str(post_id) if n == 0 else f"{post_id}-{n}",
                source=source,
                title=title[:160],
                company=company[:120],
                location=location,
                country="Indonesia",
                is_remote="remote" in role_text[:1500].lower(),
                min_yoe=0,
                max_yoe=2,
                salary_text=extract_salary_text(role_text) or extract_salary_text(description),
                posted_at=posted_at,
                deadline_at=deadline_at,
                apply_url=direct.url if direct else (mailto or link),
                source_url=link,
                recruiter_contact=hr_email,
                description_text=role_text[:6000],
                skills_required=extract_skills_from_text(f"{title} {role_text}")[:12],
                fresh_grad_hint=bool(post_cats & fresh_cats),
            )
        )
    return jobs


def wp_post_to_job(post: dict[str, Any], **kwargs: Any) -> Optional[Job]:
    """First Job of ``wp_post_to_jobs`` (kept for callers that want one card per post)."""
    jobs = wp_post_to_jobs(post, **kwargs)
    return jobs[0] if jobs else None


@dataclass(frozen=True)
class WPPortal:
    """One WordPress job portal and the category feeds worth reading on each run."""

    source: str
    url: str
    # WP category ids pulled in addition to the latest-posts feed (industries / fresh grad).
    feed_category_ids: tuple[int, ...] = ()
    fresh_grad_category_ids: tuple[int, ...] = ()
    excluded_category_ids: tuple[int, ...] = ()
    full_time_category_ids: tuple[int, ...] = ()


# Category ids read from each site's /wp-json/wp/v2/categories on 2026-12-06.
DISNAKERJA = WPPortal(
    source="disnakerja:id",
    url=DISNAKERJA_WP_URL,
    # fresh-graduate 12, management-trainee 18, kesehatan 16, manufaktur 25, mining 4,
    # oil-gas 35, palm-oil 29, pertanian 32, teknik 8, ekonomi-dan-bisnis 11,
    # sosial-dan-humaniora 21, komputer-dan-teknologi 17, matematika-ipa-mipa 19
    feed_category_ids=(12, 18, 16, 25, 4, 35, 29, 32, 8, 11, 21, 17, 19),
    fresh_grad_category_ids=(12, 18),
    excluded_category_ids=(13, 37, 61, 69),  # internship, mahasiswa, part-time, freelance
    full_time_category_ids=(2,),
)
LOKERBUMN = WPPortal(
    source="lokerbumn:id",
    url=LOKERBUMN_WP_URL,
    # fresh-graduate 483, management-trainee 1490, officer-development-program 2648,
    # migas 2674, pertambangan 2654, bumn-group 2675
    feed_category_ids=(483, 1490, 2648, 2674, 2654, 2675),
    fresh_grad_category_ids=(483, 1490, 2648),
    excluded_category_ids=(1457,),  # loker-magang
)
# Added by Track 1 (205f23e); category ids not mapped yet, so only the latest-posts feed.
BURSAKERJA = WPPortal(source="bursakerja:id", url=BURSAKERJA_WP_URL)
DEFAULT_WP_PORTALS: tuple[WPPortal, ...] = (DISNAKERJA, LOKERBUMN, BURSAKERJA)


async def fetch_wp_id_portal_jobs(
    *,
    per_page: int = 25,
    latest_pages: int = 2,
    per_category: int = 15,
    portals: Iterable[WPPortal] = DEFAULT_WP_PORTALS,
    timeout: float = 12.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> list[Job]:
    """Fetch fresh corporate/BUMN Indonesian vacancies from Disnakerja, LokerBUMN and BursaKerjaDepnaker.

    Each portal: ``latest_pages`` pages of the newest posts plus ``per_category`` newest
    posts from every industry / fresh-grad category in ``feed_category_ids`` (so a quiet
    industry like healthcare or palm oil is not crowded out by the daily FMCG flood).
    """
    now = datetime.now(timezone.utc)
    sem = asyncio.Semaphore(4)

    async def _feed(client: httpx.AsyncClient, portal: WPPortal, params: dict[str, Any]) -> list[dict[str, Any]]:
        async with sem:
            try:
                r = await client.get(portal.url, params=params)
                if r.status_code != 200:
                    return []
                items = r.json()
                return [it for it in items if isinstance(it, dict)] if isinstance(items, list) else []
            except Exception as exc:
                logger.debug("WP portal %s fetch failed: %s", portal.source, exc)
                return []

    jobs: list[Job] = []
    try:
        async with httpx.AsyncClient(
            timeout=timeout, headers=_HEADERS, follow_redirects=True, transport=transport
        ) as client:
            calls: list[tuple[WPPortal, Any]] = []
            for portal in portals:
                for page in range(1, max(1, latest_pages) + 1):
                    calls.append((portal, _feed(client, portal, {"per_page": per_page, "page": page})))
                for cat in portal.feed_category_ids:
                    calls.append((portal, _feed(client, portal, {"per_page": per_category, "categories": cat})))
            results = await asyncio.gather(*(c for _, c in calls))
        seen: set[tuple[str, Any]] = set()
        for (portal, _), items in zip(calls, results):
            for it in items:
                key = (portal.source, it.get("id"))
                if key in seen:
                    continue
                seen.add(key)
                jobs.extend(
                    wp_post_to_jobs(
                        it,
                        source=portal.source,
                        now=now,
                        fresh_grad_category_ids=portal.fresh_grad_category_ids,
                        excluded_category_ids=portal.excluded_category_ids,
                        full_time_category_ids=portal.full_time_category_ids,
                    )
                )
    except Exception as exc:
        logger.warning("WP ID portals fetch failed: %s", exc)
    logger.info("Disnakerja + LokerBUMN: %d fresh-grad candidate roles fetched", len(jobs))
    return jobs


__all__ = [
    "DEFAULT_LOKER_ID_CATEGORIES",
    "DEFAULT_LOKER_ID_CITIES",
    "DEFAULT_WP_PORTALS",
    "WPPortal",
    "is_manual_title",
    "extract_jobposting_jsonld",
    "extract_loker_id_links",
    "extract_lokerjogja_links",
    "fetch_loker_id_jobs",
    "fetch_lokerjogja_jobs",
    "fetch_wp_id_portal_jobs",
    "jobposting_jsonld_to_job",
    "extract_wp_positions",
    "wp_post_to_job",
    "wp_post_to_jobs",
]
