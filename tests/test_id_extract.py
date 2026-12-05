"""Unit tests for Indonesian salary & deadline extraction (app/ai/id_extract.py)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.ai.classifier import enrich_and_classify_job, heuristic_classify_job
from app.ai.client import AIClient
from app.ai.id_extract import (
    WIB,
    extract_deadline,
    extract_salary_text,
    fill_salary_and_deadline,
)
from app.config import Settings
from app.models import Job

NOW = datetime(2026, 12, 5, 3, 0, tzinfo=timezone.utc)


def _eod_wib(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, 23, 59, 59, tzinfo=WIB).astimezone(timezone.utc)


def _job(desc: str, **kw) -> Job:
    return Job(
        external_id="x1",
        source="jsearch:id",
        title=kw.pop("title", "Junior Accounting Staff"),
        company="PT Contoh",
        location="Jakarta Selatan",
        apply_url="https://example.com/apply",
        description_text=desc,
        **kw,
    )


# ----------------------------------------------------------------------------- salary


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Gaji: Rp 6.000.000 - Rp 9.000.000 per bulan", "Rp 6.000.000 – Rp 9.000.000/month"),
        ("Salary Rp6.000.000,- s/d Rp9.000.000,-", "Rp 6.000.000 – Rp 9.000.000/month"),
        ("Range: IDR 6,000,000 – 9,000,000", "Rp 6.000.000 – Rp 9.000.000/month"),
        ("Benefit: IDR 8jt + BPJS", "Rp 8.000.000/month"),
        ("Penawaran gaji 6-8 juta/bulan", "Rp 6.000.000 – Rp 8.000.000/month"),
        ("Rp 6 - 8 juta", "Rp 6.000.000 – Rp 8.000.000/month"),
        ("Gaji 5,5 jt - 7jt", "Rp 5.500.000 – Rp 7.000.000/month"),
        ("Take home pay 7.5 juta", "Rp 7.500.000/month"),
        ("Rp 6.500k nett", "Rp 6.500.000/month"),
        ("Gaji: 4.500.000 - 5.000.000", "Rp 4.500.000 – Rp 5.000.000/month"),
        ("Rp 6.000.000,00", "Rp 6.000.000/month"),
        ("IDR 8 million monthly", "Rp 8.000.000/month"),
        ("8.000.000 - 10.000.000 IDR", "Rp 8.000.000 – Rp 10.000.000/month"),
        ("Rp 9.000.000 - Rp 6.000.000", "Rp 6.000.000 – Rp 9.000.000/month"),
        ("Paket Rp 120.000.000 per tahun", "Rp 120.000.000/year"),
        ("Gaji 100 - 150 juta / tahun", "Rp 100.000.000 – Rp 150.000.000/year"),
    ],
)
def test_extract_salary_text_formats(text, expected):
    assert extract_salary_text(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Gaji kompetitif, negotiable",
        "Pengalaman 1-2 tahun di bidang akuntansi",
        "Uang makan Rp 50.000 per hari",  # below monthly floor
        "Hubungi 0812-3456-7890 untuk info",
        "Lulusan S1 IPK minimal 3.00, usia max 25 tahun",
        "Minimum 2 years experience with Python 3.12",
        "Kantor di Jl. Sudirman No. 12, Jakarta 12190",
    ],
)
def test_extract_salary_text_ignores_non_salary_numbers(text):
    assert extract_salary_text(text) == ""


def test_extract_salary_picks_first_plausible_amount():
    text = "Tunjangan transport Rp 25.000/hari. Gaji pokok Rp 7.000.000 - Rp 8.500.000."
    assert extract_salary_text(text) == "Rp 7.000.000 – Rp 8.500.000/month"


# ----------------------------------------------------------------------------- deadline


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Batas lamaran: 20 Desember 2026", _eod_wib(2026, 12, 20)),
        ("Lowongan ditutup 20 Des 2026.", _eod_wib(2026, 12, 20)),
        ("Batas akhir pendaftaran tanggal 15 Januari 2027", _eod_wib(2027, 1, 15)),
        ("Ditutup pada hari Jumat, 18 Desember 2026", _eod_wib(2026, 12, 18)),
        ("Kirim CV paling lambat 31/12/2026", _eod_wib(2026, 12, 31)),
        ("Batas pengiriman lamaran 10-01-2027", _eod_wib(2027, 1, 10)),
        ("Apply before 31 December 2026", _eod_wib(2026, 12, 31)),
        ("Applications close on December 22, 2026", _eod_wib(2026, 12, 22)),
        ("Deadline: 2026-12-28", _eod_wib(2026, 12, 28)),
        ("Closing date: 20th Dec 2026", _eod_wib(2026, 12, 20)),
        ("Lowongan berlaku hingga 9 Agustus 2027", _eod_wib(2027, 8, 9)),
        ("Pendaftaran ditutup 5 Nopember 2027", _eod_wib(2027, 11, 5)),
    ],
)
def test_extract_deadline_formats(text, expected):
    assert extract_deadline(text, now=NOW) == expected


def test_extract_deadline_without_year_rolls_forward():
    # Seen on 5 Dec 2026: "20 Desember" is this year, "5 Januari" must be next year.
    assert extract_deadline("Batas lamaran 20 Desember", now=NOW) == _eod_wib(2026, 12, 20)
    assert extract_deadline("Ditutup 5 Januari", now=NOW) == _eod_wib(2027, 1, 5)


def test_extract_deadline_is_end_of_day_jakarta():
    deadline = extract_deadline("Batas lamaran: 20 Desember 2026", now=NOW)
    assert deadline is not None and deadline.tzinfo is not None
    assert deadline.astimezone(WIB).hour == 23
    assert deadline == datetime(2026, 12, 20, 16, 59, 59, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Diposting 20 Desember 2026",  # posted date, no deadline trigger
        "Mulai kerja 1 Januari 2027",
        "Batas lamaran: 31 Februari 2027",  # invalid calendar date
        "Deadline: 20 Desember 2031",  # absurdly far in the future
        "Rolling applications, no deadline.",
    ],
)
def test_extract_deadline_rejects_non_deadlines(text):
    assert extract_deadline(text, now=NOW) is None


# ----------------------------------------------------------------------------- wiring


def test_fill_salary_and_deadline_populates_missing_fields():
    job = _job("Gaji Rp 6.000.000 - Rp 9.000.000. Batas lamaran 20 Desember 2026.")
    fill_salary_and_deadline(job, now=NOW)
    assert job.salary_text == "Rp 6.000.000 – Rp 9.000.000/month"
    assert job.deadline_at == _eod_wib(2026, 12, 20)


def test_fill_salary_and_deadline_never_overwrites_structured_values():
    existing = datetime(2027, 1, 2, tzinfo=timezone.utc)
    job = _job(
        "Gaji Rp 6.000.000. Batas lamaran 20 Desember 2026.",
        salary_text="Rp 7.000.000/month",
        deadline_at=existing,
    )
    fill_salary_and_deadline(job, now=NOW)
    assert job.salary_text == "Rp 7.000.000/month"
    assert job.deadline_at == existing


def test_heuristic_classifier_surfaces_salary_from_description():
    cls = heuristic_classify_job(_job("Fresh graduate welcome. Gaji 6-8 juta."))
    assert cls.is_fresh_grad
    assert cls.salary_text == "Rp 6.000.000 – Rp 8.000.000/month"


def test_enrich_and_classify_job_fills_salary_and_deadline():
    job = _job(
        "Fresh graduate S1 Akuntansi. Gaji IDR 8jt. Lamaran ditutup 28 Desember 2026."
    )
    enriched = enrich_and_classify_job(job, AIClient(Settings(gemini_api_key="")), use_llm=False)
    assert enriched.salary_text == "Rp 8.000.000/month"
    assert enriched.deadline_at is not None
    assert enriched.deadline_at.astimezone(WIB).date().isoformat() == "2026-12-28"
