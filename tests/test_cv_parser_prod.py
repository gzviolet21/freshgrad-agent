"""Golden tests for the production CV parser (app/ai/cv_parser.py) and its bot wiring.

Fixtures are generated in-memory (PyMuPDF for PDFs, python-docx for DOCX), so everything runs offline.
Gemini is replaced by a FakeAI that records multimodal calls.
"""
from __future__ import annotations

import asyncio
import io
import zipfile
from types import SimpleNamespace
from typing import Any, Optional

import docx
import pymupdf as fitz
import pytest
from docx.oxml import parse_xml

from app.ai.classifier import extract_skills_from_text
from app.ai.client import AIClient
from app.ai.cv_parser import (
    MAX_CV_BYTES,
    CVValidationError,
    _order_blocks,
    detect_cv_kind,
    extract_docx_text,
    extract_pdf_text,
    extract_text_from_bytes,
    looks_garbled,
    parse_cv,
    parse_cv_upload,
)
from app.channels.base import format_cv_summary_html
from app.channels.telegram_bot import TelegramBotService
from app.config import Settings
from app.db import Database
from app.i18n import t
from app.models import StructuredCV

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 64
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 64


class FakeAI(AIClient):
    """Offline AIClient whose Gemini calls are scripted and recorded."""

    def __init__(
        self,
        *,
        live: bool = True,
        file_result: Optional[dict[str, Any]] = None,
        text_result: Optional[StructuredCV] = None,
    ) -> None:
        super().__init__(Settings(gemini_api_key=""))
        self._live = live
        self.file_result = file_result
        self.text_result = text_result
        self.file_calls: list[tuple[str, str, int]] = []
        self.text_prompts: list[str] = []

    @property
    def is_live(self) -> bool:  # type: ignore[override]
        return self._live

    def generate_json(self, prompt, schema_cls, **_kwargs):  # type: ignore[override]
        self.text_prompts.append(prompt)
        return self.text_result if self._live else None

    def generate_json_from_file(self, prompt, data, mime_type, schema_cls, **_kwargs):  # type: ignore[override]
        self.file_calls.append((prompt, mime_type, len(data)))
        if not self._live or self.file_result is None:
            return None
        return schema_cls.model_validate(self.file_result)


OFFLINE = FakeAI(live=False)


# ── Fixture builders ─────────────────────────────────────────────────────


def _pdf(*pages_builders, **save_kw) -> bytes:
    doc = fitz.open()
    for build in pages_builders:
        page = doc.new_page(width=595, height=842)
        build(page)
    data = doc.tobytes(**save_kw)
    doc.close()
    return data


def _two_column_cv(page) -> None:
    page.insert_textbox(
        fitz.Rect(40, 30, 560, 70),
        "Rizky Pratama | rizky.pratama@mail.com | +62 812 0000 1111 | Jakarta Selatan, Indonesia",
        fontsize=11,
    )
    page.insert_textbox(
        fitz.Rect(40, 100, 250, 420),
        "SKILLS\nAspen HYSYS\nAutoCAD\nHSE / K3\nMicrosoft Excel\nLean Six Sigma\n\n"
        "SERTIFIKASI\nAK3 Umum Kemnaker 2024\nLean Six Sigma Yellow Belt",
        fontsize=10,
    )
    page.insert_textbox(
        fitz.Rect(330, 100, 560, 520),
        "EDUCATION\nS1 Teknik Kimia, Institut Teknologi Bandung\nIPK 3.62/4.00, Lulus 2025\n\n"
        "EXPERIENCE\nMagang Process Engineer, PT Pertamina (Persero) Refinery Unit VI\n"
        "- Simulated distillation column in Aspen HYSYS and updated PFD and P&ID drawings\n"
        "- Supported HAZOP study for the crude unit revamp project\n\n"
        "ORGANISASI\nKetua Himpunan Mahasiswa Teknik Kimia",
        fontsize=10,
    )


def _blank_scan(page) -> None:
    page.draw_rect(fitz.Rect(50, 50, 545, 792), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))


def _docx_bytes() -> bytes:
    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = "Dewi Lestari | dewi.lestari@mail.com | Bekasi"
    d.sections[0].footer.paragraphs[0].text = "Referensi tersedia atas permintaan"
    d.add_paragraph("RINGKASAN")
    d.add_paragraph("Lulusan akuntansi yang teliti, siap bekerja full-time di Jabodetabek.")
    d.add_paragraph("PENDIDIKAN")
    table = d.add_table(rows=1, cols=4)
    for cell, value in zip(table.rows[0].cells, ["Universitas Gadjah Mada", "S1 Akuntansi", "IPK 3,71/4,00", "2020 - 2024"]):
        cell.text = value
    d.add_paragraph("SERTIFIKASI")
    d.add_paragraph("Brevet A & B - IAI (2024)")
    d.add_paragraph("TOEFL ITP 550")
    anchor = d.add_paragraph("PENGALAMAN")
    anchor._p.append(parse_xml(_TEXTBOX_RUN))
    d.add_paragraph("- Magang Staff Pajak di KAP Hendrawinata, menyiapkan SPT Masa PPN dan PPh 23 klien")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# A Word text box as Word writes it: DrawingML (mc:Choice) + VML duplicate (mc:Fallback).
_TEXTBOX_RUN = """<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
 xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
 xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
 xmlns:v="urn:schemas-microsoft-com:vml">
<mc:AlternateContent>
 <mc:Choice Requires="wps"><w:drawing><wps:wsp><wps:txbx><w:txbxContent>
  <w:p><w:r><w:t>KEAHLIAN</w:t></w:r></w:p>
  <w:p><w:r><w:t>SAP FICO, Accurate Online, e-Faktur, Microsoft Excel</w:t></w:r></w:p>
 </w:txbxContent></wps:txbx></wps:wsp></w:drawing></mc:Choice>
 <mc:Fallback><w:pict><v:shape><v:textbox><w:txbxContent>
  <w:p><w:r><w:t>KEAHLIAN</w:t></w:r></w:p>
  <w:p><w:r><w:t>SAP FICO, Accurate Online, e-Faktur, Microsoft Excel</w:t></w:r></w:p>
 </w:txbxContent></v:textbox></v:shape></w:pict></mc:Fallback>
</mc:AlternateContent></w:r>"""


ENGINEERING_CV_ID = """CURRICULUM VITAE
Rizky Pratama
Jakarta Timur | rizky@mail.com | 0812-3456-7890

PENDIDIKAN
S1 Teknik Kimia, Universitas Indonesia
IPK 3,55/4,00 - Lulus 2025

PENGALAMAN
- Magang Process Engineer di PT Chandra Asri Petrochemical, menghitung neraca massa dan energi unit cracker
- Kerja Praktik di PT Pupuk Kujang: evaluasi kinerja heat exchanger menggunakan Aspen HYSYS

ORGANISASI
- Ketua Divisi K3 Himpunan Mahasiswa Teknik Kimia

KEAHLIAN
Aspen HYSYS, Aspen Plus, AutoCAD, Microsoft Excel, HAZOP, K3

BAHASA
Bahasa Indonesia (native), Bahasa Inggris (TOEFL ITP 560)
"""

FINANCE_CV_ID = """Andini Putri
Tangerang Selatan | andini.putri@mail.com

PENDIDIKAN
D3 Akuntansi - Politeknik Negeri Jakarta (2021 - 2024)
IPK: 3.80 / 4.00

PENGALAMAN
- Magang Staff Accounting di PT Wings Surya, input jurnal harian di Accurate dan rekonsiliasi bank
- Asisten Laboratorium Akuntansi Perpajakan, membimbing praktikum e-Faktur

KEAHLIAN
Akuntansi, Perpajakan (PPh 21, PPN), Accurate Online, Zahir, SAP, Microsoft Excel (VLOOKUP, Pivot Table)

SERTIFIKASI
Brevet A & B - IAI
"""

TECH_CV_ID = """Fajar Nugroho, S.Kom
Depok, Jawa Barat | github.com/fajarn

Pendidikan
Sarjana Informatika, Universitas Gunadarma
Angkatan 2020, wisuda 2024. IPK 3.48/4.00

Proyek
- Membangun aplikasi kasir UMKM dengan Laravel, MySQL dan REST API untuk 30+ toko
- Aplikasi mobile presensi kampus berbasis Flutter dan Firebase, 2.000 pengguna aktif

Keahlian
PHP, Laravel, Python, JavaScript, React, MySQL, Git, Docker

Bahasa: Bahasa Indonesia, English
"""


# ── Validation ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "filename,data,code",
    [
        ("cv.pdf", b"", "empty_cv"),
        ("cv.pdf", b"   \n ", "empty_cv"),
        ("cv.pdf", b"%PDF-1.7\n" + b"0" * (MAX_CV_BYTES + 1), "too_large"),
        ("cv.doc", b"\xd0\xcf\x11\xe0legacy word", "unsupported_type"),
        ("cv.exe", b"MZ\x90\x00", "unsupported_type"),
        ("cv", b"%PDF-1.7", "unsupported_type"),
        ("cv.gif", b"GIF89a", "unsupported_type"),
        ("cv.pdf", b"PK\x03\x04 a docx renamed to pdf", "invalid_magic"),
        ("cv.docx", b"%PDF-1.7 a pdf renamed to docx", "invalid_magic"),
        ("cv.docx", b"\xd0\xcf\x11\xe0 encrypted/legacy office file", "invalid_magic"),
        ("cv.png", JPEG_BYTES, "invalid_magic"),
        ("cv.jpg", PNG_BYTES, "invalid_magic"),
        ("cv.txt", b"%PDF-1.7 binary", "invalid_magic"),
        ("cv.txt", b"hello\x00world", "invalid_magic"),
        ("cv.docx", b"PK\x03\x04" + b"\x00" * 200, "corrupted_file"),
    ],
)
def test_upload_validation_errors(filename: str, data: bytes, code: str) -> None:
    with pytest.raises(CVValidationError) as exc:
        parse_cv_upload(filename, data, OFFLINE)
    assert exc.value.code == code


def test_docx_zip_without_document_xml_is_corrupted() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/workbook.xml", "<workbook/>")  # an .xlsx renamed to .docx
    with pytest.raises(CVValidationError) as exc:
        detect_cv_kind("cv.docx", buf.getvalue())
    assert exc.value.code == "corrupted_file"


def test_validation_error_rejects_unknown_codes() -> None:
    with pytest.raises(ValueError):
        CVValidationError("nope")


@pytest.mark.parametrize(
    "filename,data,kind",
    [
        ("CV_Final.PDF", b"%PDF-1.4\n...", "pdf"),
        ("cv.pdf", b"\n\n%PDF-1.4 leading junk is tolerated", "pdf"),
        ("photo.JPEG", JPEG_BYTES, "jpeg"),
        ("photo.jpg", JPEG_BYTES, "jpeg"),
        ("scan.png", PNG_BYTES, "png"),
        ("cv.txt", "Nama: Budi\nS1 Teknik".encode(), "txt"),
    ],
)
def test_detect_cv_kind_accepts_valid_files(filename: str, data: bytes, kind: str) -> None:
    assert detect_cv_kind(filename, data) == kind


def test_encrypted_pdf_is_rejected() -> None:
    data = _pdf(_two_column_cv, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="rahasia", owner_pw="owner")
    with pytest.raises(CVValidationError) as exc:
        parse_cv_upload("cv.pdf", data, OFFLINE)
    assert exc.value.code == "encrypted_pdf"


def test_owner_password_only_pdf_still_opens() -> None:
    """Permission-restricted PDFs (no open password) are common from CV builders and must work."""
    data = _pdf(_two_column_cv, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="", owner_pw="owner")
    raw, structured, _ = parse_cv_upload("cv.pdf", data, OFFLINE)
    assert "Aspen HYSYS" in raw
    assert structured.parse_method == "pdf:heuristic"


def test_corrupt_pdf_is_rejected() -> None:
    data = b"%PDF-1.7\n" + bytes(range(256)) * 20
    with pytest.raises(CVValidationError) as exc:
        parse_cv_upload("cv.pdf", data, OFFLINE)
    assert exc.value.code == "corrupted_file"


# ── PDF extraction ───────────────────────────────────────────────────────


def test_two_column_pdf_reads_left_column_before_right() -> None:
    text = extract_pdf_text(_pdf(_two_column_cv))
    assert text.splitlines()[0].startswith("Rizky Pratama")
    # Sidebar stays contiguous: nothing from the right column is interleaved into it.
    sidebar = text[text.index("SKILLS"): text.index("Lean Six Sigma Yellow Belt")]
    assert "EDUCATION" not in sidebar and "Pertamina" not in sidebar
    assert text.index("Lean Six Sigma Yellow Belt") < text.index("EDUCATION") < text.index("ORGANISASI")


def test_two_column_pdf_golden_structured_offline() -> None:
    raw, cv, emb = parse_cv_upload("Rizky_CV.pdf", _pdf(_two_column_cv), OFFLINE)
    assert cv.parse_method == "pdf:heuristic"
    assert cv.full_name == "Rizky Pratama"
    assert cv.major == "Teknik Kimia"
    assert cv.university == "Institut Teknologi Bandung"
    assert cv.gpa == "3.62/4.00"
    assert cv.graduation_year == 2025
    assert {"Aspen HYSYS", "AutoCAD", "HSE / K3", "Lean Six Sigma", "Excel", "HAZOP", "P&ID", "PFD"} <= set(cv.skills)
    assert cv.inferred_roles[0] == "Junior Process Engineer"
    assert any("AK3 Umum" in c for c in cv.certifications)
    assert any("Yellow Belt" in c for c in cv.certifications)
    assert "Oil & Gas" in cv.industries
    assert cv.estimated_fulltime_yoe == 0.0
    assert len(emb) > 0 and raw


def test_pdf_page_cap_is_five() -> None:
    builders = [lambda p, i=i: p.insert_text((72, 72), f"PAGEMARKER{i} " + "Pengalaman kerja " * 5) for i in range(1, 8)]
    text = extract_pdf_text(_pdf(*builders))
    assert "PAGEMARKER5" in text
    assert "PAGEMARKER6" not in text and "PAGEMARKER7" not in text


def test_order_blocks_keeps_single_column_flow() -> None:
    blocks = [
        (40, 40, 500, 60, "Header spanning the page"),
        (40, 80, 200, 95, "Process Engineer Intern"),
        (450, 80, 555, 95, "Jan 2024 - Mar 2024"),
        (40, 100, 555, 140, "A wide paragraph describing the internship in detail across the page."),
        (40, 150, 200, 165, "Data Analyst Intern"),
        (450, 150, 555, 165, "Jun 2023"),
    ]
    out = _order_blocks(blocks, 595)
    assert out == [
        "Header spanning the page",
        "Process Engineer Intern",
        "Jan 2024 - Mar 2024",
        "A wide paragraph describing the internship in detail across the page.",
        "Data Analyst Intern",
        "Jun 2023",
    ]


SCANNED_RESULT = {
    "full_name": "Siti Rahmawati",
    "degree": "S1 Teknik Industri",
    "university": "Universitas Diponegoro",
    "graduation_year": 2025,
    "skills": ["PPIC", "SAP", "Minitab"],
    "inferred_roles": ["PPIC Staff", "Junior Production Planner"],
    "projects_and_experience": ["Magang PPIC di PT Astra Otoparts"],
    "languages": ["Indonesian", "English"],
    "summary": "Industrial engineering fresh graduate focused on production planning.",
    "major": "Teknik Industri",
    "gpa": "3.40/4.00",
    "certifications": ["Lean Six Sigma Yellow Belt"],
    "industries": ["Automotive"],
    "estimated_fulltime_yoe": 0.0,
    "parse_method": "",
    "raw_text": "Siti Rahmawati\nS1 Teknik Industri - Universitas Diponegoro\nKeahlian: PPIC, SAP, Minitab, Procurement",
}


def test_scanned_pdf_falls_back_to_gemini_multimodal() -> None:
    ai = FakeAI(file_result=SCANNED_RESULT)
    raw, cv, emb = parse_cv_upload("scan.pdf", _pdf(_blank_scan), ai)
    assert len(ai.file_calls) == 1
    prompt, mime, size = ai.file_calls[0]
    assert mime == "application/pdf" and size > 0
    assert "Magang" in prompt and "IPK" in prompt and "raw_text" in prompt
    assert cv.parse_method == "pdf_multimodal:gemini"
    assert raw.startswith("Siti Rahmawati")
    assert cv.major == "Teknik Industri" and cv.gpa == "3.40/4.00"
    # Canonical taxonomy skills found in the transcription are merged in.
    assert {"PPIC", "SAP", "Minitab", "Procurement"} <= set(cv.skills)
    assert ai.text_prompts == []  # no second text-only Gemini call
    assert emb


def test_garbled_pdf_text_layer_triggers_multimodal() -> None:
    data = _pdf(lambda p: p.insert_textbox(fitz.Rect(40, 40, 555, 800), "(cid:12)(cid:7)(cid:44) " * 60, fontsize=9))
    ai = FakeAI(file_result=SCANNED_RESULT)
    _, cv, _ = parse_cv_upload("canva.pdf", data, ai)
    assert len(ai.file_calls) == 1
    assert cv.parse_method == "pdf_multimodal:gemini"


def test_short_text_pdf_offline_uses_text_when_multimodal_unavailable() -> None:
    data = _pdf(lambda p: p.insert_text((72, 72), "Andi Wijaya - S1 Akuntansi - Brevet A & B, Accurate Online, SAP"))
    raw, cv, _ = parse_cv_upload("cv.pdf", data, OFFLINE)
    assert cv.parse_method == "pdf:heuristic"
    assert {"Brevet A/B", "Accurate", "SAP"} <= set(cv.skills)


def test_scanned_pdf_offline_is_empty_cv() -> None:
    with pytest.raises(CVValidationError) as exc:
        parse_cv_upload("scan.pdf", _pdf(_blank_scan), OFFLINE)
    assert exc.value.code == "empty_cv"


def test_scanned_pdf_when_gemini_returns_nothing_is_empty_cv() -> None:
    ai = FakeAI(file_result=None)
    with pytest.raises(CVValidationError) as exc:
        parse_cv_upload("scan.pdf", _pdf(_blank_scan), ai)
    assert exc.value.code == "empty_cv"
    assert len(ai.file_calls) == 1


@pytest.mark.parametrize(
    "text,garbled",
    [
        ("(cid:3)(cid:4)(cid:5)(cid:6)(cid:7) hello", True),
        (" abc", True),
        ("12/34/56 789 000 111 222 333 444 555 ---- ////", True),
        ("PengalamanKerjaPTPertaminaPerseroRefineryUnitVICilacapJawaTengah", True),
        ("", True),
        ("Rizky Pratama\nS1 Teknik Kimia, ITB (2025)\nAspen HYSYS, AutoCAD, K3 | +62 812 3456 7890", False),
    ],
)
def test_looks_garbled(text: str, garbled: bool) -> None:
    assert looks_garbled(text) is garbled


# ── DOCX extraction ──────────────────────────────────────────────────────


def test_docx_extracts_headers_tables_textboxes_and_footers() -> None:
    text = extract_docx_text(_docx_bytes())
    lines = text.splitlines()
    assert lines[0] == "Dewi Lestari | dewi.lestari@mail.com | Bekasi"  # header first
    assert lines[-1] == "Referensi tersedia atas permintaan"  # footer last
    assert "Universitas Gadjah Mada | S1 Akuntansi | IPK 3,71/4,00 | 2020 - 2024" in lines
    # Text box content is extracted once (mc:Fallback VML copy skipped) and right after its anchor.
    assert text.count("SAP FICO, Accurate Online, e-Faktur, Microsoft Excel") == 1
    assert lines.index("PENGALAMAN") < lines.index("KEAHLIAN") < lines.index("SAP FICO, Accurate Online, e-Faktur, Microsoft Excel")


def test_docx_golden_structured_offline() -> None:
    raw, cv, _ = parse_cv_upload("Dewi_CV.docx", _docx_bytes(), OFFLINE)
    assert cv.parse_method == "docx:heuristic"
    assert cv.full_name == "Dewi Lestari"  # from the DOCX page header banner
    assert cv.major == "Akuntansi"
    assert cv.university == "Universitas Gadjah Mada"
    assert cv.gpa == "3.71/4.00"
    assert cv.graduation_year == 2024
    assert {"SAP", "Accurate", "e-Faktur", "Brevet A/B", "Taxation", "Excel"} <= set(cv.skills)
    assert cv.inferred_roles[0] == "Junior Accountant / Tax Staff"
    assert any(c.startswith("Brevet A & B") for c in cv.certifications)
    assert any("TOEFL ITP 550" in c for c in cv.certifications)
    assert "Audit & Accounting" in cv.industries


def test_extract_text_from_bytes_backwards_compatible() -> None:
    assert "Aspen HYSYS" in extract_text_from_bytes("cv.pdf", _pdf(_two_column_cv))
    assert "Dewi Lestari" in extract_text_from_bytes("cv.docx", _docx_bytes())
    assert extract_text_from_bytes("notes.md", "  Halo\r\nDunia  ".encode()) == "Halo\nDunia"


# ── Image CVs ────────────────────────────────────────────────────────────


def test_png_cv_photo_uses_multimodal() -> None:
    ai = FakeAI(file_result=SCANNED_RESULT)
    raw, cv, emb = parse_cv_upload("cv_photo.png", PNG_BYTES, ai)
    assert ai.file_calls[0][1] == "image/png"
    assert cv.parse_method == "image_multimodal:gemini"
    assert cv.full_name == "Siti Rahmawati"
    assert "PPIC Staff" in cv.inferred_roles
    assert emb and raw


def test_jpeg_cv_photo_without_transcription_still_builds_raw_text() -> None:
    result = {**SCANNED_RESULT, "raw_text": ""}
    ai = FakeAI(file_result=result)
    raw, cv, _ = parse_cv_upload("IMG_2024.JPG", JPEG_BYTES, ai)
    assert ai.file_calls[0][1] == "image/jpeg"
    assert "Siti Rahmawati" in raw and "PPIC" in raw
    assert cv.parse_method == "image_multimodal:gemini"


def test_image_cv_offline_is_empty_cv() -> None:
    with pytest.raises(CVValidationError) as exc:
        parse_cv_upload("cv.jpg", JPEG_BYTES, OFFLINE)
    assert exc.value.code == "empty_cv"


# ── Bahasa Indonesia golden CVs (offline heuristic) ─────────────────────


def test_indonesian_engineering_cv() -> None:
    raw, cv, _ = parse_cv_upload("cv.txt", ENGINEERING_CV_ID.encode(), OFFLINE)
    assert cv.parse_method == "txt:heuristic"
    assert cv.full_name == "Rizky Pratama"  # 'CURRICULUM VITAE' banner skipped
    assert cv.degree.startswith("S1 Teknik Kimia")
    assert cv.major == "Teknik Kimia"
    assert cv.university == "Universitas Indonesia"
    assert cv.gpa == "3.55/4.00"
    assert cv.graduation_year == 2025
    assert {"Aspen HYSYS", "Aspen Plus", "AutoCAD", "HAZOP", "HSE / K3", "Mass & Energy Balance", "Heat Exchanger Design"} <= set(cv.skills)
    assert cv.inferred_roles[0] == "Junior Process Engineer"
    assert "Petrochemical" in cv.industries
    assert {"Indonesian", "English"} <= set(cv.languages)
    assert any("TOEFL" in c for c in cv.certifications)
    assert cv.estimated_fulltime_yoe == 0.0  # magang / kerja praktik / organisasi never count


def test_indonesian_finance_cv() -> None:
    _, cv, _ = parse_cv_upload("cv.txt", FINANCE_CV_ID.encode(), OFFLINE)
    assert cv.degree.startswith("D3 Akuntansi")
    assert cv.major == "Akuntansi"
    assert cv.university == "Politeknik Negeri Jakarta"
    assert cv.gpa == "3.80/4.00"
    assert cv.graduation_year == 2024
    assert {"Accounting", "Taxation", "Accurate", "Zahir", "SAP", "e-Faktur", "Bank Reconciliation", "Brevet A/B"} <= set(cv.skills)
    assert cv.inferred_roles[0] == "Junior Accountant / Tax Staff"
    assert "FMCG" in cv.industries
    assert any(c.startswith("Brevet A & B") for c in cv.certifications)


def test_indonesian_tech_cv() -> None:
    _, cv, _ = parse_cv_upload("cv.txt", TECH_CV_ID.encode(), OFFLINE)
    assert cv.full_name == "Fajar Nugroho, S.Kom"
    assert cv.major == "Informatika"
    assert cv.university == "Universitas Gunadarma"
    assert cv.gpa == "3.48/4.00"
    assert cv.graduation_year == 2024  # 'wisuda 2024', not 'angkatan 2020'
    assert {"PHP", "Laravel", "Flutter", "Python", "MySQL", "REST API", "Git", "Docker"} <= set(cv.skills)
    assert cv.inferred_roles[0] == "Junior Software Engineer"


def test_supply_chain_and_hr_role_hints() -> None:
    scm, _ = parse_cv("S1 Teknik Industri\nMagang PPIC, pengadaan barang, inventory control dan logistik gudang", OFFLINE)
    assert scm.inferred_roles[0] == "Supply Chain / PPIC Staff"
    assert {"PPIC", "Procurement", "Inventory Management", "Logistics", "Warehouse Management"} <= set(scm.skills)
    hr, _ = parse_cv("S1 Psikologi\nMagang HR: rekrutmen, payroll, HRIS Talenta, hubungan industrial", OFFLINE)
    assert hr.inferred_roles[0] == "HR Generalist / Recruitment Staff"
    assert {"Recruitment", "Payroll", "HRIS", "Employee Relations"} <= set(hr.skills)


# ── Gemini text path ─────────────────────────────────────────────────────


def test_gemini_text_result_is_finalized_and_gaps_filled() -> None:
    gemini = StructuredCV(
        full_name="Rizky Pratama",
        degree="S1 Teknik Kimia",
        skills=["Process Simulation", "Aspen HYSYS"],
        inferred_roles=["Junior Process Engineer", "Junior Process Engineer", "Management Trainee"],
        estimated_fulltime_yoe=-3,
        parse_method="should be overwritten",
    )
    ai = FakeAI(text_result=gemini)
    _, cv, _ = parse_cv_upload("cv.txt", ENGINEERING_CV_ID.encode(), ai)
    prompt = ai.text_prompts[0]
    for needle in ("S1", "D3", "IPK", "Magang", "Organisasi", "estimated_fulltime_yoe", "Jabodetabek"):
        assert needle in prompt
    assert cv.parse_method == "txt:gemini"
    assert cv.skills[:2] == ["Process Simulation", "Aspen HYSYS"]  # Gemini wording first
    assert "AutoCAD" in cv.skills  # taxonomy skills merged in
    assert cv.inferred_roles == ["Junior Process Engineer", "Management Trainee"]  # deduped
    assert cv.major == "Teknik Kimia" and cv.gpa == "3.55/4.00"  # filled from heuristic
    assert cv.estimated_fulltime_yoe == 0.0  # clamped


def test_gemini_yoe_is_clamped_high_and_rounded() -> None:
    ai = FakeAI(text_result=StructuredCV(skills=["SQL"], inferred_roles=["Data Analyst"], estimated_fulltime_yoe=1.2345))
    cv, _ = parse_cv("Budi\nSQL, Python", ai)
    assert cv.estimated_fulltime_yoe == 1.2
    assert cv.parse_method == "text:gemini"
    ai.text_result = StructuredCV(skills=["SQL"], inferred_roles=["Data Analyst"], estimated_fulltime_yoe=99)
    assert parse_cv("Budi\nSQL", ai)[0].estimated_fulltime_yoe == 40.0


def test_parse_cv_backwards_compatible_signature() -> None:
    cv, emb = parse_cv("Budi Santoso\nBachelor of Computer Science, Universitas Indonesia (Class of 2026)\nPython, React", OFFLINE)
    assert cv.parse_method == "text:heuristic"
    assert cv.major == "Computer Science"
    assert cv.graduation_year == 2026
    assert "Python" in cv.skills and emb


def test_old_stored_structured_cv_json_still_loads() -> None:
    legacy = '{"full_name": "Budi", "degree": "B.Sc", "skills": ["Python"], "inferred_roles": ["SWE"]}'
    cv = StructuredCV.model_validate_json(legacy)
    assert cv.major == "" and cv.gpa is None and cv.certifications == [] and cv.industries == []
    assert cv.estimated_fulltime_yoe == 0.0 and cv.parse_method == ""


# ── AI client multimodal call shape ──────────────────────────────────────


def test_generate_json_from_file_sends_inline_bytes_part() -> None:
    from google.genai import types

    captured: dict[str, Any] = {}

    def fake_generate_content(*, model, contents, config):
        captured.update(model=model, contents=contents, config=config)
        return SimpleNamespace(text='{"full_name": "Siti", "skills": ["PPIC"]}')

    ai = AIClient(Settings(gemini_api_key=""))
    assert ai.generate_json_from_file("p", b"%PDF-1.4", "application/pdf", StructuredCV) is None  # offline
    ai._client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate_content))
    out = ai.generate_json_from_file("Extract CV", b"%PDF-1.4 data", "application/pdf", StructuredCV)
    assert out is not None and out.full_name == "Siti" and out.skills == ["PPIC"]
    part, prompt = captured["contents"]
    assert isinstance(part, types.Part)
    assert part.inline_data.mime_type == "application/pdf"
    assert part.inline_data.data == b"%PDF-1.4 data"
    assert prompt == "Extract CV"
    assert captured["config"].response_mime_type == "application/json"


def test_generate_json_from_file_swallows_errors() -> None:
    def boom(**_):
        raise RuntimeError("quota")

    ai = AIClient(Settings(gemini_api_key=""))
    ai._client = SimpleNamespace(models=SimpleNamespace(generate_content=boom))
    assert ai.generate_json_from_file("p", PNG_BYTES, "image/png", StructuredCV) is None


# ── Shared taxonomy with the job classifier ──────────────────────────────


def test_classifier_uses_indonesian_skill_aliases() -> None:
    skills = extract_skills_from_text("Menguasai K3, pengadaan barang, Aspen HYSYS dan Brevet A/B. Paham SAP FICO.")
    assert {"HSE / K3", "Procurement", "Aspen HYSYS", "Brevet A/B", "SAP"} <= set(skills)
    # 'accurate' the adjective is not the Accurate accounting software
    assert "Accurate" not in extract_skills_from_text("Must be accurate and detail-oriented.")
    assert "Accurate" in extract_skills_from_text("Familiar with Accurate Online accounting software")


# ── CV summary card ──────────────────────────────────────────────────────


def test_cv_summary_shows_major_gpa_and_certifications() -> None:
    cv = StructuredCV(
        degree="Bachelor of Engineering",
        major="Teknik Kimia",
        gpa="3.62/4.00",
        graduation_year=2025,
        certifications=["AK3 Umum", "Lean Six Sigma <Yellow> Belt"],
        skills=["Aspen HYSYS"],
        inferred_roles=["Junior Process Engineer"],
    )
    en = format_cv_summary_html(cv)
    assert "📚 <b>Major:</b> Teknik Kimia · GPA 3.62/4.00" in en
    assert "📜 <b>Certifications:</b> AK3 Umum, Lean Six Sigma &lt;Yellow&gt; Belt" in en
    idn = format_cv_summary_html(cv, "id")
    assert "📚 <b>Jurusan:</b> Teknik Kimia · IPK 3.62/4.00" in idn
    assert "📜 <b>Sertifikasi:</b> AK3 Umum" in idn
    assert idn.rstrip().endswith("Sudah sesuai?")


def test_cv_summary_hides_major_already_in_degree_and_omits_empty_fields() -> None:
    cv = StructuredCV(degree="S1 Teknik Kimia", major="Teknik Kimia", gpa="3.5/4.0", skills=["AutoCAD"])
    html = format_cv_summary_html(cv, "id")
    assert "Jurusan" not in html
    assert "🎓 <b>Pendidikan:</b> S1 Teknik Kimia · IPK 3.5/4.0" in html
    assert "Sertifikasi" not in format_cv_summary_html(StructuredCV(), "id")


# ── Telegram handlers ────────────────────────────────────────────────────


class _Status:
    def __init__(self) -> None:
        self.edits: list[tuple[str, dict]] = []

    async def edit_text(self, text, **kw):
        self.edits.append((text, kw))


class _Msg:
    def __init__(self, *, document=None, photo=None) -> None:
        self.document = document
        self.photo = photo
        self.replies: list[tuple[str, dict]] = []
        self.status = _Status()

    async def reply_text(self, text, **kw):
        self.replies.append((text, kw))
        return self.status

    async def reply_html(self, text, **kw):
        self.replies.append((text, kw))
        return self.status


def _bot_context(data: bytes):
    calls: list[str] = []

    async def get_file(file_id):
        calls.append(file_id)

        async def download_as_bytearray():
            return bytearray(data)

        return SimpleNamespace(download_as_bytearray=download_as_bytearray)

    return SimpleNamespace(bot=SimpleNamespace(get_file=get_file)), calls


def _svc(tmp_path, ai: AIClient, lang: str = "id") -> TelegramBotService:
    svc = TelegramBotService.__new__(TelegramBotService)  # skip network-bound Application build
    svc.db = Database(tmp_path / "bot.db")
    svc.ai = ai
    svc.settings = Settings(gemini_api_key="")
    user, _ = svc.db.get_or_create_user("777", "Budi")
    svc.db.update_user(user.id, language=lang)
    return svc


def _tg_user():
    return SimpleNamespace(id=777, first_name="Budi", language_code="id")


def test_bot_photo_cv_is_parsed_and_summarized(tmp_path) -> None:
    svc = _svc(tmp_path, FakeAI(file_result=SCANNED_RESULT))
    msg = _Msg(photo=[SimpleNamespace(file_id="small", file_size=1000), SimpleNamespace(file_id="big", file_size=5000)])
    ctx, calls = _bot_context(JPEG_BYTES)
    asyncio.run(svc.handle_photo(SimpleNamespace(effective_user=_tg_user(), message=msg), ctx))

    assert calls == ["big"]  # largest resolution downloaded
    text, kw = msg.status.edits[-1]
    assert "CV kamu sudah aku terima" in text
    assert "📜 <b>Sertifikasi:</b> Lean Six Sigma Yellow Belt" in text
    user, _ = svc.db.get_or_create_user("777")
    stored = svc.db.get_user_cv(user.id)
    assert stored is not None and stored.filename == "cv_photo.jpg"
    assert stored.structured.parse_method == "image_multimodal:gemini"
    assert stored.structured.major == "Teknik Industri"


def test_bot_image_document_without_filename_uses_mime(tmp_path) -> None:
    svc = _svc(tmp_path, FakeAI(file_result=SCANNED_RESULT), lang="en")
    doc = SimpleNamespace(file_id="d1", file_name=None, mime_type="image/png", file_size=len(PNG_BYTES))
    msg = _Msg(document=doc)
    ctx, _ = _bot_context(PNG_BYTES)
    asyncio.run(svc.handle_document(SimpleNamespace(effective_user=_tg_user(), message=msg), ctx))
    assert "Got your CV" in msg.status.edits[-1][0]
    user, _ = svc.db.get_or_create_user("777")
    assert svc.db.get_user_cv(user.id).filename == "cv.png"


def test_bot_rejects_oversized_document_before_download(tmp_path) -> None:
    svc = _svc(tmp_path, OFFLINE)
    doc = SimpleNamespace(file_id="d1", file_name="cv.pdf", mime_type="application/pdf", file_size=MAX_CV_BYTES + 1)
    msg = _Msg(document=doc)
    ctx, calls = _bot_context(b"")
    asyncio.run(svc.handle_document(SimpleNamespace(effective_user=_tg_user(), message=msg), ctx))
    assert calls == []
    assert msg.replies[0][0] == t("id", "cv_err_too_large")


def test_bot_rejects_unsupported_extension(tmp_path) -> None:
    svc = _svc(tmp_path, OFFLINE, lang="en")
    doc = SimpleNamespace(file_id="d1", file_name="cv.doc", mime_type="application/msword", file_size=100)
    msg = _Msg(document=doc)
    ctx, calls = _bot_context(b"")
    asyncio.run(svc.handle_document(SimpleNamespace(effective_user=_tg_user(), message=msg), ctx))
    assert calls == []
    assert msg.replies[0][0] == t("en", "cv_err_unsupported_type")


@pytest.mark.parametrize(
    "filename,data_fn,code",
    [
        ("cv.pdf", lambda: _pdf(_two_column_cv, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y"), "encrypted_pdf"),
        ("cv.pdf", lambda: b"PK\x03\x04 not a pdf", "invalid_magic"),
        ("cv.pdf", lambda: _pdf(_blank_scan), "empty_cv"),
        ("cv.docx", lambda: b"PK\x03\x04" + b"\x00" * 100, "corrupted_file"),
    ],
)
def test_bot_shows_localized_validation_error(tmp_path, filename, data_fn, code) -> None:
    svc = _svc(tmp_path, OFFLINE)
    data = data_fn()
    doc = SimpleNamespace(file_id="d1", file_name=filename, mime_type="", file_size=len(data))
    msg = _Msg(document=doc)
    ctx, _ = _bot_context(data)
    asyncio.run(svc.handle_document(SimpleNamespace(effective_user=_tg_user(), message=msg), ctx))
    text, kw = msg.status.edits[-1]
    assert text == t("id", f"cv_err_{code}")
    assert kw.get("parse_mode") == "HTML"
    user, _ = svc.db.get_or_create_user("777")
    assert svc.db.get_user_cv(user.id) is None


def test_bot_docx_upload_end_to_end(tmp_path) -> None:
    svc = _svc(tmp_path, OFFLINE)
    data = _docx_bytes()
    doc = SimpleNamespace(file_id="d1", file_name="Dewi_CV.docx", mime_type="", file_size=len(data))
    msg = _Msg(document=doc)
    ctx, _ = _bot_context(data)
    asyncio.run(svc.handle_document(SimpleNamespace(effective_user=_tg_user(), message=msg), ctx))
    text, _ = msg.status.edits[-1]
    # Major is already in the degree cell, so it's folded into the education line with the IPK.
    assert "🎓 <b>Pendidikan:</b> S1 Akuntansi (Lulusan 2024) · IPK 3.71/4.00" in text
    assert "Jurusan" not in text
    assert "Brevet A &amp; B" in text


def test_heuristic_degree_skips_profile_sentence_and_tidies_caps_name() -> None:
    raw = (
        "M. RIZKY CONTOH\n"
        "rizky@example.com | Jakarta\n"
        "PROFIL\n"
        "Lulusan S1 Teknik Kimia dari Universitas Contoh dengan minat di proses.\n"
        "PENDIDIKAN\n"
        "Universitas Contoh Nusantara | S1 Teknik Kimia | IPK 3.50/4.00 | 2020 - 2024\n"
        "KEAHLIAN\n"
        "Aspen HYSYS, HAZOP, Microsoft Excel\n"
    )
    structured, _ = parse_cv(raw, OFFLINE)
    assert structured.degree == "S1 Teknik Kimia"
    assert structured.university == "Universitas Contoh Nusantara"
    assert structured.full_name == "M. Rizky Contoh"


def test_mixed_case_names_are_left_alone() -> None:
    structured, _ = parse_cv("Dewi van der Berg\nS1 Akuntansi Universitas Contoh 2024\nSkills: Excel, SAP, Accurate", OFFLINE)
    assert structured.full_name == "Dewi van der Berg"
