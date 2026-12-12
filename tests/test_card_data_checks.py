"""Check data before a card is shown (Vi's recording, issues #2-#4).

#2 dead apply links (expired Jooble page, Indofood "The requested URL was rejected"),
#3 an SMK/D1 job scored as a strong fit for a Chemical Engineering S1,
#4 "Employer" as the company name and a "posted" date in the future.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.ai.client import AIClient
from app.ai.eligibility import check_eligibility, extract_job_requirements
from app.ai.matcher import rank_jobs_for_user
from app.config import Settings
from app.db import Database
from app.ingestion import link_check
from app.ingestion.link_check import check_pool_links, classify_response, filter_dead_links
from app.ingestion.link_check import check_url as real_check_url  # imported before the suite-wide stub
from app.models import Job, StructuredCV, User, UserCV, is_placeholder_company, sanitize_posted_at
from app.server import create_app

NOW = datetime(2026, 12, 12, 8, 0, tzinfo=timezone.utc)
AI = AIClient(Settings(gemini_api_key=""))


def _job(**kw) -> Job:
    data = dict(
        external_id="j1",
        source="kalibrr:id",
        title="Process Engineer (Fresh Graduate)",
        company="PT Kimia Jaya",
        location="Cikarang, Bekasi",
        country="Indonesia",
        min_yoe=0,
        max_yoe=1,
        apply_url="https://example.com/jobs/1",
        description_text="Fresh graduate S1 Teknik Kimia. Process control, HYSYS.",
        skills_required=["Process Control", "HYSYS"],
        embedding=AI.embed("Process Engineer Teknik Kimia HYSYS"),
    )
    data.update(kw)
    return Job(**data)


def _cv(degree: str = "S1 Teknik Kimia") -> UserCV:
    return UserCV(
        id=1,
        user_id=1,
        filename="cv.pdf",
        raw_text="S1 Teknik Kimia. HYSYS, process control.",
        structured=StructuredCV(
            degree=degree,
            major="Teknik Kimia",
            skills=["HYSYS", "Process Control"],
            inferred_roles=["Process Engineer"],
        ),
        embedding=AI.embed("Process Engineer Teknik Kimia HYSYS"),
        updated_at=NOW,
    )


def _user(**kw) -> User:
    return User(id=1, channel_user_id="1", target_locations=["Indonesia"], needs_visa=False, created_at=NOW, **kw)


# ── #2 dead links ────────────────────────────────────────────────────────


def test_classify_response_spots_expired_and_rejected_pages() -> None:
    jooble = "<html><title>Jooble</title><body><h1>Lowongan ini tidak lagi tersedia</h1></body></html>"
    indofood = (
        "<html><head><title>Request Rejected</title></head><body>The requested URL was rejected. "
        "Please consult with your administrator.<br>Your support ID is: 123</body></html>"
    )
    assert classify_response(200, jooble) == "dead"
    assert classify_response(200, indofood) == "dead"
    assert classify_response(404, "") == "dead"
    assert classify_response(410, "") == "dead"
    assert classify_response(200, "<title>Process Engineer - PT Kimia</title><p>Apply now</p>") == "ok"
    # Bot walls and server errors are not proof the job is gone.
    assert classify_response(403, "<title>Just a moment...</title>") == "unknown"
    assert classify_response(503, "") == "unknown"
    # A live page that only mentions "job not found" far down in a footer stays ok.
    long_live = "<title>Admin Staff</title><p>" + ("Tanggung jawab. " * 400) + "</p><footer>Job not found? Contact us</footer>"
    assert classify_response(200, long_live) == "ok"


def test_non_web_apply_routes_are_not_fetched() -> None:
    assert real_check_url("mailto:hr@kimia.co.id") == "ok"
    assert real_check_url("") == "ok"


def test_filter_dead_links_hides_dead_jobs_and_caches_the_verdict(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    live, _ = db.upsert_job(_job(external_id="live", apply_url="https://ok.example/1"))
    dead, _ = db.upsert_job(_job(external_id="dead", company="PT Mati", apply_url="https://gone.example/2"))
    calls: list[str] = []

    def checker(url: str, timeout: float) -> str:
        calls.append(url)
        return "dead" if "gone" in url else "ok"

    items = [(live, 0.9, []), (dead, 0.8, [])]
    kept = filter_dead_links(db, items, lambda r: r[0], checker=checker)
    assert [r[0].id for r in kept] == [live.id]
    assert sorted(calls) == ["https://gone.example/2", "https://ok.example/1"]

    # Cached for RECHECK_HOURS: a second pass doesn't refetch, and the dead job left the pool.
    calls.clear()
    fresh_live = db.get_job(live.id)
    assert filter_dead_links(db, [(fresh_live, 0.9, [])], lambda r: r[0], checker=checker)
    assert calls == []
    assert dead.id not in {j.id for j in db.list_unmatched_fresh_grad_jobs(user_id=99)}
    assert db.get_job(dead.id).link_status == "dead"


def test_unknown_or_slow_checks_keep_the_job(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    job, _ = db.upsert_job(_job())
    kept = filter_dead_links(db, [(job, 0.9, [])], lambda r: r[0], checker=lambda u, t: "unknown")
    assert len(kept) == 1
    assert filter_dead_links(db, [(job, 0.9, [])], lambda r: r[0], enabled=False) == [(job, 0.9, [])]


def test_new_apply_url_resets_the_verdict(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    job, _ = db.upsert_job(_job())
    db.set_link_status(job.id, "dead")
    db.set_job_apply_link(job.id, apply_url="https://careers.kimia.co.id/apply/1", source_url="")
    assert db.get_job(job.id).link_status == ""
    assert job.id in {j.id for j in db.list_unmatched_fresh_grad_jobs(user_id=99)}


def test_pool_sweep_checks_due_jobs_once(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    db.upsert_job(_job(external_id="a", apply_url="https://gone.example/a"))
    db.upsert_job(_job(external_id="b", company="PT B", apply_url="https://ok.example/b"))
    counts = check_pool_links(db, checker=lambda u, t: "dead" if "gone" in u else "ok")
    assert counts == {"ok": 1, "dead": 1, "unknown": 0}
    assert check_pool_links(db, checker=lambda u, t: "ok") == {"ok": 0, "dead": 0, "unknown": 0}


def test_web_batch_skips_dead_links(tmp_path, monkeypatch) -> None:
    cfg = Settings(gemini_api_key="", telegram_bot_token="", admin_api_token="a", web_session_secret="s")
    db = Database(tmp_path / "web.db")
    good, _ = db.upsert_job(_job(external_id="g", apply_url="https://ok.example/g"))
    gone, _ = db.upsert_job(_job(external_id="x", company="PT Hilang", apply_url="https://gone.example/x"))
    monkeypatch.setattr(link_check, "check_url", lambda url, timeout=0: "dead" if "gone" in url else "ok")
    client = TestClient(create_app(db=db, ai=AI, settings=cfg))
    cv = b"BUDI\nbudi@example.com\nS1 Teknik Kimia, ITB (2025)\nSkills: HYSYS, Process Control\n"
    assert client.post("/api/web/cv", content=cv, headers={"X-Filename": "cv.txt"}).status_code == 200
    client.post("/api/web/match/batch", json={"limit": 8, "mark_first_sent": False})
    # Link checks run in the background (off the request path); the next batch hides the dead one.
    import time
    for _ in range(50):
        if db.get_job(gone.id).link_status == "dead":
            break
        time.sleep(0.05)
    assert db.get_job(gone.id).link_status == "dead"
    ids = [j["id"] for j in client.post("/api/web/match/batch", json={"limit": 8}).json()["jobs"]]
    assert good.id in ids and gone.id not in ids


# ── #3 overqualified ─────────────────────────────────────────────────────


def test_smk_d1_job_is_dropped_for_an_s1_grad() -> None:
    operator = _job(
        title="Operator Produksi",
        description_text="Kualifikasi: Pendidikan SMK/D1 Kimia, fresh graduate dipersilakan. Penempatan Cikarang.",
    )
    assert extract_job_requirements(operator).max_education_level == 2
    result = check_eligibility(_cv(), operator)
    assert not result.passed and "overqualified" in result.hard_reason
    assert rank_jobs_for_user(_user(), _cv(), [operator], AI, 3) == []


def test_d3_and_s1_jobs_stay_open_to_s1_grads_and_sma_jobs_to_unknown_degrees() -> None:
    staff = _job(title="Admin Staff", description_text="Pendidikan minimal D3 semua jurusan. Fresh graduate.")
    s1 = _job(description_text="S1 Teknik Kimia, fresh graduate welcome.")
    sma = _job(title="Operator", description_text="Pendidikan minimal SMA/SMK sederajat.")
    assert check_eligibility(_cv(), staff).passed
    assert check_eligibility(_cv(), s1).passed
    assert check_eligibility(_cv(degree="D3 Teknik Kimia"), sma).passed  # rule is only for S1 and up
    assert check_eligibility(_cv(degree=""), sma).passed  # unknown degree: no guess


# ── #4 bad card data ─────────────────────────────────────────────────────


def test_placeholder_company_names() -> None:
    for name in ("Employer", "employer", " Confidential ", "PT", "PT.", "Perusahaan Dirahasiakan".split()[1], "", "-"):
        assert is_placeholder_company(name), name
    for name in ("PT Bintang Toedjoe", "Employer Branding Co", "Indofood"):
        assert not is_placeholder_company(name), name


def test_cards_with_missing_company_are_skipped() -> None:
    jobs = [_job(external_id="e", company="Employer"), _job(external_id="ok")]
    for i, j in enumerate(jobs):
        j.id = i + 1
    ranked = rank_jobs_for_user(_user(), _cv(), jobs, AI, 5)
    assert [j.company for j, _, _ in ranked] == ["PT Kimia Jaya"]


def test_future_posted_dates_are_repaired() -> None:
    # "Sel 23 Des" parsed as 2026 on 12 Dec 2026 -> it was posted 23 Dec 2025.
    assert sanitize_posted_at(datetime(2026, 12, 23, tzinfo=timezone.utc), NOW) == datetime(2025, 12, 23, tzinfo=timezone.utc)
    # Up to a day ahead is clock/timezone noise: unchanged.
    soon = NOW + timedelta(hours=20)
    assert sanitize_posted_at(soon, NOW) == soon
    # Still in the future a year back (garbage) -> unknown.
    assert sanitize_posted_at(NOW + timedelta(days=500), NOW) is None
    assert sanitize_posted_at(None, NOW) is None


def test_db_never_returns_a_future_posted_date(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    future = datetime.now(timezone.utc) + timedelta(days=11)
    job, _ = db.upsert_job(_job(posted_at=future))
    stored = db.get_job(job.id)
    assert stored.posted_at is not None and stored.posted_at < datetime.now(timezone.utc)
