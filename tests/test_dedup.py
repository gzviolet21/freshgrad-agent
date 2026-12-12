"""Cross-source dedup: fingerprinting, merging, batch dedup, DB upsert + migration."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app.ai.client import AIClient
from app.config import Settings
from app.db import Database
from app.ingestion.dedup import (
    apply_url_score,
    dedupe_jobs,
    fingerprint_key,
    job_fingerprint,
    merge_jobs,
    normalize_city,
    normalize_company,
    normalize_title,
)
from app.ingestion.pipeline import ingest_jobs
from app.models import Job

DEADLINE = datetime(2027, 1, 15, 16, 59, 59, tzinfo=timezone.utc)


def make_job(**overrides) -> Job:
    base = dict(
        external_id="1",
        source="kalibrr:id",
        title="Junior Data Analyst",
        company="PT Bank Central Asia Tbk",
        location="Jakarta Selatan, DKI Jakarta",
        country="Indonesia",
        apply_url="https://www.kalibrr.com/c/bca/jobs/1/junior-data-analyst",
        description_text="Analyze data with SQL and Python. Fresh graduates welcome.",
    )
    base.update(overrides)
    return Job(**base)


# ── Normalization ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("PT Bank Central Asia Tbk", "bank central asia"),
        ("Bank Central Asia", "bank central asia"),
        ("PT. Bank Central Asia, Tbk.", "bank central asia"),
        ("PT Telkom Indonesia (Persero) Tbk", "telkom"),
        ("Grab Pte. Ltd.", "grab"),
        ("Shopee Sdn Bhd", "shopee"),
        ("Procter & Gamble", "procter and gamble"),
        ("Société Générale", "societe generale"),
        ("Employer", ""),
        ("", ""),
    ],
)
def test_normalize_company(raw, expected):
    assert normalize_company(raw) == expected


def test_normalize_company_never_strips_to_empty():
    assert normalize_company("PT") == "pt"
    assert normalize_company("Indonesia") == "indonesia"


@pytest.mark.parametrize(
    "a,b",
    [
        ("Junior Data Analyst", "Jr. Data Analyst"),
        ("Junior Data Analyst", "Junior Data Analyst (Fresh Graduate)"),
        ("Junior Data Analyst", "Junior Data Analyst - Jakarta"),
        ("Junior Data Analyst", "Junior Data Analyst | WFO Jakarta Selatan"),
        ("Junior Data Analyst", "Fresh Graduate Junior Data Analyst"),
        ("Junior Data Analyst", "URGENT HIRING Junior Data Analyst [Full Time]"),
        ("Accounting Staff", "Accounting Staff (S1)"),
        ("Admin Staff", "Admin Staf"),
        ("Management Trainee Staff", "Management Trainee Staff (Jkt Area)"),
        ("27th Management Trainee", "【Indonesia】27th Management Trainee"),
    ],
)
def test_normalize_title_equivalents(a, b):
    assert normalize_title(a) == normalize_title(b)


@pytest.mark.parametrize(
    "a,b",
    [
        ("Management Trainee (Finance)", "Management Trainee (IT)"),
        ("Junior Data Analyst", "Senior Data Analyst"),
        ("Software Engineer - Backend", "Software Engineer - Frontend"),
        ("Graduate Engineer", "Engineer"),
    ],
)
def test_normalize_title_keeps_distinct_roles_apart(a, b):
    assert normalize_title(a) != normalize_title(b)


@pytest.mark.parametrize(
    "location,expected",
    [
        ("Jakarta Selatan, DKI Jakarta", "jakarta"),
        ("Jakarta Selatan, Indonesia", "jakarta"),
        ("South Jakarta, Jakarta, Indonesia", "jakarta"),
        ("Kota Jakarta Pusat", "jakarta"),
        ("Tangerang Selatan, Banten", "tangerang selatan"),
        ("BSD City, Serpong", "tangerang selatan"),
        ("South Tangerang", "tangerang selatan"),
        ("Tangerang, Banten", "tangerang"),
        ("Cikarang, Jawa Barat", "bekasi"),
        ("Singapore", "singapore"),
        ("Kuala Lumpur, Malaysia (Hybrid)", "kuala lumpur"),
        ("Pekanbaru, Riau", "pekanbaru"),
    ],
)
def test_normalize_city(location, expected):
    assert normalize_city(location, "Indonesia") == expected


def test_normalize_city_remote_and_fallbacks():
    assert normalize_city("Remote (APAC)", "", is_remote=True) == "remote"
    assert normalize_city("Anywhere", "", is_remote=True) == "remote"
    # A concrete city beats the remote flag (WFH listing vs on-site copy elsewhere).
    assert normalize_city("Jakarta, Indonesia", "Indonesia", is_remote=True) == "jakarta"
    assert normalize_city("", "Indonesia") == "indonesia"


# ── Fingerprint ──────────────────────────────────────────────────────────


def test_fingerprint_matches_across_sources():
    kalibrr = make_job()
    dealls = make_job(
        source="dealls:id", external_id="abc", company="Bank Central Asia",
        title="Jr Data Analyst", location="Jakarta Selatan, Indonesia",
        apply_url="https://dealls.com/loker/jr-data-analyst-bca",
    )
    jsearch = make_job(
        source="jsearch:id", external_id="xyz", company="PT. Bank Central Asia, Tbk.",
        title="Junior Data Analyst - Jakarta", location="Jakarta, Indonesia",
        apply_url="https://www.linkedin.com/jobs/view/123",
    )
    fps = {job_fingerprint(j) for j in (kalibrr, dealls, jsearch)}
    assert len(fps) == 1
    fp = fps.pop()
    assert len(fp) == 16 and int(fp, 16) >= 0


def test_fingerprint_differs_by_city_company_title():
    base = make_job()
    assert job_fingerprint(base) != job_fingerprint(make_job(location="Surabaya, Jawa Timur"))
    assert job_fingerprint(base) != job_fingerprint(make_job(company="Bank Mandiri"))
    assert job_fingerprint(base) != job_fingerprint(make_job(title="Junior Data Engineer"))


def test_fingerprint_empty_for_placeholder_company():
    job = make_job(company="Employer")
    assert fingerprint_key(job) is None
    assert job_fingerprint(job) == ""


# ── Apply-URL ranking ────────────────────────────────────────────────────


def test_apply_url_score_ranking():
    assert apply_url_score("https://careers.bca.co.id/job/123") == 3
    assert apply_url_score("https://boards.greenhouse.io/grab/jobs/1") == 3
    assert apply_url_score("https://www.kalibrr.com/c/bca/jobs/1/x") == 2
    assert apply_url_score("https://dealls.com/loker/x") == 2
    assert apply_url_score("https://id.jobstreet.com/job/1") == 2
    assert apply_url_score("https://www.linkedin.com/jobs/view/1") == 1
    assert apply_url_score("https://id.indeed.com/viewjob?jk=1") == 1
    assert apply_url_score("") == 0
    assert apply_url_score("not a url") == 0


# ── Merge ────────────────────────────────────────────────────────────────


def test_merge_prefers_richer_fields():
    primary = make_job(
        source="jsearch:id", external_id="xyz",
        apply_url="https://www.linkedin.com/jobs/view/123",
        description_text="Short.", salary_text="", skills_required=["SQL", "Excel"],
        embedding=[0.1, 0.2],
    )
    secondary = make_job(
        salary_text="IDR 6.000.000 - 9.000.000 / month",
        deadline_at=DEADLINE,
        recruiter_contact="hr@bca.co.id",
        description_text="A much longer, detailed description of the role " * 5,
        skills_required=["sql", "Python", "Tableau"],
        embedding=[0.9, 0.8],
        company_summary="Largest private bank in Indonesia.",
        fresh_grad_hint=True,
    )
    merged = merge_jobs(primary, secondary)

    # Identity from primary
    assert (merged.source, merged.external_id) == ("jsearch:id", "xyz")
    # Richer content from secondary
    assert merged.salary_text == "IDR 6.000.000 - 9.000.000 / month"
    assert merged.deadline_at == DEADLINE
    assert merged.recruiter_contact == "hr@bca.co.id"
    assert merged.description_text == secondary.description_text
    assert merged.embedding == [0.9, 0.8]  # follows the chosen description
    assert merged.company_summary == "Largest private bank in Indonesia."
    assert merged.fresh_grad_hint is True
    # Board URL beats aggregator
    assert merged.apply_url == secondary.apply_url
    # Case-insensitive, order-preserving union
    assert merged.skills_required == ["SQL", "Excel", "Python", "Tableau"]


def test_merge_keeps_primary_values_when_both_present():
    primary = make_job(salary_text="Rp 8 jt", deadline_at=DEADLINE, recruiter_contact="a@x.id")
    secondary = make_job(
        salary_text="Rp 5 jt", deadline_at=DEADLINE + timedelta(days=3), recruiter_contact="b@x.id",
        apply_url="https://dealls.com/loker/x",
    )
    merged = merge_jobs(primary, secondary)
    assert merged.salary_text == "Rp 8 jt"
    assert merged.deadline_at == DEADLINE
    assert merged.recruiter_contact == "a@x.id"
    # Equal URL score (both boards) → primary's URL kept
    assert merged.apply_url == primary.apply_url


def test_merge_prefers_direct_employer_url():
    board = make_job()
    direct = make_job(source="greenhouse:bca", apply_url="https://boards.greenhouse.io/bca/jobs/9")
    assert merge_jobs(board, direct).apply_url == direct.apply_url
    assert merge_jobs(direct, board).apply_url == direct.apply_url


# ── Batch dedup ──────────────────────────────────────────────────────────


def test_dedupe_jobs_collapses_cross_source_and_repeated_queries():
    kalibrr = make_job(deadline_at=DEADLINE)
    kalibrr_again = make_job()  # same posting from a second Kalibrr text= query
    dealls = make_job(
        source="dealls:id", external_id="d1", company="Bank Central Asia",
        location="Jakarta Selatan, Indonesia", apply_url="https://dealls.com/loker/x",
        salary_text="IDR 6.000.000 - 9.000.000 / month", skills_required=["Power BI"],
        description_text="Junior Data Analyst at Bank Central Asia.",
    )
    jsearch = make_job(
        source="jsearch:id", external_id="j1", title="Junior Data Analyst - Jakarta",
        location="Jakarta, Indonesia", apply_url="https://careers.bca.co.id/jobs/42",
        description_text="Full JD " * 50,
    )
    other = make_job(external_id="2", title="Management Trainee (Finance)")

    unique, dropped = dedupe_jobs([kalibrr, kalibrr_again, dealls, jsearch, other])

    assert dropped == 3
    assert len(unique) == 2
    merged = next(j for j in unique if j.title != other.title)
    # Direct employer URL copy becomes primary
    assert merged.source == "jsearch:id"
    assert merged.apply_url == "https://careers.bca.co.id/jobs/42"
    assert merged.deadline_at == DEADLINE
    assert merged.salary_text.startswith("IDR 6.000.000")
    assert merged.description_text == jsearch.description_text
    assert "Power BI" in merged.skills_required
    assert merged.fingerprint == job_fingerprint(kalibrr)


def test_dedupe_jobs_keeps_unfingerprintable_and_seed_jobs():
    a = make_job(company="Employer", external_id="a")
    b = make_job(company="Employer", external_id="b")
    a_again = make_job(company="Employer", external_id="a")
    seed = make_job(source="curated_sea", external_id="s1")
    live = make_job()
    unique, dropped = dedupe_jobs([a, b, a_again, seed, live])
    # placeholder-company jobs only collapse on exact source+external_id
    assert dropped == 1
    assert len(unique) == 4
    assert any(j.source == "curated_sea" for j in unique)


# ── Database ─────────────────────────────────────────────────────────────


@pytest.fixture
def db(tmp_path) -> Database:
    return Database(tmp_path / "dedup.db")


def test_upsert_merges_cross_source_duplicate_into_existing_row(db):
    stored, is_new = db.upsert_job(make_job(deadline_at=DEADLINE, skills_required=["SQL"]))
    assert is_new and stored.fingerprint

    dup = make_job(
        source="dealls:id", external_id="d1", company="Bank Central Asia",
        location="Jakarta Selatan, Indonesia", apply_url="https://dealls.com/loker/x",
        salary_text="IDR 6.000.000 - 9.000.000 / month", skills_required=["Power BI"],
        description_text="short",
    )
    merged, is_new = db.upsert_job(dup)

    assert is_new is False
    assert merged.id == stored.id
    assert merged.short_code == stored.short_code  # sent links stay valid
    assert merged.source == "kalibrr:id"
    assert merged.salary_text.startswith("IDR 6.000.000")
    assert merged.deadline_at == DEADLINE
    assert merged.skills_required == ["SQL", "Power BI"]
    assert merged.description_text == stored.description_text  # longer kept
    assert db.get_stats()["jobs_active_fresh_grad"] == 1


def test_upsert_upgrades_aggregator_url_to_direct(db):
    stored, _ = db.upsert_job(
        make_job(source="jsearch:id", external_id="j1", apply_url="https://www.linkedin.com/jobs/view/1")
    )
    merged, _ = db.upsert_job(
        make_job(source="greenhouse:bca", external_id="g1", apply_url="https://boards.greenhouse.io/bca/jobs/1")
    )
    assert merged.id == stored.id
    assert merged.apply_url == "https://boards.greenhouse.io/bca/jobs/1"


def test_upsert_same_source_refresh_keeps_merged_extras(db):
    db.upsert_job(make_job())
    db.upsert_job(make_job(source="dealls:id", external_id="d1", salary_text="Rp 7 jt",
                           apply_url="https://dealls.com/loker/x"))
    # Kalibrr re-fetch without salary must not wipe the Dealls-contributed salary,
    # but its fresh deadline should land.
    refreshed, is_new = db.upsert_job(make_job(deadline_at=DEADLINE))
    assert is_new is False
    assert refreshed.salary_text == "Rp 7 jt"
    assert refreshed.deadline_at == DEADLINE


def test_upsert_does_not_merge_distinct_jobs_or_seed_rows(db):
    db.upsert_job(make_job())
    _, new_city = db.upsert_job(make_job(external_id="2", location="Bandung, Jawa Barat"))
    _, new_seed = db.upsert_job(make_job(source="curated_sea", external_id="s1"))
    _, new_placeholder_1 = db.upsert_job(make_job(external_id="p1", company="Employer"))
    _, new_placeholder_2 = db.upsert_job(make_job(external_id="p2", company="Employer"))
    assert new_city and new_seed and new_placeholder_1 and new_placeholder_2
    # Live copy of the seed posting must not be swallowed into the seed row.
    _, live_new = db.upsert_job(make_job(source="jsearch:id", external_id="j9",
                                         location="Bandung", apply_url="https://x.example/1"))
    assert live_new is False  # merges into the live Bandung row, not the seed
    assert db.delete_jobs_by_source("curated_sea") == 1
    assert db.find_job_by_fingerprint(job_fingerprint(make_job())) is not None


def test_ingest_jobs_dedupes_within_batch_and_against_db(tmp_path):
    db = Database(tmp_path / "ingest.db")
    ai = AIClient(Settings(gemini_api_key=""))

    batch1 = [make_job(), make_job(), make_job(source="dealls:id", external_id="d1",
                                               apply_url="https://dealls.com/loker/x")]
    s1 = ingest_jobs(db, ai, batch1)
    assert s1.deduped_in_batch == 2
    assert (s1.inserted, s1.updated) == (1, 0)

    s2 = ingest_jobs(db, ai, [make_job(source="jsearch:id", external_id="j1",
                                       apply_url="https://www.linkedin.com/jobs/view/1")])
    assert (s2.inserted, s2.updated) == (0, 1)
    assert db.get_stats()["jobs_active_fresh_grad"] == 1


# ── Migration of pre-fingerprint databases ───────────────────────────────

_LEGACY_JOBS_DDL = """
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL DEFAULT 'telegram',
    channel_user_id TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
    target_locations TEXT NOT NULL DEFAULT '[]', needs_visa INTEGER, min_salary_usd INTEGER,
    onboarding_step TEXT NOT NULL DEFAULT 'awaiting_cv', referral_code TEXT NOT NULL UNIQUE,
    referred_by TEXT, plan TEXT NOT NULL DEFAULT 'free',
    negative_keywords TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL,
    UNIQUE(channel, channel_user_id)
);
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, external_id TEXT NOT NULL, source TEXT NOT NULL,
    title TEXT NOT NULL, company TEXT NOT NULL, company_summary TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL, country TEXT NOT NULL DEFAULT '', is_remote INTEGER NOT NULL DEFAULT 0,
    min_yoe INTEGER NOT NULL DEFAULT 0, max_yoe INTEGER NOT NULL DEFAULT 2,
    is_fresh_grad INTEGER NOT NULL DEFAULT 1, visa_sponsored INTEGER NOT NULL DEFAULT 1,
    salary_text TEXT NOT NULL DEFAULT '', deadline_at TEXT,
    recruiter_contact TEXT NOT NULL DEFAULT '', apply_url TEXT NOT NULL,
    short_code TEXT NOT NULL UNIQUE, description_text TEXT NOT NULL DEFAULT '',
    skills_json TEXT NOT NULL DEFAULT '[]', embedding_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL, UNIQUE(source, external_id)
);
CREATE TABLE matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    score REAL NOT NULL, fit_reasons_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'sent', clicked_at TEXT, reminder_sent_at TEXT,
    created_at TEXT NOT NULL, UNIQUE(user_id, job_id)
);
CREATE TABLE click_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL, clicked_at TEXT NOT NULL
);
"""


def _legacy_job_row(ext, source, company, title, location, apply_url, **extra):
    row = dict(
        external_id=ext, source=source, title=title, company=company, location=location,
        country="Indonesia", apply_url=apply_url, short_code=f"sc{ext}",
        created_at="2026-12-01T00:00:00+00:00", salary_text="", description_text="",
        skills_json="[]", deadline_at=None,
    )
    row.update(extra)
    return row


def test_migration_adds_column_backfills_and_merges_legacy_duplicates(tmp_path):
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.executescript(_LEGACY_JOBS_DDL)
    rows = [
        _legacy_job_row("1", "jsearch:id", "PT Bank Central Asia Tbk", "Junior Data Analyst",
                        "Jakarta, Indonesia", "https://www.linkedin.com/jobs/view/1",
                        description_text="Long description " * 20),
        _legacy_job_row("2", "kalibrr:id", "Bank Central Asia", "Jr. Data Analyst (Fresh Graduate)",
                        "Jakarta Selatan, DKI Jakarta", "https://www.kalibrr.com/c/bca/jobs/2/x",
                        deadline_at=DEADLINE.isoformat(), skills_json='["SQL"]'),
        _legacy_job_row("3", "dealls:id", "Bank Central Asia", "Junior Data Analyst",
                        "Jakarta Selatan, Indonesia", "https://dealls.com/loker/x",
                        salary_text="Rp 7 jt", skills_json='["Python","sql"]'),
        _legacy_job_row("4", "kalibrr:id", "Tokopedia", "Software Engineer", "Jakarta",
                        "https://www.kalibrr.com/c/tokopedia/jobs/4/x"),
    ]
    for r in rows:
        cols = ", ".join(r)
        conn.execute(f"INSERT INTO jobs ({cols}) VALUES ({', '.join('?' for _ in r)})", list(r.values()))
    conn.execute("INSERT INTO users (channel_user_id, referral_code, created_at) VALUES ('u1','R1','2026-12-01T00:00:00+00:00')")
    conn.execute("INSERT INTO users (channel_user_id, referral_code, created_at) VALUES ('u2','R2','2026-12-01T00:00:00+00:00')")
    # u1 was sent job 1 and *saved* duplicate job 2; u2 only clicked duplicate job 3.
    conn.execute("INSERT INTO matches (user_id, job_id, score, status, created_at) VALUES (1,1,0.5,'sent','2026-12-01T00:00:00+00:00')")
    conn.execute("INSERT INTO matches (user_id, job_id, score, status, created_at) VALUES (1,2,0.7,'saved','2026-12-01T00:00:00+00:00')")
    conn.execute("INSERT INTO matches (user_id, job_id, score, status, created_at) VALUES (2,3,0.6,'sent','2026-12-01T00:00:00+00:00')")
    conn.execute("INSERT INTO click_events (job_id, user_id, clicked_at) VALUES (3, 2, '2026-12-01T00:00:00+00:00')")
    conn.commit()
    conn.close()

    db = Database(path)  # triggers migration

    with sqlite3.connect(path) as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(jobs)")}
        assert "fingerprint" in cols
        assert c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2
        assert c.execute("SELECT COUNT(*) FROM jobs WHERE fingerprint = ''").fetchone()[0] == 0
        assert c.execute("SELECT job_id FROM click_events").fetchone()[0] == 1
        indexes = {r[1] for r in c.execute("PRAGMA index_list(jobs)")}
        assert "idx_jobs_fingerprint" in indexes

    kept = db.get_job(1)
    assert kept is not None and kept.short_code == "sc1"
    assert kept.salary_text == "Rp 7 jt"
    assert kept.deadline_at == DEADLINE
    assert kept.apply_url == "https://www.kalibrr.com/c/bca/jobs/2/x"  # board > aggregator
    assert kept.description_text.startswith("Long description")
    assert kept.skills_required == ["SQL", "Python"]

    u1 = db.list_user_matches(1)
    assert len(u1) == 1 and u1[0][0].job_id == 1
    assert u1[0][0].status == "saved" and u1[0][0].score == pytest.approx(0.7)
    u2 = db.list_user_matches(2)
    assert len(u2) == 1 and u2[0][0].job_id == 1

    # Re-opening is a no-op (idempotent migration).
    Database(path)
    with sqlite3.connect(path) as c:
        assert c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2


def test_normalize_title_strips_indonesian_loker_prefixes():
    assert normalize_title("Lowongan Kerja Junior Subsea Engineer - For Fresh Graduate") == normalize_title(
        "Junior Subsea Engineer"
    )

