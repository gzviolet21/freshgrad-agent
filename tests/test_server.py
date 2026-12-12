from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.ai.client import AIClient
from app.config import Settings
from app.db import Database
from app.server import create_app

TOKEN = "test-admin-token-123"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _client(tmp_path, admin_api_token: str = TOKEN) -> tuple[TestClient, Database]:
    db = Database(tmp_path / "server.db")
    settings = Settings(gemini_api_key="", telegram_bot_token="", admin_api_token=admin_api_token)
    ai = AIClient(settings)
    return TestClient(create_app(db=db, ai=ai, settings=settings)), db


def test_server_ingest_stats_and_tracked_redirect(tmp_path) -> None:
    client, db = _client(tmp_path)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert "version" in health.json()

    ingest = client.post("/api/ingest?include_seed=true&include_live_ats=false", headers=AUTH)
    assert ingest.status_code == 200
    assert ingest.json()["inserted"] >= 10

    user, _ = db.get_or_create_user("999", name="Tester")
    jobs = db.list_unmatched_fresh_grad_jobs(user.id)
    target = jobs[0]
    assert target.id is not None
    db.create_match(user.id, target.id, 0.88, ["Great fit"])

    redirect = client.get(f"/j/{target.short_code}?u={user.id}", follow_redirects=False)
    assert redirect.status_code == 302
    assert redirect.headers["location"] == target.apply_url
    assert redirect.headers.get("referrer-policy") == "no-referrer"

    stats = client.get("/api/stats", headers=AUTH).json()
    assert stats["clicks_total"] == 1
    assert stats["click_through_rate_pct"] == 100.0


ADMIN_ROUTES = [
    ("get", "/api/stats"),
    ("get", "/api/metrics"),
    ("get", "/api/referrals"),
    ("post", "/api/ingest?include_seed=true&include_live_ats=false"),
    ("post", "/api/ingest/jobs"),
    ("post", "/api/ingest/backfill-links"),
    ("get", "/health/ai"),
]


@pytest.mark.parametrize("method,path", ADMIN_ROUTES)
def test_admin_routes_reject_missing_token(tmp_path, method, path) -> None:
    client, _ = _client(tmp_path)
    res = getattr(client, method)(path)
    assert res.status_code == 401
    assert res.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("method,path", ADMIN_ROUTES)
@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": "Bearer wrong-token"},
        {"Authorization": f"Basic {TOKEN}"},
        {"Authorization": TOKEN},
        {"Authorization": "Bearer "},
        {"X-Admin-Token": "wrong-token"},
        {"X-Admin-Token": TOKEN[:-1]},
        {"X-Admin-Token": TOKEN + "x"},
    ],
)
def test_admin_routes_reject_wrong_token(tmp_path, method, path, headers) -> None:
    client, _ = _client(tmp_path)
    assert getattr(client, method)(path, headers=headers).status_code == 401


@pytest.mark.parametrize("method,path", ADMIN_ROUTES)
@pytest.mark.parametrize("unset", ["", "   ", "your_admin_token_here"])
def test_admin_routes_disabled_when_token_unset(tmp_path, method, path, unset) -> None:
    """Fail closed: no configured token means nobody gets in, not everybody."""
    client, _ = _client(tmp_path, admin_api_token=unset)
    assert getattr(client, method)(path).status_code == 503
    # Even a guess that matches the placeholder/empty value must not unlock it.
    assert getattr(client, method)(path, headers={"X-Admin-Token": unset}).status_code == 503
    assert getattr(client, method)(path, headers={"Authorization": f"Bearer {unset}"}).status_code == 503


@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": f"Bearer {TOKEN}"},
        {"Authorization": f"bearer {TOKEN}"},
        {"X-Admin-Token": TOKEN},
    ],
)
def test_admin_stats_accepts_valid_token(tmp_path, headers) -> None:
    client, _ = _client(tmp_path)
    res = client.get("/api/stats", headers=headers)
    assert res.status_code == 200
    assert "clicks_total" in res.json()


def test_rejected_ingest_does_not_touch_db(tmp_path) -> None:
    client, db = _client(tmp_path)
    assert client.post("/api/ingest?include_seed=true").status_code == 401
    user, _ = db.get_or_create_user("1", name="Probe")
    assert db.list_unmatched_fresh_grad_jobs(user.id) == []


def test_health_ai_with_token_reports_offline(tmp_path) -> None:
    client, _ = _client(tmp_path)
    res = client.get("/health/ai", headers=AUTH)
    assert res.status_code == 200
    assert res.json()["ok"] is False


def test_public_routes_stay_open(tmp_path) -> None:
    client, _ = _client(tmp_path)
    assert client.get("/health").status_code == 200
    assert client.get("/j/doesnotexist", follow_redirects=False).status_code == 404


def test_settings_reads_admin_token_from_env(monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_API_TOKEN", "from-env")
    s = Settings(_env_file=None)
    assert s.admin_api_token == "from-env"
    assert s.has_admin_token
    assert not Settings(_env_file=None, admin_api_token="").has_admin_token


def test_api_metrics_reports_source_conversion_blocked_keywords_and_cooldowns(tmp_path) -> None:
    from app.models import Job

    client, db = _client(tmp_path)
    user, _ = db.get_or_create_user("101", name="Azmi")
    db.update_user(user.id, negative_keywords=["sales executive", "canvassing"])

    j1, _ = db.upsert_job(
        Job(
            external_id="k-1",
            source="kalibrr:id",
            title="Process Engineer",
            company="PT Karya",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://example.com/1",
        )
    )
    j2, _ = db.upsert_job(
        Job(
            external_id="k-2",
            source="kalibrr:id",
            title="Sales Executive",
            company="PT Jual",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://example.com/2",
        )
    )
    j3, _ = db.upsert_job(
        Job(
            external_id="f-1",
            source="fantastic:workday",
            title="Graduate Engineer",
            company="Shell",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://example.com/3",
        )
    )
    assert j1.id and j2.id and j3.id

    db.create_match(user.id, j1.id, 0.90, ["Great fit"])
    db.update_match_status(user.id, j1.id, "saved")
    db.create_match(user.id, j2.id, 0.74, ["Okay"])
    db.update_match_status(user.id, j2.id, "dismissed")
    db.create_match(user.id, j3.id, 0.86, ["Great fit"])
    db.update_match_status(user.id, j3.id, "applied")
    db.mark_source_run("fantastic:")

    res = client.get("/api/metrics?days=14", headers=AUTH)
    assert res.status_code == 200
    body = res.json()
    assert body["window_days"] == 14
    assert body["overall"]["matches_total"] == 3
    assert body["overall"]["saved_or_applied"] == 2
    assert body["overall"]["dismissed"] == 1
    assert body["overall"]["positive_rate_pct"] == 66.7

    by_fam = {row["source_family"]: row for row in body["by_source_family"]}
    assert by_fam["kalibrr"]["active_jobs"] == 2
    assert by_fam["kalibrr"]["positive_rate_pct"] == 50.0
    assert by_fam["fantastic"]["active_jobs"] == 1
    assert by_fam["fantastic"]["positive_rate_pct"] == 100.0

    blocked = {row["keyword"]: row["users"] for row in body["top_blocked_keywords"]}
    assert blocked == {"sales executive": 1, "canvassing": 1}
    assert "fantastic:" in body["quota_source_last_runs"]


def test_trigger_ingest_defaults_to_live_ats(tmp_path, monkeypatch) -> None:
    import app.server as srv
    from app.ingestion.pipeline import IngestSummary

    called: dict[str, object] = {}

    async def fake_run_ingestion(db, ai, *, include_seed=True, include_live_ats=False, clear_seed_on_live=True, settings=None):
        called["include_seed"] = include_seed
        called["include_live_ats"] = include_live_ats
        called["clear_seed_on_live"] = clear_seed_on_live
        return IngestSummary(fetched=5, accepted_fresh_grad=5, inserted=5, updated=0)

    monkeypatch.setattr(srv, "run_ingestion", fake_run_ingestion)
    client, _ = _client(tmp_path)
    res = client.post("/api/ingest", headers=AUTH)
    assert res.status_code == 200
    assert called == {"include_seed": False, "include_live_ats": True, "clear_seed_on_live": True}


def test_stats_and_metrics_filter_stale_jobs_and_prune_preserves_matched(tmp_path) -> None:
    from datetime import datetime, timedelta, timezone
    from app.models import Job

    client, db = _client(tmp_path)
    user, _ = db.get_or_create_user("202", name="Sari")

    fresh, _ = db.upsert_job(
        Job(
            external_id="f-1",
            source="kalibrr:id",
            title="Fresh Role",
            company="PT Baru",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://example.com/fresh",
        )
    )
    stale_unmatched, _ = db.upsert_job(
        Job(
            external_id="s-1",
            source="kalibrr:id",
            title="Old Unmatched",
            company="PT Lama",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://example.com/old1",
        )
    )
    stale_matched, _ = db.upsert_job(
        Job(
            external_id="s-2",
            source="kalibrr:id",
            title="Old Saved",
            company="PT Saved",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://example.com/old2",
        )
    )
    assert fresh.id and stale_unmatched.id and stale_matched.id
    db.create_match(user.id, stale_matched.id, 0.85, ["fit"])

    old_40d = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    with db._conn() as conn:
        conn.execute(
            "UPDATE jobs SET last_seen_at = ? WHERE id IN (?, ?)",
            (old_40d, stale_unmatched.id, stale_matched.id),
        )

    assert client.get("/api/stats", headers=AUTH).json()["jobs_active_fresh_grad"] == 1
    metrics = client.get("/api/metrics", headers=AUTH).json()
    by_fam = {r["source_family"]: r for r in metrics["by_source_family"]}
    assert by_fam["kalibrr"]["active_jobs"] == 1

    pruned = db.prune_stale_jobs(max_stale_days=30)
    assert pruned == 1
    assert db.get_job(stale_unmatched.id) is None
    assert db.get_job(stale_matched.id) is not None
    assert db.get_job(fresh.id) is not None


def test_batch_ingest_jobs_filters_dedupes_and_marks_source_run(tmp_path) -> None:
    client, db = _client(tmp_path)
    payload = {
        "source_prefix": "jobstreet:",
        "jobs": [
            {
                "external_id": "js-1",
                "source": "jobstreet:id",
                "title": "Junior Data Analyst",
                "company": "PT Nusantara Data",
                "location": "Jakarta Selatan",
                "country": "Indonesia",
                "apply_url": "https://id.jobstreet.com/id/job/101",
                "description_text": "Fresh graduate S1 Teknik/Statistika, 0-2 years experience, SQL & Python.",
            },
            {
                "external_id": "js-2",
                "source": "jobstreet:id",
                "title": "Senior Data Engineering Manager",
                "company": "PT Nusantara Data",
                "location": "Jakarta Selatan",
                "country": "Indonesia",
                "apply_url": "https://id.jobstreet.com/id/job/102",
                "description_text": "Minimal 6 tahun pengalaman.",
            },
        ],
    }
    res = client.post("/api/ingest/jobs", json=payload, headers=AUTH)
    assert res.status_code == 200
    body = res.json()
    assert body["fetched"] == 2
    assert body["accepted_fresh_grad"] == 1
    assert body["inserted"] == 1
    assert body["by_source"] == {"jobstreet": 1}
    assert body["pruned"] == 0
    assert db.get_last_source_seen_at("jobstreet:") is not None


def test_prune_stale_jobs_removes_expired_unmatched_deadline(tmp_path) -> None:
    from datetime import datetime, timedelta, timezone
    from app.models import Job

    _, db = _client(tmp_path)
    expired, _ = db.upsert_job(
        Job(
            external_id="exp-1",
            source="kalibrr:id",
            title="Expired Role",
            company="PT Lama",
            location="Jakarta",
            country="Indonesia",
            deadline_at=datetime.now(timezone.utc) - timedelta(days=5),
            apply_url="https://example.com/exp-1",
        )
    )
    active, _ = db.upsert_job(
        Job(
            external_id="act-1",
            source="kalibrr:id",
            title="Open Role",
            company="PT Baru",
            location="Jakarta",
            country="Indonesia",
            deadline_at=datetime.now(timezone.utc) + timedelta(days=5),
            apply_url="https://example.com/act-1",
        )
    )
    assert expired.id and active.id
    pruned = db.prune_stale_jobs(max_stale_days=14, expired_grace_days=3)
    assert pruned == 1
    assert db.get_job(expired.id) is None
    assert db.get_job(active.id) is not None


def test_resolve_apply_link_skips_mailto_and_metrics_reports_per_source_clicks(tmp_path) -> None:
    from app.channels.base import resolve_apply_link
    from app.models import Job

    client, db = _client(tmp_path)
    mailto_job = Job(
        external_id="m-1",
        source="disnakerja:id",
        title="Staff Admin",
        company="PT Email",
        location="Jakarta",
        country="Indonesia",
        apply_url="mailto:hr@example.com?subject=Lamaran",
        short_code="abc123",
    )
    assert resolve_apply_link(mailto_job, 1, "https://sharelok.example.com", track_clicks=True).startswith("mailto:")

    web_job, _ = db.upsert_job(
        Job(
            external_id="js-click-1",
            source="jobstreet:id",
            title="Junior Analyst",
            company="PT Klik",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://id.jobstreet.com/job/999",
        )
    )
    user, _ = db.get_or_create_user("777", name="Clicker")
    assert web_job.id is not None
    db.create_match(user.id, web_job.id, 0.9, ["Fit"])
    res = client.get(f"/j/{web_job.short_code}?u={user.id}", follow_redirects=False)
    assert res.status_code == 302

    metrics = client.get("/api/metrics", headers=AUTH).json()
    assert metrics["overall"]["clicks_total"] == 1
    assert metrics["overall"]["ctr_pct"] == 100.0
    by_fam = {r["source_family"]: r for r in metrics["by_source_family"]}
    assert by_fam["jobstreet"]["clicks"] == 1
    assert by_fam["jobstreet"]["ctr_pct"] == 100.0


def test_ping_endpoint_returns_ok(tmp_path) -> None:
    client, _ = _client(tmp_path)
    res = client.get("/ping")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_health_caches_db_reads_and_survives_db_errors(tmp_path, monkeypatch) -> None:
    client, db = _client(tmp_path)
    calls = 0
    orig_get_task_last_run = db.get_task_last_run

    def counted_last_run(name: str):
        nonlocal calls
        calls += 1
        return orig_get_task_last_run(name)

    monkeypatch.setattr(db, "get_task_last_run", counted_last_run)
    assert client.get("/health").status_code == 200
    assert client.get("/health").status_code == 200
    assert calls == 1

    # On a fresh app, a DB error/lock must not fail or hang /health.
    client2, db2 = _client(tmp_path / "locked")

    def broken_last_run(name: str):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(db2, "get_task_last_run", broken_last_run)
    res = client2.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["last_ingest_at"] is None




