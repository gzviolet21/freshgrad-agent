"""Offline tests for the ShareLok Mobile Web UI, signed sessions, ATS CV score, and rate limiter."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.ai.client import AIClient
from app.config import Settings
from app.db import Database
from app.models import Job
from app.server import create_app
from app.web_routes import register_web_routes


def _make_web_client(tmp_path, *, rate_limit: int = 20) -> tuple[TestClient, Database]:
    cfg = Settings(
        gemini_api_key="",
        telegram_bot_token="",
        admin_api_token="admin-secret-123",
        web_session_secret="web-secret-123",
    )
    db = Database(tmp_path / "web.db")
    ai = AIClient(cfg)

    db.upsert_job(
        Job(
            external_id="w-hr-1",
            source="cdc_uns:id",
            title="HR Generalist Fresh Graduate",
            company="PT Solo Tekstil",
            location="Surakarta, Indonesia",
            country="Indonesia",
            salary_text="Rp 5.000.000",
            recruiter_contact="hr@solotekstil.co.id",
            apply_url="https://example.com/hr-solo",
            description_text="S1 Psikologi/Manajemen HRIS Recruitment Onboarding. Kirim CV ke hr@solotekstil.co.id Subjek: HR_Nama.",
            skills_required=["Recruitment", "HRIS"],
            embedding=ai.embed("HR Generalist Recruitment HRIS Surakarta"),
        )
    )
    db.upsert_job(
        Job(
            external_id="w-fin-1",
            source="kalibrr:id",
            title="Finance Staff",
            company="PT Jualan",
            location="Surakarta, Indonesia",
            country="Indonesia",
            apply_url="https://example.com/fin",
            description_text="Fresh graduate S1 Manajemen/Akuntansi. Finance Staff & HRIS Excel reporting.",
            skills_required=["Excel", "HRIS", "Reporting"],
            embedding=ai.embed("Finance Staff Excel HRIS Surakarta"),
        )
    )

    if rate_limit == 20:
        app = create_app(db=db, ai=ai, settings=cfg)
    else:
        app = FastAPI()
        register_web_routes(app, db, ai, cfg, rate_limit=rate_limit, rate_window_seconds=60)
    return TestClient(app), db


def test_web_static_assets_and_traversal_block(tmp_path) -> None:
    client, _ = _make_web_client(tmp_path)
    idx = client.get("/")
    assert idx.status_code == 200 and "ShareLok" in idx.text
    assert "/static/logo.jpg" in idx.text
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    logo = client.get("/static/logo.jpg")
    assert logo.status_code == 200
    assert logo.headers["content-type"].startswith("image/jpeg")
    assert client.get("/static/nonexistent.js").status_code == 404
    assert client.get("/static/../config.py").status_code == 404


def test_session_cookie_defaults_to_indo_and_rejects_tampering(tmp_path) -> None:
    client, db = _make_web_client(tmp_path)
    # Cookieless GET /api/web/me is lazy: creates 0 DB rows for bots/crawlers
    res = client.get("/api/web/me")
    assert res.status_code == 200
    body = res.json()
    assert body["user"]["channel"] == "web"
    assert body["user"]["language"] == "id"
    assert body["user"]["id"] is None
    assert body["active_jobs_count"] == 2
    assert db.get_stats()["users_total"] == 0

    # First write creates user row and sets signed cookie
    w = client.post("/api/web/chat", json={"message": "halo"})
    assert w.status_code == 200
    assert db.get_stats()["users_total"] == 1
    first_uid = client.get("/api/web/me").json()["user"]["id"]
    assert isinstance(first_uid, int)

    # Tampered cookie gets anonymous session instead of reading victim's user id
    c2 = TestClient(client.app)
    c2.cookies.set("sharelok_sid", "forgedsid.00000000000000000000000000000000")
    res2 = c2.get("/api/web/me")
    assert res2.status_code == 200
    assert res2.json()["user"]["id"] is None and res2.json()["user"]["id"] != first_uid


def test_web_end_to_end_cv_score_match_tailor_pdf_chat_and_saved(tmp_path) -> None:
    client, db = _make_web_client(tmp_path)
    client.get("/api/web/me")

    # 1. Upload CV (raw body + X-Filename, no python-multipart) -> returns ATS Readiness Score
    cv_bytes = (
        b"RINA WIJAYA\nrina@example.com | 081234567890\n"
        b"S1 Psikologi, Universitas Sebelas Maret (2025), IPK 3.70/4.00\n"
        b"Pengalaman: Mengelola seleksi 120+ pelamar magang dengan efisiensi waktu 30%.\n"
        b"Target: HR Generalist\nSkills: Recruitment, HRIS, Interviewing, Onboarding, Excel\n"
    )
    up = client.post("/api/web/cv", content=cv_bytes, headers={"X-Filename": "cv_rina.txt"})
    assert up.status_code == 200
    up_body = up.json()
    assert up_body["cv"]["full_name"] == "Rina Wijaya" or up_body["cv"]["skills"]
    assert 60 <= up_body["ats_score"]["score"] <= 100
    assert len(up_body["ats_score"]["pillars"]) == 4
    assert "ShareLok" in up_body["ats_score"]["share_text"]

    pref = client.patch(
        "/api/web/preferences",
        json={
            "target_locations": ["Solo/Jogja"],
            "inferred_roles": ["HR Generalist", "Finance Staff"],
            "preferred_industries": ["Manufacturing & Engineering"],
            "min_salary_idr": 4000000,
            "salary_only": False,
        },
    )
    assert pref.status_code == 200
    assert pref.json()["user"]["target_locations"] == ["Solo/Jogja"]
    assert pref.json()["user"]["preferred_industries"] == ["Manufacturing & Engineering"]
    assert pref.json()["user"]["min_salary_idr"] == 4000000
    assert pref.json()["user"]["onboarding_step"] == "ready"

    # 3. Batch prefetch / next match -> HR Generalist Fresh Graduate
    batch = client.post("/api/web/match/batch", json={"limit": 3})
    assert batch.status_code == 200
    assert len(batch.json()["jobs"]) >= 1
    job = batch.json()["jobs"][0]
    assert job["title"] == "HR Generalist Fresh Graduate"
    assert job["hr_email"] == "hr@solotekstil.co.id"
    assert job["work_mode"] == "onsite"
    assert job["industry"] == "Manufacturing & Engineering"
    assert job["has_salary"] is True
    assert job["posted_date_text"]
    jid = job["id"]

    # 4. Tailoring JSON + Tailored 1-page ATS PDF download
    tailor = client.get(f"/api/web/matches/{jid}/tailor")
    assert tailor.status_code == 200
    assert tailor.json()["hr_email"] == "hr@solotekstil.co.id"
    assert tailor.json()["vetted"] is True
    assert isinstance(tailor.json()["unbacked_keywords"], list)
    assert "HR_Nama" in tailor.json()["email_subject"]

    pdf = client.get(f"/api/web/matches/{jid}/cv.pdf")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")

    docx = client.get(f"/api/web/matches/{jid}/cv.docx")
    assert docx.status_code == 200
    assert docx.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert docx.content[:4] == b"PK\x03\x04"
    assert ".docx" in docx.headers.get("content-disposition", "")

    tpl = client.get("/api/web/cv/template.docx?lang=id")
    assert tpl.status_code == 200
    assert tpl.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert tpl.content[:4] == b"PK\x03\x04"
    assert "CV_ATS_Template_ID.docx" in tpl.headers.get("content-disposition", "")

    # 5. Save -> Interviewing -> verify in /api/web/saved
    assert client.post(f"/api/web/matches/{jid}/action", json={"action": "save"}).json()["saved_count"] == 1
    assert client.post(f"/api/web/matches/{jid}/action", json={"action": "interviewing"}).json()["status"] == "interviewing"
    saved = client.get("/api/web/saved").json()
    assert saved["saved_count"] == 1 and saved["items"][0]["status"] == "interviewing"

    # 6. Chat AI follow-up grounded on last job + persisted history
    chat = client.post("/api/web/chat", json={"message": "gajinya berapa?"})
    assert chat.status_code == 200
    assert "5.000.000" in chat.json()["replies"][0]["text_html"]
    assert len(client.get("/api/web/chat").json()["history"]) == 2

    # Clear industry filter before next match
    client.patch("/api/web/preferences", json={"preferred_industries": [], "min_salary_idr": 0})

    # 7. Next match (Finance Staff) -> dismiss with reason 'domain' learns 'finance', then undo restores 'sent'
    nxt2 = client.post("/api/web/match/next").json()["job"]
    assert nxt2 is not None
    dis = client.post(f"/api/web/matches/{nxt2['id']}/action", json={"action": "dismiss", "reason": "domain"}).json()
    assert dis["learned_keyword"] == "finance"
    undo = client.post(f"/api/web/matches/{nxt2['id']}/action", json={"action": "undo"}).json()
    assert undo["status"] == "sent"
    # Plain undo keeps the blocked keyword; undo with unblock (skip card restored) drops it.
    assert "finance" in undo["user"]["negative_keywords"]
    client.post(f"/api/web/matches/{nxt2['id']}/action", json={"action": "dismiss", "reason": "domain"})
    undo2 = client.post(f"/api/web/matches/{nxt2['id']}/action", json={"action": "undo", "unblock": True}).json()
    assert undo2["status"] == "sent"
    assert "finance" not in undo2["user"]["negative_keywords"]

    # 8. Reset clears dismissed/sent while keeping interviewing role
    rst = client.post("/api/web/reset").json()
    assert rst["cleared"] == 1
    assert client.get("/api/web/saved").json()["saved_count"] == 1


def test_web_rate_limiter_returns_429(tmp_path) -> None:
    client, _ = _make_web_client(tmp_path, rate_limit=2)
    assert client.post("/api/web/chat", json={"message": "halo"}).status_code == 200
    assert client.post("/api/web/chat", json={"message": "halo lagi"}).status_code == 200
    assert client.post("/api/web/chat", json={"message": "ketiga"}).status_code == 429


def test_web_ui_audit_guardrails(tmp_path) -> None:
    client, _ = _make_web_client(tmp_path)
    html = client.get("/").text
    css = client.get("/static/app.css").text
    js = client.get("/static/app.js").text

    assert '<h1 class="sr-only" id="active-screen-heading">' in html
    assert '<label for="chat-input"' in html
    assert "env(safe-area-inset-top" in css
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert "--border-control:" in css
    assert "--touch-min: 44px;" in css
    assert "openConfirmSheet" in js and "/api/web/reset" in js
    assert 'for="custom-neg-input"' in js
    assert "btn-toggle-prefs" in js
    versioned_js = client.get("/static/app.js?v=7")
    assert versioned_js.status_code == 200
    assert "immutable" in versioned_js.headers.get("cache-control", "")

    chat = client.post("/api/web/chat", json={"message": "halo"})
    assert chat.status_code == 200
    body = chat.json()
    assert "last_job" in body and "saved_count" in body


def test_phase1_hardening_limits_uploads_docs_and_health(tmp_path) -> None:
    # 1. Docs hidden & health reports scheduler/poller telemetry when admin token is set
    app_client, db = _make_web_client(tmp_path)
    assert app_client.get("/docs").status_code == 404
    assert app_client.get("/openapi.json").status_code == 404
    health = app_client.get("/health").json()
    assert "last_ingest_at" in health
    assert "last_ingest_age_hours" in health
    assert health["telegram_poller_running"] is False

    # 2. Per-IP limit blocks cookieless requests (fresh clients clearing cookies)
    client, _ = _make_web_client(tmp_path, rate_limit=2)
    c_no_cookie_1 = TestClient(client.app)
    c_no_cookie_2 = TestClient(client.app)
    c_no_cookie_3 = TestClient(client.app)
    assert c_no_cookie_1.post("/api/web/chat", json={"message": "1"}).status_code == 200
    assert c_no_cookie_2.post("/api/web/chat", json={"message": "2"}).status_code == 200
    assert c_no_cookie_3.post("/api/web/chat", json={"message": "3"}).status_code == 429

    # 3. Streaming upload size cap returns 413 for > MAX_CV_BYTES
    c_big = TestClient(client.app)
    # Give c_big a separate forwarded IP so per-IP rate limit doesn't mask 413 check
    big_res = c_big.post(
        "/api/web/cv",
        content=b"x" * (5 * 1024 * 1024 + 64),
        headers={"X-Filename": "big.pdf", "X-Forwarded-For": "10.0.0.99"},
    )
    assert big_res.status_code == 413

    # 4. Global daily AI cap returns 429 once max_daily_ai_calls is reached
    #    (fresh DB: the counter is persisted per database, see the restart test below)
    cfg = Settings(gemini_api_key="", telegram_bot_token="", max_daily_ai_calls=2, web_session_secret="sec")
    app_capped = create_app(db=Database(tmp_path / "capped.db"), ai=AIClient(cfg), settings=cfg)
    c_a = TestClient(app_capped)
    c_b = TestClient(app_capped)
    c_c = TestClient(app_capped)
    assert c_a.post("/api/web/chat", json={"message": "a"}, headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 200
    assert c_b.post("/api/web/chat", json={"message": "b"}, headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 200
    assert c_c.post("/api/web/chat", json={"message": "c"}, headers={"X-Forwarded-For": "3.3.3.3"}).status_code == 429



def test_daily_web_ai_cap_survives_restart(tmp_path) -> None:
    """A redeploy (new app on the same DB) must not reset today's web AI count."""
    cfg = Settings(gemini_api_key="", telegram_bot_token="", max_daily_ai_calls=2, web_session_secret="sec")
    db_path = tmp_path / "restart.db"
    first = TestClient(create_app(db=Database(db_path), ai=AIClient(cfg), settings=cfg))
    assert first.post("/api/web/chat", json={"message": "a"}, headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 200
    assert first.post("/api/web/chat", json={"message": "b"}, headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 200

    restarted = TestClient(create_app(db=Database(db_path), ai=AIClient(cfg), settings=cfg))
    res = restarted.post("/api/web/chat", json={"message": "c"}, headers={"X-Forwarded-For": "3.3.3.3"})
    assert res.status_code == 429


def test_health_reports_ok_without_telegram(tmp_path) -> None:
    client, _ = _make_web_client(tmp_path)
    health = client.get("/health").json()
    assert health["status"] == "ok"
    assert health["problems"] == []
    assert health["telegram_last_poll_age_seconds"] is None


def test_health_degraded_when_poller_stale(tmp_path) -> None:
    client, _ = _make_web_client(tmp_path)
    client.app.state.telegram_poller_status = lambda: {
        "running": True,
        "healthy": False,
        "last_poll_age_seconds": 900.0,
    }
    health = client.get("/health").json()
    assert health["status"] == "degraded"
    assert "telegram_poller_stale" in health["problems"]
    assert health["telegram_poller_running"] is True
    assert health["telegram_last_poll_age_seconds"] == 900.0


def test_dismiss_uncreated_queued_job_persists_dismissed(tmp_path) -> None:
    """Dismissing a queued batch job (no prior match row) must save status='dismissed', not 'sent'."""
    client, db = _make_web_client(tmp_path)
    from app.models import Job

    job, _ = db.upsert_job(
        Job(
            external_id="queued-skip-1",
            source="kalibrr:id",
            title="Junior Operations Analyst",
            company="PT Cepat",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://example.com/queued-skip-1",
        )
    )
    assert job.id is not None

    boot = client.get("/api/web/me")
    assert boot.status_code == 200

    res = client.post(
        f"/api/web/matches/{job.id}/action",
        json={"action": "dismiss", "reason": "location", "score": 0.81, "fit_reasons": ["Fit"]},
    )
    assert res.status_code == 200
    assert res.json()["status"] == "dismissed"

    me_after = client.get("/api/web/me").json()
    assert me_after["last_job"] is None


def test_seen_action_and_cross_city_dedup_in_match_batch(tmp_path) -> None:
    """Clicking Lanjut ('seen') persists sent without clobbering saved, and cross-city dupes are skipped."""
    client, db = _make_web_client(tmp_path)
    from app.ai.client import AIClient
    from app.config import Settings

    ai = AIClient(Settings(gemini_api_key=""))
    # Clear seed-like setup jobs? No, just add cross-city duplicates for HR Generalist.
    j_id, _ = db.upsert_job(
        Job(
            external_id="dup-city-1",
            source="disnakerja:id",
            title="Lowongan Kerja Junior Data Analyst - Fresh Graduate",
            company="PT Analitik Nusantara",
            location="Indonesia",
            country="Indonesia",
            apply_url="https://example.com/da-id",
            description_text="Fresh graduate S1 Statistika/Informatika Python SQL Excel.",
            skills_required=["Python", "SQL", "Excel"],
            embedding=ai.embed("Junior Data Analyst Python SQL Excel Indonesia"),
        )
    )
    j_jkt, _ = db.upsert_job(
        Job(
            external_id="dup-city-2",
            source="jobstreet:id",
            title="Junior Data Analyst",
            company="PT Analitik Nusantara Tbk",
            location="Jakarta Selatan",
            country="Indonesia",
            apply_url="https://id.jobstreet.com/job/999001",
            description_text="Fresh graduate S1 Statistika/Informatika Python SQL Excel.",
            skills_required=["Python", "SQL", "Excel"],
            embedding=ai.embed("Junior Data Analyst Python SQL Excel Jakarta"),
        )
    )
    assert j_id.id is not None and j_jkt.id is not None

    cv_bytes = (
        b"BUDI SANTOSO\nbudi@example.com\n"
        b"S1 Statistika, Universitas Indonesia (2025), IPK 3.60/4.00\n"
        b"Target: Junior Data Analyst\nSkills: Python, SQL, Excel\n"
    )
    assert client.post("/api/web/cv", content=cv_bytes, headers={"X-Filename": "cv_budi.txt"}).status_code == 200
    assert client.patch(
        "/api/web/preferences",
        json={"target_locations": ["Indonesia"], "inferred_roles": ["Junior Data Analyst"]},
    ).status_code == 200

    # Batch of limit=8 must collapse the two cross-city copies into at most 1 item.
    batch1 = client.post("/api/web/match/batch", json={"limit": 8, "exclude_ids": [], "mark_first_sent": False})
    assert batch1.status_code == 200
    ids1 = [j["id"] for j in batch1.json()["jobs"]]
    assert not ({j_id.id, j_jkt.id}.issubset(set(ids1)))

    # Mark j_id as saved, then send 'seen' -> must stay 'saved'.
    assert client.post(f"/api/web/matches/{j_id.id}/action", json={"action": "save"}).status_code == 200
    seen_res = client.post(f"/api/web/matches/{j_id.id}/action", json={"action": "seen"})
    assert seen_res.status_code == 200
    assert seen_res.json()["status"] == "saved"

    # Next batch must NOT return the Jakarta copy of the same company + title.
    batch2 = client.post("/api/web/match/batch", json={"limit": 8, "exclude_ids": [], "mark_first_sent": False})
    assert batch2.status_code == 200
    ids2 = [j["id"] for j in batch2.json()["jobs"]]
    assert j_jkt.id not in ids2


def test_skip_blocks_industry_and_undo_unblocks(tmp_path) -> None:
    client, db = _make_web_client(tmp_path)
    client.get("/api/web/me")
    job_id = 2  # "Finance Staff" (second job in the fixture)
    assert db.get_job(job_id).title == "Finance Staff"
    with db._conn() as conn:  # the fixture text classifies to no industry; pin one
        conn.execute("UPDATE jobs SET industry = 'Banking & Fintech' WHERE id = ?", (job_id,))
    dis = client.post(f"/api/web/matches/{job_id}/action", json={"action": "dismiss", "reason": "industry"}).json()
    ind = dis["blocked_industry"]
    assert ind == "Banking & Fintech"
    assert dis["user"]["blocked_industries"] == [ind]

    # The matcher drops every job in a blocked industry.
    from app.ai.matcher import _passes_hard_filters

    user = db.get_user(dis["user"]["id"]) if dis["user"].get("id") else None
    job = db.get_job(job_id)
    if user is not None:
        loose = user.model_copy(update={"target_locations": [], "negative_keywords": []})
        assert not _passes_hard_filters(loose, job.model_copy(update={"industry": ind}))
        assert _passes_hard_filters(
            loose.model_copy(update={"blocked_industries": []}), job.model_copy(update={"industry": ind})
        )

    # Undo with unblock_industry lifts the block again.
    undo = client.post(
        f"/api/web/matches/{job_id}/action", json={"action": "undo", "unblock_industry": True}
    ).json()
    assert undo["user"]["blocked_industries"] == []

    # Profile can set / clear blocked industries; unknown names are dropped.
    prefs = client.patch(
        "/api/web/preferences", json={"blocked_industries": [ind, "Not An Industry", ind]}
    ).json()
    assert prefs["user"]["blocked_industries"] == [ind]
    assert client.patch("/api/web/preferences", json={"blocked_industries": []}).json()["user"]["blocked_industries"] == []


def test_delete_saved_removes_it_from_saved(tmp_path) -> None:
    client, _ = _make_web_client(tmp_path)
    client.get("/api/web/me")
    client.post("/api/web/matches/1/action", json={"action": "save"})
    assert client.get("/api/web/saved").json()["saved_count"] == 1
    res = client.post("/api/web/matches/1/action", json={"action": "dismiss"}).json()
    assert res["saved_count"] == 0 and res["learned_keyword"] == "" and res["blocked_industry"] == ""
    assert client.get("/api/web/saved").json()["items"] == []


def test_web_sample_match_and_referral_attribution(tmp_path) -> None:
    from app.models import Job

    client, db = _make_web_client(tmp_path)
    j, _ = db.upsert_job(
        Job(
            external_id="sample-1",
            source="kalibrr:id",
            title="Junior Data Analyst",
            company="PT Contoh",
            location="Jakarta",
            country="Indonesia",
            salary_text="Rp 7.000.000",
            apply_url="https://www.kalibrr.com/c/contoh/jobs/1/x",
            description_text="Fresh graduate S1 Statistika Python SQL.",
            skills_required=["Python", "SQL"],
        )
    )
    assert j.id is not None

    sample = client.get("/api/web/sample-match?lang=id")
    assert sample.status_code == 200
    body = sample.json()
    assert body["job"]["id"] == j.id
    assert body["job"]["score_pct"] == 89

    # Web signup with ?src=tiktok header attribution records signup_source='tiktok'.
    c2 = TestClient(client.app)
    cv_bytes = b"BUDI SANTOSO\nbudi@example.com\nS1 Informatika\nSkills: Python, SQL\n"
    up = c2.post(
        "/api/web/cv",
        content=cv_bytes,
        headers={"X-Filename": "cv_budi.txt", "X-Sharelok-Ref": "src_tiktok"},
    )
    assert up.status_code == 200
    stats = db.get_referral_stats()
    assert {"source": "tiktok", "signups": 1, "with_cv": 1} in stats["signups_by_source"]


def test_web_sample_match_skips_cards_real_matches_would_skip(tmp_path) -> None:
    from app.models import Job

    client, db = _make_web_client(tmp_path)

    def add(ext: str, **over) -> Job:
        fields = dict(
            external_id=ext,
            source="disnakerja:id",
            title="Junior Data Analyst",
            company="PT Contoh",
            location="Jakarta",
            country="Indonesia",
            salary_text="Rp 7.000.000",
            apply_url=f"https://example.com/{ext}",
            description_text="Fresh graduate S1.",
        )
        fields.update(over)
        return db.upsert_job(Job(**fields))[0]

    # More skills than the good job, so these would win on ranking alone.
    rich = ["SQL", "Tableau", "Power BI", "Excel", "Kaizen"]
    add("company-title", title="PT Mondelēz Indonesia", company="PT Mondelēz Indonesia", skills_required=rich)
    dead = add("dead-link", title="Process Engineer", company="PT Mati", skills_required=rich)
    db.set_link_status(dead.id, "dead")
    good = add("good", skills_required=["Python", "SQL"])

    job = client.get("/api/web/sample-match?lang=id").json()["job"]
    assert job["id"] == good.id
    assert job["title"] == "Junior Data Analyst"


def test_web_custom_rejection_reason_persists_blocks_and_undoes(tmp_path) -> None:
    client, db = _make_web_client(tmp_path)
    client.get("/api/web/me")
    res = client.post(
        "/api/web/matches/1/action",
        json={
            "action": "dismiss",
            "reason": "custom",
            "custom_reason": "  Shift   malam tidak cocok  ",
            "block_custom_keyword": True,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["learned_keyword"] == "shift malam tidak cocok"
    assert "shift malam tidak cocok" in body["user"]["negative_keywords"]

    uid = body["user"]["id"]
    match, _ = db.list_user_matches(uid, statuses=["dismissed"])[0]
    assert match.dismiss_reason == "custom"
    assert match.dismiss_note == "Shift malam tidak cocok"

    # Metrics expose dismiss_reasons and anonymized recent_custom_reasons
    metrics = db.get_match_metrics(days=30)
    assert metrics["dismiss_reasons"]["custom"] == 1
    assert any(r["note"] == "Shift malam tidak cocok" for r in metrics["recent_custom_reasons"])

    # Undo clears dismiss_reason/dismiss_note and unblocks custom keyword
    undo = client.post(
        "/api/web/matches/1/action",
        json={"action": "undo", "unblock": True, "unblock_keyword": "shift malam tidak cocok"},
    )
    assert undo.status_code == 200
    assert "shift malam tidak cocok" not in undo.json()["user"]["negative_keywords"]
    restored, _ = db.list_user_matches(uid, statuses=["sent"])[0]
    assert restored.dismiss_reason is None and restored.dismiss_note is None


def test_web_domain_skip_expands_quality_family_and_undoes_all(tmp_path) -> None:
    from app.models import Job

    client, db = _make_web_client(tmp_path)
    qa1, _ = db.upsert_job(
        Job(
            external_id="qa-1",
            source="kalibrr:id",
            title="Quality Assurance Staff",
            company="PT Mutu Satu",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://www.kalibrr.com/c/mutu/jobs/1/qa",
            description_text="Fresh graduate S1 Teknik Kimia QA.",
        )
    )
    qa2, _ = db.upsert_job(
        Job(
            external_id="qa-2",
            source="kalibrr:id",
            title="Quality Control Analyst",
            company="PT Mutu Dua",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://www.kalibrr.com/c/mutu/jobs/2/qc",
            description_text="Fresh graduate S1 Teknik Kimia QC.",
        )
    )
    qa3, _ = db.upsert_job(
        Job(
            external_id="qa-3",
            source="kalibrr:id",
            title="QA/QC Engineer",
            company="PT Mutu Tiga",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://www.kalibrr.com/c/mutu/jobs/3/qaqc",
            description_text="Fresh graduate S1 Teknik Kimia QA/QC.",
        )
    )
    assert qa1.id and qa2.id and qa3.id

    cv_bytes = b"BUDI SANTOSO\nbudi@example.com\nS1 Teknik Kimia\nSkills: Process Engineering, Aspen, Excel\n"
    assert client.post("/api/web/cv", content=cv_bytes, headers={"X-Filename": "cv.txt"}).status_code == 200

    res = client.post(f"/api/web/matches/{qa1.id}/action", json={"action": "dismiss", "reason": "domain"})
    assert res.status_code == 200
    body = res.json()
    assert body["learned_keyword"] == "quality"
    assert body["learned_keywords"] == ["quality", "qa/qc", "qc", "qa"]
    assert set(body["learned_keywords"]).issubset(set(body["user"]["negative_keywords"]))

    # Subsequent batch must not surface any sibling Quality / QA / QC roles.
    batch = client.post("/api/web/match/batch", json={"limit": 8, "exclude_ids": [], "mark_first_sent": False})
    assert batch.status_code == 200
    returned_ids = {j["id"] for j in batch.json()["jobs"]}
    assert qa1.id not in returned_ids
    assert qa2.id not in returned_ids
    assert qa3.id not in returned_ids

    # Undo removes every keyword that the domain skip added.
    undo = client.post(
        f"/api/web/matches/{qa1.id}/action",
        json={"action": "undo", "unblock": True, "unblock_keywords": body["learned_keywords"]},
    )
    assert undo.status_code == 200
    for kw in ("quality", "qa/qc", "qc", "qa"):
        assert kw not in undo.json()["user"]["negative_keywords"]

