"""Digests and alerts keep reaching users who reopen a setup step and leave it unfinished."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from tests.test_onboarding_feedback import _ready_user_with_jobs, _service, _store_cv, _tg_user


class _Message:
    chat_id = 777

    async def reply_text(self, *args, **kwargs):
        return self

    async def reply_html(self, *args, **kwargs):
        return self


def _run(svc, command: str) -> None:
    update = SimpleNamespace(effective_user=_tg_user(), message=_Message())
    asyncio.run(getattr(svc, command)(update, SimpleNamespace(args=[])))


def _ready_ids(svc) -> list[int]:
    return [u.id for u in svc.db.list_ready_users(channel="telegram")]


@pytest.mark.parametrize("command", ["cmd_settings", "cmd_cv", "cmd_start"])
def test_unfinished_setup_command_keeps_digest(tmp_path, command):
    svc, bot, uid = _service(tmp_path)
    _ready_user_with_jobs(svc, uid)

    _run(svc, command)

    assert svc.db.get_user(uid).onboarding_step != "ready"
    assert _ready_ids(svc) == [uid]
    assert asyncio.run(svc.send_daily_digests()) == 1
    assert "Junior Software Engineer" in bot.sent[-1]["text"]


def test_users_who_never_finished_setup_get_no_alerts(tmp_path):
    svc, _, uid = _service(tmp_path)
    assert _ready_ids(svc) == []

    _store_cv(svc, uid, ["Software Engineer"])
    svc.db.update_user(uid, onboarding_step="awaiting_location")
    assert _ready_ids(svc) == []  # no location yet

    svc.db.update_user(uid, target_locations=["SEA"], onboarding_step="awaiting_visa")
    assert _ready_ids(svc) == []  # visa question still open


def test_location_without_cv_gets_no_alerts(tmp_path):
    svc, _, uid = _service(tmp_path)
    svc.db.update_user(uid, target_locations=["Jabodetabek"], needs_visa=False)
    assert _ready_ids(svc) == []


def test_channel_filter_still_applies(tmp_path):
    svc, _, uid = _service(tmp_path)
    _ready_user_with_jobs(svc, uid)
    _run(svc, "cmd_settings")
    assert svc.db.list_ready_users(channel="whatsapp") == []
    assert [u.id for u in svc.db.list_ready_users()] == [uid]
