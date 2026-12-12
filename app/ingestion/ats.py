from __future__ import annotations

import asyncio
import html
import logging
import re
from typing import Iterable, Optional
from urllib.parse import urlparse

import httpx

from app.config import Settings, get_settings
from app.models import Job

logger = logging.getLogger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")

# SEA-focused location keywords so live ingestion stays focused on SG / ID / MY / APAC Remote
_SEA_LOCATION_KEYWORDS = (
    "jabodetabek",
    "jakarta",
    "bogor",
    "depok",
    "tangerang",
    "bekasi",
    "bsd",
    "serpong",
    "cikarang",
    "karawaci",
    "karawang",
    "cilegon",
    "serang",
    "indonesia",
    "bandung",
    "cimahi",
    "cirebon",
    "jawa barat",
    "surabaya",
    "sidoarjo",
    "gresik",
    "malang",
    "jawa timur",
    "semarang",
    "solo",
    "surakarta",
    "yogyakarta",
    "sleman",
    "bantul",
    "jawa tengah",
    "medan",
    "palembang",
    "pekanbaru",
    "batam",
    "sumatera",
    "makassar",
    "balikpapan",
    "samarinda",
    "banjarmasin",
    "pontianak",
    "manado",
    "kalimantan",
    "sulawesi",
    "bali",
    "denpasar",
    "lombok",
    "singapore",
    "kuala lumpur",
    "malaysia",
    "penang",
    "cyberjaya",
    "southeast asia",
    "apac",
    "asia",
    "worldwide",
    "anywhere",
    "global",
)

# Public ATS boards of employers hiring in Singapore, Indonesia, Malaysia, or APAC Remote
DEFAULT_GREENHOUSE_BOARDS: list[tuple[str, str]] = [
    ("stripe", "Stripe"),
    ("airwallex", "Airwallex"),
    ("cloudflare", "Cloudflare"),
    ("databricks", "Databricks"),
    ("wise", "Wise"),
    ("datadog", "Datadog"),
    ("adyen", "Adyen"),
    ("coinbase", "Coinbase"),
    ("canva", "Canva"),
    ("gitlab", "GitLab"),
    ("mongodb", "MongoDB"),
    ("agoda", "Agoda"),
    ("deliveroo", "Deliveroo"),
    ("notion", "Notion"),
    ("vercel", "Vercel"),
    ("figma", "Figma"),
    ("okx", "OKX"),
    ("grab", "Grab"),
    ("flip", "Flip"),
    ("kargo", "Kargo Technologies"),
    ("xendit", "Xendit"),
]

DEFAULT_LEVER_BOARDS: list[tuple[str, str]] = [
    ("xendit", "Xendit"),
    ("shopback", "ShopBack"),
    ("kpler", "Kpler"),
    ("palantir", "Palantir"),
    ("binance", "Binance"),
    ("carousell", "Carousell"),
    ("wealthfront", "Wealthfront"),
    ("plaid", "Plaid"),
    ("ninjavan", "Ninja Van"),
    ("lalamove", "Lalamove"),
]

DEFAULT_ASHBY_BOARDS: list[tuple[str, str]] = [
    ("linear", "Linear"),
    ("deel", "Deel"),
    ("supabase", "Supabase"),
    ("posthog", "PostHog"),
    ("vanta", "Vanta"),
    ("ramp", "Ramp"),
    ("replit", "Replit"),
    ("airbyte", "Airbyte"),
]


def _strip_html(raw: str) -> str:
    text = html.unescape(_TAG_RE.sub(" ", raw or ""))
    return re.sub(r"\s+", " ", text).strip()


def _detect_country(location: str) -> str:
    low = location.lower()
    if any(
        k in low
        for k in (
            "indonesia",
            "jabodetabek",
            "jakarta",
            "bogor",
            "depok",
            "tangerang",
            "bekasi",
            "bsd",
            "serpong",
            "cikarang",
            "karawaci",
            "karawang",
            "cilegon",
            "serang",
            "bandung",
            "cimahi",
            "cirebon",
            "jawa barat",
            "surabaya",
            "sidoarjo",
            "gresik",
            "malang",
            "jawa timur",
            "semarang",
            "solo",
            "surakarta",
            "yogyakarta",
            "sleman",
            "bantul",
            "jawa tengah",
            "medan",
            "palembang",
            "pekanbaru",
            "batam",
            "sumatera",
            "makassar",
            "balikpapan",
            "samarinda",
            "banjarmasin",
            "pontianak",
            "manado",
            "kalimantan",
            "sulawesi",
            "bali",
            "denpasar",
            "lombok",
        )
    ):
        return "Indonesia"
    if "singapore" in low:
        return "Singapore"
    if any(k in low for k in ("malaysia", "kuala lumpur", "penang", "cyberjaya")):
        return "Malaysia"
    if any(k in low for k in ("remote", "worldwide", "anywhere", "global", "apac")):
        return "Remote"
    return "SEA"


def _is_sea_relevant(location: str, is_remote: bool = False) -> bool:
    low = (location or "").lower()
    if any(kw in low for kw in _SEA_LOCATION_KEYWORDS):
        # Reject US-only or EMEA-only remote roles that accidentally mention global/etc.
        if any(ex in low for ex in ("us only", "usa only", "united states only", "emea only", "eu only", "uk only")):
            return False
        return True
    return is_remote and not low


async def _fetch_single_greenhouse(
    client: httpx.AsyncClient, slug: str, company_name: str
) -> list[Job]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    jobs: list[Job] = []
    try:
        resp = await client.get(url)
        if resp.status_code != 200:
            return []
        data = resp.json()
        for item in data.get("jobs", []):
            loc = (item.get("location") or {}).get("name") or ""
            is_rem = "remote" in loc.lower()
            if not _is_sea_relevant(loc, is_rem):
                continue
            apply_url = item.get("absolute_url", "")
            if not apply_url:
                continue
            jobs.append(
                Job(
                    external_id=str(item.get("id")),
                    source=f"greenhouse:{slug}",
                    title=item.get("title", "").strip(),
                    company=company_name,
                    location=loc,
                    country=_detect_country(loc),
                    is_remote=is_rem,
                    apply_url=apply_url,
                    description_text=_strip_html(item.get("content", ""))[:6000],
                )
            )
    except Exception as exc:
        logger.debug("Greenhouse fetch skipped for %s: %s", slug, exc)
    return jobs


async def fetch_greenhouse_jobs(
    boards: Iterable[tuple[str, str]] = DEFAULT_GREENHOUSE_BOARDS,
    timeout: float = 15.0,
) -> list[Job]:
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        batches = await asyncio.gather(
            *[_fetch_single_greenhouse(client, slug, name) for slug, name in boards]
        )
    return [j for batch in batches for j in batch]


async def _fetch_single_lever(
    client: httpx.AsyncClient, slug: str, company_name: str
) -> list[Job]:
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    jobs: list[Job] = []
    try:
        resp = await client.get(url)
        if resp.status_code != 200:
            return []
        items = resp.json()
        if not isinstance(items, list):
            return []
        for item in items:
            cats = item.get("categories") or {}
            loc = cats.get("location") or ""
            is_rem = "remote" in loc.lower() or (item.get("workplaceType") or "").lower() == "remote"
            if not _is_sea_relevant(loc, is_rem):
                continue
            apply_url = item.get("hostedUrl", "")
            if not apply_url:
                continue
            jobs.append(
                Job(
                    external_id=str(item.get("id")),
                    source=f"lever:{slug}",
                    title=item.get("text", "").strip(),
                    company=company_name,
                    location=loc or "Remote (APAC)",
                    country=_detect_country(loc),
                    is_remote=is_rem,
                    apply_url=apply_url,
                    description_text=_strip_html(
                        item.get("descriptionPlain") or item.get("description", "")
                    )[:6000],
                )
            )
    except Exception as exc:
        logger.debug("Lever fetch skipped for %s: %s", slug, exc)
    return jobs


async def fetch_lever_jobs(
    boards: Iterable[tuple[str, str]] = DEFAULT_LEVER_BOARDS,
    timeout: float = 15.0,
) -> list[Job]:
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        batches = await asyncio.gather(
            *[_fetch_single_lever(client, slug, name) for slug, name in boards]
        )
    return [j for batch in batches for j in batch]


async def _fetch_single_ashby(
    client: httpx.AsyncClient, slug: str, company_name: str
) -> list[Job]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    jobs: list[Job] = []
    try:
        resp = await client.get(url)
        if resp.status_code != 200:
            return []
        data = resp.json()
        for item in data.get("jobs", []):
            loc = item.get("location") or ""
            is_rem = bool(item.get("isRemote")) or "remote" in loc.lower()
            if not _is_sea_relevant(loc, is_rem):
                continue
            apply_url = item.get("jobUrl", "")
            if not apply_url:
                continue
            jobs.append(
                Job(
                    external_id=str(item.get("id")),
                    source=f"ashby:{slug}",
                    title=item.get("title", "").strip(),
                    company=company_name,
                    location=loc or "Remote",
                    country=_detect_country(loc),
                    is_remote=is_rem,
                    apply_url=apply_url,
                    description_text=_strip_html(
                        item.get("descriptionPlain") or item.get("descriptionHtml", "")
                    )[:6000],
                )
            )
    except Exception as exc:
        logger.debug("Ashby fetch skipped for %s: %s", slug, exc)
    return jobs


async def fetch_ashby_jobs(
    boards: Iterable[tuple[str, str]] = DEFAULT_ASHBY_BOARDS,
    timeout: float = 15.0,
) -> list[Job]:
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        batches = await asyncio.gather(
            *[_fetch_single_ashby(client, slug, name) for slug, name in boards]
        )
    return [j for batch in batches for j in batch]


async def fetch_jobicy_apac_jobs(timeout: float = 15.0) -> list[Job]:
    """Fetch APAC-friendly remote roles from Jobicy's free public API."""
    jobs: list[Job] = []
    url = "https://jobicy.com/api/v2/remote-jobs?count=50&geo=apac"
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return []
            data = resp.json()
            for item in data.get("jobs", []):
                apply_url = item.get("url", "")
                if not apply_url:
                    continue
                geo = item.get("jobGeo") or "Remote (APAC)"
                sal_min = item.get("annualSalaryMin")
                sal_max = item.get("annualSalaryMax")
                currency = item.get("salaryCurrency") or "USD"
                salary_text = f"{currency} {sal_min}–{sal_max}/yr" if sal_min and sal_max else ""
                jobs.append(
                    Job(
                        external_id=str(item.get("id")),
                        source="jobicy:apac",
                        title=html.unescape(item.get("jobTitle", "")).strip(),
                        company=html.unescape(item.get("companyName", "")).strip(),
                        location=f"Remote ({geo})",
                        country=_detect_country(geo),
                        is_remote=True,
                        salary_text=salary_text,
                        apply_url=apply_url,
                        description_text=_strip_html(
                            item.get("jobDescription") or item.get("jobExcerpt", "")
                        )[:6000],
                    )
                )
    except Exception as exc:
        logger.debug("Jobicy APAC fetch failed: %s", exc)
    return jobs


async def fetch_remotive_apac_jobs(timeout: float = 15.0) -> list[Job]:
    """Fetch Worldwide / APAC remote roles from Remotive's free public API."""
    jobs: list[Job] = []
    url = "https://remotive.com/api/remote-jobs?limit=60"
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return []
            data = resp.json()
            for item in data.get("jobs", []):
                loc = item.get("candidate_required_location") or "Worldwide"
                if not _is_sea_relevant(loc, is_remote=True):
                    continue
                apply_url = item.get("url", "")
                if not apply_url:
                    continue
                jobs.append(
                    Job(
                        external_id=str(item.get("id")),
                        source="remotive:remote",
                        title=item.get("title", "").strip(),
                        company=item.get("company_name", "").strip(),
                        location=f"Remote ({loc})",
                        country=_detect_country(loc),
                        is_remote=True,
                        salary_text=item.get("salary") or "",
                        apply_url=apply_url,
                        description_text=_strip_html(item.get("description", ""))[:6000],
                    )
                )
    except Exception as exc:
        logger.debug("Remotive fetch failed: %s", exc)
    return jobs


async def fetch_adzuna_sg_jobs(
    settings: Settings, timeout: float = 15.0
) -> list[Job]:
    """Optional: Fetch fresh-grad / junior Singapore roles via Adzuna API when keys are set."""
    if not (settings.adzuna_app_id and settings.adzuna_app_key):
        return []

    jobs: list[Job] = []
    queries = ["graduate", "fresh graduate", "junior", "management trainee"]
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        for q in queries:
            url = (
                "https://api.adzuna.com/v1/api/jobs/sg/search/1"
                f"?app_id={settings.adzuna_app_id}&app_key={settings.adzuna_app_key}"
                f"&results_per_page=25&what={q}&content-type=application/json"
            )
            try:
                resp = await client.get(url)
                if resp.status_code != 200:
                    continue
                for item in resp.json().get("results", []):
                    apply_url = item.get("redirect_url", "")
                    if not apply_url:
                        continue
                    sal_min = item.get("salary_min")
                    sal_max = item.get("salary_max")
                    salary_text = (
                        f"SGD {int(sal_min):,}–{int(sal_max):,}/yr" if sal_min and sal_max else ""
                    )
                    jobs.append(
                        Job(
                            external_id=str(item.get("id")),
                            source="adzuna:sg",
                            title=_strip_html(item.get("title", "")),
                            company=(item.get("company") or {}).get("display_name", "Employer"),
                            location=(item.get("location") or {}).get("display_name", "Singapore"),
                            country="Singapore",
                            is_remote=False,
                            salary_text=salary_text,
                            apply_url=apply_url,
                            description_text=_strip_html(item.get("description", ""))[:6000],
                        )
                    )
            except Exception as exc:
                logger.debug("Adzuna SG query '%s' failed: %s", q, exc)
    return jobs


async def fetch_jsearch_sea_jobs(
    settings: Settings, timeout: float = 20.0
) -> list[Job]:
    """Fetch Indonesia (Jabodetabek-first) & SEA fresh-grad roles via RapidAPI JSearch v5 (/search-v2)."""
    if not settings.rapidapi_key:
        return []

    jobs: list[Job] = []
    # Keep to 6 high-signal queries (6 credits/day = ~180/month, inside RapidAPI's 200/month free tier).
    # Note: Google for Jobs Indonesia requires language="id" to return results!
    queries = [
        ("process engineer chemical engineer fresh graduate Jakarta Cikarang Karawang Cilegon", "id", "id", "Indonesia", False, "week"),
        ("production engineer manufacturing engineer quality control fresh graduate Jakarta Cikarang Karawang", "id", "id", "Indonesia", False, "week"),
        ("supply chain PPIC HSE K3 fresh graduate Jakarta Bekasi Tangerang", "id", "id", "Indonesia", False, "week"),
        ("management trainee fresh graduate Jakarta", "id", "id", "Indonesia", False, "month"),
        ("lowongan fresh graduate Jakarta", "id", "id", "Indonesia", False, "week"),
        ("lowongan fresh graduate Yogyakarta Solo Surakarta", "id", "id", "Indonesia", False, "week"),
    ]
    headers = {
        "X-RapidAPI-Key": settings.rapidapi_key,
        "X-RapidAPI-Host": "jsearch.p.rapidapi.com",
    }
    async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True) as client:
        for query_text, country_code, lang_code, default_country, use_req, date_window in queries:
            try:
                params: dict[str, str] = {
                    "query": query_text,
                    "country": country_code,
                    "date_posted": date_window,
                    "exclude_job_publishers": "BeeBe,JobLeads",
                    "num_pages": "1",
                }
                if lang_code:
                    params["language"] = lang_code
                if country_code != "id":
                    params["employment_types"] = "FULLTIME"
                if use_req:
                    params["job_requirements"] = "under_3_years_experience,no_experience"

                resp = await client.get(
                    "https://jsearch.p.rapidapi.com/search-v2",
                    params=params,
                )
                if resp.status_code != 200:
                    logger.warning("JSearch query '%s' returned HTTP %s", query_text, resp.status_code)
                    continue
                payload = resp.json().get("data") or {}
                items = payload.get("jobs", []) if isinstance(payload, dict) else payload
                for item in items:
                    apply_url, source_url = jsearch_apply_link(item)
                    if not apply_url:
                        continue
                    loc = (
                        item.get("job_location")
                        or f"{item.get('job_city') or ''}, {item.get('job_country') or default_country}".strip(", ")
                        or default_country
                    )
                    sal_min = item.get("job_min_salary")
                    sal_max = item.get("job_max_salary")
                    sal_cur = item.get("job_salary_currency") or ""
                    sal_per = item.get("job_salary_period") or ""
                    salary_text = (
                        f"{sal_cur} {int(sal_min):,}–{int(sal_max):,}/{sal_per}".strip("/")
                        if sal_min and sal_max
                        else ""
                    )
                    raw_posted = item.get("job_posted_at_datetime_utc")
                    posted_dt = None
                    if raw_posted:
                        try:
                            from datetime import datetime, timezone

                            posted_dt = datetime.fromisoformat(str(raw_posted).replace("Z", "+00:00"))
                            if posted_dt.tzinfo is None:
                                posted_dt = posted_dt.replace(tzinfo=timezone.utc)
                        except ValueError:
                            posted_dt = None
                    jobs.append(
                        Job(
                            external_id=str(item.get("job_id")),
                            source=f"jsearch:{country_code}",
                            title=(item.get("job_title") or "").strip(),
                            company=(item.get("employer_name") or "Employer").strip(),
                            location=loc,
                            country=_detect_country(loc) if loc else default_country,
                            is_remote=bool(item.get("job_is_remote")),
                            salary_text=salary_text,
                            posted_at=posted_dt,
                            apply_url=apply_url,
                            source_url=source_url,
                            description_text=_strip_html(item.get("job_description") or "")[:6000],
                        )
                    )
            except Exception as exc:
                logger.warning("JSearch query '%s' failed: %s", query_text, exc)
    return jobs


def _is_jooble_url(url: str) -> bool:
    if not url:
        return False
    try:
        host = (urlparse(url.strip()).hostname or "").lower()
    except ValueError:
        return False
    return host == "jooble.org" or host.endswith(".jooble.org")


def jsearch_apply_link(item: dict) -> tuple[str, str]:
    """Pick the most direct apply link from a JSearch job. Returns ``(apply_url, source_url)``.

    ``job_apply_link`` is often LinkedIn / Jooble / a promoter repost; ``apply_options``
    lists every publisher with an ``is_direct`` flag (employer site / ATS). Order: the
    main link when JSearch marks it direct, else the first direct option, else the
    option with the best host (ATS / employer > job board > aggregator). Jooble wrapper
    links are never selected, and Jooble-only items return ``("", "")``. ``source_url``
    keeps the main link when we chose a different one.
    """
    from app.ingestion.dedup import apply_url_score

    main = str(item.get("job_apply_link") or "").strip()
    if main and item.get("job_apply_is_direct") and not _is_jooble_url(main):
        return main, ""
    options = [
        o for o in (item.get("apply_options") or [])
        if isinstance(o, dict)
        and str(o.get("apply_link") or "").startswith(("http://", "https://"))
        and not _is_jooble_url(str(o.get("apply_link") or ""))
    ]
    best = next((str(o["apply_link"]).strip() for o in options if o.get("is_direct")), "")
    if not best:
        best = main if (main and not _is_jooble_url(main)) else ""
        for o in options:
            link = str(o["apply_link"]).strip()
            if apply_url_score(link) > apply_url_score(best):
                best = link
    if not best:
        return "", ""
    return best, (main if main and main != best else "")


async def fetch_all_live_ats_jobs(
    settings: Optional[Settings] = None,
    extra_queries: Iterable[str] = (),
    include_jsearch: bool = True,
    include_active_jobs: bool = False,
    include_fantastic: bool = False,
    include_jooble: bool = False,
) -> list[Job]:
    """Concurrently fetch live SEA & APAC-remote jobs from all configured sources.

    The quota-limited keyed sources (Active Jobs DB, Fantastic.jobs, Jooble) are off by
    default: ``run_ingestion()`` turns each on only when its DB cooldown has passed.
    Each one returns ``[]`` on its own when its API key is unset.
    """
    # Imported here to avoid a circular import: id_boards reuses this module's normalizers.
    from app.ingestion.id_boards import (
        DEFAULT_DEALLS_QUERIES,
        DEFAULT_KALIBRR_QUERIES,
        fetch_dealls_id_jobs,
        fetch_kalibrr_id_jobs,
        merge_board_queries,
    )
    from app.ingestion.active_jobs import fetch_active_jobs_id
    from app.ingestion.campus_boards import fetch_cdc_uns_jobs
    from app.ingestion.fantastic_jobs import fetch_fantastic_jobs_id
    from app.ingestion.id_portals import (
        DEFAULT_LOKER_ID_CATEGORIES,
        fetch_loker_id_jobs,
        fetch_lokerjogja_jobs,
        fetch_wp_id_portal_jobs,
    )
    from app.ingestion.jooble import fetch_jooble_id_jobs
    from app.ingestion.jobstreet import fetch_jobstreet_id_jobs
    from app.ingestion.karirhub import DEFAULT_KARIRHUB_INDUSTRY_KEYWORDS, fetch_karirhub_id_jobs
    from app.ingestion.smartrecruiters import fetch_smartrecruiters_id_jobs
    from app.ingestion.workday import fetch_workday_id_jobs

    cfg = settings or get_settings()
    extra_queries = list(extra_queries)  # iterated by several sources
    kalibrr_queries = merge_board_queries(DEFAULT_KALIBRR_QUERIES, extra_queries)
    dealls_queries = merge_board_queries(DEFAULT_DEALLS_QUERIES, extra_queries, max_extra=5)
    tasks = [
        fetch_greenhouse_jobs(),
        fetch_lever_jobs(),
        fetch_ashby_jobs(),
        fetch_jobicy_apac_jobs(),
        fetch_remotive_apac_jobs(),
        fetch_adzuna_sg_jobs(cfg),
        fetch_kalibrr_id_jobs(queries=kalibrr_queries),
        fetch_dealls_id_jobs(queries=dealls_queries),
        fetch_karirhub_id_jobs(
            industry_keywords=tuple(
                merge_board_queries(DEFAULT_KARIRHUB_INDUSTRY_KEYWORDS, extra_queries, max_extra=6)
            )
        ),
        fetch_loker_id_jobs(categories=DEFAULT_LOKER_ID_CATEGORIES),
        fetch_lokerjogja_jobs(),
        fetch_wp_id_portal_jobs(),
        fetch_cdc_uns_jobs(),
        fetch_workday_id_jobs(),
        fetch_smartrecruiters_id_jobs(),
        fetch_jobstreet_id_jobs(),
    ]
    if include_jsearch:
        tasks.append(fetch_jsearch_sea_jobs(cfg))
    if include_active_jobs:
        tasks.append(fetch_active_jobs_id(cfg))
    if include_fantastic:
        tasks.append(fetch_fantastic_jobs_id(cfg))
    if include_jooble:
        tasks.append(fetch_jooble_id_jobs(cfg, demand_keywords=extra_queries))
    batches = await asyncio.gather(*tasks, return_exceptions=True)
    results: list[Job] = []
    for batch in batches:
        if isinstance(batch, list):
            results.extend(batch)
        else:
            logger.warning("Live job source error: %s", batch)
    return results
