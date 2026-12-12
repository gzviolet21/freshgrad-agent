"""Referral deep links (`ref_<code>`), promo-source links (`src_<tag>`) and the share button."""
from __future__ import annotations

import asyncio
import sqlite3
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.ai.client import AIClient
from app.channels.telegram_bot import TelegramBotService
from app.config import Settings
from app.db import Database
from app.i18n import t
from app.models import StructuredCV
from app.referral import (
    StartPayload,
    parse_start_payload,
    referral_link,
    source_link,
    telegram_share_url,
)
from app.server import create_app

# ── Payload parsing ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "arg,expected",
    [
        ("ref_AB12CD", StartPayload(referral_code="AB12CD", source="referral")),
        ("REF_ab12cd", StartPayload(referral_code="AB12CD", source="referral")),
        ("AB12CD", StartPayload(referral_code="AB12CD", source="referral")),  # legacy /invite links
        ("ab12cd", StartPayload(referral_code="AB12CD", source="referral")),
        ("src_tiktok", StartPayload(source="tiktok")),
        ("src_BEM-UI_2026", StartPayload(source="bem-ui_2026")),
        ("src_", StartPayload()),
        ("src_bad tag", StartPayload()),
        ("ref_", StartPayload()),
        ("ref_A!", StartPayload()),
        ("hello-world-this-is-long", StartPayload()),
        ("", StartPayload()),
        (None, StartPayload()),
    ],
)
def test_parse_start_payload(arg, expected) -> None:
    assert parse_start_payload(arg) == expected


def test_links() -> None:
    assert referral_link("sharelokbot", "AB12CD") == "https://t.me/sharelokbot?start=ref_AB12CD"
    assert source_link("sharelokbot", "tiktok") == "https://t.me/sharelokbot?start=src_tiktok"
    share = urlparse(telegram_share_url("https://t.me/sharelokbot?start=ref_AB12CD", "Coba ini & itu"))
    assert (share.scheme, share.netloc, share.path) == ("https", "t.me", "/share/url")
    q = parse_qs(share.query)
    assert q["url"] == ["https://t.me/sharelokbot?start=ref_AB12CD"]
    assert q["text"] == ["Coba ini & itu"]


# ── Database ─────────────────────────────────────────────────────────────


def _cv() -> StructuredCV:
    return StructuredCV(skills=["Excel"], target_roles=["Data Analyst"])


def test_referral_counts_only_real_codes_and_only_on_signup(tmp_path) -> None:
    db = Database(tmp_path / "ref.db")
    inviter, _ = db.get_or_create_user("1", name="Ana")

    friend, created = db.get_or_create_user("2", referred_by=inviter.referral_code, signup_source="referral")
    assert created and friend.referred_by == inviter.referral_code

    # A made-up code is dropped, and so is its "referral" source.
    stranger, _ = db.get_or_create_user("3", referred_by="ZZZZZZ", signup_source="referral")
    assert stranger.referred_by is None

    # An existing user tapping someone's link later does not count as a referral.
    again, created = db.get_or_create_user("1", referred_by=friend.referral_code, signup_source="referral")
    assert not created and again.referred_by is None

    assert db.count_referrals(inviter.referral_code) == 1
    assert db.count_referrals(friend.referral_code) == 0


def test_referral_stats_by_source_and_referrer(tmp_path) -> None:
    db = Database(tmp_path / "ref.db")
    inviter, _ = db.get_or_create_user("1")
    a, _ = db.get_or_create_user("2", referred_by=inviter.referral_code, signup_source="referral")
    db.get_or_create_user("3", referred_by=inviter.referral_code, signup_source="referral")
    t1, _ = db.get_or_create_user("4", signup_source="tiktok")
    db.get_or_create_user("5", signup_source="tiktok")
    db.get_or_create_user("6", referred_by="NOPE99", signup_source="referral")
    db.upsert_user_cv(a.id, "cv.pdf", "text", _cv(), [0.1])
    db.upsert_user_cv(t1.id, "cv.pdf", "text", _cv(), [0.1])

    stats = db.get_referral_stats()
    by_source = {row["source"]: row for row in stats["signups_by_source"]}
    assert by_source["referral"] == {"source": "referral", "signups": 2, "with_cv": 1}
    assert by_source["tiktok"] == {"source": "tiktok", "signups": 2, "with_cv": 1}
    assert by_source["direct"]["signups"] == 2  # inviter + the bad-code signup
    assert stats["referred_signups"] == 2
    assert stats["top_referrers"] == [
        {"referral_code": inviter.referral_code, "signups": 2, "with_cv": 1}
    ]


def test_migration_adds_signup_source_to_old_users_table(tmp_path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL DEFAULT 'telegram',
            channel_user_id TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
            target_locations TEXT NOT NULL DEFAULT '[]', needs_visa INTEGER, min_salary_usd INTEGER,
            onboarding_step TEXT NOT NULL DEFAULT 'awaiting_cv', referral_code TEXT NOT NULL UNIQUE,
            referred_by TEXT, plan TEXT NOT NULL DEFAULT 'free',
            negative_keywords TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL,
            UNIQUE(channel, channel_user_id))"""
    )
    conn.execute(
        "INSERT INTO users (channel_user_id, referral_code, created_at) VALUES ('u1', 'OLD111', '2026-12-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    db = Database(path)
    db.get_or_create_user("u2", referred_by="OLD111", signup_source="referral")
    stats = db.get_referral_stats()
    assert {r["source"]: r["signups"] for r in stats["signups_by_source"]} == {"direct": 1, "referral": 1}


# ── Telegram handlers ────────────────────────────────────────────────────


class _Message:
    def __init__(self) -> None:
        self.replies: list[tuple[str, dict]] = []
        self.chat_id = 777

    async def reply_html(self, text, **kw):
        self.replies.append((text, kw))


class _Bot:
    async def get_me(self):
        return SimpleNamespace(username="sharelokbot")


def _service(tmp_path) -> TelegramBotService:
    svc = TelegramBotService.__new__(TelegramBotService)  # skip network-bound Application build
    svc.db = Database(tmp_path / "bot.db")
    svc.ai = AIClient(Settings(gemini_api_key=""))
    svc.settings = Settings(gemini_api_key="")
    svc.app = SimpleNamespace(bot=_Bot())
    return svc


def _start(svc, tg_id: int, arg: str | None) -> None:
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=tg_id, first_name="Budi", language_code="id"),
        message=_Message(),
    )
    asyncio.run(svc.cmd_start(update, SimpleNamespace(args=[arg] if arg else [])))


@pytest.mark.parametrize("prefix", ["ref_", ""])
def test_start_with_referral_link_credits_the_inviter(tmp_path, prefix) -> None:
    svc = _service(tmp_path)
    inviter, _ = svc.db.get_or_create_user("100", name="Ana")
    _start(svc, 200, f"{prefix}{inviter.referral_code}")
    friend = svc.db.get_user_by_channel_id("telegram", "200")
    assert friend.referred_by == inviter.referral_code
    assert svc.db.count_referrals(inviter.referral_code) == 1


def test_start_with_source_link_records_source(tmp_path) -> None:
    svc = _service(tmp_path)
    _start(svc, 300, "src_tiktok")
    user = svc.db.get_user_by_channel_id("telegram", "300")
    assert user.referred_by is None
    assert svc.db.get_referral_stats()["signups_by_source"] == [
        {"source": "tiktok", "signups": 1, "with_cv": 0}
    ]


@pytest.mark.parametrize("lang", ["en", "id"])
def test_invite_sends_ref_link_and_share_button(tmp_path, lang) -> None:
    svc = _service(tmp_path)
    inviter, _ = svc.db.get_or_create_user("777", name="Budi")
    svc.db.update_user(inviter.id, language=lang)
    svc.db.get_or_create_user("888", referred_by=inviter.referral_code, signup_source="referral")

    msg = _Message()
    update = SimpleNamespace(effective_user=SimpleNamespace(id=777, first_name="Budi"), message=msg)
    asyncio.run(svc.cmd_invite(update, SimpleNamespace(args=[])))

    text, kw = msg.replies[0]
    link = f"https://t.me/sharelokbot?start=ref_{inviter.referral_code}"
    assert link in text
    assert "<b>1</b>" in text
    assert "/ 2" not in text  # no unlock promise the bot doesn't keep
    [[button]] = kw["reply_markup"].inline_keyboard
    assert button.text == t(lang, "btn_share_friend")
    q = parse_qs(urlparse(button.url).query)
    assert q["url"] == [link]
    assert q["text"] == [t(lang, "invite_share_text")]


# ── Admin endpoint ───────────────────────────────────────────────────────


def test_referrals_endpoint(tmp_path) -> None:
    db = Database(tmp_path / "server.db")
    settings = Settings(gemini_api_key="", telegram_bot_token="", admin_api_token="tok")
    client = TestClient(create_app(db=db, ai=AIClient(settings), settings=settings))
    inviter, _ = db.get_or_create_user("1")
    db.get_or_create_user("2", referred_by=inviter.referral_code, signup_source="referral")
    db.get_or_create_user("3", signup_source="ig")

    assert client.get("/api/referrals").status_code == 401
    body = client.get("/api/referrals?top=5", headers={"Authorization": "Bearer tok"}).json()
    assert body["referred_signups"] == 1
    assert body["top_referrers"][0]["referral_code"] == inviter.referral_code
    assert {r["source"] for r in body["signups_by_source"]} == {"direct", "referral", "ig"}
