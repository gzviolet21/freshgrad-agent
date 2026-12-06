from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from app.db import Database
from app.main import _periodic_loop, seconds_until_due

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def test_never_run_waits_full_interval():
    assert seconds_until_due(None, 24, now=NOW) == 24 * 3600


def test_restart_resumes_remaining_time():
    last = NOW - timedelta(hours=20)
    assert seconds_until_due(last, 24, now=NOW) == 4 * 3600


def test_overdue_task_runs_after_startup_delay():
    last = NOW - timedelta(hours=30)
    assert seconds_until_due(last, 24, now=NOW) == 60


def test_naive_timestamp_treated_as_utc():
    last = (NOW - timedelta(hours=23)).replace(tzinfo=None)
    assert seconds_until_due(last, 24, now=NOW) == 3600


def test_task_run_round_trips_through_db(tmp_path):
    db = Database(tmp_path / "t.db")
    assert db.get_task_last_run("daily_match_digest") is None
    when = NOW - timedelta(hours=5)
    db.mark_task_run("daily_match_digest", when)
    assert db.get_task_last_run("daily_match_digest") == when
    db.mark_task_run("daily_match_digest", NOW)
    assert db.get_task_last_run("daily_match_digest") == NOW


def test_loop_records_first_boot_and_runs_overdue_task(tmp_path, monkeypatch):
    db = Database(tmp_path / "t.db")
    sleeps: list[float] = []
    calls: list[str] = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) > 1:
            raise asyncio.CancelledError

    async def task():
        calls.append("ran")

    monkeypatch.setattr("app.main.asyncio.sleep", fake_sleep)

    # First boot: nothing stored, so the clock starts now and no run happens yet.
    try:
        asyncio.run(_periodic_loop(db, 24, "digest", task))
    except asyncio.CancelledError:
        pass
    assert db.get_task_last_run("digest") is not None
    assert sleeps[0] == 24 * 3600

    # Restart long after the last run: overdue, so it runs after the short delay.
    db.mark_task_run("digest", datetime.now(timezone.utc) - timedelta(hours=30))
    sleeps.clear()
    calls.clear()
    try:
        asyncio.run(_periodic_loop(db, 24, "digest", task))
    except asyncio.CancelledError:
        pass
    assert sleeps[0] == 60
    assert calls == ["ran"]
