from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

from telegram.request import HTTPXRequest

from app.ai.client import AIClient
from app.channels import telegram_bot
from app.channels.telegram_bot import TelegramBotService, _PollTrackingRequest
from app.config import Settings
from app.db import Database


def _service(tmp_path) -> TelegramBotService:
    cfg = Settings(gemini_api_key="", telegram_bot_token="123456:TEST-token")
    return TelegramBotService(db=Database(tmp_path / "p.db"), ai=AIClient(cfg), settings=cfg)


def test_poll_request_records_only_successful_polls(monkeypatch) -> None:
    codes = iter([502, 200])

    async def fake_do_request(self, *args, **kwargs):
        return next(codes), b"{}"

    monkeypatch.setattr(HTTPXRequest, "do_request", fake_do_request)
    req = _PollTrackingRequest()
    asyncio.run(req.do_request("https://api.telegram.org/botX/getUpdates", "POST"))
    assert req.last_ok_monotonic is None
    asyncio.run(req.do_request("https://api.telegram.org/botX/getUpdates", "POST"))
    assert req.last_ok_monotonic is not None


def test_bot_uses_tracking_request_for_get_updates(tmp_path) -> None:
    service = _service(tmp_path)
    assert service.app.bot._request[0] is service._poll_request


def test_poller_status_not_running_before_polling(tmp_path) -> None:
    status = _service(tmp_path).poller_status()
    assert status == {"running": False, "healthy": False, "last_poll_age_seconds": None}


def test_poller_status_flags_stale_long_poll(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    monkeypatch.setattr(service.app, "updater", SimpleNamespace(running=True))

    # Just started, no poll yet: still within the grace period.
    assert service.poller_status()["healthy"] is True

    service._poll_request.last_ok_monotonic = time.monotonic() - 5
    assert service.poller_status()["healthy"] is True

    service._poll_request.last_ok_monotonic = time.monotonic() - (telegram_bot.POLLER_STALE_AFTER_SECONDS + 30)
    status = service.poller_status()
    assert status["running"] is True
    assert status["healthy"] is False
    assert status["last_poll_age_seconds"] > telegram_bot.POLLER_STALE_AFTER_SECONDS

    # Grace period over and never polled successfully.
    service._poll_request.last_ok_monotonic = None
    service._started_monotonic = time.monotonic() - 10_000
    assert service.poller_status()["healthy"] is False
