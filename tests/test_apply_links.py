"""Direct apply links for aggregator posts (Disnakerja / LokerBUMN / Loker.id / JSearch)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from app.db import Database
from app.ingestion.apply_links import find_direct_apply, is_promoter_url
from app.ingestion.ats import jsearch_apply_link
from app.ingestion.dedup import apply_url_score, merge_jobs
from app.ingestion.id_portals import jobposting_jsonld_to_job, wp_post_to_job
from app.ingestion.pipeline import apply_link_kind
from app.models import Job

DISNAKERJA_POST = "https://www.disnakerja.com/job/pt-astra-honda-motor-2/"

# Shaped like a real Disnakerja body: share buttons, "Baca juga" internal links,
# requirements, then a "Cara Melamar" section with the employer's link.
DISNAKERJA_BODY = """
<p>PT Astra Honda Motor membuka lowongan Management Trainee untuk fresh graduate S1.</p>
<p><strong>Baca juga:</strong> <a href="https://www.disnakerja.com/job/pt-indofood-1/">Lowongan PT Indofood</a></p>
<p>Kualifikasi:</p><ul><li>S1 semua jurusan</li><li>Penempatan Jakarta</li></ul>
<p>Follow kami di <a href="https://www.instagram.com/disnakerja">Instagram</a> dan
<a href="https://t.me/disnakerja">Telegram</a></p>
<h3>Cara Melamar</h3>
<p>Silakan mendaftar melalui link berikut: <a href="https://career.astra-honda.com/job/mt-2026" target="_blank">Daftar Sekarang</a></p>
<p><a href="https://www.disnakerja.com/category/fresh-graduate/">Lowongan Fresh Graduate lainnya</a></p>
"""


def _wp_post(body: str, title: str = "PT Astra Honda Motor", link: str = DISNAKERJA_POST) -> dict:
    return {
        "id": 991,
        "link": link,
        "date_gmt": "2026-12-06T02:00:00",
        "title": {"rendered": title},
        "content": {"rendered": body},
        "categories": [12],
    }


NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)


# ── Link scoring ─────────────────────────────────────────────────────────


def test_picks_careers_link_over_share_and_internal_links():
    link = find_direct_apply(DISNAKERJA_BODY, page_url=DISNAKERJA_POST, company="PT Astra Honda Motor")
    assert link is not None
    assert link.url == "https://career.astra-honda.com/job/mt-2026"
    assert link.kind == "careers"


def test_ats_beats_company_homepage():
    body = """
    <p>Tentang perusahaan: <a href="https://www.unilever.co.id/">Unilever Indonesia</a></p>
    <p>Cara melamar: <a href="https://unilever.wd3.myworkdayjobs.com/Unilever_Experienced_Careers/job/Jakarta/MT_R-123">Apply</a></p>
    """
    link = find_direct_apply(body, page_url=DISNAKERJA_POST, company="PT Unilever Indonesia Tbk")
    assert link is not None and link.kind == "ats"
    assert "myworkdayjobs.com" in link.url


def test_google_form_and_shortlink_count_as_form():
    body = '<p>Link pendaftaran: <a href="https://forms.gle/AbCdEf123">klik di sini</a></p>'
    link = find_direct_apply(body, page_url=DISNAKERJA_POST, company="PT Sinar Jaya")
    assert link is not None and link.kind == "form"
    assert link.url == "https://forms.gle/AbCdEf123"


def test_bumn_rekrutmen_portal_written_as_plain_text():
    body = (
        "<p>Pendaftaran dilakukan secara online melalui website "
        "https://rekrutmen.bumn.go.id/ paling lambat 20 Desember 2026.</p>"
    )
    link = find_direct_apply(body, page_url="https://www.lokerbumn.com/2026/12/rbb.html", company="Rekrutmen Bersama BUMN")
    assert link is not None and link.kind == "ats"
    assert link.url == "https://rekrutmen.bumn.go.id/"


def test_unrelated_external_link_without_apply_cue_is_ignored():
    body = (
        '<p>PT Maju Jaya adalah distributor. Data dari <a href="https://www.bps.go.id/statistik">BPS</a>.</p>'
        "<p>Kirim CV ke hrd@majujaya.co.id</p>"
    )
    assert find_direct_apply(body, page_url=DISNAKERJA_POST, company="PT Maju Jaya") is None


def test_links_to_other_promoters_and_images_are_ignored():
    body = """
    <p><a href="https://www.loker.id/lowongan-kerja/abc">Daftar di loker.id</a></p>
    <p><a href="https://www.disnakerja.com/wp-content/uploads/2026/12/poster.jpg">Daftar</a></p>
    <p><a href="https://wa.me/628123456789">Daftar via WhatsApp</a></p>
    """
    assert find_direct_apply(body, page_url=DISNAKERJA_POST, company="PT Abc") is None


def test_company_domain_link_with_apply_text_is_kept():
    body = '<p>Cara melamar: kunjungi <a href="https://www.mayora.com/id/join">Apply di sini</a></p>'
    link = find_direct_apply(body, page_url=DISNAKERJA_POST, company="PT Mayora Indah Tbk")
    assert link is not None and link.url == "https://www.mayora.com/id/join"


def test_html_entities_in_href_are_unescaped():
    body = '<p>Daftar: <a href="https://jobs.lever.co/acme/123?lever-source=x&amp;ref=y">Apply</a></p>'
    link = find_direct_apply(body, page_url=DISNAKERJA_POST, company="Acme")
    assert link is not None and link.url == "https://jobs.lever.co/acme/123?lever-source=x&ref=y"


def test_is_promoter_url():
    assert is_promoter_url("https://www.disnakerja.com/job/x/")
    assert is_promoter_url("https://www.lokerbumn.com/2026/12/x.html")
    assert not is_promoter_url("https://career.astra-honda.com/job/x")


# ── Source wiring ────────────────────────────────────────────────────────


def test_wp_post_uses_direct_link_and_keeps_post_as_source_url():
    job = wp_post_to_job(_wp_post(DISNAKERJA_BODY), source="disnakerja:id", now=NOW, fresh_grad_category_ids=(12,))
    assert job is not None
    assert job.apply_url == "https://career.astra-honda.com/job/mt-2026"
    assert job.source_url == DISNAKERJA_POST
    assert apply_link_kind(job) == "direct"


def test_wp_post_with_only_hr_email_opens_the_inbox():
    # Like Disnakerja's Indolakto post: no apply link, "kirim CV ke rekrutmen@...".
    body = (
        "<p>PT Indolakto (Indofood Dairy Division) membuka lowongan QC Staff fresh graduate S1 penempatan Jakarta.</p>"
        "<p>Cara melamar: kirim CV ke rekrutmen@indomilk.com</p>"
        '<p>Info lain: <a href="https://www.disnakerja.com/job/pt-indofood-1/">Lowongan Indofood</a></p>'
    )
    job = wp_post_to_job(_wp_post(body, title="PT Indolakto"), source="disnakerja:id", now=NOW, fresh_grad_category_ids=(12,))
    assert job is not None
    assert job.apply_url == "mailto:rekrutmen@indomilk.com?subject=Lamaran%20PT%20Indolakto"
    assert job.recruiter_contact == "rekrutmen@indomilk.com"
    assert job.source_url == DISNAKERJA_POST
    assert apply_link_kind(job) == "email"


def test_wp_post_with_no_link_or_email_falls_back_to_post():
    body = "<p>PT Maju Jaya membuka lowongan Admin Staff fresh graduate S1 penempatan Bekasi.</p><p>Hubungi info@disnakerja.com untuk pasang iklan.</p>"
    job = wp_post_to_job(_wp_post(body, title="PT Maju Jaya"), source="disnakerja:id", now=NOW, fresh_grad_category_ids=(12,))
    assert job is not None
    assert job.apply_url == DISNAKERJA_POST
    assert job.recruiter_contact == ""
    assert apply_link_kind(job) == "aggregator"


def test_refetch_upgrades_stored_post_link_to_mailto(tmp_path):
    db = Database(tmp_path / "m.db")
    stored, _ = db.upsert_job(_job(source_url=DISNAKERJA_POST))
    again, _ = db.upsert_job(_job(apply_url="mailto:hr@acme.co.id", recruiter_contact="hr@acme.co.id", source_url=DISNAKERJA_POST))
    assert again.id == stored.id and again.apply_url == "mailto:hr@acme.co.id"
    assert apply_url_score("mailto:hr@acme.co.id") > apply_url_score(DISNAKERJA_POST)
    assert apply_url_score("mailto:hr@acme.co.id") < apply_url_score("https://career.acme.co.id/1")


def test_loker_id_jsonld_description_link():
    page = "https://www.loker.id/lowongan-kerja/finance-staff-pt-sumber-alfaria-trijaya"
    item = {
        "@type": "JobPosting",
        "title": "Finance Staff",
        "datePosted": "2026-12-05",
        "employmentType": "FULL_TIME",
        "hiringOrganization": {"name": "PT Sumber Alfaria Trijaya Tbk"},
        "jobLocation": {"address": {"addressLocality": "Tangerang", "addressCountry": "ID"}},
        "description": (
            "<p>Fresh graduate S1 Akuntansi, penempatan Tangerang.</p>"
            '<p>Cara melamar: <a href="https://alfagroup.co.id/career/finance-staff">Lamar sekarang</a></p>'
        ),
    }
    job = jobposting_jsonld_to_job(item, source="lokerid:tangerang", apply_url=page, fallback_location="Tangerang, Indonesia", now=NOW)
    assert job is not None
    assert job.apply_url == "https://alfagroup.co.id/career/finance-staff"
    assert job.source_url == page
    assert job.external_id == "finance-staff-pt-sumber-alfaria-trijaya"


# ── JSearch ──────────────────────────────────────────────────────────────


def test_jsearch_prefers_direct_option():
    item = {
        "job_apply_link": "https://id.linkedin.com/jobs/view/123",
        "job_apply_is_direct": False,
        "apply_options": [
            {"publisher": "LinkedIn", "apply_link": "https://id.linkedin.com/jobs/view/123", "is_direct": False},
            {"publisher": "Disnakerja", "apply_link": "https://www.disnakerja.com/job/x/", "is_direct": False},
            {"publisher": "Acme Careers", "apply_link": "https://careers.acme.co.id/jobs/42", "is_direct": True},
        ],
    }
    assert jsearch_apply_link(item) == ("https://careers.acme.co.id/jobs/42", "https://id.linkedin.com/jobs/view/123")


def test_jsearch_without_direct_flag_uses_best_host():
    item = {
        "job_apply_link": "https://id.jooble.org/desc/1",
        "apply_options": [
            {"apply_link": "https://www.kalibrr.com/c/acme/jobs/1/x", "is_direct": False},
            {"apply_link": "https://id.jooble.org/desc/1", "is_direct": False},
        ],
    }
    assert jsearch_apply_link(item) == ("https://www.kalibrr.com/c/acme/jobs/1/x", "https://id.jooble.org/desc/1")


def test_jsearch_main_link_direct_or_no_options():
    assert jsearch_apply_link({"job_apply_link": "https://x.co/1", "job_apply_is_direct": True}) == ("https://x.co/1", "")
    assert jsearch_apply_link({"job_apply_link": "https://x.co/1"}) == ("https://x.co/1", "")
    assert jsearch_apply_link({}) == ("", "")


# ── Dedup + DB ───────────────────────────────────────────────────────────


def _job(**kw) -> Job:
    base = dict(external_id="1", source="disnakerja:id", title="Finance Staff", company="PT Acme", location="Jakarta, Indonesia", apply_url=DISNAKERJA_POST)
    base.update(kw)
    return Job(**base)


def test_promoter_hosts_rank_below_job_boards():
    assert apply_url_score(DISNAKERJA_POST) == 1
    assert apply_url_score("https://www.lokerbumn.com/x") == 1
    assert apply_url_score("https://www.kalibrr.com/c/acme/jobs/1") > apply_url_score(DISNAKERJA_POST)


def test_merge_keeps_direct_link_and_source_url():
    agg = _job(source_url=DISNAKERJA_POST)
    kalibrr = _job(source="kalibrr:id", external_id="k1", apply_url="https://www.kalibrr.com/c/acme/jobs/1")
    merged = merge_jobs(agg, kalibrr)
    assert merged.apply_url == "https://www.kalibrr.com/c/acme/jobs/1"
    assert merged.source_url == DISNAKERJA_POST


def test_source_url_round_trips_and_refetch_upgrades_link(tmp_path):
    db = Database(tmp_path / "t.db")
    stored, _ = db.upsert_job(_job(source_url=DISNAKERJA_POST))
    assert stored.apply_url == DISNAKERJA_POST and stored.source_url == DISNAKERJA_POST
    # Next ingest finds the careers link in the same post: same row, upgraded link.
    again, is_new = db.upsert_job(_job(apply_url="https://career.acme.co.id/1", source_url=DISNAKERJA_POST))
    assert not is_new and again.id == stored.id and again.short_code == stored.short_code
    assert again.apply_url == "https://career.acme.co.id/1"
    assert db.get_job_by_short_code(stored.short_code).source_url == DISNAKERJA_POST


def test_migration_adds_source_url_to_old_db(tmp_path):
    path = tmp_path / "old.db"
    Database(path)
    with sqlite3.connect(path) as conn:
        conn.execute("ALTER TABLE jobs DROP COLUMN source_url")
    db = Database(path)
    with sqlite3.connect(path) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
    assert "source_url" in cols
    stored, _ = db.upsert_job(_job())
    assert stored.source_url == ""


# ── Backfill of rows stored before the fix ───────────────────────────────

import asyncio  # noqa: E402

import httpx  # noqa: E402

from app.ingestion.apply_backfill import backfill_direct_apply_links  # noqa: E402

DARYA_POST = "https://www.disnakerja.com/pt-darya-varia-laboratoria-tbk/"


def test_backfill_upgrades_old_wp_rows_and_marks_them_checked(tmp_path):
    db = Database(tmp_path / "b.db")
    # Stored before PR 13: apply_url = post, no source_url.
    darya, _ = db.upsert_job(_job(external_id="555", title="PT Darya-Varia Laboratoria Tbk", company="PT Darya-Varia Laboratoria Tbk", apply_url=DARYA_POST))
    indo, _ = db.upsert_job(_job(external_id="556", title="PT Indolakto", company="PT Indolakto", location="Bogor, Indonesia", apply_url="https://www.disnakerja.com/pt-indolakto/"))
    bare, _ = db.upsert_job(_job(external_id="557", title="PT Tanpa Link", company="PT Tanpa Link", location="Depok, Indonesia", apply_url="https://www.disnakerja.com/pt-tanpa-link/"))
    gone, _ = db.upsert_job(_job(external_id="558", title="PT Hilang", company="PT Hilang", location="Bekasi, Indonesia", apply_url="https://www.disnakerja.com/pt-hilang/"))
    flaky, _ = db.upsert_job(_job(external_id="559", title="PT Flaky", company="PT Flaky", location="Tangerang, Indonesia", apply_url="https://www.disnakerja.com/pt-flaky/"))
    kalibrr, _ = db.upsert_job(_job(source="kalibrr:id", external_id="k9", title="Other", company="Other Co", apply_url="https://www.kalibrr.com/c/x/jobs/9"))

    bodies = {
        "555": '<p>Cara melamar: <a href="https://career.darya-varia.com/vacancy/123">Apply Here</a></p>',
        "556": "<p>Silahkan kirimkan CV lengkap ke: rekrutmen@indomilk.com</p>",
        "557": "<p>Lowongan tanpa info lamaran.</p>",
    }
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        post_id = request.url.path.rstrip("/").rsplit("/", 1)[-1]
        if post_id == "558":
            return httpx.Response(404, json={"code": "rest_post_invalid_id"})
        if post_id == "559":
            return httpx.Response(503)
        return httpx.Response(200, json={"content": {"rendered": bodies[post_id]}})

    counts = asyncio.run(backfill_direct_apply_links(db, delay=0, transport=httpx.MockTransport(handler)))
    assert counts == {"direct": 1, "email": 1, "aggregator": 1, "gone": 1, "retry": 1}
    assert all("/wp-json/wp/v2/posts/" in u for u in calls) and len(calls) == 5

    d = db.get_job_by_short_code(darya.short_code)
    assert d.apply_url == "https://career.darya-varia.com/vacancy/123" and d.source_url == DARYA_POST
    i = db.get_job_by_short_code(indo.short_code)
    assert i.apply_url.startswith("mailto:rekrutmen@indomilk.com") and i.recruiter_contact == "rekrutmen@indomilk.com"
    b = db.get_job_by_short_code(bare.short_code)
    assert b.apply_url == b.source_url == "https://www.disnakerja.com/pt-tanpa-link/"
    assert db.get_job_by_short_code(gone.short_code).source_url  # checked, not retried
    assert db.get_job_by_short_code(flaky.short_code).source_url == ""  # retried next run
    assert db.get_job_by_short_code(kalibrr.short_code).source_url == ""  # not a promoter link

    # Second run only retries the flaky one.
    calls.clear()
    asyncio.run(backfill_direct_apply_links(db, delay=0, transport=httpx.MockTransport(handler)))
    assert len(calls) == 1 and calls[0].endswith("/posts/559?_fields=content")


def test_backfill_reads_loker_id_jsonld(tmp_path):
    db = Database(tmp_path / "l.db")
    page = "https://www.loker.id/lowongan-kerja/qc-staff-pt-abc"
    job, _ = db.upsert_job(_job(source="lokerid:bogor", external_id="qc-staff-pt-abc", company="PT Abc Farma", apply_url=page))
    html_page = (
        '<html><script type="application/ld+json">{"@type":"JobPosting","title":"QC Staff",'
        '"description":"<p>Daftar melalui <a href=\\"https://forms.gle/XyZ\\">link pendaftaran</a></p>"}</script></html>'
    )
    transport = httpx.MockTransport(lambda req: httpx.Response(200, text=html_page))
    counts = asyncio.run(backfill_direct_apply_links(db, delay=0, transport=transport))
    assert counts == {"direct": 1}
    assert db.get_job_by_short_code(job.short_code).apply_url == "https://forms.gle/XyZ"
