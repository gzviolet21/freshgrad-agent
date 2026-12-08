"""Demand-driven supply: full live pool for the matcher, new role families, user roles fed to sources."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import httpx
from fastapi.testclient import TestClient

from app.ai import matcher as M
from app.ai.client import AIClient
from app.config import Settings
from app.db import ACTIVE_POOL_LIMIT, Database
from app.ingestion.external_push import fetch_demand_terms, linkedin_queries_with_demand
from app.ingestion.jooble import DEFAULT_JOOBLE_REQUESTS_PER_RUN, jooble_query_plan
from app.ingestion.linkedin import DEFAULT_LINKEDIN_QUERIES
from app.ingestion.source_utils import demand_search_terms
from app.models import Job, StructuredCV
from app.server import create_app

TOKEN = "demand-token-123"


def _job(i: int, title: str = "Admin Staff") -> Job:
    return Job(
        external_id=f"pool-{i}",
        source="kalibrr:id",
        title=title,
        company=f"PT Company {i}",
        location="Jakarta, Indonesia",
        country="Indonesia",
        apply_url=f"https://example.com/{i}",
        description_text="Fresh graduate welcome.",
    )


def test_matcher_pool_is_not_capped_at_600(tmp_path) -> None:
    db = Database(tmp_path / "pool.db")
    db.upsert_jobs_batch([_job(i) for i in range(650)])
    pool = db.list_unmatched_fresh_grad_jobs(user_id=-1)
    assert len(pool) == 650
    assert ACTIVE_POOL_LIMIT >= 2000


def test_new_role_families_cover_unmapped_prod_roles() -> None:
    assert M._role_families("People Development Staff") == {"hr_ld_od"}
    assert M._role_families("HR Development Staff") == {"hr_ld_od"}
    assert M._role_families("Plant Engineer") == {"plant_ops"}
    assert M._role_families("Asset Reliability Engineer") == {"plant_ops"}
    assert M._role_families("Energy Management Staff") == {"plant_ops"}
    assert M._role_families("New Product Development Staff") == {"rnd"}
    # Software reliability / cloud ops titles are not plant roles.
    assert "plant_ops" not in M._title_families("Site Reliability Engineer")
    assert "plant_ops" not in M._title_families("Cloud Operations Engineer")
    assert "plant_ops" in M._title_families("Reliability Engineer")


def test_people_development_role_matches_ld_titles_and_plant_is_adjacent_to_process() -> None:
    score, role = M._match_role(["People Development Staff"], _job(1, "Learning & Development Officer"))
    assert score == 1.0 and role == "People Development Staff"
    score, _ = M._match_role(["Junior Process Engineer"], _job(2, "Plant Engineer"))
    assert score == 0.6


def test_demand_search_terms_strip_filler_and_dedupe() -> None:
    roles = [
        "People Development Staff",
        "Junior Process Engineer",
        "Process Engineer",
        "HR Staff",
        "Management Trainee HR",
        "Quality Control Staff",
    ]
    assert demand_search_terms(roles) == [
        "People Development",
        "Process Engineer",
        "Management Trainee HR",
        "Quality Control",
    ]
    assert len(demand_search_terms([f"Role {i} Engineer" for i in range(20)], limit=8)) == 8


def test_jooble_plan_adds_demand_within_budget() -> None:
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    plain = jooble_query_plan(now)
    plan = jooble_query_plan(now, demand_keywords=["People Development", "Process Engineer"] * 4)
    assert len(plan) == len(plain) == DEFAULT_JOOBLE_REQUESTS_PER_RUN
    assert ("People Development fresh graduate", "Indonesia") in plan
    assert ("Process Engineer fresh graduate", "Indonesia") in plan
    assert sum(1 for _, loc in plan if loc == "Indonesia") == 2  # deduped


def test_linkedin_queries_with_demand_dedupes_against_defaults() -> None:
    queries = linkedin_queries_with_demand(["Management Trainee", "People Development", "Plant Engineer"])
    assert queries[: len(DEFAULT_LINKEDIN_QUERIES)] == list(DEFAULT_LINKEDIN_QUERIES)
    assert queries[len(DEFAULT_LINKEDIN_QUERIES):] == [
        ("People Development", "Indonesia"),
        ("Plant Engineer", "Indonesia"),
    ]


def test_fetch_demand_terms_reads_endpoint_and_fails_soft() -> None:
    def ok(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert request.url.path == "/api/demand"
        return httpx.Response(200, json={"roles": ["People Development", " "]})

    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    got = asyncio.run(fetch_demand_terms("https://x.test", TOKEN, transport=httpx.MockTransport(ok)))
    assert got == ["People Development"]
    assert asyncio.run(fetch_demand_terms("https://x.test", TOKEN, transport=httpx.MockTransport(down))) == []
    assert asyncio.run(fetch_demand_terms("", TOKEN)) == []


def test_api_demand_requires_admin_and_returns_role_terms_only(tmp_path) -> None:
    db = Database(tmp_path / "demand.db")
    settings = Settings(gemini_api_key="", telegram_bot_token="", admin_api_token=TOKEN)
    client = TestClient(create_app(db=db, ai=AIClient(settings), settings=settings))
    user, _ = db.get_or_create_user("42", "Someone")
    db.upsert_user_cv(
        user.id,
        "cv.pdf",
        "raw",
        StructuredCV(full_name="Someone", inferred_roles=["People Development Staff", "HR Generalist"]),
        [0.1, 0.2],
    )

    assert client.get("/api/demand").status_code == 401
    resp = client.get("/api/demand", headers={"Authorization": f"Bearer {TOKEN}"})
    assert resp.status_code == 200
    assert resp.json() == {"roles": ["HR Generalist", "People Development"]}
    assert "Someone" not in json.dumps(resp.json())
