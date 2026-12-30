from __future__ import annotations

import re
from pydantic import BaseModel, Field

from app.ai.client import AIClient
from app.ai.cv_parser import find_known_skills
from app.ai.id_extract import extract_salary_text, fill_salary_and_deadline
from app.ingestion.dedup import union_skills
from app.models import Job


def extract_skills_from_text(text: str, max_skills: int = 10) -> list[str]:
    """Fast taxonomy-based skill extraction for live ATS job descriptions.

    Shares the CV parser's taxonomy + Indonesian aliases (``K3`` -> ``HSE / K3``,
    ``pengadaan`` -> ``Procurement``) so CV and JD skills land on the same canonical names.
    """
    return find_known_skills(text, max_skills)


class JobClassification(BaseModel):
    is_fresh_grad: bool
    min_yoe: int = 0
    max_yoe: int = 2
    visa_sponsored: bool = True
    salary_text: str = ""
    skills_required: list[str] = Field(default_factory=list)
    company_summary: str = ""


_SENIOR_TITLE_RE = re.compile(
    r"\b(senior|sr\.?|staff\s+(?:software|data|ml|ai|backend|frontend|cloud|security|engineer|developer|architect|scientist|designer|product)|principal|lead|manager|manajer|director|direktur|vp|head of|(?:section|dept\.?|department|unit) head|superintendent|kepala|architect|chief|iii|iv|l5|l6|distinguished)\b",
    re.IGNORECASE,
)
_INTERN_TITLE_RE = re.compile(
    r"\b(intern|internship|magang|pkl|kerja praktik|co-op|summer analyst|apprentice\s+intern)\b",
    re.IGNORECASE,
)
_FRESH_GRAD_TITLE_RE = re.compile(
    r"\b(graduate|new grad|fresh grad|lulusan baru|entry[- ]level|junior|jr\.?|associate|management trainee|mt\b|odp\b|mdp\b|officer development|early career|analyst|staff\b|staf\b|trainee|engineer i\b|developer i\b|level 1)\b",
    re.IGNORECASE,
)
# --- Required years-of-experience parsing (shared by the classifier and source fetchers) ---
# Handles English and Bahasa Indonesia phrasings in either order, e.g.
#   "3+ years of relevant experience", "minimum 3 years experience", "at least three years' experience",
#   "Experience: 3-5 years", "pengalaman minimal 3 tahun", "minimal pengalaman kerja 2 thn",
#   "min. 3 tahun pengalaman", "berpengalaman di bidang yang sama minimal 3 tahun".
_NUM_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "nol": 0, "satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5,
    "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9, "sepuluh": 10,
}
_NUM = r"(?:\d{1,2}|" + "|".join(_NUM_WORDS) + r")"
_QUALIFIER_WORDS = (
    r"(?:(?:minimal|minimum|min\.?|at\s+least|lebih\s+dari|more\s+than|over|sekurang-kurangnya|"
    r"setidaknya|paling\s+sedikit)\s*(?:of\s+)?)"
)
# A number restated in brackets, as formal JDs do: "5 (five) years", "five (5) years", "5 (lima) tahun".
_PAREN_NUM = r"(?:\s*\(\s*" + _NUM + r"\s*\))?"


def _qty(qualifier: str) -> str:
    """Lower bound in a named group; optional "+", range end, or "or more"/"atau lebih"."""
    return (
        qualifier
        + r"\b(?P<n>" + _NUM + r")\b" + _PAREN_NUM
        + r"(?:\s*\+|\s*(?:-|–|—|to|sampai|hingga|s/d|s\.d\.?)\s*" + _NUM + _PAREN_NUM
        + r"|\s+or\s+more|\s+atau\s+lebih)?"
        # Straight or curly apostrophe: "5 years' experience", "5 years’ experience".
        + r"\s*(?:\+\s*)?(?:years?|yrs?|tahun|thn)\b(?:['’]s|['’])?"
    )


_QTY = _qty(_QUALIFIER_WORDS + "?")
# A "minimum"-style qualifier is required for phrasings with no experience word at all
# ("At least 5 years in supply chain"), where a bare "5 years in" would be too loose.
# "over"/"more than"/"lebih dari" are left out on purpose: company boilerplate such as
# "over 30 years in the petrochemical industry" must not read as a requirement.
_QTY_QUALIFIED = _qty(
    r"(?:(?:minimal|minimum|min\.?|at\s+least|sekurang-kurangnya|setidaknya|paling\s+sedikit)"
    r"\s*(?:of\s+)?)"
)
_EXP_WORD = r"(?:experience|experiences|experienced|exposure|pengalaman|berpengalaman)"
_YOE_PATTERNS = [
    # "<qty> [of] [up to 5 words] experience" -> "3+ years of hands-on work experience", "3 tahun pengalaman"
    re.compile(_QTY + r"(?:\s+of)?\s+(?:[\w-]+\s+){0,5}?" + _EXP_WORD + r"\b", re.IGNORECASE),
    # "3+ years of presales, sales engineering, or relevant experience".
    # Require a list and conjunction so an unrelated clause after a comma stays separate.
    re.compile(
        _QTY + r"\s+of\s+(?:(?:[\w-]+\s+){0,2}[\w-]+,\s+){2,3}(?:or|and)\s+"
        + r"(?:[\w-]+\s+){1,2}" + _EXP_WORD + r"\b",
        re.IGNORECASE,
    ),
    # "<qty> in a similar role / di bidang yang sama"
    re.compile(
        _QTY + r"\s+(?:working\s+|bekerja\s+)?(?:in|di|dalam|pada)\s+(?:a\s+|the\s+)?"
        r"(?:similar|relevant|related|same|bidang|posisi|industri|industry|role|field)\b",
        re.IGNORECASE,
    ),
    # "experience [kerja] [in/di ... ≤40 chars] [:] <qty>" -> "pengalaman minimal 3 tahun",
    # "Experience: 3-5 years", "pengalaman di bidang yang sama minimal 3 tahun"
    re.compile(
        r"\b" + _EXP_WORD + r"(?:\s+kerja)?"
        r"(?:\s+(?:of|in|as|with|di|dalam|sebagai|pada|bidang)\b[\w\s/&,()-]{0,40}?)?"
        r"\s*[:\-–]?\s*" + _QTY,
        re.IGNORECASE,
    ),
    # Shorthand: "5 YoE", "5+ yoe", "5yoe"
    re.compile(r"\b(?P<n>\d{1,2})\s*\+?\s*yoe\b", re.IGNORECASE),
]
# "minimum 5 years in supply chain", "at least 5 years working in procurement" (qualifier
# required, see _QTY_QUALIFIED). Indonesian "minimal 3 tahun di ..." is left to the patterns
# above because it is also how MT/ODP posts state the service bond ("ikatan dinas minimal
# 3 tahun di perusahaan"), and matches right after bond/contract wording are skipped.
_YOE_QUALIFIED_IN = re.compile(
    _QTY_QUALIFIED + r"\s+(?:of\s+)?(?:working\s+)?(?:in|within|as)\b(?!\s+(?:the\s+)?(?:company|perusahaan))",
    re.IGNORECASE,
)
_BOND_CONTEXT_RE = re.compile(
    r"(bond|contract|kontrak|ikatan|dinas|commit|agreement|stay|retention|placement|penempatan)\W*(?:\w+\W+){0,4}$",
    re.IGNORECASE,
)


def _num_value(raw: str) -> int:
    raw = raw.lower()
    return int(raw) if raw.isdigit() else _NUM_WORDS[raw]


def required_yoe_values(text: str) -> list[int]:
    """Every lower-bound years-of-experience figure stated in ``text`` (EN + ID)."""
    text = text or ""
    found: list[int] = []
    for pattern in _YOE_PATTERNS:
        for m in pattern.finditer(text):
            found.append(_num_value(m.group("n")))
    for m in _YOE_QUALIFIED_IN.finditer(text):
        if not _BOND_CONTEXT_RE.search(text[max(0, m.start() - 60):m.start()]):
            found.append(_num_value(m.group("n")))
    return found


def required_yoe_from_text(text: str) -> int | None:
    """Highest lower-bound YOE requirement stated in a JD, or ``None`` if none is stated.

    The highest one wins so a single "minimal 3 tahun" anywhere disqualifies the role,
    even if the JD also mentions "1-2 years with Excel".
    """
    found = required_yoe_values(text)
    return max(found) if found else None


def heuristic_classify_job(job: Job) -> JobClassification:
    """Strict 0-2 YOE full-time fresh-grad filter to strip out senior/intern/fake-entry jobs."""
    title = job.title
    desc = job.description_text
    combined = f"{title}\n{desc}"

    if _INTERN_TITLE_RE.search(title):
        return JobClassification(
            is_fresh_grad=False,
            min_yoe=0,
            max_yoe=0,
            skills_required=job.skills_required,
            company_summary=job.company_summary,
        )

    if _SENIOR_TITLE_RE.search(title) and not re.search(r"management trainee", title, re.IGNORECASE):
        return JobClassification(
            is_fresh_grad=False,
            min_yoe=4,
            max_yoe=8,
            skills_required=job.skills_required,
            company_summary=job.company_summary,
        )

    min_yoe = job.min_yoe
    max_yoe = job.max_yoe
    required_yoe = required_yoe_from_text(combined)
    yoe_matches = required_yoe is not None
    if yoe_matches:
        min_yoe = required_yoe
        if min_yoe >= 3:
            return JobClassification(
                is_fresh_grad=False,
                min_yoe=min_yoe,
                max_yoe=max(min_yoe + 2, 5),
                skills_required=job.skills_required,
                company_summary=job.company_summary,
            )
        max_yoe = max(min_yoe, 2)

    # Reached only after the intern / senior / 3+ YOE rejections above, so a source
    # board's own fresh-grad flag can rescue valid Indonesian entry-level titles
    # ("Community Officer", "Credit Marketing Executive") without weakening filtering.
    is_fg = (
        bool(_FRESH_GRAD_TITLE_RE.search(title))
        or job.fresh_grad_hint
        or (yoe_matches and min_yoe <= 1 and max_yoe <= 2)
    )
    no_visa = bool(
        re.search(
            r"(no visa sponsorship|must be authorized.*without sponsorship|citizens? only|pr only|local citizens)",
            desc,
            re.IGNORECASE,
        )
    )
    skills = job.skills_required or extract_skills_from_text(combined)
    return JobClassification(
        is_fresh_grad=is_fg,
        min_yoe=min_yoe,
        max_yoe=max_yoe,
        visa_sponsored=not no_visa and job.visa_sponsored,
        salary_text=job.salary_text or extract_salary_text(desc),
        skills_required=skills,
        company_summary=job.company_summary,
    )


def build_job_embed_text(job: Job) -> str:
    return (
        f"Title: {job.title}. Company: {job.company} ({job.company_summary}). "
        f"Location: {job.location} {job.country}. "
        f"Skills: {', '.join(job.skills_required)}. "
        f"Description: {job.description_text[:2500]}"
    )


def enrich_and_classify_job(
    job: Job,
    ai: AIClient,
    use_llm: bool = False,
    *,
    compute_embed: bool = True,
) -> Job:
    """Classify fresh-grad eligibility (0-2 YOE full-time) and optionally compute job embedding."""
    # Deterministic Rp/juta salary + "batas lamaran"/"ditutup" deadline parsing first, so
    # structured board values win, regex fills gaps, and the LLM only fills what's left.
    fill_salary_and_deadline(job)
    classification = heuristic_classify_job(job)

    if use_llm and ai.is_live and classification.is_fresh_grad:
        prompt = (
            "Evaluate whether this job posting is a genuine FULL-TIME fresh-graduate / entry-level role "
            "(0-2 years of experience, NOT an internship, NOT a mid/senior role disguised as entry-level). "
            "Extract min_yoe, max_yoe, visa_sponsored, salary_text, skills_required (up to 10), and a 1-line company_summary.\n\n"
            f"TITLE: {job.title}\nCOMPANY: {job.company}\nLOCATION: {job.location}\n"
            f"DESCRIPTION:\n{job.description_text[:6000]}"
        )
        llm_cls = ai.generate_json(prompt, JobClassification)
        if llm_cls is not None:
            classification = llm_cls

    job.is_fresh_grad = classification.is_fresh_grad and classification.max_yoe <= 2
    job.min_yoe = classification.min_yoe
    job.max_yoe = classification.max_yoe
    job.visa_sponsored = classification.visa_sponsored
    if classification.salary_text and not job.salary_text:
        job.salary_text = classification.salary_text
    if classification.skills_required:
        # Union, not replace: keep board-provided skills (Dealls `skills[]`) and those
        # merged in from cross-source duplicates, then add what we extracted.
        job.skills_required = union_skills(job.skills_required, classification.skills_required)
    if classification.company_summary and not job.company_summary:
        job.company_summary = classification.company_summary

    if not job.is_fresh_grad or not compute_embed:
        return job

    job.embedding = ai.embed(build_job_embed_text(job))
    return job
