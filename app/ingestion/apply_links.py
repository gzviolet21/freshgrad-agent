"""Find the most direct apply link inside an aggregator job post (rules only, no AI).

Promoter sites (Disnakerja, LokerBUMN, BursaKerja, Loker.id, Lokerjogja) repost a
vacancy and usually end it with a "Cara Melamar" / "Daftar di sini" section that
links to the employer's careers page, an ATS, or an official form. We already
download that HTML at ingest time, so we score the links in it and keep the best
one as ``Job.apply_url`` (the post itself goes to ``Job.source_url``).

Fallback order: ATS / careers page > official form > company site > nothing (the
caller keeps the aggregator post; an HR email lands in ``recruiter_contact`` via
``app.ai.id_extract``).
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Iterable, Optional
from urllib.parse import quote, urlparse

from app.ai.id_extract import extract_hr_email

# Sites that repost other employers' vacancies. A link to one of these is never "direct".
PROMOTER_HOSTS: tuple[str, ...] = (
    "disnakerja.com", "lokerbumn.com", "bursakerjadepnaker.com", "loker.id",
    "lokerjogja.id", "lokerjakarta", "lokerindonesia", "infoloker", "lokernesia",
    "lokerpintar", "lowongankerja", "jobindo", "karirpad", "loker.co", "lokersemar",
    "jooble.org", "jobs.id", "lokerkreatif",
)

ATS_HOSTS: tuple[str, ...] = (
    "greenhouse.io", "lever.co", "ashbyhq.com", "myworkdayjobs.com", "myworkdaysite.com",
    "workday.com", "smartrecruiters.com", "workable.com", "bamboohr.com", "recruitee.com",
    "teamtailor.com", "successfactors.com", "successfactors.eu", "sapsf.com", "taleo.net",
    "icims.com", "jobvite.com", "oraclecloud.com", "pageuppeople.com", "avature.net",
    "phenompeople.com", "breezy.hr", "zohorecruit", "talentics", "rekrutmen.bumn.go.id",
    "rekrutmenbersama", "e-recruitment", "erecruitment", "kitalulus.com",
)

# Real job boards where the employer itself receives the application.
BOARD_HOSTS: tuple[str, ...] = (
    "kalibrr.com", "dealls.com", "glints.com", "jobstreet.co.id", "jobstreet.com",
    "karir.com", "topkarir.com", "karirhub.kemnaker.go.id", "linkedin.com/jobs",
)

FORM_HOSTS: tuple[str, ...] = (
    "forms.gle", "docs.google.com/forms", "forms.office.com", "forms.microsoft.com",
    "typeform.com", "jotform.com", "s.id", "bit.ly", "tinyurl.com", "linktr.ee",
    "heyform.net", "form.jotform",
)

# Never an apply page.
_IGNORED_HOSTS: tuple[str, ...] = (
    "facebook.com", "fb.com", "instagram.com", "twitter.com", "x.com", "tiktok.com",
    "youtube.com", "youtu.be", "wa.me", "whatsapp.com", "t.me", "telegram.me",
    "play.google.com", "apps.apple.com", "maps.google", "goo.gl/maps", "pinterest.",
    "wordpress.com", "gravatar.com", "w.org", "schema.org", "google.com/search",
    "shopee.", "tokopedia.com", "lazada.", "blibli.com", "news.google.com",
)
_IGNORED_PATH_RE = re.compile(
    r"\.(?:jpe?g|png|gif|webp|svg|css|js|ico)(?:$|\?)|/wp-content/|/tag/|/category/|/author/|/feed/?$",
    re.I,
)
_CAREER_RE = re.compile(
    r"(?:^|[./_-])(?:careers?|karir|karier|rekrutmen|recruit(?:ment)?|lowongan|vacanc(?:y|ies)|jobs?|join(?:-?us)?|hiring|talent)(?:$|[./_-])",
    re.I,
)
_APPLY_TEXT_RE = re.compile(
    r"\b(?:daftar|mendaftar|pendaftaran|lamar|melamar|apply|klik|click|register|registrasi|"
    r"submit|kirim|link|tautan|formulir|form|di\s*sini|disini|here)\b",
    re.I,
)
_APPLY_CONTEXT_RE = re.compile(
    r"cara\s+(?:melamar|mendaftar|daftar|apply)|link\s+(?:pendaftaran|lamaran|apply)|"
    r"\bsila(?:h)?kan\b|melalui|kunjungi|how\s+to\s+apply|apply\s+(?:via|here|now|online)|"
    r"lamar(?:an)?\s+(?:online|melalui)|pendaftaran\s+(?:online|dilakukan)",
    re.I,
)
_ANCHOR_RE = re.compile(r"<a\b[^>]*?\bhref\s*=\s*([\"'])(.*?)\1[^>]*>(.*?)</a\s*>", re.I | re.S)
_BARE_URL_RE = re.compile(r"(?<![\"'=/])\b((?:https?://|www\.)[^\s<>\"')\]]+)", re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_COMPANY_NOISE = {
    "pt", "tbk", "persero", "cv", "indonesia", "group", "grup", "the", "and", "dan",
    "company", "co", "ltd", "inc", "corp", "corporation", "international", "global",
    "lowongan", "kerja", "rekrutmen", "bumn", "loker", "terbaru", "info", "penerimaan",
}

MIN_SCORE = 30
# Pages on the employer's site that describe the company, never a vacancy
# ("/id/info-perusahaan/divisi-distribusi", "/about-us", "/produk/...").
_INFO_PATH_RE = re.compile(
    r"(?:^|[/_-])(?:info-perusahaan|tentang(?:-kami)?|about(?:-us)?|profil(?:e)?|company(?:-info|-profile)?|"
    r"our-company|sejarah|history|divisi|division|bisnis|business|produk|products?|brands?|news|berita|"
    r"investor|hubungi|kontak|contact|visi|misi|csr|sustainability)(?:$|[/_.-])",
    re.I,
)
# A link to the employer's own site that isn't a careers page only counts when the post
# says to apply there (link text "daftar di sini" or a "Cara Melamar" lead-in).
MIN_COMPANY_SCORE = 40


@dataclass(frozen=True)
class ApplyLink:
    url: str
    kind: str  # "ats" | "board" | "careers" | "form" | "company"
    score: int


def _host_path(url: str) -> tuple[str, str]:
    try:
        parsed = urlparse(url)
    except ValueError:
        return "", ""
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host, (parsed.path or "").lower()


def _matches(host: str, path: str, needles: Iterable[str]) -> bool:
    hp = f"{host}{path}"
    for n in needles:
        if "/" in n:
            if n in hp:
                return True
        elif host == n or host.endswith("." + n) or (("." not in n or n.endswith(".")) and n in host):
            return True
    return False


def is_promoter_url(url: str) -> bool:
    host, path = _host_path(url)
    return bool(host) and _matches(host, path, PROMOTER_HOSTS)


def company_tokens(company: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", (company or "").lower())
    return [w for w in words if len(w) >= 4 and w not in _COMPANY_NOISE]


def _normalize_url(raw: str) -> str:
    url = html.unescape(raw or "").strip().rstrip(".,;:!")
    if url.lower().startswith("www."):
        url = "https://" + url
    return url


def _classify(url: str, page_host: str, tokens: list[str]) -> Optional[tuple[str, int]]:
    """Base score for a link by where it points, or None when it can't be an apply page."""
    if not url.lower().startswith(("http://", "https://")):
        return None
    host, path = _host_path(url)
    if not host or "." not in host:
        return None
    if page_host and (host == page_host or host.endswith("." + page_host)):
        return None
    if _matches(host, path, PROMOTER_HOSTS) or _matches(host, path, _IGNORED_HOSTS):
        return None
    if _IGNORED_PATH_RE.search(path):
        return None
    if host.startswith("linkedin.com") or host.endswith(".linkedin.com"):
        if "/jobs" not in path:
            return None
    company_hit = any(t in host for t in tokens)
    if _matches(host, path, ATS_HOSTS):
        return "ats", 50
    if _matches(host, path, FORM_HOSTS):
        return "form", 40
    if _matches(host, path, BOARD_HOSTS):
        return "board", 30
    if _CAREER_RE.search(host) or _CAREER_RE.search(path):
        return "careers", 45 if company_hit or _CAREER_RE.search(host) else 35
    if _INFO_PATH_RE.search(path):
        return None  # a company profile / division page, not where you apply
    if company_hit:
        return "company", 30
    return "company", 10


def classify_apply_url(url: str, company: str = "") -> Optional[str]:
    """Kind of an apply link ("ats", "form", "board", "careers", "company"), or None when
    it can't be an apply page."""
    base = _classify(_normalize_url(url), "", company_tokens(company))
    return base[0] if base else None


def find_direct_apply(body_html: str, *, page_url: str = "", company: str = "") -> Optional[ApplyLink]:
    """Pick the best employer / ATS / form link from an aggregator post's body HTML.

    ``body_html`` should be the article body (WP ``content.rendered`` or a JSON-LD
    ``description``), not the whole page, so navigation and "related jobs" links are
    out of scope. Returns None when no link clears ``MIN_SCORE``.
    """
    if not body_html:
        return None
    page_host, _ = _host_path(page_url)
    tokens = company_tokens(company)
    candidates: list[tuple[int, int, ApplyLink]] = []
    seen: set[str] = set()

    def _consider(raw_url: str, text: str, pos: int) -> None:
        url = _normalize_url(raw_url)
        if not url or url in seen:
            return
        base = _classify(url, page_host, tokens)
        if base is None:
            return
        seen.add(url)
        kind, score = base
        if _APPLY_TEXT_RE.search(text or "") or text.strip().lower().startswith(("http", "www.")):
            score += 15
        context = _TAG_RE.sub(" ", body_html[max(0, pos - 300):pos])
        if _APPLY_CONTEXT_RE.search(context):
            score += 10
        if kind == "company" and score < MIN_COMPANY_SCORE:
            return  # a plain company page ("Divisi Distribusi") isn't where you apply
        if score >= MIN_SCORE:
            candidates.append((score, pos, ApplyLink(url=url, kind=kind, score=score)))

    for m in _ANCHOR_RE.finditer(body_html):
        text = html.unescape(_TAG_RE.sub(" ", m.group(3) or ""))
        _consider(m.group(2), " ".join(text.split()), m.start())
    # URLs typed as plain text ("Link pendaftaran: https://...").
    stripped = _ANCHOR_RE.sub(" ", body_html)
    for m in _BARE_URL_RE.finditer(stripped):
        # Positions differ from body_html; use the text just before the URL as context.
        url = m.group(1)
        before = _TAG_RE.sub(" ", stripped[max(0, m.start() - 300):m.start()])
        if _normalize_url(url) in seen:
            continue
        base = _classify(_normalize_url(url), page_host, tokens)
        if base is None:
            continue
        kind, score = base
        score += 15  # a URL written out in the post is meant to be visited
        if _APPLY_CONTEXT_RE.search(before):
            score += 10
        seen.add(_normalize_url(url))
        if kind == "company" and score < MIN_COMPANY_SCORE:
            continue
        if score >= MIN_SCORE:
            candidates.append((score, len(body_html), ApplyLink(url=_normalize_url(url), kind=kind, score=score)))

    if not candidates:
        return None
    # Highest score; on ties the later link (apply sections close the post).
    candidates.sort(key=lambda c: (c[0], c[1]))
    return candidates[-1][2]


# Disnakerja (WP "DLPro" theme) hides the employer link behind its APPLY NOW button:
# ``{post}/download/`` lists one ``/download/?link=N`` entry per position, and each of
# those pages redirects with JavaScript (``var url = "https://forms.gle/..."``).
_WP_DOWNLOAD_ITEM_RE = re.compile(r"""<a\b[^>]*href=["']([^"']*/download/\?link=\d+)["'][^>]*>(.*?)</a>""", re.I | re.S)
_JS_REDIRECT_RES = (
    re.compile(r"""\bvar\s+url\s*=\s*["']([^"']+)["']"""),
    re.compile(r"""onclick=["']\s*location\.href\s*=\s*\\?['"]([^'"\\]+)"""),
    re.compile(r"""http-equiv=["']refresh["'][^>]*content=["'][^"']*url=([^"'>\s]+)""", re.I),
)


def extract_download_links(page_html: str, *, base_url: str) -> list[tuple[str, str]]:
    """``[(absolute_url, label)]`` of the ``/download/?link=N`` apply buttons on a promoter page."""
    host = urlparse(base_url)
    origin = f"{host.scheme or 'https'}://{host.netloc}"
    out: list[tuple[str, str]] = []
    for href, label in _WP_DOWNLOAD_ITEM_RE.findall(page_html or ""):
        url = html.unescape(href)
        if url.startswith("/"):
            url = origin + url
        text = " ".join(html.unescape(_TAG_RE.sub(" ", label)).split())
        if (url, text) not in out:
            out.append((url, text))
    return out


def extract_redirect_target(page_html: str) -> str:
    """The URL a promoter's interstitial "Start Apply... in 5 seconds" page sends to, or ``""``.

    Returns ``mailto:`` targets as-is; returns ``""`` for links back to a promoter site.
    """
    for rx in _JS_REDIRECT_RES:
        m = rx.search(page_html or "")
        if not m:
            continue
        url = _normalize_url(m.group(1))
        if url.lower().startswith("mailto:"):
            return url
        if url.lower().startswith(("http://", "https://")) and not is_promoter_url(url):
            return url
    return ""


def email_apply_url(text: str, *, title: str = "") -> tuple[str, str]:
    """``(mailto_url, email)`` for an HR email in the post text, or ``("", "")``.

    Used when a post has no apply link but says "kirim CV ke rekrutmen@...": the
    Apply button then opens the employer's inbox instead of the repost. The
    promoter's own addresses (info@disnakerja.com, ...) never count.
    """
    email = extract_hr_email(text or "")
    if not email:
        return "", ""
    domain = email.rsplit("@", 1)[-1].lower()
    if _matches(domain, "", PROMOTER_HOSTS):
        return "", ""
    url = f"mailto:{email}"
    if title:
        url += "?subject=" + quote(f"Lamaran {title}"[:120])
    return url, email


__all__ = [
    "ApplyLink",
    "email_apply_url",
    "extract_download_links",
    "extract_redirect_target",
    "ATS_HOSTS",
    "BOARD_HOSTS",
    "FORM_HOSTS",
    "MIN_SCORE",
    "PROMOTER_HOSTS",
    "company_tokens",
    "classify_apply_url",
    "find_direct_apply",
    "is_promoter_url",
]
