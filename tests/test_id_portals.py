"""Offline unit tests for Loker.id, Lokerjogja.id, Disnakerja.com, and LokerBUMN.com."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import httpx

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
