"""Telegram bot stays in step with the CV renderers and the Web UI.

* The ⚡ tailoring card only shows bullets the CV can back up (same checks as the PDF/.docx).
* Tailored CV as PDF *or* editable .docx, blank ATS template via /template.
* Location buttons cover the same regions as the Web UI, all understood by the matcher.
* /help and the "/" command menu.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from app.ai.client import AIClient
from app.ai.matcher import _LOCATION_ALIASES
from app.channels.base import format_tailoring_html, vet_tailoring
from app.channels.core import _NO_VISA_LOCATIONS
from app.channels.telegram_bot import (
    BOT_COMMANDS,
    LOCATION_CHOICES,
    TelegramBotService,
    _location_keyboard,
    _tailor_keyboard,
)
from app.config import Settings
from app.db import Database
from app.i18n import STRINGS, t
from app.models import Job, StructuredCV, TailoringResult, User, UserCV

NOW = datetime.now(timezone.utc)
ROOT = Path(__file__).resolve().parents[1]

CV_BULLET = "Reconciled 300+ vendor invoices in SAP and flagged 12 duplicate payments"


def _user(lang: str = "en") -> User:
    return User(id=1, channel_user_id="777", name="Rina", language=lang, created_at=NOW)


def _cv() -> UserCV:
    return UserCV(
        id=1,
        user_id=1,
        filename="cv.pdf",
        raw_text=f"Rina Wijaya\nrina@example.com\nFinance Intern at PT Astra (Jun 2024 - Aug 2024): {CV_BULLET}",
        structured=StructuredCV(
            full_name="Rina Wijaya",
            degree="S1 Akuntansi",
            skills=["SAP", "Excel", "Reconciliation"],
            inferred_roles=["Accounting Staff"],
            projects_and_experience=[f"Finance Intern at PT Astra (Jun 2024 - Aug 2024): {CV_BULLET}"],
        ),
        embedding=[],
        updated_at=NOW,
    )


JOB = Job(
    id=5,
    external_id="acc-1",
    source="kalibrr",
    title="Accounting Staff",
    company="PT Unilever Indonesia Tbk",
    location="Jakarta",
    country="Indonesia",
    apply_url="https://example.com/acc",
    description_text="Month-end closing, PSAK, tax reporting (PPh 23), SAP, Excel.",
    skills_required=["SAP", "PSAK"],
)

INVENTED = "Prepared PPh 23 tax reports for 20 clients during month-end closing"
TAILORING = TailoringResult(
    ats_keywords=["SAP", "PSAK", "Month-end Closing"],
    bullet_rewrites=[INVENTED],
    recruiter_dm="Halo Tim Rekrutmen, saya Rina.",
)


# ── 1. Tailoring card: only CV-backed content ────────────────────────────


def test_vet_tailoring_drops_invented_bullets_and_flags_keyword_gaps() -> None:
    vetted = vet_tailoring(_user(), _cv(), JOB, TAILORING)
    assert vetted.vetted is True
    assert vetted.bullet_rewrites == []
    assert vetted.ats_keywords == ["SAP"]
    assert vetted.unbacked_keywords == ["PSAK", "Month-end Closing"]
    # The original (cached) result is not mutated.
    assert TAILORING.bullet_rewrites == [INVENTED] and TAILORING.vetted is False


def test_tailoring_card_shows_gaps_and_never_the_invented_bullet() -> None:
    html = format_tailoring_html(JOB, vet_tailoring(_user(), _cv(), JOB, TAILORING), "en")
    assert "PPh 23" not in html and "20 clients" not in html
    assert "<code>SAP</code>" in html
    assert "⚠️ <b>The job also asks for:</b> PSAK, Month-end Closing" in html
    assert t("en", "tailor_bullets_none") in html
    idn = format_tailoring_html(JOB, vet_tailoring(_user("id"), _cv(), JOB, TAILORING), "id")
    assert "Loker ini juga minta:" in idn


def test_vet_tailoring_keeps_a_faithful_rewrite() -> None:
    faithful = "Reconciled 300+ vendor invoices in SAP, flagging 12 duplicate payments"
    res = TAILORING.model_copy(update={"bullet_rewrites": [faithful, INVENTED]})
    vetted = vet_tailoring(_user(), _cv(), JOB, res)
    assert vetted.bullet_rewrites == [faithful]
    assert f"• {faithful}" in format_tailoring_html(JOB, vetted, "en")


def test_unvetted_card_is_unchanged_for_old_callers() -> None:
    html = format_tailoring_html(JOB, TAILORING, "en")
    assert INVENTED in html  # callers that skip vet_tailoring keep the old behaviour
    assert t("en", "tailor_bullets_none") not in html


# ── 2. PDF + .docx + blank template ──────────────────────────────────────


def test_tailor_keyboard_offers_pdf_and_word() -> None:
    for lang in ("en", "id"):
        kb = _tailor_keyboard(7, lang)
        assert [b.callback_data for row in kb.inline_keyboard for b in row] == ["cv_pdf:7", "cv_docx:7"]
    assert "Word" in t("en", "btn_cv_docx") and "Word" in t("id", "btn_cv_docx")


class _Msg:
    chat_id = 777

    def __init__(self) -> None:
        self.docs: list[dict] = []
        self.texts: list[str] = []

    async def reply_text(self, text, **kw):
        self.texts.append(text)
        return SimpleNamespace(delete=lambda: asyncio.sleep(0), edit_text=lambda *a, **k: asyncio.sleep(0))

    async def reply_html(self, text, **kw):
        self.texts.append(text)

    async def reply_document(self, **kw):
        self.docs.append(kw)


def _service(tmp_path, lang: str = "id"):
    cfg = Settings(gemini_api_key="", telegram_bot_token="")
    svc = TelegramBotService.__new__(TelegramBotService)
    svc.db = Database(tmp_path / "bot.db")
    svc.ai = AIClient(cfg)
    svc.settings = cfg
    user, _ = svc.db.get_or_create_user("777", name="Rina")
    user = svc.db.update_user(user.id, language=lang, onboarding_step="ready")
    return svc, user


def test_cv_docx_button_sends_editable_word_file(tmp_path) -> None:
    svc, user = _service(tmp_path)
    cv = _cv()
    svc.db.upsert_user_cv(user.id, cv.filename, cv.raw_text, cv.structured, [])
    job, _ = svc.db.upsert_job(JOB.model_copy(update={"id": None}))
    msg = _Msg()
    query = SimpleNamespace(data=f"cv_docx:{job.id}", message=msg, answer=lambda *a, **k: asyncio.sleep(0))
    update = SimpleNamespace(callback_query=query, effective_user=SimpleNamespace(id=777, first_name="Rina"))
    asyncio.run(svc.handle_callback(update, SimpleNamespace()))
    assert len(msg.docs) == 1
    assert msg.docs[0]["filename"].endswith(".docx")
    assert msg.docs[0]["document"].getvalue().startswith(b"PK")  # zip container
    assert "Word" in msg.docs[0]["caption"]


def test_template_command_sends_blank_docx_in_user_language(tmp_path) -> None:
    svc, _ = _service(tmp_path, lang="id")
    msg = _Msg()
    update = SimpleNamespace(effective_user=SimpleNamespace(id=777, first_name="Rina"), message=msg)
    asyncio.run(svc.cmd_template(update, SimpleNamespace(args=[])))
    assert len(msg.docs) == 1
    assert msg.docs[0]["filename"].endswith(".docx")
    assert msg.docs[0]["document"].getvalue().startswith(b"PK")
    assert msg.docs[0]["caption"] == t("id", "template_caption")


# ── 3. Locations: same regions as the Web UI ─────────────────────────────


def test_location_buttons_match_web_ui_regions_and_matcher() -> None:
    web_js = (ROOT / "app" / "web" / "app.js").read_text(encoding="utf-8")
    block = web_js[web_js.index("const LOCATIONS") : web_js.index("];", web_js.index("const LOCATIONS"))]
    web_keys = set(re.findall(r'key:\s*"([^"]+)"', block))
    bot_keys = {loc for _, value in LOCATION_CHOICES for loc in value.split(",")}
    assert web_keys <= bot_keys, web_keys - bot_keys
    for loc in bot_keys:
        assert loc.lower() in _LOCATION_ALIASES, loc
    for loc in web_keys - {"SEA"}:
        assert loc.lower() in _NO_VISA_LOCATIONS, loc


def test_location_keyboard_two_per_row_and_localized() -> None:
    for lang in ("en", "id"):
        kb = _location_keyboard(lang)
        assert all(len(row) <= 2 for row in kb.inline_keyboard)
        cbs = [b.callback_data for row in kb.inline_keyboard for b in row]
        assert "loc:Bandung/Jabar" in cbs and "loc:Surabaya/Jatim" in cbs
        assert all(len(c.encode()) <= 64 for c in cbs)  # Telegram callback_data limit
    assert "⛰️ Bandung / Jabar" in [b.text for row in _location_keyboard("id").inline_keyboard for b in row]


def test_regional_location_skips_visa_question(tmp_path) -> None:
    svc, user = _service(tmp_path, lang="en")
    msg = _Msg()
    query = SimpleNamespace(data="loc:Bandung/Jabar", message=msg, answer=lambda *a, **k: asyncio.sleep(0))
    update = SimpleNamespace(callback_query=query, effective_user=SimpleNamespace(id=777, first_name="Rina"))
    asyncio.run(svc.handle_callback(update, SimpleNamespace()))
    stored = svc.db.get_user(user.id)
    assert stored.target_locations == ["Bandung/Jabar"]
    assert stored.needs_visa is False and stored.onboarding_step == "awaiting_dealbreakers"


# ── 4. /help and the "/" menu ────────────────────────────────────────────


def test_every_menu_command_is_registered_and_described() -> None:
    src = (ROOT / "app" / "channels" / "telegram_bot.py").read_text(encoding="utf-8")
    for name in BOT_COMMANDS:
        assert re.search(rf'CommandHandler\((\[[^\]]*)?"{name}"', src), name
        for lang in ("en", "id"):
            desc = STRINGS[lang][f"cmd_{name}"]
            assert 3 <= len(desc) <= 256
            assert f"/{name}" in STRINGS[lang]["help_full"] or name == "help"


def test_set_bot_commands_publishes_en_and_id_menus() -> None:
    calls: list[tuple[list, dict]] = []

    async def _set(commands, **kw):
        calls.append((commands, kw))

    svc = TelegramBotService.__new__(TelegramBotService)
    svc.app = SimpleNamespace(bot=SimpleNamespace(set_my_commands=_set))
    asyncio.run(svc.set_bot_commands())
    assert [kw.get("language_code") for _, kw in calls] == [None, "id"]
    assert [c.command for c in calls[0][0]] == list(BOT_COMMANDS)
    assert calls[1][0][0].description == t("id", "cmd_match")


def test_help_command_replies_with_full_help(tmp_path) -> None:
    svc, _ = _service(tmp_path, lang="en")
    msg = _Msg()
    update = SimpleNamespace(effective_user=SimpleNamespace(id=777, first_name="Rina"), message=msg)
    asyncio.run(svc.cmd_help(update, SimpleNamespace(args=[])))
    assert msg.texts == [t("en", "help_full")]
    assert "/template" in msg.texts[0] and "Word" in msg.texts[0]
