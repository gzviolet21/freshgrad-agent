"""Rule-based CV structure recovery and fact checks for the tailored CV renderers.

The stored ``UserCV.structured`` keeps only a few one-line experience summaries, so a CV
built from it loses dates, cities, per-role bullets, leadership, projects and awards.
``parse_cv_sections(raw_text)`` rebuilds those from the CV text the bot already stored at
upload (PyMuPDF / python-docx output keeps headings, "Company — City" lines, date lines,
role lines and bullets in order). No AI call is made.

``check_rewrite()`` / ``keyword_in_cv()`` keep the tailored CV truthful: an AI bullet
rewrite may only replace the CV bullet it rewrites, without adding numbers or job-ad
terms the CV doesn't contain, and job-ad keywords are only printed when the CV has them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

# ── section headings ───────────────────────────────────────────────────

# Canonical section → keywords that identify a heading line (EN + ID).
_SECTION_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("summary", ("summary", "profile", "profil", "about me", "tentang saya", "objective", "ringkasan",
                 "professional summary", "career objective")),
    ("education", ("education", "pendidikan", "academic background", "riwayat pendidikan")),
    ("leadership", ("leadership", "organization", "organisation", "organizational", "organisasi", "kepemimpinan",
                    "volunteer", "teaching", "extracurricular", "kegiatan", "kepanitiaan", "community")),
    ("experience", ("experience", "pengalaman", "employment", "work history", "internship", "magang",
                    "riwayat pekerjaan", "career history")),
    ("projects", ("project", "projects", "proyek", "projek", "research", "penelitian", "portfolio")),
    ("achievements", ("achievement", "achievements", "award", "awards", "honor", "honors", "honours", "prestasi",
                      "penghargaan", "scholarship", "beasiswa", "accomplishment")),
    ("certifications", ("certification", "certifications", "certificate", "certificates", "license", "licenses",
                        "sertifikasi", "sertifikat", "training", "pelatihan", "courses", "kursus")),
    ("skills", ("skill", "skills", "keahlian", "kemampuan", "competenc", "kompetensi", "technical", "tools")),
    ("languages", ("languages", "bahasa")),
    ("ignore", ("references", "referensi", "interest", "interests", "hobby", "hobbies", "hobi", "contact",
                "kontak", "personal data", "data diri", "publications", "publikasi")),
)

_BULLET_RE = re.compile(r"^\s*[•●▪◦·\-–*‣⁃■□➢►✓]\s*")
_MONTH = (
    r"(?:jan(?:uari|uary)?|feb(?:ruari|ruary)?|mar(?:et|ch)?|apr(?:il)?|mei|may|jun[ei]?|jul[iy]?|"
    r"agu(?:stus)?|agt|aug(?:ust)?|sep(?:t(?:ember)?)?|okt(?:ober)?|oct(?:ober)?|nov(?:ember)?|des(?:ember)?|dec(?:ember)?)\.?"
)
_YEAR = r"(?:19|20)\d{2}"
_POINT = rf"(?:{_MONTH}\s+)?{_YEAR}|(?:0?[1-9]|1[0-2])/{_YEAR}"
_END = rf"(?:{_POINT}|present|now|current|sekarang|saat\s+ini|kini)"
DATE_RE = re.compile(rf"(?:{_POINT})\s*(?:-|–|—|to|s/d|sampai|hingga)\s*{_END}|{_MONTH}\s+{_YEAR}|\b{_YEAR}\b", re.I)
_DATE_ONLY_RE = re.compile(rf"^\(?\s*(?:{_POINT})(?:\s*(?:-|–|—|to|s/d|sampai|hingga)\s*{_END})?\s*\)?$", re.I)
_TRAILING_DATE_RE = re.compile(
    rf"[\s|,(]+((?:{_POINT})(?:\s*(?:-|–|—|to|s/d|sampai|hingga)\s*{_END})?)\s*\)?\s*$", re.I
)
_LABEL_VALUE_RE = re.compile(r"^([A-Za-z][A-Za-z &/,.\-]{1,40}):\s+(.+)$")
_SENTENCE_END = (".", "!", "?", ";", ")", "%")


def _norm(line: str) -> str:
    return re.sub(r"\s+", " ", line or "").strip()


def heading_key(line: str) -> Optional[str]:
    """Canonical section for a heading line, or None if the line is not a heading."""
    text = _norm(line).strip(":").strip()
    if not text or len(text) > 48 or re.search(r"\d", text) or _BULLET_RE.match(line or ""):
        return None
    low = text.lower()
    words = re.findall(r"[a-z]+", low)
    if not words or len(words) > 6:
        return None
    if not (text.isupper() or len(words) <= 4):
        return None
    for key, kws in _SECTION_KEYWORDS:
        for kw in kws:
            if re.search(rf"\b{re.escape(kw)}", low):
                # Title-case lines like "Teaching Assistant" are entries, not headings:
                # outside all-caps, require the whole line to be heading vocabulary.
                if not text.isupper():
                    allowed = {w for _, ks in _SECTION_KEYWORDS for k in ks for w in k.split()}
                    allowed |= {"and", "dan", "work", "kerja", "professional", "relevant", "key", "other", "lain"}
                    if not all(w in allowed or any(w.startswith(a) for a in allowed if len(a) > 5) for w in words):
                        return None
                return key
    return None


# ── data model ─────────────────────────────────────────────────────────


@dataclass
class CVEntry:
    """One entry of a section: header line(s) as written in the CV, a date, and bullets."""

    heading: str = ""
    sub: list[str] = field(default_factory=list)
    date: str = ""
    bullets: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join([self.heading, *self.sub, *self.bullets])


@dataclass
class ParsedCV:
    summary: str = ""
    sections: dict[str, list[CVEntry]] = field(default_factory=dict)
    skill_groups: list[tuple[str, str]] = field(default_factory=list)
    certifications: list[str] = field(default_factory=list)
    achievements: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    order: list[str] = field(default_factory=list)

    @property
    def is_structured(self) -> bool:
        """True when the CV text had recognisable sections with dated entries or bullets."""
        entries = [e for k in ("experience", "education", "leadership", "projects") for e in self.sections.get(k, [])]
        dated = sum(1 for e in entries if e.date)
        bulleted = sum(1 for e in entries if e.bullets)
        return bool(self.sections.get("experience") or self.sections.get("education")) and (dated + bulleted) >= 2


# ── parsing ────────────────────────────────────────────────────────────


def split_top_level_commas(text: str) -> list[str]:
    """Split "Python (pandas, scikit-learn), Power BI" on commas outside brackets."""
    parts, depth, cur = [], 0, []
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        if ch in ",;" and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur).strip())
    return [p for p in parts if p]


def _join_wrapped(lines: list[str]) -> list[tuple[str, bool]]:
    """``[(text, is_bullet)]`` with wrapped continuation lines glued to their bullet."""
    out: list[tuple[str, bool]] = []
    for i, raw in enumerate(lines):
        line = _norm(raw)
        if not line:
            continue
        if _BULLET_RE.match(raw):
            out.append((_BULLET_RE.sub("", raw).strip(), True))
            continue
        nxt = _norm(lines[i + 1]) if i + 1 < len(lines) else ""
        if out and out[-1][1]:
            prev = out[-1][0]
            starts_lower = line[:1].islower() or line[:1].isdigit()
            prev_open = not prev.endswith(_SENTENCE_END) or prev.endswith((",", "-", "–", "&"))
            followed_by_date = bool(_DATE_ONLY_RE.match(nxt))
            if (starts_lower or prev_open) and not followed_by_date and not _DATE_ONLY_RE.match(line):
                joiner = "" if prev.endswith("-") and not prev.endswith(" -") else " "
                out[-1] = (prev + joiner + line, True)
                continue
        out.append((line, False))
    return out


def _entries(lines: list[str]) -> list[CVEntry]:
    items = _join_wrapped(lines)
    entries: list[CVEntry] = []
    cur: Optional[CVEntry] = None
    for idx, (text, is_bullet) in enumerate(items):
        if is_bullet:
            if cur is None:
                cur = CVEntry()
                entries.append(cur)
            cur.bullets.append(text)
            continue
        if _DATE_ONLY_RE.match(text):
            if cur is None:
                cur = CVEntry()
                entries.append(cur)
            if cur.date:
                cur = CVEntry(date=text)
                entries.append(cur)
            else:
                cur.date = text
            continue
        date = ""
        if m := _TRAILING_DATE_RE.search(text):
            head = text[: m.start()].strip(" |,–—-")
            if len(head) >= 4:
                text, date = head, m.group(1).strip()
        nxt_is_date = idx + 1 < len(items) and not items[idx + 1][1] and bool(_DATE_ONLY_RE.match(items[idx + 1][0]))
        start_new = (
            cur is None
            or bool(cur.bullets)
            or bool(date)
            or nxt_is_date
            or (cur.date and len(cur.sub) >= 2)
        )
        if start_new:
            cur = CVEntry(heading=text, date=date)
            entries.append(cur)
        elif not cur.heading:
            cur.heading = text
        else:
            cur.sub.append(text)
    return [e for e in entries if e.heading or e.bullets]


def _flat_items(lines: list[str]) -> list[str]:
    return [t for t, _ in _join_wrapped(lines)]


def parse_cv_sections(raw_text: str) -> ParsedCV:
    """Rebuild CV sections from stored CV text with plain rules (no AI)."""
    parsed = ParsedCV()
    blocks: list[tuple[str, list[str]]] = []
    current: Optional[str] = None
    buf: list[str] = []
    for line in (raw_text or "").splitlines():
        key = heading_key(line)
        if key:
            if current is not None:
                blocks.append((current, buf))
            current, buf = key, []
            continue
        if current is not None:
            buf.append(line)
    if current is not None:
        blocks.append((current, buf))

    for key, lines in blocks:
        if key == "ignore":
            continue
        if key not in parsed.order:
            parsed.order.append(key)
        if key == "summary":
            parsed.summary = " ".join(_norm(x) for x in lines if _norm(x))
            parsed.summary = re.sub(r"(\w)- (\w)", r"\1-\2", parsed.summary)
        elif key in ("experience", "education", "leadership", "projects"):
            parsed.sections.setdefault(key, []).extend(_entries(lines))
        elif key == "skills":
            for item in _flat_items(lines):
                m = _LABEL_VALUE_RE.match(item)
                if m:
                    label, value = m.group(1).strip(), m.group(2).strip()
                    if label.lower() in ("languages", "language", "bahasa"):
                        parsed.languages.extend(split_top_level_commas(value))
                    parsed.skill_groups.append((label, value))
                elif parsed.skill_groups and (parsed.skill_groups[-1][1].endswith(",") or item[:1].islower()):
                    label, value = parsed.skill_groups[-1]  # wrapped line of the previous group
                    parsed.skill_groups[-1] = (label, f"{value} {item}")
                else:
                    parsed.skill_groups.append(("", item))
        elif key == "languages":
            for item in _flat_items(lines):
                parsed.languages.extend(split_top_level_commas(item))
        elif key == "certifications":
            parsed.certifications.extend(_flat_items(lines))
        elif key == "achievements":
            parsed.achievements.extend(_flat_items(lines))
    return parsed


# ── facts & relevance ──────────────────────────────────────────────────

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+#]*")
_NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")
STOPWORDS = frozenset(
    "the and for with from into onto that this those these was were are has have had our your their its using use "
    "used via per across over under within without while also each all any both more most than then them they "
    "who whom which what when where why how not but can could would should will may might must able "
    "yang dan untuk dengan dari pada dalam atau ini itu sebagai oleh akan dapat telah serta para "
    "ensuring ensure ensured including include includes based related various key".split()
)


def stems(text: str) -> set[str]:
    return {t[:5] for t in _TOKEN_RE.findall((text or "").lower()) if len(t) > 2 and t not in STOPWORDS}


def numbers(text: str) -> set[str]:
    out: set[str] = set()
    for raw in _NUM_RE.findall(text or ""):
        n = raw.replace(",", ".")
        if "." in n:
            n = n.rstrip("0").rstrip(".") or "0"
        out.add(n)
    return out


def keyword_in_cv(keyword: str, cv_text: str) -> bool:
    """Is a job-ad keyword backed by the CV text (phrase match, or every word present)?"""
    kw = _norm(keyword).lower()
    if not kw:
        return False
    low = (cv_text or "").lower()
    if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", low):
        return True
    # Multi-word terms: every word must appear on the same CV line ("measurement" in one
    # bullet and "system" in another doesn't make "Measurement System Analysis").
    kw_stems = stems(kw)
    if not kw_stems:
        return False
    return any(kw_stems <= stems(line) for line in re.split(r"[\n•]", low))


def similarity(a: str, b: str) -> float:
    sa, sb = stems(a), stems(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / min(len(sa), len(sb))


@dataclass
class RewriteCheck:
    ok: bool
    source_index: int = -1
    reason: str = ""


def check_rewrite(
    rewrite: str,
    sources: list[str],
    cv_text: str,
    job_text: str = "",
    *,
    min_similarity: float = 0.5,
    max_novel_terms: int = 3,
) -> RewriteCheck:
    """May an AI bullet rewrite replace one of ``sources`` (the CV's own bullets)?

    It must clearly rewrite one bullet (stem overlap ≥ ``min_similarity``), use no number
    that bullet doesn't have, add no word from the job ad that the CV lacks, and add at
    most ``max_novel_terms`` words found nowhere in the CV.
    """
    if not rewrite or not sources:
        return RewriteCheck(False, reason="no_source")
    scored = sorted(((similarity(rewrite, s), i) for i, s in enumerate(sources)), reverse=True)
    best_sim, best = scored[0]
    if best_sim < min_similarity:
        return RewriteCheck(False, reason="no_matching_bullet")
    source = sources[best]
    if not numbers(rewrite) <= numbers(source):
        return RewriteCheck(False, best, "new_number")
    cv_stems = stems(cv_text)
    novel = stems(rewrite) - cv_stems
    if novel & stems(job_text):
        return RewriteCheck(False, best, "job_ad_term_not_in_cv")
    if len(novel) > max_novel_terms:
        return RewriteCheck(False, best, "too_many_new_terms")
    return RewriteCheck(True, best)


def job_terms(job_title: str, job_description: str, extra: Iterable[str] = ()) -> dict[str, float]:
    """Stem → weight: title / listed skills count double, description words once."""
    weights: dict[str, float] = {}
    for s in stems(job_description):
        weights[s] = 1.0
    for s in stems(" ".join([job_title, *extra])):
        weights[s] = 2.0
    return weights


def relevance(text: str, terms: dict[str, float]) -> float:
    """Job-term overlap, plus a small bonus for a quantified result (recruiters weight those)."""
    score = sum(terms.get(s, 0.0) for s in stems(text))
    if re.search(r"\d", text or "") and score > 0:
        score += 1.5
    return score


# ── language ───────────────────────────────────────────────────────────

_ID_WORDS = frozenset(
    "yang dan untuk dengan di ke dari pada dalam sebagai mampu memiliki pengalaman lulusan minimal "
    "tahun bidang kerja melakukan membuat mengelola menganalisis berhasil sebesar".split()
)
_EN_WORDS = frozenset(
    "the and for with to of in on as able have experience graduate minimum years field work "
    "managed built analysed analyzed led developed using reduced improved".split()
)


def detect_language(text: str) -> Optional[str]:
    """``"id"`` / ``"en"`` by function-word counts, or None when the text is too short to tell."""
    words = re.findall(r"[a-z]+", (text or "").lower())
    if len(words) < 25:
        return None
    id_hits = sum(1 for w in words if w in _ID_WORDS)
    en_hits = sum(1 for w in words if w in _EN_WORDS)
    if id_hits == en_hits:
        return None
    return "id" if id_hits > en_hits else "en"


__all__ = [
    "CVEntry",
    "DATE_RE",
    "ParsedCV",
    "RewriteCheck",
    "check_rewrite",
    "detect_language",
    "heading_key",
    "job_terms",
    "keyword_in_cv",
    "numbers",
    "parse_cv_sections",
    "relevance",
    "similarity",
    "split_top_level_commas",
    "stems",
]
