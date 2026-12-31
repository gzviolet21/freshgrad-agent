"""Save / Applied buttons on old cards must not move a job back to an earlier stage."""
from __future__ import annotations

import asyncio

import pytest

from app.ai.client import AIClient
from app.channels.whatsapp_bot import WhatsAppBotService
from app.config import Settings
from app.i18n import t
from tests.test_onboarding_feedback import _press, _ready_user_with_jobs, _service
from tests.test_web_ui import _make_web_client


def _status(db, user_id: int, job_id: int) -> str:
    return next(m.status for m, j in db.list_user_matches(user_id) if j.id == job_id)


@pytest.mark.parametrize(
    ("current", "tap", "expected"),
    [
        ("sent", "saved", "saved"),
        ("dismissed", "saved", "saved"),
        ("saved", "applied", "applied"),
        ("applied", "applied", "applied"),
        ("applied", "saved", "applied"),
        ("interviewing", "saved", "interviewing"),
        ("interviewing", "applied", "interviewing"),
    ],
)
def test_keep_progress_only_moves_forward(tmp_path, current, tap, expected):
    svc, _, uid = _service(tmp_path)
    job, _ = _ready_user_with_jobs(svc, uid)
    svc.db.update_match_status(uid, job.id, current)

    match = svc.db.update_match_status(uid, job.id, tap, keep_progress=True)

    assert match is not None and match.status == expected
    assert _status(svc.db, uid, job.id) == expected


def test_telegram_old_save_button_keeps_applied(tmp_path):
    svc, _, uid = _service(tmp_path)
    job, _ = _ready_user_with_jobs(svc, uid)

    _press(svc, f"save:{job.id}")
    assert _status(svc.db, uid, job.id) == "saved"
    _press(svc, f"applied:{job.id}")
    query = _press(svc, f"save:{job.id}")

    assert _status(svc.db, uid, job.id) == "applied"
    assert "already marked as Applied" in str(query.message.__dict__)


def test_whatsapp_old_save_button_keeps_applied(tmp_path):
    svc, _, _ = _service(tmp_path)
    cfg = Settings(gemini_api_key="")
    wa = WhatsAppBotService(db=svc.db, ai=AIClient(cfg), settings=cfg)
    user, _ = svc.db.get_or_create_user("62811", "Budi", channel="whatsapp")
    job, _ = _ready_user_with_jobs(svc, user.id)
    sent: list[str] = []

    async def capture(to, text, **kwargs):
        sent.append(text)

    wa.send_text = capture
    for action in ("applied", "save"):
        asyncio.run(wa._handle_interactive(user, f"{action}:{job.id}"))

    assert _status(svc.db, user.id, job.id) == "applied"
    assert "already marked as Applied" in sent[-1]


def test_web_feed_save_keeps_stage_but_saved_tab_can_move_back(tmp_path):
    client, _ = _make_web_client(tmp_path)
    client.get("/api/web/me")

    def act(action: str) -> str:
        return client.post("/api/web/matches/2/action", json={"action": action}).json()["status"]

    assert act("save") == "saved"
    assert act("applied") == "applied"
    assert act("save") == "applied"  # feed card button
    assert act("saved") == "saved"  # stage picked in the Saved tab


@pytest.mark.parametrize("lang", ["en", "id"])
@pytest.mark.parametrize("key", ["already_applied_ack", "already_interviewing_ack"])
def test_kept_stage_copy_exists(lang, key):
    assert "<b>X</b> @ Y" in t(lang, key, title="X", company="Y")
