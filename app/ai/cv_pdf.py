"""Generate clean, single-column, 1-page ATS-parseable tailored PDF resumes via PyMuPDF.

Same content and visual hierarchy as the editable Word CV (``app.ai.cv_docx``): name in
bold charcoal, target role in teal, a pipe-separated contact bar, uppercase bold headings
with a bottom rule, and dates / cities right-aligned. Text stays selectable (real text,
no images) so ATS parsers can read it, and the HTML box shrinks to keep it on one page.
"""

from __future__ import annotations

import copy
import hashlib
import threading
from collections import OrderedDict
from html import escape
from typing import Optional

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
body {{ font-size: {BODY_PT - 0.5}pt; line-height: 1.24; color: #{INK}; }}
.name {{ font-size: {NAME_PT}pt; font-weight: bold; color: #{INK}; margin: 0; }}
.role {{ font-size: {ROLE_PT}pt; color: #{TEAL}; margin: 1pt 0 0 0; }}
.contact {{ font-size: 8.6pt; color: #{MUTED}; margin: 2pt 0 0 0; }}
h2 {{ font-size: {HEADING_PT}pt; font-weight: bold; color: #{INK}; margin: 7pt 0 2.5pt 0;
      padding-bottom: 1.5pt; border-bottom: 0.8pt solid #{RULE}; text-transform: uppercase; }}
p {{ margin: 0 0 2pt 0; }}
table.row {{ width: 100%; border-collapse: collapse; margin: 2.5pt 0 0 0; }}
table.row td {{ padding: 0; vertical-align: top; }}
td.left {{ font-weight: bold; }}
td.right {{ text-align: right; color: #{MUTED}; white-space: nowrap; }}
.sub {{ font-style: italic; color: #{MUTED}; margin: 0; }}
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
        if b.sub:
            out.append(f'<p class="sub">{escape(b.sub)}</p>')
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
    if c.education:
        parts.append(f"<h2>{escape(lab['education'])}</h2>{_entries(c.education)}")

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
        parts.extend(
            f'<p><span class="lbl">{escape(k)}:</span> {escape(v)}</p>' if k else f"<p>{escape(v)}</p>"
            for k, v in c.skills
        )
    if c.achievements:
        parts.append(f"<h2>{escape(lab['achievements'])}</h2>{_ul(c.achievements)}")
    return "<html><body>" + "".join(parts) + "</body></html>"


def _box() -> pymupdf.Rect:
    margin = MARGIN_IN * 72
    return pymupdf.Rect(margin, margin, A4[0] - margin, A4[1] - margin)


_FIT_CACHE_LOCK = threading.Lock()
_FIT_CACHE: OrderedDict[str, CVContent] = OrderedDict()
_FIT_CACHE_MAX = 32


def _measure_fill_on_doc(doc: pymupdf.Document, box: pymupdf.Rect, content: CVContent) -> float:
    page = doc.new_page(width=A4[0], height=A4[1])
    spare, _ = page.insert_htmlbox(box, render_cv_html(content), css=_CSS, scale_low=1)
    doc.delete_page(0)
    if spare < 0:
        return 1.01
    return 1.0 - spare / box.height


def measure_fill(content: CVContent) -> float:
    """Fraction of the A4 text box the CV fills at full size; > 1.0 means it overflows."""
    doc = pymupdf.open()
    try:
        return _measure_fill_on_doc(doc, _box(), content)
    finally:
        doc.close()


_ORIGINAL_MEASURE_FILL = measure_fill


def _drop_lowest_bullet(blocks: list[EntryBlock], keep_min: int) -> bool:
    best: Optional[tuple[float, int, EntryBlock, int]] = None
    for order, b in enumerate(blocks):
        if len(b.bullets) <= keep_min:
            continue
        idx = len(b.bullets) - 1  # bullets are sorted by relevance: the last is the weakest
        score = b.scores[idx] if idx < len(b.scores) else 0.0
        key = (score, -order)
        if best is None or key < best[:2]:
            best = (score, -order, b, idx)
    if best is None:
        return False
    _, _, block, idx = best
    del block.bullets[idx]
    if idx < len(block.scores):
        del block.scores[idx]
    return True


def _drop_last_bare_entry(blocks: list[EntryBlock], keep: int) -> bool:
    """Drop the last entry that has no bullets, while more than ``keep`` entries remain."""
    if len(blocks) <= keep:
        return False
    for i in range(len(blocks) - 1, -1, -1):
        if not blocks[i].bullets:
            del blocks[i]
            return True
    return False


def _pop(items: list[str], keep: int) -> bool:
    if len(items) > keep:
        items.pop()
        return True
    return False


def fit_cv_content(content: CVContent, max_steps: int = 80) -> CVContent:
    """Trim the least valuable lines until the CV fits one A4 page at full font size.

    Work experience is protected longest; achievements, leadership and education extras go
    first, and within a role the least job-relevant bullet goes first. If it still overflows,
    the PDF renderer shrinks the font as a last resort.
    """
    raw_key = f"{max_steps}|{content.full_name}|{content.target_role}|{content.company}|{content.lang}|{render_cv_html(content)}"
    cache_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    use_cache = measure_fill is _ORIGINAL_MEASURE_FILL
    if use_cache:
        with _FIT_CACHE_LOCK:
            hit = _FIT_CACHE.get(cache_key)
            if hit is not None:
                _FIT_CACHE.move_to_end(cache_key)
                return copy.deepcopy(hit)

    c = copy.deepcopy(content)
    side = lambda: c.leadership + c.projects  # noqa: E731
    steps = (
        lambda: _pop(c.achievements, 3),
        lambda: _drop_lowest_bullet(side(), 1),
        lambda: _drop_lowest_bullet(c.experience, 3),
        lambda: _drop_lowest_bullet(c.education, 1),
        lambda: _drop_last_bare_entry(c.leadership, 2),
        lambda: _pop(c.achievements, 1),
        lambda: _drop_lowest_bullet(c.experience, 2),
        lambda: _drop_lowest_bullet(side(), 0),
        lambda: _drop_lowest_bullet(c.education, 0),
        lambda: _pop(c.achievements, 0),
        lambda: _drop_last_bare_entry(c.leadership, 0),
        lambda: _drop_lowest_bullet(c.experience, 1),
    )
    if use_cache:
        doc = pymupdf.open()
        box = _box()
        try:
            for _ in range(max_steps):
                if _measure_fill_on_doc(doc, box, c) <= 1.0:
                    break
                if not any(step() for step in steps):
                    break
        finally:
            doc.close()
        with _FIT_CACHE_LOCK:
            _FIT_CACHE[cache_key] = copy.deepcopy(c)
            while len(_FIT_CACHE) > _FIT_CACHE_MAX:
                _FIT_CACHE.popitem(last=False)
    else:
        for _ in range(max_steps):
            if measure_fill(c) <= 1.0:
                break
            if not any(step() for step in steps):
                break
    return c


def build_tailored_cv_pdf(
    user: User,
    cv: UserCV,
    job: Job,
    tailoring: TailoringResult,
) -> tuple[str, bytes]:
    """Render a tailored 1-page single-column ATS PDF CV and return ``(filename, pdf_bytes)``."""
    content = fit_cv_content(build_cv_content(user, cv, job, tailoring))
    doc = pymupdf.open()
    page = doc.new_page(width=A4[0], height=A4[1])
    # scale_low=0: after trimming, shrink the font only if it still doesn't fit.
    page.insert_htmlbox(
        _box(),
        render_cv_html(content),
        css=_CSS,
        scale_low=0,
    )
    doc.set_metadata({"title": f"CV {content.full_name}", "author": content.full_name, "producer": "", "creator": ""})
    pdf_bytes = doc.tobytes(deflate=True, garbage=3)
    doc.close()
    return cv_filename(content.full_name, job.company, job.title, "pdf"), pdf_bytes


__all__ = ["build_tailored_cv_pdf", "fit_cv_content", "measure_fill", "render_cv_html"]
