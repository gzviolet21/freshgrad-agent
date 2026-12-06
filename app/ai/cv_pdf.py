"""Generate clean, single-column, 1-page ATS-parseable tailored PDF resumes via PyMuPDF.

Same content and visual hierarchy as the editable Word CV (``app.ai.cv_docx``): name in
bold charcoal, target role in teal, a pipe-separated contact bar, uppercase bold headings
with a bottom rule, and dates / cities right-aligned. Text stays selectable (real text,
no images) so ATS parsers can read it, and the HTML box shrinks to keep it on one page.
"""

from __future__ import annotations

from html import escape

import pymupdf

from app.ai.cv_docx import (
    BODY_PT,
    HEADING_PT,
    INK,
    MARGIN_IN,
    MUTED,
    NAME_PT,
    ROLE_PT,
    RULE,
    TEAL,
    CVContent,
    EntryBlock,
    build_cv_content,
    cv_filename,
)
from app.models import Job, TailoringResult, User, UserCV

A4 = (595, 842)  # points

_CSS = f"""
* {{ font-family: sans-serif; }}
body {{ font-size: {BODY_PT - 0.5}pt; line-height: 1.32; color: #{INK}; }}
.name {{ font-size: {NAME_PT}pt; font-weight: bold; color: #{INK}; margin: 0; }}
.role {{ font-size: {ROLE_PT}pt; color: #{TEAL}; margin: 1pt 0 0 0; }}
.contact {{ font-size: 8.6pt; color: #{MUTED}; margin: 2pt 0 0 0; }}
h2 {{ font-size: {HEADING_PT}pt; font-weight: bold; color: #{INK}; margin: 9pt 0 3pt 0;
      padding-bottom: 1.5pt; border-bottom: 0.8pt solid #{RULE}; text-transform: uppercase; }}
p {{ margin: 0 0 2pt 0; }}
table.row {{ width: 100%; border-collapse: collapse; margin: 2.5pt 0 0 0; }}
table.row td {{ padding: 0; vertical-align: top; }}
td.left {{ font-weight: bold; }}
td.right {{ text-align: right; color: #{MUTED}; white-space: nowrap; }}
ul {{ margin: 1pt 0 1pt 12pt; padding: 0; }}
li {{ margin: 0 0 1.5pt 0; }}
.lbl {{ font-weight: bold; }}
"""


def _row(left: str, right: str = "") -> str:
    return (
        '<table class="row"><tr>'
        f'<td class="left">{escape(left)}</td>'
        f'<td class="right">{escape(right)}</td>'
        "</tr></table>"
    )


def _ul(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{escape(i)}</li>" for i in items) + "</ul>" if items else ""


def _entries(blocks: list[EntryBlock]) -> str:
    out: list[str] = []
    for b in blocks:
        if b.heading or b.date:
            out.append(_row(b.heading, b.date))
        out.append(_ul(b.bullets))
    return "".join(out)


def render_cv_html(c: CVContent) -> str:
    lab = c.labels
    parts = [f'<p class="name">{escape(c.full_name)}</p>']
    if c.target_role:
        parts.append(f'<p class="role">{escape(c.target_role)}</p>')
    if c.contact:
        parts.append(f'<p class="contact">{escape(" | ".join(c.contact))}</p>')

    parts.append(f"<h2>{escape(lab['profile'])}</h2><p>{escape(c.profile)}</p>")
    parts.append(f"<h2>{escape(lab['education'])}</h2>")
    parts.append(_row(c.education_line, c.education_meta))
    parts.append(_ul(c.education_details))

    if c.tailored_bullets or c.experience:
        heading = lab["experience_tailored"] if c.tailored_bullets else lab["experience"]
        parts.append(f"<h2>{escape(heading)}</h2>")
        parts.append(_ul(c.tailored_bullets))
        parts.append(_entries(c.experience))
    if c.leadership:
        parts.append(f"<h2>{escape(lab['leadership'])}</h2>{_entries(c.leadership)}")
    if c.projects:
        parts.append(f"<h2>{escape(lab['projects'])}</h2>{_entries(c.projects)}")
    if c.skills:
        parts.append(f"<h2>{escape(lab['skills'])}</h2>")
        parts.extend(f'<p><span class="lbl">{escape(k)}:</span> {escape(v)}</p>' for k, v in c.skills)
    return "<html><body>" + "".join(parts) + "</body></html>"


def build_tailored_cv_pdf(
    user: User,
    cv: UserCV,
    job: Job,
    tailoring: TailoringResult,
) -> tuple[str, bytes]:
    """Render a tailored 1-page single-column ATS PDF CV and return ``(filename, pdf_bytes)``."""
    content = build_cv_content(user, cv, job, tailoring)
    margin = MARGIN_IN * 72
    doc = pymupdf.open()
    page = doc.new_page(width=A4[0], height=A4[1])
    # scale_low=0: shrink the font as far as needed so a long CV still fits on one page.
    page.insert_htmlbox(
        pymupdf.Rect(margin, margin, A4[0] - margin, A4[1] - margin),
        render_cv_html(content),
        css=_CSS,
        scale_low=0,
    )
    doc.set_metadata({"title": f"CV {content.full_name}", "author": content.full_name, "producer": "", "creator": ""})
    pdf_bytes = doc.tobytes(deflate=True, garbage=3)
    doc.close()
    return cv_filename(content.full_name, job.company, job.title, "pdf"), pdf_bytes


__all__ = ["build_tailored_cv_pdf", "render_cv_html"]
