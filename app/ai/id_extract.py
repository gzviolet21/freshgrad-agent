"""Indonesian salary & application-deadline extraction from free-text job descriptions.

Many JSearch (Google for Jobs Indonesia) and synthesized Dealls descriptions bury the pay
range and closing date in prose, e.g. ``Gaji: Rp 6.000.000 - Rp 9.000.000``, ``IDR 8jt``,
``6-8 juta/bulan``, ``Batas lamaran: 20 Desember 2026`` or ``apply before 15/01/2027``.
These helpers normalize them into ``Job.salary_text`` / ``Job.deadline_at`` so match cards
show pay and the 48h deadline reminders fire. They never overwrite structured board data.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from app.models import Job

WIB = timezone(timedelta(hours=7))  # Asia/Jakarta, no DST

# --------------------------------------------------------------------------- salary


def format_idr(amount: float) -> str:
    """Render 6000000 as ``Rp 6.000.000`` (Indonesian thousands separator)."""
    return "Rp " + f"{int(amount):,}".replace(",", ".")


def format_salary_range(
    minimum: Any, maximum: Any, currency: str = "IDR", interval: str = "month"
) -> str:
    """Build a display salary from structured min/max fields."""
    try:
        low = float(minimum) if minimum else 0.0
        high = float(maximum) if maximum else 0.0
    except (TypeError, ValueError):
        return ""
    if low <= 0 and high <= 0:
        return ""

    period = f"/{interval}" if interval else ""
    if (currency or "IDR").upper() == "IDR":
        if low > 0 and high > low:
            return f"{format_idr(low)} – {format_idr(high)}{period}"
        return f"{format_idr(high or low)}{period}"

    cur = (currency or "").upper()
    if low > 0 and high > low:
        return f"{cur} {int(low):,} – {int(high):,}{period}".strip()
    return f"{cur} {int(high or low):,}{period}".strip()


_NUM = r"\d{1,3}(?:[.,]\d{3})+(?:,\d{1,2}(?!\d))?|\d+(?:[.,]\d{1,2})?"
_UNIT = r"juta|jt|million|mio|ribu|rb|k"
_CUR = r"rp\.?|idr"
_SALARY_RE = re.compile(
    rf"""
    (?<![\w.,])
    (?P<cur>{_CUR})?\s*
    (?P<a>{_NUM})(?:,-)?\s*(?P<ua>{_UNIT})?(?!\w)
    (?:
        \s*(?:-|–|—|~|s/d|s\.d\.?|sampai|hingga|to)\s*
        (?P<cur2>{_CUR})?\s*
        (?P<b>{_NUM})(?:,-)?\s*(?P<ub>{_UNIT})?(?!\w)
    )?
    (?P<tail>\s*(?:idr|rupiah)\b)?
    """,
    re.IGNORECASE | re.VERBOSE,
)
_SALARY_KEYWORD_RE = re.compile(
    r"\b(gaji|salary|upah|take[- ]home[- ]pay|thp|kompensasi|penghasilan|pay range|remunerasi)\b",
    re.IGNORECASE,
)
_UNIT_MULTIPLIER = {
    "juta": 1_000_000, "jt": 1_000_000, "million": 1_000_000, "mio": 1_000_000,
    "ribu": 1_000, "rb": 1_000, "k": 1_000,
}
_YEARLY_RE = re.compile(r"^\W{0,3}(?:per\s+|/\s*|a\s+)?(?:tahun|thn|year|yr|annum|annually)\b", re.IGNORECASE)

_MONTHLY_BOUNDS = (1_000_000, 200_000_000)
_YEARLY_BOUNDS = (12_000_000, 2_400_000_000)


def _parse_amount(raw: str, unit: Optional[str]) -> Optional[float]:
    if unit:
        if re.fullmatch(r"\d+[.,]\d{1,2}", raw):  # "6,5 juta", "5.5jt" → decimal
            value = float(raw.replace(",", "."))
        else:  # "1.500 rb" → grouped thousands
            value = float(re.sub(r"[.,]", "", raw))
        return value * _UNIT_MULTIPLIER[unit.lower()]
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+(?:,\d{1,2})?", raw):
        integer = re.sub(r",\d{1,2}$", "", raw) if re.search(r"[.]\d{3}", raw) else raw
        return float(re.sub(r"[.,]", "", integer))
    if re.fullmatch(r"\d+", raw):
        return float(raw)
    return None  # bare decimals like "6.5" without a unit are not salaries


def extract_salary_text(text: str) -> str:
    """Return a normalized ``Rp X – Rp Y/month`` string for the first plausible IDR salary."""
    if not text:
        return ""
    for m in _SALARY_RE.finditer(text):
        has_currency = bool(m.group("cur") or m.group("cur2") or m.group("tail"))
        unit_a, unit_b = m.group("ua"), m.group("ub")
        # "6-8 juta": the trailing unit applies to both ends.
        if unit_b and not unit_a and m.group("b"):
            unit_a = unit_b
        units = {u.lower() for u in (unit_a, unit_b) if u}
        idr_unit = bool(units & {"juta", "jt"})
        context = text[max(0, m.start() - 40) : m.start()]
        if not (has_currency or idr_unit or _SALARY_KEYWORD_RE.search(context)):
            continue

        low = _parse_amount(m.group("a"), unit_a)
        high = _parse_amount(m.group("b"), unit_b) if m.group("b") else None
        if low is None or (m.group("b") and high is None):
            continue

        yearly = bool(_YEARLY_RE.search(text[m.end() : m.end() + 20]))
        lo_bound, hi_bound = _YEARLY_BOUNDS if yearly else _MONTHLY_BOUNDS
        if high is not None and high < low:
            low, high = high, low
        values = [v for v in (low, high) if v is not None]
        if not all(lo_bound <= v <= hi_bound for v in values):
            continue
        return format_salary_range(low, high or low, "IDR", "year" if yearly else "month")
    return ""


# --------------------------------------------------------------------------- deadline

_MONTHS = {
    "januari": 1, "january": 1, "jan": 1,
    "februari": 2, "pebruari": 2, "february": 2, "feb": 2, "peb": 2,
    "maret": 3, "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "mei": 5, "may": 5,
    "juni": 6, "june": 6, "jun": 6,
    "juli": 7, "july": 7, "jul": 7,
    "agustus": 8, "august": 8, "agu": 8, "agt": 8, "ags": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "oktober": 10, "october": 10, "okt": 10, "oct": 10,
    "november": 11, "nopember": 11, "nov": 11, "nop": 11,
    "desember": 12, "december": 12, "des": 12, "dec": 12,
}
_MONTH_ALT = "|".join(sorted(_MONTHS, key=len, reverse=True))

_TRIGGER = (
    r"batas\s+(?:akhir\s+|waktu\s+)?(?:lamaran|pendaftaran|pengiriman(?:\s+(?:lamaran|cv|berkas))?|apply)"
    r"|(?:lowongan|pendaftaran|lamaran)\s+(?:ini\s+)?(?:ditutup|berlaku|dibuka)\s+(?:sampai|hingga|s/d|s\.d\.?)?"
    r"|ditutup|tutup\s+pada|paling\s+lambat|terakhir\s+(?:pendaftaran|lamaran|pengiriman)"
    r"|deadline|closing\s+date|close[sd]?\s+on|apply\s+(?:before|by)|submit\s+(?:before|by)"
    r"|applications?\s+(?:close[sd]?|deadline|due)(?:\s+on)?|last\s+day\s+to\s+apply"
)
_DATE = (
    rf"(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?[\s\-]+(?P<m1>{_MONTH_ALT})\.?(?:[\s\-,]+(?P<y1>\d{{4}}))?"
    rf"|(?P<m2>{_MONTH_ALT})\.?\s+(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(?P<y2>\d{{4}}))?"
    r"|(?P<y3>\d{4})-(?P<m3>\d{1,2})-(?P<d3>\d{1,2})"
    r"|(?P<d4>\d{1,2})[/.\-](?P<m4>\d{1,2})[/.\-](?P<y4>\d{4}|\d{2})"
)
_DEADLINE_RE = re.compile(
    rf"\b(?:{_TRIGGER})\b[^\n\d]{{0,40}}?(?<![\w])(?:{_DATE})(?!\w)",
    re.IGNORECASE,
)


def _to_deadline(year: Optional[int], month: int, day: int, now: datetime) -> Optional[datetime]:
    if year is not None and year < 100:
        year += 2000
    candidate_year = year if year is not None else now.astimezone(WIB).year
    try:
        local = datetime(candidate_year, month, day, 23, 59, 59, tzinfo=WIB)
    except ValueError:
        return None
    if year is None and local < now - timedelta(days=1):
        try:  # "ditutup 5 Januari" seen in December → next year
            local = local.replace(year=candidate_year + 1)
        except ValueError:
            return None
    deadline = local.astimezone(timezone.utc)
    if deadline > now + timedelta(days=366) or deadline < now - timedelta(days=366):
        return None
    return deadline


def extract_deadline(text: str, now: Optional[datetime] = None) -> Optional[datetime]:
    """Find an application deadline (end of day, WIB) announced by an ID/EN trigger phrase."""
    if not text:
        return None
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    for m in _DEADLINE_RE.finditer(text):
        g = m.groupdict()
        if g["m1"]:
            y, mo, d = g["y1"], _MONTHS[g["m1"].lower()], g["d1"]
        elif g["m2"]:
            y, mo, d = g["y2"], _MONTHS[g["m2"].lower()], g["d2"]
        elif g["y3"]:
            y, mo, d = g["y3"], int(g["m3"]), g["d3"]
        else:  # Indonesia writes numeric dates day-first
            y, mo, d = g["y4"], int(g["m4"]), g["d4"]
        deadline = _to_deadline(int(y) if y else None, mo, int(d), now)
        if deadline is not None:
            return deadline
    return None


def fill_salary_and_deadline(job: Job, now: Optional[datetime] = None) -> Job:
    """Populate missing ``salary_text``, ``deadline_at``, ``work_mode``, ``industry``, and HR email."""
    text = job.description_text or ""
    if not job.salary_text:
        job.salary_text = extract_salary_text(text)
    if job.deadline_at is None:
        job.deadline_at = extract_deadline(text, now=now)
    if not job.recruiter_contact:
        email = extract_hr_email(text)
        if email:
            job.recruiter_contact = email
    if not job.work_mode:
        job.work_mode = extract_work_mode(text, is_remote=job.is_remote)
    if not job.industry:
        job.industry = classify_industry(job.title, job.company, job.company_summary, text)
    return job


# --------------------------------------------------------------------------- work mode, industry & salary IDR

INDUSTRY_OPTIONS: tuple[str, ...] = (
    "Tech & Startup",
    "Banking & Fintech",
    "FMCG & Retail",
    "Manufacturing & Engineering",
    "Energy & Mining",
    "Healthcare & Pharma",
    "Consulting & Agency",
    "Logistics & Supply Chain",
    "BUMN & Government",
    "Media, Education & Hospitality",
)

_HYBRID_RE = re.compile(
    r"\bhybrid\b|wfh\s*[/&]\s*wfo|wfo\s*[/&]\s*wfh|work\s+from\s+home\s*(?:and|&|/)\s*office",
    re.IGNORECASE,
)
_REMOTE_RE = re.compile(
    r"\b(?:fully\s+remote|remote\s+work|work\s+from\s+home|work\s+from\s+anywhere|\bwfh\b|\bwfa\b|kerja\s+remote)\b",
    re.IGNORECASE,
)


def extract_work_mode(text: str, *, is_remote: bool = False) -> str:
    """Infer ``'hybrid'``, ``'remote'``, or ``'onsite'`` from JD text and the ``is_remote`` flag."""
    raw = text or ""
    if _HYBRID_RE.search(raw):
        return "hybrid"
    if is_remote or _REMOTE_RE.search(raw):
        return "remote"
    return "onsite"


_IDR_CHECK_RE = re.compile(r"\b(?:rp\.?|idr|rupiah|juta|jt)\b", re.IGNORECASE)
_FOREIGN_CUR_RE = re.compile(r"\b(?:usd|sgd|myr|rm|eur|gbp|aud|\$)\b", re.IGNORECASE)


def parse_salary_monthly_idr(salary_text: str) -> tuple[Optional[int], Optional[int]]:
    """Parse monthly IDR ``(min_idr, max_idr)`` from formatted or raw ``salary_text``."""
    raw = (salary_text or "").strip()
    if not raw:
        return None, None
    if _FOREIGN_CUR_RE.search(raw) and not _IDR_CHECK_RE.search(raw):
        return None, None

    yearly = bool(re.search(r"/\s*(?:year|yr|tahun|thn)\b|\bper\s+(?:year|tahun)\b|\bannum\b", raw, re.I))
    m = _SALARY_RE.search(raw)
    if not m:
        return None, None

    unit_a, unit_b = m.group("ua"), m.group("ub")
    if unit_b and not unit_a and m.group("b"):
        unit_a = unit_b
    low = _parse_amount(m.group("a"), unit_a)
    high = _parse_amount(m.group("b"), unit_b) if m.group("b") else None
    if low is None:
        return None, None
    if high is not None and high < low:
        low, high = high, low

    if yearly:
        low /= 12.0
        if high is not None:
            high /= 12.0

    lo_int = int(round(low))
    hi_int = int(round(high)) if high is not None else lo_int
    if lo_int < 500_000 or hi_int > 250_000_000:
        return None, None
    return lo_int, hi_int


_INDUSTRY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "BUMN & Government",
        re.compile(
            r"\b(?:bumn|persero|pertamina|pln|telkom\s+indonesia|kai|pelindo|wika|wijaya\s+karya|"
            r"adhi\s+karya|hutama\s+karya|pupuk\s+indonesia|len\s+industri|injourney|"
            r"angkasapura|angkasa\s+pura|jasa\s+marga|kementerian|cpns|asn)\b",
            re.I,
        ),
    ),
    (
        "Banking & Fintech",
        re.compile(
            r"\b(?:bank|banking|perbankan|fintech|multifinance|perusahaan\s+asuransi|(?<!health\s)insurance|leasing|"
            r"securities|sekuritas|investment|wealth\s+management|credit\s+analyst|"
            r"bca|bri|bni|mandiri|cimb|danamon|permata|btn|btpn|ocbc|uob|hsbc|dbs|"
            r"ovo|gopay|dana|kredivo|akulaku|xendit|midtrans|bibit|ajaib|flip|jago)\b",
            re.I,
        ),
    ),
    (
        "Healthcare & Pharma",
        re.compile(
            r"\b(?:hospital|rumah\s+sakit|klinik|clinic|pharma|farmasi|apoteker|medical|"
            r"healthcare|kesehatan|biotech|laboratory|alkes|halodoc|alodokter|"
            r"kalbe|sanbe|dexa|kimia\s+farma|siloam|hermina|mitra\s+keluarga|prodia)\b",
            re.I,
        ),
    ),
    (
        "Energy & Mining",
        re.compile(
            r"\b(?:mining|pertambangan|tambang|oil\s*(?:and|&)?\s*gas|migas|petrochemical|"
            r"geothermal|nickel|coal|smelter|renewable\s+energy|power\s+plant|"
            r"freeport|adaro|vale|antam|bukit\s+asam|medco|chevron|bp\s+indonesia|"
            r"schlumberger|halliburton|chandra\s+asri)\b",
            re.I,
        ),
    ),
    (
        "Logistics & Supply Chain",
        re.compile(
            r"\b(?:logistics|logistik|supply\s+chain|freight|shipping|forwarding|"
            r"warehouse|pergudangan|courier|ekspedisi|fleet|cargo|port|pelabuhan|"
            r"jne|j&t|sicepat|anteraja|lalamove|maersk|dhl|fedex|samudera|meratus|ninja\s+xpress)\b",
            re.I,
        ),
    ),
    (
        "FMCG & Retail",
        re.compile(
            r"\b(?:fmcg|consumer\s+goods|retail|ritel|e-?commerce\s+brand|food\s*(?:and|&)\s*beverage|"
            r"f&b|apparel|fashion|cosmetics|skincare|beauty|supermarket|minimarket|grocery|e-?grocery|"
            r"unilever|indofood|wings|mayora|nestle|danone|p&g|loreal|garudafood|"
            r"kalbe\s+nutritionals|alfamart|indomaret|map\b|erajaya|fore\s+coffee|kopi\s+kenangan|segari|sayurbox)\b",
            re.I,
        ),
    ),
    (
        "Manufacturing & Engineering",
        re.compile(
            r"\b(?:manufactur(?:ing|e)?|manufaktur|pabrik|factory|plant|automotive|otomotif|"
            r"textile|tekstil|garment|packaging|chemicals?|elektronik|industrial|konstruksi|"
            r"construction|epc|astra|denso|yamaha|honda|toyota|suzuki|bosch|siemens|"
            r"schneider|panasonic|samsung\s+electronics|sritex|pan\s+brothers)\b",
            re.I,
        ),
    ),
    (
        "Consulting & Agency",
        re.compile(
            r"\b(?:consulting|konsultan|advisory|audit\s+firm|kap\b|tax\s+consultant|"
            r"creative\s+agency|digital\s+agency|advertising\s+agency|pr\s+agency|headhunter|"
            r"mckinsey|bcg|bain|deloitte|pwc|kpmg|ey\b|accenture|rsm|bdo|mazars)\b",
            re.I,
        ),
    ),
    (
        "Media, Education & Hospitality",
        re.compile(
            r"\b(?:publishing|broadcast(?:ing)?|journalism|newsroom|television|edtech|lembaga\s+pendidikan|"
            r"bimbel|hospitality|hotel|resort|tourism|pariwisata|airline|travel\s+agency|"
            r"kompas|gramedia|ruangguru|zenius|traveloka|tiket\.com|accor|marriott|hilton|"
            r"mnc\s+media|emtek|detik|tempo)\b",
            re.I,
        ),
    ),
    (
        "Tech & Startup",
        re.compile(
            r"\b(?:software|saas|it\s+(?:company|services|solutions)|cloud|startup|tech|"
            r"digital\s+platform|e-?commerce|marketplace|artificial\s+intelligence|data\s+platform|"
            r"goto|gojek|tokopedia|shopee|bukalapak|blibli|lazada|grab|mekari|kargo|sirclo|"
            r"jubelio|qiscus|kata\.ai|xurya|efishery)\b",
            re.I,
        ),
    ),
)


def classify_industry(
    title: str,
    company: str = "",
    company_summary: str = "",
    description: str = "",
) -> str:
    """Classify a job into one of the 10 canonical ``INDUSTRY_OPTIONS`` (or ``""``)."""
    company_ctx = " ".join(p for p in (company, company_summary) if p).strip()
    if company_ctx:
        for name, pattern in _INDUSTRY_RULES:
            if pattern.search(company_ctx):
                return name
    haystack = " ".join(p for p in (title, (description or "")[:800]) if p).strip()
    if not haystack:
        return ""
    for name, pattern in _INDUSTRY_RULES:
        if pattern.search(haystack):
            return name
    return ""


# --------------------------------------------------------------------------- HR email & subject


_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_IGNORED_EMAIL_PREFIXES = ("noreply", "no-reply", "donotreply", "mailer-daemon", "support", "privacy", "abuse")
_IGNORED_EMAIL_DOMAINS = {"example.com", "sentry.io", "w3.org", "schema.org", "unit.uns.ac.id"}
_HR_EMAIL_HINTS = (
    "hr", "hrd", "recruit", "career", "karir", "talent", "people", "jobs", "hiring", "hc", "personalia",
)
_SUBJECT_HINT_RE = re.compile(
    r"(?:dengan\s+subje[ck]t?|subje[ck]t?)\s*(?:email)?\s*[:\-]\s*[\"“']?([^\n\"”'<>]{3,80})",
    re.IGNORECASE,
)


def extract_hr_email(text: str) -> str:
    """Find an HR/recruitment email address in JD prose, preferring HR-specific inboxes."""
    if not text:
        return ""
    candidates: list[str] = []
    for m in _EMAIL_RE.finditer(text):
        email = m.group(1).strip().rstrip(".,;:)")
        local, _, domain = email.lower().partition("@")
        if any(local.startswith(p) for p in _IGNORED_EMAIL_PREFIXES):
            continue
        if domain in _IGNORED_EMAIL_DOMAINS:
            continue
        if email not in candidates:
            candidates.append(email)
    if not candidates:
        return ""
    for email in candidates:
        local = email.lower().partition("@")[0]
        if any(h in local for h in _HR_EMAIL_HINTS):
            return email
    return candidates[0]


def extract_email_subject_hint(text: str) -> str:
    """Extract an employer-requested email subject format (e.g. ``Subjek: HR_Nama``)."""
    if not text:
        return ""
    m = _SUBJECT_HINT_RE.search(text)
    if not m:
        return ""
    hint = m.group(1).strip().rstrip(".,;:!?\"”'")
    return hint[:80].strip()
