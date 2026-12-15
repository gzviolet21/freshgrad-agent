"""Psikotes practice links: send MT, ODP, BUMN and CPNS matches to the matching Aptly test.

Aptly (https://github.com/gzviolet21/aptly) is a free-to-start aptitude-test practice site
for Indonesian job seekers. Its categories live at ``/tests/<slug>``; each has one free
sample paper. Jobs that almost always include a psikotes stage get a "Latihan psikotes"
link on their match card. Every other job gets nothing, so the card stays short.

Rules, first match wins:
1. CPNS / ASN / ministry roles          -> ``tiu-skd``  (TIU SKD CPNS)
2. BUMN roles                           -> ``tkd-bumn`` (TKD Rekrutmen Bersama BUMN)
3. MT / ODP / graduate programmes, or a
   posting that names a psikotes stage  -> ``numerical-reasoning``
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlencode, urlparse

from app.models import Job


@dataclass(frozen=True)
class PrepTest:
    slug: str
    name: str  # short label shown on the button / card


TIU_SKD = PrepTest("tiu-skd", "TIU SKD CPNS")
TKD_BUMN = PrepTest("tkd-bumn", "TKD BUMN")
NUMERICAL = PrepTest("numerical-reasoning", "Numerical Reasoning")

_CPNS_RE = re.compile(r"\b(?:cpns|asn|pppk|kementerian|seleksi\s+kompetensi\s+dasar|skd)\b", re.I)
_BUMN_RE = re.compile(
    r"\b(?:bumn|rekrutmen\s+bersama|persero|pertamina|pln|telkom\s+indonesia|pelindo|"
    r"wijaya\s+karya|wika|adhi\s+karya|hutama\s+karya|pupuk\s+indonesia|len\s+industri|"
    r"injourney|angkasa\s*pura|jasa\s+marga|bank\s+(?:mandiri|bri|bni|btn)|"
    r"bank\s+rakyat\s+indonesia|bank\s+negara\s+indonesia|bank\s+tabungan\s+negara)\b",
    re.I,
)
_MT_TITLE_RE = re.compile(
    r"management\s+trainee|\bmt\b|officer\s+development\s+program|\bodp\b|\bmdp\b|\bgdp\b|"
    r"graduate\s+(?:development\s+)?program(?:me)?|graduate\s+trainee",
    re.I,
)
_PSIKOTES_RE = re.compile(
    r"\bpsikotes\b|\bpsikotest\b|tes\s+potensi|aptitude\s+test|online\s+assessment|"
    r"numerical\s+reasoning|\bshl\b|\btalent\s*q\b|cut-e",
    re.I,
)


def psikotes_test_for(job: Job) -> PrepTest | None:
    """Return the Aptly test that fits ``job``, or None when the job has no psikotes stage."""
    title = job.title or ""
    company = job.company or ""
    head = f"{title} {company}"
    description = job.description_text or ""

    # CPNS is decided by the title/company only: a description that merely lists "ASN" as a
    # client sector (e.g. a consultancy) must not turn a private job into a CPNS one.
    if _CPNS_RE.search(head):
        return TIU_SKD
    if _BUMN_RE.search(head) or (job.industry == "BUMN & Government" and not _CPNS_RE.search(description)):
        return TKD_BUMN
    if _MT_TITLE_RE.search(title) or _PSIKOTES_RE.search(description):
        return NUMERICAL
    return None


def psikotes_url(job: Job, aptly_base_url: str, *, src: str = "sharelok") -> str:
    """Public Aptly link for ``job``'s test, or "" when there is none (or Aptly isn't configured).

    Only public https base URLs are used: Telegram refuses ``localhost`` URL buttons.
    """
    return psikotes_link(job, aptly_base_url, src=src)[0]


def psikotes_link(job: Job, aptly_base_url: str, *, src: str = "sharelok") -> tuple[str, str]:
    """``(url, test name)`` for ``job``, or ``("", "")`` when no link should be shown."""
    base = (aptly_base_url or "").strip().rstrip("/")
    parsed = urlparse(base)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() in ("", "localhost", "127.0.0.1", "0.0.0.0"):
        return "", ""
    test = psikotes_test_for(job)
    if test is None:
        return "", ""
    return f"{base}/tests/{test.slug}?{urlencode({'src': src})}", test.name
