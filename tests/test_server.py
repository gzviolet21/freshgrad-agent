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

    stats = client.get("/api/stats", headers=AUTH).json()
    assert stats["clicks_total"] == 1
    assert stats["click_through_rate_pct"] == 100.0


ADMIN_ROUTES = [
    ("get", "/api/stats"),
    ("post", "/api/ingest?include_seed=true&include_live_ats=false"),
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
