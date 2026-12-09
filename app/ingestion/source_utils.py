"""Small helpers shared by the keyed / quota-limited job sources.

Active Jobs DB (RapidAPI), Fantastic.jobs, Jooble and SmartRecruiters all need the
same three things: "is this API key really set?", a cheap pre-filter that drops
interns / seniors / 3+ YOE postings before they reach the classifier, and an
Indonesia location check.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from app.ai.classifier import _INTERN_TITLE_RE, _SENIOR_TITLE_RE, required_yoe_from_text

FRESH_GRAD_MAX_YOE = 2

_ID_LOC_RE = re.compile(
    r"\b(indonesia|idn|jakarta|jabodetabek|bogor|depok|tangerang|tangsel|bekasi|bsd|serpong|cikarang|"
    r"karawaci|karawang|cilegon|serang|purwakarta|bandung|cimahi|cirebon|subang|garut|tasikmalaya|"
    r"sukabumi|sumedang|jawa\s+barat|west\s+java|surabaya|sidoarjo|gresik|pasuruan|mojokerto|kediri|"
    r"jember|banyuwangi|malang|jawa\s+timur|east\s+java|semarang|salatiga|kudus|pekalongan|tegal|"
    r"purwokerto|magelang|cilacap|jawa\s+tengah|central\s+java|"
    r"yogyakarta|jogja|yogya|diy|sleman|bantul|kulon\s+progo|gunungkidul|"
    r"solo|surakarta|soloraya|sukoharjo|karanganyar|boyolali|klaten|sragen|wonogiri|"
    r"medan|pekanbaru|riau|padang|palembang|lampung|jambi|bengkulu|aceh|batam|sumatera|sumatra|"
    r"makassar|manado|kendari|palu|morowali|sulawesi|balikpapan|samarinda|banjarmasin|pontianak|"
    r"kalimantan|bali|denpasar|kuta|ubud|gianyar|lombok|mataram|kupang|ntb|ntt)\b",
    re.IGNORECASE,
)
_MT_TITLE_RE = re.compile(r"management\s+trainee", re.IGNORECASE)


def api_key_is_set(value: Optional[str]) -> bool:
    """True when an env-provided key is non-empty and not a ``your_...`` placeholder."""
    key = (value or "").strip()
    return bool(key) and not key.lower().startswith("your_")


def is_indonesia_location(text: str) -> bool:
    return bool(_ID_LOC_RE.search(text or ""))


def title_is_excluded(title: str) -> bool:
    """Intern / magang and senior / lead / manager titles never reach users."""
    if not title:
        return True
    if _INTERN_TITLE_RE.search(title):
        return True
    return bool(_SENIOR_TITLE_RE.search(title)) and not _MT_TITLE_RE.search(title)


def passes_fresh_grad_prefilter(title: str, text: str = "") -> bool:
    """Cheap pre-classifier gate: no intern/senior title and no stated requirement above 2 years."""
    if title_is_excluded(title):
        return False
    required = required_yoe_from_text(f"{title}\n{text or ''}")
    return required is None or required <= FRESH_GRAD_MAX_YOE


def parse_iso_datetime(value: Any) -> Optional[datetime]:
    """Parse ISO-8601 strings (``Z`` or offset, date-only too) into an aware UTC datetime."""
    if not value or not isinstance(value, str):
        return None
    raw = value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        try:
            dt = datetime.fromisoformat(raw[:19])
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def source_is_due(
    last_run: Optional[datetime],
    interval_hours: float,
    now: Optional[datetime] = None,
) -> bool:
    """True when a quota-limited source may run again (never ran, or its cooldown has passed)."""
    if last_run is None or interval_hours <= 0:
        return True
    ref = now or datetime.now(timezone.utc)
    if last_run.tzinfo is None:
        last_run = last_run.replace(tzinfo=timezone.utc)
    return ref - last_run >= timedelta(hours=interval_hours)


# Words that narrow a board search without naming the job ("People Development Staff" finds
# far less than "People Development" on Kalibrr / Karirhub / Jooble / LinkedIn).
_DEMAND_FILLER = frozenset(
    {"junior", "jr", "jr.", "staff", "graduate", "fresh", "entry", "level", "entry-level", "associate"}
)


def demand_search_terms(roles: Iterable[str], limit: int = 8) -> list[str]:
    """Board search keywords from users' confirmed CV roles, most-demanded first.

    Drops seniority/filler words and duplicates; keeps "Management Trainee" style phrases whole.
    """
    terms: list[str] = []
    seen: set[str] = set()
    for role in roles:
        words = [w for w in " ".join(str(role).split()).split(" ") if w and w.lower() not in _DEMAND_FILLER]
        term = " ".join(words).strip(" -/,")
        key = term.lower()
        if len(term) < 3 or key in seen:
            continue
        seen.add(key)
        terms.append(term)
        if len(terms) >= limit:
            break
    return terms
