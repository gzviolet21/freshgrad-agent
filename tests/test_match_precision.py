"""Match precision: 5 Indonesian fresh-grad personas vs a mixed Jabodetabek job pool.

Offline (hash embeddings + heuristic CV parse) the Stage-1 ranker alone must deliver
>= 90% top-3 precision with zero cross-domain junk. The Stage-2 Gemini batch judge is
tested with a fake client.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.ai.classifier import extract_skills_from_text
from app.ai.client import AIClient
from app.ai.cv_parser import parse_cv
from app.ai.matcher import (
    is_off_track,
    _JudgeOutput,
    _JudgeVerdict,
    _match_skills,
    _role_phrases,
    _skill_and_role_overlap,
    rank_jobs_for_user,
)
from app.channels.base import format_match_card_html
from app.config import Settings
from app.models import Job, StructuredCV, User, UserCV

NOW = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def ai() -> AIClient:
    return AIClient(Settings(gemini_api_key=""))


# ── Job pool (domain tag, title, company, location, description) ─────────

_POOL: list[tuple[str, str, str, str, str]] = [
    # Process / chemical
    ("process", "Junior Process Engineer", "PT Chandra Asri Pacific Tbk", "Jakarta Barat",
     "Fresh graduate Teknik Kimia welcome. Run mass balance and energy balance, maintain PFD and P&ID, "
     "simulate units in Aspen HYSYS, join HAZOP studies for our petrochemical plant."),
    ("process", "Fresh Graduate Teknik Kimia - Process Engineer", "PT Unilever Indonesia Tbk", "Cikarang",
     "S1 Teknik Kimia, 0-1 tahun pengalaman. Optimasi proses produksi, neraca massa, heat exchanger, "
     "Root Cause Analysis, GMP dan K3."),
    ("production_quality", "Production Engineer", "PT Kalbe Farma Tbk", "Cikarang",
     "Fresh graduate Teknik Kimia / Teknik Industri. Monitor production lines, GMP, Lean Six Sigma, "
     "Root Cause Analysis and HSE compliance. 0-2 years experience."),
    ("production_quality", "Quality Control Staff", "PT Mayora Indah Tbk", "Tangerang",
     "Fresh graduate Teknik Kimia / Teknologi Pangan. Quality control laboratory testing, HACCP, GMP, ISO 9001."),
    # Software
    ("software", "Junior Backend Engineer", "Tokopedia", "Jakarta Selatan",
     "Build scalable microservices in Go with PostgreSQL, Redis, Docker and Kubernetes. Fresh graduates welcome."),
    ("software", "Backend Developer (Python) - Fresh Graduate", "Mekari", "Jakarta Selatan",
     "Develop REST API services with Python, FastAPI and PostgreSQL. Git, Docker. 0-1 years experience."),
    ("software", "Software Engineer - Fresh Graduate", "PT Bank Central Asia Tbk", "Jakarta Pusat",
     "Graduate software engineering program. Java, Spring Boot, SQL, Git, Linux."),
    ("software", "Junior Full-Stack Developer", "Ruangguru", "Jakarta Selatan",
     "React, TypeScript, Node.js and PostgreSQL. Fresh graduate or 1 year experience."),
    ("data", "Data Analyst (Fresh Graduate)", "Shopee Indonesia", "Jakarta Selatan",
     "Analyze marketplace data with SQL, Python, Pandas and Tableau. Build dashboards for business teams."),
    # Accounting / tax
    ("accounting", "Junior Accountant", "PT Astra Otoparts Tbk", "Jakarta Utara",
     "S1 Akuntansi fresh graduate. Prepare journal entries and laporan keuangan per PSAK, bank reconciliation, "
     "accounts payable, Accurate Online, Excel."),
    ("accounting", "Tax Staff (Fresh Graduate)", "PT Wings Surya", "Jakarta Barat",
     "Prepare PPh 21, PPh 23 and PPN, e-Faktur, SPT Masa. Brevet A & B is a plus. S1 Akuntansi / Perpajakan."),
    ("accounting", "Finance & Accounting Staff", "PT Mayora Indah Tbk", "Tangerang",
     "Accounts receivable, accounts payable, bank reconciliation, financial reporting, Accounting, Excel. Fresh graduate."),
    # Digital marketing
    ("marketing", "Digital Marketing Specialist", "PT Erajaya Swasembada Tbk", "Jakarta Barat",
     "Junior role, 0-2 years. Run Google Ads and Meta Ads campaigns, SEO, Google Analytics reporting, copywriting."),
    ("marketing", "Social Media Specialist", "Dealls", "Jakarta Selatan",
     "Manage Instagram and TikTok, social media marketing, content marketing calendar, Canva, Meta Ads. Fresh graduate."),
    ("marketing", "Performance Marketing Associate", "Traveloka", "Tangerang Selatan",
     "Digital marketing campaigns on Google Ads and Meta Ads, SEM, Google Analytics, A/B testing. Fresh graduates."),
    # Management trainee
    ("mt", "Management Trainee Program 2026", "PT Astra International Tbk", "Jakarta Utara",
     "12-month rotation across business units for fresh graduates. Leadership, problem solving, business case "
     "analysis, project management, consulting-style strategy projects."),
    ("mt", "Officer Development Program (ODP)", "PT Bank Mandiri (Persero) Tbk", "Jakarta Selatan",
     "Fresh graduate S1 all majors, IPK min 3.00. Leadership program, business strategy, operations and "
     "project management across banking units."),
    ("mt", "Management Trainee - Commercial", "Sinar Mas Agribusiness", "Jakarta Pusat",
     "Management trainee for fresh graduates: commercial strategy, market research, data analysis, leadership."),
    # Distractors / cross-domain junk
    ("it_ba", "IT Business Analyst", "PT Sigma Cipta Caraka", "Tangerang Selatan",
     "Gather requirements, map business process flows, write BRD, SQL queries, Excel, UAT. Fresh graduate welcome."),
    ("sales", "Sales Executive", "PT Indomobil Sukses Internasional", "Jakarta Timur",
     "Achieve sales target, negotiation, customer visits, Excel reporting, communication skills. Fresh graduate."),
    ("admin", "Admin Staff", "PT Sumber Alfaria Trijaya", "Bekasi",
     "Administration, data entry, Microsoft Office, Excel, filing. Fresh graduate SMA/D3/S1."),
    ("hr", "HR Recruitment Staff", "PT Global Digital Niaga", "Jakarta Selatan",
     "Recruitment, screening CVs, interview scheduling, HRIS, payroll support. Fresh graduate Psikologi."),
    ("mechanical", "Mechanical Engineer", "PT Pertamina Lubricants", "Jakarta Utara",
     "Fresh graduate Teknik Mesin. Maintenance planning, AutoCAD, SolidWorks, pump and compressor reliability."),
    ("supply_chain", "PPIC Staff", "PT Indofood CBP", "Cikarang",
     "Production planning, inventory control, demand planning, SAP, Excel. Fresh graduate Teknik Industri."),
    ("civil", "Site Engineer", "PT Wijaya Karya", "Bekasi",
     "Fresh graduate Teknik Sipil. Supervise construction, AutoCAD, SAP2000, Primavera P6."),
    ("design", "Graphic Designer", "PT Kreasi Media", "Depok",
     "Adobe Photoshop, Adobe Illustrator, Canva, social media visuals. Fresh graduate DKV."),
]


def _job(i: int, domain: str, title: str, company: str, loc: str, desc: str, ai: AIClient) -> Job:
    return Job(
        id=i,
        external_id=f"pool-{i}",
        source=f"test:{domain}",
        title=title,
        company=company,
        location=loc,
        country="Indonesia",
        min_yoe=0,
        max_yoe=1,
        visa_sponsored=False,
        apply_url=f"https://example.com/jobs/{i}",
        short_code=f"c{i:05d}",
        description_text=desc,
        skills_required=extract_skills_from_text(f"{title}\n{desc}"),
        embedding=ai.embed(f"{title}\n{company}\n{desc}"),
    )


@pytest.fixture(scope="module")
def pool(ai) -> list[Job]:
    return [_job(i, *row, ai=ai) for i, row in enumerate(_POOL, start=1)]


def _domain(job: Job) -> str:
    return job.source.split(":", 1)[1]


# ── Personas ─────────────────────────────────────────────────────────────

_PERSONAS: dict[str, tuple[str, set[str]]] = {
    "process": (
        """Rizky Pratama
S1 Teknik Kimia (Chemical Engineering), Institut Teknologi Bandung, 2026 | IPK 3.52
Bekasi, Indonesia | Bahasa Indonesia, English

SKILLS
Aspen HYSYS, Aspen Plus, Mass & Energy Balance, PFD, P&ID, HAZOP, Heat Exchanger Design, Root Cause Analysis,
K3 (sertifikat AK3 Umum), GMP, Excel, MATLAB

EXPERIENCE
- Kerja Praktek, PT Pertamina RU VI: neraca massa unit distilasi, review P&ID dan HAZOP.
- Tugas Akhir: simulasi Aspen HYSYS pabrik metanol kapasitas 500.000 ton/tahun, desain heat exchanger.
- Asisten Laboratorium Operasi Teknik Kimia.
""",
        {"process", "production_quality"},
    ),
    "backend": (
        """Budi Santoso
S1 Ilmu Komputer, Universitas Indonesia, 2026
Jakarta Selatan | English, Bahasa Indonesia

SKILLS
Python, Go, FastAPI, PostgreSQL, Redis, Docker, Git, Linux, REST API, SQL

PROJECTS
- Built a payment reconciliation microservice in Go and PostgreSQL handling 5k req/min.
- Backend for a campus marketplace with Python FastAPI, Redis caching and Docker deployment.
""",
        {"software", "data"},
    ),
    "accounting": (
        """Siti Rahmawati
S1 Akuntansi, Universitas Padjadjaran, 2025 | IPK 3.71
Tangerang | Bahasa Indonesia, English

KEAHLIAN
Accounting, PSAK, Taxation, Brevet A & B, e-Faktur, Accurate Online, Bank Reconciliation, Excel

PENGALAMAN
- Magang Staff Pajak, KAP Purwantono: menyusun SPT Masa PPh 21 dan PPN, input e-Faktur.
- Asisten dosen Akuntansi Keuangan: laporan keuangan sesuai PSAK.
""",
        {"accounting"},
    ),
    "marketing": (
        """Nadia Putri
S1 Ilmu Komunikasi, Universitas Gadjah Mada, 2026
Jakarta Barat | Bahasa Indonesia, English

SKILLS
Digital Marketing, SEO, Google Ads, Meta Ads, Google Analytics, Social Media Marketing, Content Marketing,
Copywriting, Canva

EXPERIENCE
- Freelance social media marketing for 3 UMKM brands: grew Instagram followers 4x with Meta Ads.
- Ran Google Ads campaigns for a campus event, reaching 120k impressions; reported in Google Analytics.
""",
        {"marketing"},
    ),
    "mt": (
        """Andi Wijaya
S1 Manajemen (Business Management), Universitas Prasetiya Mulya, 2026 | IPK 3.60
Jakarta Pusat | Bahasa Indonesia, English

SKILLS
Leadership, Project Management, Market Research, Data Analysis, Consulting, Excel, Public Speaking

EXPERIENCE
- President, Student Executive Board: led 60 members and a Rp 300 juta event budget.
- Finalist, national business case competition: management trainee-style strategy and operations case.
- Management consulting club: market research and business strategy projects for 2 startups.
""",
        {"mt", "it_ba"},
    ),
}


def _persona(key: str, ai: AIClient) -> tuple[User, UserCV]:
    text, _ = _PERSONAS[key]
    structured, emb = parse_cv(text, ai)
    user = User(id=100, channel_user_id="100", name=key, target_locations=["Jabodetabek"], created_at=NOW)
    cv = UserCV(id=1, user_id=100, raw_text=text, structured=structured, embedding=emb, updated_at=NOW)
    return user, cv


@pytest.mark.parametrize("persona", sorted(_PERSONAS))
def test_persona_top3_has_zero_cross_domain_junk(persona, ai, pool) -> None:
    user, cv = _persona(persona, ai)
    relevant = _PERSONAS[persona][1]
    ranked = rank_jobs_for_user(user, cv, pool, ai, top_k=3)
    got = [(j.title, _domain(j), s) for j, s, _ in ranked]
    assert len(ranked) == 3, got
    assert all(d in relevant for _, d, _ in got), got
    # Best match is always the persona's primary domain, never an adjacent one.
    assert _domain(ranked[0][0]) == _PRIMARY[persona], got


_PRIMARY = {"process": "process", "backend": "software", "accounting": "accounting", "marketing": "marketing", "mt": "mt"}


def test_overall_top3_precision_at_least_90_percent(ai, pool) -> None:
    hits = total = 0
    for persona, (_, relevant) in _PERSONAS.items():
        user, cv = _persona(persona, ai)
        for job, _, _ in rank_jobs_for_user(user, cv, pool, ai, top_k=3):
            total += 1
            hits += _domain(job) in relevant
    assert total == 15
    assert hits / total >= 0.9


def test_process_engineer_never_gets_it_business_analyst(ai, pool) -> None:
    user, cv = _persona("process", ai)
    ranked = rank_jobs_for_user(user, cv, pool, ai, top_k=10)
    assert "IT Business Analyst" not in [j.title for j, _, _ in ranked]


def test_backend_dev_never_gets_sales(ai, pool) -> None:
    user, cv = _persona("backend", ai)
    ranked = rank_jobs_for_user(user, cv, pool, ai, top_k=10)
    assert not {"sales", "admin"} & {_domain(j) for j, _, _ in ranked}


# ── Stage-1 building blocks ──────────────────────────────────────────────


def test_role_phrases_split_and_strip_seniority() -> None:
    assert _role_phrases("Graduate Mechanical / Maintenance Engineer") == ["mechanical engineer", "maintenance engineer"]
    assert _role_phrases("Junior Accountant / Tax Staff") == ["accountant", "tax"]
    assert _role_phrases("Junior UI/UX Designer") == ["ui/ux designer"]
    assert _role_phrases("Management Trainee / Graduate Associate") == ["management trainee"]
    assert _role_phrases("Junior Engineer") == []  # bare head noun is too broad


def test_generic_skills_cannot_outweigh_domain_fit(ai, pool) -> None:
    generic_cv = ["Excel", "English", "Operations", "Communication", "Sales", "Marketing", "Administration"]
    sales_job = next(j for j in pool if j.title == "Sales Executive")
    generic_score, _ = _match_skills(generic_cv, sales_job)
    assert generic_score <= 0.2

    process_job = next(j for j in pool if j.title == "Junior Process Engineer")
    core_score, matched = _match_skills(["Excel", "Aspen HYSYS", "HAZOP", "P&ID"], process_job)
    assert core_score >= 0.9
    assert matched[0] == "Aspen HYSYS"  # core skills are listed before generic ones


def test_track_reason_names_the_role_that_actually_matched(pool) -> None:
    cv = UserCV(
        id=1, user_id=1, raw_text="", updated_at=NOW,
        structured=StructuredCV(skills=["SQL"], inferred_roles=["Junior Process Engineer", "Graduate Data Analyst"]),
    )
    data_job = next(j for j in pool if j.title.startswith("Data Analyst"))
    _, reasons = _skill_and_role_overlap(cv, data_job)
    assert "Aligned with your inferred track (Graduate Data Analyst)" in reasons
    assert not any("Process Engineer" in r for r in reasons)

    sales_job = next(j for j in pool if j.title == "Sales Executive")
    _, reasons = _skill_and_role_overlap(cv, sales_job)
    assert not any("inferred track" in r for r in reasons)


def test_offline_quality_gate_drops_junk_and_is_configurable(ai, pool) -> None:
    user, cv = _persona("process", ai)
    junk = [j for j in pool if _domain(j) in {"it_ba", "sales", "admin", "hr", "design"}]
    assert rank_jobs_for_user(user, cv, junk, ai, top_k=3) == []
    loose = rank_jobs_for_user(user, cv, junk, ai, top_k=3, min_score=0.0)
    assert loose  # the gate is configurable...
    # ...but titles from a clearly different track (sales, HR, design, IT BA) never reach it.
    assert all(not is_off_track(cv.structured.inferred_roles, j) for j, _, _ in loose)
    assert any(is_off_track(cv.structured.inferred_roles, j) for j in junk)


def test_match_card_percentage_is_truthful(pool) -> None:
    user = User(id=1, channel_user_id="1", name="Rizky", created_at=NOW)
    card = format_match_card_html(user, pool[0], 0.35, [], "https://bot.example.com")
    assert "(35% CV fit)" in card


# ── Stage-2 batch LLM judge ──────────────────────────────────────────────


class _FakeJudgeAI:
    """Pretends to be live Gemini; returns a canned batch verdict for whatever pool it's shown."""

    is_live = True

    def __init__(self, verdict_fn) -> None:
        self.verdict_fn = verdict_fn
        self.prompts: list[str] = []
        self.schemas: list[type] = []

    def generate_json(self, prompt, schema_cls, **_kwargs):
        self.prompts.append(prompt)
        self.schemas.append(schema_cls)
        return self.verdict_fn(prompt)


def _verdicts_by_title(scores: dict[str, tuple[int, bool]]):
    """Build a verdict_fn that scores jobs by title as they appear in the prompt's [index] lines."""

    def fn(prompt: str):
        verdicts = []
        for line in prompt.splitlines():
            if not line.startswith("[") or "]" not in line:
                continue
            idx = int(line[1 : line.index("]")])
            title = line[line.index("]") + 2 :].split(" — ")[0]
            if title in scores:
                score, fit = scores[title]
                verdicts.append(_JudgeVerdict(job_index=idx, score=score, is_good_fit=fit,
                                              fit_reasons=[f"Reason A for {title}", f"Reason B for {title}"]))
        return _JudgeOutput(verdicts=verdicts)

    return fn


def test_llm_judge_scores_whole_pool_in_one_call_and_gates(ai, pool) -> None:
    user, cv = _persona("process", ai)
    fake = _FakeJudgeAI(_verdicts_by_title({
        "Junior Process Engineer": (94, True),
        "Fresh Graduate Teknik Kimia - Process Engineer": (88, True),
        "Production Engineer": (65, True),       # below 72 → dropped
        "Quality Control Staff": (80, False),    # judge says not a fit → dropped
        "IT Business Analyst": (30, False),
    }))
    ranked = rank_jobs_for_user(user, cv, pool, fake, top_k=3)

    assert len(fake.prompts) == 1  # ONE batch call, not one per job
    assert fake.schemas == [_JudgeOutput]
    prompt = fake.prompts[0]
    assert "[13]" not in prompt  # judges at most the top-12 Stage-1 pool
    assert "IT Business Analyst" not in prompt  # off-track titles are dropped before the judge
    assert "Bahasa Indonesia" not in prompt

    assert [j.title for j, _, _ in ranked] == ["Junior Process Engineer", "Fresh Graduate Teknik Kimia - Process Engineer"]
    assert [s for _, s, _ in ranked] == [0.94, 0.88]
    assert ranked[0][2] == ["Reason A for Junior Process Engineer", "Reason B for Junior Process Engineer"]


def test_llm_judge_reasons_requested_in_user_language(ai, pool) -> None:
    user, cv = _persona("accounting", ai)
    user = user.model_copy(update={"language": "id"})
    fake = _FakeJudgeAI(_verdicts_by_title({"Junior Accountant": (90, True)}))
    ranked = rank_jobs_for_user(user, cv, pool, fake, top_k=3)
    assert "Bahasa Indonesia" in fake.prompts[0]
    assert [j.title for j, _, _ in ranked] == ["Junior Accountant"]


def test_llm_judge_rejecting_everything_returns_nothing(ai, pool) -> None:
    user, cv = _persona("backend", ai)
    fake = _FakeJudgeAI(_verdicts_by_title({j.title: (40, False) for j in pool}))
    assert rank_jobs_for_user(user, cv, pool, fake, top_k=3) == []


def test_llm_judge_failure_falls_back_to_offline_gate(ai, pool) -> None:
    user, cv = _persona("backend", ai)
    fake = _FakeJudgeAI(lambda prompt: None)
    ranked = rank_jobs_for_user(user, cv, pool, fake, top_k=3)
    assert len(fake.prompts) == 1
    assert len(ranked) == 3
    assert all(_domain(j) in {"software", "data"} for j, _, _ in ranked)
    assert all(s >= 0.45 for _, s, _ in ranked)



def test_freshness_boost_decay_badges_and_industrial_corridor() -> None:
    from datetime import datetime, timedelta, timezone
    from app.ai.matcher import _freshness_adjustment, _location_matches
    from app.channels.base import format_freshness_badge
    from app.models import Job, User

    now = datetime.now(timezone.utc)
    base = dict(
        external_id="f1",
        source="kalibrr:id",
        title="Process Engineer",
        company="PT Kimia",
        location="Cilegon, Banten",
        country="Indonesia",
        apply_url="https://example.com/1",
    )
    fresh = Job(**base, posted_at=now - timedelta(hours=6))
    week_old = Job(**base, posted_at=now - timedelta(days=4))
    stale_rolling = Job(**base, posted_at=now - timedelta(days=20), deadline_at=None)
    stale_with_deadline = Job(**base, posted_at=now - timedelta(days=20), deadline_at=now + timedelta(days=10))

    assert _freshness_adjustment(fresh) == 0.10
    assert _freshness_adjustment(week_old) == 0.04
    assert _freshness_adjustment(stale_rolling) == -0.12
    assert _freshness_adjustment(stale_with_deadline) == 0.0

    assert "Baru hari ini" in format_freshness_badge(fresh.posted_at, "id")
    assert "Posted today" in format_freshness_badge(fresh.posted_at, "en")
    assert "4 hari lalu" in format_freshness_badge(week_old.posted_at, "id")
    assert format_freshness_badge(stale_rolling.posted_at, "id") == ""

    u = User(id=1, channel_user_id="1", target_locations=["Jabodetabek"], created_at=now)
    assert _location_matches(u, fresh) is True
    karawang_job = Job(**{**base, "location": "Karawang, Jawa Barat"})
    assert _location_matches(u, karawang_job) is True


def test_process_engineer_never_gets_electrical_engineer(ai) -> None:
    from app.ai.matcher import is_off_track
    from app.models import Job

    elec = Job(
        id=999,
        external_id="elec-999",
        source="disnakerja:id",
        title="Junior Electrical Engineer",
        company="PT Synergy Engineering",
        location="Jakarta",
        country="Indonesia",
        min_yoe=0,
        max_yoe=2,
        is_fresh_grad=True,
        apply_url="https://example.com/jobs/999",
        description_text="Oil and gas engineering consultancy seeking fresh graduate Electrical Engineer.",
        skills_required=["Electrical Design", "AutoCAD"],
        embedding=ai.embed("Junior Electrical Engineer PT Synergy Engineering oil and gas"),
    )
    assert is_off_track(["Junior Process Engineer", "Production Engineer"], elec) is True
    assert is_off_track(["Electrical Engineer"], elec) is False

    user, cv = _persona("process", ai)
    assert rank_jobs_for_user(user, cv, [elec], ai, top_k=3) == []
