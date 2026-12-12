"""Offline tests for the job-supply expansion sources.

Active Jobs DB (RapidAPI), Fantastic.jobs direct API, Jooble and SmartRecruiters.
No network: every HTTP call goes through ``httpx.MockTransport``.

SmartRecruiters payloads are captured from the live API (``tests/fixtures/
smartrecruiters_payloads.json``). Fantastic.jobs / Active Jobs DB and Jooble items are
hand-written from their documented response schemas, since no key was available
when these were written.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.db import Database
from app.ingestion import pipeline
from app.ingestion.active_jobs import build_active_jobs_attempts, fetch_active_jobs_id
from app.ingestion.fantastic_jobs import (
    build_fantastic_params,
    fantastic_item_to_job,
    fetch_fantastic_jobs_id,
    parse_fantastic_payload,
)
from app.ingestion.jooble import fetch_jooble_id_jobs, jooble_item_to_job
from app.ingestion.smartrecruiters import (
    DEFAULT_SMARTRECRUITERS_BOARDS,
    SmartRecruitersBoard,
    fetch_smartrecruiters_id_jobs,
    smartrecruiters_item_to_job,
    smartrecruiters_list_item_ok,
)
from app.ingestion.source_utils import (
    api_key_is_set,
    parse_iso_datetime,
    passes_fresh_grad_prefilter,
    source_is_due,
)
from app.models import Job

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
SR_FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "smartrecruiters_payloads.json").read_text(encoding="utf-8")
)


def _settings(**overrides) -> Settings:
    base = dict(
        _env_file=None,
        rapidapi_key="",
        fantastic_jobs_api_key="",
        jooble_api_key="",
        database_path=":memory:",
    )
    base.update(overrides)
    return Settings(**base)


def _run(coro):
    return asyncio.run(coro)


def _ft_item(**overrides) -> dict:
    item = {
        "id": 1928374650,
        "title": "Graduate Process Engineer",
        "organization": "PT Kimia Nusantara",
        "url": "https://boards.greenhouse.io/kimia/jobs/123",
        "source": "greenhouse",
        "date_posted": "2026-12-03T08:00:00",
        "date_created": "2026-12-03T09:12:00Z",
        "date_valid_through": "2026-12-31T23:59:00",
        "locations_derived": ["Cikarang, West Java, Indonesia"],
        "countries_derived": ["Indonesia"],
        "cities_derived": ["Cikarang"],
        "description_text": "Open to fresh graduates in Chemical Engineering. 0-1 years of experience.",
        "ai_experience_level": "0-2",
        "ai_employment_type": ["FULL_TIME"],
        "ai_work_arrangement": "On-site",
        "ai_key_skills": ["Process Simulation", "HYSYS"],
        "ai_salary_currency": "IDR",
        "ai_salary_min_value": 7000000,
        "ai_salary_max_value": 9000000,
        "ai_salary_unit_text": "MONTH",
    }
    item.update(overrides)
    return item


# ── Shared helpers ─────────────────────────────────────────────────────────


def test_api_key_is_set_treats_blank_and_placeholder_as_unset() -> None:
    assert not api_key_is_set("")
    assert not api_key_is_set("   ")
    assert not api_key_is_set(None)
    assert not api_key_is_set("your_jooble_key_here")
    assert api_key_is_set("abc123")


@pytest.mark.parametrize(
    "title,text,ok",
    [
        ("Graduate Process Engineer", "Fresh graduates welcome", True),
        ("Quality Engineer", "Minimal pengalaman 1-2 tahun", True),
        ("Quality Engineer", "Pengalaman minimal 3 tahun di bidang yang sama", False),
        ("Production Engineer", "At least 5 years of experience", False),
        ("Senior Process Engineer", "", False),
        ("Magang Supply Chain", "", False),
        ("Engineering Intern", "", False),
        ("Management Trainee - Finance", "", True),
        ("", "", False),
    ],
)
def test_fresh_grad_prefilter(title: str, text: str, ok: bool) -> None:
    assert passes_fresh_grad_prefilter(title, text) is ok


def test_source_is_due_cooldown_math() -> None:
    assert source_is_due(None, 24, now=NOW)
    assert not source_is_due(NOW - timedelta(hours=3), 24, now=NOW)
    assert source_is_due(NOW - timedelta(hours=24), 24, now=NOW)
    assert source_is_due(NOW - timedelta(hours=1), 0, now=NOW)  # 0 disables the cooldown
    naive = (NOW - timedelta(hours=13)).replace(tzinfo=None)
    assert source_is_due(naive, 12, now=NOW)


def test_parse_iso_datetime_variants() -> None:
    assert parse_iso_datetime("2026-12-03T09:12:00Z") == datetime(2026, 12, 3, 9, 12, tzinfo=timezone.utc)
    assert parse_iso_datetime("2026-12-03T08:00:00").tzinfo is not None
    assert parse_iso_datetime("2026-12-03") == datetime(2026, 12, 3, tzinfo=timezone.utc)
    assert parse_iso_datetime("not a date") is None
    assert parse_iso_datetime(None) is None


# ── Fantastic.jobs / Active Jobs DB normalization ─────────────────────────


def test_fantastic_item_maps_to_job() -> None:
    job = fantastic_item_to_job(_ft_item())
    assert job is not None
    assert job.source == "fantastic:greenhouse"
    assert job.external_id == "1928374650"
    assert job.country == "Indonesia"
    assert job.location == "Cikarang, West Java, Indonesia"
    assert job.company == "PT Kimia Nusantara"
    assert job.apply_url == "https://boards.greenhouse.io/kimia/jobs/123"
    assert job.posted_at == datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc)
    assert job.deadline_at is not None
    assert job.salary_text == "IDR 7,000,000–9,000,000/month"
    assert job.skills_required == ["Process Simulation", "HYSYS"]
    assert not job.is_remote


@pytest.mark.parametrize(
    "overrides",
    [
        {"title": "Senior Process Engineer"},
        {"title": "Process Engineering Intern"},
        {"ai_experience_level": "2-5"},
        {"ai_employment_type": ["INTERN"]},
        {"ai_employment_type": ["PART_TIME"]},
        {"description_text": "Requirements: minimum 4 years experience in a refinery."},
        {"locations_derived": ["Singapore, Singapore"], "countries_derived": ["Singapore"]},
        {"url": ""},
        {"id": None},
    ],
)
def test_fantastic_item_rejections(overrides: dict) -> None:
    assert fantastic_item_to_job(_ft_item(**overrides)) is None


def test_fantastic_prefers_indonesian_location_and_handles_dict_locations() -> None:
    job = fantastic_item_to_job(
        _ft_item(locations_derived=["Singapore, Singapore", "Jakarta, Jakarta, Indonesia"])
    )
    assert job is not None and job.location == "Jakarta, Jakarta, Indonesia"

    job = fantastic_item_to_job(
        _ft_item(
            locations_derived=None,
            locations_alt=None,
            locations=[{"addressLocality": "Tangerang", "addressRegion": "Banten", "addressCountry": "ID"}],
            countries_derived=["Indonesia"],
        )
    )
    assert job is not None and job.location.startswith("Tangerang, Banten")


def test_fantastic_prefers_ga_locations_normalized_over_derived() -> None:
    job = fantastic_item_to_job(
        _ft_item(
            locations_normalized=["Bekasi, West Java, Indonesia"],
            locations_derived=["Cikarang, West Java, Indonesia"],
        )
    )
    assert job is not None and job.location == "Bekasi, West Java, Indonesia"

    # Multi-country job: still pick the Indonesian normalized entry.
    job = fantastic_item_to_job(
        _ft_item(locations_normalized=["London, England, United Kingdom", "Jakarta, Jakarta, Indonesia"])
    )
    assert job is not None and job.location == "Jakarta, Jakarta, Indonesia"


def test_fantastic_reads_locations_normalized_structured() -> None:
    structured = [
        {
            "city": {"name": "South Tangerang", "city_gid": 1},
            "region": {"name": "Banten", "region_gid": 2},
            "country": {"name": "Indonesia", "country_gid": 3},
            "continent": {"name": "Asia", "continent_gid": 4},
            "lat": -6.29,
            "lng": 106.71,
        }
    ]
    job = fantastic_item_to_job(
        _ft_item(
            locations_derived=None,
            countries_derived=None,
            cities_derived=None,
            locations_normalized_structured=structured,
        )
    )
    assert job is not None and job.location == "South Tangerang, Banten, Indonesia"

    # Flat string levels are accepted too.
    job = fantastic_item_to_job(
        _ft_item(
            locations_derived=None,
            locations_normalized_structured=[{"city": "Depok", "region": "West Java", "country": "Indonesia"}],
        )
    )
    assert job is not None and job.location == "Depok, West Java, Indonesia"


def test_fantastic_non_indonesian_normalized_location_rejected() -> None:
    assert fantastic_item_to_job(
        _ft_item(
            locations_normalized=["Singapore, Singapore"],
            locations_derived=None,
            countries_derived=["Singapore"],
        )
    ) is None


def test_fantastic_legacy_locations_derived_still_parses() -> None:
    job = fantastic_item_to_job(_ft_item())  # payload with only locations_derived
    assert job is not None and job.location == "Cikarang, West Java, Indonesia"


def test_fantastic_missing_ai_fields_still_accepted_when_text_is_clean() -> None:
    job = fantastic_item_to_job(_ft_item(ai_experience_level=None, ai_employment_type=None))
    assert job is not None


def test_parse_fantastic_payload_accepts_array_and_wrapper() -> None:
    items = [_ft_item(), _ft_item(id=2, title="Senior Lead"), "garbage"]
    assert len(parse_fantastic_payload(items)) == 1
    assert len(parse_fantastic_payload({"jobs": items})) == 1
    assert parse_fantastic_payload({"error": "x"}) == []
    assert parse_fantastic_payload(None) == []
    jobs = parse_fantastic_payload(items, source_prefix="activejobs:")
    assert jobs[0].source == "activejobs:greenhouse"


def test_fantastic_params_use_v1_names() -> None:
    params = build_fantastic_params(200, 400)
    assert params["time_frame"] == "7d"
    assert params["location"] == "Indonesia"
    assert params["description_format"] == "text"
    assert params["ai_experience_level"] == "0-2"
    assert params["ai_employment_type"] == "FULL_TIME"
    assert params["offset"] == "400"
    assert "location_filter" not in params and "description_type" not in params


# ── Fantastic.jobs fetching ───────────────────────────────────────────────


def test_fantastic_missing_key_is_noop() -> None:
    calls: list[httpx.Request] = []
    transport = httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json=[]))
    assert _run(fetch_fantastic_jobs_id(_settings(), transport=transport)) == []
    assert _run(fetch_fantastic_jobs_id(_settings(fantastic_jobs_api_key="your_key"), transport=transport)) == []
    assert calls == []


@pytest.mark.parametrize("status", [401, 402, 403])
def test_fantastic_expired_trial_degrades_gracefully(status: int, caplog) -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(status, json={"title": "Unauthorized"}))
    with caplog.at_level("WARNING"):
        jobs = _run(fetch_fantastic_jobs_id(_settings(fantastic_jobs_api_key="k"), transport=transport))
    assert jobs == []
    assert "trial expired" in caplog.text


def test_fantastic_fetch_sends_bearer_and_pages() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        offset = int(request.url.params["offset"])
        if offset == 0:
            return httpx.Response(200, json=[_ft_item(id=i) for i in range(2)])
        return httpx.Response(200, json=[_ft_item(id=99)])

    cfg = _settings(fantastic_jobs_api_key="secret", fantastic_jobs_base_url="https://data.fantastic.jobs/v1/")
    jobs = _run(fetch_fantastic_jobs_id(cfg, limit=2, max_pages=3, transport=httpx.MockTransport(handler)))
    assert [j.external_id for j in jobs] == ["0", "1", "99"]
    assert len(seen) == 2  # second page was short, so paging stopped
    assert seen[0].headers["Authorization"] == "Bearer secret"
    assert seen[0].url.path == "/v1/active-ats"


def test_fantastic_network_error_returns_empty() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    assert _run(fetch_fantastic_jobs_id(_settings(fantastic_jobs_api_key="k"), transport=httpx.MockTransport(handler))) == []


# ── Active Jobs DB (RapidAPI) ─────────────────────────────────────────────


def test_active_jobs_attempts_v1_then_legacy() -> None:
    attempts = build_active_jobs_attempts(limit=100)
    assert attempts[0][0] == "/active-ats" and attempts[0][1]["ai_experience_level"] == "0-2"
    assert attempts[0][1]["location"] == "Indonesia" and attempts[0][1]["time_frame"] == "7d"
    assert "ai_experience_level" not in attempts[1][1]
    assert attempts[2][0] == "/active-ats-7d" and "location_filter" in attempts[2][1]


def test_active_jobs_missing_key_or_disabled_is_noop() -> None:
    calls: list[httpx.Request] = []
    transport = httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json=[]))
    assert _run(fetch_active_jobs_id(_settings(), transport=transport)) == []
    assert _run(fetch_active_jobs_id(_settings(rapidapi_key="k", active_jobs_enabled=False), transport=transport)) == []
    assert calls == []


def test_active_jobs_uses_rapidapi_headers_and_maps_jobs() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[_ft_item(source="workday"), _ft_item(id=5, ai_experience_level="5-10")])

    jobs = _run(fetch_active_jobs_id(_settings(rapidapi_key="rk"), transport=httpx.MockTransport(handler)))
    assert len(jobs) == 1 and jobs[0].source == "activejobs:workday"
    assert len(seen) == 1
    assert seen[0].headers["x-rapidapi-key"] == "rk"
    assert seen[0].headers["x-rapidapi-host"] == "active-jobs-db.p.rapidapi.com"
    assert seen[0].url.host == "active-jobs-db.p.rapidapi.com"
    assert seen[0].url.params["location"] == "Indonesia"


def test_active_jobs_falls_back_on_400() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.url.path}?{'ai' if 'ai_experience_level' in request.url.params else ''}")
        if request.url.path == "/active-ats-7d":
            return httpx.Response(200, json=[_ft_item()])
        return httpx.Response(400, json={"message": "bad param"})

    jobs = _run(fetch_active_jobs_id(_settings(rapidapi_key="rk"), transport=httpx.MockTransport(handler)))
    assert len(jobs) == 1
    assert seen == ["/active-ats?ai", "/active-ats?", "/active-ats-7d?"]


@pytest.mark.parametrize("status", [401, 403, 429])
def test_active_jobs_auth_or_quota_failure_returns_empty(status: int) -> None:
    calls: list[httpx.Request] = []
    transport = httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(status, json={}))
    assert _run(fetch_active_jobs_id(_settings(rapidapi_key="rk"), transport=transport)) == []
    assert len(calls) == 1  # no retries that would burn more quota


# ── Jooble ────────────────────────────────────────────────────────────────


def _jooble_item(**overrides) -> dict:
    item = {
        "id": -8812345,
        "title": "<b>Fresh Graduate</b> Production Engineer",
        "location": "Karawang, Jawa Barat",
        "snippet": "&nbsp;...PT Astra Otoparts membuka lowongan untuk <b>fresh graduate</b> S1 Teknik Mesin...&nbsp;",
        "salary": "",
        "source": "kalibrr.com",
        "type": "Full-time",
        "link": "https://jooble.org/desc/-8812345",
        "company": "PT Astra Otoparts",
        "updated": "2026-12-04T00:00:00.0000000",
    }
    item.update(overrides)
    return item


def test_jooble_item_strips_html_and_maps() -> None:
    job = jooble_item_to_job(_jooble_item(), "Karawang")
    assert job is not None
    assert job.title == "Fresh Graduate Production Engineer"
    assert "<b>" not in job.description_text and "&nbsp;" not in job.description_text
    assert "S1 Teknik Mesin" in job.description_text
    assert job.location == "Karawang, Jawa Barat, Indonesia"
    assert job.source == "jooble:id"
    assert job.external_id == "-8812345"
    assert job.posted_at is not None and job.posted_at.year == 2026


@pytest.mark.parametrize(
    "overrides",
    [
        {"type": "Part-time"},
        {"type": "Internship"},
        {"title": "Senior Production Manager"},
        {"snippet": "Pengalaman minimal 3 tahun sebagai engineer"},
        {"location": "Kuala Lumpur, Malaysia"},
        {"link": ""},
    ],
)
def test_jooble_rejections(overrides: dict) -> None:
    assert jooble_item_to_job(_jooble_item(**overrides), "Jakarta") is None


def test_jooble_empty_location_falls_back_to_query_city() -> None:
    job = jooble_item_to_job(_jooble_item(location=""), "Bekasi")
    assert job is not None and job.location == "Bekasi, Indonesia"


def test_jooble_missing_key_is_noop() -> None:
    calls: list[httpx.Request] = []
    transport = httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json={"jobs": []}))
    assert _run(fetch_jooble_id_jobs(_settings(), transport=transport)) == []
    assert calls == []


def test_jooble_posts_each_city_keyword_pair_and_dedupes() -> None:
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        assert request.method == "POST"
        assert request.url.path == "/api/jk"
        return httpx.Response(200, json={"totalCount": 1, "jobs": [_jooble_item()]})

    jobs = _run(
        fetch_jooble_id_jobs(
            _settings(jooble_api_key="jk"),
            locations=("Jakarta", "Bekasi"),
            keywords=("fresh graduate", "management trainee"),
            transport=httpx.MockTransport(handler),
        )
    )
    assert len(bodies) == 4
    assert {b["location"] for b in bodies} == {"Jakarta", "Bekasi"}
    assert all(b["page"] == 1 and "keywords" in b for b in bodies)
    assert len(jobs) == 1  # the same Jooble id returned by every query collapses


@pytest.mark.parametrize("status", [403, 429])
def test_jooble_auth_or_daily_limit_stops_and_returns_empty(status: int) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(status, text="Access denied")

    jobs = _run(
        fetch_jooble_id_jobs(
            _settings(jooble_api_key="jk"),
            locations=("Jakarta", "Bekasi", "Tangerang", "Karawang", "Surabaya", "Bandung"),
            keywords=("a", "b", "c", "d"),
            transport=httpx.MockTransport(handler),
        )
    )
    assert jobs == []
    assert len(calls) < 24  # stops early instead of burning the daily allowance


# ── SmartRecruiters ───────────────────────────────────────────────────────

BOSCH = SmartRecruitersBoard("BoschGroup", "Bosch", "Automotive & industrial technology")
AVERY = SmartRecruitersBoard("AveryDennison", "Avery Dennison")


def _sr_items(board: str) -> list[dict]:
    return SR_FIXTURE["lists"][board]["content"]


def _sr_item(board: str, posting_id: str) -> dict:
    return next(i for i in _sr_items(board) if i["id"] == posting_id)


def test_default_boards_are_the_verified_ones() -> None:
    ids = {b.identifier for b in DEFAULT_SMARTRECRUITERS_BOARDS}
    assert ids == {"BoschGroup", "AveryDennison", "Grab", "NielsenIQ", "Accor"}


def test_smartrecruiters_list_gate_on_real_payloads() -> None:
    keep = {
        (b, i["name"]): smartrecruiters_list_item_ok(i, now=NOW)
        for b in SR_FIXTURE["lists"]
        for i in _sr_items(b)
    }
    # Full-time PKWT contract with "Working hours: Full-time", entry level
    assert keep[("BoschGroup", "Quality Management Officer")]
    assert keep[("AveryDennison", "Customer Service Officer")]
    assert keep[("Grab", "Partner Acquisition & Engagement Associate")]
    # Rejected: intern type/title, mid-senior/executive levels, senior title, contract without full-time hours, stale
    assert not keep[("BoschGroup", "Sales Order Management Intern")]
    assert not keep[("BoschGroup", "Trade Marketing Manager")]
    assert not keep[("AveryDennison", "Tax Assistant Manager")]
    assert not keep[("Grab", "Intern [GIP] - Marketing (Batam)")]
    assert not keep[("Grab", "Senior Software Engineer, iOS - Consumer Experience")]
    assert not keep[("Grab", "Large Area Associate (Contract)")]
    assert not keep[("Alodokter", "Android Engineer - Freshgraduate")]  # released 2021


def test_smartrecruiters_item_with_detail_maps_to_job() -> None:
    item = _sr_item("BoschGroup", "744000164485019")
    detail = SR_FIXTURE["details"]["BoschGroup/744000164485019"]
    job = smartrecruiters_item_to_job(BOSCH, item, detail=detail, now=NOW)
    assert job is not None
    assert job.source == "smartrecruiters:boschgroup"
    assert job.company == "Bosch"
    assert job.location == "Bekasi, Indonesia"
    assert job.country == "Indonesia"
    assert job.apply_url.startswith("https://jobs.smartrecruiters.com/BoschGroup/744000164485019")
    assert "1-2 years experience in Quality Management" in job.description_text
    assert "<li>" not in job.description_text
    assert job.posted_at == datetime(2026, 12, 1, 6, 46, 19, 318000, tzinfo=timezone.utc)


def test_smartrecruiters_detail_with_3yoe_is_rejected() -> None:
    item = _sr_item("AveryDennison", "744000153670829")
    detail = SR_FIXTURE["details"]["AveryDennison/744000153670829"]
    assert smartrecruiters_item_to_job(AVERY, item, detail=detail, now=NOW) is None


def test_smartrecruiters_without_detail_uses_fallback_url() -> None:
    item = _sr_item("BoschGroup", "744000164485019")
    job = smartrecruiters_item_to_job(BOSCH, item, detail=None, now=NOW)
    assert job is not None
    assert job.apply_url == "https://jobs.smartrecruiters.com/BoschGroup/744000164485019"


def test_smartrecruiters_fetch_concurrent_with_mock_transport() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/companies/BoschGroup/postings":
            assert request.url.params["country"] == "id"
            return httpx.Response(200, json=SR_FIXTURE["lists"]["BoschGroup"])
        if path == "/v1/companies/BoschGroup/postings/744000164485019":
            return httpx.Response(200, json=SR_FIXTURE["details"]["BoschGroup/744000164485019"])
        if path == "/v1/companies/Broken/postings":
            return httpx.Response(500, text="oops")
        return httpx.Response(404, json={})

    jobs = _run(
        fetch_smartrecruiters_id_jobs(
            [BOSCH, SmartRecruitersBoard("Broken", "Broken Co")],
            max_age_days=0,  # fixture dates age; the stale gate is covered by the list-gate test
            transport=httpx.MockTransport(handler),
        )
    )
    assert [j.title for j in jobs] == ["Quality Management Officer"]
    assert "1-2 years experience" in jobs[0].description_text  # came from the detail call


# ── Pipeline cooldown gating ──────────────────────────────────────────────


def test_mark_source_run_anchors_cooldown_without_jobs(tmp_path) -> None:
    db = Database(tmp_path / "runs.db")
    assert db.get_last_source_seen_at("jooble:") is None
    db.mark_source_run("jooble:", when=NOW)
    assert db.get_last_source_seen_at("jooble:") == NOW
    db.mark_source_run("jooble:", when=NOW + timedelta(hours=1))
    assert db.get_last_source_seen_at("jooble:") == NOW + timedelta(hours=1)
    # A newer job row wins over an older recorded run
    db.mark_source_run("fantastic:", when=NOW - timedelta(days=3))
    db.upsert_job(
        Job(
            external_id="f-1",
            source="fantastic:greenhouse",
            title="Graduate Engineer",
            company="PT X",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://example.com/f1",
        )
    )
    assert db.get_last_source_seen_at("fantastic:") > NOW - timedelta(days=3)


def test_quota_gates_missing_keys_never_run(tmp_path) -> None:
    db = Database(tmp_path / "gates.db")
    gates = pipeline.quota_source_gates(db, _settings(), now=NOW)
    assert gates == {"jsearch:": False, "activejobs:": False, "fantastic:": False, "jooble:": False}


def test_quota_gates_respect_each_interval(tmp_path) -> None:
    db = Database(tmp_path / "gates.db")
    cfg_default = _settings(rapidapi_key="rk", fantastic_jobs_api_key="fk", jooble_api_key="jk")
    assert pipeline.quota_source_gates(db, cfg_default, now=NOW)["jooble:"] is False

    cfg = _settings(rapidapi_key="rk", fantastic_jobs_api_key="fk", jooble_api_key="jk", jooble_enabled=True)
    assert all(pipeline.quota_source_gates(db, cfg, now=NOW).values())

    for prefix in ("jsearch:", "activejobs:", "fantastic:", "jooble:"):
        db.mark_source_run(prefix, when=NOW - timedelta(hours=13))
    gates = pipeline.quota_source_gates(db, cfg, now=NOW)
    assert gates["fantastic:"] and gates["jooble:"]  # 12h cooldowns passed
    assert not gates["activejobs:"] and not gates["jsearch:"]  # 24h cooldowns active

    disabled = _settings(rapidapi_key="rk", active_jobs_enabled=False)
    assert pipeline.quota_source_gates(db, disabled, now=NOW + timedelta(days=2))["activejobs:"] is False


def test_run_ingestion_passes_gates_and_marks_runs(tmp_path, monkeypatch) -> None:
    db = Database(tmp_path / "pipe.db")
    cfg = _settings(rapidapi_key="", fantastic_jobs_api_key="fk", jooble_api_key="jk", jooble_enabled=True)
    captured: dict = {}

    async def fake_fetch(**kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(pipeline, "fetch_all_live_ats_jobs", fake_fetch)

    class _AI:
        def embed_batch(self, texts):
            return [[0.0] for _ in texts]

    _run(pipeline.run_ingestion(db, _AI(), include_seed=False, include_live_ats=True, settings=cfg))
    assert captured["include_fantastic"] and captured["include_jooble"]
    assert not captured["include_active_jobs"] and not captured["include_jsearch"]
    # Both keyed sources were anchored even though they returned no jobs...
    assert db.get_last_source_seen_at("fantastic:") is not None
    assert db.get_last_source_seen_at("jooble:") is not None
    assert db.get_last_source_seen_at("activejobs:") is None

    # ...so an immediate restart skips them.
    captured.clear()
    _run(pipeline.run_ingestion(db, _AI(), include_seed=False, include_live_ats=True, settings=cfg))
    assert not captured["include_fantastic"] and not captured["include_jooble"]


def test_fetch_all_live_isolates_new_source_errors(monkeypatch) -> None:
    """A crashing new source must not take down the rest of the batch."""
    import app.ingestion.ats as ats
    import app.ingestion.fantastic_jobs as fj
    import app.ingestion.smartrecruiters as sr

    async def empty(*a, **k):
        return []

    async def boom(*a, **k):
        raise RuntimeError("source exploded")

    async def one_job(*a, **k):
        return [fantastic_item_to_job(_ft_item())]

    for name in (
        "fetch_greenhouse_jobs", "fetch_lever_jobs", "fetch_ashby_jobs", "fetch_jobicy_apac_jobs",
        "fetch_remotive_apac_jobs", "fetch_adzuna_sg_jobs", "fetch_jsearch_sea_jobs",
    ):
        monkeypatch.setattr(ats, name, empty)
    import app.ingestion.campus_boards as cb
    import app.ingestion.id_boards as idb
    import app.ingestion.id_portals as idp
    import app.ingestion.karirhub as kh
    import app.ingestion.workday as wd

    monkeypatch.setattr(cb, "fetch_cdc_uns_jobs", empty)
    monkeypatch.setattr(idb, "fetch_kalibrr_id_jobs", empty)
    monkeypatch.setattr(idb, "fetch_dealls_id_jobs", empty)
    monkeypatch.setattr(idp, "fetch_loker_id_jobs", empty)
    monkeypatch.setattr(idp, "fetch_lokerjogja_jobs", empty)
    monkeypatch.setattr(idp, "fetch_wp_id_portal_jobs", empty)
    monkeypatch.setattr(kh, "fetch_karirhub_id_jobs", empty)
    monkeypatch.setattr(wd, "fetch_workday_id_jobs", empty)
    monkeypatch.setattr(sr, "fetch_smartrecruiters_id_jobs", boom)
    monkeypatch.setattr(fj, "fetch_fantastic_jobs_id", one_job)

    jobs = _run(ats.fetch_all_live_ats_jobs(settings=_settings(), include_jsearch=False, include_fantastic=True))
    assert len(jobs) == 1 and jobs[0].source == "fantastic:greenhouse"


def test_delete_unmatched_jobs_by_source_prefix_preserves_matched(tmp_path) -> None:
    db = Database(tmp_path / "prune_jooble.db")
    user, _ = db.get_or_create_user("1", name="Azmi")
    j_unmatched, _ = db.upsert_job(
        Job(
            external_id="jb-1",
            source="jooble:id",
            title="Junior Analyst",
            company="PT Satu",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://id.jooble.org/desc/1",
        )
    )
    j_matched, _ = db.upsert_job(
        Job(
            external_id="jb-2",
            source="jooble:id",
            title="Junior Data",
            company="PT Dua",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://id.jooble.org/desc/2",
        )
    )
    j_other, _ = db.upsert_job(
        Job(
            external_id="kl-1",
            source="kalibrr:id",
            title="Process Engineer",
            company="PT Tiga",
            location="Jakarta",
            country="Indonesia",
            apply_url="https://www.kalibrr.com/c/tiga/jobs/1/x",
        )
    )
    assert j_unmatched.id and j_matched.id and j_other.id
    db.create_match(user.id, j_matched.id, 0.85, ["fit"])

    deleted = db.delete_unmatched_jobs_by_source_prefix("jooble:")
    assert deleted == 1
    assert db.get_job(j_unmatched.id) is None
    assert db.get_job(j_matched.id) is not None
    assert db.get_job(j_other.id) is not None
