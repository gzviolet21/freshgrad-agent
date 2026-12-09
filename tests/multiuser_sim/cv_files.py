"""Render synthetic personas into the file formats real users send from their phones.

Everything is generated in memory (PyMuPDF + python-docx), so the suite stays offline
and no binary fixtures live in git. ``export_all()`` writes the same files to a folder
for manual testing against a staging bot.
"""
from __future__ import annotations

import functools
import io
from pathlib import Path

import docx
import pymupdf as fitz

from .personas import BAD_UPLOADS, BadUpload, Persona, cv_lines

_A4 = (595, 842)
_HEADERS = {
    "PROFIL", "PENDIDIKAN", "PENGALAMAN", "ORGANISASI", "KEAHLIAN", "SERTIFIKASI",
    "SUMMARY", "EDUCATION", "EXPERIENCE", "ORGANIZATIONS", "SKILLS", "CERTIFICATIONS",
}
_EXT = {
    "pdf": ".pdf",
    "pdf_2col": ".pdf",
    "scanned_pdf": ".pdf",
    "docx": ".docx",
    "docx_table": ".docx",
    "txt": ".txt",
    "photo_jpeg": ".jpg",
    "photo_png": ".png",
}


def filename_for(p: Persona) -> str:
    stem = "CV_" + p.name.replace(" ", "_")
    if p.fmt.startswith("photo"):
        # Phones name photos like this; Telegram compressed photos have no name at all.
        stem = f"IMG_2025{int(p.key.split('-')[1]):04d}"
    return stem + _EXT[p.fmt]


def _pdf_lines(lines: list[str]) -> list[str]:
    # The built-in Helvetica has no "•" glyph (it renders as "?"), so PDFs use "-".
    return [f"- {ln[2:]}" if ln.startswith("• ") else ln for ln in lines]


def _pdf_single(lines: list[str]) -> bytes:
    lines = _pdf_lines(lines)
    doc = fitz.open()
    page = doc.new_page(width=_A4[0], height=_A4[1])
    y = 60.0
    for i, line in enumerate(lines):
        size = 16 if i == 0 else 10
        if line in _HEADERS:
            size = 11
        if line:
            rect = fitz.Rect(50, y, _A4[0] - 50, y + 40)
            used = page.insert_textbox(rect, line, fontsize=size, fontname="helv")
            # insert_textbox returns the unused height (negative on overflow).
            y += max(14.0, 40 - used) if used >= 0 else 40
        else:
            y += 8
    out = doc.tobytes()
    doc.close()
    return out


def _pdf_two_column(lines: list[str]) -> bytes:
    """Canva-style: name banner, sidebar (contact, skills, certs) and main column."""
    lines = _pdf_lines(lines)
    doc = fitz.open()
    page = doc.new_page(width=_A4[0], height=_A4[1])
    page.insert_text((40, 60), lines[0], fontsize=18, fontname="helv")
    # Split: skills/cert sections go to the sidebar, the rest to the main column.
    side: list[str] = [lines[1].replace(" | ", "\n"), lines[2], ""]
    main: list[str] = []
    bucket = main
    for line in lines[4:]:
        if line in ("KEAHLIAN", "SKILLS", "SERTIFIKASI", "CERTIFICATIONS"):
            bucket = side
        elif line in _HEADERS:
            bucket = main
        bucket.append(line)
    page.insert_textbox(fitz.Rect(30, 90, 190, 820), "\n".join(side), fontsize=9, fontname="helv")
    page.insert_textbox(fitz.Rect(210, 90, 565, 820), "\n".join(main), fontsize=10, fontname="helv")
    out = doc.tobytes()
    doc.close()
    return out


def _render_image(pdf_bytes: bytes, fmt: str) -> bytes:
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pix = doc[0].get_pixmap(dpi=110)
    out = pix.tobytes("jpeg" if fmt == "jpeg" else "png")
    doc.close()
    return out


def _scanned_pdf(pdf_bytes: bytes) -> bytes:
    """A PDF that is just a picture of the page (phone scanner apps), no text layer."""
    img = _render_image(pdf_bytes, "jpeg")
    doc = fitz.open()
    page = doc.new_page(width=_A4[0], height=_A4[1])
    page.insert_image(page.rect, stream=img)
    out = doc.tobytes()
    doc.close()
    return out


def _docx(lines: list[str], *, table_education: bool) -> bytes:
    d = docx.Document()
    section = d.sections[0]
    # Contact line in the header, like many Word templates.
    section.header.paragraphs[0].text = lines[1]
    d.add_heading(lines[0], level=1)
    i = 2
    while i < len(lines):
        line = lines[i]
        if table_education and line in ("PENDIDIKAN", "EDUCATION"):
            d.add_heading(line, level=2)
            cells = [c.strip() for c in lines[i + 1].split("|")]
            table = d.add_table(rows=1, cols=len(cells))
            for cell, value in zip(table.rows[0].cells, cells):
                cell.text = value
            i += 2
            continue
        if line in _HEADERS:
            d.add_heading(line, level=2)
        elif line.startswith("• "):
            d.add_paragraph(line[2:], style="List Bullet")
        elif line:
            d.add_paragraph(line)
        i += 1
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@functools.lru_cache(maxsize=512)
def build_cv_file(p: Persona) -> tuple[str, bytes]:
    """Cached: PDFs embed a timestamp, so the same persona must reuse the same bytes."""
    lines = cv_lines(p)
    if p.fmt == "pdf":
        data = _pdf_single(lines)
    elif p.fmt == "pdf_2col":
        data = _pdf_two_column(lines)
    elif p.fmt == "scanned_pdf":
        data = _scanned_pdf(_pdf_single(lines))
    elif p.fmt == "docx":
        data = _docx(lines, table_education=False)
    elif p.fmt == "docx_table":
        data = _docx(lines, table_education=True)
    elif p.fmt == "txt":
        data = "\n".join(lines).encode("utf-8")
    elif p.fmt == "photo_jpeg":
        data = _render_image(_pdf_single(lines), "jpeg")
    elif p.fmt == "photo_png":
        data = _render_image(_pdf_two_column(lines), "png")
    else:  # pragma: no cover
        raise ValueError(p.fmt)
    return filename_for(p), data


def build_bad_upload(b: BadUpload) -> tuple[str, bytes]:
    from app.ai.cv_parser import MAX_CV_BYTES

    if b.kind == "encrypted_pdf":
        doc = fitz.open()
        doc.new_page().insert_text((50, 80), f"{b.name} CV {b.key}", fontsize=12)
        data = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="rahasia", owner_pw="pemilik")
        doc.close()
    elif b.kind == "oversized_pdf":
        data = b"%PDF-1.7\n" + b"0" * (MAX_CV_BYTES + 1024)
    elif b.kind == "legacy_doc":
        data = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512  # OLE2 header (Word 97-2003)
    elif b.kind == "not_a_pdf":
        data = b"PK\x03\x04 renamed zip, not a pdf"
    elif b.kind == "blank_pdf":
        doc = fitz.open()
        doc.new_page()
        data = doc.tobytes()
        doc.close()
    else:  # pragma: no cover
        raise ValueError(b.kind)
    return b.filename, data


def export_all(out_dir: str | Path, personas, bad_uploads=BAD_UPLOADS) -> list[Path]:
    """Write every persona CV (and the bad uploads) to ``out_dir`` for manual phone testing."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for p in personas:
        name, data = build_cv_file(p)
        path = out / f"{p.key}_{name}"
        path.write_bytes(data)
        written.append(path)
    bad_dir = out / "should_be_rejected"
    bad_dir.mkdir(exist_ok=True)
    for b in bad_uploads:
        if b.kind == "oversized_pdf":
            continue  # 5 MB of zeros isn't worth shipping; the harness covers it.
        name, data = build_bad_upload(b)
        path = bad_dir / f"{b.key}_{name}"
        path.write_bytes(data)
        written.append(path)
    return written
