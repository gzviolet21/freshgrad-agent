from __future__ import annotations

from datetime import datetime, timezone
import asyncio
import httpx

from app.ingestion.indeed import (
    INDEED_SOURCE_PREFIX,
    fetch_indeed_id_jobs,
    indeed_item_to_job,
    indeed_rotating_position,
)


def _sample_indeed_item(**overrides):
    base = {
        "id": "a1b2c3d4e5f6",
        "positionName": "Management Trainee - Supply Chain",
        "company": "PT Unilever Indonesia Tbk",
        "location": "Tangerang, Banten",
        "salary": "Rp 8.000.000 - Rp 10.000.000 per bulan",
        "jobType": ["Full-time"],
        "description": "Open for fresh graduates S1 Industrial/Chemical Engineering, 0-2 years experience. Hybrid WFO.",
        "postingDateParsed": "2026-12-09T06:00:00.000Z",
        "url": "https://id.indeed.com/viewjob?jk=a1b2c3d4e5f6",
        "externalApplyLink": "https://careers.unilever.com/job/tangerang/mt/123",
        "isExpired": False,
    }
    base.update(overrides)
    return base


def test_indeed_item_to_job_promotes_external_apply_link() -> None:
    job = indeed_item_to_job(_sample_indeed_item())
    assert job is not None
    assert job.source == f"{INDEED_SOURCE_PREFIX}id"
    assert job.external_id == "a1b2c3d4e5f6"
    assert job.apply_url == "https://careers.unilever.com/job/tangerang/mt/123"
    assert job.source_url == "https://id.indeed.com/viewjob?jk=a1b2c3d4e5f6"
    assert job.work_mode == "hybrid"
    assert job.fresh_grad_hint is True
    assert job.posted_at is not None


def test_indeed_item_to_job_filters_intern_senior_expired_and_parttime() -> None:
    assert indeed_item_to_job(_sample_indeed_item(isExpired=True)) is None
    assert indeed_item_to_job(_sample_indeed_item(positionName="Finance Intern / Magang")) is None
    assert indeed_item_to_job(_sample_indeed_item(positionName="Senior Operations Manager")) is None
    assert indeed_item_to_job(_sample_indeed_item(jobType=["Part-time"])) is None
    assert indeed_item_to_job(
        _sample_indeed_item(positionName="Finance Staff", description="Minimal 4 tahun pengalaman.")
    ) is None


def test_fetch_indeed_id_jobs_normalizes_and_dedupes() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("token") == "apify-tok"
        return httpx.Response(
            200,
            json=[
                _sample_indeed_item(id="job1"),
                _sample_indeed_item(id="job1"),
                _sample_indeed_item(id="job2", positionName="Senior Director"),
            ],
        )

    jobs = asyncio.run(
        fetch_indeed_id_jobs(
            api_token="apify-tok",
            transport=httpx.MockTransport(handler),
        )
    )
    assert [j.external_id for j in jobs] == ["job1"]


def test_indeed_rotating_position_varies_by_8h_slot() -> None:
    t0 = datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
    assert indeed_rotating_position(now=t0) != indeed_rotating_position(now=t1)

