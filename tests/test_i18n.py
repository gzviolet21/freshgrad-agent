"""EN / Bahasa Indonesia language toggle: copy, DB migration, cards, matcher, bot handlers."""
from __future__ import annotations

import asyncio
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.ai.client import AIClient
from app.ai.matcher import _skill_and_role_overlap, rank_jobs_for_user, tailor_cv_and_dm
from app.channels.base import (
    format_cv_summary_html,
    format_deadline,
    format_match_card_html,
    format_reminder_html,
    format_tailoring_html,
)
from app.channels.telegram_bot import (
    TelegramBotService,
    _language_keyboard,
    _location_keyboard,
    _match_keyboard,
    _visa_keyboard,
)
from app.config import Settings
from app.db import Database
from app.i18n import STRINGS, greeting_for_hour, lang_of, normalize_lang, short_date, t
from app.models import Job, StructuredCV, TailoringResult, User, UserCV

NOW = datetime.now(timezone.utc)


# ── Fixtures ─────────────────────────────────────────────────────────────


def _user(language: str = "en", name: str = "Budi Santoso") -> User:
    return User(id=7, channel_user_id="777", name=name, language=language, created_at=NOW)


def _cv() -> UserCV:
    return UserCV(
        id=1,
        user_id=7,
        filename="budi.pdf",
        raw_text="Budi Santoso. Bachelor of Computer Science. Python, SQL, FastAPI.",
        structured=StructuredCV(
            full_name="Budi Santoso",
            degree="Bachelor of Computer Science",
            graduation_year=2026,
            skills=["Python", "SQL", "FastAPI", "Docker"],
            inferred_roles=["Software Engineer"],
        ),
        updated_at=NOW,
    )


def _job(**overrides) -> Job:
    data = dict(
        id=42,
        external_id="j-42",
        source="kalibrr",
        title="Junior Software Engineer",
        company="PT Maju Jaya",
        location="Jakarta Selatan",
        country="Indonesia",
        min_yoe=0,
        max_yoe=1,
        salary_text="Rp 7.000.000 – Rp 9.000.000/month",
        apply_url="https://www.kalibrr.com/c/maju/jobs/42/junior-swe",
        short_code="abc1234",
        description_text="Fresh graduate welcome. Python, SQL, FastAPI, Kafka.",
        skills_required=["Python", "SQL", "Kafka", "Kubernetes"],
    )
    data.update(overrides)
    return Job(**data)


class _RecordingAI:
    """Pretends to be a live Gemini client, records prompts, returns nothing (forces fallback)."""

    is_live = True

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate_json(self, prompt, schema_cls, **_kwargs):
        self.prompts.append(prompt)
        return None


class _CannedAI(_RecordingAI):
    def __init__(self, result) -> None:
        super().__init__()
        self.result = result

    def generate_json(self, prompt, schema_cls, **_kwargs):
        self.prompts.append(prompt)
        return self.result


@pytest.fixture
def offline_ai() -> AIClient:
    return AIClient(Settings(gemini_api_key=""))


# ── i18n core ────────────────────────────────────────────────────────────

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def test_both_languages_define_the_same_keys() -> None:
    assert set(STRINGS["en"]) == set(STRINGS["id"])


@pytest.mark.parametrize("key", sorted(STRINGS["en"]))
def test_placeholders_match_across_languages(key: str) -> None:
    assert set(_PLACEHOLDER.findall(STRINGS["en"][key])) == set(_PLACEHOLDER.findall(STRINGS["id"][key]))


@pytest.mark.parametrize("key", sorted(STRINGS["en"]))
def test_html_tags_balanced_in_both_languages(key: str) -> None:
    for lang in ("en", "id"):
        text = STRINGS[lang][key]
        for tag in ("b", "i", "code"):
            assert text.count(f"<{tag}>") == text.count(f"</{tag}>"), (lang, key, tag)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("id", "id"), ("ID", "id"), ("id-ID", "id"), (" Bahasa ", "id"), ("indonesia", "id"), ("in", "id"),
        ("en", "en"), ("en-US", "en"), ("", "en"), (None, "en"), ("ms", "en"), ("xx", "en"),
    ],
)
def test_normalize_lang(raw, expected) -> None:
    assert normalize_lang(raw) == expected


def test_t_formats_and_falls_back() -> None:
    assert t("id", "deadline_days", days=3, date="Jum 05 Des") == "Ditutup 3 hari lagi (Jum 05 Des)"
    assert t("fr", "btn_save") == "🔖 Save"  # unsupported → English
    assert t(None, "btn_save") == "🔖 Save"
    with pytest.raises(KeyError):
        t("en", "does_not_exist")


def test_lang_of_handles_objects_without_language() -> None:
    assert lang_of(_user("id")) == "id"
    assert lang_of(SimpleNamespace()) == "en"


def test_short_date_is_locale_independent() -> None:
    d = datetime(2026, 12, 4, tzinfo=timezone.utc)  # a Friday
    assert short_date(d, "en") == "Fri 04 Dec"
    assert short_date(d, "id") == "Jum 04 Des"
    assert short_date(datetime(2026, 5, 3), "id") == "Min 03 Mei"
    assert short_date(datetime(2026, 8, 17), "id") == "Sen 17 Agu"


@pytest.mark.parametrize(
    "hour,expected",
    [(6, "Selamat pagi"), (12, "Selamat siang"), (16, "Selamat sore"), (20, "Selamat malam"), (25, "Selamat pagi")],
)
def test_indonesian_greeting_buckets(hour: int, expected: str) -> None:
    assert greeting_for_hour(hour, "id") == expected


def test_english_greeting_unchanged() -> None:
    assert greeting_for_hour(8, "en") == "Morning"
    assert greeting_for_hour(13, "en") == "Afternoon"
    assert greeting_for_hour(21, "en") == "Evening"


# ── Model & DB ───────────────────────────────────────────────────────────


def test_user_language_defaults_to_en_and_is_validated() -> None:
    assert User(id=1, channel_user_id="1", created_at=NOW).language == "en"
    assert _user("id").language == "id"
    with pytest.raises(ValidationError):
        User(id=1, channel_user_id="1", created_at=NOW, language="fr")


def test_new_db_user_defaults_to_en_and_update_persists(tmp_path) -> None:
    db = Database(tmp_path / "lang.db")
    user, created = db.get_or_create_user("555", name="Siti")
    assert created and user.language == "en"

    updated = db.update_user(user.id, language="id")
    assert updated.language == "id"
    assert db.get_user(user.id).language == "id"
    assert db.list_ready_users() == []  # language change doesn't alter onboarding

    # Other updates leave the language alone
    db.update_user(user.id, onboarding_step="ready")
    assert db.get_user(user.id).language == "id"
    assert db.list_ready_users()[0].language == "id"

    assert db.update_user(user.id, language="en").language == "en"


def test_update_user_rejects_unsupported_language(tmp_path) -> None:
    db = Database(tmp_path / "lang.db")
    user, _ = db.get_or_create_user("556")
    with pytest.raises(ValueError):
        db.update_user(user.id, language="fr")
    assert db.get_user(user.id).language == "en"


_OLD_USERS_SCHEMA = """
CREATE TABLE users (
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
    created_at TEXT NOT NULL,
    UNIQUE(channel, channel_user_id)
);
"""


def test_migration_adds_language_column_to_old_db_idempotently(tmp_path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(_OLD_USERS_SCHEMA)
    conn.execute(
        "INSERT INTO users (channel_user_id, name, referral_code, onboarding_step, created_at) "
        "VALUES ('900', 'Old User', 'OLD123', 'ready', ?)",
        (NOW.isoformat(),),
    )
    conn.commit()
    conn.close()

    db = Database(path)
    user, created = db.get_or_create_user("900")
    assert not created
    assert user.name == "Old User" and user.onboarding_step == "ready"
    assert user.language == "en"

    db.update_user(user.id, language="id")
    # Re-opening must not fail (column already exists) nor reset the value.
    db2 = Database(path)
    assert db2.get_user(user.id).language == "id"
    Database(path)

    cols = [r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(users)").fetchall()]
    assert cols.count("language") == 1


def test_garbage_language_value_in_db_reads_as_en(tmp_path) -> None:
    path = tmp_path / "garbage.db"
    db = Database(path)
    user, _ = db.get_or_create_user("901")
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE users SET language = 'klingon' WHERE id = ?", (user.id,))
    assert db.get_user(user.id).language == "en"


# ── Formatting ───────────────────────────────────────────────────────────


def test_format_deadline_en_and_id() -> None:
    assert format_deadline(None) == "Rolling applications"
    assert format_deadline(None, "id") == "Dibuka sampai posisi terisi"

    soon = NOW + timedelta(hours=3)
    assert format_deadline(soon, "id").startswith("Ditutup hari ini (")
    assert format_deadline(soon).startswith("Closes today (")

    tomorrow = NOW + timedelta(days=1, hours=2)
    assert format_deadline(tomorrow, "id").startswith("Ditutup besok (")

    later = NOW + timedelta(days=5, hours=2)
    out = format_deadline(later, "id")
    assert out.startswith("Ditutup 5 hari lagi (")
    assert short_date(later, "id") in out
    assert format_deadline(later).startswith("Closes in 5 days (")


def test_cv_summary_indonesian() -> None:
    html = format_cv_summary_html(_cv().structured, "id")
    assert "CV kamu sudah aku terima" in html
    assert "🎓 <b>Pendidikan:</b> Bachelor of Computer Science (Lulusan 2026)" in html
    assert "<b>Posisi yang Cocok:</b> Software Engineer" in html
    assert "<b>Skill Utama:</b> Python, SQL, FastAPI, Docker" in html
    assert html.rstrip().endswith("Sudah sesuai?")
    assert "Got your CV" not in html


def test_cv_summary_defaults_and_escaping() -> None:
    empty = StructuredCV(degree="S.Kom <Informatika>")
    html = format_cv_summary_html(empty, "id")
    assert "Fresh Graduate (Umum)" in html
    assert "Belum tercantum jelas" in html
    assert "S.Kom &lt;Informatika&gt;" in html
    # English default is untouched
    assert "Got your CV! Here's what I extracted:" in format_cv_summary_html(empty)


def test_match_card_indonesian() -> None:
    job = _job(deadline_at=NOW + timedelta(days=4, hours=1))
    card = format_match_card_html(
        _user("id"), job, 0.87, ["Cocok dengan skill Python kamu"], "https://bot.example.com"
    )
    assert re.match(r"Selamat (pagi|siang|sore|malam) Budi, ada 1 lowongan baru yang cocok", card)
    assert "(87% sesuai CV)" in card
    assert "✅ Terverifikasi 0–1 thn pengalaman" in card
    assert "Ditutup 4 hari lagi" in card
    assert "<b>✨ Kenapa cocok dengan CV kamu:</b>" in card
    assert job.apply_url in card
    for english in ("new match", "YOE verified", "Why it fits", "Closes in"):
        assert english not in card


def test_match_card_english_unchanged_and_name_fallback() -> None:
    card = format_match_card_html(_user("en"), _job(), 0.8, ["Matches your Python skills"], "https://bot.example.com")
    assert "1 new match 🎯 <b>(80% CV fit)</b>" in card
    assert "✅ 0–1 YOE verified" in card
    assert "Rolling applications" in card

    anon = format_match_card_html(_user("id", name=""), _job(), 0.8, [], "https://bot.example.com")
    assert " Kak, ada 1 lowongan" in anon


def test_tailoring_and_reminder_html_indonesian() -> None:
    result = TailoringResult(
        ats_keywords=["Kafka", "Kubernetes"],
        bullet_rewrites=["Tonjolkan <proyek> kamu"],
        recruiter_dm="Yth. Tim Rekrutmen PT Maju Jaya",
    )
    html = format_tailoring_html(_job(), result, "id")
    assert "⚡ <b>Paket Lamaran untuk Junior Software Engineer @ PT Maju Jaya</b>" in html
    assert "<b>1. Kata Kunci ATS Prioritas:</b>\n<code>Kafka, Kubernetes</code>" in html
    assert "<b>2. Saran Poin CV:</b>\n• Tonjolkan &lt;proyek&gt; kamu" in html
    assert "<b>3. Pesan Siap Kirim ke HR/Recruiter:</b>" in html
    assert "Tailored Kit" in format_tailoring_html(_job(), result)

    reminder = format_reminder_html(_job(deadline_at=NOW + timedelta(hours=20)), "https://x.co/j/1", "id")
    assert reminder.startswith("⏰ <b>Pengingat Deadline!</b>")
    assert "Lowongan tersimpan kamu <b>Junior Software Engineer</b> @ PT Maju Jaya" in reminder
    assert "Ditutup hari ini" in reminder
    assert "Deadline Reminder" in format_reminder_html(_job(), "https://x.co", "en")


# ── Keyboards ────────────────────────────────────────────────────────────


def _labels(markup) -> list[str]:
    return [b.text for row in markup.inline_keyboard for b in row]


def _callbacks(markup) -> list[str]:
    return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]


def test_match_keyboard_labels_localized_callbacks_stable() -> None:
    url = "https://www.kalibrr.com/jobs/42"
    en, idk = _match_keyboard(42, url), _match_keyboard(42, url, "id")
    assert _labels(en) == ["🔗 Apply Now", "⚡ Tailor CV & DM", "🔖 Save", "➡️ Next Match", "👎 Not for me"]
    assert _labels(idk) == [
        "🔗 Lamar Sekarang", "⚡ Sesuaikan CV & Pesan", "🔖 Simpan", "➡️ Loker Berikutnya", "👎 Kurang cocok"
    ]
    assert _callbacks(en) == _callbacks(idk) == ["tailor:42", "save:42", "more:42", "skip:42"]
    assert idk.inline_keyboard[0][0].url == url
    # localhost apply links are still dropped
    assert "🔗 Lamar Sekarang" not in _labels(_match_keyboard(42, "http://localhost:8000/x", "id"))


def test_onboarding_keyboards_localized() -> None:
    assert "🇮🇩 Seluruh Indonesia" in _labels(_location_keyboard("id"))
    assert _callbacks(_location_keyboard("id")) == _callbacks(_location_keyboard("en"))
    assert _labels(_visa_keyboard("id")) == ["Ya, bisa kerja tanpa visa ✅", "Saya butuh sponsor visa 🌍"]


def test_language_keyboard_marks_current_choice() -> None:
    kb = _language_keyboard("id")
    assert _callbacks(kb) == ["lang:en", "lang:id"]
    assert _labels(kb) == ["🇬🇧 English", "🇮🇩 Bahasa Indonesia ✓"]
    assert _labels(_language_keyboard("en")) == ["🇬🇧 English ✓", "🇮🇩 Bahasa Indonesia"]


# ── Matcher ──────────────────────────────────────────────────────────────


def test_offline_fit_reasons_indonesian() -> None:
    _, reasons_id = _skill_and_role_overlap(_cv(), _job(), "id")
    assert reasons_id == ["Cocok dengan skill Python, SQL, FastAPI kamu", "Sejalan dengan jalur karier kamu (Software Engineer)"]
    _, reasons_en = _skill_and_role_overlap(_cv(), _job())
    assert reasons_en[0] == "Matches your Python, SQL, FastAPI skills"

    bare_cv = _cv().model_copy(update={"structured": StructuredCV()})
    _, r = _skill_and_role_overlap(bare_cv, _job(), "id")
    assert r == ["Full-time terverifikasi untuk fresh graduate (0–1 thn pengalaman)"]
    _, r = _skill_and_role_overlap(bare_cv, _job(min_yoe=1), "id")
    assert r == []  # no company blurb posing as a fit reason (Vi, 2026-12-12)


def test_rank_jobs_offline_uses_user_language(offline_ai) -> None:
    ranked_id = rank_jobs_for_user(_user("id"), _cv(), [_job()], offline_ai, top_k=1)
    ranked_en = rank_jobs_for_user(_user("en"), _cv(), [_job()], offline_ai, top_k=1)
    assert ranked_id[0][2][0].startswith("Cocok dengan skill")
    assert ranked_en[0][2][0].startswith("Matches your")
    assert ranked_id[0][1] == ranked_en[0][1]  # language never changes scoring


def test_rank_jobs_gemini_prompt_requests_indonesian() -> None:
    ai = _RecordingAI()
    ranked = rank_jobs_for_user(_user("id"), _cv(), [_job()], ai, top_k=1)
    assert "Bahasa Indonesia" in ai.prompts[0]
    assert ranked[0][2][0].startswith("Cocok dengan skill")  # fallback stays Indonesian

    ai_en = _RecordingAI()
    rank_jobs_for_user(_user("en"), _cv(), [_job()], ai_en, top_k=1)
    assert "Bahasa Indonesia" not in ai_en.prompts[0]


def test_tailor_offline_indonesian_is_polite_hr_outreach(offline_ai) -> None:
    res = tailor_cv_and_dm(_user("id"), _cv(), _job(), offline_ai)
    dm = res.recruiter_dm
    assert dm.startswith("Yth. Tim Rekrutmen PT Maju Jaya,")
    assert "Perkenalkan, saya Budi Santoso, lulusan Bachelor of Computer Science" in dm
    assert "Junior Software Engineer (Jakarta Selatan)" in dm
    assert "Bapak/Ibu" in dm
    assert "Terima kasih atas waktu dan perhatiannya" in dm
    assert dm.rstrip().endswith("Budi Santoso")
    # Formal register only: no casual pronouns towards HR
    assert not re.search(r"\b(kamu|gue|aku|lo)\b", dm, re.IGNORECASE)

    assert res.ats_keywords == ["Kafka", "Kubernetes"]  # keywords stay in JD language
    assert len(res.bullet_rewrites) == 3
    assert res.bullet_rewrites[0].startswith("Tonjolkan hasil terukur dari proyek Python / SQL")
    assert "(Kafka, Kubernetes)" in res.bullet_rewrites[1]
    assert "Jakarta Selatan" in res.bullet_rewrites[2]
    assert all("Highlight" not in b and "Mirror" not in b for b in res.bullet_rewrites)


def test_tailor_offline_indonesian_defaults_when_cv_sparse(offline_ai) -> None:
    sparse = _cv().model_copy(update={"structured": StructuredCV()})
    res = tailor_cv_and_dm(_user("id", name=""), sparse, _job(), offline_ai)
    assert "Perkenalkan, saya [Nama Kamu], seorang fresh graduate dengan pengalaman langsung di bidang ini" in res.recruiter_dm
    assert "proyek analisis / manajemen proyek" in res.bullet_rewrites[0]
    assert "latar belakang pendidikan" in res.bullet_rewrites[2]


def test_tailor_offline_english_unchanged(offline_ai) -> None:
    res = tailor_cv_and_dm(_user("en"), _cv(), _job(), offline_ai)
    assert res.recruiter_dm.startswith("Hi PT Maju Jaya Early Careers team, I'm Budi Santoso, a Bachelor of Computer Science")
    assert res.bullet_rewrites[0].startswith("Highlight measurable impact")


def test_tailor_gemini_prompt_requests_formal_indonesian_dm() -> None:
    ai = _RecordingAI()
    res = tailor_cv_and_dm(_user("id"), _cv(), _job(), ai)
    prompt = ai.prompts[0]
    assert "formal Bahasa Indonesia" in prompt
    assert "Bapak/Ibu" in prompt and "saya" in prompt
    assert "do not translate them" in prompt
    assert res.recruiter_dm.startswith("Yth. Tim Rekrutmen")  # offline ID fallback on Gemini failure

    ai_en = _RecordingAI()
    tailor_cv_and_dm(_user("en"), _cv(), _job(), ai_en)
    assert "Bahasa Indonesia" not in ai_en.prompts[0]


def test_tailor_returns_gemini_result_when_available() -> None:
    canned = TailoringResult(ats_keywords=["Kafka"], bullet_rewrites=["x"], recruiter_dm="Selamat pagi Bapak/Ibu")
    assert tailor_cv_and_dm(_user("id"), _cv(), _job(), _CannedAI(canned)) is canned


# ── Telegram handlers (/lang + toggle) ───────────────────────────────────


class _Message:
    def __init__(self) -> None:
        self.replies: list[tuple[str, dict]] = []
        self.chat_id = 777

    async def reply_html(self, text, **kw):
        self.replies.append((text, kw))

    async def reply_text(self, text, **kw):
        self.replies.append((text, kw))


class _Query:
    def __init__(self, data: str) -> None:
        self.data = data
        self.message = _Message()
        self.edits: list[tuple[str, dict]] = []

    async def answer(self):
        return None

    async def edit_message_text(self, text, **kw):
        self.edits.append((text, kw))


def _service(tmp_path) -> TelegramBotService:
    svc = TelegramBotService.__new__(TelegramBotService)  # skip network-bound Application build
    svc.db = Database(tmp_path / "bot.db")
    svc.ai = AIClient(Settings(gemini_api_key=""))
    svc.settings = Settings(gemini_api_key="")
    return svc


def _tg_user(language_code: str | None = None):
    return SimpleNamespace(id=777, first_name="Budi", language_code=language_code)


def test_lang_command_shows_toggle_in_current_language(tmp_path) -> None:
    svc = _service(tmp_path)
    msg = _Message()
    update = SimpleNamespace(effective_user=_tg_user(), message=msg)
    asyncio.run(svc.cmd_lang(update, SimpleNamespace(args=[])))
    text, kw = msg.replies[0]
    assert "Choose your language" in text
    assert _callbacks(kw["reply_markup"]) == ["lang:en", "lang:id"]


def test_lang_command_with_argument_switches_directly(tmp_path) -> None:
    svc = _service(tmp_path)
    msg = _Message()
    update = SimpleNamespace(effective_user=_tg_user(), message=msg)
    asyncio.run(svc.cmd_lang(update, SimpleNamespace(args=["ID"])))
    user, _ = svc.db.get_or_create_user("777")
    assert user.language == "id"
    assert "Bahasa Indonesia" in msg.replies[0][0]


def test_lang_callback_toggles_and_persists(tmp_path) -> None:
    svc = _service(tmp_path)
    query = _Query("lang:id")
    update = SimpleNamespace(effective_user=_tg_user(), callback_query=query)
    asyncio.run(svc.handle_callback(update, SimpleNamespace()))

    user, _ = svc.db.get_or_create_user("777")
    assert user.language == "id"
    text, kw = query.edits[0]
    assert text.startswith("✅ Bahasa diubah ke <b>Bahasa Indonesia</b>")
    assert _labels(kw["reply_markup"])[1].endswith("✓")

    back = _Query("lang:en")
    asyncio.run(svc.handle_callback(SimpleNamespace(effective_user=_tg_user(), callback_query=back), SimpleNamespace()))
    assert svc.db.get_or_create_user("777")[0].language == "en"
    assert "English" in back.edits[0][0]


def test_lang_callback_ignores_unknown_language(tmp_path) -> None:
    svc = _service(tmp_path)
    query = _Query("lang:fr")
    asyncio.run(svc.handle_callback(SimpleNamespace(effective_user=_tg_user(), callback_query=query), SimpleNamespace()))
    assert query.edits == []
    assert svc.db.get_or_create_user("777")[0].language == "en"


def test_start_defaults_language_from_telegram_only_for_new_users(tmp_path) -> None:
    svc = _service(tmp_path)
    msg = _Message()
    asyncio.run(svc.cmd_start(SimpleNamespace(effective_user=_tg_user("id"), message=msg), SimpleNamespace(args=[])))
    assert svc.db.get_or_create_user("777")[0].language == "id"
    assert msg.replies[0][0].startswith("Halo Budi! 👋")
    assert "Langkah 1 dari 3" in msg.replies[0][0]

    # User switches to English; a later /start from an 'id' phone must not override it.
    user = svc.db.get_or_create_user("777")[0]
    svc.db.update_user(user.id, language="en")
    msg2 = _Message()
    asyncio.run(svc.cmd_start(SimpleNamespace(effective_user=_tg_user("id"), message=msg2), SimpleNamespace(args=[])))
    assert svc.db.get_user(user.id).language == "en"
    assert msg2.replies[0][0].startswith("Hey Budi! 👋")


def test_save_callback_reply_in_indonesian(tmp_path) -> None:
    svc = _service(tmp_path)
    user, _ = svc.db.get_or_create_user("777", name="Budi")
    svc.db.update_user(user.id, language="id")
    job, _ = svc.db.upsert_job(_job(id=None))
    svc.db.create_match(user.id, job.id, 0.9, ["x"])

    query = _Query(f"save:{job.id}")
    asyncio.run(svc.handle_callback(SimpleNamespace(effective_user=_tg_user(), callback_query=query), SimpleNamespace()))
    assert "sudah disimpan" in query.message.replies[0][0]
    assert "Aku ingatkan 48 jam sebelum ditutup" in query.message.replies[0][0]
