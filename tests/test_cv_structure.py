"""Golden tests: rebuilding a real (anonymised) CV's sections from stored text, and keeping the
tailored CV truthful (no invented bullets or job-ad keywords). No AI calls."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

import pymupdf
import pytest

from app.ai.cv_docx import build_cv_content, build_tailored_cv_docx, extract_contact_parts
from app.ai.cv_pdf import build_tailored_cv_pdf, fit_cv_content, measure_fill
from app.ai.cv_structure import (
    check_rewrite,
    detect_language,
    heading_key,
    keyword_in_cv,
    parse_cv_sections,
)
from app.models import Job, StructuredCV, TailoringResult, User, UserCV

NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)
RAW = (Path(__file__).parent / "fixtures" / "cv_chemeng_structured.txt").read_text(encoding="utf-8")

# A Bosch-style Quality Management Officer ad (paraphrased) and the tailoring output that
# produced the invented bullets in the CV that wasn't send-ready.
BOSCH_JD = (
    "We are looking for a Quality Management Officer for our plant. Responsibilities: maintain gauge control and "
    "calibration systems, measurement system analysis (MSA), internal product release and quality audits according "
    "to IATF 16949, statistical process control (SPC), root cause analysis with 8D, 5-Why and fishbone, support "
    "customer complaints and continuous improvement. Requirements: Bachelor degree in engineering, fresh graduates "
    "welcome, good English, SAP is a plus."
)
BOSCH_JOB = Job(
    external_id="bosch-qmo", source="smartrecruiters:bosch", title="Quality Management Officer", company="Bosch",
    location="Jakarta, Indonesia", apply_url="https://example.com/bosch", description_text=BOSCH_JD,
    skills_required=["SPC", "Root cause analysis", "IATF 16949"],
)
INVENTED = [
    "Maintained gauge control systems and calibration schedules for plant equipment, ensuring compliance with "
    "manufacturing standards and accurate measurement results.",
    "Executed internal product release and quality audits for 7 production lines across a 120-hour operational "
    "window, matching 22 of 22 manual checks without error.",
    "Analysed root causes using 5-Why and fishbone methods on manufacturing lines, identifying 30 percent time loss "
    "and reducing operational waste.",
]
BOSCH_TAILORING = TailoringResult(
    ats_keywords=["IATF 16949", "Measurement System Analysis", "SPC", "Root cause analysis", "Gauge control"],
    bullet_rewrites=INVENTED,
)


def _cv() -> UserCV:
    return UserCV(
        id=1, user_id=1, filename="cv.pdf", raw_text=RAW, embedding=[], updated_at=NOW,
        structured=StructuredCV(
            full_name="Raka Pratama Wibisono", degree="B.Eng. Chemical Engineering", university="Universitas Indonesia",
            graduation_year=2026, gpa="3.51/4.00", skills=["Root cause analysis", "SPC", "SAP"],
            projects_and_experience=["Junior Associate at SPX Express (Shopee) managing last-mile value chain projects"],
        ),
    )


def _user(lang: str = "id") -> User:
    # Bot language Indonesian on purpose: the CV must still come out in one language (the CV's).
    return User(id=1, channel_user_id="1", name="Raka", language=lang, created_at=NOW)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("ﬀ", "ff").replace("ﬁ", "fi")).strip()


# ── parsing ──────────────────────────────────────────────────────────────


def test_parse_rebuilds_every_section_of_a_real_cv() -> None:
    p = parse_cv_sections(RAW)
    assert p.is_structured
    assert p.order == ["summary", "education", "experience", "leadership", "skills", "certifications", "achievements"]
    assert "camera-based gas meter reader" in p.summary  # hyphen split across lines rejoined

    exp = p.sections["experience"]
    assert [e.heading for e in exp] == [
        "SPX Express (Shopee) — Jakarta",
        "The Magnum Ice Cream Company — Cikarang",
        "Procter & Gamble Operations Indonesia — Karawang",
        "Kilang Pertamina Internasional — Refinery Unit VI Balongan",
    ]
    assert [e.date for e in exp] == ["Dec 2026 – Present", "Aug 2026 – Nov 2026", "Jan 2026 – May 2026", "Jun 2025 – Aug 2025"]
    assert [len(e.bullets) for e in exp] == [1, 4, 3, 2]
    assert exp[1].sub == ["Supply Chain Intern, Asset Reliability Engineering"]
    assert "generators: 120 hours measured, 22/22 manual checks matched." in exp[1].bullets[0]  # wrapped line joined

    edu = p.sections["education"][0]
    assert edu.date == "Aug 2022 – Nov 2026" and edu.sub == ["GPA 3.51 / 4.00"]
    assert edu.bullets[0].startswith("Thesis:") and edu.bullets[0].endswith("LCOA USD 300–309/t.")

    lead = p.sections["leadership"]
    assert [e.date for e in lead] == ["Jan 2024 – Jan 2025", "2024 – 2026", "Mar 2023 – Dec 2023"]
    assert lead[1].heading.startswith("Teaching Assistant")

    groups = dict(p.skill_groups)
    assert groups["Data & digital"].endswith("SAP, SharePoint")  # wrapped skills line merged
    assert p.languages == ["Indonesian (native)", "English (C2, EF SET 83/100)"]
    assert len(p.certifications) == 3 and len(p.achievements) == 6


@pytest.mark.parametrize(
    "line,key",
    [
        ("EXPERIENCE", "experience"),
        ("Work Experience", "experience"),
        ("PENGALAMAN KERJA", "experience"),
        ("Pengalaman Organisasi", "leadership"),
        ("LEADERSHIP & TEACHING", "leadership"),
        ("Skills:", "skills"),
        ("PRESTASI", "achievements"),
        ("Teaching Assistant — Organic Chemistry, ChE UI", None),
        ("Supply Chain Intern, Asset Reliability Engineering", None),
        ("2024 – 2026", None),
    ],
)
def test_heading_detection(line: str, key) -> None:
    assert heading_key(line) == key


def test_indonesian_cv_is_parsed_and_gets_indonesian_headings() -> None:
    raw = (
        "Siti Rahma\nsiti@example.com | 0812 1111 2222 | Bandung\nRINGKASAN\n"
        "Lulusan S1 Akuntansi yang berpengalaman dalam rekonsiliasi bank dan pelaporan pajak untuk perusahaan "
        "manufaktur, dengan kemampuan analisis data yang kuat dan teliti dalam menyusun laporan keuangan bulanan.\n"
        "PENDIDIKAN\nUniversitas Padjadjaran — S1 Akuntansi\nAgu 2021 – Jul 2025\nIPK 3,62 / 4,00\n"
        "PENGALAMAN KERJA\nPT Kalbe Farma Tbk — Jakarta\nJan 2025 – Mar 2025\nMagang Finance\n"
        "• Merekonsiliasi 450 transaksi bank per bulan dan menemukan 9 selisih pencatatan.\n"
        "• Menyusun rekap PPN masukan untuk 3 cabang.\n"
        "ORGANISASI\nBendahara — Himpunan Mahasiswa Akuntansi\n2023 – 2024\n"
        "• Mengelola anggaran kegiatan sebesar Rp 120 juta untuk 14 acara.\n"
    )
    cv = UserCV(id=2, user_id=1, raw_text=raw, structured=StructuredCV(full_name="Siti Rahma"), embedding=[], updated_at=NOW)
    job = Job(external_id="j", source="x", title="Staff Akuntansi", company="PT Indofood", location="Jakarta",
              apply_url="https://x", description_text="Dibutuhkan staff akuntansi untuk rekonsiliasi bank dan pajak.")
    c = build_cv_content(_user("en"), cv, job, TailoringResult())
    assert c.source == "structured" and c.lang == "id"
    assert c.labels["experience"] == "PENGALAMAN KERJA"
    assert c.experience[0].date == "Jan 2025 – Mar 2025" and c.experience[0].sub == "Magang Finance"
    assert c.education[0].sub == "IPK 3,62 / 4,00"
    assert c.leadership[0].bullets == ["Mengelola anggaran kegiatan sebesar Rp 120 juta untuk 14 acara."]


# ── truthfulness ─────────────────────────────────────────────────────────


def test_invented_bullets_and_keywords_never_reach_the_cv() -> None:
    c = build_cv_content(_user(), _cv(), BOSCH_JOB, BOSCH_TAILORING)
    assert c.source == "structured" and c.lang == "en"
    assert c.rejected_rewrites == INVENTED
    assert set(c.unbacked_keywords) == {"IATF 16949", "Measurement System Analysis", "Gauge control"}

    _, pdf = build_tailored_cv_pdf(_user(), _cv(), BOSCH_JOB, BOSCH_TAILORING)
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    text = _norm("\n".join(p.get_text() for p in doc))
    pages = doc.page_count
    doc.close()
    assert pages == 1
    for fake in ("gauge control", "IATF", "Measurement System Analysis", "22 of 22", "operational waste",
                 "product release"):
        assert fake.lower() not in text.lower()


def test_every_printed_bullet_is_the_candidates_own_words() -> None:
    c = fit_cv_content(build_cv_content(_user(), _cv(), BOSCH_JOB, BOSCH_TAILORING))
    source = _norm(RAW).replace("- ", "-")
    for block in [*c.education, *c.experience, *c.leadership, *c.projects]:
        for bullet in block.bullets:
            assert _norm(bullet).rstrip(".")[:60] in source, bullet


def test_tailored_cv_keeps_dates_roles_and_fills_the_page() -> None:
    c = fit_cv_content(build_cv_content(_user(), _cv(), BOSCH_JOB, BOSCH_TAILORING))
    assert all(b.date for b in c.experience) and len(c.experience) == 4
    assert all(b.sub for b in c.experience)  # role line under each company
    assert all(len(b.bullets) >= 1 for b in c.experience)
    assert 0.85 <= measure_fill(c) <= 1.0
    # Quality-relevant bullets rank first for this job.
    pg = next(b for b in c.experience if b.heading.startswith("Procter"))
    assert "fishbone and 5-Why" in pg.bullets[0]
    assert c.contact[1] == "+62 812 0000 1234"
    assert c.profile.startswith("Chemical engineering graduate")  # the CV's own summary


def test_docx_uses_the_same_fitted_content() -> None:
    import io

    from docx import Document

    _, data = build_tailored_cv_docx(_user(), _cv(), BOSCH_JOB, BOSCH_TAILORING)
    text = "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
    assert "Kilang Pertamina Internasional — Refinery Unit VI Balongan\tJun 2025 – Aug 2025" in text
    assert "Product Supply, Process Engineer Intern, Hair Care" in text
    assert "IATF" not in text and "gauge control" not in text.lower()


@pytest.mark.parametrize(
    "rewrite,ok,reason",
    [
        ("Timed operations on 7 production lines and traced a 30% time loss with fishbone and 5-Why analysis.", True, ""),
        ("Timed operations on 9 production lines, found 30% time loss and traced causes with fishbone and 5-Why.",
         False, "new_number"),
        ("Timed operations on 7 production lines, found 30% time loss and traced customer complaints with fishbone and 5-Why.",
         False, "job_ad_term_not_in_cv"),
        (INVENTED[0], False, "no_matching_bullet"),
    ],
)
def test_check_rewrite(rewrite: str, ok: bool, reason: str) -> None:
    sources = [b for e in parse_cv_sections(RAW).sections["experience"] for b in e.bullets]
    chk = check_rewrite(rewrite, sources, RAW, BOSCH_JD)
    assert chk.ok is ok
    if reason:
        assert chk.reason == reason


@pytest.mark.parametrize(
    "keyword,backed",
    [("SPC", True), ("Root cause analysis", True), ("Aspen HYSYS", True), ("5-Why", True),
     ("IATF 16949", False), ("Measurement System Analysis", False), ("Gauge control", False)],
)
def test_keyword_in_cv(keyword: str, backed: bool) -> None:
    assert keyword_in_cv(keyword, RAW) is backed


def test_detect_language() -> None:
    assert detect_language(RAW) == "en"
    assert detect_language("short") is None
    assert detect_language(
        "Saya adalah lulusan teknik kimia yang memiliki pengalaman magang di bidang produksi dan mampu "
        "melakukan analisis data untuk perbaikan proses dengan hasil yang terukur serta bekerja dalam tim "
        "lintas fungsi di pabrik dari tahun ke tahun untuk kerja yang baik dan dapat diandalkan sebagai staf"
    ) == "id"


@pytest.mark.parametrize(
    "raw,phone",
    [("a | +62 821 5838 7077 | b", "+62 821 5838 7077"), ("x 0812-3456-7890 y", "0812-3456-7890"),
     ("+6281234567890", "+6281234567890"), ("62 812 3456 7890", "62 812 3456 7890")],
)
def test_phone_formats(raw: str, phone: str) -> None:
    assert phone in extract_contact_parts(raw)
