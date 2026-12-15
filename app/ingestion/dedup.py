"""Cross-source job deduplication.

The same posting regularly shows up several times per ingestion run: Kalibrr
returns it for multiple `text=` queries, and big employers re-list on Kalibrr,
Dealls, their own ATS, and Google for Jobs (JSearch). We collapse those copies
with a normalized ``company + title + city`` fingerprint and merge them so the
surviving record is the *richest* one (salary, deadline, recruiter contact,
longest description, union of skills, most direct apply URL).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Iterable, Optional
from urllib.parse import urlparse

from app.models import Job

# Demo seed rows are deleted wholesale after a live run, so they must never absorb
# (or be absorbed into) a live posting.
SEED_SOURCE = "curated_sea"

_PLACEHOLDER_COMPANIES = {"", "employer", "company", "confidential", "perusahaan", "n a", "na"}

# ── Normalization helpers ────────────────────────────────────────────────


def _fold(text: str) -> str:
    """Lowercase, strip accents, `&` → `and`, punctuation → spaces, collapse whitespace."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    text = text.replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


_COMPANY_PREFIXES = {"pt", "cv"}
_COMPANY_SUFFIXES = {
    "tbk", "persero", "inc", "incorporated", "ltd", "limited", "llc", "plc", "pte",
    "sdn", "bhd", "corp", "corporation", "co", "company", "gmbh", "indonesia",
}


def normalize_company(name: str) -> str:
    tokens = _fold(name).split()
    while len(tokens) > 1 and tokens[0] in _COMPANY_PREFIXES:
        tokens.pop(0)
    while len(tokens) > 1 and tokens[-1] in _COMPANY_SUFFIXES:
        tokens.pop()
    result = " ".join(tokens)
    return "" if result in _PLACEHOLDER_COMPANIES else result


# Words that only decorate a title ("(Fresh Graduate)", "- Jakarta", "| WFO") and
# carry no information about the role itself.
_TITLE_NOISE_TOKENS = {
    "fresh", "graduate", "graduates", "grad", "freshgrad", "freshgraduate", "urgent",
    "urgently", "hiring", "full", "time", "fulltime", "wfo", "wfh", "hybrid", "remote",
    "onsite", "on", "site", "indonesia", "area", "penempatan", "placement", "based",
    "kota", "kab", "kabupaten", "dki", "selatan", "utara", "barat", "timur", "pusat",
    "south", "north", "west", "east", "central", "jabodetabek", "immediate", "start",
    "new", "open", "for", "and", "or", "in", "at", "the", "entry", "level", "s1", "s2",
    "d3", "d4", "sma", "smk", "all", "jurusan", "major", "majors", "years", "year",
    "experience", "tahun", "pengalaman", "banten", "jawa", "java",
    "lowongan", "kerja", "loker", "rekrutmen", "dibutuhkan", "welcome", "preferred", "diutamakan",
    "jakarta", "jkt", "bogor", "depok", "tangerang", "tangsel", "bsd", "serpong", "bekasi",
    "cikarang", "karawaci", "bandung", "surabaya", "yogyakarta", "jogja", "yogya", "sleman",
    "bantul", "diy", "solo", "surakarta", "sukoharjo", "karanganyar", "boyolali", "klaten", "semarang",
    "medan", "bali", "denpasar", "singapore", "malaysia", "kuala", "lumpur", "kl",
    "penang", "cyberjaya", "apac", "sea", "asia",
}

_TITLE_ABBREVIATIONS = {
    "jr": "junior", "sr": "senior", "mgr": "manager", "eng": "engineer", "engr": "engineer",
    "dev": "developer", "ops": "operations", "sw": "software", "staf": "staff",
    "spv": "supervisor", "exec": "executive", "asst": "assistant", "acct": "accounting",
}

_TITLE_CORE_NOISE = re.compile(
    r"\b(?:lowongan\s+kerja|loker|dibutuhkan|fresh\s*grad(?:uate)?s?(?:\s+welcome)?|urgent(?:ly)?(?:\s+hiring)?|full\s*time)\b"
)


def _is_noise_segment(segment: str) -> bool:
    tokens = _fold(segment).split()
    return all(t in _TITLE_NOISE_TOKENS or t.isdigit() for t in tokens)


def normalize_title(title: str) -> str:
    text = unicodedata.normalize("NFKD", title or "").lower()
    # Parenthetical / bracketed decorations: keep only those that describe the role
    # ("Management Trainee (Finance)" ≠ "Management Trainee (IT)").
    groups = re.findall(r"[(\[{【]([^)\]}】]*)[)\]}】]", text)
    core = re.sub(r"[(\[{【][^)\]}】]*[)\]}】]", " ", text)
    # Trailing " - Jakarta" / " | WFO" segments.
    segments = re.split(r"\s+[-–—]\s+|\s*\|\s*|\s*•\s*", core)
    head, tails = segments[0], segments[1:]

    kept = [_TITLE_CORE_NOISE.sub(" ", head)]
    kept += [seg for seg in tails + groups if not _is_noise_segment(seg)]

    tokens = [_TITLE_ABBREVIATIONS.get(t, t) for t in _fold(" ".join(kept)).split()]
    if not tokens:  # title was nothing but decoration; fall back to the raw fold
        tokens = _fold(title).split()
    return " ".join(tokens)


_CITY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"tangerang selatan|south tangerang|tangsel|\bbsd\b|serpong|pamulang|ciputat"), "tangerang selatan"),
    (re.compile(r"tangerang|karawaci"), "tangerang"),
    (re.compile(r"jakarta|\bdki\b|\bjkt\b"), "jakarta"),
    (re.compile(r"bekasi|cikarang"), "bekasi"),
    (re.compile(r"depok"), "depok"),
    (re.compile(r"bogor|cibinong"), "bogor"),
    (re.compile(r"bandung"), "bandung"),
    (re.compile(r"surabaya"), "surabaya"),
    (re.compile(r"yogyakarta|jogja|yogya|sleman|bantul|kulon\s+progo|gunungkidul|\bdiy\b"), "yogyakarta"),
    (re.compile(r"\bsolo\b|surakarta|soloraya|sukoharjo|karanganyar|boyolali|klaten|sragen|wonogiri"), "surakarta"),
    (re.compile(r"semarang"), "semarang"),
    (re.compile(r"medan"), "medan"),
    (re.compile(r"denpasar|\bbali\b"), "bali"),
    (re.compile(r"makassar"), "makassar"),
    (re.compile(r"batam"), "batam"),
    (re.compile(r"singapore"), "singapore"),
    (re.compile(r"kuala lumpur|\bkl\b"), "kuala lumpur"),
    (re.compile(r"petaling jaya"), "petaling jaya"),
    (re.compile(r"cyberjaya"), "cyberjaya"),
    (re.compile(r"penang"), "penang"),
]


def normalize_city(location: str, country: str = "", is_remote: bool = False) -> str:
    text = _fold(location)
    for pattern, city in _CITY_PATTERNS:
        if pattern.search(text):
            return city
    if is_remote or "remote" in text.split():
        return "remote"
    first = _fold((location or "").split(",")[0])
    return first or _fold(country)


def fingerprint_key(job: Job) -> Optional[tuple[str, str, str]]:
    """Human-readable dedup key, or None when the job can't be safely fingerprinted."""
    company = normalize_company(job.company)
    title = normalize_title(job.title)
    if not company or not title:
        return None
    return company, title, normalize_city(job.location, job.country, job.is_remote)


def job_fingerprint(job: Job) -> str:
    """Stable 16-hex fingerprint of normalized company + title + city ('' if unsafe)."""
    key = fingerprint_key(job)
    if key is None:
        return ""
    return hashlib.sha1("|".join(key).encode("utf-8")).hexdigest()[:16]


def is_dedupable(job: Job) -> bool:
    return job.source != SEED_SOURCE and bool(job_fingerprint(job))


# ── Apply-URL quality ────────────────────────────────────────────────────

_ATS_HOSTS = (
    "greenhouse.io", "lever.co", "ashbyhq.com", "myworkdayjobs.com", "workday.com",
    "smartrecruiters.com", "workable.com", "bamboohr.com", "recruitee.com",
    "teamtailor.com", "successfactors.com", "taleo.net", "icims.com", "jobvite.com",
)
_BOARD_HOSTS = (
    "kalibrr.com", "dealls.com", "sejutacita.id", "glints.com", "jobstreet.co.id",
    "jobstreet.com", "karir.com", "topkarir.com", "kitalulus.com", "techinasia.com",
    "mycareersfuture.gov.sg", "jobsdb.com",
)
_AGGREGATOR_HOSTS = (
    "linkedin.com", "indeed.com", "glassdoor.com", "glassdoor.co.in", "jooble.org",
    "talent.com", "careerjet", "jora.com", "simplyhired.com", "ziprecruiter.com",
    "monster.com", "bebee.com", "jobleads.com", "whatjobs.com", "adzuna.", "google.com",
    "jobrapido.com", "neuvoo", "recruit.net", "lokerjakarta", "loker.id", "trovit",
    "jobsora", "learn4good", "expertini", "jobisjob",
    # Indonesian promoter sites that repost other employers' vacancies.
    "disnakerja.com", "lokerbumn.com", "bursakerjadepnaker.com", "lokerjogja.id",
)


def _host_matches(host: str, needles: Iterable[str]) -> bool:
    return any(n in host for n in needles)


def _is_form_link(host: str, path: str) -> bool:
    if host == "docs.google.com":
        return path.startswith("/forms/")
    if host in ("forms.gle", "forms.office.com", "forms.microsoft.com", "form.jotform.com"):
        return True
    return host.endswith((".typeform.com", ".jotform.com", ".larksuite.com", ".feishu.cn")) and "/form" in path


def apply_url_score(url: str) -> int:
    """3 = employer site / ATS, 2 = job board or employer email, 1 = generic aggregator, 0 = missing."""
    if (url or "").strip().lower().startswith("mailto:"):
        return 2
    try:
        host = (urlparse((url or "").strip()).hostname or "").lower()
    except ValueError:
        return 0
    if not host:
        return 0
    if host.startswith("www."):
        host = host[4:]
    # The employer's own form. Checked before the aggregator list, where "google.com"
    # (Google Jobs / search) would otherwise match docs.google.com and tie a Google Form
    # with the promoter post it was resolved from, so re-ingesting the post reverted it.
    path = (urlparse((url or "").strip()).path or "").lower()
    if _is_form_link(host, path):
        return 3
    if _host_matches(host, _AGGREGATOR_HOSTS):
        return 1
    if _host_matches(host, _BOARD_HOSTS):
        return 2
    return 3  # ATS hosts and unknown domains are both treated as direct-to-employer


# ── Merging ──────────────────────────────────────────────────────────────


def union_skills(*lists: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for skills in lists:
        for s in skills:
            key = s.strip().lower()
            if key and key not in seen:
                seen.add(key)
                out.append(s.strip())
    return out


def merge_jobs(primary: Job, secondary: Job) -> Job:
    """Merge two copies of the same posting, keeping the richest data.

    Identity (id, source, external_id, short_code, created_at) and the classifier
    verdict come from ``primary``. Content fields prefer whichever copy is richer;
    on ties ``primary`` wins.
    """
    p, s = primary, secondary
    use_s_desc = len(s.description_text.strip()) > len(p.description_text.strip())
    description = s.description_text if use_s_desc else p.description_text
    # Embeddings belong to the description they were computed from.
    embedding = (s.embedding or p.embedding) if use_s_desc else (p.embedding or s.embedding)

    apply_url = s.apply_url if apply_url_score(s.apply_url) > apply_url_score(p.apply_url) else p.apply_url

    return p.model_copy(
        update={
            "company_summary": max(p.company_summary, s.company_summary, key=lambda x: len(x.strip())),
            "location": p.location or s.location,
            "country": p.country or s.country,
            "work_mode": p.work_mode or s.work_mode,
            "industry": p.industry or s.industry,
            "salary_text": p.salary_text.strip() or s.salary_text.strip(),
            "posted_at": p.posted_at or s.posted_at,
            "deadline_at": p.deadline_at or s.deadline_at,
            "recruiter_contact": p.recruiter_contact.strip() or s.recruiter_contact.strip(),
            "apply_url": apply_url,
            "source_url": p.source_url or s.source_url,
            "description_text": description,
            "embedding": embedding,
            "skills_required": union_skills(p.skills_required, s.skills_required),
            "fresh_grad_hint": p.fresh_grad_hint or s.fresh_grad_hint,
            "fingerprint": p.fingerprint or s.fingerprint or job_fingerprint(p),
        }
    )


def dedupe_jobs(jobs: Iterable[Job]) -> tuple[list[Job], int]:
    """Collapse duplicates inside one ingestion batch.

    Groups by fingerprint (falling back to ``source + external_id`` for jobs that
    can't be fingerprinted). Within a group the copy with the most direct apply URL
    becomes the primary so its source/external_id stay consistent with the link.
    Returns ``(unique_jobs, dropped_count)`` preserving first-seen order.
    """
    groups: dict[str, list[Job]] = {}
    for job in jobs:
        fp = job_fingerprint(job) if job.source != SEED_SOURCE else ""
        key = f"fp:{fp}" if fp else f"id:{job.source}:{job.external_id}"
        if fp and not job.fingerprint:
            job = job.model_copy(update={"fingerprint": fp})
        groups.setdefault(key, []).append(job)

    unique: list[Job] = []
    dropped = 0
    for members in groups.values():
        if len(members) == 1:
            unique.append(members[0])
            continue
        # max() returns the first maximal element, so ties keep first-seen order.
        primary = max(members, key=lambda j: apply_url_score(j.apply_url))
        merged = primary
        for other in members:
            if other is not primary:
                merged = merge_jobs(merged, other)
        unique.append(merged)
        dropped += len(members) - 1
    return unique, dropped
