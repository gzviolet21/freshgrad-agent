"""Karirhub (Kemnaker RI) fetcher — the Ministry of Manpower's national job catalogue.

Karirhub aggregates ~18k Indonesian vacancies (direct employer posts plus partner
boards such as Glints TapLoker, Kitalulus, Toploker, HiredToday) behind a public,
unauthenticated JSON API used by karirhub.kemnaker.go.id itself:

  * List  : GET https://api.kemnaker.go.id/karirhub/catalogue/v1/industrial-vacancies
            ?limit=<n>&page=<p>[&keyword=<text>]   → {"meta": {...}, "data": [...]}
  * Detail: GET https://api.kemnaker.go.id/karirhub/catalogue/v1/vacancies/{id}
            → {"data": {...}} with description, qualification, min_year_experience,
              min_education, status and the employer profile.

API quirks (verified 2026-12):
  * The list returns **expired postings** too (~80% of a page) and ignores sort/filter
    params (`sort`, `job_type_id`, `education_id`, `search` are silently ignored; only
    `keyword` works). We filter client-side on `expires_at` (epoch seconds, 00:00 WIB of
    the expiry date) and `job_type_name` ("Full time", "Contract", "Part time", "Internship").
  * The list has no description / YOE; education is an opaque `education_id` (mapped
    below from `GET /v1/educations`). So we prefilter on list fields and only fetch the
    detail endpoint for survivors.
  * Web page for a vacancy: https://karirhub.kemnaker.go.id/lowongan-dalam-negeri/lowongan/{slug}-{id}
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from app.ai.classifier import _SENIOR_TITLE_RE, extract_skills_from_text, required_yoe_from_text
from app.ai.id_extract import format_salary_range
from app.ingestion.ats import _strip_html
from app.models import Job

logger = logging.getLogger(__name__)

KARIRHUB_API_BASE = "https://api.kemnaker.go.id/karirhub/catalogue/v1"
KARIRHUB_LIST_URL = f"{KARIRHUB_API_BASE}/industrial-vacancies"
KARIRHUB_DETAIL_URL = f"{KARIRHUB_API_BASE}/vacancies/{{id}}"
KARIRHUB_WEB_JOB_URL = "https://karirhub.kemnaker.go.id/lowongan-dalam-negeri/lowongan/{slug}-{id}"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}

# `GET /v1/educations` → id: (name, level). Level 40 = Diploma, 50 = Sarjana/Profesi.
EDUCATION_LEVELS: dict[str, tuple[str, int]] = {
    "e617d67b-37e4-475c-bb31-424a7f565bd4": ("Tidak Tamat SD/Tidak Sekolah", 0),
    "6b758b0f-a045-4615-8133-2b47d687d306": ("SD atau Sederajat", 10),
    "26b5b956-e56b-454a-8d4b-fe8a8b2535c7": ("SMP atau Sederajat", 20),
    "8520de4a-e87e-4b18-a12a-aa6fb19c9a09": ("SMA atau Sederajat", 30),
    "d006b166-5592-498a-b1a0-c1058dbcbd86": ("SMK", 30),
    "3064e1a1-84db-4f2a-b519-1789702666bd": ("Diploma", 40),
    "540b065f-71fa-41c2-9e70-351003a60f8b": ("Profesi", 50),
    "d9c9b6f2-6ee9-4ec7-9dfd-21904b711445": ("Sarjana", 50),
    "00d7185b-27a9-45d8-a603-1c361a18e6d1": ("Magister", 60),
    "0bbd3c45-13de-4017-87b1-8a8960293496": ("Doktoral", 80),
}
_MIN_EDU_LEVEL = 40  # D3 and up; SMA/SMK-only postings are out of scope
_MAX_EDU_LEVEL = 50  # S2/S3-required postings don't fit a D3/S1 fresh grad
_EDU_LABEL = {40: "Diploma (D3/D4)", 50: "Sarjana (S1)"}

_FULL_TIME_TYPES = {"full time", "full-time", "fulltime"}
_MAX_YOE = 2

# Karirhub city names look like "KOTA ADM. JAKARTA TIMUR", "KAB. BEKASI", "KOTA DEPOK".
_JABODETABEK_CITIES = ("JAKARTA", "BOGOR", "DEPOK", "TANGERANG", "BEKASI")
_MAJOR_ID_CITIES = (
    "BANDUNG", "CIMAHI", "CIREBON", "KARAWANG", "PURWAKARTA", "SERANG", "CILEGON",
    "SURABAYA", "SIDOARJO", "GRESIK", "PASURUAN", "KEDIRI", "JEMBER", "MALANG",
    "SEMARANG", "SALATIGA", "KUDUS", "TEGAL", "PURWOKERTO",
    "YOGYAKARTA", "SLEMAN", "BANTUL", "KULON PROGO", "GUNUNGKIDUL",
    "SURAKARTA", "SOLO", "SUKOHARJO", "KARANGANYAR", "BOYOLALI", "KLATEN", "SRAGEN", "WONOGIRI",
    "MEDAN", "MAKASSAR", "DENPASAR", "BADUNG", "BATAM", "PALEMBANG", "BALIKPAPAN",
    # Other provincial capitals / industrial hubs (regional coverage beyond Java).
    "PEKANBARU", "PADANG", "JAMBI", "BANDAR LAMPUNG", "PONTIANAK", "SAMARINDA", "BANJARMASIN",
    "MANADO", "KENDARI", "MATARAM", "CIREBON", "KUDUS", "KENDAL", "PASURUAN", "MOJOKERTO",
    "KEDIRI", "JEMBER", "SALATIGA", "TEGAL", "PURWOKERTO", "LAMPUNG", "LOMBOK", "DELI SERDANG", "BINJAI", "DUMAI", "MOROWALI",
)
DEFAULT_KARIRHUB_REGION_KEYWORDS: tuple[str, ...] = (
    "Yogyakarta",
    "Surakarta",
    "Solo",
    "Sleman",
    "Sukoharjo",
    "Bandung",
    "Surabaya",
    "Semarang",
    "Medan",
    "Makassar",
    "Balikpapan",
    "Denpasar",
    "Batam",
)
# Karirhub's list ignores filters except ``keyword``, so industries other than the
# sales/admin bulk are reached with one keyword sweep each (quota-free public API).
DEFAULT_KARIRHUB_INDUSTRY_KEYWORDS: tuple[str, ...] = (
    "akuntansi",
    "keuangan",
    "HRD",
    "legal",
    "supply chain",
    "logistik",
    "teknik sipil",
    "teknik mesin",
    "teknik elektro",
    "teknik industri",
    "apoteker",
    "perawat",
    "quality control",
    "engineer",
)

# Manual / frontline roles that Karirhub is full of but which don't match a D3/S1 CV.
_MANUAL_TITLE_RE = re.compile(
    r"\b(operator|driver|sopir|supir|kurir|courier|satpam|security|cleaning|cleaner|"
    r"office\s*boy|ob|helper|waiter|waitress|pramusaji|pramuniaga|crew|bcrew|barista|cook|"
    r"juru\s*masak|koki|tukang|buruh|kuli|kenek|gudang|picker|packer|packing|loader|"
    r"spg|spb|sales\s*promotion|kasir|cashier|housekeeping|room\s*attendant|steward|"
    r"penjahit|jahit|asisten\s*rumah\s*tangga|baby\s*sitter|pengasuh|tutor\s*privat)\b",
    re.IGNORECASE,
)
# "Admin Gudang", "Inventory Analyst", "Fisioterapis" are office / professional roles.
_WHITE_COLLAR_QUALIFIER_RE = re.compile(
    r"\b(admin|administrasi|administration|analyst|analis|engineer|planner|controller|"
    r"specialist|accounting|akuntan|apoteker|pharmacist)\b",
    re.IGNORECASE,
)
_EXTRA_SENIOR_TITLE_RE = re.compile(r"\b(supervisor|spv|koordinator|coordinator|asisten\s+manajer)\b", re.I)
_INTERN_TITLE_RE = re.compile(r"\b(intern|internship|magang|pkl|praktik\s+kerja|apprentice)\b", re.I)
_DEGREE_TEXT_RE = re.compile(r"\b(d-?3|d-?4|diploma|s-?1|sarjana|bachelor'?s?|strata\s*1)\b", re.I)
# Covers "pengalaman minimal 3 tahun", "min. 3 thn pengalaman", "minimum 3-5 years" that the
# shared classifier regex misses.
_FRESH_GRAD_TEXT_RE = re.compile(
    r"\b(fresh\s*grad(?:uate)?s?|lulusan\s+baru|tanpa\s+pengalaman|belum\s+berpengalaman|"
    r"tidak\s+(?:harus|wajib|perlu)\s+berpengalaman|terbuka\s+untuk\s+(?:fresh|lulusan))",
    re.I,
)


# --------------------------------------------------------------------------- helpers


def _unescape(text: str) -> str:
    """Karirhub partner feeds double-encode entities ('Catering &amp;amp; Aqiqah')."""
    out = text or ""
    for _ in range(3):
        decoded = html.unescape(out)
        if decoded == out:
            break
        out = decoded
    return re.sub(r"\s+", " ", out).strip()


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-") or "lowongan"


def karirhub_web_url(vacancy_id: str, title: str) -> str:
    return KARIRHUB_WEB_JOB_URL.format(slug=_slugify(title), id=vacancy_id)


def _clean_city(raw: str) -> str:
    """'KOTA ADM. JAKARTA TIMUR' → 'Jakarta Timur'; 'KAB. BEKASI' → 'Bekasi'."""
    name = re.sub(r"^(KOTA\s+ADM\.?|KOTA\s+ADMINISTRASI|KOTA|KABUPATEN|KAB\.?)\s+", "", (raw or "").strip(), flags=re.I)
    return name.title().strip()


def _clean_province(raw: str) -> str:
    name = (raw or "").strip().title()
    return re.sub(r"^Dki\b", "DKI", re.sub(r"^Di\b", "DI", name))


def _province_from_region(region: Any) -> str:
    """Region granularity varies (city or village), but `name` always ends with
    '..., <PROVINCE>, Indonesia', e.g. 'Kadu Jaya, Curug, Kabupaten Tangerang, Banten, Indonesia'."""
    name = (region or {}).get("name") if isinstance(region, dict) else ""
    segments = [seg.strip() for seg in (name or "").split(",") if seg.strip()]
    if segments and segments[-1].lower() == "indonesia":
        segments = segments[:-1]
    return _clean_province(segments[-1]) if len(segments) >= 2 else ""


def city_tier(city_name: str) -> int:
    """0 = Jabodetabek, 1 = other major Indonesian city, 2 = elsewhere."""
    upper = (city_name or "").upper()
    if any(k in upper for k in _JABODETABEK_CITIES):
        return 0
    if any(k in upper for k in _MAJOR_ID_CITIES):
        return 1
    return 2


def _education_level(item: dict[str, Any]) -> Optional[int]:
    detail_edu = (item.get("detail") or {}).get("min_education") or {}
    if isinstance(detail_edu.get("level"), (int, float)):
        return int(detail_edu["level"])
    edu = EDUCATION_LEVELS.get(item.get("education_id") or "")
    return edu[1] if edu else None


def _epoch_to_dt(value: Any) -> Optional[datetime]:
    if isinstance(value, (int, float)) and value > 0:
        return datetime.fromtimestamp(value, tz=timezone.utc)
    return None


def _skill_names(raw: Any) -> list[str]:
    names: list[str] = []
    for s in raw or []:
        name = s.get("name") if isinstance(s, dict) else s
        if isinstance(name, str) and name.strip():
            names.append(name.strip())
    return names


def karirhub_list_prefilter(item: dict[str, Any], now: Optional[datetime] = None) -> bool:
    """Cheap list-level gate run before spending a detail request on a vacancy."""
    now = now or datetime.now(timezone.utc)
    title = (item.get("title") or "").strip()
    if not item.get("id") or not title:
        return False
    if (item.get("job_type_name") or "").strip().lower() not in _FULL_TIME_TYPES:
        return False
    expires = _epoch_to_dt(item.get("expires_at"))
    if expires is None or expires <= now:
        return False
    if item.get("available_quota") == 0:
        return False
    if city_tier(item.get("city_name") or "") > 1:
        return False
    if _INTERN_TITLE_RE.search(title):
        return False
    if _MANUAL_TITLE_RE.search(title) and not _WHITE_COLLAR_QUALIFIER_RE.search(title):
        return False
    if _SENIOR_TITLE_RE.search(title) or _EXTRA_SENIOR_TITLE_RE.search(title):
        return False
    level = _education_level(item)
    if level is not None and not (_MIN_EDU_LEVEL <= level <= _MAX_EDU_LEVEL):
        return False
    return True


# --------------------------------------------------------------------------- normalizer


def karirhub_item_to_job(item: dict[str, Any], now: Optional[datetime] = None) -> Optional[Job]:
    """Normalize one Karirhub list item (optionally enriched with ``item["detail"]``,
    the `/vacancies/{id}` payload) into a fresh-grad-eligible full-time Job, else None."""
    now = now or datetime.now(timezone.utc)
    if not karirhub_list_prefilter(item, now):
        return None

    detail: dict[str, Any] = item.get("detail") or {}
    vacancy_id = str(item["id"])
    title = _unescape(item["title"])

    status = (detail.get("status") or "open").strip().lower()
    if status != "open":
        return None
    detail_type = ((detail.get("job_type") or {}).get("name") or "").strip().lower()
    if detail_type and detail_type not in _FULL_TIME_TYPES:
        return None

    description = _strip_html(detail.get("description") or "")
    qualification = _strip_html(detail.get("qualification") or "")
    jd_text = f"{description}\n{qualification}"

    # Experience: structured field first, then any explicit "minimal 3 tahun" in the JD.
    structured_yoe = detail.get("min_year_experience")
    if isinstance(structured_yoe, (int, float)) and structured_yoe > _MAX_YOE:
        return None
    text_yoe = required_yoe_from_text(jd_text)
    if text_yoe is not None and text_yoe > _MAX_YOE:
        return None
    min_yoe = int(structured_yoe) if isinstance(structured_yoe, (int, float)) else (text_yoe or 0)

    # Education: unknown level is only kept when the JD itself names D3/S1.
    level = _education_level(item)
    if level is None and not _DEGREE_TEXT_RE.search(jd_text):
        return None

    company = (
        _unescape(item.get("company_name") or "")
        or ((detail.get("employer") or {}).get("name") or "").strip()
        or "Employer"
    )
    about = ((detail.get("employer") or {}).get("employerable") or {}).get("about") or ""

    city = _clean_city(item.get("city_name") or "")
    province = _province_from_region(detail.get("region"))
    parts_loc = [city] if city else []
    if province and province.lower() != city.lower():
        parts_loc.append(province)
    location = ", ".join(parts_loc) or "Indonesia"

    salary_text = ""
    if item.get("show_salary", detail.get("show_salary", True)):
        salary_text = format_salary_range(
            item.get("min_salary_amount") if item.get("min_salary_amount") is not None else detail.get("min_salary_amount"),
            item.get("max_salary_amount") if item.get("max_salary_amount") is not None else detail.get("max_salary_amount"),
            item.get("min_salary_currency") or detail.get("min_salary_currency") or "IDR",
            "month",
        )

    board_skills = _skill_names(item.get("skills")) or _skill_names(detail.get("skills"))
    skills: list[str] = []
    for s in board_skills + extract_skills_from_text(jd_text):
        if s.lower() not in {x.lower() for x in skills}:
            skills.append(s)

    meta_lines = []
    if level in _EDU_LABEL:
        meta_lines.append(f"Pendidikan minimal: {_EDU_LABEL[level]}")
    meta_lines.append(f"Pengalaman minimal: {min_yoe} tahun" if min_yoe else "Pengalaman: terbuka untuk fresh graduate")
    for label, key in (("Fungsi", "job_function_name"), ("Industri", "industry_name")):
        if item.get(key):
            meta_lines.append(f"{label}: {item[key]}")
    if board_skills:
        meta_lines.append("Skills: " + ", ".join(board_skills))
    platform = item.get("platform_name") or ""
    meta_lines.append("Sumber: Karirhub Kemnaker" + (f" (via {platform})" if platform else ""))

    parts = [description]
    if qualification:
        parts.append(f"Kualifikasi: {qualification}")
    parts.append("\n".join(meta_lines))
    description_text = "\n\n".join(p for p in parts if p).strip()

    fresh_grad_hint = (
        structured_yoe == 0
        or bool(_FRESH_GRAD_TEXT_RE.search(jd_text))
        or (structured_yoe is None and text_yoe is None and bool(detail) and level in (40, 50))
    )

    return Job(
        external_id=vacancy_id,
        source="karirhub:id",
        title=title,
        company=company,
        company_summary=_strip_html(about)[:300],
        location=location,
        country="Indonesia",
        is_remote=False,
        min_yoe=min_yoe,
        max_yoe=max(min_yoe, 1 if fresh_grad_hint else 2),
        fresh_grad_hint=fresh_grad_hint,
        salary_text=salary_text,
        posted_at=_epoch_to_dt(detail.get("created_at") or item.get("created_at")),
        deadline_at=_epoch_to_dt(item.get("expires_at")),
        apply_url=karirhub_web_url(vacancy_id, title),
        description_text=description_text[:6000],
        skills_required=skills[:12],
    )


# --------------------------------------------------------------------------- fetcher


async def _get_json(
    client: httpx.AsyncClient, sem: asyncio.Semaphore, url: str, params: Optional[dict] = None
) -> Optional[dict[str, Any]]:
    async with sem:
        try:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()
            return data if isinstance(data, dict) else None
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Karirhub request failed %s %s: %s", url, params or "", exc)
            return None


async def fetch_karirhub_id_jobs(
    max_pages: int = 12,
    page_size: int = 50,
    timeout: float = 25.0,
    region_keywords: tuple[str, ...] = DEFAULT_KARIRHUB_REGION_KEYWORDS,
    region_pages: int = 2,
    industry_keywords: tuple[str, ...] = (),
) -> list[Job]:
    """Fetch active full-time D3/S1 0-2 YOE Karirhub roles (Jabodetabek first, then other regions),
    plus one page per ``industry_keywords`` entry (the live pipeline passes
    ``DEFAULT_KARIRHUB_INDUSTRY_KEYWORDS``: finance, HR, legal, engineering, healthcare...)."""
    sem = asyncio.Semaphore(6)
    now = datetime.now(timezone.utc)
    async with httpx.AsyncClient(timeout=timeout, headers=_HEADERS, follow_redirects=True) as client:
        list_calls = [
            _get_json(client, sem, KARIRHUB_LIST_URL, {"limit": page_size, "page": p})
            for p in range(1, max_pages + 1)
        ]
        for kw in region_keywords:
            for p in range(1, region_pages + 1):
                list_calls.append(
                    _get_json(client, sem, KARIRHUB_LIST_URL, {"limit": page_size, "page": p, "keyword": kw})
                )
        for kw in industry_keywords:
            list_calls.append(
                _get_json(client, sem, KARIRHUB_LIST_URL, {"limit": page_size, "page": 1, "keyword": kw})
            )
        pages = await asyncio.gather(*list_calls)

        candidates: dict[str, dict[str, Any]] = {}
        for page in pages:
            for item in (page or {}).get("data") or []:
                if isinstance(item, dict) and karirhub_list_prefilter(item, now):
                    candidates.setdefault(str(item["id"]), item)

        ordered = list(candidates.values())
        details = await asyncio.gather(
            *(_get_json(client, sem, KARIRHUB_DETAIL_URL.format(id=item["id"])) for item in ordered)
        )

    jobs: list[Job] = []
    for item, detail in zip(ordered, details):
        enriched = {**item, "detail": (detail or {}).get("data") or {}}
        job = karirhub_item_to_job(enriched, now)
        if job:
            jobs.append(job)

    def _rank(job: Job) -> tuple[int, int]:
        src = candidates[job.external_id]
        return city_tier(src.get("city_name") or ""), -(src.get("published_at") or 0)

    jobs.sort(key=_rank)
    logger.info(
        "Karirhub: %d list pages, %d prefiltered candidates, %d fresh-grad jobs",
        sum(1 for p in pages if p), len(ordered), len(jobs),
    )
    return jobs
