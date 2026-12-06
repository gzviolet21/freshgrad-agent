"""Generate clean, single-column, 1-page ATS-parseable tailored PDF resumes via PyMuPDF."""

from __future__ import annotations

import re
from html import escape

import pymupdf

from app.i18n import lang_of
from app.models import Job, TailoringResult, User, UserCV

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+62|62|08)[0-9\s\-]{8,15}")
_LINKEDIN_RE = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9\-_%]+/?", re.I)


def _extract_contact_line(raw_text: str) -> str:
    parts: list[str] = []
    if m := _EMAIL_RE.search(raw_text or ""):
        parts.append(m.group(0))
    if m := _PHONE_RE.search(raw_text or ""):
        parts.append(" ".join(m.group(0).split()))
    if m := _LINKEDIN_RE.search(raw_text or ""):
        parts.append(m.group(0))
    return " · ".join(dict.fromkeys(parts))


def _slug(text: str, max_len: int = 24) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", (text or "").strip()).strip("_")
    return (cleaned[:max_len] or "CV").strip("_")


def build_tailored_cv_pdf(
    user: User,
    cv: UserCV,
    job: Job,
    tailoring: TailoringResult,
) -> tuple[str, bytes]:
    """Render a tailored 1-page single-column ATS PDF CV and return ``(filename, pdf_bytes)``."""
    lang = lang_of(user)
    s = cv.structured
    name = (s.full_name or user.name or "Candidate").strip()
    contact = _extract_contact_line(cv.raw_text)
    loc_pref = ", ".join(user.target_locations) if user.target_locations else job.location
    header_sub = " · ".join(p for p in [contact, loc_pref] if p)

    # Merge skills + tailored ATS keywords (case-insensitive dedup)
    merged_skills: list[str] = []
    seen_skills: set[str] = set()
    for skill in [*tailoring.ats_keywords, *s.skills]:
        clean = (skill or "").strip()
        if clean and clean.casefold() not in seen_skills:
            seen_skills.add(clean.casefold())
            merged_skills.append(clean)

    # Labels
    if lang == "id":
        lbl_summary = "RINGKASAN PROFIL"
        lbl_skills = "KEAHLIAN & KATA KUNCI ATS"
        lbl_highlights = f"POIN UNGGULAN & PENGALAMAN (DISESUAIKAN UNTUK {job.title.upper()})"
        lbl_edu = "PENDIDIKAN"
        lbl_extra = "SERTIFIKASI & BAHASA"
        summary_text = (
            f"Lulusan {s.degree or 'Fresh Graduate'}"
            + (f" jurusan {s.major}" if s.major and s.major.lower() not in (s.degree or "").lower() else "")
            + f" yang berfokus pada {', '.join(s.inferred_roles[:2]) or job.title}. "
            + f"Berorientasi hasil untuk posisi {job.title} di {job.company}."
        )
    else:
        lbl_summary = "PROFESSIONAL SUMMARY"
        lbl_skills = "KEY SKILLS & ATS KEYWORDS"
        lbl_highlights = f"RELEVANT HIGHLIGHTS & EXPERIENCE (TAILORED FOR {job.title.upper()})"
        lbl_edu = "EDUCATION"
        lbl_extra = "CERTIFICATIONS & LANGUAGES"
        summary_text = (
            f"{s.degree or 'Fresh Graduate'}"
            + (f" in {s.major}" if s.major and s.major.lower() not in (s.degree or "").lower() else "")
            + f" focused on {', '.join(s.inferred_roles[:2]) or job.title}. "
            + f"Ready to contribute immediately as {job.title} at {job.company}."
        )

    if s.summary:
        summary_text = f"{s.summary.strip()} {summary_text}" if len(s.summary) < 160 else s.summary.strip()

    bullets = [b.strip() for b in [*tailoring.bullet_rewrites[:3], *s.projects_and_experience[:4]] if b and b.strip()]
    bullets_html = "".join(f"<li>{escape(b)}</li>" for b in bullets[:7])

    edu_parts = [s.degree or "Fresh Graduate"]
    if s.major and s.major.lower() not in (s.degree or "").lower():
        edu_parts.append(s.major)
    if s.university:
        edu_parts.append(s.university)
    if s.graduation_year:
        edu_parts.append(str(s.graduation_year))
    if s.gpa:
        edu_parts.append(f"GPA/IPK {s.gpa}")
    edu_line = " · ".join(edu_parts)

    extras: list[str] = []
    if s.certifications:
        extras.append(f"Certifications: {', '.join(s.certifications[:6])}")
    if s.languages:
        extras.append(f"Languages: {', '.join(s.languages[:5])}")

    extra_block = (
        f"<h2>{escape(lbl_extra)}</h2><p>{'<br/>'.join(escape(e) for e in extras)}</p>"
        if extras
        else ""
    )

    html_doc = f"""
    <html>
    <head>
    <style>
      body {{ font-family: sans-serif; font-size: 9.5pt; line-height: 1.38; color: #111827; }}
      h1 {{ font-size: 16pt; margin: 0 0 2pt 0; color: #0f172a; }}
      .sub {{ font-size: 8.8pt; color: #475569; margin: 0 0 10pt 0; border-bottom: 1.2pt solid #cbd5e1; padding-bottom: 6pt; }}
      .target {{ font-size: 9.5pt; font-weight: bold; color: #1e3a8a; margin: 0 0 3pt 0; }}
      h2 {{ font-size: 10pt; color: #0f172a; margin: 10pt 0 3pt 0; border-bottom: 0.6pt solid #e2e8f0; padding-bottom: 2pt; }}
      p {{ margin: 0 0 4pt 0; }}
      ul {{ margin: 2pt 0 4pt 14pt; padding: 0; }}
      li {{ margin-bottom: 2.5pt; }}
    </style>
    </head>
    <body>
      <h1>{escape(name)}</h1>
      <div class="target">{escape(job.title)}</div>
      <div class="sub">{escape(header_sub)}</div>

      <h2>{escape(lbl_summary)}</h2>
      <p>{escape(summary_text[:450])}</p>

      <h2>{escape(lbl_skills)}</h2>
      <p>{escape(', '.join(merged_skills[:16]))}</p>

      <h2>{escape(lbl_highlights)}</h2>
      <ul>{bullets_html}</ul>

      <h2>{escape(lbl_edu)}</h2>
      <p>{escape(edu_line)}</p>

      {extra_block}
    </body>
    </html>
    """

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)  # A4
    page.insert_htmlbox(pymupdf.Rect(36, 36, 559, 806), html_doc)
    pdf_bytes = doc.tobytes(deflate=True)
    doc.close()

    filename = f"CV_{_slug(name, 20)}_{_slug(job.title, 26)}.pdf"[:64]
    return filename, pdf_bytes
