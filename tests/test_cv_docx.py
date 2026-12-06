"""Offline tests for the editable .docx ATS CV, the blank template and the upgraded PDF layout."""
from __future__ import annotations

import io
import zipfile
from datetime import datetime, timezone

import pymupdf
import pytest
from docx import Document
from docx.enum.text import WD_TAB_ALIGNMENT
from docx.shared import Pt

from app.ai.cv_docx import (
    DOCX_MIME,
    build_blank_ats_template_docx,
    build_cv_content,
    build_tailored_cv_docx,
    classify_entry,
    cv_filename,
    extract_contact_parts,
    parse_entry,
)
from app.ai.cv_pdf import build_tailored_cv_pdf
from app.models import Job, StructuredCV, TailoringResult, User, UserCV

NOW = datetime(2026, 12, 6, 6, 0, tzinfo=timezone.utc)


def _user(lang: str = "en", **kw) -> User:
    return User(id=7, channel_user_id="7", name="Rina", language=lang, created_at=NOW, **kw)


def _cv(**structured_overrides) -> UserCV:
    structured = dict(
        full_name="Rina Wijaya",
        degree="S1 Akuntansi",
        major="Akuntansi",
        university="Universitas Gadjah Mada",
        graduation_year=2025,
        gpa="3.72/4.00",
        skills=["Excel", "SAP", "Accounts Payable", "Bank Reconciliation", "Teamwork"],
        projects_and_experience=[
            "Finance Intern at PT Astra International Tbk (Jun 2024 - Aug 2024): reconciled 300+ vendor invoices in SAP and flagged 12 duplicate payments",
            "Ketua Divisi Acara, Himpunan Mahasiswa Akuntansi (2023 - 2024): led 15 members to run a 400-participant accounting olympiad",
            "Skripsi: Analysis of e-Faktur adoption on SME tax compliance in Yogyakarta using SPSS",
        ],
        certifications=["Brevet A & B — IAI (2024)"],
        languages=["Indonesian (Native)", "English (Professional)"],
        inferred_roles=["Accounting Staff"],
    )
    structured.update(structured_overrides)
    return UserCV(
        id=1,
        user_id=7,
        filename="cv.pdf",
        raw_text=(
            "Rina Wijaya\nJakarta Selatan\nrina.wijaya@gmail.com | 0812-3456-7890 | "
            "linkedin.com/in/rinawijaya | https://github.com/rinaw\nS1 Akuntansi UGM"
        ),
        structured=StructuredCV(**structured),
        embedding=[],
        updated_at=NOW,
    )


JOB = Job(
    external_id="j1",
    source="kalibrr:id",
    title="Accounting Staff",
    company="PT Unilever Indonesia Tbk",
    location="Jakarta, Indonesia",
    apply_url="https://example.com/j1",
    skills_required=["Accounts Payable", "SAP", "Tax"],
)
TAILORING = TailoringResult(
    ats_keywords=["Accounts Payable", "Month-end Closing", "PSAK"],
    bullet_rewrites=[
        "Prepared PPN and PPh 23 working papers for 20 SME clients as a DJP tax volunteer.",
        "Reconciled 300+ vendor invoices per month in SAP during a Finance internship at Astra, flagging 12 duplicate payments before month-end closing.",
    ],
)


def _docx_text(data: bytes) -> tuple[Document, str]:
    doc = Document(io.BytesIO(data))
    return doc, "\n".join(p.text for p in doc.paragraphs)


# ── helpers ──────────────────────────────────────────────────────────────


def test_contact_bar_order_city_phone_email_linkedin_portfolio() -> None:
    parts = extract_contact_parts(_cv().raw_text)
    assert parts == [
        "Jakarta Selatan",
        "0812-3456-7890",
        "rina.wijaya@gmail.com",
        "linkedin.com/in/rinawijaya",
        "github.com/rinaw",
    ]


def test_contact_city_falls_back_to_specific_target_location_only() -> None:
    raw = "Budi\nbudi@mail.com"
    assert extract_contact_parts(raw, _user(target_locations=["Surabaya"]))[0] == "Surabaya"
    assert extract_contact_parts(raw, _user(target_locations=["Jabodetabek"])) == ["budi@mail.com"]


@pytest.mark.parametrize(
    "args,expected",
    [
        (("Rina Wijaya", "PT Unilever Indonesia Tbk", "Accounting Staff", "docx"),
         "CV_Rina_Wijaya_Unilever_Indonesia_Accounting_Staff.docx"),
        (("Rina Wijaya", "PT Bank Rakyat Indonesia (Persero) Tbk", "Officer Development Program", "pdf"),
         "CV_Rina_Wijaya_Bank_Rakyat_Indonesia_Officer_Development_Program.pdf"),
        (("Ñandú Ölçer", "", "HR / GA Staff", "docx"), "CV_Nandu_Olcer_HR_GA_Staff.docx"),
    ],
)
def test_cv_filename_convention(args, expected) -> None:
    name = cv_filename(*args)
    assert name == expected
    assert len(name.rsplit(".", 1)[0]) <= 72


def test_cv_filename_caps_long_names() -> None:
    name = cv_filename("A" * 60, "B" * 60, "C" * 60, "docx")
    assert len(name) <= 72 + len(".docx") and name.endswith(".docx")


def test_parse_entry_splits_heading_date_and_bullet() -> None:
    block = parse_entry("Finance Intern at PT Astra (Jun 2024 - Aug 2024): reconciled 300+ invoices in SAP")
    assert block.heading == "Finance Intern at PT Astra"
    assert block.date == "Jun 2024 - Aug 2024"
    assert block.bullets == ["Reconciled 300+ invoices in SAP."]
    assert parse_entry("Built a Power BI cash-flow dashboard").bullets == ["Built a Power BI cash-flow dashboard."]


@pytest.mark.parametrize(
    "text,kind",
    [
        ("Finance Intern at PT Astra", "experience"),
        ("Magang di Bank BCA bagian operasional", "experience"),
        ("Ketua Himpunan Mahasiswa Teknik Sipil", "leadership"),
        ("Volunteer at Relawan Pajak", "leadership"),
        ("Skripsi: analisis kualitas air sungai", "project"),
        ("Built a Power BI dashboard", "project"),
    ],
)
def test_classify_entry(text: str, kind: str) -> None:
    assert classify_entry(text) == kind


def test_summary_fallback_drops_unbacked_rewrites_and_keywords() -> None:
    c = build_cv_content(_user(), _cv(), JOB, TAILORING)
    assert c.source == "summary"  # short raw text: no sections to rebuild
    # Both AI rewrites add facts the CV doesn't have (PPh 23 / 20 clients; "month-end closing").
    assert c.tailored_bullets == []
    assert len(c.rejected_rewrites) == 2
    assert c.unbacked_keywords == ["Month-end Closing", "PSAK"]
    astra = c.experience[0]
    assert astra.heading == "Finance Intern at PT Astra International Tbk"
    assert astra.date == "Jun 2024 - Aug 2024"
    assert astra.bullets == ["Reconciled 300+ vendor invoices in SAP and flagged 12 duplicate payments."]
    assert [b.heading for b in c.leadership] == ["Ketua Divisi Acara, Himpunan Mahasiswa Akuntansi"]
    assert c.projects and c.projects[0].heading == "Skripsi"
    assert c.education[0].date == "Yogyakarta | 2025"
    assert "Applying for the Accounting Staff role at PT Unilever Indonesia Tbk" in c.profile
    skills = dict(c.skills)
    assert "SAP" in skills["Technical"] and "Excel" in skills["Technical"]
    methods = skills["Methods / ATS Keywords"].split(", ")
    assert "Month-end Closing" not in methods and methods.count("Accounts Payable") == 1


def test_summary_fallback_keeps_a_verified_rewrite() -> None:
    honest = TailoringResult(bullet_rewrites=[
        "Reconciled 300+ vendor invoices in SAP and flagged 12 duplicate payments as a Finance Intern at Astra.",
    ])
    c = build_cv_content(_user(), _cv(), JOB, honest)
    assert c.tailored_bullets == honest.bullet_rewrites
    assert c.experience[0].bullets == []  # not printed twice


def test_empty_sections_are_omitted_not_placeholdered() -> None:
    cv = _cv(projects_and_experience=[], certifications=[], languages=[])
    _, text = _docx_text(build_tailored_cv_docx(_user(), cv, JOB, TailoringResult())[1])
    assert "LEADERSHIP & ORGANIZATIONS" not in text
    assert "PROJECTS" not in text
    assert "[" not in text  # no template brackets in a tailored CV


# ── tailored .docx ───────────────────────────────────────────────────────


def test_tailored_docx_layout_and_content() -> None:
    filename, data = build_tailored_cv_docx(_user(), _cv(), JOB, TAILORING)
    assert filename == "CV_Rina_Wijaya_Unilever_Indonesia_Accounting_Staff.docx"
    assert data[:2] == b"PK"
    assert DOCX_MIME.endswith("wordprocessingml.document")

    doc, text = _docx_text(data)
    section = doc.sections[0]
    assert abs(section.page_width.mm - 210) < 1 and abs(section.page_height.mm - 297) < 1
    assert abs(section.left_margin.inches - 0.6) < 0.01 and abs(section.top_margin.inches - 0.6) < 0.01

    # Single column: no tables, no images, no text boxes / shapes.
    assert doc.tables == []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        body = z.read("word/document.xml").decode()
        assert not any(n.startswith("word/media/") for n in z.namelist())
    assert "<w:txbxContent" not in body and "<w:drawing" not in body and 'w:num="2"' not in body

    # Header hierarchy.
    name_p, role_p, contact_p = doc.paragraphs[0], doc.paragraphs[1], doc.paragraphs[2]
    name_run = name_p.runs[0]
    assert name_p.text == "Rina Wijaya" and name_run.bold and name_run.font.size == Pt(15)
    assert str(name_run.font.color.rgb) == "141413" and name_run.font.name == "Calibri"
    assert role_p.text == "Accounting Staff" and str(role_p.runs[0].font.color.rgb) == "0F766E"
    assert role_p.runs[0].font.size == Pt(10.5)
    assert contact_p.text.count(" | ") == 4

    headings = ["PROFILE", "EDUCATION", "WORK EXPERIENCE",
                "LEADERSHIP & ORGANIZATIONS", "PROJECTS", "SKILLS & CERTIFICATIONS"]
    positions = [text.index(h) for h in headings]
    assert positions == sorted(positions)
    for p in doc.paragraphs:
        if p.text in headings:
            assert p.runs[0].bold and p.runs[0].font.size == Pt(10.5)
            assert p._p.pPr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}pBdr") is not None

    # Education line has a right-aligned tab stop with city & year.
    edu = next(p for p in doc.paragraphs if p.text.startswith("S1 Akuntansi —"))
    assert "\tYogyakarta | 2025" in edu.text
    assert edu.paragraph_format.tab_stops[0].alignment == WD_TAB_ALIGNMENT.RIGHT

    assert "Reconciled 300+ vendor invoices in SAP" in text
    assert "Brevet A & B" in text and "Certifications:" in text
    assert "PSAK" not in text and "Month-end Closing" not in text  # job-ad keywords the CV lacks


def test_tailored_docx_bahasa_labels() -> None:
    _, text = _docx_text(build_tailored_cv_docx(_user("id"), _cv(), JOB, TAILORING)[1])
    for h in ("PROFIL", "PENDIDIKAN", "KEAHLIAN & SERTIFIKASI", "IPK: 3.72/4.00"):
        assert h in text
    assert "Melamar posisi Accounting Staff di PT Unilever Indonesia Tbk" in text


def test_tailored_docx_handles_minimal_cv() -> None:
    cv = UserCV(id=2, user_id=7, raw_text="", structured=StructuredCV(), embedding=[], updated_at=NOW)
    filename, data = build_tailored_cv_docx(_user(), cv, JOB, TailoringResult())
    assert filename.startswith("CV_Rina_")
    _, text = _docx_text(data)
    assert "PROFILE" in text and "EDUCATION" in text


# ── blank template ───────────────────────────────────────────────────────


@pytest.mark.parametrize("lang,title,weak", [("en", "HOW TO USE THIS TEMPLATE", "Weak"), ("id", "CARA MEMAKAI TEMPLATE INI", "Lemah")])
def test_blank_template_has_placeholders_and_guide_page(lang: str, title: str, weak: str) -> None:
    filename, data = build_blank_ats_template_docx(lang)
    assert filename.endswith(".docx") and filename.startswith("CV_ATS_Template")
    doc, text = _docx_text(data)
    assert text.startswith("[")  # [FULL NAME] / [NAMA LENGKAP]
    assert title in text
    assert len(doc.tables) == 2  # weak-vs-strong + words-to-cut (guide page only)
    assert doc.tables[0].rows[0].cells[0].text == weak
    assert len(doc.tables[0].rows) >= 4 and len(doc.tables[1].rows) >= 4
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert 'w:type="page"' in z.read("word/document.xml").decode()
    # The CV part comes before the page break and the guide.
    assert text.index("[") < text.index(title)


# ── upgraded PDF ─────────────────────────────────────────────────────────


def _pdf_text(data: bytes) -> tuple[int, str]:
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        return doc.page_count, "\n".join(p.get_text() for p in doc)
    finally:
        doc.close()


def test_pdf_shares_layout_naming_and_content() -> None:
    filename, data = build_tailored_cv_pdf(_user(), _cv(), JOB, TAILORING)
    assert filename == "CV_Rina_Wijaya_Unilever_Indonesia_Accounting_Staff.pdf"
    pages, text = _pdf_text(data)
    assert pages == 1
    for needle in ("Rina Wijaya", "PROFILE", "EDUCATION", "LEADERSHIP & ORGANIZATIONS", "Yogyakarta | 2025",
                   "Jun 2024 - Aug 2024", "rina.wijaya@gmail.com | linkedin.com/in/rinawijaya", "Accounts Payable"):
        assert needle in text
    assert "Month-end Closing" not in text


def test_pdf_stays_one_page_for_a_long_cv() -> None:
    long_items = [f"Project {i}: built a long data pipeline with Python and SQL for client number {i} "
                  "covering ingestion, cleaning, validation and dashboarding in Power BI" for i in range(10)]
    tailoring = TailoringResult(ats_keywords=["Python", "SQL"] * 3,
                                bullet_rewrites=[f"Tailored highlight {i} " + "with measurable impact " * 6 for i in range(6)])
    pages, text = _pdf_text(build_tailored_cv_pdf(_user(), _cv(projects_and_experience=long_items), JOB, tailoring)[1])
    assert pages == 1 and "Rina Wijaya" in text
