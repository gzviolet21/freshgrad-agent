"""Recruiter-grade, single-column ATS CV as an editable Word (.docx) file.

Two entry points:

* ``build_tailored_cv_docx(user, cv, job, tailoring) -> (filename, bytes)`` — the user's CV
  rewritten for one job (same content as the 1-page PDF from ``app.ai.cv_pdf``).
* ``build_blank_ats_template_docx(lang="en") -> (filename, bytes)`` — a fillable template
  plus a "HOW TO USE THIS TEMPLATE" guide page, for users without a usable CV.

Layout rules (what ATS parsers and Indonesian recruiters both read cleanly): A4, 0.6 in
margins, one column, Calibri 10pt, no text boxes / icons / photos / tables in the CV body,
uppercase bold section headings with a bottom rule, dates right-aligned on a tab stop.

``build_cv_content()`` is shared with the PDF renderer so both files say the same thing.
Wiring a web route takes ~10 lines::

    from app.ai.cv_docx import DOCX_MIME, build_tailored_cv_docx
    filename, data = await asyncio.to_thread(build_tailored_cv_docx, user, cv, job, tailoring)
    return Response(data, media_type=DOCX_MIME,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
"""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Iterable, Optional

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_BREAK, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Mm, Pt, RGBColor

from app.ai.cv_structure import (
    CVEntry,
    ParsedCV,
    check_rewrite,
    detect_language,
    job_terms,
    keyword_in_cv,
    parse_cv_sections,
    relevance,
    split_top_level_commas,
)
from app.i18n import lang_of
from app.models import Job, TailoringResult, User, UserCV

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

# Palette / type scale shared with the PDF renderer.
INK = "141413"
TEAL = "0F766E"
MUTED = "4B5563"
RULE = "9CA3AF"
FONT = "Calibri"
BODY_PT = 10
NAME_PT = 15
ROLE_PT = 10.5
HEADING_PT = 10.5
MARGIN_IN = 0.6
A4_WIDTH_MM = 210
A4_HEIGHT_MM = 297

# ── contact extraction ──────────────────────────────────────────────────

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<![\d+])(?:\+62|62|0)[\s\-.]?8[0-9][0-9\s\-.]{6,14}[0-9](?!\d)")
_LINKEDIN_RE = re.compile(r"(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/in/[A-Za-z0-9\-_%]+/?", re.I)
_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?"
    r"(?:github\.com/[A-Za-z0-9\-_.]+|behance\.net/[A-Za-z0-9\-_.]+|dribbble\.com/[A-Za-z0-9\-_.]+|"
    r"medium\.com/@?[A-Za-z0-9\-_.]+|[A-Za-z0-9\-]+\.(?:github\.io|carrd\.co|notion\.site|vercel\.app|netlify\.app)"
    r"(?:/[A-Za-z0-9\-_./]*)?)",
    re.I,
)
_CITY_RE = re.compile(
    r"\b(Jakarta(?:\s+(?:Selatan|Pusat|Barat|Timur|Utara))?|Tangerang(?:\s+Selatan)?|Bekasi|Bogor|Depok|"
    r"Cikarang|Karawang|Serang|Cilegon|Bandung|Cimahi|Semarang|Yogyakarta|Sleman|Bantul|Surakarta|Solo|"
    r"Surabaya|Sidoarjo|Gresik|Malang|Medan|Palembang|Pekanbaru|Padang|Batam|Bandar\s+Lampung|"
    r"Balikpapan|Samarinda|Banjarmasin|Pontianak|Makassar|Manado|Denpasar|Bali)\b",
    re.I,
)
_REGION_WORDS = {"jabodetabek", "indonesia", "remote", "sea", "singapore", "malaysia", "remote apac"}


def _clean_url(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url.strip()).rstrip("/")


def extract_contact_parts(raw_text: str, user: Optional[User] = None) -> list[str]:
    """``[City, Phone, Email, LinkedIn, Portfolio]`` (missing ones left out), from the CV header."""
    text = raw_text or ""
    head = text[:600]
    parts: list[str] = []

    city = ""
    if m := _CITY_RE.search(head):
        city = m.group(1).title().replace("Dki", "DKI")
    elif user and user.target_locations:
        first = user.target_locations[0].strip()
        if first and first.lower() not in _REGION_WORDS and "/" not in first:
            city = first
    if city:
        parts.append(city)
    if m := _PHONE_RE.search(text):
        parts.append(re.sub(r"[\s.]+", " ", m.group(0)).strip())
    if m := _EMAIL_RE.search(text):
        parts.append(m.group(0))
    if m := _LINKEDIN_RE.search(text):
        parts.append(_clean_url(m.group(0)))
    if m := _URL_RE.search(text):
        parts.append(_clean_url(m.group(0)))
    return list(dict.fromkeys(parts))


# ── filename ───────────────────────────────────────────────────────────

_COMPANY_NOISE_RE = re.compile(r"^\s*(?:PT\.?|CV\.?)\s+|\s*,?\s*(?:Tbk\.?|\(Persero\)|Persero)\s*$", re.I)


def _slug(text: str, max_len: int) -> str:
    ascii_text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", ascii_text.strip()).strip("_")
    return cleaned[:max_len].strip("_")


def cv_filename(full_name: str, company: str = "", role: str = "", ext: str = "docx", max_stem: int = 72) -> str:
    """``CV_[Full_Name]_[Company]_[Role].<ext>``: ASCII slug, stem capped at ``max_stem`` chars."""
    company = (company or "").strip()
    for _ in range(3):  # "PT Bank X (Persero) Tbk" needs more than one pass
        company = _COMPANY_NOISE_RE.sub("", company).strip()
    parts = [p for p in (_slug(full_name, 28) or "Candidate", _slug(company, 22), _slug(role, 28)) if p]
    stem = "CV_" + "_".join(parts)
    stem = stem[:max_stem].rstrip("_")
    return f"{stem}.{ext.lstrip('.')}"


# ── shared CV content model ────────────────────────────────────────────


@dataclass
class EntryBlock:
    """One experience / organization / project entry: a bold heading line, an optional
    right-aligned date, and bullet lines."""

    heading: str = ""
    date: str = ""
    bullets: list[str] = field(default_factory=list)
    sub: str = ""  # second header line as written in the CV (role, GPA...), shown in italics
    scores: list[float] = field(default_factory=list)  # job relevance per bullet (for page fitting)


@dataclass
class CVContent:
    lang: str
    full_name: str
    target_role: str
    contact: list[str]
    labels: dict[str, str]
    profile: str
    education: list[EntryBlock]
    tailored_bullets: list[str]
    experience: list[EntryBlock]
    leadership: list[EntryBlock]
    projects: list[EntryBlock]
    skills: list[tuple[str, str]]  # (category label, comma-separated values); "" label = plain line
    company: str = ""
    achievements: list[str] = field(default_factory=list)
    # How the content was built: "structured" (sections rebuilt from the CV text) or "summary".
    source: str = "summary"
    # Tailored bullets / job-ad keywords dropped because the CV doesn't back them up.
    rejected_rewrites: list[str] = field(default_factory=list)
    unbacked_keywords: list[str] = field(default_factory=list)


LABELS = {
    "en": {
        "profile": "PROFILE",
        "education": "EDUCATION",
        "experience": "WORK EXPERIENCE",
        "achievements": "ACHIEVEMENTS",
        "experience_tailored": "RELEVANT EXPERIENCE & TAILORED HIGHLIGHTS",
        "leadership": "LEADERSHIP & ORGANIZATIONS",
        "projects": "PROJECTS",
        "skills": "SKILLS & CERTIFICATIONS",
        "technical": "Technical",
        "methods": "Methods / ATS Keywords",
        "certifications": "Certifications",
        "languages": "Languages",
        "gpa": "GPA",
        "highlights": "Tailored highlights",
    },
    "id": {
        "profile": "PROFIL",
        "education": "PENDIDIKAN",
        "experience": "PENGALAMAN KERJA",
        "achievements": "PRESTASI",
        "experience_tailored": "PENGALAMAN RELEVAN & POIN UNGGULAN",
        "leadership": "KEPEMIMPINAN & ORGANISASI",
        "projects": "PROYEK",
        "skills": "KEAHLIAN & SERTIFIKASI",
        "technical": "Teknis",
        "methods": "Metode / Kata Kunci ATS",
        "certifications": "Sertifikasi",
        "languages": "Bahasa",
        "gpa": "IPK",
        "highlights": "Poin unggulan",
    },
}

_LEADERSHIP_RE = re.compile(
    r"\b(himpunan|hima|bem|ukm|organisasi|organization|student\s+(?:association|union|council|club)|"
    r"ketua|wakil\s+ketua|president|vice\s+president|head\s+of|kepala\s+divisi|koordinator|coordinator|"
    r"committee|panitia|kepanitiaan|volunteer|relawan|sukarelawan|ambassador|duta|"
    r"komunitas|community|senat|mentor|asisten\s+dosen|teaching\s+assistant|aiesec|enactus)\b",
    re.I,
)
_PROJECT_RE = re.compile(
    r"\b(project|proyek|projek|skripsi|thesis|tugas\s+akhir|capstone|final\s+year|penelitian|research|"
    r"hackathon|competition|lomba|kompetisi|portfolio|built|developed|designed|prototype|kerja\s+praktek|kp)\b",
    re.I,
)
_WORK_RE = re.compile(
    r"\b(intern|internship|magang|pkl|staff|staf|assistant|asisten|officer|analyst|engineer|trainee|"
    r"part[\s-]*time|freelance|kontrak|contract|pt\.?\s|tbk|company|perusahaan|bank|kerja)\b",
    re.I,
)
_MONTH = (
    r"(?:jan(?:uari|uary)?|feb(?:ruari|ruary)?|mar(?:et|ch)?|apr(?:il)?|mei|may|jun[ei]?|jul[iy]?|"
    r"agu(?:stus)?|aug(?:ust)?|sep(?:t(?:ember)?)?|okt(?:ober)?|oct(?:ober)?|nov(?:ember)?|des(?:ember)?|dec(?:ember)?)\.?"
)
_DATE_RANGE_RE = re.compile(
    rf"\(?\s*((?:{_MONTH}\s+)?(?:19|20)\d{{2}}\s*(?:-|–|—|to|s/d|sampai|hingga)\s*"
    rf"(?:(?:{_MONTH}\s+)?(?:19|20)\d{{2}}|present|sekarang|now|kini))\s*\)?"
    rf"|\(?\s*({_MONTH}\s+(?:19|20)\d{{2}})\s*\)?",
    re.I,
)
_HEAD_SPLIT_RE = re.compile(r"^(.{6,90}?)\s*(?::|\s[-–—|]\s)\s*(.{12,})$")
_TOOL_RE = re.compile(
    r"\b(excel|spreadsheet|word|powerpoint|office|google\s+(?:sheets|workspace)|sap|oracle|erp|accurate|myob|"
    r"zahir|jurnal|power\s*bi|tableau|looker|sql|mysql|postgres|python|r\b|java|javascript|typescript|c\+\+|"
    r"php|html|css|react|node|git|figma|canva|adobe|photoshop|illustrator|premiere|autocad|solidworks|"
    r"catia|ansys|matlab|minitab|spss|stata|etabs|sap2000|revit|sketchup|arcgis|qgis|hris|talenta|"
    r"linkedin\s+recruiter|jira|trello|notion|salesforce|hubspot|google\s+analytics|seo|sem|meta\s+ads|"
    r"plc|scada|hysys|aspen|unisim|labview|arduino|lims|brevet|pajak|e-?faktur|e-?spt|coretax|knime|"
    r"sharepoint|scikit|pandas|numpy|tensorflow|pytorch|ffmpeg|alteryx|qlik|dax|vba|power\s*automate)",
    re.I,
)
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall((text or "").lower()) if len(t) > 2}


def _dedupe(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for it in items:
        clean = re.sub(r"\s+", " ", (it or "")).strip(" •-–\t")
        key = clean.casefold()
        if clean and key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def _similar(a: str, b: str, threshold: float = 0.5) -> bool:
    """Same achievement worded twice (a bullet rewrite vs. the CV line it came from)?"""
    ta, tb = {t[:5] for t in _tokens(a)}, {t[:5] for t in _tokens(b)}
    if not ta or not tb:
        return False
    return len(ta & tb) / min(len(ta), len(tb)) >= threshold


def _sentence(text: str) -> str:
    text = text.strip()
    if text and text[-1] not in ".!?":
        text += "."
    return text[:1].upper() + text[1:] if text else text


def parse_entry(text: str) -> EntryBlock:
    """Split a free-text CV line into heading / right-aligned date / bullet."""
    raw = re.sub(r"\s+", " ", text or "").strip(" •-–")
    date = ""
    if m := _DATE_RANGE_RE.search(raw):
        date = (m.group(1) or m.group(2) or "").strip()
        raw = (raw[: m.start()] + " " + raw[m.end():]).strip(" ,;-–()")
        raw = re.sub(r"\s{2,}", " ", raw).replace("( )", "").replace("()", "").strip()
    if m := _HEAD_SPLIT_RE.match(raw):
        return EntryBlock(heading=m.group(1).strip(" ,;"), date=date, bullets=[_sentence(m.group(2))])
    if date:
        # "Finance Intern at PT X Jun 2024 - Aug 2024" → heading only, the date goes right.
        if len(raw) <= 90:
            return EntryBlock(heading=raw, date=date)
        return EntryBlock(date=date, bullets=[_sentence(raw)])
    return EntryBlock(bullets=[_sentence(raw)])


def classify_entry(text: str) -> str:
    """``experience`` | ``leadership`` | ``project`` for a free-text CV line."""
    lead = bool(_LEADERSHIP_RE.search(text))
    proj = bool(_PROJECT_RE.search(text))
    work = bool(_WORK_RE.search(text))
    if work and not lead:
        return "experience"
    if lead:
        return "leadership"
    if proj:
        return "project"
    return "experience"


_LEVEL_RE = re.compile(r"^\s*(S-?[123]|D-?[34]|Sarjana(?:\s+Terapan)?|Bachelor(?:'s)?(?:\s+(?:of|in)\s+\w+)?|"
                       r"Diploma(?:\s+[34])?|Master(?:'s)?|B\.?\s?(?:Sc|Eng|A)\.?)\b\.?\s*", re.I)


def _degree_text(degree: str, major: str) -> str:
    """"S1 Psikologi" + "Psikologi Industri" → "S1 Psikologi Industri" (no repeated words)."""
    degree = re.sub(r"\s+", " ", degree or "").strip()
    major = re.sub(r"\s+", " ", major or "").strip()
    if not major:
        return degree
    if not degree:
        return major
    if major.lower() in degree.lower():
        return degree
    m = _LEVEL_RE.match(degree)
    level = m.group(0).strip() if m else ""
    rest = degree[m.end():].strip() if m else degree
    if not rest or _tokens(rest) <= _tokens(major):
        return f"{level} {major}".strip()
    return f"{degree}, {major}"


# City for the right-aligned education meta when the CV doesn't say it.
_UNIVERSITY_CITY = (
    (re.compile(r"universitas\s+indonesia\b|\bUI\b|university\s+of\s+indonesia", re.I), "Depok"),
    (re.compile(r"institut\s+teknologi\s+bandung|\bITB\b|padjadjaran|unpad|telkom\s+university|parahyangan|unpar", re.I), "Bandung"),
    (re.compile(r"gadjah\s+mada|\bUGM\b|\bUNY\b|negeri\s+yogyakarta|islam\s+indonesia|\bUII\b|atma\s+jaya\s+yogyakarta|\bUPN\b.*yogyakarta", re.I), "Yogyakarta"),
    (re.compile(r"sebelas\s+maret|\bUNS\b|muhammadiyah\s+surakarta|\bUMS\b", re.I), "Surakarta"),
    (re.compile(r"institut\s+pertanian\s+bogor|\bIPB\b", re.I), "Bogor"),
    (re.compile(r"sepuluh\s+nopember|\bITS\b|airlangga|\bUNAIR\b|petra|ubaya|universitas\s+surabaya", re.I), "Surabaya"),
    (re.compile(r"diponegoro|\bUNDIP\b|negeri\s+semarang|\bUNNES\b", re.I), "Semarang"),
    (re.compile(r"brawijaya|\bUB\b|negeri\s+malang", re.I), "Malang"),
    (re.compile(r"binus|bina\s+nusantara|trisakti|tarumanagara|atma\s+jaya\b(?!\s+yogyakarta)|negeri\s+jakarta|\bUNJ\b|"
                r"prasetiya\s+mulya|universitas\s+pancasila|mercu\s+buana|esa\s+unggul|president\s+university", re.I), "Jakarta"),
    (re.compile(r"universitas\s+pelita\s+harapan|\bUPH\b|multimedia\s+nusantara|\bUMN\b|swiss\s+german", re.I), "Tangerang"),
    (re.compile(r"sumatera\s+utara|\bUSU\b", re.I), "Medan"),
    (re.compile(r"hasanuddin|\bUNHAS\b", re.I), "Makassar"),
    (re.compile(r"udayana", re.I), "Denpasar"),
    (re.compile(r"andalas", re.I), "Padang"),
    (re.compile(r"sriwijaya", re.I), "Palembang"),
)


def university_city(university: str) -> str:
    for rx, city in _UNIVERSITY_CITY:
        if rx.search(university or ""):
            return city
    return ""


def _phrase_case(skill: str) -> str:
    """"Root cause analysis" → "root cause analysis" mid-sentence; keep "SAP", "Power BI"."""
    words = skill.split()
    if len(words) > 1 and words[0][:1].isupper() and words[0][1:].islower() and all(w.islower() for w in words[1:]):
        return skill[:1].lower() + skill[1:]
    return skill


def _trim_summary(text: str, max_chars: int = 420) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= max_chars:
        return text
    sentences = re.split(r"(?<=[.!?])\s+", text)
    out = ""
    for sent in sentences:
        if len(out) + len(sent) + 1 > max_chars:
            break
        out = f"{out} {sent}".strip()
    return out or text[:max_chars].rsplit(" ", 1)[0] + "…"


def _template_profile(lang: str, s, job: Job, focus_skills: list[str], first_role: str) -> str:
    degree_text = _degree_text(s.degree, s.major)
    uni = (s.university or "").strip()
    focus = ", ".join(_phrase_case(x) for x in focus_skills) or ", ".join(s.inferred_roles[:2]) or job.title
    if lang == "id":
        first = f"Lulusan {degree_text or 'S1'}" + (f" dari {uni}" if uni else "")
        first += f" ({s.graduation_year})" if s.graduation_year else ""
        first += f" dengan IPK {s.gpa}" if s.gpa else ""
        second = f"Berfokus pada {focus}" + (f", dengan pengalaman sebagai {first_role}" if first_role else "")
        third = f"Melamar posisi {job.title} di {job.company}" if job.company else f"Melamar posisi {job.title}"
    else:
        first = f"{degree_text or 'Bachelor'} graduate" + (f" from {uni}" if uni else "")
        first += f" ({s.graduation_year})" if s.graduation_year else ""
        first += f" with a GPA of {s.gpa}" if s.gpa else ""
        second = f"Focused on {focus}" + (f", with hands-on experience as {first_role}" if first_role else "")
        third = f"Applying for the {job.title} role at {job.company}" if job.company else f"Applying for the {job.title} role"
    return " ".join(_sentence(x) for x in (first, second, third) if x)


def _cv_fact_text(cv: UserCV) -> str:
    """Everything the candidate actually wrote or that was parsed from it (for fact checks)."""
    s = cv.structured
    return " ".join([
        cv.raw_text or "", s.full_name, s.degree, s.major, s.university, s.summary, s.gpa or "",
        *s.skills, *s.projects_and_experience, *s.certifications, *s.languages,
    ])


_KEEP_END = (".", "!", "?", ")", "%")


def _ordered_block(entry: CVEntry, terms: dict[str, float], max_bullets: int) -> EntryBlock:
    scored = sorted(((-relevance(b, terms), i, b) for i, b in enumerate(entry.bullets)))
    bullets = [b for _, _, b in scored][:max_bullets]
    scores = [-sc for sc, _, _ in scored][:max_bullets]
    return EntryBlock(
        heading=entry.heading,
        date=entry.date,
        bullets=[_sentence(b) if not b.endswith(_KEEP_END) else b for b in bullets],
        sub=" | ".join(entry.sub),
        scores=scores,
    )



def _ordered_items(value: str, terms: dict[str, float]) -> str:
    items = split_top_level_commas(value.rstrip(","))
    # Job-relevant items first, otherwise the candidate's own order.
    ranked = sorted(((0 if relevance(it, terms) > 0 else 1, i, it) for i, it in enumerate(items)))
    return ", ".join(it for _, _, it in ranked)


def build_cv_content(
    user: User,
    cv: UserCV,
    job: Job,
    tailoring: TailoringResult,
    *,
    max_tailored: int = 4,
    max_entries: int = 6,
) -> CVContent:
    """Everything both the DOCX and PDF renderers print, already ordered and fact-checked.

    When the stored CV text has recognisable sections (``cv_structure.parse_cv_sections``),
    the CV is rebuilt from the candidate's own roles, dates and bullets and tailored by
    *ordering* them for the job; an AI bullet rewrite only replaces the bullet it rewrites
    and only if it adds no new numbers or job-ad terms. Otherwise it falls back to the
    stored summary fields with the same fact checks. No AI call is made here.
    """
    s = cv.structured
    raw = cv.raw_text or ""
    fact_text = _cv_fact_text(cv)
    parsed = parse_cv_sections(raw)
    lang = detect_language(raw) or ("id" if lang_of(user) == "id" else "en")
    lab = LABELS[lang]
    name = (s.full_name or user.name or "Candidate").strip()

    ats_all = _dedupe(tailoring.ats_keywords)
    ats = [k for k in ats_all if keyword_in_cv(k, fact_text)]
    unbacked = [k for k in ats_all if k not in ats]
    job_text = " ".join([job.description_text or "", *job.skills_required, *ats_all])
    terms = job_terms(job.title, job.description_text or "", [*job.skills_required, *ats])
    rewrites = _dedupe(tailoring.bullet_rewrites)
    rejected: list[str] = []

    cv_skills = _dedupe(s.skills)
    matched = [sk for sk in cv_skills if relevance(sk, terms) > 0]
    top_skills = _dedupe([*matched, *cv_skills])[:3]

    if parsed.is_structured:
        return _content_from_sections(
            parsed, user, cv, job, lang, lab, name, terms, rewrites, fact_text, job_text,
            ats, unbacked, top_skills,
        )

    # ── fallback: stored one-line summaries ──
    items = _dedupe(s.projects_and_experience)
    tailored: list[str] = []
    for rw in rewrites:
        chk = check_rewrite(rw, items, fact_text, job_text)
        if chk.ok:
            tailored.append(rw)
        else:
            rejected.append(rw)
    tailored = sorted(tailored, key=lambda b: -relevance(b, terms))[:max_tailored]

    experience: list[EntryBlock] = []
    leadership: list[EntryBlock] = []
    projects: list[EntryBlock] = []
    first_role = ""
    for it in sorted(items, key=lambda b: -relevance(b, terms)):
        block = parse_entry(it)
        kind = classify_entry(it)
        if kind == "experience" and block.heading and not first_role:
            first_role = block.heading
        if any(_similar(it, t) for t in tailored):
            # The tailored bullet above already says it: keep only the role / org / date line.
            if not (block.heading or block.date):
                continue
            block.bullets = []
        if len(experience) + len(leadership) + len(projects) >= max_entries:
            break
        {"experience": experience, "leadership": leadership, "project": projects}[kind].append(block)

    degree_text = _degree_text(s.degree, s.major)
    uni = (s.university or "").strip()
    edu_line = degree_text or ("Sarjana (S1)" if lang == "id" else "Bachelor's Degree")
    if uni:
        edu_line = f"{edu_line} — {uni}"
    edu_meta = " | ".join(p for p in (university_city(uni), str(s.graduation_year or "")) if p)
    education = [EntryBlock(heading=edu_line, date=edu_meta, bullets=[f"{lab['gpa']}: {s.gpa}"] if s.gpa else [])]

    all_skills = _dedupe([*matched, *cv_skills, *ats])
    technical = [sk for sk in all_skills if _TOOL_RE.search(sk)]
    methods = [sk for sk in all_skills if sk not in technical]
    skills: list[tuple[str, str]] = []
    if technical:
        skills.append((lab["technical"], ", ".join(technical[:12])))
    if methods:
        skills.append((lab["methods"], ", ".join(methods[:12])))
    if s.certifications:
        skills.append((lab["certifications"], ", ".join(_dedupe(s.certifications)[:6])))
    if s.languages:
        skills.append((lab["languages"], ", ".join(_dedupe(s.languages)[:5])))

    return CVContent(
        lang=lang,
        full_name=name,
        target_role=job.title.strip(),
        contact=extract_contact_parts(raw, user),
        labels=lab,
        profile=_template_profile(lang, s, job, top_skills, first_role),
        education=education,
        tailored_bullets=tailored,
        experience=experience,
        leadership=leadership,
        projects=projects,
        skills=skills,
        company=job.company,
        source="summary",
        rejected_rewrites=rejected,
        unbacked_keywords=unbacked,
    )


def _content_from_sections(
    parsed: ParsedCV,
    user: User,
    cv: UserCV,
    job: Job,
    lang: str,
    lab: dict[str, str],
    name: str,
    terms: dict[str, float],
    rewrites: list[str],
    fact_text: str,
    job_text: str,
    ats: list[str],
    unbacked: list[str],
    top_skills: list[str],
) -> CVContent:
    s = cv.structured
    sections = {k: [CVEntry(e.heading, list(e.sub), e.date, list(e.bullets)) for e in v]
                for k, v in parsed.sections.items()}

    # Apply AI rewrites only where they verifiably rewrite one of the CV's own bullets.
    slots = [(k, ei, bi) for k in ("experience", "projects", "leadership", "education")
             for ei, e in enumerate(sections.get(k, [])) for bi, _ in enumerate(e.bullets)]
    sources = [sections[k][ei].bullets[bi] for k, ei, bi in slots]
    replaced: set[int] = set()
    rejected: list[str] = []
    for rw in rewrites:
        chk = check_rewrite(rw, sources, fact_text, job_text)
        if chk.ok and chk.source_index not in replaced:
            k, ei, bi = slots[chk.source_index]
            sections[k][ei].bullets[bi] = rw
            replaced.add(chk.source_index)
        else:
            rejected.append(rw)

    caps = {"experience": 4, "projects": 3, "leadership": 2, "education": 3}
    blocks = {k: [_ordered_block(e, terms, caps[k]) for e in sections.get(k, [])] for k in caps}

    if not blocks["education"]:
        degree_text = _degree_text(s.degree, s.major)
        uni = (s.university or "").strip()
        heading = " — ".join(p for p in (uni, degree_text) if p) or degree_text
        if heading:
            blocks["education"] = [EntryBlock(heading=heading, date=str(s.graduation_year or ""),
                                              sub=f"{lab['gpa']} {s.gpa}" if s.gpa else "")]

    first_role = next((b.sub or b.heading for b in blocks["experience"] if b.heading), "")
    profile = _trim_summary(parsed.summary) if parsed.summary else _template_profile(lang, s, job, top_skills, first_role)

    skills: list[tuple[str, str]] = []
    langs_written = False
    for label, value in parsed.skill_groups:
        if label.lower() in ("languages", "language", "bahasa"):
            skills.append((lab["languages"], value))
            langs_written = True
            continue
        skills.append((label, _ordered_items(value, terms)))
    if not parsed.skill_groups and s.skills:
        cv_skills = _dedupe(s.skills)
        technical = [sk for sk in cv_skills if _TOOL_RE.search(sk)]
        methods = [sk for sk in cv_skills if sk not in technical]
        if technical:
            skills.append((lab["technical"], _ordered_items(", ".join(technical[:14]), terms)))
        if methods:
            skills.append((lab["methods"].split(" /")[0], _ordered_items(", ".join(methods[:14]), terms)))
    certs = parsed.certifications or _dedupe(s.certifications)
    if certs:
        skills.append((lab["certifications"], "; ".join(certs[:6])))
    if not langs_written and (parsed.languages or s.languages):
        skills.append((lab["languages"], ", ".join(_dedupe(parsed.languages or s.languages)[:5])))

    return CVContent(
        lang=lang,
        full_name=name,
        target_role=job.title.strip(),
        contact=extract_contact_parts(cv.raw_text, user),
        labels=lab,
        profile=profile,
        education=blocks["education"],
        tailored_bullets=[],
        experience=blocks["experience"],
        leadership=blocks["leadership"],
        projects=blocks["projects"],
        skills=skills,
        company=job.company,
        achievements=list(parsed.achievements),
        source="structured",
        rejected_rewrites=rejected,
        unbacked_keywords=unbacked,
    )


# ── python-docx helpers ────────────────────────────────────────────────


def _rgb(hex_color: str) -> RGBColor:
    return RGBColor.from_string(hex_color)


def _set_run_font(run, size: float = BODY_PT, bold: bool = False, color: str = INK, italic: bool = False) -> None:
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = _rgb(color)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rfonts.set(qn(attr), FONT)


def _bottom_border(paragraph, color: str = RULE, size: int = 6) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), color)
    pbdr.append(bottom)
    ppr.append(pbdr)


def _new_document():
    doc = Document()
    section = doc.sections[0]
    section.page_width = Mm(A4_WIDTH_MM)
    section.page_height = Mm(A4_HEIGHT_MM)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Inches(MARGIN_IN))
    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(BODY_PT)
    normal.font.color.rgb = _rgb(INK)
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rfonts.set(qn(attr), FONT)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.line_spacing = 1.08
    doc.core_properties.title = "Curriculum Vitae"
    doc.core_properties.author = ""
    doc.core_properties.comments = ""
    return doc


def _content_width(doc) -> int:
    section = doc.sections[0]
    return section.page_width - section.left_margin - section.right_margin


def _para(doc, text: str = "", *, size: float = BODY_PT, bold: bool = False, color: str = INK,
          after: float = 0, before: float = 0, italic: bool = False):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(after)
    p.paragraph_format.space_before = Pt(before)
    if text:
        _set_run_font(p.add_run(text), size=size, bold=bold, color=color, italic=italic)
    return p


def _heading(doc, text: str) -> None:
    p = _para(doc, text.upper(), size=HEADING_PT, bold=True, before=9, after=3)
    p.paragraph_format.keep_with_next = True
    _bottom_border(p)


def _line_with_right(doc, left: str, right: str = "", *, bold: bool = True, before: float = 3) -> None:
    p = _para(doc, before=before)
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.tab_stops.add_tab_stop(_content_width(doc), WD_TAB_ALIGNMENT.RIGHT)
    _set_run_font(p.add_run(left), bold=bold)
    if right:
        _set_run_font(p.add_run("\t" + right), color=MUTED)


def _bullet(doc, text: str) -> None:
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(1.5)
    p.paragraph_format.left_indent = Inches(0.2)
    p.paragraph_format.first_line_indent = Inches(-0.15)
    _set_run_font(p.add_run(text))


def _label_value(doc, label: str, value: str) -> None:
    p = _para(doc, after=1.5)
    if label:
        _set_run_font(p.add_run(f"{label}: "), bold=True)
    _set_run_font(p.add_run(value))


def _entries(doc, blocks: list[EntryBlock]) -> None:
    for block in blocks:
        if block.heading or block.date:
            _line_with_right(doc, block.heading or "", block.date)
        if block.sub:
            p = _para(doc, block.sub, italic=True, color=MUTED)
            p.paragraph_format.keep_with_next = True
        for b in block.bullets:
            _bullet(doc, b)


def _header(doc, name: str, role: str, contact: list[str]) -> None:
    _para(doc, name, size=NAME_PT, bold=True)
    if role:
        _para(doc, role, size=ROLE_PT, color=TEAL, after=1)
    if contact:
        _para(doc, " | ".join(contact), size=9, color=MUTED, after=2)


def render_cv_docx(content: CVContent) -> bytes:
    doc = _new_document()
    lab = content.labels
    _header(doc, content.full_name, content.target_role, content.contact)

    _heading(doc, lab["profile"])
    _para(doc, content.profile, after=1)

    if content.education:
        _heading(doc, lab["education"])
        _entries(doc, content.education)

    if content.tailored_bullets or content.experience:
        _heading(doc, lab["experience_tailored"] if content.tailored_bullets else lab["experience"])
        for b in content.tailored_bullets:
            _bullet(doc, b)
        _entries(doc, content.experience)

    if content.leadership:
        _heading(doc, lab["leadership"])
        _entries(doc, content.leadership)

    if content.projects:
        _heading(doc, lab["projects"])
        _entries(doc, content.projects)

    if content.skills:
        _heading(doc, lab["skills"])
        for label, value in content.skills:
            _label_value(doc, label, value)

    if content.achievements:
        _heading(doc, lab["achievements"])
        for a in content.achievements:
            _bullet(doc, a)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_tailored_cv_docx(
    user: User,
    cv: UserCV,
    job: Job,
    tailoring: TailoringResult,
) -> tuple[str, bytes]:
    """Render the tailored single-column ATS CV as an editable ``.docx``: ``(filename, bytes)``."""
    from app.ai.cv_pdf import fit_cv_content  # local import: cv_pdf imports this module

    content = fit_cv_content(build_cv_content(user, cv, job, tailoring))
    filename = cv_filename(content.full_name, job.company, job.title, "docx")
    return filename, render_cv_docx(content)


# ── blank fillable template + guide ────────────────────────────────────

_BLANK = {
    "en": {
        "name": "[FULL NAME]",
        "role": "[Target Role, e.g. Finance Staff]",
        "contact": ["[City]", "[Phone, e.g. 0812 3456 7890]", "[professional.email@gmail.com]",
                    "[linkedin.com/in/yourname]", "[Portfolio link, optional]"],
        "profile": ("[2–3 factual sentences: degree, university and graduation year; your focus area and "
                    "strongest skills; the role you are applying for. No adjectives like 'hardworking'.]"),
        "edu_line": "[Degree, Major] — [University]",
        "edu_meta": "[City] | [Month Year – Month Year]",
        "edu_details": ["GPA/IPK: [3.xx/4.00] (write it if ≥ 3.00)", "[Relevant coursework, thesis title or award]"],
        "exp_head": "[Job Title / Intern Role] — [Company]",
        "exp_meta": "[City] | [Month Year – Month Year]",
        "exp_bullets": ["[Action verb + what you did + tool/method + measurable result]",
                        "[Example: Reconciled 300+ monthly bank transactions in Excel, cutting close time by 2 days]"],
        "org_head": "[Position] — [Organization / Committee]",
        "org_bullets": ["[What you led or organized + scale (people, budget, participants) + outcome]"],
        "proj_head": "[Project or Thesis Title]",
        "proj_meta": "[Month Year]",
        "proj_bullets": ["[Problem → what you built/analysed with which tools → result]"],
        "skills": [("Technical", "[Excel (Pivot, VLOOKUP), SAP, Power BI, AutoCAD …]"),
                   ("Methods / ATS Keywords", "[Copy exact keywords from the job ad: e.g. Accounts Payable, Recruitment]"),
                   ("Certifications", "[Name — Issuer (Year)]"),
                   ("Languages", "[Indonesian (Native), English (Professional, TOEFL ITP 550)]")],
    },
    "id": {
        "name": "[NAMA LENGKAP]",
        "role": "[Posisi yang Dilamar, mis. Finance Staff]",
        "contact": ["[Kota]", "[No. HP, mis. 0812 3456 7890]", "[email.profesional@gmail.com]",
                    "[linkedin.com/in/namakamu]", "[Link portofolio, opsional]"],
        "profile": ("[2–3 kalimat faktual: gelar, kampus dan tahun lulus; bidang fokus dan keahlian utama; "
                    "posisi yang dilamar. Hindari kata seperti 'pekerja keras'.]"),
        "edu_line": "[Gelar, Jurusan] — [Universitas]",
        "edu_meta": "[Kota] | [Bulan Tahun – Bulan Tahun]",
        "edu_details": ["IPK: [3,xx/4,00] (cantumkan jika ≥ 3,00)", "[Mata kuliah relevan, judul skripsi atau prestasi]"],
        "exp_head": "[Jabatan / Posisi Magang] — [Perusahaan]",
        "exp_meta": "[Kota] | [Bulan Tahun – Bulan Tahun]",
        "exp_bullets": ["[Kata kerja aktif + apa yang dikerjakan + alat/metode + hasil terukur]",
                        "[Contoh: Merekonsiliasi 300+ transaksi bank per bulan di Excel, mempercepat closing 2 hari]"],
        "org_head": "[Jabatan] — [Organisasi / Kepanitiaan]",
        "org_bullets": ["[Apa yang kamu pimpin + skala (orang, anggaran, peserta) + hasil]"],
        "proj_head": "[Judul Proyek atau Skripsi]",
        "proj_meta": "[Bulan Tahun]",
        "proj_bullets": ["[Masalah → apa yang dibuat/dianalisis dengan alat apa → hasil]"],
        "skills": [("Teknis", "[Excel (Pivot, VLOOKUP), SAP, Power BI, AutoCAD …]"),
                   ("Metode / Kata Kunci ATS", "[Salin kata kunci persis dari iklan loker: mis. Accounts Payable, Rekrutmen]"),
                   ("Sertifikasi", "[Nama — Penerbit (Tahun)]"),
                   ("Bahasa", "[Indonesia (Native), Inggris (Profesional, TOEFL ITP 550)]")],
    },
}

GUIDE = {
    "en": {
        "title": "HOW TO USE THIS TEMPLATE",
        "intro": ("Replace every [bracket] with your own details, delete sections you cannot fill honestly, "
                  "and keep the CV to one page. Delete this guide page before you send the file."),
        "bullets_title": "Weak vs strong bullets",
        "bullets_head": ("Weak", "Strong"),
        "bullets": [
            ("Responsible for social media.", "Grew the faculty Instagram from 1.2k to 4.8k followers in 6 months with a weekly content calendar."),
            ("Helped the finance team.", "Reconciled 300+ bank transactions per month in Excel and flagged 12 posting errors before closing."),
            ("Joined the event committee.", "Coordinated logistics for a 400-participant career expo with a team of 15 and a Rp 25 juta budget."),
            ("Did a thesis about quality.", "Applied DMAIC and Minitab to a bottling line, cutting the defect rate from 4.1% to 2.3% (thesis)."),
        ],
        "cut_title": "Words to cut",
        "cut_head": ("Cut", "Write instead"),
        "cut": [
            ("Hardworking, passionate, fast learner", "Show it: a result with a number"),
            ("Responsible for / Tasked with", "Led, Built, Analysed, Reduced, Increased"),
            ("Helped / Assisted with", "The exact part you did"),
            ("Various / Many / Etc.", "The real count: 3 clients, 120 invoices"),
            ("References available upon request", "Delete the line"),
        ],
        "rules_title": "ATS rules",
        "rules": [
            "One column, no tables, text boxes, icons, photos or graphics in the CV itself.",
            "Standard headings (PROFILE, EDUCATION, WORK EXPERIENCE, SKILLS) so the parser finds each section.",
            "Copy exact keywords from the job ad into Skills and bullets (only the ones you really have).",
            "Dates as Month Year – Month Year, right-aligned; newest first.",
            "Save as .docx or a text-based PDF named CV_Full_Name_Company_Role.",
            "No photo, age, religion or marital status unless the job ad asks for them.",
        ],
    },
    "id": {
        "title": "CARA MEMAKAI TEMPLATE INI",
        "intro": ("Ganti setiap [kurung siku] dengan datamu, hapus bagian yang tidak bisa diisi dengan jujur, "
                  "dan jaga CV tetap satu halaman. Hapus halaman panduan ini sebelum mengirim file."),
        "bullets_title": "Poin lemah vs poin kuat",
        "bullets_head": ("Lemah", "Kuat"),
        "bullets": [
            ("Bertanggung jawab atas media sosial.", "Menaikkan Instagram fakultas dari 1,2rb ke 4,8rb pengikut dalam 6 bulan lewat kalender konten mingguan."),
            ("Membantu tim keuangan.", "Merekonsiliasi 300+ transaksi bank per bulan di Excel dan menemukan 12 salah posting sebelum closing."),
            ("Ikut kepanitiaan acara.", "Mengoordinasi logistik career expo 400 peserta bersama 15 orang dengan anggaran Rp 25 juta."),
            ("Skripsi tentang kualitas.", "Menerapkan DMAIC dan Minitab di lini pengisian botol, menurunkan cacat dari 4,1% ke 2,3% (skripsi)."),
        ],
        "cut_title": "Kata yang perlu dihapus",
        "cut_head": ("Hapus", "Ganti dengan"),
        "cut": [
            ("Pekerja keras, passionate, cepat belajar", "Buktikan: hasil dengan angka"),
            ("Bertanggung jawab atas / Bertugas", "Memimpin, Membangun, Menganalisis, Menurunkan, Menaikkan"),
            ("Membantu", "Bagian persis yang kamu kerjakan"),
            ("Berbagai / Banyak / Dll.", "Jumlah nyata: 3 klien, 120 invoice"),
            ("Referensi tersedia bila diminta", "Hapus barisnya"),
        ],
        "rules_title": "Aturan ATS",
        "rules": [
            "Satu kolom, tanpa tabel, text box, ikon, foto atau grafik di CV.",
            "Judul bagian standar (PROFIL, PENDIDIKAN, PENGALAMAN KERJA, KEAHLIAN) agar parser menemukan tiap bagian.",
            "Salin kata kunci persis dari iklan loker ke Keahlian dan poin pengalaman (yang benar-benar kamu kuasai).",
            "Tanggal ditulis Bulan Tahun – Bulan Tahun, rata kanan; terbaru di atas.",
            "Simpan sebagai .docx atau PDF berbasis teks dengan nama CV_Nama_Lengkap_Perusahaan_Posisi.",
            "Tanpa foto, umur, agama atau status pernikahan kecuali diminta di iklan loker.",
        ],
    },
}


def _guide_table(doc, head: tuple[str, str], rows: list[tuple[str, str]]) -> None:
    table = doc.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for cell, text in zip(table.rows[0].cells, head):
        cell.text = ""
        _set_run_font(cell.paragraphs[0].add_run(text), bold=True, color=TEAL)
    for left, right in rows:
        cells = table.add_row().cells
        for cell, text in zip(cells, (left, right)):
            cell.text = ""
            _set_run_font(cell.paragraphs[0].add_run(text), size=9.5)
    width = _content_width(doc)
    for row in table.rows:
        row.cells[0].width = int(width * 0.38)
        row.cells[1].width = int(width * 0.62)


def build_blank_ats_template_docx(lang: str = "en") -> tuple[str, bytes]:
    """A fillable one-page ATS CV template followed by a "HOW TO USE THIS TEMPLATE" guide page."""
    lang = "id" if lang == "id" else "en"
    b = _BLANK[lang]
    lab = LABELS[lang]
    g = GUIDE[lang]
    doc = _new_document()

    _header(doc, b["name"], b["role"], b["contact"])
    _heading(doc, lab["profile"])
    _para(doc, b["profile"], after=1)
    _heading(doc, lab["education"])
    _line_with_right(doc, b["edu_line"], b["edu_meta"], before=0)
    for d in b["edu_details"]:
        _bullet(doc, d)
    _heading(doc, lab["experience"])
    for _ in range(2):
        _line_with_right(doc, b["exp_head"], b["exp_meta"])
        for x in b["exp_bullets"]:
            _bullet(doc, x)
    _heading(doc, lab["leadership"])
    _line_with_right(doc, b["org_head"], b["exp_meta"])
    for x in b["org_bullets"]:
        _bullet(doc, x)
    _heading(doc, lab["projects"])
    _line_with_right(doc, b["proj_head"], b["proj_meta"])
    for x in b["proj_bullets"]:
        _bullet(doc, x)
    _heading(doc, lab["skills"])
    for label, value in b["skills"]:
        _label_value(doc, label, value)

    # Guide page
    brk = doc.add_paragraph()
    brk.add_run().add_break(WD_BREAK.PAGE)
    _para(doc, g["title"], size=NAME_PT - 2, bold=True, after=4)
    _para(doc, g["intro"], color=MUTED, after=6)
    _heading(doc, g["bullets_title"])
    _guide_table(doc, g["bullets_head"], g["bullets"])
    _heading(doc, g["cut_title"])
    _guide_table(doc, g["cut_head"], g["cut"])
    _heading(doc, g["rules_title"])
    for rule in g["rules"]:
        _bullet(doc, rule)

    buf = io.BytesIO()
    doc.save(buf)
    name = "CV_ATS_Template.docx" if lang == "en" else "CV_ATS_Template_ID.docx"
    return name, buf.getvalue()


__all__ = [
    "CVContent",
    "DOCX_MIME",
    "EntryBlock",
    "build_blank_ats_template_docx",
    "build_cv_content",
    "build_tailored_cv_docx",
    "classify_entry",
    "cv_filename",
    "extract_contact_parts",
    "parse_entry",
    "render_cv_docx",
]
