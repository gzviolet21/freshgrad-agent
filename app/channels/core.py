"""Channel-agnostic orchestration core shared by Telegram and WhatsApp adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from html import escape
from typing import Literal, Optional

from app.ai.chat_agent import decide_chat_turn, filter_candidates_for_query
from app.ai.client import AIClient
from app.ai.cv_parser import parse_cv_upload
from app.ai.matcher import merge_negative_keywords, rank_jobs_for_user, tailor_cv_and_dm
from app.channels.base import (
    format_deadline,
    format_match_card_html,
    format_tailoring_html,
    vet_tailoring,
    is_local_url,
    resolve_apply_link,
)
from app.channels.prep import psikotes_link
from app.config import Settings
from app.db import Database
from app.i18n import Lang, lang_of, t
from app.ingestion.link_check import filter_dead_links
from app.models import Job, StructuredCV, User

# Indonesian regions (same keys as the Web UI's location picker) + remote: no visa question.
_NO_VISA_LOCATIONS = {
    "jabodetabek",
    "bandung/jabar",
    "solo/jogja",
    "solo_jogja",
    "semarang/jateng",
    "surabaya/jatim",
    "bali/nusra",
    "sumatera",
    "kalimantan/sulawesi",
    "indonesia",
    "remote",
}


@dataclass(frozen=True)
class ActionButton:
    label: str
    callback_data: str = ""
    url: str = ""


@dataclass
class BotReply:
    text_html: str
    buttons: list[list[ActionButton]] = field(default_factory=list)
    parse_html: bool = True
    disable_web_page_preview: bool = True


class AgentCore:
    """Shared domain orchestrator for CV uploads, matching, saved tracking, and free-text chat."""

    def __init__(self, db: Database, ai: AIClient, settings: Settings) -> None:
        self.db = db
        self.ai = ai
        self.settings = settings

    @staticmethod
    def match_buttons(
        job_id: int,
        apply_url: str = "",
        lang: Lang = "en",
        *,
        prep_url: str = "",
        prep_test: str = "",
    ) -> list[list[ActionButton]]:
        rows: list[list[ActionButton]] = []
        if apply_url.startswith(("http://", "https://")) and not is_local_url(apply_url):
            rows.append([ActionButton(label=t(lang, "btn_apply"), url=apply_url)])
        if prep_url and prep_test:
            # URL button: Telegram shows it; WhatsApp drops URL buttons, so its card text
            # carries the same link (format_match_card_html).
            rows.append([ActionButton(label=t(lang, "btn_psikotes", test=prep_test), url=prep_url)])
        rows.extend(
            [
                [
                    ActionButton(label=t(lang, "btn_tailor"), callback_data=f"tailor:{job_id}"),
                    ActionButton(label=t(lang, "btn_save"), callback_data=f"save:{job_id}"),
                ],
                [
                    ActionButton(label=t(lang, "btn_more"), callback_data=f"more:{job_id}"),
                    ActionButton(label=t(lang, "btn_skip"), callback_data=f"skip:{job_id}"),
                ],
            ]
        )
        return rows

    def build_saved_reply(self, user: User) -> BotReply:
        lang = lang_of(user)
        saved = self.db.list_user_matches(user.id, statuses=["saved", "applied", "interviewing"], limit=10)
        if not saved:
            return BotReply(text_html=t(lang, "saved_empty"), parse_html=False)

        lines = [t(lang, "saved_header")]
        buttons: list[list[ActionButton]] = []
        for match, job in saved:
            badge = t(lang, "badge_applied") if match.status == "applied" else t(lang, "badge_saved")
            lines.append(
                f"• <b>{escape(job.title)}</b> @ {escape(job.company)} — {badge}\n"
                f"  ⏳ {escape(format_deadline(job.deadline_at, lang))}"
            )
            if match.status == "saved" and job.id is not None:
                buttons.append(
                    [ActionButton(label=t(lang, "btn_mark_applied", company=job.company), callback_data=f"applied:{job.id}")]
                )
        return BotReply(text_html="\n".join(lines), buttons=buttons, parse_html=True)

    def find_next_match_reply(
        self,
        user: User,
        *,
        search_query: str = "",
        temp_locations: Optional[list[str]] = None,
    ) -> tuple[Optional[Job], BotReply]:
        lang = lang_of(user)
        cv = self.db.get_user_cv(user.id)
        if cv is None:
            return None, BotReply(text_html=t(lang, "need_cv_first"), parse_html=False)

        effective_user = user.model_copy(update={"target_locations": temp_locations}) if temp_locations else user
        candidates = self.db.list_unmatched_fresh_grad_jobs(user.id)
        if search_query:
            filtered = filter_candidates_for_query(candidates, search_query)
            if not filtered:
                msg = (
                    f"Belum nemu lowongan baru untuk \"{escape(search_query)}\" di database saat ini. Coba kata kunci lain atau ketik /match untuk rekomendasi umum."
                    if lang == "id"
                    else f"No matching unseen roles found for \"{escape(search_query)}\" right now. Try another keyword or /match for general recommendations."
                )
                return None, BotReply(text_html=msg, parse_html=True)
            candidates = filtered

        ranked = rank_jobs_for_user(effective_user, cv, candidates, self.ai, top_k=4)
        ranked = filter_dead_links(self.db, ranked, lambda r: r[0], enabled=self.settings.verify_apply_links)[:1]
        if not ranked:
            return None, BotReply(text_html=t(lang, "caught_up"), parse_html=False)

        job, score, reasons = ranked[0]
        assert job.id is not None
        self.db.create_match(user.id, job.id, score, reasons)
        apply_link = resolve_apply_link(
            job, user.id, self.settings.public_base_url, track_clicks=self.settings.track_apply_links
        )
        card = format_match_card_html(
            effective_user,
            job,
            score,
            reasons,
            self.settings.public_base_url,
            track_clicks=self.settings.track_apply_links,
            aptly_base_url=self.settings.aptly_base_url,
        )
        prep_url, prep_test = psikotes_link(job, self.settings.aptly_base_url)
        return job, BotReply(
            text_html=card,
            buttons=self.match_buttons(job.id, apply_link, lang, prep_url=prep_url, prep_test=prep_test),
            parse_html=True,
            disable_web_page_preview=True,
        )

    def mark_job_html(self, user: User, job: Job, status: Literal["saved", "applied"]) -> str:
        """Handle a Save / Applied tap and return the reply. Old cards keep their buttons, so a
        job that already moved past ``status`` stays where it is and the reply says so."""
        assert job.id is not None
        match = self.db.update_match_status(user.id, job.id, status, keep_progress=True)
        kept = match is not None and match.status != status
        key = f"already_{match.status}_ack" if kept else f"{status}_ack"
        return t(lang_of(user), key, title=escape(job.title), company=escape(job.company))

    def handle_cv_bytes(
        self,
        user: User,
        filename: str,
        file_bytes: bytes,
    ) -> tuple[StructuredCV, list[str]]:
        """Parse and persist CV bytes for ``user`` (shared by Telegram & WhatsApp)."""
        raw_text, structured, embedding = parse_cv_upload(filename, file_bytes, self.ai)
        structured.role_options = list(structured.inferred_roles[:5])
        self.db.upsert_user_cv(user.id, filename, raw_text, structured, embedding)
        next_step = "confirm_cv" if user.onboarding_step != "ready" else "ready"
        self.db.update_user(user.id, onboarding_step=next_step)
        return structured, structured.role_options

    def handle_free_text(self, user: User, text: str) -> list[BotReply]:
        """Handle natural conversational messages with short-term memory and real actions."""
        lang = lang_of(user)
        cv = self.db.get_user_cv(user.id)
        last_job = self.db.get_last_shown_job(user.id)
        history = self.db.list_recent_chat_messages(user.id, limit=8)

        decision = decide_chat_turn(user, cv, last_job, history, text, self.ai)
        replies: list[BotReply] = []
        summary_for_history = decision.reply_text

        if decision.intent == "switch_lang" and decision.target_lang in ("en", "id"):
            user = self.db.update_user(user.id, language=decision.target_lang)
            replies.append(BotReply(text_html=t(decision.target_lang, "lang_set"), parse_html=True))
            summary_for_history = f"Switched language to {decision.target_lang}"

        elif decision.intent == "reset_feed":
            cleared = self.db.reset_user_feed(user.id)
            replies.append(BotReply(text_html=t(lang, "reset_done", cleared=cleared), parse_html=True))
            summary_for_history = f"Reset feed ({cleared} cleared)"

        elif decision.intent == "show_saved":
            saved_reply = self.build_saved_reply(user)
            replies.append(saved_reply)
            summary_for_history = "Showed saved applications"

        elif decision.intent == "save_last":
            if last_job is None or last_job.id is None:
                replies.append(BotReply(
                    text_html="Belum ada lowongan yang ditampilkan — ketik \"loker\" dulu ya!" if lang == "id" else "No job shown yet — send \"next match\" first!",
                    parse_html=False,
                ))
            else:
                replies.append(BotReply(text_html=self.mark_job_html(user, last_job, "saved"), parse_html=True))
                summary_for_history = f"Saved {last_job.title} @ {last_job.company}"

        elif decision.intent == "tailor_last":
            if cv is None:
                replies.append(BotReply(text_html=t(lang, "upload_cv_first"), parse_html=False))
            elif last_job is None:
                replies.append(BotReply(
                    text_html="Belum ada lowongan terakhir — cari loker dulu yuk!" if lang == "id" else "No recent job card yet — get a match first!",
                    parse_html=False,
                ))
            else:
                result = vet_tailoring(user, cv, last_job, tailor_cv_and_dm(user, cv, last_job, self.ai))
                replies.append(BotReply(text_html=format_tailoring_html(last_job, result, lang), parse_html=True))
                summary_for_history = f"Tailored CV & DM for {last_job.title} @ {last_job.company}"

        elif decision.intent == "add_dealbreaker":
            kws = [k.strip().lower() for k in decision.block_keywords if k.strip()]
            if not kws:
                msg = decision.reply_text or (
                    "Posisi apa yang mau kamu hindari? Contoh: 'jangan kasih sales'." if lang == "id" else "Which role type should I exclude? E.g. 'no sales'."
                )
                replies.append(BotReply(text_html=escape(msg), parse_html=True))
            else:
                negs = merge_negative_keywords(user.negative_keywords, kws)
                user = self.db.update_user(user.id, negative_keywords=negs)
                joined = escape(", ".join(kws))
                msg = (
                    f"🚫 Siap — posisi <b>{joined}</b> nggak akan aku tampilkan lagi."
                    if lang == "id"
                    else f"🚫 Got it — I'll hide <b>{joined}</b> roles from now on."
                )
                replies.append(BotReply(text_html=msg, parse_html=True))
                summary_for_history = f"Added blocked keywords: {', '.join(kws)}"

        elif decision.intent == "update_location":
            locs = [x.strip() for x in decision.locations if x.strip()]
            if not locs:
                msg = decision.reply_text or t(lang, "settings_prompt")
                replies.append(BotReply(text_html=escape(msg), parse_html=True))
            else:
                needs_visa = False if all(loc.lower() in _NO_VISA_LOCATIONS for loc in locs) else user.needs_visa
                user = self.db.update_user(user.id, target_locations=locs, needs_visa=needs_visa)
                locs_html = escape(", ".join(locs))
                replies.append(BotReply(text_html=t(lang, "loc_saved", locs=locs_html), parse_html=True))
                job, match_reply = self.find_next_match_reply(user)
                replies.append(match_reply)
                summary_for_history = f"Updated location to {', '.join(locs)}" + (f" and showed {job.title}" if job else "")

        elif decision.intent == "search_jobs":
            temp_locs = [x.strip() for x in decision.locations if x.strip()] or None
            job, match_reply = self.find_next_match_reply(
                user,
                search_query=decision.search_query or text,
                temp_locations=temp_locs,
            )
            replies.append(match_reply)
            summary_for_history = f"Searched '{decision.search_query or text}'" + (f" -> {job.title} @ {job.company}" if job else " -> none")

        elif decision.intent == "next_match":
            job, match_reply = self.find_next_match_reply(user)
            replies.append(match_reply)
            summary_for_history = f"Showed next match: {job.title} @ {job.company}" if job else "Caught up"

        else:
            # job_qa, cv_review, mock_interview, chitchat
            body = decision.reply_text or t(lang, "help_text")
            replies.append(BotReply(text_html=escape(body), parse_html=True))
            summary_for_history = body

        self.db.append_chat_message(user.id, "user", text)
        self.db.append_chat_message(user.id, "assistant", summary_for_history or "Replied")
        return replies
