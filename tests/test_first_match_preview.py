"""First match before setup: a new user sees one real job right after the CV is read.

Telegram shows a match card before the location / dealbreaker questions, and the web app shows
its deck before a location is picked. Until then matching runs Indonesia-wide + remote.
WhatsApp is unchanged on purpose.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.ai.client import AIClient
from app.ai.matcher import PREVIEW_LOCATIONS, with_preview_locations
from app.channels import telegram_bot
from app.channels.telegram_bot import TelegramBotService
from app.config import Settings
from app.db import Database
from app.i18n import t
from app.models import Job, StructuredCV, User
from app.server import create_app

NOW = datetime.now(timezone.utc)
CV_TEXT = "Budi Santoso. S1 Informatika. Python, SQL, FastAPI, Docker."


def _structured() -> StructuredCV:
    return StructuredCV(
        full_name="Budi Santoso",
        degree="S1 Informatika",
        skills=["Python", "SQL", "FastAPI", "Docker"],
        inferred_roles=["Junior Software Engineer"],
        role_options=["Junior Software Engineer"],
    )


def _job(ai: AIClient, **overrides) -> Job:
    data = dict(
        external_id="j-jkt",
        source="kalibrr:id",
        title="Junior Software Engineer",
        company="PT Maju Jaya",
        location="Jakarta Selatan",
        country="Indonesia",
        min_yoe=0,
        max_yoe=1,
        apply_url="https://www.kalibrr.com/c/maju/jobs/1/junior-swe",
        description_text="Fresh graduate welcome. Python, SQL, FastAPI.",
        skills_required=["Python", "SQL", "FastAPI"],
        embedding=ai.embed("Junior Software Engineer Python SQL FastAPI Jakarta"),
    )
    data.update(overrides)
    return Job(**data)


def _sg_job(ai: AIClient) -> Job:
    return _job(
        ai,
        external_id="j-sg",
        company="Lion Tech Pte Ltd",
        location="Singapore",
        country="Singapore",
        apply_url="https://example.com/sg-swe",
    )


# ── matcher helper ───────────────────────────────────────────────────────


def test_with_preview_locations_only_fills_empty_locations() -> None:
    fresh = User(id=1, channel_user_id="1", created_at=NOW)
    preview = with_preview_locations(fresh)
    assert preview.target_locations == list(PREVIEW_LOCATIONS) == ["indonesia", "remote"]
    assert fresh.target_locations == []  # original untouched

    picked = User(id=2, channel_user_id="2", target_locations=["Jabodetabek"], created_at=NOW)
    assert with_preview_locations(picked) is picked


# ── Telegram ─────────────────────────────────────────────────────────────


class _Status:
    def __init__(self) -> None:
        self.edits: list[tuple[str, dict]] = []

    async def edit_text(self, text, **kw):
        self.edits.append((text, kw))


class _Msg:
    def __init__(self, document) -> None:
        self.document = document
        self.photo = None
        self.chat_id = 777
        self.replies: list[tuple[str, dict]] = []
        self.status = _Status()

    async def reply_text(self, text, **kw):
        self.replies.append((text, kw))
        return self.status

    async def reply_html(self, text, **kw):
        self.replies.append((text, kw))
        return self.status


class _Bot:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_message(self, **kw):
        self.sent.append(kw)
        return _Status()


def _service(tmp_path, monkeypatch, lang: str = "id"):
    ai = AIClient(Settings(gemini_api_key=""))
    svc = TelegramBotService.__new__(TelegramBotService)  # skip network-bound Application build
    svc.db = Database(tmp_path / "bot.db")
    svc.ai = ai
    svc.settings = Settings(gemini_api_key="")
    bot = _Bot()
    svc.app = SimpleNamespace(bot=bot)
    user, _ = svc.db.get_or_create_user("777", "Budi")
    svc.db.update_user(user.id, language=lang, onboarding_step="awaiting_cv")

    def fake_parse(filename, data, ai_client):
        s = _structured()
        return CV_TEXT, s, ai_client.embed("Junior Software Engineer Python SQL FastAPI")

    monkeypatch.setattr(telegram_bot, "parse_cv_upload", fake_parse)
    return svc, bot, user.id


def _upload(svc) -> _Msg:
    doc = SimpleNamespace(file_id="d1", file_name="cv.pdf", mime_type="application/pdf", file_size=100)
    msg = _Msg(doc)

    async def get_file(file_id):
        async def download_as_bytearray():
            return bytearray(b"%PDF-1.4 fake")

        return SimpleNamespace(download_as_bytearray=download_as_bytearray)

    ctx = SimpleNamespace(bot=SimpleNamespace(get_file=get_file))
    user = SimpleNamespace(id=777, first_name="Budi", language_code="id")
    asyncio.run(svc.handle_document(SimpleNamespace(effective_user=user, message=msg), ctx))
    return msg


def _callbacks(markup) -> list[str]:
    return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]


def test_new_telegram_user_sees_a_match_before_setup(tmp_path, monkeypatch) -> None:
    svc, bot, uid = _service(tmp_path, monkeypatch)
    job, _ = svc.db.upsert_job(_job(svc.ai))

    msg = _upload(svc)

    # 1. "Reading your CV" turns into the intro, 2. one match card, 3. CV summary + refine ask last.
    assert msg.status.edits[0][0] == t("id", "first_match_intro")
    assert len(bot.sent) == 1
    assert "Junior Software Engineer" in bot.sent[0]["text"]
    assert f"save:{job.id}" in _callbacks(bot.sent[0]["reply_markup"])
    refine_text, kw = msg.replies[-1]
    assert refine_text.startswith(t("id", "first_match_refine"))
    assert "Budi" in refine_text or "Junior Software Engineer" in refine_text
    assert "cv_ok" in _callbacks(kw["reply_markup"])

    # The teaser is a real match: recorded, and onboarding still waits for the CV confirm.
    assert [m.job_id for m, _ in svc.db.list_user_matches(uid, limit=10)] == [job.id]
    user = svc.db.get_user(uid)
    assert user.onboarding_step == "confirm_cv"
    assert user.target_locations == []


def test_teaser_skips_roles_outside_indonesia(tmp_path, monkeypatch) -> None:
    svc, bot, _ = _service(tmp_path, monkeypatch)
    svc.db.upsert_job(_sg_job(svc.ai))

    msg = _upload(svc)

    # No Indonesian or remote match: the old flow (summary in place of the status message).
    assert bot.sent == []
    assert len(msg.status.edits) == 1
    assert t("id", "first_match_intro") not in msg.status.edits[0][0]
    assert "cv_ok" in _callbacks(msg.status.edits[0][1]["reply_markup"])


def test_returning_user_cv_refresh_has_no_teaser(tmp_path, monkeypatch) -> None:
    svc, bot, uid = _service(tmp_path, monkeypatch)
    svc.db.update_user(uid, target_locations=["Jabodetabek"], needs_visa=False, onboarding_step="ready")
    svc.db.upsert_job(_job(svc.ai))

    msg = _upload(svc)

    assert bot.sent == []
    assert t("id", "first_match_intro") not in msg.status.edits[-1][0]


# ── Web ──────────────────────────────────────────────────────────────────


def _web_client(tmp_path) -> tuple[TestClient, Database, AIClient]:
    cfg = Settings(
        gemini_api_key="",
        telegram_bot_token="",
        admin_api_token="admin-secret-123",
        web_session_secret="web-secret-123",
    )
    db = Database(tmp_path / "web.db")
    ai = AIClient(cfg)
    return TestClient(create_app(db=db, ai=ai, settings=cfg)), db, ai


CV_BYTES = (
    b"BUDI SANTOSO\nbudi@example.com\n"
    b"S1 Informatika, Universitas Indonesia (2025), IPK 3.60/4.00\n"
    b"Target: Junior Software Engineer\nSkills: Python, SQL, FastAPI\n"
)


def test_web_deck_works_before_a_location_is_picked(tmp_path) -> None:
    client, db, ai = _web_client(tmp_path)
    jkt, _ = db.upsert_job(_job(ai))
    sg, _ = db.upsert_job(_sg_job(ai))

    up = client.post("/api/web/cv", content=CV_BYTES, headers={"X-Filename": "cv_budi.txt"})
    assert up.status_code == 200
    assert up.json()["user"]["target_locations"] == []

    batch = client.post("/api/web/match/batch", json={"limit": 8, "exclude_ids": [], "mark_first_sent": False})
    ids = [j["id"] for j in batch.json()["jobs"]]
    assert jkt.id in ids
    assert sg.id not in ids  # preview never shows Singapore to someone who hasn't asked

    nxt = client.post("/api/web/match/next").json()
    assert nxt["job"]["id"] == jkt.id


def test_web_ui_no_longer_gates_the_deck_on_location(tmp_path) -> None:
    client, _, _ = _web_client(tmp_path)
    js = client.get("/static/app.js").text
    assert "if (!state.cv || !state.user?.target_locations?.length) return;" not in js
    assert "attachRefineLoc" in js and "refine_loc_title" in js
    assert "goToFirstMatch" in js
