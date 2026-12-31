"""Offline unit tests for Loker.id, Lokerjogja.id, Disnakerja.com, and LokerBUMN.com."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import httpx
import pytest

from app.ingestion.id_portals import (
    DEFAULT_LOKER_ID_CITIES,
    extract_jobposting_jsonld,
    extract_loker_id_links,
    extract_lokerjogja_links,
    fetch_loker_id_jobs,
    fetch_lokerjogja_jobs,
    fetch_wp_id_portal_jobs,
    jobposting_jsonld_to_job,
    wp_post_to_job,
)

NOW = datetime(2026, 12, 6, 3, 0, tzinfo=timezone.utc)


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


@pytest.fixture(autouse=True)
def _frozen_clock(monkeypatch):
    """The fetchers read the real clock; the fixtures below are December 2026 posts that expire."""
    monkeypatch.setattr("app.ingestion.id_portals.datetime", _FrozenDatetime)


LOKERJOGJA_DETAIL_HTML = """
<html><body>
<script type="application/ld+json">{
"@context": "http://schema.org/",
"@type": "JobPosting",
"title": "HR Generalist",
"description": "<p>PT Borneo Group membuka lowongan HR Generalist di Yogyakarta.
Minimal pendidikan S1 Psikologi / Manajemen, fresh graduate dipersilakan melamar.</p>",
"datePosted": "2026-12-04",
"validThrough": "2026-12-30",
"employmentType": "FULL_TIME",
"hiringOrganization": {"@type": "Organization", "name": "PT Borneo Group"},
"jobLocation": {"@type": "Place", "address": {"@type": "PostalAddress", "addressLocality": "Sleman", "addressRegion": "DI Yogyakarta"}}
}</script>
</body></html>
"""

LOKER_ID_DETAIL_HTML = """
<html><body>
<script type="application/ld+json">{
  "@context": "https://schema.org",
  "@type": "JobPosting",
  "title": "Staff HRD & GA",
  "datePosted": "2026-12-05",
  "employmentType": "FULL_TIME",
  "educationRequirements": "Sarjana (S1)",
  "experienceRequirements": "0-1 tahun pengalaman",
  "description": "Mengelola rekrutmen dan administrasi HR di Surakarta.",
  "hiringOrganization": {"@type": "Organization", "name": "PT Soloraya Maju"},
  "jobLocation": {"@type": "Place", "address": {"@type": "PostalAddress", "addressLocality": "Surakarta / Solo", "addressRegion": "Jawa Tengah"}},
  "baseSalary": {"@type": "MonetaryAmount", "currency": "IDR", "value": {"@type": "QuantitativeValue", "minValue": 4500000, "maxValue": 6000000}}
}</script>
</body></html>
"""


def test_extract_jobposting_handles_raw_newlines_in_lokerjogja() -> None:
    posts = extract_jobposting_jsonld(LOKERJOGJA_DETAIL_HTML)
    assert len(posts) == 1
    job = jobposting_jsonld_to_job(
        posts[0],
        source="lokerjogja:id",
        apply_url="https://www.lokerjogja.id/lowongan/hr-generalist/",
        fallback_location="Yogyakarta, Indonesia",
        now=NOW,
    )
    assert job is not None
    assert job.title == "HR Generalist"
    assert job.company == "PT Borneo Group"
    assert "Sleman" in job.location
    assert job.source == "lokerjogja:id"


def test_loker_id_jsonld_parses_salary_and_filters_manual_and_sma() -> None:
    posts = extract_jobposting_jsonld(LOKER_ID_DETAIL_HTML)
    job = jobposting_jsonld_to_job(
        posts[0],
        source="lokerid:surakarta",
        apply_url="https://www.loker.id/hrd/staff-hrd-ga.html",
        fallback_location="Surakarta, Indonesia",
        now=NOW,
    )
    assert job is not None
    assert job.company == "PT Soloraya Maju"
    assert "4,5" in job.salary_text or "4.5" in job.salary_text or "Rp" in job.salary_text

    # Manual/frontline title is dropped
    barista = {**posts[0], "title": "Barista & Crew Outlet"}
    assert jobposting_jsonld_to_job(barista, source="lokerid:surakarta", apply_url="https://x/1", fallback_location="Solo, Indonesia", now=NOW) is None

    # SMA-only posting without D3/S1 mention is dropped
    sma_only = {**posts[0], "educationRequirements": "SMA / SMK", "description": "Kerja shift di gudang."}
    assert jobposting_jsonld_to_job(sma_only, source="lokerid:surakarta", apply_url="https://x/2", fallback_location="Solo, Indonesia", now=NOW) is None

    # 3+ YOE is dropped
    senior = {**posts[0], "experienceRequirements": "Minimal 4 tahun pengalaman"}
    assert jobposting_jsonld_to_job(senior, source="lokerid:surakarta", apply_url="https://x/3", fallback_location="Solo, Indonesia", now=NOW) is None


def test_link_extractors_prefilter_blue_collar_slugs() -> None:
    html_id = """
    <a href="/hrd/staff-hrd-solo.html">HRD</a>
    <a href="/logistik/driver-kurir-solo.html">Driver</a>
    <a href="/lokasi-pekerjaan/surakarta">City</a>
    """
    assert extract_loker_id_links(html_id) == ["https://www.loker.id/hrd/staff-hrd-solo.html"]

    html_lj = """
    <a href="https://www.lokerjogja.id/lowongan/marketing-staff-pt-tama/">Marketing</a>
    <a href="https://www.lokerjogja.id/lowongan/art-menginap-di-ibu-amara/">ART</a>
    <a href="https://www.lokerjogja.id/lowongan/crew-outlet-burger/">Crew</a>
    """
    assert extract_lokerjogja_links(html_lj) == ["https://www.lokerjogja.id/lowongan/marketing-staff-pt-tama/"]


def test_wp_post_to_job_parses_disnakerja_and_skips_editorial() -> None:
    post = {
        "id": 991,
        "date_gmt": "2026-12-05T10:00:00",
        "link": "https://www.disnakerja.com/lowongan-kerja-pt-mayora/",
        "title": {"rendered": "Lowongan Kerja PT Tirta Fresindo Jaya (Mayora Group)"},
        "content": {
            "rendered": "<p>Membuka posisi Management Trainee &amp; HR Officer untuk fresh graduate S1 penempatan Cikarang dan Yogyakarta.</p>"
        },
    }
    job = wp_post_to_job(post, source="disnakerja:id", now=NOW)
    assert job is not None
    assert job.company == "PT Tirta Fresindo Jaya (Mayora Group)"
    assert "Cikarang" in job.location and "Yogyakarta" in job.location

    editorial = {**post, "title": {"rendered": "Tips Membuat CV ATS Friendly untuk Fresh Graduate"}}
    assert wp_post_to_job(editorial, source="disnakerja:id", now=NOW) is None


def test_default_loker_id_cities_cover_jabodetabek_and_solo_jogja() -> None:
    for city in (
        "jakarta",
        "bekasi",
        "tangerang",
        "yogyakarta",
        "surakarta",
        "surabaya",
        "medan",
        "denpasar",
        "makassar",
        "balikpapan",
        "batam",
    ):
        assert city in DEFAULT_LOKER_ID_CITIES


def test_async_fetchers_with_mock_transport() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if "loker.id/lokasi-pekerjaan/surakarta" in url and "/page/" not in url:
            return httpx.Response(200, text='<a href="/hrd/staff-hrd-solo.html">HR</a>')
        if "loker.id/hrd/staff-hrd-solo.html" in url:
            return httpx.Response(200, text=LOKER_ID_DETAIL_HTML)
        if url.rstrip("/") == "https://www.lokerjogja.id":
            return httpx.Response(200, text='<a href="https://www.lokerjogja.id/lowongan/hr-generalist/">HR</a>')
        if "lokerjogja.id/lowongan/hr-generalist/" in url:
            return httpx.Response(200, text=LOKERJOGJA_DETAIL_HTML)
        if "disnakerja.com/wp-json" in url:
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 1,
                        "date_gmt": "2026-12-05T10:00:00",
                        "link": "https://www.disnakerja.com/pt-yamazaki/",
                        "title": {"rendered": "PT Yamazaki Indonesia"},
                        "content": {"rendered": "<p>Fresh graduate S1 QA Staff penempatan Bekasi.</p>"},
                    }
                ],
            )
        if "lokerbumn.com/wp-json" in url:
            return httpx.Response(200, json=[])
        if "bursakerjadepnaker.com/wp-json" in url:
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 2,
                        "date_gmt": "2026-12-05T10:00:00",
                        "link": "https://bursakerjadepnaker.com/pt-pelindo/",
                        "title": {"rendered": "Lowongan Kerja PT Pelindo Indonesia"},
                        "content": {"rendered": "<p>Fresh graduate S1 Akuntansi penempatan Surabaya dan Makassar.</p>"},
                    }
                ],
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    loker_jobs = asyncio.run(fetch_loker_id_jobs(cities=("surakarta",), max_pages=1, transport=transport))
    lj_jobs = asyncio.run(fetch_lokerjogja_jobs(max_pages=1, transport=transport))
    wp_jobs = asyncio.run(fetch_wp_id_portal_jobs(per_page=5, transport=transport))

    assert len(loker_jobs) == 1 and loker_jobs[0].source == "lokerid:surakarta"
    assert len(lj_jobs) == 1 and lj_jobs[0].source == "lokerjogja:id"
    assert {j.source for j in wp_jobs} == {"disnakerja:id", "bursakerja:id"}


# ── Multi-region & multi-industry expansion ──────────────────────────────

from app.ingestion.id_portals import (  # noqa: E402
    DEFAULT_LOKER_ID_CATEGORIES,
    DEFAULT_WP_PORTALS,
    DISNAKERJA,
    is_manual_title,
)


def test_default_coverage_spans_regions_and_industries() -> None:
    for city in ("medan", "makassar", "balikpapan", "surabaya", "bandung-kota", "denpasar", "pekanbaru"):
        assert city in DEFAULT_LOKER_ID_CITIES
    assert "bandung" not in DEFAULT_LOKER_ID_CITIES  # Loker.id 404s; the slug is bandung-kota
    for cat in ("human-resources", "akuntansi-keuangan", "hukum-keamanan", "transportation-logistics",
                "teknik", "konstruksi-dan-bangunan", "pabrik-dan-manufaktur", "kesehatan-dan-kedokteran"):
        assert cat in DEFAULT_LOKER_ID_CATEGORIES
    assert {p.source for p in DEFAULT_WP_PORTALS} == {"disnakerja:id", "lokerbumn:id", "bursakerja:id"}


@pytest.mark.parametrize(
    "title,manual",
    [
        ("Operator Produksi", True),
        ("Staff Gudang", True),
        ("Security Officer", True),
        ("Spa Therapist", True),
        ("Admin Gudang", False),
        ("Inventory Analyst Gudang", False),
        ("Physiotherapist", False),
        ("Fisioterapis", False),
        ("Apoteker", False),
        ("Civil Engineer", False),
    ],
)
def test_manual_title_exemptions(title: str, manual: bool) -> None:
    assert is_manual_title(title) is manual


def _jp(**over) -> dict:
    base = {
        "@type": "JobPosting",
        "title": "HR Generalist",
        "datePosted": "2026-12-04",
        "employmentType": "FULL_TIME",
        "description": "Membuka posisi HR Generalist S1 Psikologi.",
        "hiringOrganization": {"name": "PT Nindya"},
        "jobLocation": {"address": {"addressLocality": "Medan", "addressRegion": "Sumatera Utara", "addressCountry": "ID"}},
        "educationRequirements": {"@type": "EducationalOccupationalCredential", "credentialCategory": "bachelor degree"},
        "experienceRequirements": {"@type": "OccupationalExperienceRequirements", "monthsOfExperience": 12},
    }
    base.update(over)
    return base


def test_jsonld_structured_experience_months_and_regional_location() -> None:
    job = jobposting_jsonld_to_job(_jp(), source="lokerid:medan", apply_url="https://www.loker.id/x.html",
                                   fallback_location="Medan, Indonesia", now=NOW)
    assert job is not None
    assert job.location == "Medan, Sumatera Utara, Indonesia"
    assert "Pengalaman minimal 1 tahun" in job.description_text

    too_senior = _jp(experienceRequirements={"@type": "OccupationalExperienceRequirements", "monthsOfExperience": 36})
    assert jobposting_jsonld_to_job(too_senior, source="lokerid:medan", apply_url="https://www.loker.id/x.html",
                                    fallback_location="Medan, Indonesia", now=NOW) is None

    sma_only = _jp(educationRequirements={"@type": "EducationalOccupationalCredential", "credentialCategory": "high school"},
                   description="Membuka posisi HR Admin.")
    assert jobposting_jsonld_to_job(sma_only, source="lokerid:medan", apply_url="https://www.loker.id/x.html",
                                    fallback_location="Medan, Indonesia", now=NOW) is None


def _wp_post(pid: int, cats: list[int], title: str = "PT Kalbe Farma Tbk") -> dict:
    return {
        "id": pid,
        "date_gmt": "2026-12-05T10:00:00",
        "link": f"https://www.disnakerja.com/p{pid}/",
        "title": {"rendered": title},
        "content": {"rendered": "<p>Dibutuhkan Apoteker dan QC Staff, fresh graduate S1 Farmasi, penempatan Makassar.</p>"},
        "categories": cats,
    }


def test_wp_categories_drive_fresh_grad_hint_and_internship_drop() -> None:
    kw = dict(
        source="disnakerja:id",
        now=NOW,
        fresh_grad_category_ids=DISNAKERJA.fresh_grad_category_ids,
        excluded_category_ids=DISNAKERJA.excluded_category_ids,
        full_time_category_ids=DISNAKERJA.full_time_category_ids,
    )
    job = wp_post_to_job(_wp_post(1, [12, 16, 5]), **kw)
    assert job is not None and job.fresh_grad_hint is True and "Makassar" in job.location
    assert wp_post_to_job(_wp_post(2, [13, 5]), **kw) is None  # internship-only post
    mixed = wp_post_to_job(_wp_post(3, [13, 2, 5]), **kw)  # internship + full-time positions
    assert mixed is not None and mixed.fresh_grad_hint is False


def test_wp_fetch_reads_latest_pages_and_industry_categories_once_per_post() -> None:
    seen_params: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        params = dict(req.url.params)
        if "disnakerja.com" not in str(req.url):
            return httpx.Response(200, json=[])
        seen_params.append(params)
        if params.get("categories") == "16":
            return httpx.Response(200, json=[_wp_post(1, [12, 16]), _wp_post(9, [16, 2], "RS Siloam Hospitals")])
        return httpx.Response(200, json=[_wp_post(1, [12, 16])])

    jobs = asyncio.run(fetch_wp_id_portal_jobs(transport=httpx.MockTransport(handler)))
    assert sorted(j.external_id for j in jobs) == ["1", "9"]  # post 1 appears in many feeds, kept once
    pages = {p.get("page") for p in seen_params if "categories" not in p}
    assert pages == {"1", "2"}
    assert {p["categories"] for p in seen_params if "categories" in p} == {str(c) for c in DISNAKERJA.feed_category_ids}


def test_loker_id_categories_dedupe_details_and_budget_regional_cities() -> None:
    requested: list[str] = []
    listing = "".join(f'<a href="/human-resources/staf-hrd/hr-{i}.html">x</a>' for i in range(12))

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        requested.append(url)
        if "/lokasi-pekerjaan/medan" in url or "/lowongan-kerja/human-resources" in url:
            return httpx.Response(200, text=listing)
        if url.endswith(".html"):
            return httpx.Response(200, text=LOKER_ID_DETAIL_HTML.replace("Staff HRD &amp; GA", "HR"))
        return httpx.Response(404)

    jobs = asyncio.run(
        fetch_loker_id_jobs(
            cities=("medan",),
            categories=("human-resources",),
            max_details_per_regional_city=3,
            max_details_per_category=4,
            request_delay=0,
            transport=httpx.MockTransport(handler),
        )
    )
    details = [u for u in requested if u.endswith(".html")]
    assert len(details) == len(set(details)) == 7  # 3 for Medan + 4 new ones from the category page
    assert not any("/lokasi-pekerjaan/medan/page/2" in u for u in requested)  # regional city: 1 page
    sources = {j.source for j in jobs}
    assert sources == {"lokerid:medan", "lokerid:human-resources"}


def test_loker_id_stops_after_repeated_429() -> None:
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        return httpx.Response(429, text="Too Many Requests")

    jobs = asyncio.run(
        fetch_loker_id_jobs(
            cities=DEFAULT_LOKER_ID_CITIES,
            categories=DEFAULT_LOKER_ID_CATEGORIES,
            request_delay=0.001,
            transport=httpx.MockTransport(handler),
        )
    )
    assert jobs == []
    assert len(calls) < 15  # circuit breaker, not ~55 listing pages


def test_jooble_rotating_plan_keeps_core_and_covers_grid_within_a_week() -> None:
    from datetime import timedelta

    from app.ingestion.jooble import (
        DEFAULT_JOOBLE_REQUESTS_PER_RUN,
        JOOBLE_CORE_PAIRS,
        JOOBLE_INDUSTRY_KEYWORDS,
        JOOBLE_REGIONS,
        jooble_query_plan,
    )

    plan = jooble_query_plan(NOW)
    assert len(plan) == len(set(plan)) == DEFAULT_JOOBLE_REQUESTS_PER_RUN
    assert plan[: len(JOOBLE_CORE_PAIRS)] == list(JOOBLE_CORE_PAIRS)
    assert jooble_query_plan(NOW) == plan  # deterministic within a slot
    assert jooble_query_plan(NOW + timedelta(hours=12)) != plan

    covered: set = set()
    for half_day in range(14):  # 7 days at the 12h cooldown
        covered |= set(jooble_query_plan(NOW + timedelta(hours=12 * half_day)))
    assert len(covered) == len(JOOBLE_INDUSTRY_KEYWORDS) * len(JOOBLE_REGIONS)


def test_jooble_default_run_uses_plan_budget() -> None:
    import json

    from app.config import Settings
    from app.ingestion.jooble import DEFAULT_JOOBLE_REQUESTS_PER_RUN, fetch_jooble_id_jobs

    bodies: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json={"jobs": []})

    cfg = Settings(jooble_api_key="jk", gemini_api_key="")
    asyncio.run(fetch_jooble_id_jobs(cfg, now=NOW, transport=httpx.MockTransport(handler)))
    assert len(bodies) == DEFAULT_JOOBLE_REQUESTS_PER_RUN
    assert {b["location"] for b in bodies} - {"Jakarta", "Bekasi", "Tangerang"}  # reaches other regions


def test_karirhub_regional_tier_and_industry_sweep() -> None:
    from app.ingestion import karirhub

    assert karirhub.city_tier("KOTA PEKANBARU") == 1
    assert karirhub.city_tier("KAB. MOROWALI") == 1
    assert karirhub.city_tier("KAB. GROBOGAN") == 2
    base = {
        "id": "x1", "job_type_name": "Full Time", "expires_at": int(NOW.timestamp()) + 86400 * 10,
        "city_name": "KOTA MAKASSAR", "education_id": None,
    }
    assert karirhub.karirhub_list_prefilter({**base, "title": "Admin Gudang"}, NOW)
    assert not karirhub.karirhub_list_prefilter({**base, "title": "Staff Gudang"}, NOW)
    assert "apoteker" in karirhub.DEFAULT_KARIRHUB_INDUSTRY_KEYWORDS
    assert "teknik sipil" in karirhub.DEFAULT_KARIRHUB_INDUSTRY_KEYWORDS
