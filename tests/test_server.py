from __future__ import annotations

from fastapi.testclient import TestClient

from app.ai.client import AIClient
from app.config import Settings
from app.db import Database
from app.server import create_app


def test_server_ingest_stats_and_tracked_redirect(tmp_path) -> None:
    db = Database(tmp_path / "server.db")
    ai = AIClient(Settings(gemini_api_key=""))
    app = create_app(db=db, ai=ai, settings=Settings(gemini_api_key="", telegram_bot_token=""))
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    ingest = client.post("/api/ingest?include_seed=true&include_live_ats=false")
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

    stats = client.get("/api/stats").json()
    assert stats["clicks_total"] == 1
    assert stats["click_through_rate_pct"] == 100.0
