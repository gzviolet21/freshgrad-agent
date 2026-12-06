"""Offline tests for expanded regions, industry/salary filters, work_mode, posted dates, and HR sub-specialties."""
from __future__ import annotations

from datetime import datetime, timezone

from app.ai.client import AIClient
from app.ai.id_extract import classify_industry, extract_work_mode, parse_salary_monthly_idr
from app.ai.matcher import rank_jobs_for_user
from app.channels.base import format_posted_date
from app.config import Settings
from app.models import Job, StructuredCV, User, UserCV


def _user(
    *,
    locs: list[str] | None = None,
    industries: list[str] | None = None,
    min_sal: int | None = None,
    salary_only: bool = False,
) -> User:
    return User(
        id=1,
        channel="web",
        channel_user_id="u1",
        target_locations=locs or ["Indonesia"],
        preferred_industries=industries or [],
        min_salary_idr=min_sal,
        salary_only=salary_only,
        language="id",
        created_at=datetime.now(timezone.utc),
    )


def test_work_mode_industry_salary_and_posted_date_helpers() -> None:
    assert extract_work_mode("Bekerja secara Hybrid di Jakarta") == "hybrid"
    assert extract_work_mode("Work From Anywhere / WFA", is_remote=False) == "remote"
    assert extract_work_mode("Penempatan kantor pusat", is_remote=True) == "remote"
    assert extract_work_mode("Penempatan pabrik Cikarang", is_remote=False) == "onsite"

    assert parse_salary_monthly_idr("Rp 6.000.000 – Rp 7.500.000/month") == (6_000_000, 7_500_000)
    assert parse_salary_monthly_idr("Rp 60.000.000/year") == (5_000_000, 5_000_000)
    assert parse_salary_monthly_idr("SGD 3,500/month") == (None, None)
    assert parse_salary_monthly_idr("") == (None, None)

    assert classify_industry("Management Trainee", "Bank Central Asia") == "Banking & Fintech"
    assert classify_industry("Process Engineer", "PT Unilever Indonesia") == "FMCG & Retail"
    assert classify_industry("Junior Backend Engineer", "GoTo Startup Tech") == "Tech & Startup"
    assert classify_industry("Ops Data Analyst", "Segari") == "FMCG & Retail"
    assert (
        classify_industry(
            "Tax Staff",
            "PT Aman Sejahtera",
            "",
            "Pendidikan minimal S1 Akuntansi dari Universitas terkemuka, aktif di social media.",
        )
        != "Media, Education & Hospitality"
    )

    dt = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
    assert "Diposting" in format_posted_date(dt, None, "id")
    assert "Posted" in format_posted_date(dt, None, "en")
    assert "Ditemukan" in format_posted_date(None, dt, "id")


def test_expanded_regions_industry_and_salary_filters() -> None:
    ai = AIClient(Settings(gemini_api_key="", telegram_bot_token=""))
    cv = UserCV(
        id=1,
        user_id=1,
        raw_text="S1 Teknik Industri, Data Analyst Excel SQL",
        structured=StructuredCV(
            degree="S1",
            major="Teknik Industri",
            skills=["SQL", "Excel", "Python"],
            inferred_roles=["Data Analyst"],
        ),
        embedding=ai.embed("Data Analyst SQL Excel Python"),
        updated_at=datetime.now(timezone.utc),
    )

    jobs = [
        Job(
            external_id="bdg-1",
            source="kalibrr:id",
            title="Junior Data Analyst",
            company="PT Fintech Bandung",
            location="Bandung, Jawa Barat",
            country="Indonesia",
            industry="Banking & Fintech",
            salary_text="Rp 7.000.000/month",
            apply_url="https://example.com/bdg",
            description_text="Data Analyst SQL Python fintech banking Bandung.",
            skills_required=["SQL", "Python"],
            embedding=ai.embed("Data Analyst SQL Python fintech Bandung"),
        ),
        Job(
            external_id="sby-1",
            source="kalibrr:id",
            title="Junior Data Analyst",
            company="PT Manufaktur Jawa Timur",
            location="Surabaya, Jawa Timur",
            country="Indonesia",
            industry="Manufacturing & Engineering",
            salary_text="Rp 4.500.000/month",
            apply_url="https://example.com/sby",
            description_text="Data Analyst SQL Excel pabrik Surabaya.",
            skills_required=["SQL", "Excel"],
            embedding=ai.embed("Data Analyst SQL Excel Surabaya"),
        ),
        Job(
            external_id="mdn-1",
            source="lokerid:id",
            title="Junior Data Analyst",
            company="PT Medan Logistik",
            location="Medan, Sumatera Utara",
            country="Indonesia",
            industry="Logistics & Supply Chain",
            salary_text="",
            apply_url="https://example.com/mdn",
            description_text="Data Analyst SQL logistik Medan.",
            skills_required=["SQL"],
            embedding=ai.embed("Data Analyst SQL Medan"),
        ),
    ]

    # Region filter: Bandung/Jabar returns only Bandung
    res_bdg = rank_jobs_for_user(_user(locs=["Bandung/Jabar"]), cv, jobs, ai, top_k=5)
    assert [j.external_id for j, _, _ in res_bdg] == ["bdg-1"]

    # Region filter: Surabaya/Jatim & Sumatera
    assert [j.external_id for j, _, _ in rank_jobs_for_user(_user(locs=["Surabaya/Jatim"]), cv, jobs, ai, top_k=5)] == ["sby-1"]
    assert [j.external_id for j, _, _ in rank_jobs_for_user(_user(locs=["Sumatera"]), cv, jobs, ai, top_k=5)] == ["mdn-1"]

    # Industry filter
    res_fin = rank_jobs_for_user(
        _user(locs=["Indonesia"], industries=["Banking & Fintech"]), cv, jobs, ai, top_k=5
    )
    assert [j.external_id for j, _, _ in res_fin] == ["bdg-1"]

    # Min salary filter (keeps Bandung >=6M AND undisclosed Medan when salary_only=False; drops undisclosed when salary_only=True)
    res_sal_open = rank_jobs_for_user(_user(locs=["Indonesia"], min_sal=6_000_000, salary_only=False), cv, jobs, ai, top_k=5)
    assert {j.external_id for j, _, _ in res_sal_open} == {"bdg-1", "mdn-1"}

    res_sal_strict = rank_jobs_for_user(_user(locs=["Indonesia"], min_sal=6_000_000, salary_only=True), cv, jobs, ai, top_k=5)
    assert [j.external_id for j, _, _ in res_sal_strict] == ["bdg-1"]


def test_different_hr_specialties_rank_distinct_jobs_first() -> None:
    ai = AIClient(Settings(gemini_api_key="", telegram_bot_token=""))

    ta_cv = UserCV(
        id=1,
        user_id=1,
        raw_text="S1 Psikologi. Talent Acquisition Intern: screening CV, behavioral interview, sourcing.",
        structured=StructuredCV(
            degree="S1",
            major="Psikologi",
            skills=["Recruitment", "Talent Acquisition", "Interviewing", "Psychological Assessment"],
            inferred_roles=["Talent Acquisition Specialist"],
        ),
        embedding=ai.embed("Talent Acquisition Recruitment Interviewing Sourcing"),
        updated_at=datetime.now(timezone.utc),
    )

    payroll_cv = UserCV(
        id=2,
        user_id=2,
        raw_text="S1 Manajemen SDM. Payroll & HRIS Intern: BPJS Ketenagakerjaan, PPh 21, attendance.",
        structured=StructuredCV(
            degree="S1",
            major="Manajemen SDM",
            skills=["Payroll", "HRIS", "Compensation & Benefits", "PPh 21", "BPJS"],
            inferred_roles=["Payroll & HRIS Specialist"],
        ),
        embedding=ai.embed("Payroll HRIS Compensation Benefits BPJS PPh 21"),
        updated_at=datetime.now(timezone.utc),
    )

    jobs = [
        Job(
            external_id="hr-ta-job",
            source="kalibrr:id",
            title="Talent Acquisition & Recruitment Officer",
            company="PT Rekrut Nusantara",
            location="Jakarta Selatan, Indonesia",
            country="Indonesia",
            apply_url="https://example.com/ta",
            description_text="Manage end-to-end sourcing, screening CV, interviewing candidates, and psychological assessment.",
            skills_required=["Recruitment", "Talent Acquisition", "Interviewing"],
            embedding=ai.embed("Talent Acquisition Recruitment Sourcing Interviewing"),
        ),
        Job(
            external_id="hr-pay-job",
            source="kalibrr:id",
            title="Payroll & HRIS Officer",
            company="PT Sistem Gaji",
            location="Jakarta Selatan, Indonesia",
            country="Indonesia",
            apply_url="https://example.com/pay",
            description_text="Process monthly payroll, PPh 21 tax, BPJS Ketenagakerjaan, and HRIS database administration.",
            skills_required=["Payroll", "HRIS", "Compensation & Benefits", "BPJS"],
            embedding=ai.embed("Payroll HRIS Compensation Benefits BPJS PPh 21"),
        ),
    ]

    user = _user(locs=["Jabodetabek"])
    top_ta = rank_jobs_for_user(user, ta_cv, jobs, ai, top_k=2)
    top_pay = rank_jobs_for_user(user, payroll_cv, jobs, ai, top_k=2)

    assert top_ta[0][0].external_id == "hr-ta-job"
    assert top_pay[0][0].external_id == "hr-pay-job"


def test_expanded_regional_coverage_and_verified_enterprise_boards() -> None:
    from app.ingestion.ats import DEFAULT_GREENHOUSE_BOARDS, DEFAULT_LEVER_BOARDS
    from app.ingestion.source_utils import is_indonesia_location
    from app.ingestion.workday import DEFAULT_WORKDAY_BOARDS

    for city in ("Makassar", "Balikpapan", "Pekanbaru", "Lombok", "Manado", "Cirebon"):
        assert is_indonesia_location(city), f"Expected Indonesia location match for {city}"

    wd_slugs = {b.slug for b in DEFAULT_WORKDAY_BOARDS}
    assert {"citi", "pwc", "novartis", "astrazeneca", "roche", "maersk"}.issubset(wd_slugs)

    gh_slugs = {slug for slug, _ in DEFAULT_GREENHOUSE_BOARDS}
    assert {"flip", "kargo", "xendit"}.issubset(gh_slugs)

    lv_slugs = {slug for slug, _ in DEFAULT_LEVER_BOARDS}
    assert {"ninjavan", "lalamove"}.issubset(lv_slugs)
