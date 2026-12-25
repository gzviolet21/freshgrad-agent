"""Required years-of-experience parsing for English and Bahasa Indonesia job descriptions.

Regression guard for the bug where "pengalaman minimal 3 tahun" slipped through the
shared experience check and 3+ YOE roles were surfaced to fresh graduates.
"""

import pytest

from app.ai.classifier import heuristic_classify_job, required_yoe_from_text
from app.models import Job


def _job(desc: str, title: str = "Finance Staff", hint: bool = False) -> Job:
    return Job(
        external_id="yoe1",
        source="kalibrr:id",
        title=title,
        company="TestCo",
        location="South Jakarta, DKI Jakarta",
        country="Indonesia",
        apply_url="https://example.com/apply",
        description_text=desc,
        fresh_grad_hint=hint,
    )


INDONESIAN_3PLUS = [
    ("Pengalaman minimal 3 tahun di bidang akuntansi.", 3),
    ("pengalaman minimal 3 tahun", 3),
    ("Memiliki pengalaman kerja minimal 3 tahun sebagai staff finance.", 3),
    ("Minimal pengalaman 3 tahun di perbankan.", 3),
    ("Minimal 3 tahun pengalaman di bidang yang sama.", 3),
    ("Min. 3 thn pengalaman sebagai admin.", 3),
    ("Berpengalaman minimal 4 tahun.", 4),
    ("Pengalaman min 3 thn.", 3),
    ("Pengalaman di bidang yang sama minimal 3 tahun.", 3),
    ("Pengalaman kerja 3-5 tahun.", 3),
    ("Pengalaman lebih dari 3 tahun.", 3),
    ("3+ tahun pengalaman di FMCG.", 3),
    ("Memiliki 5 tahun pengalaman kerja.", 5),
    ("Pengalaman: 3 tahun", 3),
    ("Minimal 3 tahun di posisi yang sama.", 3),
    ("Pengalaman minimal tiga tahun.", 3),
    ("Sekurang-kurangnya 3 tahun pengalaman.", 3),
    ("Pengalaman kerja minimal 3 tahun atau lebih.", 3),
]

ENGLISH_3PLUS = [
    ("3+ years of experience in backend development.", 3),
    ("Minimum 3 years experience with Python.", 3),
    ("Minimum of 3 years of relevant work experience.", 3),
    ("At least 5 years of professional experience.", 5),
    ("3-5 years experience in a similar role.", 3),
    ("3 to 5 years of hands-on experience.", 3),
    ("Experience: 3+ years", 3),
    ("Experience of at least 4 years in sales.", 4),
    ("3 years' experience in audit.", 3),
    ("3+ yrs relevant experience.", 3),
    ("More than 3 years of experience.", 3),
    ("Three years of experience required.", 3),
    ("3 or more years of experience.", 3),
    ("3+ years in a similar role.", 3),
    ("Must have at least 5 years of experience building enterprise Java systems.", 5),
]

FRESH_GRAD_OK = [
    ("1–3 years of sales, marketing, and client support experience.", 1),
    ("Pengalaman 0-1 tahun, fresh graduate dipersilakan.", 0),
    ("Minimal pengalaman 1 tahun.", 1),
    ("Pengalaman minimal 2 tahun di bidang terkait.", 2),
    ("Open to fresh graduates with 0-1 years of experience.", 0),
    ("1-2 years experience preferred.", 1),
    ("Minimum 2 years experience with Python 3.12", 2),
    ("Pengalaman minimal satu tahun.", 1),
]

NO_REQUIREMENT = [
    "Open to fresh graduates. Python 3.12, Django 4 and PostgreSQL 15.",
    "Kontrak 2 tahun, dapat diperpanjang.",
    "Perusahaan berdiri sejak 10 tahun lalu.",
    "Garansi 3 tahun untuk semua produk.",
    "Lulusan S1 tahun 2024 atau 2025.",
    "",
]


@pytest.mark.parametrize("text,expected", INDONESIAN_3PLUS + ENGLISH_3PLUS + FRESH_GRAD_OK)
def test_required_yoe_parsed(text, expected):
    assert required_yoe_from_text(text) == expected


@pytest.mark.parametrize("text", NO_REQUIREMENT)
def test_no_yoe_requirement_found(text):
    assert required_yoe_from_text(text) is None


@pytest.mark.parametrize("text,_", INDONESIAN_3PLUS + ENGLISH_3PLUS)
def test_classifier_rejects_3plus_yoe(text, _):
    # fresh_grad_hint and an entry-level title must not rescue an explicit 3+ YOE requirement
    result = heuristic_classify_job(_job(text, hint=True))
    assert result.is_fresh_grad is False
    assert result.min_yoe >= 3


@pytest.mark.parametrize("text,expected", FRESH_GRAD_OK)
def test_classifier_keeps_0_to_2_yoe(text, expected):
    result = heuristic_classify_job(_job(text))
    assert result.is_fresh_grad is True
    assert result.min_yoe == expected
    assert result.max_yoe <= 2


def test_highest_requirement_wins():
    text = "1-2 years with Excel is a plus. Pengalaman minimal 3 tahun di bidang perpajakan."
    assert required_yoe_from_text(text) == 3
    assert heuristic_classify_job(_job(text)).is_fresh_grad is False


def test_karirhub_uses_shared_parser():
    from app.ingestion import karirhub

    assert karirhub.required_yoe_from_text is required_yoe_from_text


# Phrasings that slipped through before (a Chandra Asri supply chain post asking for
# 5 years reached fresh grads): curly apostrophes, bracketed numbers, "YoE" shorthand,
# no experience word at all, and long noun phrases before "experience".
MISSED_BEFORE = [
    ("3+ years of presales, sales engineering, or relevant experience.", 3),
    ("Minimum 5 years’ experience in supply chain.", 5),
    ("5+ years’ experience in procurement.", 5),
    ("Min. 5 (five) years experience in logistics.", 5),
    ("Minimum of five (5) years of experience.", 5),
    ("Minimal 5 (lima) tahun pengalaman di supply chain.", 5),
    ("At least 5 years in supply chain or procurement.", 5),
    ("Minimum 5 years working in a petrochemical plant.", 5),
    ("Minimum 5 years as Supply Chain Planner.", 5),
    ("5 YoE in demand planning.", 5),
    ("5yoe", 5),
    ("Experienced minimum 5 years in supply chain.", 5),
    ("Have 5 years exposure in warehouse operations.", 5),
    ("5 years of hands-on supply chain planning experience.", 5),
]

STILL_NO_REQUIREMENT = [
    "Minimum 3 years of service here, and no experience required.",
    "With over 30 years in the petrochemical industry, we lead the market.",
    "Berdiri lebih dari 30 tahun di Indonesia.",
    "Bersedia ikatan dinas minimal 3 tahun di perusahaan.",
    "Kontrak minimal 2 tahun di Cilegon.",
    "Willing to sign a bond for minimum 3 years in the company.",
    "Willing to be bonded for a minimum of 3 years within the group.",
]


@pytest.mark.parametrize("text,expected", MISSED_BEFORE)
def test_previously_missed_yoe_parsed(text, expected):
    assert required_yoe_from_text(text) == expected
    assert heuristic_classify_job(_job(text, title="Supply Chain Officer", hint=True)).is_fresh_grad is False


@pytest.mark.parametrize("text", STILL_NO_REQUIREMENT)
def test_company_history_and_bonds_are_not_requirements(text):
    assert required_yoe_from_text(text) is None
    assert heuristic_classify_job(_job(text, title="Management Trainee")).is_fresh_grad is True


@pytest.mark.parametrize("title", ["Supply Chain Superintendent", "Procurement Section Head", "Logistics Department Head"])
def test_plant_seniority_titles_rejected(title):
    assert heuristic_classify_job(_job("", title=title, hint=True)).is_fresh_grad is False
