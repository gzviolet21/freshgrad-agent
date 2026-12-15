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


def test_jsearch_skips_jooble_only_links():
    assert jsearch_apply_link({"job_apply_link": "https://id.jooble.org/desc/1"}) == ("", "")
    assert (
        jsearch_apply_link(
            {
                "job_apply_link": "https://id.jooble.org/desc/1",
                "apply_options": [{"apply_link": "https://jooble.org/jdp/2", "is_direct": False}],
            }
        )
        == ("", "")
    )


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


# Shapes copied from production Disnakerja pages (2026-12-07).
def _download_list(slug: str, labels: list[str]) -> str:
    items = "".join(
        f'<li><a href="/{slug}/download/?link={i}" class="button" rel="nofollow" target="_blank" title="Apply link {i}">{label}</a></li>'
        for i, label in enumerate(labels, 1)
    )
    return f'<div id="download" class="gmr-download-wrap clearfix col-md-4"><h3 class="widget-title title-synopsis">Link Apply</h3><ul class="gmr-download-list clearfix wp-dark-mode-ignore">{items}</ul></div>'


def _start_apply(slug: str, url: str) -> str:
    return (
        f'<h3 class="widget-title title-synopsis">Start Apply...</h3><p> <a href="https://www.disnakerja.com/{slug}/">X</a> will start in '
        f'<label id="lblTime"></label> seconds.</p><p>Your page will begin automatically. If it doesn&#039;t, please '
        f'<a href="#" onclick="location.href=\'{url}\';" rel="nofollow" title="Apply link X">click here</a>.</p>'
        f'<script>var url = "{url}";var seconds = "5";function DelayRedirect(){{if ( seconds <= 0 ) {{window.location = url;}}}}</script>'
        '<a href="https://www.whatsapp.com/channel/0029VaEkEtmATRSfi8Cund3W">WA</a>'
    )


def _disnakerja_site(posts: dict) -> httpx.MockTransport:
    """posts: wp_id -> dict(slug, body, buttons=[(label, url)] | None, status)."""
    by_slug = {p["slug"]: (pid, p) for pid, p in posts.items()}
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        path = request.url.path
        if path.startswith("/wp-json/wp/v2/posts/"):
            pid = path.rsplit("/", 1)[-1]
            p = posts[pid]
            if p.get("status"):
                return httpx.Response(p["status"])
            return httpx.Response(200, json={"content": {"rendered": p["body"]}})
        slug = path.strip("/").split("/")[0]
        _, p = by_slug[slug]
        buttons = p.get("buttons")
        if not buttons:
            return httpx.Response(302, headers={"location": f"https://www.disnakerja.com/{slug}/"})
        if "link" in request.url.params:
            label, url = buttons[int(request.url.params["link"]) - 1]
            return httpx.Response(200, text=_start_apply(slug, url))
        return httpx.Response(200, text=_download_list(slug, [b[0] for b in buttons]))

    t = httpx.MockTransport(handler)
    t.calls = calls  # type: ignore[attr-defined]
    return t


def test_backfill_follows_disnakerja_apply_button_like_production(tmp_path):
    db = Database(tmp_path / "b.db")
    D = "https://www.disnakerja.com"

    def stored(ext, slug, company, **kw):
        # Rows as production had them: apply_url = post, source_url = post (checked by PR 13 rules).
        job, _ = db.upsert_job(_job(external_id=ext, title=company, company=company, location=kw.pop("loc", "Jakarta, Indonesia"),
                                    apply_url=kw.pop("apply_url", f"{D}/{slug}/"), source_url=f"{D}/{slug}/", **kw))
        return job

    merauke = stored("10521", "lowongan-kerja-merauke-sugar-group", "Merauke Sugar Group", loc="Merauke, Indonesia")
    darya = stored("10957", "pt-darya-varia-laboratoria-tbk", "PT Darya-Varia Laboratoria Tbk", loc="Bogor, Indonesia")
    indo = stored("39191", "pt-indolakto-indofood-dairy-division", "PT Indolakto", loc="Sukabumi, Indonesia",
                  apply_url="mailto:rekrutmen@indomilk.com", recruiter_contact="rekrutmen@indomilk.com")
    gone = stored("1", "pt-hilang", "PT Hilang", loc="Bekasi, Indonesia")
    flaky = stored("2", "pt-flaky", "PT Flaky", loc="Depok, Indonesia")
    bare = stored("3", "pt-tanpa-link", "PT Tanpa Link", loc="Tangerang, Indonesia")

    site = _disnakerja_site({
        "10521": {"slug": "lowongan-kerja-merauke-sugar-group", "body": "<p>Placement: Merauke</p><p>INFO LOWONGAN LAINNYA: <a href=\"https://t.me/disnakerja\">T.ME/DISNAKERJA</a></p>",
                  "buttons": [("Apply | MANAGEMENT TRAINEE (MT) MILLS 2026", "https://mnmsugar.sg.larksuite.com/share/base/form/shrlg1LHrsSizpa6giJciBIG2kb")]},
        "10957": {"slug": "pt-darya-varia-laboratoria-tbk", "body": "<p>Bersedia bekerja dengan sistem shift.</p>",
                  "buttons": [("1. QC Analyst", "https://docs.google.com/forms/d/e/1FAIpQLSejh/closedform"), ("2. QA Inspector", "https://docs.google.com/forms/d/e/2/viewform")]},
        "39191": {"slug": "pt-indolakto-indofood-dairy-division", "body": "<p>Silahkan kirimkan CV lengkap ke: rekrutmen@indomilk.com</p>"},
        "1": {"slug": "pt-hilang", "status": 404},
        "2": {"slug": "pt-flaky", "status": 503},
        "3": {"slug": "pt-tanpa-link", "body": "<p>Lowongan tanpa info lamaran.</p>"},
    })
    counts = asyncio.run(backfill_direct_apply_links(db, delay=0, transport=site))
    assert counts == {"apply_button": 2, "closed_google_form": 1, "email": 1, "gone": 1, "retry": 1, "aggregator": 1}

    got = lambda j: db.get_job_by_short_code(j.short_code)  # noqa: E731
    assert got(merauke).apply_url == "https://mnmsugar.sg.larksuite.com/share/base/form/shrlg1LHrsSizpa6giJciBIG2kb"
    assert got(merauke).source_url == f"{D}/lowongan-kerja-merauke-sugar-group/"
    assert got(darya).apply_url == "https://docs.google.com/forms/d/e/1FAIpQLSejh/closedform"  # first position's button
    assert got(indo).apply_url.startswith("mailto:rekrutmen@indomilk.com") and got(indo).recruiter_contact == "rekrutmen@indomilk.com"
    assert got(bare).apply_url == f"{D}/pt-tanpa-link/"
    assert got(gone).apply_url == f"{D}/pt-hilang/"

    # Second run: only the transient failure is retried.
    site.calls.clear()
    asyncio.run(backfill_direct_apply_links(db, delay=0, transport=site))
    assert site.calls == [f"{D}/wp-json/wp/v2/posts/2?_fields=content"]

    # Re-ingesting the same post (no link in its body) can't downgrade the resolved link.
    again, _ = db.upsert_job(_job(external_id="10521", title="Merauke Sugar Group", company="Merauke Sugar Group",
                                  location="Merauke, Indonesia", apply_url=f"{D}/lowongan-kerja-merauke-sugar-group/",
                                  source_url=f"{D}/lowongan-kerja-merauke-sugar-group/"))
    assert again.apply_url.startswith("https://mnmsugar.sg.larksuite.com/")


def test_backfill_skips_direct_sources_and_checked_rows(tmp_path):
    db = Database(tmp_path / "s.db")
    db.upsert_job(_job(source="kalibrr:id", external_id="k9", apply_url="https://www.kalibrr.com/c/x/jobs/9"))
    job, _ = db.upsert_job(_job(external_id="7", source_url=DISNAKERJA_POST))
    db.set_job_apply_link(job.id, apply_url=DISNAKERJA_POST, source_url=DISNAKERJA_POST)
    assert db.list_unchecked_promoter_jobs(("disnakerja.com", "kalibrr.com")) == []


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


def test_backfill_follows_lokerbumn_domain_redirect(tmp_path):
    # Production: lokerbumn.com 301s to www.lokerbumn.com (the first version retried forever).
    db = Database(tmp_path / "r.db")
    job, _ = db.upsert_job(_job(source="lokerbumn:id", external_id="77", company="PT Pertamina Training and Consulting",
                                apply_url="https://lokerbumn.com/rekrutmen-admin-support-ptc/14/2026/",
                                source_url="https://lokerbumn.com/rekrutmen-admin-support-ptc/14/2026/"))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.lokerbumn.com" and request.url.path.endswith("/posts/77"):
            return httpx.Response(200, json={"content": {"rendered": '<p>Daftar: <a href="https://recruitment.pertamina-ptc.com/guest/joblist">di sini</a></p>'}})
        return httpx.Response(301, headers={"location": str(request.url).replace("://lokerbumn.com", "://www.lokerbumn.com")})

    counts = asyncio.run(backfill_direct_apply_links(db, delay=0, transport=httpx.MockTransport(handler)))
    assert counts == {"direct": 1}
    assert db.get_job_by_short_code(job.short_code).apply_url == "https://recruitment.pertamina-ptc.com/guest/joblist"


# ── Google Form links survive re-ingest (Agrinas "Staf Human Capital", 2026-12-15) ──

from app.ingestion.apply_backfill import REVERTED_RECHECK_TASK  # noqa: E402
from app.ingestion.id_portals import wp_post_to_jobs  # noqa: E402

AGRINAS_SLUG = "pt-agrinas-pangan-nusantara-persero"
AGRINAS_POST = f"https://www.disnakerja.com/{AGRINAS_SLUG}/"
AGRINAS_FORM = "https://docs.google.com/forms/d/e/1FAIpQLSdAm41m8gS7DWYwiKhaKk-lQRGFi89qcVM5b8MHLg351Lp6zQ/viewform"
# Body shape from /wp-json/wp/v2/posts/10337 (2026-12-15): no apply link in the text, the
# Google Form is only behind the APPLY NOW button ({post}/download/?link=1).
_AGRINAS_SECTION = (
    "<p>Penempatan: Kantor Pusat – Jakarta</p><p>Kualifikasi:</p><ul>"
    "<li>Pendidikan minimal S1 Manajemen, Psikologi, Administrasi, atau bidang terkait.</li>"
    "<li>Memiliki pengalaman minimal 1–2 tahun di bidang Human Capital atau Human Resources.</li></ul>"
)
AGRINAS_BODY = (
    "<p>PT Agrinas Pangan Nusantara (Persero) adalah Badan Usaha Milik Negara (BUMN) di sektor pangan.</p><hr />"
    f"<p><strong>1. STAF HUMAN CAPITAL (HC)</strong></p>{_AGRINAS_SECTION}"
    f"<p><strong>2. STAF ADMIN PAYROLL</strong></p>{_AGRINAS_SECTION}"
    "<p>⚠️ Rekrutmen PT Agrinas Pangan Nusantara (Persero) tidak dipungut biaya apapun!</p>"
    '<p>INFO LOWONGAN LAINNYA, DAPAT DITEMUKAN DI: <a href="https://www.whatsapp.com/channel/0029VaEkEtmATRSfi8Cund3W">T.ME/DISNAKERJA</a></p>'
)


def _agrinas_post() -> dict:
    return {
        "id": 10337, "link": AGRINAS_POST, "date_gmt": "2026-12-12T11:55:20",
        "title": {"rendered": "PT Agrinas Pangan Nusantara (Persero)"},
        "content": {"rendered": AGRINAS_BODY}, "categories": [12],
    }


def test_google_form_ranks_as_direct_not_aggregator():
    assert apply_url_score(AGRINAS_FORM) == 3
    assert apply_url_score("https://forms.gle/abc") == 3
    assert apply_url_score("https://docs.google.com/document/d/x") == 1
    assert apply_url_score("https://www.google.com/search?q=lowongan") == 1


def test_resolved_google_form_survives_reingest_of_the_post(tmp_path):
    db = Database(tmp_path / "agrinas.db")
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    jobs = wp_post_to_jobs(_agrinas_post(), source="disnakerja:id", now=now)
    assert [j.title for j in jobs][:1] == ["STAF HUMAN CAPITAL (HC)"]
    db.upsert_jobs_batch(jobs)

    site = _disnakerja_site({"10337": {"slug": AGRINAS_SLUG, "body": AGRINAS_BODY,
                                        "buttons": [("Apply via Google Form", AGRINAS_FORM)]}})
    counts = asyncio.run(backfill_direct_apply_links(db, delay=0, transport=site))
    assert counts["apply_button"] == len(jobs)
    hc = db.get_job_by_short_code(db.upsert_job(jobs[0])[0].short_code)  # next ingest of the same post
    assert hc.apply_url == AGRINAS_FORM
    assert hc.source_url == AGRINAS_POST

    db.upsert_jobs_batch(wp_post_to_jobs(_agrinas_post(), source="disnakerja:id", now=now))
    assert db.get_job_by_short_code(hc.short_code).apply_url == AGRINAS_FORM


def test_rows_reverted_to_the_post_are_resolved_once_more(tmp_path):
    db = Database(tmp_path / "reverted.db")
    job, _ = db.upsert_job(_job(external_id="10337-2", title="STAF HUMAN CAPITAL (HC)",
                                company="PT Agrinas Pangan Nusantara (Persero)",
                                apply_url=AGRINAS_POST, source_url=AGRINAS_POST))
    # Production state: checked earlier, Lamar still opens the post.
    with sqlite3.connect(tmp_path / "reverted.db") as conn:
        conn.execute("UPDATE jobs SET apply_checked_at = '2026-12-13T10:00:00+00:00' WHERE id = ?", (job.id,))
    site = _disnakerja_site({"10337": {"slug": AGRINAS_SLUG, "body": AGRINAS_BODY,
                                        "buttons": [("Apply via Google Form", AGRINAS_FORM)]}})
    assert asyncio.run(backfill_direct_apply_links(db, delay=0, transport=site)) == {"apply_button": 1}
    assert db.get_job_by_short_code(job.short_code).apply_url == AGRINAS_FORM
    assert db.get_task_last_run(REVERTED_RECHECK_TASK) is not None

    # A post that really has no button is rechecked once, not on every run.
    bare, _ = db.upsert_job(_job(external_id="3", company="PT Tanpa Link", apply_url=f"https://www.disnakerja.com/pt-tanpa-link/",
                                 source_url="https://www.disnakerja.com/pt-tanpa-link/"))
    with sqlite3.connect(tmp_path / "reverted.db") as conn:
        conn.execute("UPDATE jobs SET apply_checked_at = '2026-12-13T10:00:00+00:00' WHERE id = ?", (bare.id,))
    site = _disnakerja_site({"3": {"slug": "pt-tanpa-link", "body": "<p>Lowongan tanpa info lamaran.</p>"}})
    assert asyncio.run(backfill_direct_apply_links(db, delay=0, transport=site)) == {"aggregator": 1}
    site.calls.clear()
    assert asyncio.run(backfill_direct_apply_links(db, delay=0, transport=site)) == {}
    assert site.calls == []
