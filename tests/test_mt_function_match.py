"""MT / graduate programs tied to a function only match majors that track hires.

Vi's screenshot (2026-12-15): an S1 Psikologi CV with an HR/recruitment internship was shown
"Management Trainee (MT) Production" at PT Surya TOTO Indonesia as "75% Cocok". A production
MT hires engineering grads; a general MT (or one open to all majors) still matches anyone.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.ai.client import AIClient
from app.ai.eligibility import check_eligibility, mt_function_majors
from app.ai.matcher import _JudgeOutput, _JudgeVerdict, rank_jobs_for_user
from app.config import Settings
from app.models import Job, StructuredCV, User, UserCV

NOW = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)

MT_PRODUCTION = "Management Trainee (MT) Production"
TOTO_DESC = (
    "PT Surya TOTO Indonesia Tbk membuka lowongan Management Trainee (MT) Production. "
    "Kualifikasi: fresh graduate, bersedia ditempatkan di Tangerang, siap bekerja shift."
)


def _job(title: str, desc: str = TOTO_DESC, jid: int = 1, **kw) -> Job:
    return Job(
        id=jid,
        external_id=f"e-{jid}",
        source="test",
        title=title,
        company=kw.pop("company", "PT Surya TOTO Indonesia Tbk"),
        location="Tangerang",
        country="Indonesia",
        min_yoe=0,
        max_yoe=2,
        visa_sponsored=False,
        apply_url=f"https://example.com/{jid}",
        description_text=desc,
        **kw,
    )


def _cv(major: str, degree: str, roles: list[str] | None = None, skills: list[str] | None = None,
        ai: AIClient | None = None) -> UserCV:
    text = f"{degree}. Skills: {', '.join(skills or [])}"
    return UserCV(
        id=1,
        user_id=1,
        raw_text=text,
        structured=StructuredCV(major=major, degree=degree, inferred_roles=roles or [], skills=skills or []),
        embedding=ai.embed(text) if ai else [],
        updated_at=NOW,
    )


PSY = dict(major="Psikologi", degree="S1 Psikologi")
IND_ENG = dict(major="Teknik Industri", degree="S1 Teknik Industri")
ACC = dict(major="Akuntansi", degree="S1 Akuntansi")


@pytest.mark.parametrize(
    "title,expected",
    [
        (MT_PRODUCTION, "production/engineering"),
        ("Management Trainee - Engineering", "production/engineering"),
        ("MT Quality Control", "production/engineering"),
        ("IT Graduate Program", "IT"),
        ("Finance Management Trainee", "finance"),
        ("Management Trainee", None),
        ("Management Trainee (MT) HR", None),
        ("Officer Development Program (ODP)", None),
        ("Production Staff", None),  # not an MT: other rules handle it
    ],
)
def test_mt_function_detection(title, expected) -> None:
    track = mt_function_majors(title)
    assert (track[0] if track else None) == expected


def test_psychology_grad_rejected_from_mt_production() -> None:
    res = check_eligibility(_cv(**PSY), _job(MT_PRODUCTION))
    assert not res.passed
    assert "production/engineering" in res.hard_reason


def test_engineering_grad_keeps_mt_production() -> None:
    assert check_eligibility(_cv(**IND_ENG), _job(MT_PRODUCTION)).passed


def test_mt_production_open_to_all_majors_still_matches_psychology() -> None:
    job = _job(MT_PRODUCTION, TOTO_DESC + " Terbuka untuk semua jurusan.")
    assert check_eligibility(_cv(**PSY), job).passed


def test_mt_production_naming_the_major_still_matches() -> None:
    job = _job(MT_PRODUCTION, TOTO_DESC + " Pendidikan S1 Teknik Industri atau Psikologi.")
    assert check_eligibility(_cv(**PSY), job).passed


def test_general_mt_still_open_to_psychology() -> None:
    assert check_eligibility(_cv(**PSY), _job("Management Trainee", "Program MT untuk fresh graduate S1.")).passed


def test_finance_mt_follows_its_majors() -> None:
    job = _job("Finance Management Trainee", "Fresh graduate S1.")
    assert check_eligibility(_cv(**ACC), job).passed
    assert not check_eligibility(_cv(**PSY), job).passed


def test_unknown_major_is_not_rejected() -> None:
    assert check_eligibility(_cv(major="", degree="S1"), _job(MT_PRODUCTION)).passed


def test_engineering_only_jd_rejects_non_technical_major() -> None:
    job = _job("Production Staff", "Kualifikasi: S1 Teknik Mesin / Teknik Industri, fresh graduate.")
    assert not check_eligibility(_cv(**PSY), job).passed
    assert check_eligibility(_cv(**IND_ENG), job).passed


def test_psychology_is_a_known_major_family_compatible_with_hr_jds() -> None:
    job = _job("HR Recruitment Staff", "Kualifikasi: S1 Psikologi / Manajemen, fresh graduate.")
    assert check_eligibility(_cv(**PSY), job).passed
    res = check_eligibility(_cv(**PSY), _job("HR Staff", "Kualifikasi: S1 Manajemen SDM."))
    assert res.passed and res.soft_penalty == 0


# ── End to end through the ranker ────────────────────────────────────────


@pytest.fixture(scope="module")
def ai() -> AIClient:
    return AIClient(Settings(gemini_api_key=""))


class _YesJudge:
    """A judge that, like the live one in the screenshot, vouches for every job."""

    is_live = True

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate_json(self, prompt, schema_cls, **_kwargs):
        self.prompts.append(prompt)
        verdicts = [
            _JudgeVerdict(job_index=int(line[1: line.index("]")]), score=75, is_good_fit=True,
                          fit_reasons=["Pengalaman magang HR dan Recruitment.", "S1 Psikologi."])
            for line in prompt.splitlines()
            if line.startswith("[") and "]" in line
        ]
        return _JudgeOutput(verdicts=verdicts)


def test_ranker_never_sends_mt_production_to_psychology_cv(ai) -> None:
    user = User(id=1, channel_user_id="1", target_locations=["Jabodetabek"], created_at=NOW)
    cv = _cv(**PSY, roles=["HR Recruitment Staff", "Management Trainee"],
             skills=["Recruitment", "Psikotes", "Interviewing"], ai=ai)
    jobs = [
        _job(MT_PRODUCTION, jid=1, embedding=ai.embed(MT_PRODUCTION)),
        _job("Management Trainee", "Program MT semua jurusan.", jid=2, company="PT Lain",
             embedding=ai.embed("Management Trainee")),
        _job("HR Recruitment Staff", "Recruitment, psikotes, interviewing. S1 Psikologi.", jid=3,
             company="PT HR", embedding=ai.embed("HR Recruitment Staff")),
    ]
    judge = _YesJudge()
    ranked = rank_jobs_for_user(user, cv, jobs, judge, top_k=5)
    ids = {j.id for j, _, _ in ranked}
    assert 1 not in ids
    assert {2, 3} <= ids
    assert MT_PRODUCTION not in judge.prompts[0]
    assert "MT Production wants engineering/technical majors" in judge.prompts[0]


@pytest.mark.parametrize(
    "text,level",
    [
        ("Bersedia ditempatkan di Tangerang.", None),
        ("Penempatan DI Yogyakarta.", None),
        ("Pendidikan minimal D-I / D-II.", 2),
        ("Lulusan DII sederajat.", 2),
        ("Min. D1 semua jurusan.", 2),
    ],
)
def test_preposition_di_is_not_a_d1_requirement(text, level) -> None:
    """"di Tangerang" used to read as D-I, so S1 holders were dropped as overqualified."""
    from app.ai.eligibility import _jd_max_education_level

    assert _jd_max_education_level(text) == level
