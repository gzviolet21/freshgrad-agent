from __future__ import annotations

import functools
import hashlib
import json
import re
import threading
import time
import weakref
from collections import OrderedDict

from pydantic import BaseModel, Field

from app.ai.client import AIClient, cosine_similarity
from app.ai.cv_parser import find_known_skills
from app.ai.eligibility import check_eligibility
from app.ai.id_extract import classify_industry, parse_salary_monthly_idr
from app.i18n import DEFAULT_LANG, Lang, lang_of, t
from app.ingestion.dedup import normalize_company, normalize_title
from app.models import Job, TailoringResult, User, UserCV, is_placeholder_company


_SOLO_JOGJA_ALIASES: list[str] = [
    "solo",
    "surakarta",
    "soloraya",
    "sukoharjo",
    "karanganyar",
    "boyolali",
    "klaten",
    "sragen",
    "wonogiri",
    "yogyakarta",
    "jogja",
    "yogya",
    "diy",
    "daerah istimewa yogyakarta",
    "sleman",
    "bantul",
    "kulon progo",
    "gunungkidul",
]

_BANDUNG_JABAR_ALIASES: list[str] = [
    "bandung", "cimahi", "sumedang", "jatinangor", "garut", "tasikmalaya", "cirebon",
    "sukabumi", "purwakarta", "subang", "indramayu", "jawa barat", "west java",
]

_SEMARANG_JATENG_ALIASES: list[str] = [
    "semarang", "ungaran", "salatiga", "kudus", "pati", "jepara", "pekalongan",
    "tegal", "purwokerto", "banyumas", "magelang", "cilacap", "jawa tengah", "central java",
]

_SURABAYA_JATIM_ALIASES: list[str] = [
    "surabaya", "sidoarjo", "gresik", "malang", "pasuruan", "mojokerto", "kediri",
    "banyuwangi", "jember", "madiun", "jawa timur", "east java",
]

_BALI_NUSRA_ALIASES: list[str] = [
    "bali", "denpasar", "badung", "kuta", "ubud", "gianyar", "tabanan",
    "lombok", "mataram", "ntb", "kupang", "ntt", "labuan bajo", "nusa tenggara",
]

_SUMATERA_ALIASES: list[str] = [
    "medan", "deli serdang", "sumatera utara", "north sumatra",
    "batam", "kepulauan riau", "tanjung pinang", "pekanbaru", "riau", "dumai",
    "padang", "sumatera barat", "palembang", "sumatera selatan",
    "lampung", "bandar lampung", "jambi", "bengkulu", "aceh", "banda aceh", "pangkal pinang",
]

_KALIMANTAN_SULAWESI_ALIASES: list[str] = [
    "balikpapan", "samarinda", "kalimantan timur", "east kalimantan", "ikn", "nusantara",
    "banjarmasin", "banjarbaru", "kalimantan selatan", "pontianak", "kalimantan barat",
    "palangkaraya", "tarakan",
    "makassar", "sulawesi selatan", "manado", "sulawesi utara", "palu", "kendari",
    "gorontalo", "morowali",
]

_LOCATION_ALIASES: dict[str, list[str]] = {
    "jabodetabek": [
        "jabodetabek",
        "jakarta",
        "jakarta selatan",
        "jakarta pusat",
        "jakarta barat",
        "jakarta timur",
        "jakarta utara",
        "dki jakarta",
        "bogor",
        "depok",
        "tangerang",
        "tangerang selatan",
        "bsd",
        "serpong",
        "bekasi",
        "cikarang",
        "karawaci",
        "karawang",
        "cilegon",
        "serang",
    ],
    "bandung/jabar": _BANDUNG_JABAR_ALIASES,
    "bandung": _BANDUNG_JABAR_ALIASES,
    "jawa barat": _BANDUNG_JABAR_ALIASES,
    "solo/jogja": _SOLO_JOGJA_ALIASES,
    "solo_jogja": _SOLO_JOGJA_ALIASES,
    "solo": _SOLO_JOGJA_ALIASES,
    "jogja": _SOLO_JOGJA_ALIASES,
    "yogyakarta": _SOLO_JOGJA_ALIASES,
    "semarang/jateng": _SEMARANG_JATENG_ALIASES,
    "semarang": _SEMARANG_JATENG_ALIASES,
    "jawa tengah": _SEMARANG_JATENG_ALIASES,
    "surabaya/jatim": _SURABAYA_JATIM_ALIASES,
    "surabaya": _SURABAYA_JATIM_ALIASES,
    "jawa timur": _SURABAYA_JATIM_ALIASES,
    "bali/nusra": _BALI_NUSRA_ALIASES,
    "bali": _BALI_NUSRA_ALIASES,
    "sumatera": _SUMATERA_ALIASES,
    "kalimantan/sulawesi": _KALIMANTAN_SULAWESI_ALIASES,
    "indonesia": [
        "indonesia",
        "jabodetabek",
        "jakarta",
        "bogor",
        "depok",
        "tangerang",
        "bekasi",
        "bsd",
        "serpong",
        "cikarang",
        "karawang",
        "cilegon",
        "serang",
        *_BANDUNG_JABAR_ALIASES,
        *_SEMARANG_JATENG_ALIASES,
        *_SURABAYA_JATIM_ALIASES,
        *_SOLO_JOGJA_ALIASES,
        *_BALI_NUSRA_ALIASES,
        *_SUMATERA_ALIASES,
        *_KALIMANTAN_SULAWESI_ALIASES,
        "id",
    ],
    "singapore": ["singapore", "sg"],
    "malaysia": ["malaysia", "kuala lumpur", "penang", "cyberjaya", "kl", "my"],
    "sea": ["indonesia", "jabodetabek", "jakarta", "singapore", "malaysia", "kuala lumpur", "sea", "southeast asia"],
    "remote": ["remote"],
}


def _location_matches(user: User, job: Job) -> bool:
    if not user.target_locations:
        return True
    job_loc = f"{job.location} {job.country}".lower()
    if job.is_remote and any("remote" in loc.lower() for loc in user.target_locations):
        return True

    for target in user.target_locations:
        t = target.lower().strip()
        if t in ("any", "all", "sea", "all sea"):
            return True
        aliases = _LOCATION_ALIASES.get(t, [t])
        if any(re.search(rf"\b{re.escape(alias)}\b", job_loc) for alias in aliases):
            return True
    return False


_POST_TITLE_PREFIX_RE = re.compile(r"^(?:info\s+)?(?:lowongan\s+kerja|loker|lowongan)\s+", re.I)


def title_is_company_only(job: Job) -> bool:
    """True when the "title" is just the company ("PT Tempo Scan Pacific Tbk" or
    "Lowongan Kerja PT Tempo Scan"): the card would name no role at all."""
    title = _POST_TITLE_PREFIX_RE.sub("", (job.title or "").strip())
    comp = normalize_company(job.company)
    return bool(comp) and normalize_company(title) == comp


def has_complete_card(job: Job) -> bool:
    """False when the job card would look broken: no real company ("Employer" with an
    "EM" avatar), no role title, or no working way to apply."""
    if is_placeholder_company(job.company) or not (job.title or "").strip() or not (job.apply_url or "").strip():
        return False
    return not title_is_company_only(job) and job.link_status != "dead"


def _passes_hard_filters(user: User, job: Job) -> bool:
    if not job.is_fresh_grad or job.max_yoe > 2:
        return False
    if not has_complete_card(job):
        return False
    if user.needs_visa is True and not job.visa_sponsored:
        return False
    if not _location_matches(user, job):
        return False
    if title_hits_negative_keyword(job.title, user.negative_keywords):
        return False
    wanted = {i.strip().lower() for i in user.preferred_industries if i and i.strip()}
    blocked = {i.strip().lower() for i in user.blocked_industries if i and i.strip()}
    if wanted or blocked:
        job_ind = (
            job.industry
            or classify_industry(job.title, job.company, job.company_summary, job.description_text)
        ).strip().lower()
        if wanted and (not job_ind or job_ind not in wanted):
            return False
        if job_ind and job_ind in blocked:
            return False
    if user.salary_only or user.min_salary_idr:
        lo, hi = parse_salary_monthly_idr(job.salary_text)
        if user.salary_only and lo is None and hi is None:
            return False
        if user.min_salary_idr:
            top = hi if hi is not None else lo
            if top is not None and top < user.min_salary_idr:
                return False
            if user.salary_only and top is None:
                return False
    return True


# ── Negative keywords (dealbreakers + 👎 feedback learning) ──────────────

# 1-tap onboarding dealbreaker: "🚫 No Sales/Canvassing".
SALES_DEALBREAKER_KEYWORDS: tuple[str, ...] = (
    "sales",
    "canvassing",
    "canvasser",
    "door-to-door",
    "telemarketing",
)
MAX_NEGATIVE_KEYWORDS = 30

# Leading seniority words dropped from a learned keyword so "Junior Sales Executive"
# also blocks "Sales Executive".
_SENIORITY_TOKENS = {"junior", "senior", "entry", "associate", "graduate", "trainee"}
# Prepositions/conjunctions stripped from the edges of learned keywords so
# "Enterprise Account Officer for ..." doesn't learn "enterprise account officer for".
_KEYWORD_STOPWORDS = {
    "for", "in", "at", "on", "to", "of", "and", "or", "with",
    "di", "ke", "dari", "untuk", "dan", "atau", "yang",
}
# A learned keyword that is only one of these would block whole unrelated fields.
_GENERIC_ROLE_TOKENS = {
    "staff", "officer", "engineer", "executive", "specialist", "assistant", "analyst",
    "admin", "administrator", "associate", "coordinator", "supervisor", "developer",
    "consultant", "representative", "agent", "trainee", "management", "programme", "program",
}


def title_hits_negative_keyword(title: str, negative_keywords: list[str]) -> bool:
    """True if any negative keyword appears in the job title.

    Matches the raw lowercase title or the normalized title as whole words, so
    "door-to-door" also hits "Door to Door Sales" and "sales executive" hits
    "Sr. Sales Exec - Jakarta". Short keywords (<= 3 chars, e.g. "qa", "qc", "hr")
    always require word boundaries so they never false-match inside longer words.
    """
    if not negative_keywords:
        return False
    raw = (title or "").lower()
    norm = f" {normalize_title(title)} "
    for neg in negative_keywords:
        n = (neg or "").strip().lower()
        if not n:
            continue
        if len(n) <= 3:
            if re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", raw):
                return True
        elif n in raw:
            return True
        nn = normalize_title(n)
        if nn and f" {nn} " in norm:
            return True
    return False


# Domain-level expansion for 👎 "Wrong field / Beda bidang": skipping one phrasing variant
# (e.g. "Quality Assurance Staff") blocks sibling variants ("Quality Control", "QA/QC", "QC").
_DOMAIN_BLOCK_FAMILIES: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"\bquality\b|\bqa\s*/\s*qc\b|\bqc\b|\bqa\b", re.I), ("quality", "qa/qc", "qc", "qa")),
    (re.compile(r"\bsales\b|canvass|telemarket|penjualan", re.I), ("sales", "canvassing", "telemarketing")),
    (
        re.compile(r"account(?:ant|ing)|akuntan|\btax\b|pajak|perpajakan|\baudit", re.I),
        ("accounting", "accountant", "akuntan", "tax", "pajak", "audit"),
    ),
    (re.compile(r"\bhse\b|\bhsse\b|\behs\b|\bk3l?\b|\bsafety\b", re.I), ("hse", "hsse", "ehs", "k3", "safety")),
    (re.compile(r"procurement|purchasing", re.I), ("procurement", "purchasing")),
    (re.compile(r"\bwarehouse\b|gudang", re.I), ("warehouse", "gudang")),
    (
        re.compile(r"\bhr\b|\bhrd\b|\bhrga\b|human resource|recruit|talent acquisition|payroll", re.I),
        ("hr", "hrd", "hrga", "human resource", "recruitment", "payroll"),
    ),
    (re.compile(r"\blegal\b|hukum|paralegal|lawyer", re.I), ("legal", "hukum", "paralegal")),
    (
        re.compile(r"\blaborator|\blab\b|microbiolog|mikrobiologi", re.I),
        ("laboratory", "lab", "microbiology", "mikrobiologi"),
    ),
)

# Leading generic nouns stripped when followed by specific domain words
# (e.g. "Staff Material Planning" -> "material planning").
_LEADING_GENERIC_NOUNS = {"staff", "officer", "admin", "intern"}


def negative_keyword_from_title(title: str) -> str:
    """Clean, normalized role keyword learned from a 👎 "wrong field" job title.

    "Junior Sales Executive (Fresh Graduate) - Jakarta" → "sales executive".
    Returns "" when nothing specific is left (e.g. just "Staff"), so we never learn a
    keyword broad enough to wipe out unrelated roles.
    """
    tokens = normalize_title(title).split()
    while tokens and (tokens[0] in _SENIORITY_TOKENS or tokens[0] in _KEYWORD_STOPWORDS):
        tokens.pop(0)
    while len(tokens) > 1 and tokens[0] in _LEADING_GENERIC_NOUNS and not all(
        tok in _GENERIC_ROLE_TOKENS for tok in tokens[1:]
    ):
        tokens.pop(0)
    tokens = tokens[:4]
    while tokens and tokens[-1] in _KEYWORD_STOPWORDS:
        tokens.pop()
    if "management" in tokens and "trainee" in tokens and tokens[-1] == "mt":
        tokens.pop()
    keyword = " ".join(tokens)
    if len(keyword) < 3 or all(tok in _GENERIC_ROLE_TOKENS for tok in tokens):
        return ""
    return keyword


def negative_keywords_from_title(title: str) -> list[str]:
    """Domain-level keywords to block when a user taps 👎 "Wrong field / Beda bidang".

    Expands well-defined domain families (e.g. Quality/QA/QC) so one tap hides all
    phrasing variants ("Quality Assurance Staff", "Quality Control", "QA/QC Engineer").
    For other titles, trims trailing generic nouns ("Material Planning Staff" ->
    "material planning") when a specific domain core remains.
    """
    raw = (title or "").strip()
    norm = normalize_title(raw)
    for pattern, family_kws in _DOMAIN_BLOCK_FAMILIES:
        if pattern.search(raw) or pattern.search(norm):
            return list(family_kws)

    kw = negative_keyword_from_title(raw)
    if not kw:
        return []
    tokens = kw.split()
    while len(tokens) > 1 and tokens[-1] in _GENERIC_ROLE_TOKENS:
        candidate = tokens[:-1]
        if len(" ".join(candidate)) >= 4 and not all(tok in _GENERIC_ROLE_TOKENS for tok in candidate):
            tokens = candidate
        else:
            break
    return [" ".join(tokens)]


def merge_negative_keywords(existing: list[str], new: list[str] | tuple[str, ...]) -> list[str]:
    """Append new keywords (case-insensitive dedupe), keeping the most recent MAX_NEGATIVE_KEYWORDS."""
    merged = list(existing)
    seen = {k.strip().lower() for k in merged}
    for kw in new:
        k = kw.strip().lower()
        if k and k not in seen:
            merged.append(k)
            seen.add(k)
    return merged[-MAX_NEGATIVE_KEYWORDS:]


# Appended to Gemini prompts so generated text comes back in the user's language.
_LANG_INSTRUCTIONS: dict[str, str] = {
    "en": "",
    "id": (
        "\n\nLANGUAGE: Write every human-readable output field in natural Bahasa Indonesia "
        "as used by Jakarta fresh graduates and HR teams. Keep job titles, tool/skill names and "
        "ATS keywords exactly as they appear in the job description (do not translate them)."
    ),
}

_DM_SPEC: dict[str, str] = {
    "en": "a warm, concise (<80 words) LinkedIn DM or email to the hiring team.",
    "id": (
        "a polite, concise (<90 words) LinkedIn DM or email to the HR / recruitment team in formal "
        "Bahasa Indonesia: open with 'Yth. Tim Rekrutmen <company>' or 'Selamat pagi/siang Bapak/Ibu', "
        "use 'saya' and 'Bapak/Ibu' (never 'kamu' or 'gue'), mention the role applied for, and close "
        "with 'Terima kasih atas waktu dan perhatiannya'."
    ),
}


# ── Stage 1: phrase-level role matching + domain-weighted skills ─────────
#
# Generic skills appear on almost every CV and JD (Excel, English, "Operations"...). They still
# count a little, but can never outweigh core domain fit: each is weighted 0.2 and their total
# contribution is capped, so a Process Engineer CV with "Excel, Operations" does not match an
# IT Business Analyst JD that also lists Excel.

_GENERIC_SKILLS: frozenset[str] = frozenset(
    {
        "excel", "microsoft excel", "ms excel", "microsoft office", "ms office", "word", "powerpoint",
        "operations", "operasional", "sales", "marketing", "administration", "administrasi", "admin",
        "english", "bahasa inggris", "communication", "komunikasi", "communication skills",
        "teamwork", "leadership", "problem solving", "time management", "public speaking",
        "customer service", "negotiation", "canva", "google workspace", "presentation",
    }
)
# Broad but still somewhat informative skills.
_SEMI_GENERIC_SKILLS: frozenset[str] = frozenset(
    {"data analysis", "project management", "erp", "crm", "market research", "consulting"}
)
_GENERIC_WEIGHT = 0.2
_SEMI_GENERIC_WEIGHT = 0.5
_GENERIC_CAP = 0.4  # max total weight generic skills can add

# Role families: (triggers matched against the CV's inferred role text,
#                 patterns matched against the job title).
# A role matches a job when its own phrase is in the title, or when the title matches a family
# that the role itself belongs to. Families are deliberately narrow (no bare "analyst"/"engineer").
_DEV = r"(?<!business )(?<!property )developer"
_ROLE_FAMILIES: list[tuple[str, str, str]] = [
    (
        "software",
        rf"software|back[- ]?end|front[- ]?end|full[- ]?stack|web dev|mobile dev|programmer|{_DEV}",
        rf"software|back[- ]?end|front[- ]?end|full[- ]?stack|programmer|devops|{_DEV}"
        r"|(?:web|mobile|android|ios|java|python|golang|php|node(?:\.js)?|react|flutter) (?:engineer|developer)",
    ),
    ("data", r"data analyst|data scien|data engineer|business intelligence|\bbi analyst",
     r"data analyst|data scien|data engineer|business intelligence|\bbi (?:analyst|developer)|analytics"),
    ("ml", r"machine learning|\bml\b|\bai\b|artificial intelligence",
     r"machine learning|\bml engineer|\bai engineer|\bai\b|artificial intelligence|data scien"),
    ("process", r"process engineer|chemical engineer|teknik kimia|process technolog",
     r"process engineer|chemical engineer|teknik kimia|process technolog|process development"),
    ("production_quality", r"production engineer|quality engineer|quality control|quality assurance|\bqc\b",
     r"production engineer|quality (?:engineer|control|assurance)|\bqc\b|\bqa/qc\b"),
    ("mechanical", r"mechanical|maintenance engineer|teknik mesin",
     r"mechanical engineer|maintenance engineer|teknik mesin"),
    (
        "electrical",
        r"electrical|teknik elektro|instrumentation|instrumentasi|\belins\b|\bplc\b|\bscada\b|automation engineer|control engineer|electronics? engineer|power system|\bmep\b",
        r"electrical(?: engineer| staff| technician| supervisor)?|teknik elektro|instrumentation(?: engineer| technician)?|instrumentasi|\belins\b|automation engineer|control engineer|electronics? engineer|power system engineer|\bmep\b",
    ),
    (
        "mining_geology",
        r"mining engineer|mine plan|geolog|geotechnic|teknik pertambangan|teknik tambang|drilling engineer|reservoir engineer|petroleum engineer|teknik perminyakan",
        r"mining engineer|mine plan\w*|geologist|geotechnical|teknik pertambangan|drilling engineer|reservoir engineer|petroleum engineer",
    ),
    ("hse", r"\bhse\b|\bk3\b|\bhsse\b|safety", r"\bhse\b|\bk3l?\b|\bhsse\b|\behs\b|safety (?:officer|engineer)"),
    ("supply_chain", r"supply chain|ppic|procurement|purchasing|logistic|warehouse|inventory|export import",
     r"supply chain|\bppic\b|procurement|purchasing|logisti[ck]|warehouse|inventory|export|import|demand plann"),
    ("accounting", r"accountant|accounting|akuntan|\btax\b|pajak|auditor|\baudit",
     r"accountant|accounting|akuntan|\btax\b|pajak|perpajakan|auditor|\baudit|accounts? (?:payable|receivable)"),
    ("finance", r"financ|investment|credit analyst|treasury",
     r"financ|investment|credit analyst|treasury|keuangan"),
    (
        "hr_ta",
        r"recruit|talent acquisition|sourcer|employer brand|interviewer|assessment|psikotes",
        r"recruit|talent acquisition|sourcer|employer brand|interviewer|assessment",
    ),
    (
        "hr_payroll_cnb",
        r"payroll|compensation|benefit|c&b|\bhris\b|remuneras|bpjs|pph\s*21",
        r"payroll|compensation|benefit|c&b|\bhris\b|remuneras",
    ),
    (
        "hr_ld_od",
        r"learning.*development|\bl&d\b|training|organization.*development|people analytics|performance management|talent management"
        r"|(?:people|talent|employee|hr|human capital) development|pengembangan (?:sdm|karyawan)",
        r"learning.*development|\bl&d\b|training|organization.*development|\bod\b|people analytics|performance management|talent management"
        r"|(?:people|talent|employee|hr|human capital) development|pengembangan (?:sdm|karyawan)",
    ),
    (
        "hr_ga_ir",
        r"\bhrga\b|general affairs?|industrial relations?|hubungan industrial|labor law",
        r"\bhrga\b|general affairs?|industrial relations?|hubungan industrial|labor law",
    ),
    (
        "hr_generalist",
        r"\bhr\b|\bhrd\b|human (?:resource|capital)|people (?:ops|operations)|\bsdm\b|hr generalist",
        r"\bhr\b|\bhrd\b|human (?:resource|capital)|people (?:ops|operations)|\bsdm\b|hr generalist",
    ),
    ("uiux", r"ui/ux|\bux\b|\bui\b|product designer", r"ui/ux|\bux\b|\bui designer|product designer"),
    ("product", r"product manager|product owner", r"product manager|product owner"),
    ("marketing", r"marketing|growth|social media|content|\bseo\b|brand|copywrit",
     r"(?<!tele)marketing|\bgrowth\b|social media|content (?:writer|creator|specialist|strategist)|\bseo\b|\bsem\b"
     r"|brand (?:executive|associate|officer|specialist)|copywriter|pemasaran|\bkol\b"),
    ("sales", r"\bsales\b|business development|account executive|penjualan",
     r"\bsales\b|business development|account executive|account manager|penjualan"),
    ("mt", r"management trainee|graduate (?:program|trainee)|officer development|\bodp\b",
     r"management trainee|\bmt\b|officer development program|\bodp\b|graduate (?:development )?program|graduate trainee|\bgdp\b"),
    ("business_analyst", r"business analyst", r"business analyst"),
    (
        "plant_ops",
        r"plant engineer|operations? engineer|(?<!site )reliability|asset (?:integrity|reliability|management)"
        r"|energy (?:management|engineer|efficiency)|utilit(?:y|ies) engineer|commissioning",
        r"plant (?:engineer|operations?)|(?<!cloud )(?<!it )(?<!network )operations? engineer|(?<!site )reliability engineer"
        r"|asset (?:integrity|reliability)|energy (?:management|engineer|efficiency)|utilit(?:y|ies) engineer"
        r"|commissioning engineer",
    ),
    (
        "rnd",
        r"new product development|\bnpd\b|\br&d\b|research (?:and|&) development|formulat",
        r"new product development|\bnpd\b|\br&d\b|research (?:and|&) development|formulat|product development (?:staff|officer|specialist|scientist|technologist)",
    ),
    ("nursing", r"\bnurse|perawat|keperawatan|\bners\b", r"\bnurse|perawat|keperawatan|\bners\b"),
    ("midwife", r"\bbidan\b|midwi", r"\bbidan\b|midwi"),
    ("pharmacy", r"apoteker|pharmac|farmasi|kefarmasian",
     r"apoteker|pharmacist|pharmacy (?:staff|assistant|technician)|tenaga teknis kefarmasian|\bttk\b"),
    ("legal", r"\blegal\b|hukum|paralegal|lawyer|counsel",
     r"\blegal\b|hukum|paralegal|lawyer|counsel|\bcompliance\b"),
    ("lab", r"laborator|\blab\b|microbiolog|mikrobiologi",
     r"laborator|\blab (?:analyst|technician|staff|assistant)|analis (?:lab|kimia|mikrobiologi)|microbiolog"),
    ("civil", r"civil|site engineer|structural|teknik sipil",
     r"civil engineer|site engineer|structural engineer|teknik sipil|quantity surveyor"),
]
_ROLE_FAMILY_PATTERNS = [
    (name, re.compile(trig, re.IGNORECASE), re.compile(title, re.IGNORECASE)) for name, trig, title in _ROLE_FAMILIES
]

# Seniority / filler words that don't identify a role on their own.
_ROLE_FILLER = frozenset(
    {"junior", "jr", "jr.", "graduate", "grad", "associate", "staff", "officer", "entry", "level", "entry-level",
     "fresh", "new", "the", "of", "and", "&", "-", "–", "program"}
)
# Head nouns that are too broad to count as a role match alone.
_GENERIC_ROLE_HEADS = frozenset(
    {"engineer", "analyst", "manager", "specialist", "executive", "developer", "consultant", "assistant",
     "coordinator", "designer", "trainee", "associate", "staff", "officer", "admin"}
)
_ROLE_SPLIT_RE = re.compile(r"\s+/\s+|(?<=\w{4})/(?=\w{4})|\s*,\s*|\s+or\s+")


def _role_phrases(role: str) -> list[str]:
    """Core phrases of an inferred role: 'Graduate Mechanical / Maintenance Engineer' →
    ['mechanical engineer', 'maintenance engineer']; 'Junior Accountant / Tax Staff' → ['accountant', 'tax']."""
    alts = [
        [w for w in a.strip().lower().split() if w not in _ROLE_FILLER] for a in _ROLE_SPLIT_RE.split(role)
    ]
    alts = [a for a in alts if a]
    if not alts:
        return []
    last = alts[-1]
    phrases: list[str] = []
    for core in alts:
        if len(core) == 1 and len(last) > 1 and core[0] != last[-1]:
            core = core + [last[-1]]  # share the head noun: "Mechanical / Maintenance Engineer"
        if len(core) == 1 and core[0] in _GENERIC_ROLE_HEADS:
            continue
        phrases.append(" ".join(core))
    return phrases


def _phrase_regex(phrase: str) -> re.Pattern[str]:
    parts = [re.escape(tok) + r"(?:s|ing)?" for tok in phrase.split()]
    return re.compile(r"(?<!\w)" + r"[\s\-/&]+".join(parts) + r"(?!\w)", re.IGNORECASE)


# Neighbouring tracks that commonly hire from the same degree (e.g. Teknik Kimia grads into
# production/QC). They earn partial role credit but are never named as "your track".
_ADJACENT_FAMILIES: dict[str, set[str]] = {
    "process": {"production_quality", "plant_ops", "rnd"},
    "mechanical": {"production_quality", "plant_ops"},
    "production_quality": {"process", "rnd"},
    "plant_ops": {"process", "mechanical", "production_quality"},
    "rnd": {"process", "production_quality", "lab"},
    "lab": {"production_quality", "rnd"},
    "nursing": {"midwife"},
    "midwife": {"nursing"},
    "accounting": {"finance"},
    "finance": {"accounting"},
    "software": {"data"},
    "ml": {"data"},
    "mt": {"business_analyst"},
    "business_analyst": {"mt"},
    "hr_ta": {"hr_generalist"},
    "hr_payroll_cnb": {"hr_generalist"},
    "hr_ld_od": {"hr_generalist"},
    "hr_ga_ir": {"hr_generalist"},
    "hr_generalist": {"hr_ta", "hr_payroll_cnb", "hr_ld_od", "hr_ga_ir"},
}
_HR_SPECIALIST_FAMILIES: frozenset[str] = frozenset({"hr_ta", "hr_payroll_cnb", "hr_ld_od", "hr_ga_ir"})
_FAMILY_TITLE = {name: title_pat for name, _, title_pat in _ROLE_FAMILY_PATTERNS}
_ROLE_EXACT, _ROLE_ADJACENT, _ROLE_IN_DESC = 1.0, 0.6, 0.4


@functools.lru_cache(maxsize=512)
def _role_profile(role: str) -> tuple[tuple[re.Pattern[str], ...], frozenset[str], frozenset[str]]:
    """Compiled phrase regexes, families and adjacent families of one inferred role (cached:
    the matcher scores every live job against the same few roles)."""
    phrases = tuple(_phrase_regex(p) for p in _role_phrases(role))
    families = frozenset(_role_families(role))
    adjacent = frozenset(set().union(*(_ADJACENT_FAMILIES.get(f, set()) for f in families)) - families)
    return phrases, families, adjacent


def _role_families(role: str) -> set[str]:
    matched = {name for name, trig, _ in _ROLE_FAMILY_PATTERNS if trig.search(role)}
    if (matched & _HR_SPECIALIST_FAMILIES) and "generalist" not in (role or "").lower():
        matched.discard("hr_generalist")
    return matched


@functools.lru_cache(maxsize=8192)
def _title_families(title: str) -> frozenset[str]:
    matched = {name for name, pat in _FAMILY_TITLE.items() if pat.search(title)}
    if (matched & _HR_SPECIALIST_FAMILIES) and "generalist" not in (title or "").lower():
        matched.discard("hr_generalist")
    return frozenset(matched)


def _match_role(roles: list[str], job: Job) -> tuple[float, str | None]:
    """Return (role_score, the specific inferred role that matched the title, if any).

    1.0 when a role phrase or the role's own family appears in the job title; 0.6 when the title
    is in an adjacent family; 0.4 when the role phrase only appears in the description; else 0.
    The role is only returned for an exact (1.0) match, so callers never claim a track that
    didn't actually match.
    """
    title = job.title
    desc_head = job.description_text[:1500]
    title_fams = _title_families(title)
    best = 0.0
    for role in roles:
        phrases, families, adjacent = _role_profile(role)
        if any(p.search(title) for p in phrases) or bool(families & title_fams):
            return _ROLE_EXACT, role
        if bool(adjacent & title_fams):
            best = max(best, _ROLE_ADJACENT)
        elif any(p.search(desc_head) for p in phrases):
            best = max(best, _ROLE_IN_DESC)
    return best, None


def _skill_weight(skill: str) -> float:
    s = skill.lower().strip()
    if s in _GENERIC_SKILLS:
        return _GENERIC_WEIGHT
    if s in _SEMI_GENERIC_SKILLS:
        return _SEMI_GENERIC_WEIGHT
    return 1.0


@functools.lru_cache(maxsize=4096)
def _cached_job_skill_set(title: str, description: str, skills_req: tuple[str, ...]) -> frozenset[str]:
    skills = {s.lower() for s in skills_req}
    skills.update(s.lower() for s in find_known_skills(f"{title}\n{description}"))
    return frozenset(skills)


@functools.lru_cache(maxsize=512)
def _skill_word_re(key: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(key)}(?!\w)", re.IGNORECASE)


def _job_skill_set(job: Job) -> frozenset[str]:
    return _cached_job_skill_set(job.title, job.description_text, tuple(job.skills_required))


def _match_skills(cv_skills: list[str], job: Job) -> tuple[float, list[str]]:
    """Domain-weighted skill overlap. Returns (score 0–1, matched skills core-first)."""
    job_skills = _job_skill_set(job)
    job_text = f"{job.title}\n{job.description_text}"
    matched: list[str] = []
    seen: set[str] = set()
    for skill in cv_skills:
        key = skill.lower().strip()
        if not key or key in seen:
            continue
        hit = key in job_skills or (
            len(key) >= 3 and _skill_word_re(key).search(job_text) is not None
        )
        if hit:
            matched.append(skill)
            seen.add(key)
    if not matched:
        return 0.0, []

    core = sum(_skill_weight(s) for s in matched if _skill_weight(s) > _GENERIC_WEIGHT)
    generic = min(_GENERIC_CAP, sum(_GENERIC_WEIGHT for s in matched if _skill_weight(s) == _GENERIC_WEIGHT))
    job_total = sum(_skill_weight(s) for s in job_skills)
    denom = max(2.5, min(job_total, 3.0))  # ~3 core skills in common = full skill credit
    score = min(1.0, (core + generic) / denom)
    matched.sort(key=lambda s: -_skill_weight(s))  # stable: core skills first, CV order kept
    return score, matched


# Title families that suit almost any degree: never a reason to drop a job as off-track.
_OPEN_FAMILIES: frozenset[str] = frozenset({"mt"})


def is_off_track(roles: list[str], job: Job) -> bool:
    """True when the job title clearly belongs to a different track than every CV role.

    Only fires when both sides are known: the CV's roles map to at least one family, the
    title maps to at least one family, none of them is the same or adjacent, and no role
    phrase appears in the title. "Marketing Administration Staff" for a Process / QC /
    R&D CV is off-track; an unrecognised title ("Community Officer") is never dropped here.
    """
    if not roles:
        return False
    title_fams = _title_families(job.title or "")
    if not title_fams or title_fams & _OPEN_FAMILIES:
        return False
    own: set[str] = set()
    near: set[str] = set()
    for role in roles:
        phrases, families, adjacent = _role_profile(role)
        if any(p.search(job.title or "") for p in phrases):
            return False
        own |= families
        near |= adjacent
    if not own:
        return False
    return not (title_fams & (own | near))


def _skill_and_role_overlap(cv: UserCV, job: Job, lang: Lang = DEFAULT_LANG) -> tuple[float, list[str]]:
    skill_score, matched_skills = _match_skills(cv.structured.skills, job)
    role_score, matched_role = _match_role(cv.structured.inferred_roles, job)

    reasons: list[str] = []
    if matched_skills:
        reasons.append(t(lang, "reason_skills", skills=", ".join(matched_skills[:4])))
    if matched_role:
        # Only name the role that actually matched this job, never blindly inferred_roles[0].
        reasons.append(t(lang, "reason_track", role=matched_role))
    if job.min_yoe == 0:
        reasons.append(t(lang, "reason_verified", max_yoe=job.max_yoe))
    combined = 0.6 * skill_score + 0.4 * role_score
    return combined, reasons[:2]


# ── Stage 2: Gemini batch recruiter judge ────────────────────────────────


class _JudgeVerdict(BaseModel):
    job_index: int
    score: int = 0  # 0–100
    is_good_fit: bool = False
    fit_reasons: list[str] = Field(default_factory=list)


class _JudgeOutput(BaseModel):
    verdicts: list[_JudgeVerdict] = Field(default_factory=list)


DEFAULT_MIN_SCORE = 0.45  # offline quality gate on the Stage-1 score
LLM_MIN_SCORE = 0.72  # live quality gate on the judge score
JUDGE_POOL_SIZE = 12


def _cv_brief(cv: UserCV) -> str:
    s = cv.structured
    parts = [
        f"Degree: {s.degree or '-'}" + (f" ({s.major})" if s.major else ""),
        f"Inferred roles: {', '.join(s.inferred_roles) or '-'}",
        f"Skills: {', '.join(s.skills[:25]) or '-'}",
        f"Certifications: {', '.join(s.certifications[:6]) or '-'}",
        f"Industries: {', '.join(s.industries[:4]) or '-'}",
        f"Full-time YOE: {s.estimated_fulltime_yoe:g}",
    ]
    if s.projects_and_experience:
        parts.append("Experience/projects:\n" + "\n".join(f"- {p[:220]}" for p in s.projects_and_experience[:6]))
    if s.summary:
        parts.append(f"Summary: {s.summary[:400]}")
    return "\n".join(parts)


NO_EVIDENCE_PENALTY = 0.1


def _is_company_blurb(reason: str, job: Job) -> bool:
    """A "reason" that describes the employer ("PT X bergerak di bidang farmasi") instead of
    the candidate's fit."""
    comp = normalize_company(job.company)
    if not comp:
        return False
    return comp in normalize_company(reason) or comp in " ".join(re.findall(r"[a-z0-9]+", reason.lower()))


def _rerank_with_llm(
    cv: UserCV,
    pool: list[tuple[Job, float, list[str]]],
    ai: AIClient,
    lang: Lang = DEFAULT_LANG,
    min_score: float = LLM_MIN_SCORE,
    eligibility_notes: dict[int, list[str]] | None = None,
) -> list[tuple[Job, float, list[str]]] | None:
    """Score the whole Stage-1 pool in ONE structured Gemini call, acting as a strict recruiter.

    Returns the jobs that pass the gate (is_good_fit and score >= min_score), sorted by judge
    score, with the judge's CV-specific reasons. Returns None when the judge is unavailable or
    returns nothing usable, so the caller can fall back to the offline gate.

    ``eligibility_notes`` maps ``id(job)`` to soft notes from ``check_eligibility`` (GPA slightly
    short, different major); they are shown to the judge under each job.
    """
    if not pool:
        return []
    eligibility_notes = eligibility_notes or {}
    job_blocks = []
    for idx, (job, _, _) in enumerate(pool, start=1):
        desc = re.sub(r"\s+", " ", job.description_text)[:600]
        block = (
            f"[{idx}] {job.title} — {job.company} ({job.location}); YOE {job.min_yoe}-{job.max_yoe}\n"
            f"Skills: {', '.join(job.skills_required[:12]) or '-'}\nDesc: {desc}"
        )
        notes = eligibility_notes.get(id(job))
        if notes:
            block += f"\nEligibility notes: {'; '.join(notes)}"
        job_blocks.append(block)
    prompt = (
        "You are a strict senior recruiter in Jakarta screening full-time roles for a fresh graduate "
        "(0-2 years experience). Judge EVERY job below against the candidate's CV.\n\n"
        "Rules:\n"
        "- Core domain and role fit dominate: the job's main function must match the candidate's degree, "
        "core skills, projects or inferred roles.\n"
        "- Generic skills (Excel, English, communication, operations, sales, marketing, administration) "
        "never make a job a fit by themselves.\n"
        "- Cross-domain jobs (e.g. an IT business analyst role for a chemical/process engineer, or a sales "
        "role for a backend developer) get score < 50 and is_good_fit=false.\n"
        "- Engineering disciplines are NOT interchangeable: a Chemical/Process Engineering (Teknik Kimia) "
        "grad is NOT a fit for Electrical/Instrumentation (Teknik Elektro), Civil/Structural (Teknik Sipil), "
        "Mechanical/HVAC, or Mining/Geology specialist roles (and vice versa), even when the company is in "
        "energy or oil & gas — score < 50 and is_good_fit=false unless the CV explicitly shows that discipline.\n"
        "- Enforce sub-specialty fit inside the same broad department (e.g. HR Talent Acquisition/Recruitment "
        "vs HR Payroll/C&B/HRIS vs L&D/OD vs HRGA/IR; Backend vs Frontend; Tax vs Audit): rank exact sub-specialty "
        "matches higher than different specialties.\n"
        "- A management trainee / graduate program tied to a function (MT Production, Engineering, IT, "
        "Finance) is a job in that function: the candidate's degree must fit it (e.g. MT Production wants "
        "engineering/technical majors, not psychology or law). Only an MT the JD opens to all majors fits any "
        "degree; being a fresh graduate is never a fit reason on its own.\n"
        "- 'Eligibility notes' flag soft gaps against the JD's stated requirements (e.g. GPA slightly "
        "below the minimum, a different major). Lower the score accordingly, but they are not automatic "
        "rejections.\n"
        "- score: 0-100 (90+ ideal, 72-89 good, below 72 not worth sending).\n"
        "- fit_reasons: exactly 2 short bullets (max 16 words each) citing concrete CV evidence "
        "(skills, projects, degree) that match this specific job. No generic praise. Never describe "
        "the company or its industry: that is not a reason the candidate fits. If you can't cite CV "
        "evidence for the role itself, the job is not a fit (is_good_fit=false).\n"
        "- Return one verdict per job, using its [index] as job_index.\n\n"
        f"CANDIDATE CV:\n{_cv_brief(cv)}\n\n"
        "JOBS:\n" + "\n\n".join(job_blocks) + f"{_LANG_INSTRUCTIONS[lang]}"
    )
    res = ai.generate_json(prompt, _JudgeOutput)
    if res is None or not res.verdicts:
        return None

    verdicts = {v.job_index: v for v in res.verdicts}
    kept: list[tuple[Job, float, float, list[str]]] = []
    for idx, (job, stage1, fallback_reasons) in enumerate(pool, start=1):
        v = verdicts.get(idx)
        if v is None:
            continue  # the judge didn't vouch for it
        score = max(0.0, min(0.99, v.score / 100))
        if not v.is_good_fit or score < min_score:
            continue
        reasons = [r.strip() for r in v.fit_reasons if r and r.strip() and not _is_company_blurb(r, job)][:2]
        if not reasons:
            # The judge only talked about the company: no evidence the candidate fits the role.
            concrete = [r for r in fallback_reasons if r != t(lang, "reason_verified", max_yoe=job.max_yoe)]
            if not concrete:
                continue
            score = round(score - NO_EVIDENCE_PENALTY, 3)
            if score < min_score:
                continue
            reasons = concrete
        kept.append((job, round(score, 3), stage1, reasons))
    kept.sort(key=lambda item: (item[1], item[2]), reverse=True)
    return [(job, score, reasons) for job, score, _, reasons in kept]


def _freshness_adjustment(job: Job) -> float:
    """Boost recently posted time-sensitive roles (<=7d) and softly decay stale rolling roles (>14d)."""
    if job.posted_at is None:
        return 0.0
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    posted = job.posted_at if job.posted_at.tzinfo else job.posted_at.replace(tzinfo=timezone.utc)
    age_hours = (now - posted).total_seconds() / 3600.0
    if age_hours < 0:
        return 0.0
    if age_hours <= 48:
        return 0.10
    if age_hours <= 24 * 7:
        return 0.04
    if age_hours > 24 * 14 and job.deadline_at is None:
        return -0.12
    return 0.0


# Locations used before a new user has picked any, so the first match can be shown
# right after the CV is read (Telegram + web). Indonesia-wide plus remote: never a
# Singapore/Malaysia role for someone who hasn't asked for one.
PREVIEW_LOCATIONS: tuple[str, ...] = ("indonesia", "remote")


def with_preview_locations(user: User) -> User:
    """``user`` unchanged if they picked locations, else a copy using ``PREVIEW_LOCATIONS``."""
    if user.target_locations:
        return user
    return user.model_copy(update={"target_locations": list(PREVIEW_LOCATIONS)})


def rank_jobs_for_user(
    user: User,
    cv: UserCV,
    candidates: list[Job],
    ai: AIClient,
    top_k: int = 3,
    min_score: float = DEFAULT_MIN_SCORE,
    judge_pool_size: int = JUDGE_POOL_SIZE,
    llm_min_score: float = LLM_MIN_SCORE,
) -> list[tuple[Job, float, list[str]]]:
    """Two-stage ranking.

    Stage 1: hard filters → JD eligibility (``check_eligibility``: hard fails dropped, soft
    penalty subtracted) → vector similarity + domain-weighted skill / phrase-level role overlap
    + recency boost/decay for time-sensitive rolling roles.
    Stage 2 (live): one batch Gemini recruiter call over the top ``judge_pool_size`` candidates,
    including each job's soft eligibility notes; only jobs it marks ``is_good_fit`` with
    score >= ``llm_min_score`` survive. Offline (or if the judge fails), jobs below ``min_score``
    are dropped instead. May return fewer than ``top_k``.
    """
    lang = lang_of(user)
    scored: list[tuple[Job, float, list[str]]] = []
    notes_by_job: dict[int, list[str]] = {}

    for job in candidates:
        if not _passes_hard_filters(user, job):
            continue
        if is_off_track(cv.structured.inferred_roles, job):
            continue
        eligibility = check_eligibility(cv, job)
        if not eligibility.passed:
            continue

        vec_sim = cosine_similarity(cv.embedding, job.embedding)
        overlap_score, reasons = _skill_and_role_overlap(cv, job, lang)
        fresh_adj = _freshness_adjustment(job)
        raw_score = 0.25 * vec_sim + 0.75 * overlap_score + fresh_adj - eligibility.soft_penalty
        final_score = round(max(0.0, min(0.99, raw_score)), 3)
        scored.append((job, final_score, reasons))
        if eligibility.soft_notes:
            notes_by_job[id(job)] = eligibility.soft_notes

    scored.sort(key=lambda item: item[1], reverse=True)
    # Collapse cross-city / cross-source near-duplicates (same company + normalized title)
    # so the user never sees the same posting twice in a batch or wastes LLM judge slots.
    deduped_scored: list[tuple[Job, float, list[str]]] = []
    seen_role_keys: set[tuple[str, str]] = set()
    for item in scored:
        j = item[0]
        comp = normalize_company(j.company)
        ntitle = normalize_title(j.title)
        if comp and ntitle:
            rk = (comp, ntitle)
            if rk in seen_role_keys:
                continue
            seen_role_keys.add(rk)
        deduped_scored.append(item)
    scored = deduped_scored
    if not scored:
        return []

    if ai.is_live and scored:
        judged = _rerank_with_llm(
            cv,
            scored[: max(top_k, judge_pool_size)],
            ai,
            lang,
            min_score=llm_min_score,
            eligibility_notes=notes_by_job,
        )
        if judged is not None:
            return judged[:top_k]

    return [item for item in scored if item[1] >= min_score][:top_k]


def _fallback_application_email(
    *,
    lang: str,
    name: str,
    degree_phrase: str,
    skills: str,
    job: Job,
    subj_hint: str,
) -> tuple[str, str]:
    if subj_hint:
        subject = f"{subj_hint} - {name}" if name and name.lower() not in subj_hint.lower() and "[" not in subj_hint and "<" not in subj_hint else subj_hint
    elif lang == "id":
        subject = f"Lamaran {job.title} - {name}"
    else:
        subject = f"Application for {job.title} - {name}"

    if lang == "id":
        body = (
            f"Yth. Tim Rekrutmen {job.company},\n\n"
            f"Saya {name}, {degree_phrase} dengan kemampuan di bidang {skills}. "
            f"Bersama email ini saya mengajukan lamaran untuk posisi {job.title} ({job.location}).\n\n"
            f"Terlampir CV terbaru saya sebagai bahan pertimbangan. Saya berharap dapat berdiskusi "
            f"lebih lanjut mengenai kontribusi yang dapat saya berikan untuk tim {job.company}.\n\n"
            f"Hormat saya,\n{name}"
        )
    else:
        body = (
            f"Dear {job.company} Hiring Team,\n\n"
            f"I am {name}, {degree_phrase} with hands-on experience in {skills}. "
            f"Please find attached my resume for the {job.title} ({job.location}) opening.\n\n"
            f"I would welcome the opportunity to discuss how my background aligns with your team's goals. "
            f"Thank you for your time and consideration.\n\nBest regards,\n{name}"
        )
    return subject[:100], body


_TAILOR_CACHE_TTL_S = 1800.0
_TAILOR_CACHE_MAX = 256
_TAILOR_REGISTRY_LOCK = threading.Lock()
_TAILOR_CACHES: weakref.WeakKeyDictionary[
    object, tuple[threading.Lock, OrderedDict[str, tuple[float, TailoringResult]]]
] = weakref.WeakKeyDictionary()


def _get_tailor_cache(
    ai: object,
) -> tuple[threading.Lock, OrderedDict[str, tuple[float, TailoringResult]]]:
    with _TAILOR_REGISTRY_LOCK:
        entry = _TAILOR_CACHES.get(ai)
        if entry is None:
            entry = (threading.Lock(), OrderedDict())
            _TAILOR_CACHES[ai] = entry
        return entry


def _tailor_cache_key(user: User, cv: UserCV, job: Job, lang: str, is_live: bool) -> str:
    payload = {
        "uid": user.id,
        "uname": user.name,
        "lang": lang,
        "live": bool(is_live),
        "cv_id": cv.id,
        "raw": cv.raw_text or "",
        "full_name": cv.structured.full_name,
        "degree": cv.structured.degree,
        "skills": cv.structured.skills,
        "proj": cv.structured.projects_and_experience,
        "jid": job.id,
        "jtitle": job.title,
        "jcomp": job.company,
        "jloc": job.location,
        "jcontact": job.recruiter_contact,
        "jskills": job.skills_required,
        "jdesc": (job.description_text or "")[:3000],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def tailor_cv_and_dm(user: User, cv: UserCV, job: Job, ai: AIClient) -> TailoringResult:
    """Generate ATS keywords, CV bullet rewrites, cold DM, and ready-to-send email."""
    from app.ai.id_extract import extract_email_subject_hint, extract_hr_email

    lang = lang_of(user)
    cache_key = _tailor_cache_key(user, cv, job, lang, ai.is_live)
    cache_lock, cache = _get_tailor_cache(ai)
    now = time.monotonic()
    with cache_lock:
        hit = cache.get(cache_key)
        if hit is not None:
            ts, cached_res = hit
            if now - ts < _TAILOR_CACHE_TTL_S:
                cache.move_to_end(cache_key)
                return cached_res.model_copy(deep=True)
            del cache[cache_key]

    hr_email = job.recruiter_contact if "@" in (job.recruiter_contact or "") else extract_hr_email(job.description_text)
    subj_hint = extract_email_subject_hint(job.description_text)

    skills = cv.structured.skills
    first_skill = skills[0] if skills else t(lang, "fb_skill_1")
    second_skill = skills[1] if len(skills) > 1 else t(lang, "fb_skill_2")
    name = cv.structured.full_name or user.name or t(lang, "fb_name")
    degree = cv.structured.degree
    degree_phrase = t(lang, "fb_degree_phrase", degree=degree) if degree else t(lang, "fb_degree_phrase_empty")
    skills_str = ", ".join(skills[:3]) or t(lang, "fb_domain")
    fb_subj, fb_email_body = _fallback_application_email(
        lang=lang,
        name=name,
        degree_phrase=degree_phrase,
        skills=skills_str,
        job=job,
        subj_hint=subj_hint,
    )

    result: TailoringResult | None = None
    if ai.is_live:
        email_rule = (
            f"4. email_subject: concise email subject"
            + (f" following the employer format '{subj_hint}'" if subj_hint else f" (e.g. '{fb_subj}')")
            + "\n5. email_body: concise, polite 3-paragraph job application email ready to send with CV attached"
        )
        prompt = (
            "You are a sharp career coach for fresh graduates in Southeast Asia. "
            "Given the candidate's CV and the target full-time job, produce:\n"
            "1. ats_keywords: 4-6 high-priority keywords from the JD that are backed by the candidate's CV\n"
            "2. bullet_rewrites: 3 concise CV bullet rewrites grounded strictly in CANDIDATE CV. "
            "Rewrite ONLY existing bullets from the CV one-for-one using the formula "
            "'Action verb + task + scope + measurable result'; NEVER invent new tasks, tools, standards, or numbers, "
            "and NEVER merge metrics from different roles (ban filler like leverage, drive, key stakeholder, "
            "end-to-end, results-driven, passionate, dynamic)\n"
            f"3. recruiter_dm: {_DM_SPEC[lang]}\n"
            f"{email_rule}\n\n"
            f"CANDIDATE CV:\n{cv.raw_text[:5000]}\n\n"
            f"TARGET JOB:\n{job.title} at {job.company} ({job.location})\n"
            f"Recruiter/HR Email: {hr_email or job.recruiter_contact}\n"
            f"Description:\n{job.description_text[:3000]}"
            f"{_LANG_INSTRUCTIONS[lang]}"
        )
        res = ai.generate_json(prompt, TailoringResult)
        if res is not None and res.recruiter_dm:
            if not res.email_subject:
                res.email_subject = fb_subj
            if not res.email_body:
                res.email_body = fb_email_body
            result = res

    if result is None:
        # Deterministic fallback when offline / no API key
        cv_skills_lower = {s.lower() for s in cv.structured.skills}
        missing = [s for s in job.skills_required if s.lower() not in cv_skills_lower][:5]
        ats_keywords = missing or job.skills_required[:5] or ["Entry-Level", "Cross-Functional", "Problem Solving"]

        bullets = [
            t(lang, "fb_bullet_1", skill_1=first_skill, skill_2=second_skill, title=job.title),
            t(lang, "fb_bullet_2", keywords=", ".join(ats_keywords[:3])),
            t(lang, "fb_bullet_3", degree=degree or t(lang, "fb_degree"), location=job.location),
        ]
        dm = t(
            lang,
            "fb_dm",
            company=job.company,
            name=name,
            degree_phrase=degree_phrase,
            skills=skills_str,
            title=job.title,
            location=job.location,
        )
        result = TailoringResult(
            ats_keywords=ats_keywords,
            bullet_rewrites=bullets,
            recruiter_dm=dm,
            email_subject=fb_subj,
            email_body=fb_email_body,
        )

    with cache_lock:
        cache[cache_key] = (now, result.model_copy(deep=True))
        while len(cache) > _TAILOR_CACHE_MAX:
            cache.popitem(last=False)
    return result
