"""Vi's round-2 card feedback (2026-12-12, Tempo Scan card).

#1 the card title was the company name; #2 an off-track role still scored 78%;
#3 "Kenapa cocok" described the company; #4 "Lamar" opened a company page, not the job;
#5-#7 chips cut off, reasons clamped, red "Lewati".
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.ai.matcher import (
    _JudgeOutput,
    _JudgeVerdict,
    _is_company_blurb,
    _passes_hard_filters,
    is_off_track,
    rank_jobs_for_user,
    title_is_company_only,
)
from app.db import Database
from app.ingestion.apply_backfill import _label_overlap
from app.ingestion.apply_links import find_direct_apply
from app.ingestion.id_portals import extract_wp_positions, wp_post_to_jobs
from app.models import Job, StructuredCV, User, UserCV

NOW = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)
WEB = Path(__file__).resolve().parents[1] / "app" / "web"
JS = (WEB / "app.js").read_text(encoding="utf-8")
CSS = (WEB / "app.css").read_text(encoding="utf-8")

TEMPO_BODY = """
<p>PT Tempo Scan Pacific Tbk adalah perusahaan farmasi, kosmetik dan produk konsumen.</p>
<p>Saat ini PT Tempo Scan Pacific Tbk membuka lowongan untuk posisi berikut:</p>
<h2>Marketing Administration Staff</h2>
<p><strong>Kualifikasi:</strong></p>
<ul><li>Pendidikan D3/S1 Administrasi, Manajemen, Komunikasi</li><li>Fresh graduate dipersilakan</li></ul>
<p>Penempatan Jakarta Selatan</p>
<p><a href="https://www.temposcangroup.com/divisi/distribusi">PT Tempo Scan Pacific Tbk</a></p>
"""

MULTI_BODY = """
<p>PT Kimia Jaya membuka kesempatan berkarier.</p>
<p><strong>1. QC Staff</strong></p>
<ul><li>S1 Teknik Kimia / Kimia, fresh graduate</li><li>Penempatan Cikarang</li></ul>
<p><strong>2. Process Engineer</strong></p>
<ul><li>S1 Teknik Kimia, 0-1 tahun pengalaman</li></ul>
<p><strong>3. Magang Produksi</strong></p>
<ul><li>Mahasiswa tingkat akhir</li></ul>
<p><strong>Cara Melamar:</strong> kirim CV melalui tombol di bawah.</p>
"""


def _post(body: str, title: str = "PT Tempo Scan Pacific Tbk", pid: int = 501) -> dict:
    return {
        "id": pid,
        "date_gmt": "2026-12-11T03:00:00",
        "link": f"https://www.disnakerja.com/job/{pid}/",
        "title": {"rendered": title},
        "content": {"rendered": body},
        "categories": [2],
    }


# ── #1 role name instead of company name ────────────────────────────────


def test_position_is_read_from_the_post_body() -> None:
    positions = extract_wp_positions(TEMPO_BODY, "PT Tempo Scan Pacific Tbk")
    assert [p for p, _ in positions] == ["Marketing Administration Staff"]
    assert "Administrasi, Manajemen, Komunikasi" in positions[0][1]

    jobs = wp_post_to_jobs(_post(TEMPO_BODY), source="disnakerja:id", now=NOW)
    assert len(jobs) == 1
    job = jobs[0]
    assert job.title == "Marketing Administration Staff"
    assert job.company == "PT Tempo Scan Pacific Tbk"
    assert job.external_id == "501"  # same id as before, so re-ingest fixes the stored row
    assert "Jakarta Selatan" in job.location


def test_multi_position_post_becomes_one_card_per_role() -> None:
    jobs = wp_post_to_jobs(_post(MULTI_BODY, title="PT Kimia Jaya", pid=77), source="disnakerja:id", now=NOW)
    assert [j.title for j in jobs] == ["QC Staff", "Process Engineer"]  # magang dropped
    assert [j.external_id for j in jobs] == ["77", "77-1"]
    assert "Cikarang" in jobs[0].description_text and "Cikarang" not in jobs[1].description_text.split("Process Engineer", 1)[1]


def test_posisi_text_fallback() -> None:
    body = "<p>Dibutuhkan segera. Posisi: Admin Staff, fresh graduate S1.</p>"
    assert [p for p, _ in extract_wp_positions(body, "PT Maju")] == ["Admin Staff"]


def test_card_whose_title_is_only_the_company_is_hidden() -> None:
    user = User(id=1, channel_user_id="1", target_locations=["Indonesia"], created_at=NOW)
    base = dict(external_id="x", source="disnakerja:id", company="PT Tempo Scan Pacific Tbk", location="Jakarta",
                country="Indonesia", min_yoe=0, max_yoe=2, apply_url="https://www.disnakerja.com/job/1/")
    bad = Job(title="PT Tempo Scan Pacific Tbk", **base)
    bad2 = Job(title="Lowongan Kerja PT Tempo Scan Pacific", **{**base, "company": "PT Tempo Scan Pacific"})
    good = Job(title="Marketing Administration Staff", **base)
    assert title_is_company_only(bad) and title_is_company_only(bad2)
    assert not title_is_company_only(good)
    assert not _passes_hard_filters(user, bad)
    assert _passes_hard_filters(user, good)


# ── #2 off-track roles never get a score ─────────────────────────────────

ROLES = ["Process Engineer", "R&D / New Product Development", "Quality Control"]


def _job(title: str) -> Job:
    return Job(external_id=title, source="t", title=title, company="PT A", location="Jakarta", country="Indonesia",
               min_yoe=0, max_yoe=1, apply_url="https://a.co.id/karir/1",
               description_text=f"{title}. Fresh graduate S1. Farmasi, kosmetik.")


def test_off_track_titles() -> None:
    assert is_off_track(ROLES, _job("Marketing Administration Staff"))
    assert is_off_track(ROLES, _job("Sales Executive"))
    assert not is_off_track(ROLES, _job("QC Staff"))
    assert not is_off_track(ROLES, _job("Production Engineer"))  # adjacent track
    assert not is_off_track(ROLES, _job("Management Trainee"))  # open to any degree
    assert not is_off_track(ROLES, _job("Community Officer"))  # unknown title: not our call
    assert not is_off_track([], _job("Sales Executive"))


# ── #3 a company blurb is not a fit reason ───────────────────────────────


class _Judge:
    is_live = True

    def __init__(self, reasons: list[str], score: int = 78) -> None:
        self.reasons, self.score = reasons, score

    def generate_json(self, prompt, schema_cls, **_kwargs):
        assert schema_cls is _JudgeOutput
        assert "Never describe the company" in prompt
        return _JudgeOutput(verdicts=[_JudgeVerdict(job_index=1, score=self.score, is_good_fit=True, fit_reasons=self.reasons)])


def _cv() -> UserCV:
    return UserCV(id=1, user_id=1, raw_text="", updated_at=NOW,
                  structured=StructuredCV(skills=["HPLC"], inferred_roles=["Quality Control"]))


def test_company_blurb_reasons_are_dropped_and_score_falls() -> None:
    job = _job("QC Staff").model_copy(update={"company": "PT Tempo Scan Pacific Tbk"})
    blurb = "PT Tempo Scan Pacific Tbk bergerak di bidang farmasi, kosmetik, dan konsumen"
    assert _is_company_blurb(blurb, job)
    assert not _is_company_blurb("Pengalaman HPLC kamu dipakai di lab QC", job)

    user = User(id=1, channel_user_id="1", target_locations=["Indonesia"], created_at=NOW)
    ranked = rank_jobs_for_user(user, _cv(), [job], _Judge([blurb], score=90), top_k=3)
    assert len(ranked) == 1
    _, score, reasons = ranked[0]
    assert score == 0.8 and blurb not in reasons and reasons  # stage-1 evidence instead
    # Judge only gave a blurb and there is no CV evidence either: the job is not shown.
    bare = UserCV(id=1, user_id=1, raw_text="", updated_at=NOW, structured=StructuredCV(inferred_roles=["Quality Control"]))
    job2 = job.model_copy(update={"title": "Staff", "description_text": "Fresh graduate."})
    assert rank_jobs_for_user(user, bare, [job2], _Judge([blurb]), top_k=3) == []


# ── #4 Lamar goes to the job, not a company page ─────────────────────────


def test_plain_company_page_is_not_an_apply_link() -> None:
    assert find_direct_apply(TEMPO_BODY, page_url="https://www.disnakerja.com/job/501/", company="PT Tempo Scan Pacific Tbk") is None
    with_apply = TEMPO_BODY + '<p>Cara melamar: <a href="https://www.temposcangroup.com/apply">Daftar di sini</a></p>'
    link = find_direct_apply(with_apply, page_url="https://www.disnakerja.com/job/501/", company="PT Tempo Scan Pacific Tbk")
    assert link is not None and link.url == "https://www.temposcangroup.com/apply"
    careers = TEMPO_BODY + '<p><a href="https://www.temposcangroup.com/karir/marketing-administration-staff">link</a></p>'
    link = find_direct_apply(careers, page_url="https://www.disnakerja.com/job/501/", company="PT Tempo Scan Pacific Tbk")
    assert link is not None and link.url.endswith("/karir/marketing-administration-staff")


def test_apply_button_matching_the_position_wins() -> None:
    assert _label_overlap("Apply Marketing Administration Staff", "Marketing Administration Staff") == 3
    assert _label_overlap("Apply QC Staff", "Marketing Administration Staff") == 1


def test_links_picked_at_ingest_are_rechecked(tmp_path) -> None:
    db = Database(str(tmp_path / "t.db"))
    job, _ = db.upsert_job(Job(external_id="501", source="disnakerja:id", title="Marketing Administration Staff",
                               company="PT Tempo Scan Pacific Tbk", location="Jakarta", country="Indonesia",
                               min_yoe=0, max_yoe=2, apply_url="https://www.temposcangroup.com/divisi/distribusi",
                               source_url="https://www.disnakerja.com/job/501/"))
    assert [j.id for j in db.list_unchecked_promoter_jobs(("disnakerja.com",))] == [job.id]


# ── #5-#7 chips, reasons, Lewati ─────────────────────────────────────────


def test_chips_are_shortened_not_ellipsized() -> None:
    assert 'selatan: "Jaksel"' in JS and "function compactLocation(text)" in JS
    assert 'return "Sampai terisi"' in JS
    assert 'yoe_short: "{min}–{max} thn"' in JS and 'salary_short: "Gaji ?"' in JS
    assert 'tr("yoe_short"' in JS and 'tr("salary_short")' in JS


def test_both_reasons_show_in_full_and_skip_is_neutral() -> None:
    assert ".swipe-card .reason-text {" not in CSS
    assert "reasons-list li:nth-child(n + 2) { display: none; }" not in CSS
    assert ".btn-bar.is-skip { color: var(--text);" in CSS and "is-skip { color: var(--danger)" not in CSS


# ── #4 follow-up: the Tempo Scan row already stored with the division page ──

TEMPO_INFO = "https://www.temposcangroup.com/id/info-perusahaan/divisi-distribusi"
TEMPO_JOB = "https://www.temposcangroup.com/id/karir/marketing-administration-staff"


def test_company_info_pages_are_never_apply_links() -> None:
    from app.ingestion.apply_backfill import is_weak_apply_link
    from app.ingestion.apply_links import classify_apply_url

    body = f'<p>Silahkan kunjungi <a href="{TEMPO_INFO}">di sini</a> untuk melamar.</p>'
    assert find_direct_apply(body, page_url="https://www.disnakerja.com/x/", company="PT Tempo Scan Pacific Tbk") is None
    assert classify_apply_url(TEMPO_INFO, "PT Tempo Scan Pacific Tbk") is None
    assert classify_apply_url(TEMPO_JOB, "PT Tempo Scan Pacific Tbk") == "careers"
    job = _job("Marketing Administration Staff").model_copy(update={"company": "PT Tempo Scan Pacific Tbk"})
    assert is_weak_apply_link(TEMPO_INFO, job) and not is_weak_apply_link(TEMPO_JOB, job)


def test_rows_resolved_under_old_rules_are_fixed_by_the_apply_button(tmp_path) -> None:
    import asyncio

    from tests.test_apply_links import _disnakerja_site
    from app.ingestion.apply_backfill import backfill_direct_apply_links

    D = "https://www.disnakerja.com"
    slug = "pt-tempo-scan-pacific-tbk"
    db = Database(str(tmp_path / "w.db"))
    job, _ = db.upsert_job(Job(external_id="501", source="disnakerja:id", title="Marketing Administration Staff",
                               company="PT Tempo Scan Pacific Tbk", location="Jakarta", country="Indonesia",
                               min_yoe=0, max_yoe=2, apply_url=TEMPO_INFO, source_url=f"{D}/{slug}/"))
    db.set_job_apply_link(job.id, apply_url=TEMPO_INFO, source_url=f"{D}/{slug}/")
    with db._conn() as conn:  # stamped by the old backfill
        conn.execute("UPDATE jobs SET apply_checked_at = '2026-12-10T08:00:00+00:00' WHERE id = ?", (job.id,))

    site = _disnakerja_site({
        "501": {"slug": slug, "body": f'<p>Silahkan kunjungi <a href="{TEMPO_INFO}">PT Tempo Scan</a></p>',
                "buttons": [("Apply | QC Staff", "https://www.temposcangroup.com/id/karir/qc-staff"),
                            ("Apply | Marketing Administration Staff", TEMPO_JOB)]},
    })
    counts = asyncio.run(backfill_direct_apply_links(db, delay=0, transport=site))
    assert counts == {"apply_button": 1}
    fixed = db.get_job(job.id)
    assert fixed.apply_url == TEMPO_JOB and fixed.source_url == f"{D}/{slug}/"
    # Done once: the row is stamped now and isn't fetched again.
    site.calls.clear()
    asyncio.run(backfill_direct_apply_links(db, delay=0, transport=site))
    assert site.calls == []


def test_weak_link_rules_leave_button_targets_alone() -> None:
    from app.ingestion.apply_backfill import is_weak_apply_link

    job = _job("MT").model_copy(update={"company": "Merauke Sugar Group"})
    assert not is_weak_apply_link("https://mnmsugar.sg.larksuite.com/share/base/form/shr1", job)
    assert is_weak_apply_link("https://www.temposcangroup.com/id/", job.model_copy(update={"company": "PT Tempo Scan"}))
    assert not is_weak_apply_link("mailto:hr@x.co.id", job)
