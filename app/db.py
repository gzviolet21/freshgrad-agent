from __future__ import annotations

import json
import math
import secrets
import sqlite3
import string
import threading
import time
from array import array
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional

from app.i18n import SUPPORTED_LANGS, normalize_lang
from app.ingestion.dedup import SEED_SOURCE, job_fingerprint, merge_jobs
from app.models import ChannelType, Job, Match, MatchStatus, StructuredCV, User, UserCV, sanitize_posted_at
from app.referral import REFERRAL_SOURCE

# When two duplicate rows both have a match for the same user, keep the most
# advanced status (e.g. a 'saved' copy beats a merely 'sent' one).
_MATCH_STATUS_RANK = {"sent": 0, "dismissed": 1, "saved": 2, "applied": 3, "interviewing": 4}

# Application stages a job only moves forward through when a card button is tapped.
_PROGRESS_STAGES = ("saved", "applied", "interviewing")


_ALPHABET = string.ascii_letters + string.digits


def _gen_code(length: int = 7) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _to_iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _from_iso(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    dt = datetime.fromisoformat(val)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


_MAX_EMBED_DIM = 768


def _pack_embedding(vec: list[float], max_dim: int = _MAX_EMBED_DIM) -> bytes:
    """Pack float vector into compact IEEE float32 bytes, MRL-truncating >768d vectors to 768d."""
    if not vec:
        return b""
    if max_dim > 0 and len(vec) > max_dim:
        vec = list(vec[:max_dim])
        norm = math.sqrt(sum(x * x for x in vec))
        if norm > 0.0:
            vec = [x / norm for x in vec]
    return array("f", vec).tobytes()


def _unpack_embedding(blob: Optional[bytes], json_text: Optional[str]) -> list[float]:
    if blob:
        arr = array("f")
        arr.frombytes(bytes(blob))
        return arr.tolist()
    return json.loads(json_text or "[]")


_USER_COLS = (
    "id", "channel", "channel_user_id", "name", "target_locations",
    "needs_visa", "min_salary_usd", "onboarding_step", "referral_code",
    "referred_by", "plan", "negative_keywords", "preferred_industries", "blocked_industries",
    "min_salary_idr", "salary_only", "language", "created_at",
)
_JOB_COLS = (
    "id", "external_id", "source", "title", "company", "company_summary",
    "location", "country", "is_remote", "work_mode", "industry",
    "min_yoe", "max_yoe", "is_fresh_grad", "visa_sponsored", "salary_text",
    "posted_at", "deadline_at", "recruiter_contact", "apply_url",
    "short_code", "description_text", "skills_json", "embedding_json", "embedding_blob",
    "created_at", "fingerprint", "source_url",
)
_MATCH_COLS = (
    "id", "user_id", "job_id", "score", "fit_reasons_json",
    "status", "dismiss_reason", "dismiss_note", "clicked_at", "reminder_sent_at", "created_at",
)


# Upper bound on the live pool the matcher scores per request. It used to be 600, which hid
# more than half of prod's ~1,400 live jobs (Dec 2026 audit); this is now only a safety cap
# for the e2-micro VM (scoring 1,400 jobs takes well under a second).
ACTIVE_POOL_LIMIT = 3000


class Database:
    """SQLite-backed repository designed for easy migration to PostgreSQL + pgvector."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._cache_lock = threading.Lock()
        self._active_jobs_cache: Optional[tuple[int, float, list[Job]]] = None
        self._init_schema()

    def _invalidate_jobs_cache(self) -> None:
        with self._cache_lock:
            self._active_jobs_cache = None

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=10000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA temp_store=MEMORY;")
        conn.execute("PRAGMA cache_size=-8000;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel TEXT NOT NULL DEFAULT 'telegram',
                    channel_user_id TEXT NOT NULL,
                    name TEXT NOT NULL DEFAULT '',
                    target_locations TEXT NOT NULL DEFAULT '[]',
                    needs_visa INTEGER,
                    min_salary_usd INTEGER,
                    onboarding_step TEXT NOT NULL DEFAULT 'awaiting_cv',
                    referral_code TEXT NOT NULL UNIQUE,
                    referred_by TEXT,
                    plan TEXT NOT NULL DEFAULT 'free',
                    negative_keywords TEXT NOT NULL DEFAULT '[]',
                    preferred_industries TEXT NOT NULL DEFAULT '[]',
                    blocked_industries TEXT NOT NULL DEFAULT '[]',
                    min_salary_idr INTEGER,
                    salary_only INTEGER NOT NULL DEFAULT 0,
                    language TEXT NOT NULL DEFAULT 'en',
                    signup_source TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(channel, channel_user_id)
                );

                CREATE TABLE IF NOT EXISTS user_cvs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
                    filename TEXT NOT NULL DEFAULT '',
                    raw_text TEXT NOT NULL,
                    structured_json TEXT NOT NULL,
                    embedding_json TEXT NOT NULL DEFAULT '[]',
                    embedding_blob BLOB,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    external_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    company_summary TEXT NOT NULL DEFAULT '',
                    location TEXT NOT NULL,
                    country TEXT NOT NULL DEFAULT '',
                    is_remote INTEGER NOT NULL DEFAULT 0,
                    work_mode TEXT NOT NULL DEFAULT '',
                    industry TEXT NOT NULL DEFAULT '',
                    min_yoe INTEGER NOT NULL DEFAULT 0,
                    max_yoe INTEGER NOT NULL DEFAULT 2,
                    is_fresh_grad INTEGER NOT NULL DEFAULT 1,
                    visa_sponsored INTEGER NOT NULL DEFAULT 1,
                    salary_text TEXT NOT NULL DEFAULT '',
                    deadline_at TEXT,
                    recruiter_contact TEXT NOT NULL DEFAULT '',
                    apply_url TEXT NOT NULL,
                    short_code TEXT NOT NULL UNIQUE,
                    description_text TEXT NOT NULL DEFAULT '',
                    skills_json TEXT NOT NULL DEFAULT '[]',
                    embedding_json TEXT NOT NULL DEFAULT '[]',
                    embedding_blob BLOB,
                    created_at TEXT NOT NULL,
                    fingerprint TEXT NOT NULL DEFAULT '',
                    source_url TEXT NOT NULL DEFAULT '',
                    apply_checked_at TEXT,
                    UNIQUE(source, external_id)
                );

                CREATE TABLE IF NOT EXISTS matches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    score REAL NOT NULL,
                    fit_reasons_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'sent',
                    dismiss_reason TEXT,
                    dismiss_note TEXT,
                    clicked_at TEXT,
                    reminder_sent_at TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(user_id, job_id)
                );

                CREATE TABLE IF NOT EXISTS click_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    clicked_at TEXT NOT NULL
                );

                -- Last time a quota-limited source was actually called, even when it
                -- returned no keepable jobs, so restarts never re-spend API quota.
                CREATE TABLE IF NOT EXISTS source_runs (
                    source_prefix TEXT PRIMARY KEY,
                    last_run_at TEXT NOT NULL
                );

                -- Last run of each periodic job (digest, reminders, ingestion), so a
                -- container restart or auto-deploy doesn't reset its schedule.
                CREATE TABLE IF NOT EXISTS scheduled_task_runs (
                    task_name TEXT PRIMARY KEY,
                    last_run_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS _cache_versions (
                    name TEXT PRIMARY KEY,
                    version INTEGER NOT NULL DEFAULT 0
                );
                INSERT OR IGNORE INTO _cache_versions (name, version) VALUES ('jobs', 0);
                CREATE TRIGGER IF NOT EXISTS trg_jobs_ins AFTER INSERT ON jobs BEGIN
                    UPDATE _cache_versions SET version = version + 1 WHERE name = 'jobs';
                END;
                CREATE TRIGGER IF NOT EXISTS trg_jobs_upd AFTER UPDATE ON jobs BEGIN
                    UPDATE _cache_versions SET version = version + 1 WHERE name = 'jobs';
                END;
                CREATE TRIGGER IF NOT EXISTS trg_jobs_del AFTER DELETE ON jobs BEGIN
                    UPDATE _cache_versions SET version = version + 1 WHERE name = 'jobs';
                END;

                CREATE INDEX IF NOT EXISTS idx_jobs_fresh_grad ON jobs(is_fresh_grad, max_yoe);
                CREATE INDEX IF NOT EXISTS idx_jobs_short_code ON jobs(short_code);
                CREATE INDEX IF NOT EXISTS idx_matches_user_status ON matches(user_id, status);
                CREATE INDEX IF NOT EXISTS idx_matches_user_id_desc ON matches(user_id, id DESC);
                CREATE INDEX IF NOT EXISTS idx_chat_messages_user_id ON chat_messages(user_id, id DESC);
                """
            )
        self._migrate()

    def _migrate(self) -> None:
        """Idempotent in-place upgrades for databases created by older versions."""
        with self._conn() as conn:
            user_columns = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
            if "language" not in user_columns:
                conn.execute("ALTER TABLE users ADD COLUMN language TEXT NOT NULL DEFAULT 'en'")
            if "preferred_industries" not in user_columns:
                conn.execute("ALTER TABLE users ADD COLUMN preferred_industries TEXT NOT NULL DEFAULT '[]'")
            if "blocked_industries" not in user_columns:
                conn.execute("ALTER TABLE users ADD COLUMN blocked_industries TEXT NOT NULL DEFAULT '[]'")
            if "min_salary_idr" not in user_columns:
                conn.execute("ALTER TABLE users ADD COLUMN min_salary_idr INTEGER")
            if "salary_only" not in user_columns:
                conn.execute("ALTER TABLE users ADD COLUMN salary_only INTEGER NOT NULL DEFAULT 0")
            if "signup_source" not in user_columns:
                conn.execute("ALTER TABLE users ADD COLUMN signup_source TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_users_referred_by ON users(referred_by)")

            columns = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
            added_fingerprint = "fingerprint" not in columns
            if added_fingerprint:
                conn.execute("ALTER TABLE jobs ADD COLUMN fingerprint TEXT NOT NULL DEFAULT ''")
            if "last_seen_at" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN last_seen_at TEXT")
                conn.execute("UPDATE jobs SET last_seen_at = created_at WHERE last_seen_at IS NULL")
            if "posted_at" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN posted_at TEXT")
            if "work_mode" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN work_mode TEXT NOT NULL DEFAULT ''")
            if "industry" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN industry TEXT NOT NULL DEFAULT ''")
            if "embedding_blob" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN embedding_blob BLOB")
            if "source_url" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN source_url TEXT NOT NULL DEFAULT ''")
            if "apply_checked_at" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN apply_checked_at TEXT")
            if "link_status" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN link_status TEXT NOT NULL DEFAULT ''")
            if "link_checked_at" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN link_checked_at TEXT")

            cv_columns = {r["name"] for r in conn.execute("PRAGMA table_info(user_cvs)").fetchall()}
            if "embedding_blob" not in cv_columns:
                conn.execute("ALTER TABLE user_cvs ADD COLUMN embedding_blob BLOB")

            match_columns = {r["name"] for r in conn.execute("PRAGMA table_info(matches)").fetchall()}
            if "dismiss_reason" not in match_columns:
                conn.execute("ALTER TABLE matches ADD COLUMN dismiss_reason TEXT")
            if "dismiss_note" not in match_columns:
                conn.execute("ALTER TABLE matches ADD COLUMN dismiss_note TEXT")

            # Migrate legacy JSON embeddings (including 3,072d -> 768d MRL truncation) to float32 BLOB.
            legacy_jobs = conn.execute(
                "SELECT id, embedding_json FROM jobs WHERE embedding_blob IS NULL AND embedding_json != '[]'"
            ).fetchall()
            if legacy_jobs:
                conn.executemany(
                    "UPDATE jobs SET embedding_blob = ?, embedding_json = '[]' WHERE id = ?",
                    [(_pack_embedding(json.loads(r["embedding_json"] or "[]")), r["id"]) for r in legacy_jobs],
                )
            legacy_cvs = conn.execute(
                "SELECT id, embedding_json FROM user_cvs WHERE embedding_blob IS NULL AND embedding_json != '[]'"
            ).fetchall()
            if legacy_cvs:
                conn.executemany(
                    "UPDATE user_cvs SET embedding_blob = ?, embedding_json = '[]' WHERE id = ?",
                    [(_pack_embedding(json.loads(r["embedding_json"] or "[]")), r["id"]) for r in legacy_cvs],
                )

            # Must run after the column exists (old DBs skip it in CREATE TABLE).
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_fingerprint ON jobs(fingerprint)")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_active ON jobs(is_fresh_grad, max_yoe, last_seen_at, created_at DESC)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_matches_user_id_desc ON matches(user_id, id DESC)")
        self.backfill_fingerprints()
        if added_fingerprint:
            self.merge_duplicate_jobs()

    def backfill_fingerprints(self) -> int:
        """Compute fingerprints for rows that don't have one yet. Returns rows updated."""
        updated = 0
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM jobs WHERE fingerprint = ''").fetchall()
            for row in rows:
                fp = job_fingerprint(self._row_to_job(row))
                if fp:
                    conn.execute("UPDATE jobs SET fingerprint = ? WHERE id = ?", (fp, row["id"]))
                    updated += 1
        if updated:
            self._invalidate_jobs_cache()
        return updated

    def merge_duplicate_jobs(self) -> int:
        """Collapse existing rows sharing a fingerprint into the oldest row.

        Content is merged (richest wins), matches/clicks are re-pointed at the kept
        row, and the duplicates are deleted. Returns the number of rows removed.
        """
        removed = 0
        with self._conn() as conn:
            dup_fps = [
                r["fingerprint"]
                for r in conn.execute(
                    """
                    SELECT fingerprint FROM jobs
                    WHERE fingerprint != '' AND source != ?
                    GROUP BY fingerprint HAVING COUNT(*) > 1
                    """,
                    (SEED_SOURCE,),
                ).fetchall()
            ]
            for fp in dup_fps:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE fingerprint = ? AND source != ? ORDER BY id",
                    (fp, SEED_SOURCE),
                ).fetchall()
                keeper = self._row_to_job(rows[0])
                for dup_row in rows[1:]:
                    keeper = merge_jobs(keeper, self._row_to_job(dup_row))
                    self._repoint_job_refs(conn, from_id=dup_row["id"], to_id=keeper.id)
                    conn.execute("DELETE FROM jobs WHERE id = ?", (dup_row["id"],))
                    removed += 1
                self._write_job_content(conn, keeper.id, keeper)
        if removed:
            self._invalidate_jobs_cache()
        return removed

    @staticmethod
    def _repoint_job_refs(conn: sqlite3.Connection, *, from_id: int, to_id: int) -> None:
        conn.execute("UPDATE click_events SET job_id = ? WHERE job_id = ?", (to_id, from_id))
        for m in conn.execute("SELECT * FROM matches WHERE job_id = ?", (from_id,)).fetchall():
            existing = conn.execute(
                "SELECT * FROM matches WHERE user_id = ? AND job_id = ?", (m["user_id"], to_id)
            ).fetchone()
            if existing is None:
                conn.execute("UPDATE matches SET job_id = ? WHERE id = ?", (to_id, m["id"]))
                continue
            better_status = max(
                (existing["status"], m["status"]), key=lambda s: _MATCH_STATUS_RANK.get(s, 0)
            )
            clicks = [c for c in (existing["clicked_at"], m["clicked_at"]) if c]
            conn.execute(
                """
                UPDATE matches SET status = ?, score = MAX(score, ?),
                    clicked_at = ?, reminder_sent_at = COALESCE(reminder_sent_at, ?)
                WHERE id = ?
                """,
                (better_status, m["score"], min(clicks) if clicks else None,
                 m["reminder_sent_at"], existing["id"]),
            )
            conn.execute("DELETE FROM matches WHERE id = ?", (m["id"],))

    # ── Users ────────────────────────────────────────────────────────────

    def _row_to_user(self, row: sqlite3.Row, prefix: str = "") -> User:
        keys = set(row.keys())
        return User(
            id=row[f"{prefix}id"],
            channel=row[f"{prefix}channel"],
            channel_user_id=row[f"{prefix}channel_user_id"],
            name=row[f"{prefix}name"],
            target_locations=json.loads(row[f"{prefix}target_locations"] or "[]"),
            needs_visa=None if row[f"{prefix}needs_visa"] is None else bool(row[f"{prefix}needs_visa"]),
            min_salary_usd=row[f"{prefix}min_salary_usd"],
            onboarding_step=row[f"{prefix}onboarding_step"],
            referral_code=row[f"{prefix}referral_code"],
            referred_by=row[f"{prefix}referred_by"],
            plan=row[f"{prefix}plan"],
            negative_keywords=json.loads(row[f"{prefix}negative_keywords"] or "[]"),
            preferred_industries=json.loads(row[f"{prefix}preferred_industries"] or "[]") if f"{prefix}preferred_industries" in keys else [],
            blocked_industries=json.loads(row[f"{prefix}blocked_industries"] or "[]") if f"{prefix}blocked_industries" in keys else [],
            min_salary_idr=row[f"{prefix}min_salary_idr"] if f"{prefix}min_salary_idr" in keys else None,
            salary_only=bool(row[f"{prefix}salary_only"]) if f"{prefix}salary_only" in keys else False,
            language=normalize_lang(row[f"{prefix}language"]),
            created_at=_from_iso(row[f"{prefix}created_at"]) or _utcnow(),
        )

    def get_or_create_user(
        self,
        channel_user_id: str,
        name: str = "",
        channel: ChannelType = "telegram",
        referred_by: Optional[str] = None,
        default_language: str = "en",
        signup_source: Optional[str] = None,
    ) -> tuple[User, bool]:
        """Fetch a user, or create one. `referred_by` / `signup_source` only apply on creation.

        A referral code that matches no user is dropped (it would count for nobody and
        would hide a typo'd or forged link in the stats).
        """
        init_lang = normalize_lang(default_language)
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE channel = ? AND channel_user_id = ?",
                (channel, str(channel_user_id)),
            ).fetchone()
            if row:
                if name and not row["name"]:
                    conn.execute("UPDATE users SET name = ? WHERE id = ?", (name, row["id"]))
                    row = conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
                return self._row_to_user(row), False

            now = _to_iso(_utcnow())
            ref_code = _gen_code(6).upper()
            if referred_by:
                known = conn.execute(
                    "SELECT 1 FROM users WHERE referral_code = ?", (referred_by,)
                ).fetchone()
                if not known:
                    referred_by = None
                    if signup_source == REFERRAL_SOURCE:
                        signup_source = None
            cur = conn.execute(
                """
                INSERT INTO users (channel, channel_user_id, name, referral_code, referred_by,
                                   language, signup_source, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (channel, str(channel_user_id), name, ref_code, referred_by, init_lang,
                 signup_source, now),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
            return self._row_to_user(row), True

    def get_user(self, user_id: int) -> Optional[User]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._row_to_user(row) if row else None

    def get_user_by_channel_id(self, channel: ChannelType, channel_user_id: str) -> Optional[User]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE channel = ? AND channel_user_id = ?",
                (channel, str(channel_user_id)),
            ).fetchone()
            return self._row_to_user(row) if row else None

    def list_ready_users(self, channel: Optional[ChannelType] = None) -> list[User]:
        """Users who should get digests and instant alerts.

        That is anyone who finished onboarding, plus anyone already set up (CV, location and
        visa answer stored, the same test as the "CV looks right" button) who went back to an
        earlier step: /settings, /cv and /start move ``onboarding_step`` off 'ready', and
        leaving them unfinished must not silently stop a user's alerts.
        """
        query = """
            SELECT * FROM users u
            WHERE (
                u.onboarding_step = 'ready'
                OR (
                    u.target_locations != '[]'
                    AND u.needs_visa IS NOT NULL
                    AND EXISTS (SELECT 1 FROM user_cvs c WHERE c.user_id = u.id)
                )
            )
        """
        params: tuple[str, ...] = ()
        if channel is not None:
            query += " AND u.channel = ?"
            params = (channel,)
        with self._conn() as conn:
            return [self._row_to_user(r) for r in conn.execute(query, params).fetchall()]

    def update_user(
        self,
        user_id: int,
        *,
        name: Optional[str] = None,
        target_locations: Optional[list[str]] = None,
        needs_visa: Optional[bool] = None,
        min_salary_usd: Optional[int] = None,
        onboarding_step: Optional[str] = None,
        negative_keywords: Optional[list[str]] = None,
        preferred_industries: Optional[list[str]] = None,
        blocked_industries: Optional[list[str]] = None,
        min_salary_idr: Optional[int] = None,
        salary_only: Optional[bool] = None,
        plan: Optional[str] = None,
        language: Optional[str] = None,
    ) -> User:
        updates: list[str] = []
        params: list[object] = []

        if language is not None:
            if language not in SUPPORTED_LANGS:
                raise ValueError(f"Unsupported language {language!r}; expected one of {SUPPORTED_LANGS}")
            updates.append("language = ?")
            params.append(language)

        if name is not None:
            updates.append("name = ?")
            params.append(name)
        if target_locations is not None:
            updates.append("target_locations = ?")
            params.append(json.dumps(target_locations))
        if needs_visa is not None:
            updates.append("needs_visa = ?")
            params.append(1 if needs_visa else 0)
        if min_salary_usd is not None:
            updates.append("min_salary_usd = ?")
            params.append(min_salary_usd)
        if onboarding_step is not None:
            updates.append("onboarding_step = ?")
            params.append(onboarding_step)
        if negative_keywords is not None:
            updates.append("negative_keywords = ?")
            params.append(json.dumps(negative_keywords))
        if preferred_industries is not None:
            updates.append("preferred_industries = ?")
            params.append(json.dumps(preferred_industries))
        if blocked_industries is not None:
            updates.append("blocked_industries = ?")
            params.append(json.dumps(blocked_industries))
        if min_salary_idr is not None:
            updates.append("min_salary_idr = ?")
            params.append(None if min_salary_idr <= 0 else int(min_salary_idr))
        if salary_only is not None:
            updates.append("salary_only = ?")
            params.append(1 if salary_only else 0)
        if plan is not None:
            updates.append("plan = ?")
            params.append(plan)

        if updates:
            params.append(user_id)
            with self._conn() as conn:
                conn.execute(
                    f"UPDATE users SET {', '.join(updates)} WHERE id = ?",
                    params,
                )

        user = self.get_user(user_id)
        if user is None:
            raise ValueError(f"User {user_id} not found")
        return user

    def count_referrals(self, referral_code: str) -> int:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM users WHERE referred_by = ?",
                (referral_code,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def get_referral_stats(self, top_n: int = 10) -> dict[str, object]:
        """Signups per source and the top referrers (by code only, no names or chat ids).

        `with_cv` counts signups that went on to upload a CV, the number that matters
        when comparing promo channels.
        """
        with self._conn() as conn:
            by_source = conn.execute(
                """
                SELECT COALESCE(u.signup_source, 'direct') AS source,
                       COUNT(*) AS signups,
                       SUM(CASE WHEN EXISTS (SELECT 1 FROM user_cvs c WHERE c.user_id = u.id)
                                THEN 1 ELSE 0 END) AS with_cv
                FROM users u
                GROUP BY COALESCE(u.signup_source, 'direct')
                ORDER BY signups DESC, source
                """
            ).fetchall()
            top = conn.execute(
                """
                SELECT u.referred_by AS code,
                       COUNT(*) AS signups,
                       SUM(CASE WHEN EXISTS (SELECT 1 FROM user_cvs c WHERE c.user_id = u.id)
                                THEN 1 ELSE 0 END) AS with_cv
                FROM users u
                WHERE u.referred_by IS NOT NULL
                GROUP BY u.referred_by
                ORDER BY signups DESC, code
                LIMIT ?
                """,
                (top_n,),
            ).fetchall()
            referred_total = conn.execute(
                "SELECT COUNT(*) FROM users WHERE referred_by IS NOT NULL"
            ).fetchone()[0]
        return {
            "signups_by_source": [
                {"source": r["source"], "signups": r["signups"], "with_cv": r["with_cv"] or 0}
                for r in by_source
            ],
            "referred_signups": int(referred_total),
            "top_referrers": [
                {"referral_code": r["code"], "signups": r["signups"], "with_cv": r["with_cv"] or 0}
                for r in top
            ],
        }

    # ── User CVs ─────────────────────────────────────────────────────────

    def _row_to_cv(self, row: sqlite3.Row) -> UserCV:
        keys = set(row.keys())
        blob = row["embedding_blob"] if "embedding_blob" in keys else None
        return UserCV(
            id=row["id"],
            user_id=row["user_id"],
            filename=row["filename"],
            raw_text=row["raw_text"],
            structured=StructuredCV.model_validate_json(row["structured_json"]),
            embedding=_unpack_embedding(blob, row["embedding_json"]),
            updated_at=_from_iso(row["updated_at"]) or _utcnow(),
        )

    def upsert_user_cv(
        self,
        user_id: int,
        filename: str,
        raw_text: str,
        structured: StructuredCV,
        embedding: list[float],
    ) -> UserCV:
        now = _to_iso(_utcnow())
        emb_blob = _pack_embedding(embedding)
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO user_cvs (user_id, filename, raw_text, structured_json, embedding_json, embedding_blob, updated_at)
                VALUES (?, ?, ?, ?, '[]', ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    filename = excluded.filename,
                    raw_text = excluded.raw_text,
                    structured_json = excluded.structured_json,
                    embedding_json = excluded.embedding_json,
                    embedding_blob = excluded.embedding_blob,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    filename,
                    raw_text,
                    structured.model_dump_json(),
                    emb_blob,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM user_cvs WHERE user_id = ?", (user_id,)
            ).fetchone()
            return self._row_to_cv(row)

    def get_user_cv(self, user_id: int) -> Optional[UserCV]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM user_cvs WHERE user_id = ?", (user_id,)
            ).fetchone()
            return self._row_to_cv(row) if row else None

    def list_active_target_roles(self, limit: int = 8) -> list[str]:
        """Aggregate the most-requested confirmed roles across active users for demand-driven ingestion."""
        counts: dict[str, tuple[int, str]] = {}
        with self._conn() as conn:
            rows = conn.execute("SELECT structured_json FROM user_cvs").fetchall()
        for row in rows:
            try:
                data = json.loads(row["structured_json"] or "{}")
            except ValueError:
                continue
            for role in data.get("inferred_roles") or []:
                cleaned = " ".join(str(role).split()).strip()
                if len(cleaned) < 3:
                    continue
                key = cleaned.lower()
                prev_cnt, display = counts.get(key, (0, cleaned))
                counts[key] = (prev_cnt + 1, display)
        ranked = sorted(counts.values(), key=lambda item: (-item[0], item[1].lower()))
        return [display for _, display in ranked[:limit]]

    # ── Jobs ─────────────────────────────────────────────────────────────

    def _row_to_job(self, row: sqlite3.Row, prefix: str = "") -> Job:
        keys = set(row.keys())
        return Job(
            id=row[f"{prefix}id"],
            external_id=row[f"{prefix}external_id"],
            source=row[f"{prefix}source"],
            title=row[f"{prefix}title"],
            company=row[f"{prefix}company"],
            company_summary=row[f"{prefix}company_summary"],
            location=row[f"{prefix}location"],
            country=row[f"{prefix}country"],
            is_remote=bool(row[f"{prefix}is_remote"]),
            work_mode=row[f"{prefix}work_mode"] if f"{prefix}work_mode" in keys else "",
            industry=row[f"{prefix}industry"] if f"{prefix}industry" in keys else "",
            min_yoe=row[f"{prefix}min_yoe"],
            max_yoe=row[f"{prefix}max_yoe"],
            is_fresh_grad=bool(row[f"{prefix}is_fresh_grad"]),
            visa_sponsored=bool(row[f"{prefix}visa_sponsored"]),
            salary_text=row[f"{prefix}salary_text"],
            # Repaired on read too, so rows stored before the fix never show a future date.
            posted_at=sanitize_posted_at(_from_iso(row[f"{prefix}posted_at"])) if f"{prefix}posted_at" in keys else None,
            deadline_at=_from_iso(row[f"{prefix}deadline_at"]),
            recruiter_contact=row[f"{prefix}recruiter_contact"],
            apply_url=row[f"{prefix}apply_url"],
            short_code=row[f"{prefix}short_code"],
            description_text=row[f"{prefix}description_text"],
            skills_required=json.loads(row[f"{prefix}skills_json"] or "[]"),
            embedding=_unpack_embedding(
                row[f"{prefix}embedding_blob"] if f"{prefix}embedding_blob" in keys else None,
                row[f"{prefix}embedding_json"],
            ),
            created_at=_from_iso(row[f"{prefix}created_at"]),
            fingerprint=row[f"{prefix}fingerprint"] or "",
            source_url=(row[f"{prefix}source_url"] or "") if f"{prefix}source_url" in keys else "",
            link_status=(row[f"{prefix}link_status"] or "") if f"{prefix}link_status" in keys else "",
        )

    @staticmethod
    def _write_job_content(conn: sqlite3.Connection, job_id: int, job: Job) -> None:
        """Overwrite a row's content columns (identity columns are left untouched)."""
        # A new apply link needs a new check; keep the verdict when the link is unchanged.
        conn.execute(
            "UPDATE jobs SET link_status = '', link_checked_at = NULL WHERE id = ? AND apply_url != ?",
            (job_id, job.apply_url),
        )
        conn.execute(
            """
            UPDATE jobs SET
                title = ?, company = ?, company_summary = ?, location = ?,
                country = ?, is_remote = ?, work_mode = ?, industry = ?,
                min_yoe = ?, max_yoe = ?,
                is_fresh_grad = ?, visa_sponsored = ?, salary_text = ?,
                posted_at = COALESCE(?, posted_at), deadline_at = ?,
                recruiter_contact = ?, apply_url = ?, source_url = ?,
                description_text = ?, skills_json = ?, embedding_json = '[]',
                embedding_blob = ?, fingerprint = ?
            WHERE id = ?
            """,
            (
                job.title,
                job.company,
                job.company_summary,
                job.location,
                job.country,
                1 if job.is_remote else 0,
                job.work_mode,
                job.industry,
                job.min_yoe,
                job.max_yoe,
                1 if job.is_fresh_grad else 0,
                1 if job.visa_sponsored else 0,
                job.salary_text,
                _to_iso(job.posted_at),
                _to_iso(job.deadline_at),
                job.recruiter_contact,
                job.apply_url,
                job.source_url,
                job.description_text,
                json.dumps(job.skills_required),
                _pack_embedding(job.embedding),
                job.fingerprint,
                job_id,
            ),
        )

    @staticmethod
    def _keep_resolved_apply_link(existing: sqlite3.Row, merged: Job) -> Job:
        """Re-ingesting a promoter post brings the post back as the apply link; once the
        backfill resolved the row to the employer's form or page, keep that link."""
        keys = existing.keys()
        if "apply_checked_at" not in keys or not existing["apply_checked_at"]:
            return merged
        old_apply = (existing["apply_url"] or "").strip()
        post = (existing["source_url"] or "").strip().rstrip("/") if "source_url" in keys else ""
        new_apply = (merged.apply_url or "").strip().rstrip("/")
        if post and new_apply == post and old_apply and old_apply.rstrip("/") != post:
            return merged.model_copy(update={"apply_url": old_apply})
        return merged

    def find_job_by_fingerprint(self, fingerprint: str) -> Optional[Job]:
        if not fingerprint:
            return None
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE fingerprint = ? AND source != ? ORDER BY id LIMIT 1",
                (fingerprint, SEED_SOURCE),
            ).fetchone()
            return self._row_to_job(row) if row else None

    def _upsert_job_on_conn(
        self,
        conn: sqlite3.Connection,
        job: Job,
        now: str,
        *,
        return_job: bool = True,
    ) -> tuple[Optional[Job], bool]:
        fp = job.fingerprint or job_fingerprint(job)
        job = job.model_copy(update={"fingerprint": fp})
        existing = conn.execute(
            "SELECT * FROM jobs WHERE source = ? AND external_id = ?",
            (job.source, job.external_id),
        ).fetchone()
        if existing:
            # Same posting re-fetched: fresh data wins, but keep extras that an
            # earlier cross-source merge contributed (salary, skills, ...).
            merged = merge_jobs(job, self._row_to_job(existing))
            merged = merged.model_copy(update={"fingerprint": fp})
        elif fp and job.source != SEED_SOURCE:
            existing = conn.execute(
                "SELECT * FROM jobs WHERE fingerprint = ? AND source != ? ORDER BY id LIMIT 1",
                (fp, SEED_SOURCE),
            ).fetchone()
            # Cross-source duplicate: the stored row stays primary (stable identity).
            merged = merge_jobs(self._row_to_job(existing), job) if existing else None

        if existing:
            merged = self._keep_resolved_apply_link(existing, merged)
            self._write_job_content(conn, existing["id"], merged)
            conn.execute("UPDATE jobs SET last_seen_at = ? WHERE id = ?", (now, existing["id"]))
            if not return_job:
                return None, False
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (existing["id"],)).fetchone()
            return self._row_to_job(row), False

        short_code = job.short_code or _gen_code(7)
        cur = conn.execute(
            """
            INSERT INTO jobs (
                external_id, source, title, company, company_summary,
                location, country, is_remote, work_mode, industry,
                min_yoe, max_yoe,
                is_fresh_grad, visa_sponsored, salary_text, posted_at, deadline_at,
                recruiter_contact, apply_url, short_code, description_text,
                skills_json, embedding_json, embedding_blob, created_at, fingerprint, last_seen_at,
                source_url
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?, ?, ?)
            """,
            (
                job.external_id,
                job.source,
                job.title,
                job.company,
                job.company_summary,
                job.location,
                job.country,
                1 if job.is_remote else 0,
                job.work_mode,
                job.industry,
                job.min_yoe,
                job.max_yoe,
                1 if job.is_fresh_grad else 0,
                1 if job.visa_sponsored else 0,
                job.salary_text,
                _to_iso(job.posted_at),
                _to_iso(job.deadline_at),
                job.recruiter_contact,
                job.apply_url,
                short_code,
                job.description_text,
                json.dumps(job.skills_required),
                _pack_embedding(job.embedding),
                now,
                fp,
                now,
                job.source_url,
            ),
        )
        if not return_job:
            return None, True
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (cur.lastrowid,)).fetchone()
        return self._row_to_job(row), True

    def upsert_job(self, job: Job) -> tuple[Job, bool]:
        """Insert or merge a job. Returns ``(stored_job, is_new)``.

        Lookup order: exact ``(source, external_id)`` first; otherwise, for live
        sources, an existing row with the same fingerprint (cross-source duplicate).
        Either way the stored row keeps its id/short_code (so sent links and
        matches stay valid) and absorbs the richer fields of both copies.
        """
        now = _to_iso(_utcnow())
        with self._conn() as conn:
            stored, is_new = self._upsert_job_on_conn(conn, job, now, return_job=True)
        self._invalidate_jobs_cache()
        assert stored is not None
        return stored, is_new

    def upsert_jobs_batch(self, jobs: list[Job]) -> tuple[int, int]:
        """Insert or merge all ``jobs`` in a single SQLite transaction. Returns ``(inserted, updated)``."""
        if not jobs:
            return 0, 0
        now = _to_iso(_utcnow())
        inserted = 0
        updated = 0
        with self._conn() as conn:
            for job in jobs:
                _, is_new = self._upsert_job_on_conn(conn, job, now, return_job=False)
                if is_new:
                    inserted += 1
                else:
                    updated += 1
        self._invalidate_jobs_cache()
        return inserted, updated

    def get_job(self, job_id: int) -> Optional[Job]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_job(row) if row else None

    def get_job_by_short_code(self, short_code: str) -> Optional[Job]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE short_code = ?", (short_code,)
            ).fetchone()
            return self._row_to_job(row) if row else None

    def list_unchecked_promoter_jobs(self, host_needles: tuple[str, ...], limit: int = 60) -> list[Job]:
        """Jobs whose apply link was never resolved against the live promoter page
        (``apply_checked_at`` NULL) and that open the promoter post or came from one
        (an email or a link picked from the post at ingest, which may be a plain company
        page rather than the job), newest first."""
        if not host_needles:
            return []
        likes = [f"%{h}%" for h in host_needles]
        on_post = " OR ".join("apply_url LIKE ?" for _ in likes)
        from_post = " OR ".join("source_url LIKE ?" for _ in likes)
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT * FROM jobs WHERE apply_checked_at IS NULL AND "
                f"(({on_post}) OR ({from_post})) "
                f"ORDER BY id DESC LIMIT ?",
                (*likes, *likes, int(limit)),
            ).fetchall()
        return [self._row_to_job(r) for r in rows]

    def list_promoter_jobs_checked_before(
        self, host_needles: tuple[str, ...], before_iso: str, limit: int = 600
    ) -> list[Job]:
        """Promoter-sourced jobs whose apply link was resolved before ``before_iso`` and is
        no longer the promoter post (a link picked under older rules), newest first."""
        if not host_needles:
            return []
        likes = [f"%{h}%" for h in host_needles]
        from_post = " OR ".join("source_url LIKE ?" for _ in likes)
        on_post = " AND ".join("apply_url NOT LIKE ?" for _ in likes)
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT * FROM jobs WHERE apply_checked_at IS NOT NULL AND apply_checked_at < ? "
                f"AND ({from_post}) AND {on_post} AND apply_url NOT LIKE 'mailto:%' "
                f"ORDER BY id DESC LIMIT ?",
                (before_iso, *likes, *likes, int(limit)),
            ).fetchall()
        return [self._row_to_job(r) for r in rows]

    def list_promoter_jobs_on_post_checked_before(
        self, host_needles: tuple[str, ...], before_iso: str, limit: int = 150
    ) -> list[Job]:
        """Promoter-sourced jobs checked before ``before_iso`` whose Lamar link is still the
        promoter post itself, newest first."""
        if not host_needles:
            return []
        likes = [f"%{h}%" for h in host_needles]
        on_post = " OR ".join("apply_url LIKE ?" for _ in likes)
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT * FROM jobs WHERE apply_checked_at IS NOT NULL AND apply_checked_at < ? "
                f"AND ({on_post}) ORDER BY id DESC LIMIT ?",
                (before_iso, *likes, int(limit)),
            ).fetchall()
        return [self._row_to_job(r) for r in rows]

    def set_job_apply_link(
        self,
        job_id: int,
        *,
        apply_url: str,
        source_url: str,
        recruiter_contact: Optional[str] = None,
        checked: bool = True,
    ) -> None:
        """Update only a job's apply link columns (identity, short_code and matches untouched).

        ``checked`` stamps ``apply_checked_at`` so the backfill never fetches the row again.
        """
        checked_at = _to_iso(_utcnow()) if checked else None
        with self._conn() as conn:
            conn.execute(
                "UPDATE jobs SET link_status = '', link_checked_at = NULL WHERE id = ? AND apply_url != ?",
                (job_id, apply_url),
            )
            conn.execute(
                "UPDATE jobs SET apply_url = ?, source_url = ?, "
                "recruiter_contact = COALESCE(?, recruiter_contact), "
                "apply_checked_at = COALESCE(?, apply_checked_at) WHERE id = ?",
                (apply_url, source_url, recruiter_contact, checked_at, job_id),
            )
        self._invalidate_jobs_cache()

    def set_link_status(self, job_id: int, status: str) -> None:
        """Store an apply-link check verdict ("ok" / "dead" / "unknown"). Dead jobs leave the pool."""
        with self._conn() as conn:
            conn.execute(
                "UPDATE jobs SET link_status = ?, link_checked_at = ? WHERE id = ?",
                (status, _to_iso(_utcnow()), job_id),
            )
        if status == "dead":
            self._invalidate_jobs_cache()

    def link_checked_at(self, job_ids: list[int]) -> dict[int, Optional[datetime]]:
        if not job_ids:
            return {}
        marks = ",".join("?" * len(job_ids))
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT id, link_checked_at FROM jobs WHERE id IN ({marks})", list(job_ids)
            ).fetchall()
        return {r["id"]: _from_iso(r["link_checked_at"]) for r in rows}

    def list_jobs_for_link_check(self, limit: int = 300, max_age_hours: int = 24) -> list[Job]:
        """Active jobs whose apply link was never checked or was checked over ``max_age_hours`` ago.

        Jobs already sent to someone come first (they are the ones people open), then the newest.
        """
        cutoff = _to_iso(_utcnow() - timedelta(hours=max_age_hours))
        active = self._get_active_fresh_grad_jobs()
        if not active:
            return []
        ids = [j.id for j in active if j.id is not None]
        checked = self.link_checked_at(ids)
        with self._conn() as conn:
            matched = {r[0] for r in conn.execute("SELECT DISTINCT job_id FROM matches").fetchall()}
        due = [
            j for j in active
            if j.id is not None and (checked.get(j.id) is None or _to_iso(checked[j.id]) < cutoff)
        ]
        due.sort(key=lambda j: 0 if j.id in matched else 1)  # stable: newest first within each group
        return due[:limit]

    def delete_jobs_by_source(self, source: str) -> int:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM jobs WHERE source = ?", (source,))
            deleted = int(cur.rowcount or 0)
        if deleted:
            self._invalidate_jobs_cache()
        return deleted

    def delete_unmatched_jobs_by_source_prefix(self, source_prefix: str) -> int:
        """Delete unmatched jobs whose source starts with ``source_prefix`` (preserves match history)."""
        with self._conn() as conn:
            cur = conn.execute(
                """
                DELETE FROM jobs
                WHERE source LIKE ?
                  AND id NOT IN (SELECT DISTINCT job_id FROM matches)
                """,
                (f"{source_prefix}%",),
            )
            deleted = int(cur.rowcount or 0)
        if deleted:
            self._invalidate_jobs_cache()
        return deleted

    def count_live_jobs(self) -> int:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE source != 'curated_sea' AND is_fresh_grad = 1 AND max_yoe <= 2"
            ).fetchone()
            return int(row[0]) if row else 0

    def get_last_source_seen_at(self, source_prefix: str) -> Optional[datetime]:
        """Most recent time a source prefix was seen: newest job row or recorded source run."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT MAX(COALESCE(last_seen_at, created_at)) FROM jobs WHERE source LIKE ?",
                (f"{source_prefix}%",),
            ).fetchone()
            run = conn.execute(
                "SELECT last_run_at FROM source_runs WHERE source_prefix = ?",
                (source_prefix,),
            ).fetchone()
        seen = [dt for dt in (_from_iso(row[0]) if row and row[0] else None,
                              _from_iso(run[0]) if run and run[0] else None) if dt is not None]
        return max(seen) if seen else None

    def mark_source_run(self, source_prefix: str, when: Optional[datetime] = None) -> None:
        """Record that a quota-limited source was called (cooldown anchor for restarts)."""
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO source_runs (source_prefix, last_run_at) VALUES (?, ?) "
                "ON CONFLICT(source_prefix) DO UPDATE SET last_run_at = excluded.last_run_at",
                (source_prefix, _to_iso(when or _utcnow())),
            )

    def get_task_last_run(self, task_name: str) -> Optional[datetime]:
        """When a periodic task last ran, or None if it never has."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT last_run_at FROM scheduled_task_runs WHERE task_name = ?",
                (task_name,),
            ).fetchone()
        return _from_iso(row[0]) if row and row[0] else None

    def mark_task_run(self, task_name: str, when: Optional[datetime] = None) -> None:
        """Record that a periodic task ran (schedule anchor that survives restarts)."""
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO scheduled_task_runs (task_name, last_run_at) VALUES (?, ?) "
                "ON CONFLICT(task_name) DO UPDATE SET last_run_at = excluded.last_run_at",
                (task_name, _to_iso(when or _utcnow())),
            )

    def get_cached_embeddings(
        self,
    ) -> tuple[dict[tuple[str, str], tuple[int, list[float]]], dict[str, tuple[int, list[float]]]]:
        """Return existing job embeddings keyed by (source, external_id) and fingerprint."""
        by_key: dict[tuple[str, str], tuple[int, list[float]]] = {}
        by_fp: dict[str, tuple[int, list[float]]] = {}
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT source, external_id, fingerprint, LENGTH(description_text) AS desc_len, "
                "embedding_json, embedding_blob "
                "FROM jobs WHERE embedding_blob IS NOT NULL OR embedding_json != '[]'"
            ).fetchall()
        for r in rows:
            emb = _unpack_embedding(r["embedding_blob"], r["embedding_json"])
            if not emb:
                continue
            entry = (int(r["desc_len"] or 0), emb)
            by_key[(r["source"], r["external_id"])] = entry
            if r["fingerprint"]:
                by_fp.setdefault(r["fingerprint"], entry)
        return by_key, by_fp

    def _filter_active_at(self, jobs: list[Job], now_dt: datetime) -> list[Job]:
        return [
            j
            for j in jobs
            if j.deadline_at is None
            or (j.deadline_at if j.deadline_at.tzinfo else j.deadline_at.replace(tzinfo=timezone.utc)) > now_dt
        ]

    def _get_active_fresh_grad_jobs(
        self,
        max_stale_days: int = 7,
        limit: int = ACTIVE_POOL_LIMIT,
        conn: Optional[sqlite3.Connection] = None,
    ) -> list[Job]:
        now_dt = _utcnow()
        use_cache = max_stale_days == 7 and limit == ACTIVE_POOL_LIMIT

        def _load(c: sqlite3.Connection) -> list[Job]:
            ver_row = c.execute("SELECT version FROM _cache_versions WHERE name = 'jobs'").fetchone() if use_cache else None
            ver = int(ver_row[0]) if ver_row else -1
            if use_cache:
                with self._cache_lock:
                    if self._active_jobs_cache is not None:
                        c_ver, ts, cached = self._active_jobs_cache
                        if c_ver == ver and time.monotonic() - ts < 300.0:
                            return self._filter_active_at(cached, now_dt)

            stale_cutoff = _to_iso(now_dt - timedelta(days=max_stale_days))
            rows = c.execute(
                """
                SELECT j.* FROM jobs j
                WHERE j.is_fresh_grad = 1
                  AND j.max_yoe <= 2
                  AND COALESCE(j.link_status, '') != 'dead'
                  AND (j.source = ? OR j.last_seen_at IS NULL OR j.last_seen_at >= ?)
                ORDER BY j.created_at DESC
                LIMIT ?
                """,
                (SEED_SOURCE, stale_cutoff, limit),
            ).fetchall()
            jobs = [self._row_to_job(r) for r in rows]
            if use_cache:
                with self._cache_lock:
                    self._active_jobs_cache = (ver, time.monotonic(), jobs)
            return self._filter_active_at(jobs, now_dt)

        if conn is not None:
            return _load(conn)
        with self._conn() as owned_conn:
            return _load(owned_conn)

    def count_active_fresh_grad_jobs(self, max_stale_days: int = 7) -> int:
        """Fast SQL count of active fresh-grad jobs without decoding any embeddings."""
        now_dt = _utcnow()
        now_iso = _to_iso(now_dt)
        stale_cutoff = _to_iso(now_dt - timedelta(days=max_stale_days))
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) FROM jobs
                WHERE is_fresh_grad = 1
                  AND max_yoe <= 2
                  AND (deadline_at IS NULL OR deadline_at > ?)
                  AND (source = ? OR last_seen_at IS NULL OR last_seen_at >= ?)
                """,
                (now_iso, SEED_SOURCE, stale_cutoff),
            ).fetchone()
        return int(row[0]) if row else 0

    def matched_job_ids(self, user_id: int) -> set[int]:
        with self._conn() as conn:
            return {r[0] for r in conn.execute("SELECT job_id FROM matches WHERE user_id = ?", (user_id,)).fetchall()}

    def list_unmatched_fresh_grad_jobs(self, user_id: int, max_stale_days: int = 7) -> list[Job]:
        with self._conn() as conn:
            active = self._get_active_fresh_grad_jobs(max_stale_days=max_stale_days, conn=conn)
            if not active:
                return []
            matched_ids = {
                r[0] for r in conn.execute("SELECT job_id FROM matches WHERE user_id = ?", (user_id,)).fetchall()
            }
        return [j for j in active if j.id not in matched_ids]

    # ── Matches & Clicks ─────────────────────────────────────────────────

    def _row_to_match(self, row: sqlite3.Row, prefix: str = "") -> Match:
        keys = set(row.keys())
        dr_key = f"{prefix}dismiss_reason"
        dn_key = f"{prefix}dismiss_note"
        return Match(
            id=row[f"{prefix}id"],
            user_id=row[f"{prefix}user_id"],
            job_id=row[f"{prefix}job_id"],
            score=row[f"{prefix}score"],
            fit_reasons=json.loads(row[f"{prefix}fit_reasons_json"] or "[]"),
            status=row[f"{prefix}status"],
            dismiss_reason=row[dr_key] if dr_key in keys else None,
            dismiss_note=row[dn_key] if dn_key in keys else None,
            clicked_at=_from_iso(row[f"{prefix}clicked_at"]),
            reminder_sent_at=_from_iso(row[f"{prefix}reminder_sent_at"]),
            created_at=_from_iso(row[f"{prefix}created_at"]) or _utcnow(),
        )

    def create_match(
        self,
        user_id: int,
        job_id: int,
        score: float,
        fit_reasons: list[str],
    ) -> Match:
        now = _to_iso(_utcnow())
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO matches (user_id, job_id, score, fit_reasons_json, status, created_at)
                VALUES (?, ?, ?, ?, 'sent', ?)
                ON CONFLICT(user_id, job_id) DO UPDATE SET
                    score = excluded.score,
                    fit_reasons_json = excluded.fit_reasons_json
                """,
                (user_id, job_id, score, json.dumps(fit_reasons), now),
            )
            row = conn.execute(
                "SELECT * FROM matches WHERE user_id = ? AND job_id = ?",
                (user_id, job_id),
            ).fetchone()
            return self._row_to_match(row)

    def update_match_status(
        self,
        user_id: int,
        job_id: int,
        status: MatchStatus,
        *,
        dismiss_reason: Optional[str] = None,
        dismiss_note: Optional[str] = None,
        keep_progress: bool = False,
    ) -> Optional[Match]:
        """Set a match's status and return the stored match (None when there is no such match).

        ``keep_progress`` is for Save / Applied buttons on job cards, which stay tappable long
        after the job moved on: a job already at a later stage keeps its status, so read the
        result's ``status``. Leave it off where the user picks the status itself (web Saved tab).
        """
        later: tuple[str, ...] = ()
        if keep_progress and status in _PROGRESS_STAGES:
            later = _PROGRESS_STAGES[_PROGRESS_STAGES.index(status) + 1:]
        clean_reason = (dismiss_reason or "").strip().lower()[:32] or None
        clean_note = " ".join((dismiss_note or "").split()).strip()[:200] or None
        with self._conn() as conn:
            if status != "dismissed":
                conn.execute(
                    "UPDATE matches SET status = ?, dismiss_reason = NULL, dismiss_note = NULL "
                    f"WHERE user_id = ? AND job_id = ? AND status NOT IN ({','.join('?' * len(later))})",
                    (status, user_id, job_id, *later),
                )
            elif clean_reason is not None or clean_note is not None:
                conn.execute(
                    "UPDATE matches SET status = ?, dismiss_reason = ?, dismiss_note = ? WHERE user_id = ? AND job_id = ?",
                    (status, clean_reason, clean_note, user_id, job_id),
                )
            else:
                conn.execute(
                    "UPDATE matches SET status = ? WHERE user_id = ? AND job_id = ?",
                    (status, user_id, job_id),
                )
            row = conn.execute(
                "SELECT * FROM matches WHERE user_id = ? AND job_id = ?",
                (user_id, job_id),
            ).fetchone()
            return self._row_to_match(row) if row else None

    def list_user_matches(
        self,
        user_id: int,
        statuses: Optional[list[MatchStatus]] = None,
        limit: int = 20,
    ) -> list[tuple[Match, Job]]:
        cols = ", ".join(
            [*(f"m.{c} AS m_{c}" for c in _MATCH_COLS), *(f"j.{c} AS j_{c}" for c in _JOB_COLS)]
        )
        with self._conn() as conn:
            if statuses:
                placeholders = ",".join("?" for _ in statuses)
                rows = conn.execute(
                    f"""
                    SELECT {cols}
                    FROM matches m
                    JOIN jobs j ON j.id = m.job_id
                    WHERE m.user_id = ? AND m.status IN ({placeholders})
                    ORDER BY m.created_at DESC, m.id DESC
                    LIMIT ?
                    """,
                    [user_id, *statuses, limit],
                ).fetchall()
            else:
                rows = conn.execute(
                    f"""
                    SELECT {cols}
                    FROM matches m
                    JOIN jobs j ON j.id = m.job_id
                    WHERE m.user_id = ?
                    ORDER BY m.created_at DESC, m.id DESC
                    LIMIT ?
                    """,
                    (user_id, limit),
                ).fetchall()
            return [(self._row_to_match(r, prefix="m_"), self._row_to_job(r, prefix="j_")) for r in rows]

    def record_click(self, short_code: str, user_id: Optional[int] = None) -> Optional[Job]:
        now = _to_iso(_utcnow())
        with self._conn() as conn:
            job_row = conn.execute(
                "SELECT * FROM jobs WHERE short_code = ?", (short_code,)
            ).fetchone()
            if not job_row:
                return None

            conn.execute(
                "INSERT INTO click_events (job_id, user_id, clicked_at) VALUES (?, ?, ?)",
                (job_row["id"], user_id, now),
            )
            if user_id is not None:
                conn.execute(
                    "UPDATE matches SET clicked_at = COALESCE(clicked_at, ?) WHERE user_id = ? AND job_id = ?",
                    (now, user_id, job_row["id"]),
                )
            return self._row_to_job(job_row)

    def append_chat_message(
        self,
        user_id: int,
        role: str,
        content: str,
        keep_last: int = 12,
    ) -> None:
        """Append a conversation turn for ``user_id`` and prune older turns beyond ``keep_last``."""
        now = _to_iso(_utcnow())
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO chat_messages (user_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (user_id, role, (content or "")[:1500], now),
            )
            if keep_last > 0:
                conn.execute(
                    """
                    DELETE FROM chat_messages
                    WHERE user_id = ?
                      AND id NOT IN (
                          SELECT id FROM chat_messages
                          WHERE user_id = ?
                          ORDER BY id DESC
                          LIMIT ?
                      )
                    """,
                    (user_id, user_id, keep_last),
                )

    def list_recent_chat_messages(self, user_id: int, limit: int = 8) -> list[dict[str, str]]:
        """Return the last ``limit`` conversation turns for ``user_id`` in chronological order."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT role, content FROM chat_messages
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, max(1, limit)),
            ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def get_last_shown_job(self, user_id: int) -> Optional[Job]:
        """Return the most recently shown/matched job for ``user_id``, or None."""
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT j.*
                FROM matches m
                JOIN jobs j ON j.id = m.job_id
                WHERE m.user_id = ?
                ORDER BY m.id DESC
                LIMIT 1
                """,
                (user_id,),
            ).fetchone()
        return self._row_to_job(row) if row else None

    def find_due_reminders(
        self,
        within_hours: int = 48,
        channel: Optional[ChannelType] = None,
    ) -> list[tuple[User, Match, Job]]:
        now = _utcnow()
        cutoff = now + timedelta(hours=within_hours)
        cols = ", ".join(
            [
                *(f"u.{c} AS u_{c}" for c in _USER_COLS),
                *(f"m.{c} AS m_{c}" for c in _MATCH_COLS),
                *(f"j.{c} AS j_{c}" for c in _JOB_COLS),
            ]
        )
        with self._conn() as conn:
            if channel is not None:
                rows = conn.execute(
                    f"""
                    SELECT {cols}
                    FROM matches m
                    JOIN jobs j ON j.id = m.job_id
                    JOIN users u ON u.id = m.user_id
                    WHERE m.status = 'saved'
                      AND m.reminder_sent_at IS NULL
                      AND j.deadline_at IS NOT NULL
                      AND j.deadline_at > ?
                      AND j.deadline_at <= ?
                      AND u.channel = ?
                    """,
                    (_to_iso(now), _to_iso(cutoff), channel),
                ).fetchall()
            else:
                rows = conn.execute(
                    f"""
                    SELECT {cols}
                    FROM matches m
                    JOIN jobs j ON j.id = m.job_id
                    JOIN users u ON u.id = m.user_id
                    WHERE m.status = 'saved'
                      AND m.reminder_sent_at IS NULL
                      AND j.deadline_at IS NOT NULL
                      AND j.deadline_at > ?
                      AND j.deadline_at <= ?
                    """,
                    (_to_iso(now), _to_iso(cutoff)),
                ).fetchall()
            return [
                (
                    self._row_to_user(r, prefix="u_"),
                    self._row_to_match(r, prefix="m_"),
                    self._row_to_job(r, prefix="j_"),
                )
                for r in rows
            ]

    def mark_reminder_sent(self, user_id: int, job_id: int) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE matches SET reminder_sent_at = ? WHERE user_id = ? AND job_id = ?",
                (_to_iso(_utcnow()), user_id, job_id),
            )

    def count_matches_sent_today(self, user_id: int) -> int:
        cutoff = _to_iso(_utcnow() - timedelta(hours=24))
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM matches WHERE user_id = ? AND created_at >= ?",
                (user_id, cutoff),
            ).fetchone()
            return int(row[0]) if row else 0

    def reset_user_feed(self, user_id: int) -> int:
        """Clear seen/dismissed matches and blocked keywords while preserving saved/applied jobs."""
        with self._conn() as conn:
            cur = conn.execute(
                "DELETE FROM matches WHERE user_id = ? AND status IN ('sent', 'dismissed')",
                (user_id,),
            )
            conn.execute(
                "UPDATE users SET negative_keywords = '[]' WHERE id = ?",
                (user_id,),
            )
            return int(cur.rowcount or 0)

    def prune_stale_jobs(self, max_stale_days: int = 14, expired_grace_days: int = 3) -> int:
        """Delete unmatched non-seed jobs not seen within ``max_stale_days`` or past deadline."""
        now_dt = _utcnow()
        cutoff = _to_iso(now_dt - timedelta(days=max_stale_days))
        expired_cutoff = _to_iso(now_dt - timedelta(days=expired_grace_days))
        with self._conn() as conn:
            cur = conn.execute(
                """
                DELETE FROM jobs
                WHERE source != ?
                  AND (
                    (last_seen_at IS NOT NULL AND last_seen_at < ?)
                    OR (deadline_at IS NOT NULL AND deadline_at != '' AND deadline_at < ?)
                  )
                  AND id NOT IN (SELECT DISTINCT job_id FROM matches)
                """,
                (SEED_SOURCE, cutoff, expired_cutoff),
            )
            pruned = int(cur.rowcount or 0)
        if pruned:
            self._invalidate_jobs_cache()
        return pruned

    def get_stats(self, max_stale_days: int = 7) -> dict[str, object]:
        now_dt = _utcnow()
        now_iso = _to_iso(now_dt)
        stale_cutoff = _to_iso(now_dt - timedelta(days=max_stale_days))
        with self._conn() as conn:
            users_total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            cvs_uploaded = conn.execute("SELECT COUNT(*) FROM user_cvs").fetchone()[0]
            jobs_active = conn.execute(
                """
                SELECT COUNT(*) FROM jobs
                WHERE is_fresh_grad = 1
                  AND max_yoe <= 2
                  AND (deadline_at IS NULL OR deadline_at > ?)
                  AND (source = ? OR last_seen_at IS NULL OR last_seen_at >= ?)
                """,
                (now_iso, SEED_SOURCE, stale_cutoff),
            ).fetchone()[0]
            matches_sent = conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
            matches_saved = conn.execute(
                "SELECT COUNT(*) FROM matches WHERE status IN ('saved', 'applied', 'interviewing')"
            ).fetchone()[0]
            clicks_total = conn.execute("SELECT COUNT(*) FROM click_events").fetchone()[0]

        ctr = round((clicks_total / matches_sent) * 100, 1) if matches_sent else 0.0
        cv_rate = round((cvs_uploaded / users_total) * 100, 1) if users_total else 0.0
        return {
            "users_total": users_total,
            "cvs_uploaded": cvs_uploaded,
            "cv_upload_rate_pct": cv_rate,
            "jobs_active_fresh_grad": jobs_active,
            "matches_sent": matches_sent,
            "matches_saved_or_applied": matches_saved,
            "clicks_total": clicks_total,
            "click_through_rate_pct": ctr,
        }

    def get_match_metrics(self, days: int = 30, max_stale_days: int = 7) -> dict[str, object]:
        """Match quality telemetry: save/apply vs dismiss rates per source family, blocked keywords, cooldowns."""
        from collections import Counter

        now_dt = _utcnow()
        now_iso = _to_iso(now_dt)
        stale_cutoff = _to_iso(now_dt - timedelta(days=max_stale_days))
        cutoff = _to_iso(now_dt - timedelta(days=max(1, days)))
        with self._conn() as conn:
            active_rows = conn.execute(
                """
                SELECT source, COUNT(*) AS cnt
                FROM jobs
                WHERE is_fresh_grad = 1
                  AND max_yoe <= 2
                  AND (deadline_at IS NULL OR deadline_at > ?)
                  AND (source = ? OR last_seen_at IS NULL OR last_seen_at >= ?)
                GROUP BY source
                """,
                (now_iso, SEED_SOURCE, stale_cutoff),
            ).fetchall()

            match_rows = conn.execute(
                """
                SELECT j.source, j.title, m.status, m.score, m.dismiss_reason, m.dismiss_note, m.created_at
                FROM matches m
                JOIN jobs j ON j.id = m.job_id
                WHERE m.created_at >= ?
                ORDER BY m.id DESC
                """,
                (cutoff,),
            ).fetchall()

            click_rows = conn.execute(
                """
                SELECT j.source, COUNT(*) AS cnt
                FROM click_events c
                JOIN jobs j ON j.id = c.job_id
                WHERE c.clicked_at >= ?
                GROUP BY j.source
                """,
                (cutoff,),
            ).fetchall()

            neg_rows = conn.execute(
                "SELECT negative_keywords FROM users WHERE negative_keywords IS NOT NULL AND negative_keywords != '[]'"
            ).fetchall()

            run_rows = conn.execute(
                "SELECT source_prefix, last_run_at FROM source_runs ORDER BY source_prefix"
            ).fetchall()

        def _family(src: str) -> str:
            return src.split(":", 1)[0] if ":" in src else src

        active_by_family: Counter[str] = Counter()
        for r in active_rows:
            active_by_family[_family(r["source"])] += int(r["cnt"])

        clicks_by_family: Counter[str] = Counter()
        overall_clicks = 0
        for r in click_rows:
            cnt = int(r["cnt"])
            clicks_by_family[_family(r["source"])] += cnt
            overall_clicks += cnt

        stats_by_family: dict[str, dict[str, float]] = {}
        overall_total = 0
        overall_pos = 0
        overall_dismissed = 0
        overall_pending = 0
        overall_score_sum = 0.0
        dismiss_reason_counts: Counter[str] = Counter()
        recent_custom_reasons: list[dict[str, str]] = []

        for r in match_rows:
            fam = _family(r["source"])
            bucket = stats_by_family.setdefault(
                fam, {"sent": 0, "pos": 0, "dismissed": 0, "score_sum": 0.0}
            )
            status = r["status"]
            score = float(r["score"] or 0.0)
            bucket["sent"] += 1
            bucket["score_sum"] += score
            overall_total += 1
            overall_score_sum += score

            if status in ("saved", "applied", "interviewing"):
                bucket["pos"] += 1
                overall_pos += 1
            elif status == "dismissed":
                bucket["dismissed"] += 1
                overall_dismissed += 1
                reason_val = (r["dismiss_reason"] or "").strip().lower()
                if reason_val:
                    dismiss_reason_counts[reason_val] += 1
                note_val = (r["dismiss_note"] or "").strip()
                if note_val and len(recent_custom_reasons) < 20:
                    recent_custom_reasons.append(
                        {
                            "note": note_val,
                            "job_title": str(r["title"] or ""),
                            "source_family": fam,
                            "created_at": str(r["created_at"] or ""),
                        }
                    )
            else:
                overall_pending += 1

        all_families = set(active_by_family.keys()) | set(stats_by_family.keys()) | set(clicks_by_family.keys())
        by_source_family: list[dict[str, object]] = []
        for fam in all_families:
            b = stats_by_family.get(fam, {"sent": 0, "pos": 0, "dismissed": 0, "score_sum": 0.0})
            sent = int(b["sent"])
            pos = int(b["pos"])
            dis = int(b["dismissed"])
            clicks = clicks_by_family.get(fam, 0)
            rated = pos + dis
            by_source_family.append(
                {
                    "source_family": fam,
                    "active_jobs": active_by_family.get(fam, 0),
                    "matches_sent": sent,
                    "clicks": clicks,
                    "ctr_pct": round((clicks / sent) * 100, 1) if sent else 0.0,
                    "saved_or_applied": pos,
                    "dismissed": dis,
                    "positive_rate_pct": round((pos / rated) * 100, 1) if rated else None,
                    "dismiss_rate_pct": round((dis / sent) * 100, 1) if sent else 0.0,
                    "avg_score": round(b["score_sum"] / sent, 3) if sent else None,
                }
            )
        by_source_family.sort(
            key=lambda x: (-int(x["matches_sent"]), -int(x["active_jobs"]), str(x["source_family"]))
        )

        kw_counts: Counter[str] = Counter()
        for r in neg_rows:
            try:
                kws = json.loads(r["negative_keywords"] or "[]")
            except Exception:
                kws = []
            if isinstance(kws, list):
                for kw in kws:
                    clean = str(kw).strip().lower()
                    if clean:
                        kw_counts[clean] += 1

        overall_rated = overall_pos + overall_dismissed
        return {
            "window_days": max(1, days),
            "overall": {
                "matches_total": overall_total,
                "clicks_total": overall_clicks,
                "ctr_pct": round((overall_clicks / overall_total) * 100, 1) if overall_total else 0.0,
                "saved_or_applied": overall_pos,
                "dismissed": overall_dismissed,
                "pending": overall_pending,
                "positive_rate_pct": round((overall_pos / overall_rated) * 100, 1) if overall_rated else None,
                "save_rate_pct": round((overall_pos / overall_total) * 100, 1) if overall_total else 0.0,
                "dismiss_rate_pct": round((overall_dismissed / overall_total) * 100, 1) if overall_total else 0.0,
                "avg_match_score": round(overall_score_sum / overall_total, 3) if overall_total else None,
            },
            "by_source_family": by_source_family,
            "top_blocked_keywords": [
                {"keyword": kw, "users": cnt} for kw, cnt in kw_counts.most_common(15)
            ],
            "dismiss_reasons": dict(dismiss_reason_counts.most_common()),
            "recent_custom_reasons": recent_custom_reasons,
            "quota_source_last_runs": {r["source_prefix"]: r["last_run_at"] for r in run_rows},
        }
