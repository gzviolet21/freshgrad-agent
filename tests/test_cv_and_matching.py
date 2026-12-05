from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.ai.classifier import extract_skills_from_text, heuristic_classify_job
from app.ai.client import AIClient
from app.ai.cv_parser import parse_cv
from app.ai.matcher import rank_jobs_for_user, tailor_cv_and_dm
from app.channels.base import format_match_card_html, format_tailoring_html, resolve_apply_link
from app.config import Settings
from app.db import Database
from app.ingestion.pipeline import ingest_seed_jobs
from app.models import Job


SAMPLE_SWE_CV = """
Budi Santoso
Bachelor of Computer Science, Universitas Indonesia (Class of 2026)
Jakarta, Indonesia | English, Bahasa Indonesia

SKILLS
Python, Go, TypeScript, React, FastAPI, PostgreSQL, Docker, SQL, Redis

PROJECTS & EXPERIENCE
- Built a real-time payment reconciliation microservice in Go, FastAPI, and PostgreSQL handling 5k req/min.
- Developed a campus career analytics dashboard using React, TypeScript, and SQL.
"""

SAMPLE_FINANCE_CV = """
Siti Nurhaliza
Bachelor of Finance and Economics, NUS (2026)
Singapore | English, Malay

SKILLS
Financial Modeling, Valuation, Accounting, Excel, Bloomberg, SQL

EXPERIENCE
- Built DCF and comparable company valuation models for 4 ASEAN fintech M&A case studies.
"""


def test_classifier_rejects_interns_and_fake_entry_level() -> None:
    intern_job = Job(
        external_id="t1",
        source="test",
        title="Software Engineer Intern, Summer 2027",
        company="TestBank",
        location="Singapore",
        apply_url="https://example.com/1",
        description_text="Summer internship for undergraduates.",
    )
    assert heuristic_classify_job(intern_job).is_fresh_grad is False

    fake_entry = Job(
        external_id="t2",
        source="test",
        title="Associate Software Engineer",
        company="LegacyCorp",
        location="Jakarta",
        apply_url="https://example.com/2",
        description_text="Must have at least 5 years of experience building enterprise Java systems.",
    )
    assert heuristic_classify_job(fake_entry).is_fresh_grad is False

    real_fg = Job(
        external_id="t3",
        source="test",
        title="Graduate Software Engineer",
        company="StartupSG",
        location="Singapore",
        apply_url="https://example.com/3",
        description_text="Open to fresh graduates with 0-1 years of experience in Python and SQL.",
    )
    cls = heuristic_classify_job(real_fg)
    assert cls.is_fresh_grad is True
    assert cls.max_yoe <= 2


def test_end_to_end_cv_aligned_matching_and_tailoring(tmp_path) -> None:
    db = Database(tmp_path / "test.db")
    ai = AIClient(Settings(gemini_api_key=""))

    summary = ingest_seed_jobs(db, ai)
    assert summary.accepted_fresh_grad >= 10
    assert summary.inserted >= 10

    # 1. SWE Fresh Grad in Indonesia (no visa needed)
    swe_user, created = db.get_or_create_user("1001", name="Budi")
    assert created is True
    swe_user = db.update_user(
        swe_user.id,
        target_locations=["Indonesia", "Remote"],
        needs_visa=False,
        onboarding_step="ready",
    )
    swe_struct, swe_emb = parse_cv(SAMPLE_SWE_CV, ai)
    assert "Python" in swe_struct.skills
    assert any("Software" in r for r in swe_struct.inferred_roles)

    swe_cv = db.upsert_user_cv(swe_user.id, "budi_cv.pdf", SAMPLE_SWE_CV, swe_struct, swe_emb)
    candidates = db.list_unmatched_fresh_grad_jobs(swe_user.id)
    ranked = rank_jobs_for_user(swe_user, swe_cv, candidates, ai, top_k=3)
    assert len(ranked) >= 2

    top_job, top_score, reasons = ranked[0]
    assert top_job.country in ("Indonesia", "Remote")
    assert any(k in top_job.title.lower() for k in ("engineer", "backend", "full-stack"))
    assert len(reasons) >= 1

    # Verify Telegram card & tailoring formatting (defaults to direct employer URL for trust)
    card_html = format_match_card_html(swe_user, top_job, top_score, reasons, "https://bot.example.com")
    assert top_job.company in card_html
    assert top_job.apply_url in card_html
    tracked_card_html = format_match_card_html(
        swe_user, top_job, top_score, reasons, "https://bot.example.com", track_clicks=True
    )
    assert f"/j/{top_job.short_code}" in tracked_card_html

    tailor = tailor_cv_and_dm(swe_user, swe_cv, top_job, ai)
    assert len(tailor.ats_keywords) >= 1
    assert len(tailor.bullet_rewrites) >= 2
    assert top_job.company in tailor.recruiter_dm
    assert "Tailored Kit" in format_tailoring_html(top_job, tailor)

    # 2. Finance Fresh Grad in Singapore needing visa sponsorship
    fin_user, _ = db.get_or_create_user("2002", name="Siti")
    fin_user = db.update_user(
        fin_user.id,
        target_locations=["Singapore"],
        needs_visa=True,
        onboarding_step="ready",
    )
    fin_struct, fin_emb = parse_cv(SAMPLE_FINANCE_CV, ai)
    fin_cv = db.upsert_user_cv(fin_user.id, "siti_cv.pdf", SAMPLE_FINANCE_CV, fin_struct, fin_emb)
    fin_ranked = rank_jobs_for_user(fin_user, fin_cv, db.list_unmatched_fresh_grad_jobs(fin_user.id), ai, top_k=3)
    assert len(fin_ranked) >= 1
    assert all(j.visa_sponsored for j, _, _ in fin_ranked)
    assert fin_ranked[0][0].company == "DBS Bank"


def test_saved_job_48h_deadline_reminder(tmp_path) -> None:
    db = Database(tmp_path / "reminders.db")
    user, _ = db.get_or_create_user("3003", name="Alex")
    job, _ = db.upsert_job(
        Job(
            external_id="rem-1",
            source="test",
            title="Graduate Analyst",
            company="TestCo",
            location="Singapore",
            country="Singapore",
            deadline_at=datetime.now(timezone.utc) + timedelta(hours=24),
            apply_url="https://example.com/apply",
        )
    )
    assert job.id is not None
    db.create_match(user.id, job.id, 0.9, ["Matches your CV"])
    db.update_match_status(user.id, job.id, "saved")

    due = db.find_due_reminders(within_hours=48)
    assert len(due) == 1
    assert due[0][2].id == job.id

    db.mark_reminder_sent(user.id, job.id)
    assert db.find_due_reminders(within_hours=48) == []


def test_skill_extraction_phone_ready_links_and_seed_cleanup(tmp_path) -> None:
    skills = extract_skills_from_text("Seeking a Graduate Engineer skilled in Python, FastAPI, PostgreSQL, and Docker.")
    assert {"Python", "FastAPI", "PostgreSQL", "Docker"}.issubset(set(skills))

    job = Job(
        external_id="live-1",
        source="greenhouse:stripe",
        title="Graduate Software Engineer",
        company="Stripe",
        location="Singapore",
        country="Singapore",
        apply_url="https://stripe.com/jobs/listing/grad-swe",
        short_code="abc1234",
    )
    # Direct employer apply_url is shown by default for trust
    assert resolve_apply_link(job, 1, "http://localhost:8000") == job.apply_url
    assert resolve_apply_link(job, 1, "https://bot.example.com") == job.apply_url
    # Opt-in click tracking uses /j/{code} on public HTTPS (and still falls back on localhost)
    assert resolve_apply_link(job, 1, "http://localhost:8000", track_clicks=True) == job.apply_url
    assert resolve_apply_link(job, 1, "https://bot.example.com", track_clicks=True) == "https://bot.example.com/j/abc1234?u=1"

    # Demo seed cleanup leaves live jobs intact
    db = Database(tmp_path / "cleanup.db")
    ai = AIClient(Settings(gemini_api_key=""))
    ingest_seed_jobs(db, ai)
    db.upsert_job(job)
    assert db.count_live_jobs() == 1
    removed = db.delete_jobs_by_source("curated_sea")
    assert removed >= 10
    assert db.count_live_jobs() == 1
