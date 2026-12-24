from __future__ import annotations

import asyncio
import io
import logging
import time
from html import escape
from pathlib import Path

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ParseMode
from telegram.request import HTTPXRequest
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from app.ai.client import AIClient
from app.ai.cv_docx import build_blank_ats_template_docx, build_tailored_cv_docx
from app.ai.cv_pdf import build_tailored_cv_pdf
from app.ai.cv_parser import MAX_CV_BYTES, SUPPORTED_EXTS, CVValidationError, embed_cv, parse_cv_upload
from app.ai.matcher import (
    SALES_DEALBREAKER_KEYWORDS,
    merge_negative_keywords,
    negative_keyword_from_title,
    negative_keywords_from_title,
    rank_jobs_for_user,
    tailor_cv_and_dm,
    with_preview_locations,
)
from app.channels.base import (
    format_cv_summary_html,
    format_deadline,
    format_match_card_html,
    format_reminder_html,
    format_tailoring_html,
    resolve_apply_link,
    vet_tailoring,
)
from app.channels.core import _NO_VISA_LOCATIONS, ActionButton, AgentCore, BotReply
from app.ingestion.link_check import filter_dead_links
from app.channels.prep import psikotes_link
from app.config import Settings
from app.db import Database
from app.i18n import DEFAULT_LANG, SUPPORTED_LANGS, Lang, lang_of, normalize_lang, t
from app.models import StructuredCV, User
from app.referral import parse_start_payload, referral_link, telegram_share_url

logger = logging.getLogger(__name__)

# Display names stay in their own language so users can always find their way back.
LANGUAGE_LABELS: dict[str, str] = {"en": "🇬🇧 English", "id": "🇮🇩 Bahasa Indonesia"}

# Filename fallback for documents sent without a name (e.g. some phone share sheets).
_MIME_EXT: dict[str, str] = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "text/plain": ".txt",
}


def _reply_markup_from_buttons(buttons: list[list[ActionButton]]) -> InlineKeyboardMarkup | None:
    if not buttons:
        return None
    rows: list[list[InlineKeyboardButton]] = []
    for row in buttons:
        tg_row: list[InlineKeyboardButton] = []
        for btn in row:
            if btn.url:
                tg_row.append(InlineKeyboardButton(btn.label, url=btn.url))
            elif btn.callback_data:
                tg_row.append(InlineKeyboardButton(btn.label, callback_data=btn.callback_data))
        if tg_row:
            rows.append(tg_row)
    return InlineKeyboardMarkup(rows) if rows else None


def _match_keyboard(
    job_id: int,
    apply_url: str = "",
    lang: Lang = DEFAULT_LANG,
    *,
    prep: tuple[str, str] = ("", ""),
) -> InlineKeyboardMarkup:
    prep_url, prep_test = prep
    markup = _reply_markup_from_buttons(
        AgentCore.match_buttons(job_id, apply_url, lang, prep_url=prep_url, prep_test=prep_test)
    )
    assert markup is not None
    return markup


# (i18n button key, stored location) — same region keys as the Web UI's location picker,
# so the shared matcher's _LOCATION_ALIASES understands every choice.
LOCATION_CHOICES: list[tuple[str, str]] = [
    ("btn_loc_jabodetabek", "Jabodetabek"),
    ("btn_loc_bandung", "Bandung/Jabar"),
    ("btn_loc_solo_jogja", "Solo/Jogja"),
    ("btn_loc_semarang", "Semarang/Jateng"),
    ("btn_loc_surabaya", "Surabaya/Jatim"),
    ("btn_loc_bali", "Bali/Nusra"),
    ("btn_loc_sumatera", "Sumatera"),
    ("btn_loc_kalsul", "Kalimantan/Sulawesi"),
    ("btn_loc_indonesia", "Indonesia"),
    ("btn_loc_remote", "Jabodetabek,Remote"),
    ("btn_loc_sea", "SEA,Remote"),
]


def _location_keyboard(lang: Lang = DEFAULT_LANG) -> InlineKeyboardMarkup:
    buttons = [InlineKeyboardButton(t(lang, key), callback_data=f"loc:{value}") for key, value in LOCATION_CHOICES]
    # Two per row; the last (SEA) sits alone on its own row.
    return InlineKeyboardMarkup([buttons[i : i + 2] for i in range(0, len(buttons), 2)])


def _visa_keyboard(lang: Lang = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(t(lang, "btn_visa_no"), callback_data="visa:no")],
            [InlineKeyboardButton(t(lang, "btn_visa_yes"), callback_data="visa:yes")],
        ]
    )


MAX_ROLE_PILLS = 5

# Shown in Telegram's "/" menu, in this order; descriptions live in i18n as cmd_<name>.
BOT_COMMANDS: tuple[str, ...] = ("match", "saved", "cv", "template", "settings", "lang", "reset", "invite", "help")



def _role_options(cv: StructuredCV) -> list[str]:
    """Roles offered as toggle pills: the stored option list, else the parser's inferred roles."""
    return list((cv.role_options or cv.inferred_roles)[:MAX_ROLE_PILLS])


def _cv_confirm_keyboard(lang: Lang = DEFAULT_LANG, cv: StructuredCV | None = None) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if cv is not None:
        selected = {r.casefold() for r in cv.inferred_roles}
        for idx, role in enumerate(_role_options(cv)):
            mark = "✅" if role.casefold() in selected else "⬜"
            rows.append([InlineKeyboardButton(f"{mark} {role}", callback_data=f"role_toggle:{idx}")])
    rows.append(
        [
            InlineKeyboardButton(t(lang, "btn_cv_ok"), callback_data="cv_ok"),
            InlineKeyboardButton(t(lang, "btn_cv_edit"), callback_data="cv_edit_roles"),
        ]
    )
    return InlineKeyboardMarkup(rows)


def _cv_summary_text(cv: StructuredCV, lang: Lang = DEFAULT_LANG) -> str:
    text = format_cv_summary_html(cv, lang)
    return f"{text}\n{t(lang, 'cv_roles_hint')}" if _role_options(cv) else text


def _dealbreaker_keyboard(lang: Lang = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(t(lang, "btn_deal_nosales"), callback_data="deal:nosales")],
            [InlineKeyboardButton(t(lang, "btn_deal_skip"), callback_data="deal:skip")],
        ]
    )


def _skip_reason_keyboard(job_id: int, lang: Lang = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(t(lang, "btn_reason_domain"), callback_data=f"skip_reason:domain:{job_id}"),
                InlineKeyboardButton(t(lang, "btn_reason_senior"), callback_data=f"skip_reason:senior:{job_id}"),
            ],
            [
                InlineKeyboardButton(t(lang, "btn_reason_location"), callback_data=f"skip_reason:location:{job_id}"),
                InlineKeyboardButton(t(lang, "btn_reason_custom"), callback_data=f"skip_reason:custom:{job_id}"),
            ],
            [
                InlineKeyboardButton(t(lang, "btn_more"), callback_data=f"more:{job_id}"),
            ],
        ]
    )


def _language_keyboard(current: Lang = DEFAULT_LANG) -> InlineKeyboardMarkup:
    """One button per language; the active one is marked with ✓."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    f"{LANGUAGE_LABELS[code]}{' ✓' if code == current else ''}",
                    callback_data=f"lang:{code}",
                )
                for code in SUPPORTED_LANGS
            ]
        ]
    )


def _tailor_keyboard(job_id: int, lang: Lang = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(t(lang, "btn_cv_pdf"), callback_data=f"cv_pdf:{job_id}")],
            [InlineKeyboardButton(t(lang, "btn_cv_docx"), callback_data=f"cv_docx:{job_id}")],
        ]
    )


POLLER_STALE_AFTER_SECONDS = 180.0


class _PollTrackingRequest(HTTPXRequest):
    """getUpdates transport that remembers when a long-poll last came back OK.

    PTB uses this request object only for getUpdates, so a recent 200 means the
    poller is really talking to Telegram (not just that the updater task exists).
    """

    def __init__(self) -> None:
        super().__init__(connection_pool_size=1)
        self.last_ok_monotonic: float | None = None

    async def do_request(self, *args, **kwargs):  # type: ignore[override]
        code, payload = await super().do_request(*args, **kwargs)
        if code == 200:
            self.last_ok_monotonic = time.monotonic()
        return code, payload


class TelegramBotService:
    """Telegram-first channel adapter for the CV-aligned fresh-grad job agent."""

    def __init__(self, db: Database, ai: AIClient, settings: Settings) -> None:
        self.db = db
        self.ai = ai
        self.settings = settings
        self._poll_request = _PollTrackingRequest()
        self._started_monotonic = time.monotonic()
        self.app: Application = (
            Application.builder()
            .token(settings.telegram_bot_token)
            .get_updates_request(self._poll_request)
            .build()
        )
        self.core = AgentCore(db=db, ai=ai, settings=settings)
        self._matching_users: set[int] = set()
        self._tailoring_users: set[int] = set()
        self._pending_skip_note: dict[int, int] = {}
        self._register_handlers()

    def poller_status(self, stale_after: float = POLLER_STALE_AFTER_SECONDS) -> dict[str, object]:
        """Liveness of the Telegram long-poll loop, for /health."""
        now = time.monotonic()
        updater = getattr(self.app, "updater", None)
        running = bool(updater is not None and updater.running)
        last_ok = getattr(self._poll_request, "last_ok_monotonic", None)
        age = None if last_ok is None else round(now - last_ok, 1)
        if last_ok is None:
            # Just started: give the first long-poll time to come back.
            healthy = running and (now - self._started_monotonic) < stale_after
        else:
            healthy = running and age is not None and age <= stale_after
        return {"running": running, "healthy": healthy, "last_poll_age_seconds": age}

    def _get_core(self) -> AgentCore:
        core = getattr(self, "core", None)
        if core is None:
            core = AgentCore(db=self.db, ai=self.ai, settings=self.settings)
            self.core = core
        return core

    def _register_handlers(self) -> None:
        self.app.add_handler(CommandHandler("start", self.cmd_start))
        self.app.add_handler(CommandHandler("match", self.cmd_match))
        self.app.add_handler(CommandHandler("saved", self.cmd_saved))
        self.app.add_handler(CommandHandler("cv", self.cmd_cv))
        self.app.add_handler(CommandHandler("invite", self.cmd_invite))
        self.app.add_handler(CommandHandler("settings", self.cmd_settings))
        self.app.add_handler(CommandHandler("reset", self.cmd_reset))
        self.app.add_handler(CommandHandler(["lang", "language", "bahasa"], self.cmd_lang))
        self.app.add_handler(CommandHandler(["help", "bantuan"], self.cmd_help))
        self.app.add_handler(CommandHandler(["cancel", "batal"], self.cmd_cancel))
        self.app.add_handler(CommandHandler("template", self.cmd_template))
        self.app.add_handler(MessageHandler(filters.Document.ALL, self.handle_document))
        self.app.add_handler(MessageHandler(filters.PHOTO, self.handle_photo))
        self.app.add_handler(CallbackQueryHandler(self.handle_callback))
        self.app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_text))

    async def _send_top_matches(
        self,
        chat_id: int | str,
        user: User,
        count: int = 1,
        show_loading: bool = False,
        notify_if_empty: bool = True,
        intro_msg=None,
        intro_text: str = "",
    ) -> int:
        """Send up to ``count`` match cards. With ``intro_msg``, that message is edited to
        ``intro_text`` just before the first card (only when there is a card to show)."""
        matching_users: set[int] = getattr(self, "_matching_users", None)
        if matching_users is None:
            matching_users = set()
            self._matching_users = matching_users
        if user.id in matching_users:
            return 0
        matching_users.add(user.id)
        wait_msg = None
        try:
            lang = lang_of(user)
            cv = self.db.get_user_cv(user.id)
            if cv is None:
                await self.app.bot.send_message(chat_id=chat_id, text=t(lang, "need_cv_first"))
                return 0

            if show_loading:
                wait_msg = await self.app.bot.send_message(
                    chat_id=chat_id, text=t(lang, "searching_next_match")
                )

            candidates = self.db.list_unmatched_fresh_grad_jobs(user.id)
            # Before onboarding picks a location, match Indonesia-wide + remote.
            rank_user = with_preview_locations(user)
            ranked = await asyncio.to_thread(rank_jobs_for_user, rank_user, cv, candidates, self.ai, count + 3)
            ranked = await asyncio.to_thread(
                filter_dead_links, self.db, ranked, lambda r: r[0], enabled=self.settings.verify_apply_links
            )
            ranked = ranked[:count]
            if not ranked:
                if wait_msg is not None and hasattr(wait_msg, "edit_text"):
                    await wait_msg.edit_text(t(lang, "caught_up"))
                elif notify_if_empty:
                    await self.app.bot.send_message(chat_id=chat_id, text=t(lang, "caught_up"))
                return 0

            if intro_msg is not None and intro_text:
                await intro_msg.edit_text(intro_text, parse_mode=ParseMode.HTML)

            for idx, (job, score, reasons) in enumerate(ranked):
                assert job.id is not None
                self.db.create_match(user.id, job.id, score, reasons)
                apply_link = resolve_apply_link(
                    job, user.id, self.settings.public_base_url, track_clicks=self.settings.track_apply_links
                )
                card = format_match_card_html(
                    user,
                    job,
                    score,
                    reasons,
                    self.settings.public_base_url,
                    track_clicks=self.settings.track_apply_links,
                )
                kb = _match_keyboard(job.id, apply_link, lang, prep=psikotes_link(job, self.settings.aptly_base_url))
                if idx == 0 and wait_msg is not None and hasattr(wait_msg, "edit_text"):
                    await wait_msg.edit_text(
                        card,
                        parse_mode=ParseMode.HTML,
                        reply_markup=kb,
                        disable_web_page_preview=True,
                    )
                else:
                    await self.app.bot.send_message(
                        chat_id=chat_id,
                        text=card,
                        parse_mode=ParseMode.HTML,
                        reply_markup=kb,
                        disable_web_page_preview=True,
                    )
            return len(ranked)
        finally:
            self._matching_users.discard(user.id)

    def _user_from_update(self, update: Update) -> User:
        assert update.effective_user is not None
        user, _ = self.db.get_or_create_user(
            str(update.effective_user.id), update.effective_user.first_name or ""
        )
        return user

    # ── Commands ─────────────────────────────────────────────────────────

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        payload = parse_start_payload(context.args[0] if context.args else None)
        user, created = self.db.get_or_create_user(
            channel_user_id=str(update.effective_user.id),
            name=update.effective_user.first_name or "",
            referred_by=payload.referral_code,
            signup_source=payload.source,
        )
        # First contact: default to the Telegram app language (Indonesian phones send 'id').
        # Afterwards /lang is the only thing that changes it.
        language = normalize_lang(update.effective_user.language_code) if created else None
        user = self.db.update_user(user.id, onboarding_step="awaiting_cv", language=language)

        await update.message.reply_html(
            t(lang_of(user), "start_intro", name=escape(user.name or t(lang_of(user), "name_fallback")))
        )

    async def set_bot_commands(self) -> None:
        """Publish the "/" command menu (EN default + Indonesian for Indonesian Telegram apps)."""
        for lang, language_code in (("en", None), ("id", "id")):
            commands = [BotCommand(name, t(lang, f"cmd_{name}")) for name in BOT_COMMANDS]
            try:
                if language_code:
                    await self.app.bot.set_my_commands(commands, language_code=language_code)
                else:
                    await self.app.bot.set_my_commands(commands)
            except Exception as exc:  # cosmetic: never block startup on this
                logger.warning("Could not set Telegram command menu (%s): %s", lang, exc)

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user = self._user_from_update(update)
        await update.message.reply_html(t(lang_of(user), "help_full"))

    async def cmd_cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user = self._user_from_update(update)
        lang = lang_of(user)
        pending_notes: Optional[dict[int, int]] = getattr(self, "_pending_skip_note", None)
        if pending_notes and user.id in pending_notes:
            pending_notes.pop(user.id, None)
            await update.message.reply_html(t(lang, "skip_thanks"))
            chat_id = getattr(update.message, "chat_id", None) or update.effective_user.id
            await self._send_top_matches(chat_id, user, count=1)

    async def cmd_template(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Send the blank, fillable ATS CV template (.docx) in the user's language."""
        if not update.effective_user or not update.message:
            return
        user = self._user_from_update(update)
        lang = lang_of(user)
        filename, docx_bytes = await asyncio.to_thread(build_blank_ats_template_docx, lang)
        await update.message.reply_document(
            document=io.BytesIO(docx_bytes),
            filename=filename,
            caption=t(lang, "template_caption"),
            parse_mode=ParseMode.HTML,
        )

    async def cmd_reset(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user = self._user_from_update(update)
        cleared = self.db.reset_user_feed(user.id)
        await update.message.reply_html(t(lang_of(user), "reset_done", cleared=cleared))

    async def cmd_lang(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user = self._user_from_update(update)
        # Shortcut: `/lang id` or `/lang en` switches without the keyboard.
        if context.args:
            choice = normalize_lang(context.args[0])
            user = self.db.update_user(user.id, language=choice)
            await update.message.reply_html(t(choice, "lang_set"))
            return
        lang = lang_of(user)
        await update.message.reply_html(t(lang, "lang_prompt"), reply_markup=_language_keyboard(lang))

    async def cmd_cv(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user = self._user_from_update(update)
        self.db.update_user(user.id, onboarding_step="awaiting_cv")
        await update.message.reply_text(t(lang_of(user), "cv_prompt"))

    async def cmd_settings(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user = self._user_from_update(update)
        lang = lang_of(user)
        self.db.update_user(user.id, onboarding_step="awaiting_location")
        await update.message.reply_text(t(lang, "settings_prompt"), reply_markup=_location_keyboard(lang))

    async def cmd_match(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user = self._user_from_update(update)
        await self._send_top_matches(update.effective_chat.id, user, count=1, show_loading=True)

    async def cmd_saved(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user = self._user_from_update(update)
        lang = lang_of(user)
        saved = self.db.list_user_matches(user.id, statuses=["saved", "applied", "interviewing"], limit=10)
        if not saved:
            await update.message.reply_text(t(lang, "saved_empty"))
            return

        lines = [t(lang, "saved_header")]
        buttons: list[list[InlineKeyboardButton]] = []
        for match, job in saved:
            badge = t(lang, "badge_applied") if match.status == "applied" else t(lang, "badge_saved")
            lines.append(
                f"• <b>{escape(job.title)}</b> @ {escape(job.company)} — {badge}\n"
                f"  ⏳ {escape(format_deadline(job.deadline_at, lang))}"
            )
            if match.status == "saved" and job.id is not None:
                buttons.append(
                    [
                        InlineKeyboardButton(
                            t(lang, "btn_mark_applied", company=job.company),
                            callback_data=f"applied:{job.id}",
                        )
                    ]
                )
        await update.message.reply_html(
            "\n".join(lines),
            reply_markup=InlineKeyboardMarkup(buttons) if buttons else None,
        )

    async def cmd_invite(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user = self._user_from_update(update)
        lang = lang_of(user)
        bot_info = await self.app.bot.get_me()
        ref_link = referral_link(bot_info.username, user.referral_code)
        count = self.db.count_referrals(user.referral_code)
        share_button = InlineKeyboardButton(
            t(lang, "btn_share_friend"),
            url=telegram_share_url(ref_link, t(lang, "invite_share_text")),
        )
        await update.message.reply_html(
            t(lang, "invite", link=escape(ref_link), count=count),
            reply_markup=InlineKeyboardMarkup([[share_button]]),
            disable_web_page_preview=True,
        )

    # ── Document (CV) Upload ─────────────────────────────────────────────

    async def handle_document(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message or not update.message.document:
            return
        doc = update.message.document
        filename = doc.file_name or f"cv{_MIME_EXT.get((doc.mime_type or '').lower(), '.pdf')}"
        await self._process_cv_upload(update, context, doc.file_id, filename, doc.file_size)

    async def handle_photo(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """CV sent as a compressed Telegram photo (Telegram re-encodes these as JPEG)."""
        if not update.effective_user or not update.message or not update.message.photo:
            return
        photo = update.message.photo[-1]  # largest resolution
        await self._process_cv_upload(update, context, photo.file_id, "cv_photo.jpg", photo.file_size)

    async def _process_cv_upload(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
        file_id: str,
        filename: str,
        file_size: int | None,
    ) -> None:
        user = self._user_from_update(update)
        lang = lang_of(user)
        # Cheap pre-download checks; parse_cv_upload re-validates the actual bytes.
        if Path(filename).suffix.lower() not in SUPPORTED_EXTS:
            await update.message.reply_html(t(lang, "cv_err_unsupported_type"))
            return
        if file_size and file_size > MAX_CV_BYTES:
            await update.message.reply_html(t(lang, "cv_err_too_large"))
            return

        status_msg = await update.message.reply_text(t(lang, "reading_cv"))
        try:
            tg_file = await context.bot.get_file(file_id)
            file_bytes = bytes(await tg_file.download_as_bytearray())
            # Gemini / PDF parsing is blocking; keep the bot responsive for other users.
            raw_text, structured, embedding = await asyncio.to_thread(
                parse_cv_upload, filename, file_bytes, self.ai
            )
        except CVValidationError as exc:
            logger.info("CV upload rejected for user %s (%s): %s", user.id, exc.code, exc)
            await status_msg.edit_text(t(lang, f"cv_err_{exc.code}"), parse_mode=ParseMode.HTML)
            return
        except Exception:
            logger.exception("CV parsing failed for user %s (%s)", user.id, filename)
            await status_msg.edit_text(t(lang, "cv_err_generic"))
            return

        # Calibration pills: every inferred role starts selected; users tap to drop/restore.
        structured.role_options = list(structured.inferred_roles[:MAX_ROLE_PILLS])
        self.db.upsert_user_cv(user.id, filename, raw_text, structured, embedding)

        first_time = user.onboarding_step != "ready" and not user.target_locations
        next_step = "confirm_cv" if user.onboarding_step != "ready" else "ready"
        self.db.update_user(user.id, onboarding_step=next_step)

        if first_time:
            # Value first: show one real match from the CV before asking for location /
            # dealbreakers. The CV summary (role pills + confirm) comes last as the next step.
            chat_id = getattr(update.message, "chat_id", None) or update.effective_user.id
            shown = await self._send_top_matches(
                chat_id,
                user,
                count=1,
                notify_if_empty=False,
                intro_msg=status_msg,
                intro_text=t(lang, "first_match_intro"),
            )
            if shown:
                await update.message.reply_html(
                    f"{t(lang, 'first_match_refine')}\n\n{_cv_summary_text(structured, lang)}",
                    reply_markup=_cv_confirm_keyboard(lang, structured),
                )
                return

        await status_msg.edit_text(
            _cv_summary_text(structured, lang),
            parse_mode=ParseMode.HTML,
            reply_markup=_cv_confirm_keyboard(lang, structured),
        )

    async def _toggle_role(self, query, user: User, raw_idx: str) -> None:
        lang = lang_of(user)
        cv = self.db.get_user_cv(user.id)
        if cv is None or not raw_idx.isdigit():
            return
        s = cv.structured
        options = _role_options(s)
        idx = int(raw_idx)
        if idx >= len(options):
            return
        selected = {r.casefold() for r in s.inferred_roles if r.casefold() in {o.casefold() for o in options}}
        role_key = options[idx].casefold()
        if role_key in selected:
            if len(selected) <= 1:
                await query.message.reply_text(t(lang, "role_min_one"))
                return
            selected.discard(role_key)
        else:
            selected.add(role_key)

        s.role_options = options
        s.inferred_roles = [o for o in options if o.casefold() in selected]
        embedding = await asyncio.to_thread(embed_cv, s, self.ai)
        self.db.upsert_user_cv(user.id, cv.filename, cv.raw_text, s, embedding)
        await query.edit_message_text(
            _cv_summary_text(s, lang),
            parse_mode=ParseMode.HTML,
            reply_markup=_cv_confirm_keyboard(lang, s),
        )

    async def _finish_onboarding(self, message, user: User, prefix: str = "") -> None:
        lang = lang_of(user)
        user = self.db.update_user(user.id, onboarding_step="ready")
        await message.reply_text(f"{prefix}{t(lang, 'all_set')}")
        await self._send_top_matches(message.chat_id, user, count=2)

    async def handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message or not update.message.text:
            return
        user = self._user_from_update(update)
        lang = lang_of(user)
        text = update.message.text.strip()

        pending_notes: Optional[dict[int, int]] = getattr(self, "_pending_skip_note", None)
        if pending_notes and user.id in pending_notes:
            pending_job_id = pending_notes.pop(user.id)
            if text.lower() not in ("/batal", "/cancel", "batal", "cancel"):
                self.db.update_match_status(
                    user.id,
                    pending_job_id,
                    "dismissed",
                    dismiss_reason="custom",
                    dismiss_note=text,
                )
            await update.message.reply_html(t(lang, "skip_thanks"))
            chat_id = getattr(update.message, "chat_id", None) or update.effective_user.id
            await self._send_top_matches(chat_id, user, count=1)
            return

        if user.onboarding_step == "editing_roles":
            cv = self.db.get_user_cv(user.id)
            if cv:
                roles = [r.strip() for r in text.split(",") if r.strip()][:MAX_ROLE_PILLS]
                cv.structured.inferred_roles = roles or cv.structured.inferred_roles
                cv.structured.role_options = list(cv.structured.inferred_roles)
                new_emb = self.ai.embed(
                    f"Roles: {', '.join(cv.structured.inferred_roles)}. Skills: {', '.join(cv.structured.skills)}"
                )
                self.db.upsert_user_cv(user.id, cv.filename, cv.raw_text, cv.structured, new_emb)
            self.db.update_user(user.id, onboarding_step="awaiting_location")
            await update.message.reply_text(t(lang, "roles_updated"), reply_markup=_location_keyboard(lang))
            return

        if user.onboarding_step == "awaiting_cv":
            await update.message.reply_text(t(lang, "awaiting_cv_text"))
            return

        chat = getattr(update, "effective_chat", None)
        if chat is not None and hasattr(chat, "send_action"):
            try:
                await chat.send_action(ChatAction.TYPING)
            except Exception:
                pass

        replies: list[BotReply] = await asyncio.to_thread(self._get_core().handle_free_text, user, text)
        for reply in replies:
            markup = _reply_markup_from_buttons(reply.buttons)
            if reply.parse_html:
                await update.message.reply_html(
                    reply.text_html,
                    reply_markup=markup,
                    disable_web_page_preview=reply.disable_web_page_preview,
                )
            else:
                await update.message.reply_text(
                    reply.text_html,
                    reply_markup=markup,
                    disable_web_page_preview=reply.disable_web_page_preview,
                )

    # ── Inline Button Callbacks ──────────────────────────────────────────

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if not query or not update.effective_user or not query.data:
            return
        await query.answer()

        user = self._user_from_update(update)
        lang = lang_of(user)
        data = query.data

        if data.startswith("lang:"):
            choice = data[5:]
            if choice not in SUPPORTED_LANGS:
                return
            self.db.update_user(user.id, language=choice)
            await query.edit_message_text(
                t(choice, "lang_set"),
                parse_mode=ParseMode.HTML,
                reply_markup=_language_keyboard(choice),
            )
            return

        if data == "cv_ok":
            if user.target_locations and user.needs_visa is not None:
                self.db.update_user(user.id, onboarding_step="ready")
                await query.message.reply_text(t(lang, "cv_refreshed"))
                await self._send_top_matches(query.message.chat_id, user, count=1)
            else:
                self.db.update_user(user.id, onboarding_step="awaiting_location")
                await query.message.reply_text(
                    t(lang, "step2_location"),
                    parse_mode=ParseMode.HTML,
                    reply_markup=_location_keyboard(lang),
                )
            return

        if data == "cv_edit_roles":
            self.db.update_user(user.id, onboarding_step="editing_roles")
            await query.message.reply_text(t(lang, "edit_roles_prompt"))
            return

        if data.startswith("role_toggle:"):
            await self._toggle_role(query, user, data.split(":", 1)[1])
            return

        if data.startswith("loc:"):
            locs = [x.strip() for x in data[4:].split(",") if x.strip()]
            locs_html = escape(", ".join(locs))
            if locs and all(loc.lower() in _NO_VISA_LOCATIONS for loc in locs):
                # Indonesia / remote: no visa question, jump straight to the optional dealbreaker.
                self.db.update_user(
                    user.id, target_locations=locs, needs_visa=False, onboarding_step="awaiting_dealbreakers"
                )
                await query.message.reply_html(
                    f"{t(lang, 'loc_saved', locs=locs_html)}\n\n{t(lang, 'dealbreaker_prompt')}",
                    reply_markup=_dealbreaker_keyboard(lang),
                )
            else:
                self.db.update_user(user.id, target_locations=locs, onboarding_step="awaiting_visa")
                await query.message.reply_html(
                    t(lang, "loc_ack", locs=locs_html),
                    reply_markup=_visa_keyboard(lang),
                )
            return

        if data.startswith("visa:"):
            needs_visa = data == "visa:yes"
            self.db.update_user(user.id, needs_visa=needs_visa, onboarding_step="awaiting_dealbreakers")
            await query.message.reply_html(t(lang, "dealbreaker_prompt"), reply_markup=_dealbreaker_keyboard(lang))
            return

        if data.startswith("deal:"):
            prefix = ""
            if data == "deal:nosales":
                negs = merge_negative_keywords(user.negative_keywords, SALES_DEALBREAKER_KEYWORDS)
                user = self.db.update_user(user.id, negative_keywords=negs)
                prefix = f"{t(lang, 'deal_saved')}\n\n"
            await self._finish_onboarding(query.message, user, prefix)
            return

        if data.startswith("skip_reason:"):
            parts = data.split(":")
            if len(parts) != 3 or not parts[2].isdigit():
                return
            reason, job_id = parts[1], int(parts[2])
            job = self.db.get_job(job_id)
            if job is None or reason not in ("domain", "senior", "location", "custom"):
                return
            if reason == "custom":
                self.db.update_match_status(user.id, job_id, "dismissed", dismiss_reason="custom")
                pending_notes = getattr(self, "_pending_skip_note", None)
                if pending_notes is None:
                    pending_notes = {}
                    self._pending_skip_note = pending_notes
                pending_notes[user.id] = job_id
                await query.message.reply_text(t(lang, "skip_custom_prompt"))
                return
            self.db.update_match_status(user.id, job_id, "dismissed", dismiss_reason=reason)
            text = t(lang, "skip_thanks")
            if reason == "domain":
                keywords = negative_keywords_from_title(job.title)
                if keywords:
                    negs = merge_negative_keywords(user.negative_keywords, keywords)
                    user = self.db.update_user(user.id, negative_keywords=negs)
                    text = t(lang, "skip_learned_domain", keyword=escape(keywords[0]))
            await query.message.reply_html(text)
            await self._send_top_matches(query.message.chat_id, user, count=1)
            return

        if ":" in data:
            action, raw_id = data.split(":", 1)
            if not raw_id.isdigit():
                return
            job_id = int(raw_id)
            job = self.db.get_job(job_id)
            if not job:
                return
            title, company = escape(job.title), escape(job.company)

            if action == "save":
                self.db.update_match_status(user.id, job_id, "saved")
                await query.message.reply_html(t(lang, "saved_ack", title=title, company=company))
            elif action == "applied":
                self.db.update_match_status(user.id, job_id, "applied")
                await query.message.reply_html(t(lang, "applied_ack", title=title, company=company))
            elif action == "tailor":
                cv = self.db.get_user_cv(user.id)
                if not cv:
                    await query.message.reply_text(t(lang, "upload_cv_first"))
                    return
                tailoring_users: set[int] = getattr(self, "_tailoring_users", None)
                if tailoring_users is None:
                    tailoring_users = set()
                    self._tailoring_users = tailoring_users
                if user.id in tailoring_users:
                    return
                tailoring_users.add(user.id)
                try:
                    wait_msg = await query.message.reply_text(t(lang, "tailoring_wait"))
                    result = await asyncio.to_thread(tailor_cv_and_dm, user, cv, job, self.ai)
                    result = await asyncio.to_thread(vet_tailoring, user, cv, job, result)
                    await wait_msg.edit_text(
                        format_tailoring_html(job, result, lang),
                        parse_mode=ParseMode.HTML,
                        reply_markup=_tailor_keyboard(job_id, lang),
                    )
                finally:
                    tailoring_users.discard(user.id)
            elif action in ("cv_pdf", "cv_docx"):
                await self._send_tailored_cv_file(query, user, job, action == "cv_docx")
            elif action == "more":
                await self._send_top_matches(query.message.chat_id, user, count=1, show_loading=True)
            elif action == "skip":
                self.db.update_match_status(user.id, job_id, "dismissed")
                await query.message.reply_text(
                    t(lang, "skip_reason_prompt"), reply_markup=_skip_reason_keyboard(job_id, lang)
                )

    async def _send_tailored_cv_file(self, query, user: User, job, as_docx: bool) -> None:
        """Send the tailored CV as a 1-page PDF or an editable .docx (same content, same fact checks)."""
        lang = lang_of(user)
        cv = self.db.get_user_cv(user.id)
        if not cv:
            await query.message.reply_text(t(lang, "upload_cv_first"))
            return
        tailoring_users: set[int] = getattr(self, "_tailoring_users", None)
        if tailoring_users is None:
            tailoring_users = set()
            self._tailoring_users = tailoring_users
        if user.id in tailoring_users:
            return
        tailoring_users.add(user.id)
        kind = "cv_docx" if as_docx else "cv_pdf"
        builder = build_tailored_cv_docx if as_docx else build_tailored_cv_pdf
        try:
            wait_msg = await query.message.reply_text(t(lang, f"{kind}_wait"))
            # Cached per user/CV/job, so this reuses the ⚡ Tailor call instead of a new Gemini call.
            result = await asyncio.to_thread(tailor_cv_and_dm, user, cv, job, self.ai)
            filename, file_bytes = await asyncio.to_thread(builder, user, cv, job, result)
            await query.message.reply_document(
                document=io.BytesIO(file_bytes),
                filename=filename,
                caption=t(lang, f"{kind}_caption", title=escape(job.title), company=escape(job.company)),
                parse_mode=ParseMode.HTML,
            )
            try:
                await wait_msg.delete()
            except Exception:
                pass
        finally:
            tailoring_users.discard(user.id)

    # ── Proactive Background Digests & Reminders ─────────────────────────

    async def send_instant_alerts(self, max_age_hours: int = 24) -> int:
        """Proactively push brand-new high-confidence matches right after 2h ingestion.

        Respects ``instant_alert_daily_cap`` per user so time-sensitive rolling roles
        reach fresh grads within hours of posting without spamming.
        """
        from datetime import datetime, timedelta, timezone

        sent_total = 0
        cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
        min_score = self.settings.instant_alert_min_score
        daily_cap = self.settings.instant_alert_daily_cap

        for user in self.db.list_ready_users(channel="telegram"):
            try:
                if self.db.count_matches_sent_today(user.id) >= daily_cap:
                    continue
                cv = self.db.get_user_cv(user.id)
                if cv is None:
                    continue
                candidates = self.db.list_unmatched_fresh_grad_jobs(user.id)
                fresh_candidates = [
                    j
                    for j in candidates
                    if (j.posted_at and j.posted_at >= cutoff)
                    or (j.created_at and j.created_at >= cutoff)
                ]
                if not fresh_candidates:
                    continue

                ranked = await asyncio.to_thread(
                    rank_jobs_for_user,
                    user,
                    cv,
                    fresh_candidates,
                    self.ai,
                    1,
                    min_score,
                    12,
                    min_score,
                )
                if not ranked:
                    continue

                lang = lang_of(user)
                job, score, reasons = ranked[0]
                assert job.id is not None
                self.db.create_match(user.id, job.id, score, reasons)
                apply_link = resolve_apply_link(
                    job, user.id, self.settings.public_base_url, track_clicks=self.settings.track_apply_links
                )
                card = t(lang, "instant_alert_prefix") + format_match_card_html(
                    user,
                    job,
                    score,
                    reasons,
                    self.settings.public_base_url,
                    track_clicks=self.settings.track_apply_links,
                )
                await self.app.bot.send_message(
                    chat_id=user.channel_user_id,
                    text=card,
                    parse_mode=ParseMode.HTML,
                    reply_markup=_match_keyboard(
                        job.id, apply_link, lang, prep=psikotes_link(job, self.settings.aptly_base_url)
                    ),
                    disable_web_page_preview=True,
                )
                sent_total += 1
            except Exception as exc:
                logger.warning("Failed instant alert for user %s: %s", user.id, exc)
        return sent_total

    async def send_daily_digests(self) -> int:
        sent_total = 0
        for user in self.db.list_ready_users(channel="telegram"):
            try:
                sent_total += await self._send_top_matches(
                    user.channel_user_id, user, count=1, notify_if_empty=False
                )
            except Exception as exc:
                logger.warning("Failed daily digest for user %s: %s", user.id, exc)
        return sent_total

    async def send_due_reminders(self) -> int:
        due = self.db.find_due_reminders(within_hours=48, channel="telegram")
        sent = 0
        for user, _, job in due:
            try:
                lang = lang_of(user)
                apply_link = resolve_apply_link(
                    job, user.id, self.settings.public_base_url, track_clicks=self.settings.track_apply_links
                )
                await self.app.bot.send_message(
                    chat_id=user.channel_user_id,
                    text=format_reminder_html(job, apply_link, lang),
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                )
                assert job.id is not None
                self.db.mark_reminder_sent(user.id, job.id)
                sent += 1
            except Exception as exc:
                logger.warning("Failed reminder for user %s job %s: %s", user.id, job.id, exc)
        return sent
