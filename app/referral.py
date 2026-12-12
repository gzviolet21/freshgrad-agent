"""Referral + signup-source deep links for the Telegram bot.

Telegram only passes one `/start` parameter (max 64 chars, ``A-Za-z0-9_-``), so a link
carries either a referrer or a marketing source, never both:

- ``t.me/<bot>?start=ref_AB12CD``  -> referred by the user whose referral code is AB12CD
- ``t.me/<bot>?start=AB12CD``      -> same (legacy /invite links, before the ``ref_`` prefix)
- ``t.me/<bot>?start=src_tiktok``  -> came from a promo channel (TikTok, a campus group...)

Signups that came through a friend's link are stored with source ``referral``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlencode

REF_PREFIX = "ref_"
SRC_PREFIX = "src_"
REFERRAL_SOURCE = "referral"

_CODE_RE = re.compile(r"^[A-Z0-9]{4,12}$")
_SOURCE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


@dataclass(frozen=True)
class StartPayload:
    referral_code: Optional[str] = None
    source: Optional[str] = None


def parse_start_payload(arg: Optional[str]) -> StartPayload:
    """Read a `/start` deep-link parameter. Anything unrecognised is ignored."""
    raw = (arg or "").strip()
    if not raw:
        return StartPayload()
    lowered = raw.lower()
    if lowered.startswith(SRC_PREFIX):
        source = lowered[len(SRC_PREFIX):]
        return StartPayload(source=source) if _SOURCE_RE.match(source) else StartPayload()
    code = raw[len(REF_PREFIX):] if lowered.startswith(REF_PREFIX) else raw
    code = code.upper()
    if _CODE_RE.match(code):
        return StartPayload(referral_code=code, source=REFERRAL_SOURCE)
    return StartPayload()


def referral_link(bot_username: str, referral_code: str) -> str:
    return f"https://t.me/{bot_username}?start={REF_PREFIX}{referral_code}"


def source_link(bot_username: str, source: str) -> str:
    return f"https://t.me/{bot_username}?start={SRC_PREFIX}{source}"


def telegram_share_url(link: str, text: str) -> str:
    """Telegram's share sheet: lets the user pick any chat or group and sends link + text."""
    return "https://t.me/share/url?" + urlencode({"url": link, "text": text})
