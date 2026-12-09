from __future__ import annotations

from datetime import datetime, timezone
import asyncio
import httpx

from app.ingestion.jobstreet import (
    JOBSTREET_SOURCE_PREFIX,
    fetch_jobstreet_apify_jobs,
    fetch_jobstreet_id_jobs,
    jobstreet_item_to_job,
    jobstreet_queries_with_demand,
    jobstreet_rotating_locations,
)


def _sample_item(**overrides):
    base = {
        "id": "81234567",
        "title": "Management Trainee - Operations",
        "companyName": "PT Astra Agro Lestari Tbk",
        "advertiser": {"id": "1234", "description": "PT Astra Agro Lestari Tbk"},
        "locations": [{"label": "Jakarta Selatan, Jakarta Raya", "countryCode": "ID"}],
        "listingDate": "2026-12-06T03:00:00Z",
        "salaryLabel": "Rp 7.000.000 - Rp 9.000.000",
        "workTypes": ["Full time"],
        "workArrangements": {"data": [{"label": {"text": "Hybrid"}}]},
        "classifications": [
            {
                "classification": {"description": "Manufacturing, Transport & Logistics"},
                "subclassification": {"description": "Management"},
            }
        ],
        "teaser": "Open for fresh graduates S1 Engineering or Management with max 1 year experience.",
        "bulletPoints": [
            "Competitive salary and BPJS",
            "Structured 12-month rotation program",
        ],
    }
    base.update(overrides)
    return base


def test_jobstreet_item_to_job_normalizes_valid_fresh_grad() -> None:
    job = jobstreet_item_to_job(_sample_item())
    assert job is not None
    assert job.source == f"{JOBSTREET_SOURCE_PREFIX}id"
    assert job.external_id == "81234567"
    assert job.country == "Indonesia"
    assert job.location == "Jakarta Selatan, Jakarta Raya"
    assert job.work_mode == "hybrid"
    assert job.is_remote is False
    assert job.salary_text == "Rp 7.000.000 - Rp 9.000.000"
    assert job.apply_url == "https://id.jobstreet.com/id/job/81234567"
    assert job.industry == "Manufacturing, Transport & Logistics"
    assert job.fresh_grad_hint is True
    assert job.posted_at is not None


def test_jobstreet_item_to_job_rejects_senior_intern_parttime_and_high_yoe() -> None:
    assert jobstreet_item_to_job(_sample_item(title="Senior Finance Manager")) is None
    assert jobstreet_item_to_job(_sample_item(title="Accounting Intern / Magang")) is None
    assert jobstreet_item_to_job(_sample_item(workTypes=["Part time"])) is None
    assert jobstreet_item_to_job(_sample_item(workTypes=["Contract/Temp"])) is None
    assert jobstreet_item_to_job(
        _sample_item(
            title="Finance Staff",
            teaser="Pengalaman minimal 4 tahun di bidang akuntansi.",
            bulletPoints=[],
        )
    ) is None


def test_jobstreet_item_to_job_rejects_non_indonesia_location() -> None:
    item = _sample_item(
        locations=[{"label": "Kuala Lumpur, Malaysia", "countryCode": "MY"}],
    )
    assert jobstreet_item_to_job(item) is None


def test_fetch_jobstreet_id_jobs_dedupes_across_locations_and_pages() -> None:
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        where = request.url.params.get("where", "")
        page = request.url.params.get("page", "1")
        calls.append((where, page))
        if where == "Jakarta":
            items = [
                _sample_item(id="1001", title="Junior Data Analyst"),
                _sample_item(id="1002", title="Senior Engineering Manager"),
            ]
        else:
            # Duplicate 1001 plus one new Bekasi role
            items = [
                _sample_item(id="1001", title="Junior Data Analyst"),
                _sample_item(
                    id="1003",
                    title="Supply Chain Staff",
                    locations=[{"label": "Bekasi, Jawa Barat", "countryCode": "ID"}],
                ),
            ]
        return httpx.Response(200, json={"data": items, "totalCount": len(items)})

    jobs = asyncio.run(
        fetch_jobstreet_id_jobs(
            locations=("Jakarta", "Bekasi"),
            max_pages_per_location=2,
            page_size=50,
            request_delay=0.0,
            transport=httpx.MockTransport(handler),
        )
    )
    assert [j.external_id for j in jobs] == ["1001", "1003"]
    assert ("Jakarta", "1") in calls
    assert ("Bekasi", "1") in calls


def test_fetch_jobstreet_id_jobs_circuit_breaker_on_403() -> None:
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(403, text="Cloudflare challenge")

    jobs = asyncio.run(
        fetch_jobstreet_id_jobs(
            locations=("Jakarta", "Tangerang", "Bekasi", "Bandung", "Surabaya"),
            max_pages_per_location=1,
            max_blocked_responses=2,
            request_delay=0.0,
            transport=httpx.MockTransport(handler),
        )
    )
    assert jobs == []
    assert attempts == 2


def test_fetch_jobstreet_apify_jobs_normalizes_and_dedupes() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("token") == "apify-test-tok"
        return httpx.Response(
            200,
            json=[
                _sample_item(id="9001", title="Junior Process Engineer"),
                _sample_item(id="9001", title="Junior Process Engineer"),
                _sample_item(id="9002", title="Senior Plant Manager"),
            ],
        )

    jobs = asyncio.run(
        fetch_jobstreet_apify_jobs(
            "apify-test-tok",
            locations=("Jakarta",),
            transport=httpx.MockTransport(handler),
        )
    )
    assert [j.external_id for j in jobs] == ["9001"]
    assert jobs[0].source == f"{JOBSTREET_SOURCE_PREFIX}id"


def test_jobstreet_item_to_job_handles_easyapi_dict_company() -> None:
    job = jobstreet_item_to_job(
        {
            "jobId": "778899",
            "title": "Fresh Graduate Finance Staff",
            "company": {"name": "PT Bank Mandiri Tbk"},
            "location": "Jakarta Selatan",
            "url": "https://id.jobstreet.com/job/778899",
            "workType": "Full time",
            "salary": "Rp 7.000.000 - Rp 9.000.000",
            "description": "Open for fresh graduates S1 Accounting, 0-1 years experience.",
        }
    )
    assert job is not None
    assert job.external_id == "778899"
    assert job.company == "PT Bank Mandiri Tbk"
    assert job.fresh_grad_hint is True


def test_jobstreet_item_to_job_handles_blackfalcondata_schema() -> None:
    job = jobstreet_item_to_job(
        {
            "id": "77412345",
            "title": "Junior Backend Engineer",
            "company": "Tech Solutions Ltd",
            "location": "Jakarta Selatan",
            "country": "id",
            "salary": {
                "min": 8000000,
                "max": 12000000,
                "currency": "IDR",
                "text": "IDR 8,000,000 - 12,000,000 / month",
            },
            "jobType": "Full time",
            "workArrangement": "Hybrid",
            "classification": "Information & Communication Technology",
            "description": "Open for fresh graduate S1 Informatics, 0-2 years experience.",
            "postedDate": "2026-12-08T10:00:00.000Z",
            "url": "https://id.jobstreet.com/job/77412345",
        }
    )
    assert job is not None
    assert job.external_id == "77412345"
    assert job.company == "Tech Solutions Ltd"
    assert job.work_mode == "hybrid"
    assert job.salary_text == "IDR 8,000,000 - 12,000,000 / month"
    assert job.posted_at is not None


def test_jobstreet_item_to_job_handles_live_blackfalcondata_payload() -> None:
    job = jobstreet_item_to_job(
        {
            "title": "Billing Analyst Officer (Accounting Fresh Graduate)",
            "company": "PT SMART,Tbk",
            "location": "Jakarta",
            "salaryText": "Rp\u00a07.000.000 – Rp\u00a09.000.000 per month",
            "employmentType": "Full time",
            "workArrangement": "onsite",
            "category": "Accounting",
            "subCategory": "Financial Accounting & Reporting",
            "postedDate": "2026-12-04T06:38:09.106Z",
            "isExpired": False,
            "canonicalUrl": "https://id.jobstreet.com/job/96301960",
        }
    )
    assert job is not None
    assert job.external_id == "96301960"
    assert job.apply_url == "https://id.jobstreet.com/job/96301960"
    assert job.salary_text == "Rp 7.000.000 – Rp 9.000.000 per month"
    assert job.industry == "Accounting"
    assert job.fresh_grad_hint is True
    assert "Financial Accounting" in job.description_text


def test_jobstreet_rotation_and_demand_queries() -> None:
    t0 = datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 10, 16, 0, tzinfo=timezone.utc)
    s0, s1, s2 = jobstreet_rotating_locations(t0), jobstreet_rotating_locations(t1), jobstreet_rotating_locations(t2)
    assert len({s0, s1, s2}) == 3
    assert all("Jakarta" in s for s in (s0, s1, s2))
    q = jobstreet_queries_with_demand(["Chemical Engineer", "staff", "Data Scientist"])
    assert "Chemical Engineer" in q and "Data Scientist" in q
    assert q.count("staff") == 1





