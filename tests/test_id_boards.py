"""Offline tests for the Kalibrr + Dealls Indonesian board normalizers.

Fixtures are trimmed copies of real `job_board/search` and `explore-job/job`
responses, so these run without network access.
"""

from __future__ import annotations

from app.ai.classifier import heuristic_classify_job
from app.ingestion.id_boards import (
    _format_salary_range,
    dealls_item_to_job,
    kalibrr_item_to_job,
)
from app.models import Job


KALIBRR_ITEM = {
    "id": 275477,
    "name": "Community Officer Cirebon",
    "slug": "community-officer-cirebon-3",
    "company_name": "BTPN Syariah",
    "company": {"code": "btpn-syariah", "description": "<p>Bank Umum Syariah ke-12 di Indonesia.</p>"},
    "tenure": "Full time",
    "work_experience": 100,
    "education_level": 200,
    "is_open_to_fresh_grads": True,
    "is_work_from_home": False,
    "apply_redirect_url": "",
    "base_salary": 2800000,
    "maximum_salary": 3800000,
    "salary_currency": "IDR",
    "salary_interval": "month",
    "salary_shown": True,
    "application_end_date": "2026-12-09T17:00:00+00:00",
    "description": "<p>Deskripsi Pekerjaan:</p>\n<p>Membina para perempuan prasejahtera.</p>",
    "qualifications": "<p>Persyaratan:</p>\n<p>Pendidikan min SMA/SMK, D3, hingga S1.</p>",
    "google_location": {
        "address_components": {
            "city": "South Jakarta",
            "region": "DKI Jakarta",
            "country": "Indonesia",
        }
    },
}

DEALLS_ITEM = {
    "id": "6b0560dd85e3ed0012ab25d9",
    "slug": "account-payable-staff-15",
    "role": "Account Payable Staff",
    "employmentTypes": ["fullTime"],
    "workplaceType": "onSite",
    "status": "active",
    "deletedAt": None,
    "salaryRange": {"start": 6000000, "end": 7500000},
    "country": {"id": 102, "name": "Indonesia"},
    "city": {"id": 49180, "name": "Jakarta Utara"},
    "externalPlatformApplyUrl": None,
    "skills": [{"name": "Accounting"}, {"name": "Excel"}, {"name": "SQL"}],
    "company": {
        "name": "PT. Mitra Manunggal Mahardika",
        "slug": "pt-mitra-manunggal-mahardika",
        "sector": "Retail",
        "insight": {"benefits": ["Health insurance", "Annual bonus"]},
    },
}


def test_kalibrr_item_normalizes_location_salary_and_deadline() -> None:
    job = kalibrr_item_to_job(KALIBRR_ITEM)
    assert job is not None
    assert job.source == "kalibrr:id"
    assert job.external_id == "275477"
    assert job.title == "Community Officer Cirebon"
    assert job.company == "BTPN Syariah"
    assert job.location == "South Jakarta, DKI Jakarta"
    assert job.country == "Indonesia"
    assert job.is_remote is False

    # Indonesian salary formatting straight from the board's structured fields
    assert job.salary_text == "Rp 2.800.000 – Rp 3.800.000/month"

    # `application_end_date` powers the 48h saved-job reminder
    assert job.deadline_at is not None
    assert (job.deadline_at.year, job.deadline_at.month, job.deadline_at.day) == (2026, 12, 9)

    # No external redirect -> construct the canonical Kalibrr listing URL
    assert job.apply_url == (
        "https://www.kalibrr.com/c/btpn-syariah/jobs/275477/community-officer-cirebon-3"
    )

    # HTML is stripped and qualifications are appended for skill extraction
    assert "<p>" not in job.description_text
    assert "Qualifications:" in job.description_text
    assert "SMA/SMK" in job.description_text
    assert job.fresh_grad_hint is True


def test_kalibrr_prefers_external_redirect_and_keeps_jabodetabek_fallback() -> None:
    item = {**KALIBRR_ITEM, "apply_redirect_url": "https://karir.bca.co.id/candidate/id/career/mdp"}
    job = kalibrr_item_to_job(item)
    assert job is not None
    assert job.apply_url == "https://karir.bca.co.id/candidate/id/career/mdp"

    # Postings with no resolvable address still count as Indonesian
    no_loc = {**KALIBRR_ITEM, "google_location": None}
    fallback = kalibrr_item_to_job(no_loc)
    assert fallback is not None
    assert fallback.location == "Indonesia"
    assert fallback.country == "Indonesia"


def test_kalibrr_rejects_non_full_time_and_over_experienced_roles() -> None:
    # Contract / part-time / OJT postings never reach fresh-grad users
    assert kalibrr_item_to_job({**KALIBRR_ITEM, "tenure": "Contractual"}) is None
    assert kalibrr_item_to_job({**KALIBRR_ITEM, "tenure": "Internship/OJT"}) is None

    # Kalibrr experience bands: 100 = fresh grad, 200 = 1-2 yrs, 300 = 2-4 yrs
    assert kalibrr_item_to_job({**KALIBRR_ITEM, "work_experience": 300}) is None
    assert kalibrr_item_to_job({**KALIBRR_ITEM, "work_experience": 200}) is not None

    # Unusable postings are skipped rather than raising
    assert kalibrr_item_to_job({**KALIBRR_ITEM, "name": ""}) is None
    assert kalibrr_item_to_job({**KALIBRR_ITEM, "slug": "", "apply_redirect_url": ""}) is None


def test_dealls_item_normalizes_skills_salary_and_apply_url() -> None:
    job = dealls_item_to_job(DEALLS_ITEM)
    assert job is not None
    assert job.source == "dealls:id"
    assert job.external_id == "6b0560dd85e3ed0012ab25d9"
    assert job.title == "Account Payable Staff"
    assert job.company == "PT. Mitra Manunggal Mahardika"
    assert job.location == "Jakarta Utara, Indonesia"
    assert job.country == "Indonesia"
    assert job.salary_text == "Rp 6.000.000 – Rp 7.500.000/month"
    assert job.apply_url == "https://dealls.com/loker/account-payable-staff-15~pt-mitra-manunggal-mahardika"
    assert job.work_mode == "onsite"
    assert job.industry == "FMCG & Retail"

    # Without company slug it falls back cleanly to /loker/{slug}
    no_comp_slug = {**DEALLS_ITEM, "company": {"name": "PT Test"}}
    fb_job = dealls_item_to_job(no_comp_slug)
    assert fb_job is not None and fb_job.apply_url == "https://dealls.com/loker/account-payable-staff-15"

    # Dealls ships structured skills, which feed "Why it fits your CV"
    assert job.skills_required == ["Accounting", "Excel", "SQL"]

    # The list endpoint has no description, so one is synthesized from real fields
    assert "Account Payable Staff at PT. Mitra Manunggal Mahardika" in job.description_text
    assert "Required skills: Accounting, Excel, SQL." in job.description_text
    assert "Jakarta Utara" in job.description_text

    external = dealls_item_to_job({**DEALLS_ITEM, "externalPlatformApplyUrl": "https://acme.id/apply"})
    assert external is not None
    assert external.apply_url == "https://acme.id/apply"


def test_dealls_rejects_non_full_time_and_inactive_postings() -> None:
    assert dealls_item_to_job({**DEALLS_ITEM, "employmentTypes": ["internship"]}) is None
    assert dealls_item_to_job({**DEALLS_ITEM, "employmentTypes": ["freelance"]}) is None
    assert dealls_item_to_job({**DEALLS_ITEM, "status": "closed"}) is None
    assert dealls_item_to_job({**DEALLS_ITEM, "deletedAt": "2026-12-01T00:00:00Z"}) is None

    remote = dealls_item_to_job({**DEALLS_ITEM, "workplaceType": "remote"})
    assert remote is not None
    assert remote.is_remote is True
    assert remote.work_mode == "remote"

    hybrid = dealls_item_to_job({**DEALLS_ITEM, "workplaceType": "hybrid"})
    assert hybrid is not None
    assert hybrid.is_remote is False
    assert hybrid.work_mode == "hybrid"


def test_fresh_grad_hint_rescues_entry_titles_but_never_senior_or_intern() -> None:
    def build(title: str, hint: bool, desc: str = "Posting from an Indonesian job board.") -> Job:
        return Job(
            external_id="h1",
            source="kalibrr:id",
            title=title,
            company="TestCo",
            location="South Jakarta, DKI Jakarta",
            country="Indonesia",
            apply_url="https://example.com/apply",
            description_text=desc,
            fresh_grad_hint=hint,
        )

    # "Community Officer" is a genuine Indonesian fresh-grad title our regex misses
    assert heuristic_classify_job(build("Community Officer", hint=False)).is_fresh_grad is False
    assert heuristic_classify_job(build("Community Officer", hint=True)).is_fresh_grad is True

    # The hint must never override the intern / senior / 3+ YOE rejections
    assert heuristic_classify_job(build("Marketing Intern", hint=True)).is_fresh_grad is False
    assert heuristic_classify_job(build("Senior Accountant", hint=True)).is_fresh_grad is False
    assert heuristic_classify_job(build("Operations Manager", hint=True)).is_fresh_grad is False
    assert (
        heuristic_classify_job(
            build("Community Officer", hint=True, desc="Minimal pengalaman 5 tahun di perbankan.")
        ).is_fresh_grad
        is False
    )


def test_salary_formatter_handles_idr_partial_and_missing_values() -> None:
    assert _format_salary_range(6000000, 7500000) == "Rp 6.000.000 – Rp 7.500.000/month"
    assert _format_salary_range(None, 9000000) == "Rp 9.000.000/month"
    assert _format_salary_range(8000000, 8000000) == "Rp 8.000.000/month"
    assert _format_salary_range(None, None) == ""
    assert _format_salary_range("", 0) == ""
    assert _format_salary_range(4000, 6000, "SGD", "month") == "SGD 4,000 – 6,000/month"



def test_demand_driven_queries_and_active_target_roles(tmp_path) -> None:
    from app.db import Database
    from app.ingestion.id_boards import merge_board_queries
    from app.models import StructuredCV

    db = Database(tmp_path / "demand.db")
    u1, _ = db.get_or_create_user("1", name="Azmi")
    u2, _ = db.get_or_create_user("2", name="Dina")
    db.upsert_user_cv(
        u1.id,
        "cv1.pdf",
        "raw",
        StructuredCV(inferred_roles=["Process Engineer", "Supply Chain"]),
        [],
    )
    db.upsert_user_cv(
        u2.id,
        "cv2.pdf",
        "raw",
        StructuredCV(inferred_roles=["process engineer", "Chemical Engineer"]),
        [],
    )
    roles = db.list_active_target_roles(limit=5)
    assert roles[0].lower() == "process engineer"
    assert "Chemical Engineer" in roles

    merged = merge_board_queries(["fresh graduate", "process engineer"], roles, max_extra=5)
    assert "fresh graduate" in merged
    assert "Chemical Engineer" in merged
    assert sum(1 for q in merged if q.lower() == "process engineer") == 1



def test_incremental_embedding_cache_and_stale_ttl(tmp_path) -> None:
    from datetime import datetime, timedelta, timezone
    from app.ai.client import AIClient
    from app.config import Settings
    from app.db import Database
    from app.ingestion.pipeline import ingest_jobs
    from app.models import Job

    db = Database(tmp_path / "scale.db")
    ai = AIClient(Settings(gemini_api_key=""))
    batch_calls: list[int] = []
    orig_embed_batch = ai.embed_batch

    def tracked_embed_batch(texts, batch_size=50):
        batch_calls.append(len(texts))
        return orig_embed_batch(texts, batch_size=batch_size)

    ai.embed_batch = tracked_embed_batch  # type: ignore[method-assign]

    job = Job(
        external_id="k-1",
        source="kalibrr:id",
        title="Graduate Process Engineer",
        company="PT Petro Nusantara",
        location="Jakarta Selatan, Indonesia",
        country="Indonesia",
        apply_url="https://www.kalibrr.com/c/petro/jobs/1/grad-process",
        description_text="Open to fresh graduates in Chemical Engineering (0-1 years experience).",
    )
    first = ingest_jobs(db, ai, [job])
    assert first.inserted == 1
    assert first.embedded_new == 1
    assert first.reused_cached_embeddings == 0
    assert batch_calls == [1]

    # Second ingest of the exact same job reuses the cached embedding (0 new embed calls!)
    second = ingest_jobs(db, ai, [job.model_copy()])
    assert second.updated == 1
    assert second.embedded_new == 0
    assert second.reused_cached_embeddings == 1
    assert batch_calls == [1]

    # Stale job (>7 days old last_seen_at) is excluded from unmatched feed
    user, _ = db.get_or_create_user("500", name="Azmi")
    assert len(db.list_unmatched_fresh_grad_jobs(user.id)) == 1
    stale_ts = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    with db._conn() as conn:
        conn.execute("UPDATE jobs SET last_seen_at = ?", (stale_ts,))
    assert db.list_unmatched_fresh_grad_jobs(user.id) == []



def test_get_last_source_seen_at_tracks_jsearch_cooldown(tmp_path) -> None:
    from app.db import Database
    from app.models import Job

    db = Database(tmp_path / "cooldown.db")
    assert db.get_last_source_seen_at("jsearch:") is None
    db.upsert_job(
        Job(
            external_id="js-1",
            source="jsearch:id",
            title="Process Engineer",
            company="PT Kimia",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://example.com/js1",
        )
    )
    assert db.get_last_source_seen_at("jsearch:") is not None
    assert db.get_last_source_seen_at("workday:") is None
