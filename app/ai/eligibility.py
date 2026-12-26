"""Two-tier JD applicability check: hard rules (drop) + soft notes (penalise, tell the judge).

Runs in Stage 1 of ``rank_jobs_for_user()`` before any LLM call. It is deliberately
conservative: every rule PASSes when either side is missing data, and only rejects on an
explicit, unambiguous JD requirement.

Rules:
  (a) mandatory niche language (Mandarin, Japanese, Korean, Arabic, German, French, Dutch,
      Vietnamese, Thai) — only when in the title or a *requirement* clause, never when it is
      "preferred / a plus / nilai tambah". English and Indonesian are never checked.
  (b) major-family compatibility — hard reject only for an explicit exclusive/regulated family
      (law, health/pharma, civil/arch, strict accounting, strict CS/IT); otherwise a mild penalty.
  (c) minimum IPK/GPA (4.0 scale) — within 0.10 passes, 0.10–0.30 below is a soft penalty,
      more than 0.30 below is a hard reject.
  (d) education level — "Minimal S2 / Master's degree required" rejects S1/D3 holders.
  (f) MT / graduate programs tied to a function ("MT Production", "IT Graduate Program") reject
      majors that track doesn't hire, unless the JD says all majors or names the candidate's major.

``EligibilityResult.soft_penalty`` is a positive magnitude to *subtract* from the score.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass, field

from app.models import Job, UserCV

# ── Result types ──────────────────────────────────────────────────────────


@dataclass
class EligibilityResult:
    passed: bool = True
    soft_penalty: float = 0.0  # magnitude to subtract from the Stage-1 score
    hard_reason: str = ""
    soft_notes: list[str] = field(default_factory=list)


@dataclass
class JobRequirements:
    required_languages: list[str] = field(default_factory=list)
    all_majors: bool = False
    major_families: set[str] = field(default_factory=set)
    major_related_ok: bool = False  # "or related / atau terkait / or equivalent" next to the major list
    min_gpa: float | None = None
    requires_masters: bool = False
    # Highest education level the JD names (1 = SMA/SMK, 2 = D1/D2, 3 = D3, 4 = S1/D4, 5 = S2),
    # or None when it names none. Used to drop jobs a degree holder is overqualified for.
    max_education_level: int | None = None


MAJOR_MISMATCH_PENALTY = 0.10
GPA_SOFT_PENALTY = 0.12
GPA_TOLERANCE = 0.10
GPA_HARD_GAP = 0.30
MAX_SOFT_PENALTY = 0.30

# ── Clause helpers ────────────────────────────────────────────────────────

# Sentences / bullets. A period only splits when followed by whitespace, so "3.00" stays intact.
_CLAUSE_SPLIT = re.compile(r"[\n;•·▪●•]+|\.(?=\s|$)")
_SUBCLAUSE_SPLIT = re.compile(r",|\(|\)|\bbut\b|\bwhile\b|\bnamun\b|\btetapi\b", re.IGNORECASE)


def _clauses(text: str) -> list[str]:
    return [c.strip() for c in _CLAUSE_SPLIT.split(text or "") if c and c.strip()]


_PREFERRED = re.compile(
    r"prefer|\ba plus\b|\bplus\b|nilai (?:tambah|plus|lebih)|diutamakan|lebih disukai|advantage|"
    r"\basset\b|\bbonus\b|nice to have|good to have|optional|beneficial|desirable|keuntungan|"
    r"menjadi nilai|is helpful",
    re.IGNORECASE,
)
_LANG_REQUIRED = re.compile(
    r"\bmust\b|required|requirement|mandatory|wajib|\bharus\b|fluen|fasih|menguasai|dikuasai|"
    r"proficien|mampu berbahasa|able to (?:speak|communicate|read|write)|\bnative\b|lancar|mahir|"
    r"\baktif\b|\bactive\b|speaker|business level|conversational|written (?:and|&) spoken|"
    r"spoken (?:and|&) written|lisan (?:dan|&) tulisan|tulisan (?:dan|&) lisan|minimum|minimal|"
    r"at least|\bn[1-3]\b|\bhsk ?[1-6]\b|\btopik\s*(?:i{1,2}\b|[1-6]\b)|\bjlpt\b|\blevel\b|certified",
    re.IGNORECASE,
)

# ── (a) Niche languages ───────────────────────────────────────────────────

# Words after a nationality adjective that mean it is *not* a language requirement.
_NOT_LANG_AFTER = r"(?![\s-]+(?:company|companies|corporation|market|markets|client|clients|customer|customers|" \
    r"food|cuisine|restaurant|new year|perusahaan|investor|investors|owned|brand|brands|principal))"

_LANGUAGES: dict[str, dict[str, str]] = {
    "Mandarin": {
        "jd": r"\bmandarin\b|\bchinese" + _NOT_LANG_AFTER + r"|bahasa (?:cina|china|tionghoa)|\bhsk\b|中文|普通话|華語|华语",
        "cv": r"\bmandarin\b|\bchinese\b|bahasa (?:cina|china|tionghoa)|\bhsk\b|中文|普通话|[一-鿿]",
        "title_script": r"[一-鿿]",
    },
    "Japanese": {
        "jd": r"\bjapanese" + _NOT_LANG_AFTER + r"|bahasa jepang|nihongo|\bjlpt\b|日本語",
        "cv": r"\bjapanese\b|bahasa jepang|nihongo|\bjlpt\b|日本語|[぀-ヿ]",
        "title_script": r"[぀-ヿ]",
    },
    "Korean": {
        # Bare "topik" is Indonesian for "topic"; only a TOPIK level counts.
        "jd": r"\bkorean" + _NOT_LANG_AFTER + r"|bahasa korea|\btopik\s*(?:i{1,2}\b|[1-6]\b|level)|hangul|한국어",
        "cv": r"\bkorean\b|bahasa korea|\btopik\s*(?:i{1,2}\b|[1-6]\b|level)|hangul|한국어|[가-힯]",
        "title_script": r"[가-힯]",
    },
    "Arabic": {
        "jd": r"\barabic\b|bahasa arab\b",
        "cv": r"\barabic\b|bahasa arab\b|[؀-ۿ]",
        "title_script": r"[؀-ۿ]",
    },
    "German": {
        "jd": r"\bgerman" + _NOT_LANG_AFTER + r"|bahasa jerman|\bdeutsch\b",
        "cv": r"\bgerman\b|bahasa jerman|\bdeutsch\b",
    },
    "French": {
        "jd": r"\bfrench" + _NOT_LANG_AFTER + r"|bahasa (?:perancis|prancis)|fran[cç]ais",
        "cv": r"\bfrench\b|bahasa (?:perancis|prancis)|fran[cç]ais",
    },
    "Dutch": {
        "jd": r"\bdutch" + _NOT_LANG_AFTER + r"|bahasa belanda|nederlands",
        "cv": r"\bdutch\b|bahasa belanda|nederlands",
    },
    "Vietnamese": {
        "jd": r"\bvietnamese" + _NOT_LANG_AFTER + r"|bahasa vietnam|ti[eế]ng vi[eệ]t",
        "cv": r"\bvietnamese\b|bahasa vietnam|ti[eế]ng vi[eệ]t",
    },
    "Thai": {
        "jd": r"\bthai\b" + _NOT_LANG_AFTER + r"|bahasa thailand|[฀-๿]",
        "cv": r"\bthai\b|bahasa thailand|[฀-๿]",
        "title_script": r"[฀-๿]",
    },
}
_LANG_JD = {name: re.compile(spec["jd"], re.IGNORECASE) for name, spec in _LANGUAGES.items()}
_LANG_CV = {name: re.compile(spec["cv"], re.IGNORECASE) for name, spec in _LANGUAGES.items()}
_LANG_SCRIPT = {name: re.compile(spec["title_script"]) for name, spec in _LANGUAGES.items() if "title_script" in spec}


_MAX_PARENT_CLAUSE = 200


def _language_required_in_clause(clause: str, pattern: re.Pattern[str]) -> bool:
    """True when ``clause`` mentions the language as a requirement (not a preference)."""
    if not pattern.search(clause):
        return False
    subs = [s for s in _SUBCLAUSE_SPLIT.split(clause) if s and pattern.search(s)]
    for sub in subs:
        if _PREFERRED.search(sub):
            continue
        if _LANG_REQUIRED.search(sub):
            return True
        # "Must be fluent in: English, Mandarin" — the cue sits in the parent clause. Only trust it
        # when the parent clause is short (scraped JDs without line breaks are one giant "clause")
        # and carries no "preferred" wording at all (otherwise it's ambiguous).
        if len(clause) <= _MAX_PARENT_CLAUSE and _LANG_REQUIRED.search(clause) and not _PREFERRED.search(clause):
            return True
    return False


def _required_languages(job: Job) -> list[str]:
    title = job.title or ""
    clauses = _clauses(job.description_text or "")
    found: list[str] = []
    for name, pattern in _LANG_JD.items():
        script = _LANG_SCRIPT.get(name)
        in_title = (pattern.search(title) or (script and script.search(title))) and not _PREFERRED.search(title)
        if in_title or any(_language_required_in_clause(c, pattern) for c in clauses):
            found.append(name)
    # Kanji is shared by Chinese and Japanese: a title with kana is Japanese, not Mandarin.
    if "Mandarin" in found and "Japanese" in found and not _LANG_JD["Mandarin"].search(
        f"{title}\n{job.description_text or ''}"
    ):
        found.remove("Mandarin")
    return found


def _cv_knows_language(cv: UserCV, name: str) -> bool:
    text = " ".join(cv.structured.languages) + "\n" + (cv.raw_text or "")
    return bool(_LANG_CV[name].search(text))


# ── (b) Major families ───────────────────────────────────────────────────

_MAJOR_FAMILIES: dict[str, str] = {
    "engineering_process": (
        r"chemical engineering|teknik kimia|industrial engineering|teknik industri|mechanical engineering|"
        r"teknik mesin|teknik fisika|engineering physics|"
        r"petroleum engineering|teknik perminyakan|metallurg|teknik material|materials? engineering|"
        r"mining engineering|teknik pertambangan|teknik tambang|environmental engineering|teknik lingkungan|"
        r"food (?:science|technology)|teknologi pangan|ilmu pangan|bioprocess|teknik bioproses|"
        r"agricultural engineering|teknik pertanian|manufacturing engineering|teknik manufaktur|"
        r"chemistry\b|\bkimia\b|ocean engineering|teknik kelautan|"
        r"naval architecture|teknik perkapalan|marine engineering|teknik sistem perkapalan"
    ),
    "engineering_electrical": (
        r"electrical engineering|teknik elektro|electronics? engineering|teknik elektronika|"
        r"mechatronic|mekatronika|teknik otomasi|instrumentation|teknik instrumentasi|"
        r"telecommunication engineering|teknik telekomunikasi"
    ),
    "engineering_civil_arch": (
        r"civil engineering|teknik sipil|"
        r"(?<!naval )(?<!enterprise )(?<!software )(?<!solution )(?<!solutions )(?<!data )(?<!cloud )"
        r"(?<!system )(?<!systems )(?<!technical )(?<!it )architecture|"
        r"arsitektur(?! (?:sistem|data|aplikasi|jaringan|perangkat|enterprise|cloud|teknologi|solusi))|"
        r"structural engineering|urban planning|"
        r"perencanaan wilayah|planologi|geodetic|teknik geodesi|geomatika|teknik geomatika"
    ),
    "cs_it_data": (
        r"computer science|ilmu komputer|informatics|informatika|information systems?|sistem informasi|"
        r"information technology|teknologi informasi|software engineering|rekayasa perangkat lunak|"
        r"computer engineering|teknik komputer|data science|sains data|statistic|statistika|"
        r"mathematics|matematika|\bmath\b|\bit\b(?= (?:degree|major|graduate))"
    ),
    "accounting_finance": (
        r"accounting|akuntansi|\bfinance\b|keuangan|perpajakan|taxation|actuarial|aktuaria|"
        r"\bbanking\b|perbankan"
    ),
    "business_econ": (
        r"business administration|administrasi bisnis|administrasi niaga|\bmanajemen\b|"
        r"\bmanagement\b(?! trainee)|\beconomics?\b|\bekonomi\b|"
        r"\bbusiness\b(?! (?:unit|process|case|analyst|development|partner|strategy|acumen|licens\w*|permits?))|\bbisnis\b|"
        r"logistik|logistics|supply chain management|international relations|hubungan internasional"
    ),
    "law": r"\blaw\b|\bhukum\b|ilmu hukum|legal studies|\bllb\b|sarjana hukum",
    "comm_design": (
        r"communications? (?:science|studies|degree|major)|\bcommunications?\b(?= (?:or|atau|/))|ilmu komunikasi|"
        r"journalism|jurnalistik|public relations|hubungan masyarakat|desain komunikasi visual|\bdkv\b|"
        r"graphic design|desain grafis|visual communication|interior design|desain interior|product design|"
        r"desain produk|multimedia|broadcasting|penyiaran|\bfilm\b"
    ),
    "health_pharma": (
        r"pharmacy|farmasi|apoteker|\bmedicine\b|kedokteran|\bmedical doctor\b|nursing|keperawatan|"
        r"public health|kesehatan masyarakat|nutrition|\bgizi\b|midwifery|kebidanan|dentistry|"
        r"analis kesehatan|medical laboratory|teknologi laboratorium medis"
    ),
    "psychology": r"psycholog|psikologi",
    "social_humanities": (
        r"sociology|sosiologi|political science|ilmu politik|ilmu pemerintahan|anthropolog|antropologi|"
        r"\bsastra\b|\bliterature\b|linguistics|linguistik|philosophy|filsafat|ilmu sejarah|"
        r"social welfare|kesejahteraan sosial|administrasi publik|public administration"
    ),
}
_MAJOR_RES = {fam: re.compile(pat, re.IGNORECASE) for fam, pat in _MAJOR_FAMILIES.items()}
_MAJOR_STRIP_RES = {
    fam: re.compile(rf"(?:\bteknik\s+)?(?:{pat})", re.IGNORECASE) for fam, pat in _MAJOR_FAMILIES.items()
}
_ENGINEERING_GROUP = {"engineering_process", "engineering_electrical", "engineering_civil_arch"}
_GENERIC_ENGINEERING = re.compile(r"\bengineering\b|\bteknik\b|\bsarjana teknik\b|\bstem\b", re.IGNORECASE)

# Broad compatibility (used for non-exclusive requirements). Symmetric, self-inclusive.
_BROAD_EDGES = [
    ("engineering_process", "engineering_civil_arch"),
    ("engineering_process", "cs_it_data"),
    ("engineering_process", "business_econ"),
    ("engineering_process", "health_pharma"),  # Teknik Kimia / Teknologi Pangan → pharma QC & production
    ("engineering_electrical", "cs_it_data"),
    ("engineering_electrical", "business_econ"),
    ("engineering_electrical", "engineering_civil_arch"),
    ("cs_it_data", "business_econ"),
    ("cs_it_data", "accounting_finance"),
    ("accounting_finance", "business_econ"),
    ("business_econ", "comm_design"),
    ("psychology", "business_econ"),  # HR, marketing research, people roles
    ("psychology", "comm_design"),
    ("psychology", "social_humanities"),
    ("social_humanities", "business_econ"),
    ("social_humanities", "comm_design"),
]
# Majors a JD can ask for that a non-technical degree can't stand in for: a psychology or
# law graduate isn't a weaker fit for "S1 Teknik Mesin/Industri", they're the wrong pool.
_TECHNICAL_FAMILIES = frozenset(
    {"engineering_process", "engineering_electrical", "engineering_civil_arch", "cs_it_data", "health_pharma"}
)
_BROAD_COMPAT: dict[str, set[str]] = {fam: {fam} for fam in _MAJOR_FAMILIES}
for _a, _b in _BROAD_EDGES:
    _BROAD_COMPAT[_a].add(_b)
    _BROAD_COMPAT[_b].add(_a)

_ALL_MAJORS = re.compile(
    r"all majors?|semua jurusan|segala jurusan|seluruh jurusan|semua program studi|semua prodi|"
    r"any (?:major|discipline|field|background|degree)|all (?:disciplines|backgrounds|fields of study)|"
    r"jurusan apa saja|from any (?:major|discipline)|berbagai jurusan|semua latar belakang",
    re.IGNORECASE,
)
_DEGREE_CONTEXT = re.compile(
    r"\bdegree\b|bachelor|sarjana|\bs-?1\b|\bd-?3\b|\bd-?4\b|diploma|jurusan|\bmajors?\b|majoring|"
    r"graduate (?:of|from|in)|graduated (?:from|in)|fresh graduates? (?:s-?1|d-?3|teknik|jurusan)|lulusan|"
    r"background in|latar belakang|pendidikan|education|program studi|\bprodi\b|"
    r"fakultas|faculty|\bb\.?sc\b|\bb\.?eng\b",
    re.IGNORECASE,
)
_RELATED = re.compile(
    r"or related|or equivalent|or similar|related (?:field|major|discipline|degree)s?|atau (?:yang )?(?:terkait|"
    r"berhubungan|sejenis|setara|relevan)|jurusan (?:terkait|relevan)|bidang terkait|dan sejenisnya|"
    r"or other relevant|or relevant|relevant (?:field|major|discipline)|jurusan lain yang (?:relevan|terkait)",
    re.IGNORECASE,
)


_MAJOR_WINDOW = 160


def _major_families_in(text: str) -> set[str]:
    return {fam for fam, rx in _MAJOR_RES.items() if rx.search(text or "")}


def _jd_major_requirement(text: str) -> tuple[bool, set[str], bool]:
    """(all_majors, required families, related_ok) from the JD description."""
    if _ALL_MAJORS.search(text or ""):
        return True, set(), True
    families: set[str] = set()
    related = False
    for full_clause in _clauses(text):
        # Only look right after a degree cue: scraped JDs often have no line breaks, so a clause
        # can hold the whole description ("data architecture" far from "S1 ..." isn't a major).
        windows = [full_clause[m.start(): m.end() + _MAJOR_WINDOW] for m in _DEGREE_CONTEXT.finditer(full_clause)]
        if not windows:
            continue
        clause = " … ".join(windows)
        found = _major_families_in(clause)
        stripped = clause
        for fam in found:
            stripped = _MAJOR_STRIP_RES[fam].sub(" ", stripped)  # "Teknik Informatika" leaves no bare "Teknik"
        if _GENERIC_ENGINEERING.search(stripped):
            # "S1 Teknik (all disciplines)", "Engineering degree", "STEM" → any engineering, open-ended.
            found |= _ENGINEERING_GROUP
            if re.search(r"\bstem\b", stripped, re.IGNORECASE):
                found.add("cs_it_data")
            related = True
        if found:
            families |= found
            related = related or bool(_RELATED.search(clause))
    return False, families, related


def _is_exclusive(family: str, families: set[str], related: bool) -> bool:
    """Whether a required family, as phrased in this JD, shuts out other majors."""
    if family in ("law", "health_pharma", "engineering_civil_arch"):
        return True
    if family == "accounting_finance":
        return not related and "business_econ" not in families
    if family == "engineering_electrical":
        return not related and "engineering_process" not in families
    if family == "cs_it_data":
        return not related and not (families & _ENGINEERING_GROUP)
    return False


# ── (f) Function-tied MT / graduate programs ─────────────────────────────
# "Management Trainee (MT) Production" is a production track, not a generic MT: it hires
# engineering grads even when the scraped JD doesn't spell out majors (Vi's screenshot: an
# S1 Psikologi CV shown MT Production at a manufacturer as "75% Cocok").
_MT_TITLE = re.compile(
    r"management trainee|\bmt\b|graduate (?:development )?program|graduate trainee|\bgdp\b|"
    r"officer development program|\bodp\b|\bengineering development program\b|\bedp\b",
    re.IGNORECASE,
)
_MT_FUNCTIONS: list[tuple[str, re.Pattern[str], frozenset[str]]] = [
    (
        "production/engineering",
        re.compile(
            r"production|produksi|manufactur|manufaktur|plant|engineer|engineering|technical|teknik|"
            r"maintenance|quality|\bqc\b|\bqa\b|process|proses|operations? technolog|mining|tambang|\bedp\b",
            re.IGNORECASE,
        ),
        frozenset({"engineering_process", "engineering_electrical", "engineering_civil_arch", "health_pharma"}),
    ),
    (
        "IT",
        re.compile(r"\bit\b|information technology|technology|teknologi|digital|software|\bdata\b", re.IGNORECASE),
        frozenset({"cs_it_data", "engineering_process"}),
    ),
    (
        "finance",
        re.compile(r"financ|keuangan|accounting|akuntansi|\btax\b|pajak|treasury", re.IGNORECASE),
        frozenset({"accounting_finance", "business_econ"}),
    ),
]


def mt_function_majors(title: str) -> tuple[str, frozenset[str]] | None:
    """(function, majors that track hires) when ``title`` is an MT / graduate program tied to a
    function ("MT Production", "IT Graduate Program"); None for a general MT or any other job."""
    if not _MT_TITLE.search(title or ""):
        return None
    rest = _MT_TITLE.sub(" ", title)
    for name, pat, fams in _MT_FUNCTIONS:
        if pat.search(rest):
            return name, fams
    return None


def _user_major_families(cv: UserCV) -> set[str]:
    s = cv.structured
    return _major_families_in(s.major) or _major_families_in(s.degree)


# ── (c) GPA ──────────────────────────────────────────────────────────────

_JD_GPA = re.compile(
    r"\b(?:ipk|gpa|cgpa|indeks prestasi(?: kumulatif)?)\b[^\d\n]{0,30}?([1-4][.,]\d{1,2})(?!\d)",
    re.IGNORECASE,
)
_CV_GPA = re.compile(r"(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:/\s*(\d{1,3}(?:[.,]\d{1,2})?))?")


def _to_float(raw: str) -> float:
    return float(raw.replace(",", "."))


def parse_min_gpa(text: str) -> float | None:
    """Lowest required IPK/GPA (4.0 scale) in a JD, ignoring "preferred / a plus" mentions."""
    values: list[float] = []
    for clause in _clauses(text):
        for m in _JD_GPA.finditer(clause):
            tail = clause[m.end(): m.end() + 40]
            head = clause[max(0, m.start() - 30): m.start()]
            if _PREFERRED.search(tail) or _PREFERRED.search(head):
                continue
            val = _to_float(m.group(1))
            if 2.0 <= val <= 4.0:
                values.append(val)
    return min(values) if values else None


def parse_cv_gpa(raw: str | None) -> float | None:
    """CV GPA on a 4.0 scale: '3.65/4.00' → 3.65, '3,7' → 3.7, '4.2/5' → 3.36; '85/100' → None."""
    if not raw:
        return None
    m = _CV_GPA.search(raw)
    if not m:
        return None
    val = _to_float(m.group(1))
    scale = _to_float(m.group(2)) if m.group(2) else (4.0 if val <= 4.0 else None)
    if not scale or scale not in (4.0, 5.0):
        return None
    val = val * 4.0 / scale
    return round(val, 2) if 0.0 < val <= 4.0 else None


# ── (d) Education level ──────────────────────────────────────────────────

_MASTERS = r"(?:s-?2|magister|master'?s?(?: degree)?|postgraduate|pascasarjana)"
_JD_REQUIRES_MASTERS = re.compile(
    rf"(?:minimal|minimum|min\.?|at least|wajib|harus|required|requires|must (?:have|hold|be))\s*"
    rf"(?:(?:a|an|pendidikan|lulusan|education|degree|holding|holds?)\s*)*:?\s*{_MASTERS}(?!\s*/\s*s-?1)\b"
    rf"|{_MASTERS}\s*(?:is\s*)?(?:required|wajib|mandatory|is a must)",
    re.IGNORECASE,
)
_CV_MASTERS = re.compile(r"\bs-?2\b|magister|master|\bm\.?sc\b|\bmba\b|\bm\.?eng\b|\bm\.?kom\b|\bm\.?m\b", re.IGNORECASE)
_CV_BELOW = re.compile(
    r"\bs-?1\b|\bd-?[34]\b|bachelor|sarjana|diploma|\bb\.?sc\b|\bb\.?eng\b|\bs\.t\b|\bs\.kom\b|\bs\.e\b",
    re.IGNORECASE,
)


def _jd_requires_masters(text: str) -> bool:
    for clause in _clauses(text):
        if _JD_REQUIRES_MASTERS.search(clause) and not _PREFERRED.search(clause):
            return True
    return False


# Levels named in a JD ("Pendidikan min. SMA/SMK", "Lulusan D3", "S1 Teknik Kimia").
_JD_LEVELS: list[tuple[int, re.Pattern[str]]] = [
    (5, re.compile(rf"\b{_MASTERS}\b", re.IGNORECASE)),
    (4, re.compile(r"\bs-?1\b|\bd-?iv\b|\bd-?4\b|sarjana|bachelor'?s?|\bundergraduate\b|\bstrata[ -]?1\b"
                   r"|university (?:degree|graduate)|\bdegree in\b|\bdegree\b", re.IGNORECASE)),
    (3, re.compile(r"\bd-?3\b|\bd-?iii\b|diploma (?:3|iii)\b|ahli madya", re.IGNORECASE)),
    # Roman D-I / D-II only as written in caps with a hyphen ("D-I") or as "DII": a bare "di" is the
    # Indonesian preposition ("ditempatkan di Tangerang", "DI Yogyakarta") and used to mark every
    # such JD as a D1-level job, hiding it from every S1 holder as "overqualified".
    (2, re.compile(r"\bd-?[12]\b|(?-i:\bD-I{1,2}\b|\bDII\b)|diploma (?:1|2|i|ii)\b", re.IGNORECASE)),
    (1, re.compile(r"\bsma\b|\bsmk\b|\bstm\b|\bslta\b|\bsmu\b|\bma\s*/|sederajat|high school|\bpaket c\b", re.IGNORECASE)),
]


def _jd_max_education_level(text: str) -> int | None:
    found = [level for level, pat in _JD_LEVELS if pat.search(text or "")]
    return max(found) if found else None


_CV_LEVELS: list[tuple[int, re.Pattern[str]]] = [
    (5, _CV_MASTERS),
    (4, re.compile(r"\bs-?1\b|\bd-?4\b|\bd-?iv\b|bachelor|sarjana|\bb\.?sc\b|\bb\.?eng\b|\bs\.t\b|\bs\.kom\b"
                   r"|\bs\.e\b|\bs\.si\b|\bs\.h\b|\bs\.psi\b|\bs\.ked\b|\bs\.ikom\b|\bs\.pd\b|\bs\.farm\b|\bs\.kep\b",
                   re.IGNORECASE)),
    (3, re.compile(r"\bd-?3\b|\bd-?iii\b|diploma|ahli madya|\ba\.md\b", re.IGNORECASE)),
]


def cv_education_rank(cv: UserCV) -> int | None:
    text = f"{cv.structured.degree} {cv.structured.major}"
    for level, pat in _CV_LEVELS:
        if pat.search(text):
            return level
    return None


def _cv_education_level(cv: UserCV) -> str | None:
    """'S2', 'S1_OR_BELOW', or None when unknown."""
    text = f"{cv.structured.degree} {cv.structured.major}"
    if _CV_MASTERS.search(text):
        return "S2"
    if _CV_BELOW.search(text):
        return "S1_OR_BELOW"
    return None


# ── Public API ───────────────────────────────────────────────────────────


@functools.lru_cache(maxsize=4096)
def _cached_extract_job_requirements(title: str, description: str) -> JobRequirements:
    job = Job(external_id="", source="", title=title, company="", location="", apply_url="", description_text=description)
    all_majors, families, related = _jd_major_requirement(description)
    return JobRequirements(
        required_languages=_required_languages(job),
        all_majors=all_majors,
        major_families=families,
        major_related_ok=related,
        min_gpa=parse_min_gpa(description),
        requires_masters=_jd_requires_masters(f"{title}\n{description}"),
        max_education_level=_jd_max_education_level(f"{title}\n{description}"),
    )


def extract_job_requirements(job: Job) -> JobRequirements:
    return _cached_extract_job_requirements(job.title or "", job.description_text or "")


def check_eligibility(cv: UserCV, job: Job, reqs: JobRequirements | None = None) -> EligibilityResult:
    """Apply the hard rules (first failure wins) and collect soft penalties/notes."""
    reqs = reqs or extract_job_requirements(job)
    result = EligibilityResult()

    def fail(reason: str) -> EligibilityResult:
        return EligibilityResult(passed=False, hard_reason=reason, soft_notes=result.soft_notes)

    # (a) Mandatory niche language.
    for lang in reqs.required_languages:
        if not _cv_knows_language(cv, lang):
            return fail(f"Requires {lang}, which is not on your CV")

    # (d) Education level.
    if reqs.requires_masters and _cv_education_level(cv) == "S1_OR_BELOW":
        return fail("Requires a Master's degree (S2)")

    # (e) Overqualified: an SMA/SMK/D1/D2-level job (operator, helper) shown to a degree holder
    # scored as a "90% fit" (Vi's recording: an SMK/D1 production job for a Chemical Engineering S1).
    # "Min. D3" stays open to S1 grads: that's normal for staff roles in Indonesia.
    cv_rank = cv_education_rank(cv)
    if cv_rank is not None and cv_rank >= 4 and reqs.max_education_level is not None and reqs.max_education_level <= 2:
        return fail("Asks for SMA/SMK/D1-level education; you're overqualified")

    # (b) Major family.
    user_fams = _user_major_families(cv)
    if user_fams and reqs.major_families and not reqs.all_majors:
        broad_ok = any(_BROAD_COMPAT[u] & reqs.major_families for u in user_fams)
        strict_ok = bool(user_fams & reqs.major_families)
        if not strict_ok:
            all_exclusive = all(
                _is_exclusive(f, reqs.major_families, reqs.major_related_ok) for f in reqs.major_families
            )
            if all_exclusive or (not broad_ok and reqs.major_families <= _TECHNICAL_FAMILIES):
                pretty = ", ".join(sorted(reqs.major_families))
                return fail(f"Requires a specific major ({pretty}) that doesn't match yours")
            if not broad_ok:
                result.soft_penalty += MAJOR_MISMATCH_PENALTY
                result.soft_notes.append(
                    "Major differs from the JD's preferred majors ("
                    + ", ".join(sorted(reqs.major_families)) + ")"
                )

    # (f) MT / graduate program tied to a function. Passes when the JD opens it to all majors
    # or names the candidate's major; otherwise the candidate's major must be one that track hires.
    track = mt_function_majors(job.title or "")
    if track and user_fams and not reqs.all_majors and not (user_fams & reqs.major_families):
        name, track_fams = track
        if not (user_fams & track_fams):
            return fail(f"{job.title} is a {name} track that hires {', '.join(sorted(track_fams))} majors")

    # (c) GPA / IPK.
    user_gpa = parse_cv_gpa(cv.structured.gpa)
    if reqs.min_gpa is not None and user_gpa is not None:
        gap = round(reqs.min_gpa - user_gpa, 2)
        if gap > GPA_HARD_GAP:
            return fail(f"Minimum GPA {reqs.min_gpa:.2f}; yours is {user_gpa:.2f}")
        if gap > GPA_TOLERANCE:
            result.soft_penalty += GPA_SOFT_PENALTY
            result.soft_notes.append(f"GPA {user_gpa:.2f} is slightly below the minimum {reqs.min_gpa:.2f}")

    result.soft_penalty = round(min(result.soft_penalty, MAX_SOFT_PENALTY), 3)
    return result
