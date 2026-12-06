"""Tests covering performance optimizations: master regex parity, batch upserts, JOIN queries, and fit cache."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.ai.cv_docx import CVContent, EntryBlock
from app.ai.cv_parser import _SKILL_PATTERNS, find_known_skills
from app.ai.cv_pdf import fit_cv_content
from app.db import Database
from app.models import Job, StructuredCV


def test_master_skill_regex_matches_individual_patterns() -> None:
    samples = [
        "Looking for AutoCAD Civil 3D, Primavera P6, Power BI, and Python pandas/scikit-learn.",
        "Menguasai akuntansi, brevet a&b, e-faktur, rekonsiliasi bank, SQL, serta Google Data Studio.",
        "React, Node.js, REST API, Docker, Kubernetes, C++, TypeScript, FastAPI.",
    ]
    for txt in samples:
        expected = [skill for skill, pat in _SKILL_PATTERNS if pat.search(txt.lower())]
        assert find_known_skills(txt) == expected
    # Overlapping alias check: "AutoCAD Civil 3D" must detect both AutoCAD and Civil 3D
    hits = find_known_skills("Proficient in AutoCAD Civil 3D modeling")
    assert "AutoCAD" in hits and "Civil 3D" in hits


def test_upsert_jobs_batch_inserts_merges_and_invalidates_cache(tmp_path) -> None:
    db = Database(tmp_path / "batch.db")
    j1 = Job(
        external_id="b-1",
        source="kalibrr:id",
        title="Process Engineer",
        company="PT Satu",
        location="Jakarta, Indonesia",
        country="Indonesia",
        apply_url="https://example.com/1",
        description_text="Chemical Engineering fresh grad",
    )
    j2 = Job(
        external_id="b-2",
        source="dealls:id",
        title="Quality Officer",
        company="PT Dua",
        location="Bandung, Indonesia",
        country="Indonesia",
        apply_url="https://example.com/2",
        description_text="QA/QC fresh graduate",
        deadline_at=datetime.now(timezone.utc) + timedelta(days=5),
    )

    ins, upd = db.upsert_jobs_batch([j1, j2])
    assert (ins, upd) == (2, 0)
    assert db.count_active_fresh_grad_jobs() == 2

    # Warm cache, then upsert one update + one new row
    _ = db.list_unmatched_fresh_grad_jobs(user_id=999)
    j1_rich = j1.model_copy(update={"salary_text": "Rp 7.000.000"})
    j3 = j2.model_copy(update={"external_id": "b-3", "title": "Production Staff", "company": "PT Tiga"})
    ins2, upd2 = db.upsert_jobs_batch([j1_rich, j3])
    assert (ins2, upd2) == (1, 1)
    assert db.count_active_fresh_grad_jobs() == 3
    active = {j.external_id: j for j in db.list_unmatched_fresh_grad_jobs(user_id=999)}
    assert active["b-1"].salary_text == "Rp 7.000.000"


def test_single_join_match_and_reminder_queries_preserve_all_fields(tmp_path) -> None:
    db = Database(tmp_path / "join.db")
    user, created = db.get_or_create_user("u-1", name="Adi", channel="web", default_language="id")
    assert created and user.language == "id"
    db.upsert_user_cv(
        user.id,
        "cv.pdf",
        "Adi CV",
        StructuredCV(full_name="Adi", skills=["SQL"]),
        [],
    )
    due_dl = datetime.now(timezone.utc) + timedelta(hours=12)
    stored, _ = db.upsert_job(
        Job(
            external_id="rem-1",
            source="kalibrr:id",
            title="Data Analyst",
            company="PT Analitik",
            location="Jakarta, Indonesia",
            country="Indonesia",
            work_mode="hybrid",
            industry="Tech & Startup",
            deadline_at=due_dl,
            apply_url="https://example.com/da",
            description_text="SQL Tableau",
        )
    )
    assert stored.id is not None
    db.create_match(user.id, stored.id, 0.91, ["Cocok dengan SQL"])
    db.update_match_status(user.id, stored.id, "saved")

    matches = db.list_user_matches(user.id, statuses=["saved"])
    assert len(matches) == 1
    m, j = matches[0]
    assert m.status == "saved" and m.score == 0.91 and m.fit_reasons == ["Cocok dengan SQL"]
    assert j.title == "Data Analyst" and j.work_mode == "hybrid" and j.industry == "Tech & Startup"

    due = db.find_due_reminders(within_hours=48, channel="web")
    assert len(due) == 1
    du, dm, dj = due[0]
    assert du.id == user.id and du.language == "id"
    assert dm.job_id == stored.id
    assert dj.company == "PT Analitik"


def test_fit_cv_content_cache_returns_isolated_copies() -> None:
    c = CVContent(
        lang="en",
        full_name="Dimas Santoso",
        target_role="Process Engineer",
        contact=["dimas@example.com"],
        labels={"profile": "PROFILE", "education": "EDUCATION", "experience": "WORK EXPERIENCE",
                "achievements": "ACHIEVEMENTS", "experience_tailored": "EXPERIENCE",
                "leadership": "LEADERSHIP", "projects": "PROJECTS", "skills": "SKILLS"},
        profile="Chemical engineering graduate.",
        education=[EntryBlock(heading="ITN — B.Eng.", date="2022 – 2026", sub="GPA 3.51")],
        tailored_bullets=[],
        experience=[EntryBlock(heading="PT Satu", date="2026", sub="Intern", bullets=["Did A", "Did B"])],
        leadership=[],
        projects=[],
        skills=[("Technical", "Python, SQL")],
    )
    f1 = fit_cv_content(c)
    f1.experience[0].bullets.append("MUTATED")
    f2 = fit_cv_content(c)
    assert "MUTATED" not in f2.experience[0].bullets


def test_binary_embedding_mrl_migration_and_zero_decode_count(tmp_path) -> None:
    import json
    import sqlite3

    db_file = tmp_path / "mrl.db"
    db1 = Database(db_file)
    j = Job(
        external_id="mrl-1",
        source="kalibrr:id",
        title="Process Engineer",
        company="PT MRL",
        location="Jakarta, Indonesia",
        country="Indonesia",
        apply_url="https://example.com/mrl",
        description_text="Chemical Engineering",
        embedding=[0.5] * 3072,
    )
    stored, _ = db1.upsert_job(j)
    assert stored.id is not None
    assert len(stored.embedding) == 768

    # Simulate legacy DB row with 3072-float JSON and NULL embedding_blob
    with sqlite3.connect(str(db_file)) as conn:
        conn.execute(
            "UPDATE jobs SET embedding_json = ?, embedding_blob = NULL WHERE id = ?",
            (json.dumps([0.5] * 3072), stored.id),
        )
    db2 = Database(db_file)
    with sqlite3.connect(str(db_file)) as conn:
        row = conn.execute("SELECT embedding_json, LENGTH(embedding_blob) FROM jobs WHERE id = ?", (stored.id,)).fetchone()
        assert row[0] == "[]"
        assert row[1] == 768 * 4  # IEEE float32 binary BLOB

    # count_active_fresh_grad_jobs uses fast SQL COUNT without decoding or filling cache
    assert db2._active_jobs_cache is None
    assert db2.count_active_fresh_grad_jobs() == 1
    assert db2._active_jobs_cache is None
