"""Synthetic fresh-graduate personas for the multi-user ShareLok simulation.

Every persona is fictional: names use "Contoh"/"Fiktif"/"Sampel" (Indonesian for
example/fictional/sample), universities are invented, emails are @example.com and
phone numbers are in the reserved-looking +62 812-0000-xxxx block. Each CV carries a
unique ``SIM-xx`` marker so the harness can prove no text from one user's CV ever
reaches another user's chat.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional

CVFormat = Literal["pdf", "pdf_2col", "docx", "docx_table", "txt", "photo_jpeg", "photo_png", "scanned_pdf"]
Channel = Literal["telegram", "whatsapp"]


@dataclass(frozen=True)
class Persona:
    key: str  # "SIM-01" etc., printed on the CV and used as the isolation marker
    name: str
    lang: Literal["en", "id"]  # language the CV is written in (and the phone's app language)
    channel: Channel
    fmt: CVFormat
    degree: str  # as written on the CV, e.g. "S1 Teknik Kimia"
    major: str
    university: str
    grad_year: int
    gpa: Optional[str]
    city: str
    skills: tuple[str, ...]
    experience: tuple[str, ...]
    organisations: tuple[str, ...] = ()
    certifications: tuple[str, ...] = ()
    summary: str = ""
    location_choice: str = "Jabodetabek"  # callback value from LOCATION_CHOICES
    no_sales: bool = False
    # Job-title keywords (lowercase): at least one top match should contain one of them.
    expect_any: tuple[str, ...] = ()
    # Job-title keywords that must never be matched for this persona.
    forbid: tuple[str, ...] = ()
    notes: str = ""

    @property
    def email(self) -> str:
        slug = self.name.lower().replace(" ", ".")
        return f"{slug}.{self.key.split('-')[1]}@example.com"

    @property
    def phone(self) -> str:
        return f"+62 812-0000-{int(self.key.split('-')[1]):04d}"

    @property
    def wa_sender(self) -> str:
        return f"6281200000{int(self.key.split('-')[1]):03d}"

    @property
    def tg_user_id(self) -> int:
        return 900_000 + int(self.key.split("-")[1])

    @property
    def first_name(self) -> str:
        return self.name.split()[0]


def cv_lines(p: Persona) -> list[str]:
    """Plain-text CV body in the persona's language, one visual line per item."""
    if p.lang == "id":
        h = {
            "profile": "PROFIL",
            "edu": "PENDIDIKAN",
            "exp": "PENGALAMAN",
            "org": "ORGANISASI",
            "skills": "KEAHLIAN",
            "cert": "SERTIFIKASI",
        }
        gpa = f"IPK {p.gpa}" if p.gpa else ""
        grad = f"Lulus {p.grad_year}"
    else:
        h = {
            "profile": "SUMMARY",
            "edu": "EDUCATION",
            "exp": "EXPERIENCE",
            "org": "ORGANIZATIONS",
            "skills": "SKILLS",
            "cert": "CERTIFICATIONS",
        }
        gpa = f"GPA {p.gpa}" if p.gpa else ""
        grad = f"Graduated {p.grad_year}"
    lines = [
        p.name.upper(),
        f"{p.email} | {p.phone} | {p.city}",
        f"ID Kandidat: {p.key}",
        "",
        h["profile"],
        p.summary or f"Fresh graduate {p.degree} from {p.university}.",
        "",
        h["edu"],
        f"{p.university} | {p.degree} | {gpa} | {p.grad_year - 4} - {p.grad_year}".replace(" |  |", " |"),
        grad,
        "",
        h["exp"],
        *[f"• {e}" for e in p.experience],
    ]
    if p.organisations:
        lines += ["", h["org"], *[f"• {o}" for o in p.organisations]]
    lines += ["", h["skills"], ", ".join(p.skills)]
    if p.certifications:
        lines += ["", h["cert"], *[f"• {c}" for c in p.certifications]]
    return lines


def cv_text(p: Persona) -> str:
    return "\n".join(cv_lines(p))


PERSONAS: tuple[Persona, ...] = (
    Persona(
        key="SIM-01", name="Andi Contoh", lang="en", channel="telegram", fmt="pdf",
        degree="Bachelor of Engineering in Chemical Engineering", major="Chemical Engineering",
        university="Institut Teknologi Contoh", grad_year=2025, gpa="3.62/4.00", city="Bekasi",
        skills=("Aspen HYSYS", "AutoCAD", "HAZOP", "Process Simulation", "Microsoft Excel"),
        experience=(
            "Process Engineering Intern, PT Kimia Fiktif (Jun 2024 - Aug 2024): simulated a distillation column in Aspen HYSYS and cut reboiler duty 6%",
            "Final project: design of a 50,000 ton/year bioethanol plant with HAZOP study",
        ),
        organisations=("Head of Academic Division, Chemical Engineering Student Association",),
        certifications=("AK3 Umum (Kemnaker)",),
        expect_any=("process engineer", "production engineer", "process"),
        forbid=("nurse", "perawat", "legal", "tax"),
    ),
    Persona(
        key="SIM-02", name="Sari Fiktif", lang="id", channel="telegram", fmt="docx_table",
        degree="S1 Akuntansi", major="Akuntansi", university="Universitas Contoh Nusantara",
        grad_year=2024, gpa="3.71/4.00", city="Jakarta Timur",
        skills=("Brevet A & B", "Accurate", "SAP", "Microsoft Excel", "Laporan Keuangan", "PPh 21"),
        experience=(
            "Magang Staf Pajak, KAP Sampel & Rekan (Jan 2024 - Mar 2024): menyiapkan SPT Masa PPN 15 klien",
            "Asisten Laboratorium Akuntansi, Universitas Contoh Nusantara (2022 - 2023)",
        ),
        certifications=("Brevet A & B (IAI)",),
        expect_any=("tax", "pajak", "accounting", "akuntan", "finance"),
        forbid=("nurse", "perawat", "software", "process engineer"),
    ),
    Persona(
        key="SIM-03", name="Rina Sampel", lang="id", channel="whatsapp", fmt="pdf_2col",
        degree="S1 Psikologi", major="Psikologi", university="Universitas Fiktif Indonesia",
        grad_year=2025, gpa="3.55/4.00", city="Depok",
        skills=("Rekrutmen", "Psikotes", "HRIS", "Wawancara", "Microsoft Excel"),
        experience=(
            "Magang HR Recruitment, PT Sampel Retail (Feb 2025 - Mei 2025): screening 300 CV dan menjadwalkan 80 interview",
            "Asisten praktikum Psikodiagnostik (2023 - 2024)",
        ),
        organisations=("Sekretaris BEM Fakultas Psikologi",),
        expect_any=("hr", "human", "recruit", "talent", "people"),
        forbid=("nurse", "perawat", "process engineer", "software"),
    ),
    Persona(
        key="SIM-04", name="Budi Contoh", lang="en", channel="telegram", fmt="pdf",
        degree="Bachelor of Computer Science", major="Computer Science",
        university="Universitas Contoh Nusantara", grad_year=2025, gpa="3.48/4.00", city="Tangerang Selatan",
        skills=("Python", "JavaScript", "React", "PostgreSQL", "Docker", "Git", "REST API"),
        experience=(
            "Software Engineering Intern, PT Startup Fiktif (Jul 2024 - Dec 2024): built 12 REST endpoints in FastAPI with PostgreSQL",
            "Capstone: React + Node.js campus marketplace used by 400 students",
        ),
        expect_any=("software", "developer", "engineer", "backend", "frontend"),
        forbid=("nurse", "perawat", "tax", "legal"),
        notes="Shares first+last name with SIM-17 to test same-name isolation.",
    ),
    Persona(
        key="SIM-05", name="Dewi Fiktif", lang="en", channel="whatsapp", fmt="docx",
        degree="Bachelor of Science in Statistics", major="Statistics",
        university="Institut Sampel Bogor", grad_year=2024, gpa="3.80/4.00", city="Bogor",
        skills=("SQL", "Python", "Tableau", "Power BI", "Statistics", "Microsoft Excel"),
        experience=(
            "Data Analyst Intern, PT Bank Contoh (Jan 2024 - Jun 2024): built a Power BI churn dashboard for 3 regional branches",
            "Thesis: credit default prediction with logistic regression on 20,000 loans",
        ),
        expect_any=("data", "analyst", "business intelligence"),
        forbid=("nurse", "perawat", "legal", "civil"),
    ),
    Persona(
        key="SIM-06", name="Eko Sampel", lang="id", channel="telegram", fmt="pdf",
        degree="S1 Teknik Industri", major="Teknik Industri", university="Universitas Fiktif Indonesia",
        grad_year=2025, gpa="3.40/4.00", city="Cikarang",
        skills=("PPIC", "Lean Manufacturing", "SAP", "Minitab", "Microsoft Excel", "Six Sigma"),
        experience=(
            "Kerja Praktik PPIC, PT Otomotif Contoh (Jul 2024 - Agu 2024): menyusun MRP mingguan untuk 120 part",
            "Tugas Akhir: penjadwalan produksi dengan metode heuristik untuk pabrik garmen",
        ),
        certifications=("Lean Six Sigma Yellow Belt",),
        expect_any=("ppic", "production", "supply chain", "industrial", "planner"),
        forbid=("nurse", "perawat", "legal"),
    ),
    Persona(
        key="SIM-07", name="Fitri Contoh", lang="id", channel="whatsapp", fmt="docx",
        degree="S1 Teknologi Pangan", major="Teknologi Pangan", university="Institut Sampel Bogor",
        grad_year=2024, gpa="3.58/4.00", city="Bogor",
        skills=("HACCP", "GMP", "ISO 22000", "Quality Control", "Analisis Mikrobiologi"),
        experience=(
            "Magang Quality Control, PT Makanan Fiktif (Jan 2024 - Apr 2024): uji mikrobiologi 200 sampel produk susu",
        ),
        certifications=("HACCP Awareness",),
        expect_any=("quality", "qc", "qa", "food", "r&d", "product development"),
        forbid=("nurse", "perawat", "software"),
    ),
    Persona(
        key="SIM-08", name="Gilang Fiktif", lang="en", channel="telegram", fmt="pdf_2col",
        degree="Bachelor of Engineering in Civil Engineering", major="Civil Engineering",
        university="Universitas Contoh Nusantara", grad_year=2025, gpa="3.30/4.00", city="Jakarta Barat",
        skills=("AutoCAD", "SAP2000", "ETABS", "Quantity Surveying", "Microsoft Project"),
        experience=(
            "Site Engineer Intern, PT Konstruksi Sampel (Jun 2024 - Sep 2024): supervised rebar installation on a 12-floor building",
        ),
        expect_any=("civil", "site", "structural", "quantity"),
        forbid=("nurse", "perawat", "tax", "hr"),
    ),
    Persona(
        key="SIM-09", name="Hana Sampel", lang="id", channel="telegram", fmt="docx",
        degree="D3 Keperawatan", major="Keperawatan", university="Politeknik Kesehatan Contoh",
        grad_year=2024, gpa="3.45/4.00", city="Tangerang",
        skills=("Asuhan Keperawatan", "BLS", "Rekam Medis"),
        experience=(
            "Praktik Klinik Keperawatan, RS Fiktif Sehat (2023 - 2024): rotasi IGD, ICU dan rawat inap",
        ),
        certifications=("BTCLS", "STR Perawat"),
        expect_any=("nurse", "perawat"),
        forbid=("software", "process engineer", "tax"),
    ),
    Persona(
        key="SIM-10", name="Indra Contoh", lang="id", channel="whatsapp", fmt="txt",
        degree="S1 Ilmu Hukum", major="Ilmu Hukum", university="Universitas Fiktif Indonesia",
        grad_year=2025, gpa="3.52/4.00", city="Jakarta Selatan",
        skills=("Legal Drafting", "Contract Review", "Riset Hukum", "Microsoft Word"),
        experience=(
            "Magang Legal, Kantor Hukum Sampel (Feb 2025 - Mei 2025): menyusun 25 draf perjanjian kerja sama",
        ),
        expect_any=("legal", "hukum", "compliance"),
        forbid=("nurse", "perawat", "software", "process engineer"),
    ),
    Persona(
        key="SIM-11", name="Joko Fiktif", lang="en", channel="telegram", fmt="docx",
        degree="Bachelor of Management", major="Management", university="Universitas Contoh Nusantara",
        grad_year=2025, gpa="3.35/4.00", city="Jakarta Pusat",
        skills=("Digital Marketing", "Social Media", "Google Analytics", "Canva", "Content Writing", "SEO"),
        experience=(
            "Digital Marketing Intern, PT Brand Contoh (Jan 2025 - Apr 2025): grew Instagram reach 35% in 3 months",
        ),
        no_sales=True,
        expect_any=("marketing", "brand", "content", "social media", "management trainee"),
        forbid=("sales", "canvass", "nurse"),
        notes="Taps the No Sales/Canvassing dealbreaker.",
    ),
    Persona(
        key="SIM-12", name="Kartika Sampel", lang="id", channel="telegram", fmt="pdf",
        degree="S1 Desain Komunikasi Visual", major="Desain Komunikasi Visual",
        university="Institut Seni Contoh", grad_year=2024, gpa="3.66/4.00", city="Bandung",
        skills=("Adobe Illustrator", "Adobe Photoshop", "Figma", "Canva", "UI/UX"),
        experience=(
            "Magang Graphic Designer, Studio Fiktif (Jul 2023 - Des 2023): membuat 60 konten feed Instagram",
        ),
        location_choice="Bandung/Jabar",
        expect_any=("design", "desain", "ui", "ux", "creative"),
        forbid=("nurse", "perawat", "tax"),
    ),
    Persona(
        key="SIM-13", name="Lukman Contoh", lang="en", channel="whatsapp", fmt="pdf",
        degree="Bachelor of Engineering in Mechanical Engineering", major="Mechanical Engineering",
        university="Institut Teknologi Contoh", grad_year=2025, gpa="3.51/4.00", city="Karawang",
        skills=("SolidWorks", "AutoCAD", "Preventive Maintenance", "Root Cause Analysis", "PLC"),
        experience=(
            "Maintenance Intern, PT Pabrik Sampel (Jun 2024 - Aug 2024): reduced unplanned downtime on 2 packing lines",
        ),
        expect_any=("maintenance", "mechanical", "reliability", "plant", "engineer"),
        forbid=("nurse", "perawat", "legal", "tax"),
    ),
    Persona(
        key="SIM-14", name="Maya Fiktif", lang="id", channel="telegram", fmt="photo_jpeg",
        degree="S1 Biologi", major="Biologi", university="Universitas Fiktif Indonesia",
        grad_year=2025, gpa="3.60/4.00", city="Jakarta Utara",
        skills=("PCR", "Analisis Mikrobiologi", "Quality Control", "Good Laboratory Practice"),
        experience=("Asisten Laboratorium Mikrobiologi (2023 - 2025)",),
        expect_any=("laboratory", "lab", "quality", "qc", "analyst"),
        forbid=("software", "tax"),
        notes="Phone photo of a printed CV: needs Gemini multimodal (offline: expected empty_cv).",
    ),
    Persona(
        key="SIM-15", name="Nanda Sampel", lang="en", channel="whatsapp", fmt="scanned_pdf",
        degree="Bachelor of Economics in Accounting", major="Accounting",
        university="Universitas Contoh Nusantara", grad_year=2024, gpa="3.44/4.00", city="Bekasi",
        skills=("Accurate", "Microsoft Excel", "Accounts Payable", "Bank Reconciliation"),
        experience=("Finance Intern, PT Distribusi Fiktif (Jan 2024 - Apr 2024): reconciled 9 bank accounts monthly",),
        expect_any=("account", "finance", "tax"),
        forbid=("nurse", "software"),
        notes="Scanned PDF with no text layer (offline: expected empty_cv).",
    ),
    Persona(
        key="SIM-16", name="Oki Contoh", lang="id", channel="telegram", fmt="photo_png",
        degree="S1 Teknik Lingkungan", major="Teknik Lingkungan", university="Institut Teknologi Contoh",
        grad_year=2025, gpa="3.39/4.00", city="Serang",
        skills=("AMDAL", "IPAL", "HSE", "K3", "ISO 14001"),
        experience=("Kerja Praktik HSE, PT Baja Sampel (Jul 2024 - Agu 2024): audit limbah B3",),
        certifications=("AK3 Umum (Kemnaker)",),
        expect_any=("hse", "environment", "k3", "safety"),
        forbid=("software", "tax", "nurse"),
        notes="PNG screenshot of a Canva CV (offline: expected empty_cv).",
    ),
    Persona(
        key="SIM-17", name="Budi Contoh", lang="id", channel="whatsapp", fmt="docx_table",
        degree="S1 Teknik Kimia", major="Teknik Kimia", university="Universitas Fiktif Indonesia",
        grad_year=2024, gpa="3.27/4.00", city="Cilegon",
        skills=("Aspen Plus", "HAZOP", "Water Treatment", "Microsoft Excel"),
        experience=("Kerja Praktik Proses, PT Petrokimia Contoh (Jul 2023 - Agu 2023): evaluasi efisiensi heat exchanger",),
        expect_any=("process", "proses", "production", "engineer"),
        forbid=("software", "nurse", "perawat", "legal"),
        notes="Same name as SIM-04, different channel and major.",
    ),
    Persona(
        key="SIM-18", name="Putri Fiktif", lang="en", channel="telegram", fmt="txt",
        degree="Bachelor of Arts in English Literature", major="English Literature",
        university="Universitas Contoh Nusantara", grad_year=2025, gpa=None, city="Depok",
        skills=("Copywriting", "Translation", "Content Writing", "Microsoft Office"),
        experience=("Freelance translator (2023 - 2025): translated 40 articles EN-ID",),
        expect_any=("content", "writer", "copywriter", "translator", "management trainee", "admin", "marketing"),
        forbid=("nurse", "process engineer", "software"),
        notes="Generalist with no GPA, to check the 'semua jurusan' / MT path.",
    ),
)

# Mixed-batch edge cases: uploads that must be rejected with a clear message.
@dataclass(frozen=True)
class BadUpload:
    key: str
    name: str
    channel: Channel
    filename: str
    kind: Literal["encrypted_pdf", "oversized_pdf", "legacy_doc", "not_a_pdf", "blank_pdf"]
    expect_error: str  # CVValidationError code / i18n key suffix


BAD_UPLOADS: tuple[BadUpload, ...] = (
    BadUpload("BAD-01", "Qori Contoh", "telegram", "cv_terkunci.pdf", "encrypted_pdf", "encrypted_pdf"),
    BadUpload("BAD-02", "Rudi Fiktif", "telegram", "cv_besar.pdf", "oversized_pdf", "too_large"),
    BadUpload("BAD-03", "Sinta Sampel", "whatsapp", "cv_lama.doc", "legacy_doc", "unsupported_type"),
    BadUpload("BAD-04", "Tono Contoh", "whatsapp", "cv.pdf", "not_a_pdf", "invalid_magic"),
    BadUpload("BAD-05", "Umi Fiktif", "telegram", "cv_kosong.pdf", "blank_pdf", "empty_cv"),
)
