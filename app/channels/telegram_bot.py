from __future__ import annotations

import asyncio
import logging
from html import escape
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from app.ai.client import AIClient
from app.ai.cv_parser import MAX_CV_BYTES, SUPPORTED_EXTS, CVValidationError, parse_cv_upload
from app.ai.matcher import rank_jobs_for_user, tailor_cv_and_dm
from app.channels.base import (
    format_cv_summary_html,
    format_deadline,
    format_match_card_html,
    format_reminder_html,
    format_tailoring_html,
    is_local_url,
    resolve_apply_link,
)
from app.config import Settings
from app.db import Database
from app.i18n import DEFAULT_LANG, SUPPORTED_LANGS, Lang, lang_of, normalize_lang, t
from app.models import User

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


def _match_keyboard(job_id: int, apply_url: str = "", lang: Lang = DEFAULT_LANG) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if apply_url.startswith(("http://", "https://")) and not is_local_url(apply_url):
        rows.append([InlineKeyboardButton(t(lang, "btn_apply"), url=apply_url)])
    rows.extend(
        [
            [
                InlineKeyboardButton(t(lang, "btn_tailor"), callback_data=f"tailor:{job_id}"),
                InlineKeyboardButton(t(lang, "btn_save"), callback_data=f"save:{job_id}"),
            ],
            [
                InlineKeyboardButton(t(lang, "btn_more"), callback_data=f"more:{job_id}"),
                InlineKeyboardButton(t(lang, "btn_skip"), callback_data=f"skip:{job_id}"),
            ],
        ]
    )
    return InlineKeyboardMarkup(rows)


def _location_keyboard(lang: Lang = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(t(lang, "btn_loc_jabodetabek"), callback_data="loc:Jabodetabek"),
                InlineKeyboardButton(t(lang, "btn_loc_indonesia"), callback_data="loc:Indonesia"),
            ],
            [
                InlineKeyboardButton(t(lang, "btn_loc_remote"), callback_data="loc:Jabodetabek,Remote"),
                InlineKeyboardButton(t(lang, "btn_loc_sea"), callback_data="loc:SEA,Remote"),
            ],
        ]
    )


def _visa_keyboard(lang: Lang = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(t(lang, "btn_visa_no"), callback_data="visa:no")],
            [InlineKeyboardButton(t(lang, "btn_visa_yes"), callback_data="visa:yes")],
        ]
    )


def _cv_confirm_keyboard(lang: Lang = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(t(lang, "btn_cv_ok"), callback_data="cv_ok"),
                InlineKeyboardButton(t(lang, "btn_cv_edit"), callback_data="cv_edit_roles"),
            ]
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


class TelegramBotService:
    """Telegram-first channel adapter for the CV-aligned fresh-grad job agent."""

    def __init__(self, db: Database, ai: AIClient, settings: Settings) -> None:
        self.db = db
        self.ai = ai
        self.settings = settings
        self.app: Application = Application.builder().token(settings.telegram_bot_token).build()
        self._register_handlers()

    def _register_handlers(self) -> None:
        self.app.add_handler(CommandHandler("start", self.cmd_start))
        self.app.add_handler(CommandHandler("match", self.cmd_match))
        self.app.add_handler(CommandHandler("saved", self.cmd_saved))
        self.app.add_handler(CommandHandler("cv", self.cmd_cv))
        self.app.add_handler(CommandHandler("invite", self.cmd_invite))
        self.app.add_handler(CommandHandler("settings", self.cmd_settings))
        self.app.add_handler(CommandHandler(["lang", "language", "bahasa"], self.cmd_lang))
        self.app.add_handler(MessageHandler(filters.Document.ALL, self.handle_document))
        self.app.add_handler(MessageHandler(filters.PHOTO, self.handle_photo))
        self.app.add_handler(CallbackQueryHandler(self.handle_callback))
        self.app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_text))

    async def _send_top_matches(
        self,
        chat_id: int | str,
        user: User,
        count: int = 1,
    ) -> int:
        lang = lang_of(user)
        cv = self.db.get_user_cv(user.id)
        if cv is None:
            await self.app.bot.send_message(chat_id=chat_id, text=t(lang, "need_cv_first"))
            return 0

        candidates = self.db.list_unmatched_fresh_grad_jobs(user.id)
        ranked = rank_jobs_for_user(user, cv, candidates, self.ai, top_k=count)
        if not ranked:
            await self.app.bot.send_message(chat_id=chat_id, text=t(lang, "caught_up"))
            return 0

        for job, score, reasons in ranked:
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
            await self.app.bot.send_message(
                chat_id=chat_id,
                text=card,
                parse_mode=ParseMode.HTML,
                reply_markup=_match_keyboard(job.id, apply_link, lang),
                disable_web_page_preview=True,
            )
        return len(ranked)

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
        ref_code = context.args[0].strip().upper() if context.args else None
        user, created = self.db.get_or_create_user(
            channel_user_id=str(update.effective_user.id),
            name=update.effective_user.first_name or "",
            referred_by=ref_code,
        )
        # First contact: default to the Telegram app language (Indonesian phones send 'id').
        # Afterwards /lang is the only thing that changes it.
        language = normalize_lang(update.effective_user.language_code) if created else None
        user = self.db.update_user(user.id, onboarding_step="awaiting_cv", language=language)

        await update.message.reply_html(
            t(lang_of(user), "start_intro", name=escape(user.name or t(lang_of(user), "name_fallback")))
        )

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
        await self._send_top_matches(update.effective_chat.id, user, count=1)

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
        bot_info = await self.app.bot.get_me()
        ref_link = f"https://t.me/{bot_info.username}?start={user.referral_code}"
        count = self.db.count_referrals(user.referral_code)
        await update.message.reply_html(t(lang_of(user), "invite", link=escape(ref_link), count=count))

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

        self.db.upsert_user_cv(user.id, filename, raw_text, structured, embedding)

        next_step = "confirm_cv" if user.onboarding_step != "ready" else "ready"
        self.db.update_user(user.id, onboarding_step=next_step)

        await status_msg.edit_text(
            format_cv_summary_html(structured, lang),
            parse_mode=ParseMode.HTML,
            reply_markup=_cv_confirm_keyboard(lang),
        )

    async def handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message or not update.message.text:
            return
        user = self._user_from_update(update)
        lang = lang_of(user)
        text = update.message.text.strip()

        if user.onboarding_step == "editing_roles":
            cv = self.db.get_user_cv(user.id)
            if cv:
                roles = [r.strip() for r in text.split(",") if r.strip()][:5]
                cv.structured.inferred_roles = roles or cv.structured.inferred_roles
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

        await update.message.reply_text(t(lang, "help_text"))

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

        if data.startswith("loc:"):
            locs = [x.strip() for x in data[4:].split(",") if x.strip()]
            self.db.update_user(user.id, target_locations=locs, onboarding_step="awaiting_visa")
            await query.message.reply_html(
                t(lang, "loc_ack", locs=escape(", ".join(locs))),
                reply_markup=_visa_keyboard(lang),
            )
            return

        if data.startswith("visa:"):
            needs_visa = data == "visa:yes"
            user = self.db.update_user(user.id, needs_visa=needs_visa, onboarding_step="ready")
            await query.message.reply_text(t(lang, "all_set"))
            await self._send_top_matches(query.message.chat_id, user, count=2)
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
                wait_msg = await query.message.reply_text(t(lang, "tailoring_wait"))
                result = tailor_cv_and_dm(user, cv, job, self.ai)
                await wait_msg.edit_text(
                    format_tailoring_html(job, result, lang),
                    parse_mode=ParseMode.HTML,
                )
            elif action == "more":
                await self._send_top_matches(query.message.chat_id, user, count=1)
            elif action == "skip":
                self.db.update_match_status(user.id, job_id, "dismissed")
                await query.message.reply_text(t(lang, "skip_ack"))

    # ── Proactive Background Digests & Reminders ─────────────────────────

    async def send_daily_digests(self) -> int:
        sent_total = 0
        for user in self.db.list_ready_users():
            try:
                sent_total += await self._send_top_matches(user.channel_user_id, user, count=1)
            except Exception as exc:
                logger.warning("Failed daily digest for user %s: %s", user.id, exc)
        return sent_total

    async def send_due_reminders(self) -> int:
        due = self.db.find_due_reminders(within_hours=48)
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
