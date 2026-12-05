from __future__ import annotations

import logging
from html import escape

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
from app.ai.cv_parser import extract_text_from_bytes, parse_cv
from app.ai.matcher import rank_jobs_for_user, tailor_cv_and_dm
from app.channels.base import (
    format_cv_summary_html,
    format_deadline,
    format_match_card_html,
    format_tailoring_html,
    is_local_url,
    resolve_apply_link,
)
from app.config import Settings
from app.db import Database
from app.models import Job, User

logger = logging.getLogger(__name__)


def _match_keyboard(job_id: int, apply_url: str = "") -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if apply_url.startswith(("http://", "https://")) and not is_local_url(apply_url):
        rows.append([InlineKeyboardButton("🔗 Apply Now", url=apply_url)])
    rows.extend(
        [
            [
                InlineKeyboardButton("⚡ Tailor CV & DM", callback_data=f"tailor:{job_id}"),
                InlineKeyboardButton("🔖 Save", callback_data=f"save:{job_id}"),
            ],
            [
                InlineKeyboardButton("👍 More", callback_data=f"more:{job_id}"),
                InlineKeyboardButton("👎 Not for me", callback_data=f"skip:{job_id}"),
            ],
        ]
    )
    return InlineKeyboardMarkup(rows)


def _location_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🏙️ Jabodetabek", callback_data="loc:Jabodetabek"),
                InlineKeyboardButton("🇮🇩 All Indonesia", callback_data="loc:Indonesia"),
            ],
            [
                InlineKeyboardButton("💻 Remote (ID / APAC)", callback_data="loc:Jabodetabek,Remote"),
                InlineKeyboardButton("🌏 SG / MY / All SEA", callback_data="loc:SEA,Remote"),
            ],
        ]
    )


def _visa_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Yes, I can work without visa ✅", callback_data="visa:no")],
            [InlineKeyboardButton("I need visa sponsorship 🌍", callback_data="visa:yes")],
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
        self.app.add_handler(MessageHandler(filters.Document.ALL, self.handle_document))
        self.app.add_handler(CallbackQueryHandler(self.handle_callback))
        self.app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_text))

    async def _send_top_matches(
        self,
        chat_id: int | str,
        user: User,
        count: int = 1,
    ) -> int:
        cv = self.db.get_user_cv(user.id)
        if cv is None:
            await self.app.bot.send_message(
                chat_id=chat_id,
                text="Drop your CV (PDF or DOCX) first so I can find roles aligned to your background!",
            )
            return 0

        candidates = self.db.list_unmatched_fresh_grad_jobs(user.id)
        ranked = rank_jobs_for_user(user, cv, candidates, self.ai, top_k=count)
        if not ranked:
            await self.app.bot.send_message(
                chat_id=chat_id,
                text="You're all caught up — no new verified fresh-grad matches right now. I'll ping you as soon as one appears!",
            )
            return 0

        for job, score, reasons in ranked:
            assert job.id is not None
            self.db.create_match(user.id, job.id, score, reasons)
            apply_link = resolve_apply_link(job, user.id, self.settings.public_base_url)
            card = format_match_card_html(user, job, score, reasons, self.settings.public_base_url)
            await self.app.bot.send_message(
                chat_id=chat_id,
                text=card,
                parse_mode=ParseMode.HTML,
                reply_markup=_match_keyboard(job.id, apply_link),
                disable_web_page_preview=True,
            )
        return len(ranked)

    # ── Commands ─────────────────────────────────────────────────────────

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        ref_code = context.args[0].strip().upper() if context.args else None
        user, _ = self.db.get_or_create_user(
            channel_user_id=str(update.effective_user.id),
            name=update.effective_user.first_name or "",
            referred_by=ref_code,
        )
        self.db.update_user(user.id, onboarding_step="awaiting_cv")

        await update.message.reply_html(
            f"Hey {escape(user.name or 'there')}! 👋\n\n"
            "I'm your <b>Fresh-Grad Full-Time Job Agent</b> for <b>Indonesia (Jabodetabek) & SEA</b>.\n"
            "• Only verified <b>0–2 YOE full-time</b> roles (no magang or fake entry-level spam)\n"
            "• Matched directly to your CV + 1-tap CV tailoring & recruiter DMs\n\n"
            "📄 <b>Step 1 of 3:</b> Drop your <b>CV (PDF or DOCX)</b> right here to get started."
        )

    async def cmd_cv(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user, _ = self.db.get_or_create_user(str(update.effective_user.id), update.effective_user.first_name or "")
        self.db.update_user(user.id, onboarding_step="awaiting_cv")
        await update.message.reply_text("Send your updated CV (PDF or DOCX) right here and I'll refresh your profile!")

    async def cmd_settings(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user, _ = self.db.get_or_create_user(str(update.effective_user.id), update.effective_user.first_name or "")
        self.db.update_user(user.id, onboarding_step="awaiting_location")
        await update.message.reply_text("Where are you looking for full-time roles?", reply_markup=_location_keyboard())

    async def cmd_match(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user, _ = self.db.get_or_create_user(str(update.effective_user.id), update.effective_user.first_name or "")
        await self._send_top_matches(update.effective_chat.id, user, count=1)

    async def cmd_saved(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user, _ = self.db.get_or_create_user(str(update.effective_user.id), update.effective_user.first_name or "")
        saved = self.db.list_user_matches(user.id, statuses=["saved", "applied", "interviewing"], limit=10)
        if not saved:
            await update.message.reply_text("No saved jobs yet! Tap 🔖 Save on any match card to track it here.")
            return

        lines = ["<b>🔖 Your Saved & Active Applications:</b>\n"]
        buttons: list[list[InlineKeyboardButton]] = []
        for match, job in saved:
            badge = "✅ Applied" if match.status == "applied" else "🔖 Saved"
            lines.append(
                f"• <b>{escape(job.title)}</b> @ {escape(job.company)} — {badge}\n"
                f"  ⏳ {escape(format_deadline(job.deadline_at))}"
            )
            if match.status == "saved" and job.id is not None:
                buttons.append(
                    [InlineKeyboardButton(f"Mark Applied: {job.company}", callback_data=f"applied:{job.id}")]
                )
        await update.message.reply_html(
            "\n".join(lines),
            reply_markup=InlineKeyboardMarkup(buttons) if buttons else None,
        )

    async def cmd_invite(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message:
            return
        user, _ = self.db.get_or_create_user(str(update.effective_user.id), update.effective_user.first_name or "")
        bot_info = await self.app.bot.get_me()
        ref_link = f"https://t.me/{bot_info.username}?start={user.referral_code}"
        count = self.db.count_referrals(user.referral_code)
        await update.message.reply_html(
            "<b>🎁 Invite Graduating Friends</b>\n\n"
            f"Share your link: {escape(ref_link)}\n"
            f"Friends joined: <b>{count} / 2</b>\n\n"
            "Invite 2 classmates to unlock daily instant alerts + unlimited CV tailoring!"
        )

    # ── Document (CV) Upload ─────────────────────────────────────────────

    async def handle_document(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message or not update.message.document:
            return

        doc = update.message.document
        filename = doc.file_name or "cv.pdf"
        if not filename.lower().endswith((".pdf", ".docx", ".txt")):
            await update.message.reply_text("Please upload a PDF or DOCX resume file.")
            return

        user, _ = self.db.get_or_create_user(str(update.effective_user.id), update.effective_user.first_name or "")
        status_msg = await update.message.reply_text("Reading your CV and aligning target roles...")

        tg_file = await context.bot.get_file(doc.file_id)
        file_bytes = bytes(await tg_file.download_as_bytearray())
        raw_text = extract_text_from_bytes(filename, file_bytes)

        if len(raw_text) < 40:
            await status_msg.edit_text(
                "I couldn't extract readable text from that file (it might be a scanned image PDF). "
                "Try uploading a text-based PDF or DOCX!"
            )
            return

        structured, embedding = parse_cv(raw_text, self.ai)
        self.db.upsert_user_cv(user.id, filename, raw_text, structured, embedding)

        next_step = "confirm_cv" if user.onboarding_step != "ready" else "ready"
        self.db.update_user(user.id, onboarding_step=next_step)

        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("Looks good ✅", callback_data="cv_ok"),
                    InlineKeyboardButton("Edit roles ✏️", callback_data="cv_edit_roles"),
                ]
            ]
        )
        await status_msg.edit_text(
            format_cv_summary_html(structured),
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )

    async def handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_user or not update.message or not update.message.text:
            return
        user, _ = self.db.get_or_create_user(str(update.effective_user.id), update.effective_user.first_name or "")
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
            await update.message.reply_text(
                "Updated your target roles! 📍 Next: where do you want to work?",
                reply_markup=_location_keyboard(),
            )
            return

        if user.onboarding_step == "awaiting_cv":
            await update.message.reply_text(
                "Drop your CV as a PDF or DOCX file right here, and I'll set up your matches automatically!"
            )
            return

        await update.message.reply_text("Use /match for a new job, /saved to check your pipeline, or /cv to update your resume.")

    # ── Inline Button Callbacks ──────────────────────────────────────────

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if not query or not update.effective_user or not query.data:
            return
        await query.answer()

        user, _ = self.db.get_or_create_user(str(update.effective_user.id), update.effective_user.first_name or "")
        data = query.data

        if data == "cv_ok":
            if user.target_locations and user.needs_visa is not None:
                self.db.update_user(user.id, onboarding_step="ready")
                await query.message.reply_text("CV refreshed! Pulling a fresh match for you...")
                await self._send_top_matches(query.message.chat_id, user, count=1)
            else:
                self.db.update_user(user.id, onboarding_step="awaiting_location")
                await query.message.reply_text(
                    "📍 <b>Step 2 of 3:</b> Where are you looking for full-time roles?",
                    parse_mode=ParseMode.HTML,
                    reply_markup=_location_keyboard(),
                )
            return

        if data == "cv_edit_roles":
            self.db.update_user(user.id, onboarding_step="editing_roles")
            await query.message.reply_text(
                "Reply with your preferred roles separated by commas (e.g. `Backend Engineer, Data Analyst, Management Trainee`)."
            )
            return

        if data.startswith("loc:"):
            locs = [x.strip() for x in data[4:].split(",") if x.strip()]
            self.db.update_user(user.id, target_locations=locs, onboarding_step="awaiting_visa")
            await query.message.reply_html(
                f"Got it ({escape(', '.join(locs))}).\n\n"
                "🛂 <b>Last tap:</b> Can you work there without visa sponsorship?",
                reply_markup=_visa_keyboard(),
            )
            return

        if data.startswith("visa:"):
            needs_visa = data == "visa:yes"
            user = self.db.update_user(user.id, needs_visa=needs_visa, onboarding_step="ready")
            await query.message.reply_text(
                "You're all set! Checking verified 0–2 YOE full-time matches aligned to your CV..."
            )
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

            if action == "save":
                self.db.update_match_status(user.id, job_id, "saved")
                await query.message.reply_html(
                    f"🔖 Saved <b>{escape(job.title)}</b> @ {escape(job.company)}. "
                    "I'll remind you 48 hours before it closes! View anytime via /saved."
                )
            elif action == "applied":
                self.db.update_match_status(user.id, job_id, "applied")
                await query.message.reply_html(
                    f"🎉 Marked <b>{escape(job.title)}</b> @ {escape(job.company)} as Applied! Good luck!"
                )
            elif action == "tailor":
                cv = self.db.get_user_cv(user.id)
                if not cv:
                    await query.message.reply_text("Upload your CV first via /cv so I can tailor it!")
                    return
                wait_msg = await query.message.reply_text("Tailoring your CV bullets & recruiter DM...")
                result = tailor_cv_and_dm(user, cv, job, self.ai)
                await wait_msg.edit_text(
                    format_tailoring_html(job, result),
                    parse_mode=ParseMode.HTML,
                )
            elif action == "more":
                await self._send_top_matches(query.message.chat_id, user, count=1)
            elif action == "skip":
                self.db.update_match_status(user.id, job_id, "dismissed")
                await query.message.reply_text("Got it — I'll refine future matches away from roles like this.")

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
                apply_link = resolve_apply_link(job, user.id, self.settings.public_base_url)
                await self.app.bot.send_message(
                    chat_id=user.channel_user_id,
                    text=(
                        f"⏰ <b>Deadline Reminder!</b>\n\n"
                        f"Your saved role <b>{escape(job.title)}</b> @ {escape(job.company)} "
                        f"({escape(format_deadline(job.deadline_at))}).\n"
                        f"🔗 {escape(apply_link)}"
                    ),
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                )
                assert job.id is not None
                self.db.mark_reminder_sent(user.id, job.id)
                sent += 1
            except Exception as exc:
                logger.warning("Failed reminder for user %s job %s: %s", user.id, job.id, exc)
        return sent
