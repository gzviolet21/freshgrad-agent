"""Daily call budgets that survive restarts and auto-deploys.

Counters live in the shared SQLite file (table ``ai_usage``), keyed by UTC day and
bucket, so a redeploy no longer resets "today's" count. ``consume()`` is a single
atomic UPDATE, so concurrent threads and channels (web, Telegram, WhatsApp) share
one cap without races.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_usage (
    day TEXT NOT NULL,
    bucket TEXT NOT NULL,
    calls INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, bucket)
)
"""


def utc_day(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")


class DailyBudget:
    """A persistent per-UTC-day counter with a hard limit (``limit <= 0`` disables it)."""

    def __init__(self, db_path: str | Path, bucket: str, limit: int) -> None:
        self.db_path = str(db_path)
        self.bucket = bucket
        self.limit = int(limit)
        self._warned_day = ""
        self._lock = threading.Lock()
        self._ready = False

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.execute("PRAGMA busy_timeout=10000;")
        if not self._ready:
            conn.execute(_SCHEMA)
            conn.commit()
            self._ready = True
        return conn

    def consume(self, now: Optional[datetime] = None) -> bool:
        """Count one call. Returns False (and counts nothing) once today's limit is reached."""
        if self.limit <= 0:
            return True
        day = utc_day(now)
        try:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        "INSERT OR IGNORE INTO ai_usage (day, bucket, calls) VALUES (?, ?, 0)",
                        (day, self.bucket),
                    )
                    cur = conn.execute(
                        "UPDATE ai_usage SET calls = calls + 1 WHERE day = ? AND bucket = ? AND calls < ?",
                        (day, self.bucket, self.limit),
                    )
                    allowed = cur.rowcount == 1
            finally:
                conn.close()
        except sqlite3.Error as exc:
            # Never take the product down because the counter is unavailable.
            logger.warning("Daily budget %s unavailable, allowing call: %s", self.bucket, exc)
            return True
        if not allowed:
            with self._lock:
                if self._warned_day != day:
                    self._warned_day = day
                    logger.warning(
                        "Daily budget '%s' reached (%d calls on %s UTC); refusing further calls today.",
                        self.bucket,
                        self.limit,
                        day,
                    )
        return allowed

    def used_today(self, now: Optional[datetime] = None) -> int:
        try:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT calls FROM ai_usage WHERE day = ? AND bucket = ?",
                    (utc_day(now), self.bucket),
                ).fetchone()
            finally:
                conn.close()
        except sqlite3.Error:
            return 0
        return int(row[0]) if row else 0
