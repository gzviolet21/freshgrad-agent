"""Two-tier JD applicability: hard rules (drop) + soft notes (penalise, shown to the judge)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.ai.client import AIClient
from app.ai.eligibility import (
    GPA_SOFT_PENALTY,
    MAJOR_MISMATCH_PENALTY,
    check_eligibility,
    extract_job_requirements,
    parse_cv_gpa,
    parse_min_gpa,
)
from app.ai.matcher import _JudgeOutput, _JudgeVerdict, rank_jobs_for_user
from app.config import Settings
from app.models import Job, StructuredCV, User, UserCV

NOW = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)


def _job(title: str = "Staff", desc: str = "", jid: int = 1, **kw) -> Job:
    return Job(
        id=jid,
        external_id=f"e-{jid}",
        source="test",
        title=title,
        company=kw.pop("company", "PT Contoh"),
        location="Jakarta Selatan",
        country="Indonesia",
        min_yoe=0,
        max_yoe=1,
        visa_sponsored=False,
        apply_url=f"https://example.com/{jid}",
        description_text=desc,
        **kw,
    )


def _cv(
    major: str = "",
    degree: str = "",
    gpa: str | None = None,
    languages: list[str] | None = None,
    raw_text: str = "",
    **kw,
) -> UserCV:
    return UserCV(
        id=1,
        user_id=1,
        raw_text=raw_text,
        structured=StructuredCV(major=major, degree=degree, gpa=gpa, languages=languages or [], **kw),
        updated_at=NOW,
    )


CHEM_ENG = dict(major="Teknik Kimia", degree="S1 Teknik Kimia")


# ── (a) Niche languages ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "title,desc,lang",
    [
        ("Admin Staff (Mandarin Speaker)", "Handle documents.", "Mandarin"),
        ("中文 Customer Service", "Serve customers.", "Mandarin"),
        ("Japanese Interpreter", "", "Japanese"),
        ("Staff", "Requirements:\n- Fluent in English and Mandarin", "Mandarin"),
        ("Staff", "Kualifikasi:\n- Mampu berbahasa Mandarin lisan dan tulisan", "Mandarin"),
        ("Staff", "- Menguasai Bahasa Jepang minimal N3", "Japanese"),
        ("Staff", "- JLPT N2 is required", "Japanese"),
        ("Staff", "- Must speak Korean (TOPIK 4)", "Korean"),
        ("Staff", "- Wajib menguasai Bahasa Arab", "Arabic"),
        ("Staff", "- Fluent German is mandatory", "German"),
        ("Staff", "- Fasih berbahasa Perancis", "French"),
        ("Staff", "- Native Dutch speaker", "Dutch"),
        ("Staff", "- Able to speak Vietnamese", "Vietnamese"),
        ("Staff", "- Proficient in Thai", "Thai"),
        ("Staff", "- Must be fluent in: English, Mandarin", "Mandarin"),
    ],
)
def test_required_language_detected_and_rejects_without_it(title, desc, lang) -> None:
    job = _job(title, desc)
    assert lang in extract_job_requirements(job).required_languages
    res = check_eligibility(_cv(**CHEM_ENG, languages=["English", "Bahasa Indonesia"]), job)
    assert not res.passed and lang in res.hard_reason


@pytest.mark.parametrize(
    "desc",
    [
        "- Mandarin is a plus",
        "- Fluent in English; Mandarin preferred",
        "- Bahasa Mandarin menjadi nilai tambah",
        "- Kemampuan Bahasa Jepang diutamakan",
        "- Japanese language skills will be an advantage",
        "- English (required), Mandarin (preferred)",
        "- Korean is nice to have",
        "We are a Chinese company expanding in Jakarta. Candidate must be fluent in English.",
        "Serve our Japanese clients professionally, must be detail oriented.",
        "Mandarin",  # bare mention, no requirement cue
    ],
)
def test_preferred_or_incidental_language_never_rejects(desc) -> None:
    job = _job("Business Analyst", desc)
    assert extract_job_requirements(job).required_languages == []
    assert check_eligibility(_cv(**CHEM_ENG), job).passed


@pytest.mark.parametrize(
    "desc", ["- Fluent in English is a must", "- Wajib menguasai Bahasa Inggris dan Bahasa Indonesia"]
)
def test_english_and_indonesian_are_never_rejected(desc) -> None:
    job = _job("Staff", desc)
    assert extract_job_requirements(job).required_languages == []
    assert check_eligibility(_cv(), job).passed


def test_language_found_in_structured_languages_or_raw_text() -> None:
    job = _job("Staff", "- Fluent Mandarin required")
    assert check_eligibility(_cv(languages=["English", "Mandarin"]), job).passed
    assert check_eligibility(_cv(raw_text="Bahasa: Indonesia, Inggris, Mandarin (HSK 4)"), job).passed
    assert check_eligibility(_cv(raw_text="Skills: 中文 conversational"), job).passed
    jp = _job("Staff", "- JLPT N3 minimum")
    assert check_eligibility(_cv(raw_text="Certificates: JLPT N3 (2025)"), jp).passed


def test_kana_title_is_japanese_not_mandarin() -> None:
    reqs = extract_job_requirements(_job("日本語 スタッフ", ""))
    assert reqs.required_languages == ["Japanese"]


# ── (b) Major families ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "desc",
    [
        "Fresh graduate S1 all majors, IPK min 3.00.",
        "Terbuka untuk lulusan S1 semua jurusan.",
        "Lulusan S1 segala jurusan dipersilakan melamar.",
        "Bachelor's degree in any discipline.",
    ],
)
def test_all_majors_always_passes(desc) -> None:
    job = _job("Legal Staff", desc + " Bachelor of Law also welcome.")
    reqs = extract_job_requirements(job)
    assert reqs.all_majors
    res = check_eligibility(_cv(**CHEM_ENG), job)
    assert res.passed and res.soft_penalty == 0


def test_no_major_requirement_or_unparsed_cv_major_passes() -> None:
    assert check_eligibility(_cv(**CHEM_ENG), _job("Data Analyst", "Analyze data with SQL and Python.")).passed
    law_job = _job("Legal Officer", "Kualifikasi: S1 Hukum, memahami kontrak.")
    res = check_eligibility(_cv(), law_job)
    assert res.passed and res.soft_penalty == 0


@pytest.mark.parametrize(
    "title,desc",
    [
        ("Legal Officer", "Kualifikasi: S1 Hukum, memahami kontrak."),
        ("Apoteker", "Lulusan S1 Farmasi dan Profesi Apoteker, memiliki STRA."),
        ("Site Engineer", "Fresh graduate Teknik Sipil. Supervise construction."),
        ("Junior Accountant", "Requirement: Bachelor's degree in Accounting."),
        ("Software Engineer", "Bachelor's degree in Computer Science or Informatics."),
    ],
)
def test_exclusive_major_mismatch_hard_rejects(title, desc) -> None:
    res = check_eligibility(_cv(major="Ilmu Komunikasi", degree="S1 Ilmu Komunikasi"), _job(title, desc))
    assert not res.passed and "major" in res.hard_reason


def test_same_family_passes_exclusive_requirement() -> None:
    job = _job("Junior Accountant", "Requirement: S1 Akuntansi, IPK min 3.00.")
    assert check_eligibility(_cv(major="Akuntansi", degree="S1 Akuntansi", gpa="3.71/4.00"), job).passed
    sw = _job("Software Engineer", "Bachelor's degree in Computer Science or Informatics.")
    assert check_eligibility(_cv(major="Sistem Informasi", degree="S1 Sistem Informasi"), sw).passed


@pytest.mark.parametrize(
    "desc",
    [
        "Bachelor's degree in Accounting, Finance or related field.",
        "S1 Akuntansi / Manajemen / Ekonomi.",
    ],
)
def test_accounting_with_related_or_business_is_not_exclusive(desc) -> None:
    res = check_eligibility(_cv(major="Ilmu Komunikasi", degree="S1 Ilmu Komunikasi"), _job("Finance Staff", desc))
    assert res.passed


@pytest.mark.parametrize(
    "title,desc",
    [
        ("Data Analyst", "Bachelor's degree in Computer Science, Statistics, or related field."),
        ("Data Analyst", "S1 Teknik Informatika / Teknik Industri / Statistika."),
        ("Data Engineer", "Degree in Computer Science, Engineering or STEM."),
        ("Management Trainee", "Lulusan S1 Teknik, Ekonomi, atau Manajemen."),
        ("Supply Chain Analyst", "Pendidikan S1 Manajemen Logistik / Teknik Industri."),
        ("PPIC Staff", "S1 Teknik Industri atau jurusan terkait."),
        ("Production Engineer", "Fresh graduate S1 Teknik Kimia / Teknik Industri."),
    ],
)
def test_engineering_major_passes_into_data_mt_supply_chain(title, desc) -> None:
    res = check_eligibility(_cv(**CHEM_ENG), _job(title, desc))
    assert res.passed and res.soft_penalty == 0 and res.soft_notes == []


def test_non_exclusive_mismatch_gets_mild_penalty_and_note() -> None:
    job = _job("Content Writer", "Lulusan S1 Ilmu Komunikasi / Jurnalistik.")
    res = check_eligibility(_cv(**CHEM_ENG), job)
    assert res.passed
    assert res.soft_penalty == pytest.approx(MAJOR_MISMATCH_PENALTY)
    assert any("Major" in n for n in res.soft_notes)


def test_project_management_or_management_trainee_is_not_a_major() -> None:
    job = _job("Management Trainee", "Fresh graduate S1 for our management trainee program. Project management.")
    assert extract_job_requirements(job).major_families == set()


def test_major_parsed_from_degree_when_major_empty() -> None:
    job = _job("Legal Officer", "Kualifikasi: S1 Hukum.")
    assert check_eligibility(_cv(degree="Sarjana Hukum, Universitas Indonesia"), job).passed
    assert not check_eligibility(_cv(degree="Bachelor of Computer Science"), job).passed


# ── (c) GPA / IPK ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "desc,expected",
    [
        ("IPK minimal 3.00", 3.00),
        ("min. GPA 3.25 from a reputable university", 3.25),
        ("IPK >= 3,20 (skala 4)", 3.20),
        ("Minimum GPA of 3.0", 3.0),
        ("Fresh graduate S1 all majors, IPK min 3.00. Leadership program.", 3.00),
        ("GPA 3.50 is a plus", None),
        ("IPK 3.5 diutamakan", None),
        ("No GPA requirement mentioned", None),
        ("", None),
    ],
)
def test_parse_min_gpa(desc, expected) -> None:
    assert parse_min_gpa(desc) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("3.65/4.00", 3.65),
        ("3,71", 3.71),
        ("3.5 / 4", 3.5),
        ("IPK 3.52", 3.52),
        ("4.0/5.0", 3.2),
        ("85/100", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_cv_gpa(raw, expected) -> None:
    assert parse_cv_gpa(raw) == expected


@pytest.mark.parametrize(
    "user_gpa,passed,penalty",
    [
        ("3.50", True, 0.0),
        ("3.00", True, 0.0),
        ("2.90", True, 0.0),  # within 0.10 tolerance
        ("2.89", True, GPA_SOFT_PENALTY),
        ("2.70", True, GPA_SOFT_PENALTY),  # gap exactly 0.30
        ("2.69", False, 0.0),
        ("2.40", False, 0.0),
    ],
)
def test_gpa_thresholds(user_gpa, passed, penalty) -> None:
    res = check_eligibility(_cv(gpa=user_gpa), _job("Staff", "Kualifikasi: IPK minimal 3.00"))
    assert res.passed is passed
    if passed:
        assert res.soft_penalty == pytest.approx(penalty)
        assert bool(res.soft_notes) is (penalty > 0)
    else:
        assert "GPA" in res.hard_reason


def test_gpa_missing_on_either_side_passes() -> None:
    assert check_eligibility(_cv(gpa=None), _job("Staff", "IPK minimal 3.50")).passed
    assert check_eligibility(_cv(gpa="2.10"), _job("Staff", "No GPA requirement")).passed


# ── (d) Education level ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "desc",
    ["Kualifikasi: Minimal S2 Teknik Kimia", "Master's degree required.", "Minimum Master's degree in Chemical Engineering"],
)
def test_masters_required_rejects_s1_and_d3(desc) -> None:
    job = _job("Research Analyst", desc)
    assert extract_job_requirements(job).requires_masters
    assert not check_eligibility(_cv(**CHEM_ENG), job).passed
    assert not check_eligibility(_cv(degree="D3 Akuntansi"), job).passed
    assert check_eligibility(_cv(degree="S2 Teknik Kimia", major="Teknik Kimia"), job).passed


@pytest.mark.parametrize(
    "desc", ["Minimal S1/S2", "Minimal S1, S2 diutamakan", "Master's degree preferred", "Minimal S1 Teknik"]
)
def test_masters_not_mandated(desc) -> None:
    job = _job("Analyst", desc)
    assert not extract_job_requirements(job).requires_masters
    assert check_eligibility(_cv(**CHEM_ENG), job).passed


def test_unknown_education_level_passes() -> None:
    assert check_eligibility(_cv(), _job("Analyst", "Master's degree required.")).passed


# ── Missing-data safety & combinations ───────────────────────────────────


def test_empty_job_and_cv_pass_cleanly() -> None:
    res = check_eligibility(_cv(), _job("", ""))
    assert res.passed and res.soft_penalty == 0 and res.soft_notes == [] and res.hard_reason == ""


def test_soft_penalties_stack() -> None:
    job = _job("Content Writer", "Lulusan S1 Ilmu Komunikasi. IPK minimal 3.00.")
    res = check_eligibility(_cv(**CHEM_ENG, gpa="2.80"), job)
    assert res.passed
    assert res.soft_penalty == pytest.approx(MAJOR_MISMATCH_PENALTY + GPA_SOFT_PENALTY)
    assert len(res.soft_notes) == 2


# ── Integration with rank_jobs_for_user ──────────────────────────────────


@pytest.fixture(scope="module")
def ai() -> AIClient:
    return AIClient(Settings(gemini_api_key=""))


_PROCESS_DESC = (
    "Process Engineer for our petrochemical plant. Aspen HYSYS, mass balance, P&ID, HAZOP. "
)


def _ranked_setup(ai: AIClient):
    user = User(id=1, channel_user_id="1", target_locations=["Jabodetabek"], created_at=NOW)
    text = "S1 Teknik Kimia. Skills: Aspen HYSYS, Mass & Energy Balance, P&ID, HAZOP"
    cv = UserCV(
        id=1,
        user_id=1,
        raw_text=text,
        structured=StructuredCV(
            major="Teknik Kimia",
            degree="S1 Teknik Kimia",
            gpa="2.85/4.00",
            skills=["Aspen HYSYS", "Mass & Energy Balance", "P&ID", "HAZOP"],
            inferred_roles=["Process Engineer"],
            languages=["English", "Bahasa Indonesia"],
        ),
        embedding=ai.embed(text),
        updated_at=NOW,
    )

    def mk(jid: int, title: str, extra: str) -> Job:
        desc = _PROCESS_DESC + extra
        return _job(title, desc, jid=jid, skills_required=["Aspen HYSYS", "P&ID", "HAZOP"],
                    embedding=ai.embed(f"{title}\n{desc}"))

    jobs = [
        mk(1, "Process Engineer", "Fresh graduate S1 Teknik Kimia."),
        mk(2, "Process Engineer (Mandarin Speaker)", "Fresh graduate S1 Teknik Kimia."),
        mk(3, "Junior Process Engineer", "IPK minimal 3.50."),  # gap 0.65 → hard
        mk(4, "Graduate Process Engineer", "IPK minimal 3.00."),  # gap 0.15 → soft
        mk(5, "Process Development Engineer", "Kualifikasi: Minimal S2 Teknik Kimia."),
    ]
    return user, cv, jobs


def test_rank_drops_hard_fails_and_penalises_soft(ai) -> None:
    user, cv, jobs = _ranked_setup(ai)
    ranked = rank_jobs_for_user(user, cv, jobs, ai, top_k=5, min_score=0.0)
    ids = [j.id for j, _, _ in ranked]
    assert set(ids) == {1, 4}
    scores = {j.id: s for j, s, _ in ranked}
    assert scores[1] > scores[4]


class _FakeJudgeAI:
    is_live = True

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate_json(self, prompt, schema_cls, **_kwargs):
        self.prompts.append(prompt)
        verdicts = []
        for line in prompt.splitlines():
            if line.startswith("[") and "]" in line:
                idx = int(line[1 : line.index("]")])
                verdicts.append(_JudgeVerdict(job_index=idx, score=90, is_good_fit=True,
                                              fit_reasons=["a", "b"]))
        return _JudgeOutput(verdicts=verdicts)


def test_judge_never_sees_hard_fails_and_gets_soft_notes(ai) -> None:
    user, cv, jobs = _ranked_setup(ai)
    fake = _FakeJudgeAI()
    ranked = rank_jobs_for_user(user, cv, jobs, fake, top_k=5)
    assert len(fake.prompts) == 1
    prompt = fake.prompts[0]
    assert "Mandarin Speaker" not in prompt
    assert "Junior Process Engineer" not in prompt
    assert "Process Development Engineer" not in prompt
    assert "Eligibility notes: GPA 2.85 is slightly below the minimum 3.00" in prompt
    assert prompt.count("Eligibility notes:") == 1
    assert {j.id for j, _, _ in ranked} == {1, 4}


# ── Regressions from real ingested JDs ───────────────────────────────────


def test_indonesian_topik_word_is_not_korean() -> None:
    job = _job("Reporter", "Mencari isu/topik menarik dan wajib menulis berita setiap hari")
    assert extract_job_requirements(job).required_languages == []
    assert "Korean" in extract_job_requirements(_job("Staff", "- TOPIK 4 wajib")).required_languages


def test_system_or_naval_architecture_is_not_civil() -> None:
    reqs = extract_job_requirements(
        _job("Data Scientist", "Bachelor's Degree in Mathematics/Statistics. Experience creating data architectures.")
    )
    assert "engineering_civil_arch" not in reqs.major_families
    naval = extract_job_requirements(
        _job("Subsea Engineer", "Bachelor's Degree (S1) in Ocean Engineering or Naval Architecture.")
    )
    assert naval.major_families == {"engineering_process"}


def test_single_line_scraped_jd_only_reads_majors_near_degree_cue() -> None:
    desc = (
        "Minimum S1 jurusan Teknik Informatika/ Ilmu Komputer/ Teknik Elektro menguasai SQL untuk troubleshooting "
        "dan pengolahan data yang kompleks setiap hari bersama tim operasional dan tim pengembangan aplikasi "
        "internal perusahaan Memahami arsitektur gedung kantor dan hukum perusahaan"
    )
    reqs = extract_job_requirements(_job("Database Admin", desc))
    assert reqs.major_families == {"cs_it_data", "engineering_electrical"}


def test_electrical_major_requirement_rejects_chemical_engineering() -> None:
    elec_job = _job("Junior Electrical Engineer", "Kualifikasi: S1 Teknik Elektro.")
    assert not check_eligibility(_cv(**CHEM_ENG), elec_job).passed
    assert check_eligibility(_cv(major="Teknik Elektro", degree="S1 Teknik Elektro"), elec_job).passed

    open_eng = _job("Graduate Engineer", "Kualifikasi: S1 Teknik (semua jurusan teknik).")
    assert check_eligibility(_cv(**CHEM_ENG), open_eng).passed
    assert check_eligibility(_cv(major="Teknik Elektro", degree="S1 Teknik Elektro"), open_eng).passed


def test_language_cue_far_away_in_giant_clause_does_not_count() -> None:
    filler = "menangani dokumen dan laporan harian tim " * 8
    job = _job("Admin", f"Wajib teliti {filler} melayani tamu dari Jepang, Korea, Mandarin")
    assert extract_job_requirements(job).required_languages == []
