"""Official Meta WhatsApp Cloud API adapter powered by the shared AgentCore.

Runs side-by-side with TelegramBotService on the same FastAPI server and SQLite DB.
All replies inside the 24-hour user-initiated window cost $0 on Meta Cloud API.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import hmac
import html
import logging
import re
from collections import OrderedDict
from html import escape
from pathlib import Path
from typing import Any, Optional

import httpx

from app.ai.client import AIClient
from app.ai.cv_parser import MAX_CV_BYTES, SUPPORTED_EXTS, CVValidationError, embed_cv
from app.ai.matcher import (
    SALES_DEALBREAKER_KEYWORDS,
    merge_negative_keywords,
    negative_keyword_from_title,
    tailor_cv_and_dm,
)
from app.channels.base import format_cv_summary_html, format_tailoring_html, vet_tailoring
from app.channels.core import _NO_VISA_LOCATIONS, ActionButton, AgentCore, BotReply
from app.config import Settings
from app.db import Database
from app.i18n import SUPPORTED_LANGS, Lang, lang_of, t
from app.models import StructuredCV, User

logger = logging.getLogger(__name__)

_GRAPH_BASE = "https://graph.facebook.com"
_SEEN_CACHE_MAX = 1000
_BRIDGE_OUTBOX: contextvars.ContextVar[Optional[list[BotReply]]] = contextvars.ContextVar(
    "_wa_bridge_outbox", default=None
)
_START_GREETINGS = {"start", "/start", "halo", "hai", "hi", "hello", "mulai", "p"}
_MIME_TO_EXT: dict[str, str] = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "text/plain": ".txt",
}

_BOLD_RE = re.compile(r"<(?:b|strong)\b[^>]*>(.*?)</(?:b|strong)>", re.I | re.S)
_ITALIC_RE = re.compile(r"<(?:i|em)\b[^>]*>(.*?)</(?:i|em)>", re.I | re.S)
_CODE_RE = re.compile(r"<code\b[^>]*>(.*?)</code>", re.I | re.S)
_BR_RE = re.compile(r"<br\s*/?>", re.I)
_TAG_RE = re.compile(r"<[^>]+>")


def html_to_wa_markdown(html_text: str) -> str:
    """Convert Telegram/base HTML cards to WhatsApp formatting (*bold*, _italic_, `code`)."""
    text = html_text or ""
    text = _BR_RE.sub("\n", text)
    text = _BOLD_RE.sub(lambda m: f"*{m.group(1).strip()}*", text)
    text = _ITALIC_RE.sub(lambda m: f"_{m.group(1).strip()}_", text)
    text = _CODE_RE.sub(lambda m: f"`{m.group(1).strip()}`", text)
    text = _TAG_RE.sub("", text)
    text = html.unescape(text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def verify_meta_signature(raw_body: bytes, signature_header: Optional[str], app_secret: str) -> bool:
    """Verify Meta webhook ``X-Hub-Signature-256`` HMAC-SHA256 header."""
    secret = (app_secret or "").strip()
    if not secret:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    supplied_hex = signature_header.split("=", 1)[1].strip()
    expected_hex = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(supplied_hex, expected_hex)


def extract_wa_messages(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract incoming message dicts from a Meta Cloud API webhook payload (with ``_sender_name``)."""
    extracted: list[dict[str, Any]] = []
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            names: dict[str, str] = {}
            for c in value.get("contacts") or []:
                if isinstance(c, dict) and c.get("wa_id"):
                    prof = c.get("profile") or {}
                    if isinstance(prof, dict) and prof.get("name"):
                        names[str(c["wa_id"])] = str(prof["name"])
            for msg in value.get("messages") or []:
                if not isinstance(msg, dict) or not msg.get("from"):
                    continue
                sender = str(msg["from"])
                extracted.append({**msg, "_sender_name": names.get(sender, "")})
    return extracted


def _wa_clip(text: str, max_len: int) -> str:
    clean = " ".join((text or "").split()).strip()
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


def _select_wa_buttons(buttons: list[list[ActionButton]]) -> list[ActionButton]:
    flat = [b for row in buttons for b in row if b.callback_data]
    if len(flat) == 4:
        # Match cards have tailor/save/more/skip -> keep the 3 highest-value 1-tap actions.
        prefixes = [b.callback_data.split(":", 1)[0] for b in flat]
        if set(prefixes) == {"tailor", "save", "more", "skip"}:
            return [b for b in flat if not b.callback_data.startswith("skip:")]
    return flat


def build_wa_payloads(to: str, reply: BotReply, lang: Lang = "id") -> list[dict[str, Any]]:
    """Convert a shared ``BotReply`` into 1–2 Meta Graph API ``/messages`` payloads."""
    body = html_to_wa_markdown(reply.text_html) if reply.parse_html else (reply.text_html or "").strip()
    if not body:
        body = "…"
    btns = _select_wa_buttons(reply.buttons)

    if not btns:
        return [
            {
                "messaging_product": "whatsapp",
                "to": to,
                "type": "text",
                "text": {"preview_url": False, "body": body[:4096]},
            }
        ]

    payloads: list[dict[str, Any]] = []
    interactive_body = body
    if len(body) > 1024:
        payloads.append(
            {
                "messaging_product": "whatsapp",
                "to": to,
                "type": "text",
                "text": {"preview_url": False, "body": body[:4096]},
            }
        )
        interactive_body = "Pilih aksi:" if lang == "id" else "Choose an action:"

    if len(btns) <= 3:
        interactive: dict[str, Any] = {
            "type": "button",
            "body": {"text": interactive_body},
            "action": {
                "buttons": [
                    {
                        "type": "reply",
                        "reply": {"id": b.callback_data[:256], "title": _wa_clip(b.label, 20)},
                    }
                    for b in btns
                ]
            },
        }
    else:
        # A Meta list message holds at most 10 rows, so longer menus (the 11-region
        # location picker) continue in a second list instead of silently losing options.
        interactives = []
        for start in range(0, len(btns), 10):
            chunk = btns[start : start + 10]
            text = interactive_body if start == 0 else ("Opsi lainnya:" if lang == "id" else "More options:")
            interactives.append(
                {
                    "type": "list",
                    "body": {"text": text},
                    "action": {
                        "button": "Pilih Opsi" if lang == "id" else "Choose Option",
                        "sections": [
                            {
                                "title": "Menu ShareLok",
                                "rows": [{"id": b.callback_data[:200], "title": _wa_clip(b.label, 24)} for b in chunk],
                            }
                        ],
                    },
                }
            )
        for item in interactives:
            payloads.append({"messaging_product": "whatsapp", "to": to, "type": "interactive", "interactive": item})
        return payloads

    payloads.append(
        {
            "messaging_product": "whatsapp",
            "to": to,
            "type": "interactive",
            "interactive": interactive,
        }
    )
    return payloads


def format_wa_bridge_text(reply: BotReply, lang: Lang = "id") -> tuple[str, dict[str, str]]:
    """Render a ``BotReply`` as plain WhatsApp text with numbered options for Baileys."""
    body = html_to_wa_markdown(reply.text_html) if reply.parse_html else (reply.text_html or "").strip()
    if not body:
        body = "…"
    btns = _select_wa_buttons(reply.buttons)
    if not btns:
        return body[:4096], {}

    choices: dict[str, str] = {}
    lines = [body, ""]
    for idx, btn in enumerate(btns[:12], start=1):  # 11-region location menu fits
        key = str(idx)
        choices[key] = btn.callback_data
        lines.append(f"{idx}. {btn.label}")
    hint = (
        "_Balas angkanya (mis. 1) atau langsung ketik pertanyaanmu._"
        if lang == "id"
        else "_Reply with a number (e.g. 1) or just type your question._"
    )
    lines.append(hint)
    return "\n".join(lines)[:4096], choices


def _location_buttons(lang: Lang) -> list[list[ActionButton]]:
    # Same 11 regions as Telegram (LOCATION_CHOICES) and the Web UI. Meta's list message
    # holds at most 10 rows, so build_wa_payloads splits longer menus in two; the
    # Baileys bridge renders them as one numbered list.
    from app.channels.telegram_bot import LOCATION_CHOICES

    return [[ActionButton(label=t(lang, key), callback_data=f"loc:{value}")] for key, value in LOCATION_CHOICES]


def _cv_confirm_buttons(lang: Lang, cv: Optional[StructuredCV]) -> list[list[ActionButton]]:
    rows: list[list[ActionButton]] = [
        [ActionButton(label=t(lang, "btn_cv_ok"), callback_data="cv_ok")],
        [ActionButton(label=t(lang, "btn_cv_edit"), callback_data="cv_edit_roles")],
    ]
    if cv is not None:
        options = list((cv.role_options or cv.inferred_roles)[:5])
        selected = {r.casefold() for r in cv.inferred_roles}
        for idx, role in enumerate(options):
            mark = "✅" if role.casefold() in selected else "⬜"
            rows.append([ActionButton(label=f"{mark} {role}", callback_data=f"role_toggle:{idx}")])
    return rows


def _visa_buttons(lang: Lang) -> list[list[ActionButton]]:
    return [
        [ActionButton(label=t(lang, "btn_visa_no"), callback_data="visa:no")],
        [ActionButton(label=t(lang, "btn_visa_yes"), callback_data="visa:yes")],
    ]


def _dealbreaker_buttons(lang: Lang) -> list[list[ActionButton]]:
    return [
        [ActionButton(label=t(lang, "btn_deal_nosales"), callback_data="deal:nosales")],
        [ActionButton(label=t(lang, "btn_deal_skip"), callback_data="deal:skip")],
    ]


def _skip_reason_buttons(job_id: int, lang: Lang) -> list[list[ActionButton]]:
    return [
        [ActionButton(label=t(lang, "btn_reason_domain"), callback_data=f"skip_reason:domain:{job_id}")],
        [ActionButton(label=t(lang, "btn_reason_senior"), callback_data=f"skip_reason:senior:{job_id}")],
        [ActionButton(label=t(lang, "btn_reason_location"), callback_data=f"skip_reason:location:{job_id}")],
        [ActionButton(label=t(lang, "btn_more"), callback_data=f"more:{job_id}")],
    ]


class WhatsAppBotService:
    """WhatsApp Cloud API webhook processor + Graph API client."""

    def __init__(
        self,
        db: Database,
        ai: AIClient,
        settings: Settings,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.db = db
        self.ai = ai
        self.settings = settings
        self.core = AgentCore(db=db, ai=ai, settings=settings)
        self._transport = transport
        self._seen_msg_ids: OrderedDict[str, None] = OrderedDict()
        self._pending_choices: dict[str, dict[str, str]] = {}
        # Users with a match search in flight: repeated "next" taps while the ranker /
        # Gemini judge runs would otherwise rank the same unseen pool and repeat a job.
        self._matching_users: set[int] = set()

    def _is_duplicate(self, msg_id: str) -> bool:
        if not msg_id:
            return False
        if msg_id in self._seen_msg_ids:
            return True
        self._seen_msg_ids[msg_id] = None
        while len(self._seen_msg_ids) > _SEEN_CACHE_MAX:
            self._seen_msg_ids.popitem(last=False)
        return False

    def _messages_url(self) -> str:
        ver = (self.settings.whatsapp_api_version or "v21.0").strip()
        pid = self.settings.whatsapp_phone_number_id.strip()
        return f"{_GRAPH_BASE}/{ver}/{pid}/messages"

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.whatsapp_access_token.strip()}",
            "Content-Type": "application/json",
        }

    async def send_payload(self, payload: dict[str, Any]) -> None:
        if not self.settings.has_whatsapp:
            return
        async with httpx.AsyncClient(timeout=15.0, transport=self._transport) as client:
            resp = await client.post(self._messages_url(), json=payload, headers=self._auth_headers())
            if resp.status_code >= 400:
                logger.warning("WhatsApp send failed HTTP %s: %s", resp.status_code, resp.text[:250])

    async def send_reply(self, to: str, reply: BotReply, lang: Lang = "id") -> None:
        outbox = _BRIDGE_OUTBOX.get()
        if outbox is not None:
            outbox.append(reply)
            return
        for payload in build_wa_payloads(to, reply, lang=lang):
            await self.send_payload(payload)

    async def send_text(self, to: str, text_html: str, *, parse_html: bool = True, lang: Lang = "id") -> None:
        await self.send_reply(to, BotReply(text_html=text_html, parse_html=parse_html), lang=lang)

    async def mark_as_read(self, message_id: str) -> None:
        if not message_id or not self.settings.has_whatsapp:
            return
        try:
            async with httpx.AsyncClient(timeout=8.0, transport=self._transport) as client:
                await client.post(
                    self._messages_url(),
                    json={"messaging_product": "whatsapp", "status": "read", "message_id": message_id},
                    headers=self._auth_headers(),
                )
        except Exception:
            pass

    async def download_media(self, media_id: str) -> tuple[bytes, str]:
        """2-step Meta Graph Media download returning ``(bytes, mime_type)``."""
        ver = (self.settings.whatsapp_api_version or "v21.0").strip()
        headers = {"Authorization": f"Bearer {self.settings.whatsapp_access_token.strip()}"}
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True, transport=self._transport) as client:
            meta = await client.get(f"{_GRAPH_BASE}/{ver}/{media_id}", headers=headers)
            meta.raise_for_status()
            info = meta.json()
            media_url = str(info.get("url") or "").strip()
            mime_type = str(info.get("mime_type") or "").split(";")[0].strip().lower()
            if not media_url:
                raise RuntimeError("Missing media download URL from Meta Graph API")
            file_size = info.get("file_size")
            if isinstance(file_size, int) and file_size > MAX_CV_BYTES:
                raise CVValidationError("too_large", "CV file exceeds 5 MB limit")
            blob = await client.get(media_url, headers=headers)
            blob.raise_for_status()
            if len(blob.content) > MAX_CV_BYTES:
                raise CVValidationError("too_large", "CV file exceeds 5 MB limit")
            return blob.content, mime_type

    async def _handle_media_message(self, user: User, msg: dict[str, Any]) -> None:
        lang = lang_of(user)
        to = user.channel_user_id
        msg_type = msg.get("type")
        media_obj = msg.get(msg_type) or {}
        if not isinstance(media_obj, dict) or not media_obj.get("id"):
            return

        media_id = str(media_obj["id"])
        mime_type = str(media_obj.get("mime_type") or "").split(";")[0].strip().lower()
        filename = str(media_obj.get("filename") or "").strip()
        if not filename:
            ext = _MIME_TO_EXT.get(mime_type, ".jpg" if msg_type == "image" else ".pdf")
            filename = f"cv_upload{ext}"

        if Path(filename).suffix.lower() not in SUPPORTED_EXTS:
            await self.send_text(to, t(lang, "cv_err_unsupported_type"), lang=lang)
            return

        if _BRIDGE_OUTBOX.get() is None:
            await self.send_text(to, t(lang, "reading_cv"), parse_html=False, lang=lang)
        try:
            file_bytes, downloaded_mime = await self.download_media(media_id)
            if "." not in filename and downloaded_mime in _MIME_TO_EXT:
                filename = f"{filename}{_MIME_TO_EXT[downloaded_mime]}"
            structured, _ = await asyncio.to_thread(self.core.handle_cv_bytes, user, filename, file_bytes)
        except CVValidationError as exc:
            await self.send_text(to, t(lang, f"cv_err_{exc.code}"), lang=lang)
            return
        except Exception:
            logger.exception("WhatsApp CV processing failed for user %s", user.id)
            await self.send_text(to, t(lang, "cv_err_generic"), parse_html=False, lang=lang)
            return

        summary_html = format_cv_summary_html(structured, lang)
        if structured.role_options:
            summary_html = f"{summary_html}\n{t(lang, 'cv_roles_hint')}"
        await self.send_reply(
            to,
            BotReply(text_html=summary_html, buttons=_cv_confirm_buttons(lang, structured)),
            lang=lang,
        )

    async def _send_next_match(self, to: str, user: User, lang: Lang) -> None:
        matching: set[int] = getattr(self, "_matching_users", None)
        if matching is None:
            matching = self._matching_users = set()
        if user.id in matching:
            return
        matching.add(user.id)
        try:
            _, reply = await asyncio.to_thread(self.core.find_next_match_reply, user)
            await self.send_reply(to, reply, lang=lang)
        finally:
            matching.discard(user.id)

    async def _handle_interactive(self, user: User, data: str) -> None:
        lang = lang_of(user)
        to = user.channel_user_id

        if data.startswith("lang:"):
            choice = data[5:]
            if choice in SUPPORTED_LANGS:
                self.db.update_user(user.id, language=choice)
                await self.send_text(to, t(choice, "lang_set"), lang=choice)
            return

        if data == "cv_ok":
            if user.target_locations and user.needs_visa is not None:
                user = self.db.update_user(user.id, onboarding_step="ready")
                await self.send_text(to, t(lang, "cv_refreshed"), parse_html=False, lang=lang)
                await self._send_next_match(to, user, lang)
            else:
                self.db.update_user(user.id, onboarding_step="awaiting_location")
                await self.send_reply(
                    to,
                    BotReply(text_html=t(lang, "step2_location"), buttons=_location_buttons(lang)),
                    lang=lang,
                )
            return

        if data == "cv_edit_roles":
            self.db.update_user(user.id, onboarding_step="editing_roles")
            await self.send_text(to, t(lang, "edit_roles_prompt"), parse_html=False, lang=lang)
            return

        if data.startswith("role_toggle:"):
            raw_idx = data.split(":", 1)[1]
            cv = self.db.get_user_cv(user.id)
            if cv is None or not raw_idx.isdigit():
                return
            options = list((cv.structured.role_options or cv.structured.inferred_roles)[:5])
            idx = int(raw_idx)
            if idx >= len(options):
                return
            selected = {r.casefold() for r in cv.structured.inferred_roles if r.casefold() in {o.casefold() for o in options}}
            key = options[idx].casefold()
            if key in selected:
                if len(selected) <= 1:
                    await self.send_text(to, t(lang, "role_min_one"), parse_html=False, lang=lang)
                    return
                selected.discard(key)
            else:
                selected.add(key)
            cv.structured.role_options = options
            cv.structured.inferred_roles = [o for o in options if o.casefold() in selected]
            emb = await asyncio.to_thread(embed_cv, cv.structured, self.ai)
            self.db.upsert_user_cv(user.id, cv.filename, cv.raw_text, cv.structured, emb)
            summary_html = f"{format_cv_summary_html(cv.structured, lang)}\n{t(lang, 'cv_roles_hint')}"
            await self.send_reply(
                to,
                BotReply(text_html=summary_html, buttons=_cv_confirm_buttons(lang, cv.structured)),
                lang=lang,
            )
            return

        if data.startswith("loc:"):
            locs = [x.strip() for x in data[4:].split(",") if x.strip()]
            locs_html = escape(", ".join(locs))
            if locs and all(loc.lower() in _NO_VISA_LOCATIONS for loc in locs):
                self.db.update_user(
                    user.id, target_locations=locs, needs_visa=False, onboarding_step="awaiting_dealbreakers"
                )
                await self.send_reply(
                    to,
                    BotReply(
                        text_html=f"{t(lang, 'loc_saved', locs=locs_html)}\n\n{t(lang, 'dealbreaker_prompt')}",
                        buttons=_dealbreaker_buttons(lang),
                    ),
                    lang=lang,
                )
            else:
                self.db.update_user(user.id, target_locations=locs, onboarding_step="awaiting_visa")
                await self.send_reply(
                    to,
                    BotReply(text_html=t(lang, "loc_ack", locs=locs_html), buttons=_visa_buttons(lang)),
                    lang=lang,
                )
            return

        if data.startswith("visa:"):
            needs_visa = data == "visa:yes"
            self.db.update_user(user.id, needs_visa=needs_visa, onboarding_step="awaiting_dealbreakers")
            await self.send_reply(
                to,
                BotReply(text_html=t(lang, "dealbreaker_prompt"), buttons=_dealbreaker_buttons(lang)),
                lang=lang,
            )
            return

        if data.startswith("deal:"):
            prefix = ""
            if data == "deal:nosales":
                negs = merge_negative_keywords(user.negative_keywords, SALES_DEALBREAKER_KEYWORDS)
                user = self.db.update_user(user.id, negative_keywords=negs)
                prefix = f"{t(lang, 'deal_saved')}\n\n"
            user = self.db.update_user(user.id, onboarding_step="ready")
            await self.send_text(to, f"{prefix}{t(lang, 'all_set')}", parse_html=False, lang=lang)
            await self._send_next_match(to, user, lang)
            return

        if data.startswith("skip_reason:"):
            parts = data.split(":")
            if len(parts) != 3 or not parts[2].isdigit():
                return
            reason, job_id = parts[1], int(parts[2])
            job = self.db.get_job(job_id)
            if job is None or reason not in ("domain", "senior", "location"):
                return
            self.db.update_match_status(user.id, job_id, "dismissed")
            text = t(lang, "skip_thanks")
            if reason == "domain":
                kw = negative_keyword_from_title(job.title)
                if kw:
                    negs = merge_negative_keywords(user.negative_keywords, [kw])
                    user = self.db.update_user(user.id, negative_keywords=negs)
                    text = t(lang, "skip_learned_domain", keyword=escape(kw))
            await self.send_text(to, text, lang=lang)
            await self._send_next_match(to, user, lang)
            return

        if ":" in data:
            action, raw_id = data.split(":", 1)
            if not raw_id.isdigit():
                return
            job_id = int(raw_id)
            job = self.db.get_job(job_id)
            if job is None:
                return
            title, company = escape(job.title), escape(job.company)

            if action == "save":
                self.db.update_match_status(user.id, job_id, "saved")
                await self.send_text(to, t(lang, "saved_ack", title=title, company=company), lang=lang)
            elif action == "applied":
                self.db.update_match_status(user.id, job_id, "applied")
                await self.send_text(to, t(lang, "applied_ack", title=title, company=company), lang=lang)
            elif action == "tailor":
                cv = self.db.get_user_cv(user.id)
                if cv is None:
                    await self.send_text(to, t(lang, "upload_cv_first"), parse_html=False, lang=lang)
                    return
                if _BRIDGE_OUTBOX.get() is None:
                    await self.send_text(to, t(lang, "tailoring_wait"), parse_html=False, lang=lang)
                res = await asyncio.to_thread(tailor_cv_and_dm, user, cv, job, self.ai)
                res = vet_tailoring(user, cv, job, res)
                await self.send_text(to, format_tailoring_html(job, res, lang), lang=lang)
            elif action == "more":
                await self._send_next_match(to, user, lang)
            elif action == "skip":
                self.db.update_match_status(user.id, job_id, "dismissed")
                await self.send_reply(
                    to,
                    BotReply(text_html=t(lang, "skip_reason_prompt"), buttons=_skip_reason_buttons(job_id, lang)),
                    lang=lang,
                )

    async def _handle_text_message(self, user: User, created: bool, text: str) -> None:
        lang = lang_of(user)
        to = user.channel_user_id
        lower = text.strip().lower()

        if created or (user.onboarding_step == "awaiting_cv" and lower in _START_GREETINGS):
            name = escape(user.name or t(lang, "name_fallback"))
            await self.send_text(to, t(lang, "start_intro", name=name), lang=lang)
            return

        if user.onboarding_step == "editing_roles":
            cv = self.db.get_user_cv(user.id)
            if cv:
                roles = [r.strip() for r in text.split(",") if r.strip()][:5]
                cv.structured.inferred_roles = roles or cv.structured.inferred_roles
                cv.structured.role_options = list(cv.structured.inferred_roles)
                new_emb = await asyncio.to_thread(
                    self.ai.embed,
                    f"Roles: {', '.join(cv.structured.inferred_roles)}. Skills: {', '.join(cv.structured.skills)}",
                )
                self.db.upsert_user_cv(user.id, cv.filename, cv.raw_text, cv.structured, new_emb)
            self.db.update_user(user.id, onboarding_step="awaiting_location")
            await self.send_reply(
                to,
                BotReply(text_html=t(lang, "roles_updated"), buttons=_location_buttons(lang), parse_html=False),
                lang=lang,
            )
            return

        if user.onboarding_step == "awaiting_cv":
            await self.send_text(to, t(lang, "awaiting_cv_text"), parse_html=False, lang=lang)
            return

        replies = await asyncio.to_thread(self.core.handle_free_text, user, text)
        for reply in replies:
            await self.send_reply(to, reply, lang=lang)

    async def process_webhook_payload(self, payload: dict[str, Any]) -> int:
        """Process all inbound messages from one Meta webhook POST; returns handled message count."""
        messages = extract_wa_messages(payload)
        handled = 0
        for msg in messages:
            msg_id = str(msg.get("id") or "")
            if self._is_duplicate(msg_id):
                continue

            sender = str(msg["from"])
            sender_name = str(msg.get("_sender_name") or "")
            user, created = self.db.get_or_create_user(sender, name=sender_name, channel="whatsapp")
            if created and sender.startswith("62"):
                user = self.db.update_user(user.id, language="id")

            await self.mark_as_read(msg_id)
            msg_type = str(msg.get("type") or "")

            try:
                if msg_type in ("document", "image"):
                    await self._handle_media_message(user, msg)
                elif msg_type == "interactive":
                    inter = msg.get("interactive") or {}
                    reply_obj = inter.get("button_reply") or inter.get("list_reply") or {}
                    cb_id = str(reply_obj.get("id") or "").strip()
                    if cb_id:
                        await self._handle_interactive(user, cb_id)
                elif msg_type == "text":
                    body = str(((msg.get("text") or {}).get("body")) or "").strip()
                    if body:
                        await self._handle_text_message(user, created, body)
                handled += 1
            except Exception:
                logger.exception("Failed handling WhatsApp message %s from %s", msg_id, sender)
        return handled

    async def _handle_bridge_media(
        self,
        user: User,
        filename: str,
        media_mime: str,
        media_bytes: bytes,
    ) -> None:
        lang = lang_of(user)
        to = user.channel_user_id
        fname = (filename or "").strip()
        if not fname:
            ext = _MIME_TO_EXT.get(media_mime.split(";")[0].strip().lower(), ".pdf")
            fname = f"cv_upload{ext}"
        if Path(fname).suffix.lower() not in SUPPORTED_EXTS:
            await self.send_text(to, t(lang, "cv_err_unsupported_type"), lang=lang)
            return
        if len(media_bytes) > MAX_CV_BYTES:
            await self.send_text(to, t(lang, "cv_err_too_large"), lang=lang)
            return
        try:
            structured, _ = await asyncio.to_thread(self.core.handle_cv_bytes, user, fname, media_bytes)
        except CVValidationError as exc:
            await self.send_text(to, t(lang, f"cv_err_{exc.code}"), lang=lang)
            return
        except Exception:
            logger.exception("Baileys CV processing failed for user %s", user.id)
            await self.send_text(to, t(lang, "cv_err_generic"), parse_html=False, lang=lang)
            return

        summary_html = format_cv_summary_html(structured, lang)
        if structured.role_options:
            summary_html = f"{summary_html}\n{t(lang, 'cv_roles_hint')}"
        await self.send_reply(
            to,
            BotReply(text_html=summary_html, buttons=_cv_confirm_buttons(lang, structured)),
            lang=lang,
        )

    async def handle_bridge_message(
        self,
        *,
        message_id: str,
        sender: str,
        sender_name: str = "",
        text: str = "",
        media_filename: str = "",
        media_mime: str = "",
        media_bytes: Optional[bytes] = None,
    ) -> list[str]:
        """Handle one inbound message from the Baileys bridge and return plain WhatsApp texts."""
        if self._is_duplicate(message_id):
            return []

        clean_sender = sender.strip()
        user, created = self.db.get_or_create_user(clean_sender, name=sender_name, channel="whatsapp")
        if created and clean_sender.startswith("62"):
            user = self.db.update_user(user.id, language="id")

        outbox: list[BotReply] = []
        token = _BRIDGE_OUTBOX.set(outbox)
        try:
            if media_bytes is not None:
                await self._handle_bridge_media(user, media_filename, media_mime, media_bytes)
            else:
                clean_text = (text or "").strip()
                if not clean_text:
                    return []
                pending = self._pending_choices.get(clean_sender, {})
                if clean_text in pending:
                    cb_id = pending[clean_text]
                    await self._handle_interactive(user, cb_id)
                else:
                    await self._handle_text_message(user, created, clean_text)
        finally:
            _BRIDGE_OUTBOX.reset(token)

        refreshed = self.db.get_user(user.id) or user
        lang = lang_of(refreshed)
        texts: list[str] = []
        latest_choices: Optional[dict[str, str]] = None
        for reply in outbox:
            rendered, choices = format_wa_bridge_text(reply, lang=lang)
            if rendered:
                texts.append(rendered)
            if choices:
                latest_choices = choices
        if latest_choices is not None:
            self._pending_choices[clean_sender] = latest_choices
        elif outbox and text.strip() not in self._pending_choices.get(clean_sender, {}):
            # Keep pending choices only when the latest response offered options; clear on plain chat if none.
            self._pending_choices.pop(clean_sender, None)
        return texts
