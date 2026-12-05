from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.ingestion.workday import (
    DEFAULT_WORKDAY_BOARDS,
    WorkdayBoard,
    parse_workday_posted_on,
    workday_item_to_job,
)


NOW = datetime(2026, 12, 6, 3, 0, tzinfo=timezone.utc)
BOARD = WorkdayBoard(
    "dow",
    "Dow",
    "wd1",
    "dow",
    "ExternalCareers",
    "Global materials science & chemical engineering",
)


def test_parse_workday_posted_on() -> None:
    assert parse_workday_posted_on("Posted Today", now=NOW) == NOW
    assert parse_workday_posted_on("Posted Yesterday", now=NOW) == NOW - timedelta(days=1)
    assert parse_workday_posted_on("Posted 5 Days Ago", now=NOW) == NOW - timedelta(days=5)
    assert parse_workday_posted_on("Posted 30+ Days Ago", now=NOW) == NOW - timedelta(days=30)
    assert parse_workday_posted_on("", now=NOW) is None


def test_workday_item_normalizes_indonesia_and_detail() -> None:
    item = {
        "title": "Graduate Process Engineer",
        "externalPath": "/job/Jakarta-IDN/Graduate-Process-Engineer_R2055001",
        "locationsText": "2 Locations",
        "postedOn": "Posted 2 Days Ago",
        "bulletFields": ["R2055001"],
    }
    detail = {
        "jobPostingInfo": {
            "jobReqId": "R2055001",
            "location": "Cikarang, Indonesia",
            "additionalLocations": ["Jakarta (IDN)"],
            "postedOn": "Posted 2 Days Ago",
            "externalUrl": "https://dow.wd1.myworkdayjobs.com/ExternalCareers/job/Jakarta-IDN/Graduate-Process-Engineer_R2055001",
            "jobDescription": "<p>Open to fresh graduates in Chemical Engineering (0-1 years experience).</p>",
        }
    }
    job = workday_item_to_job(BOARD, item, detail=detail, now=NOW)
    assert job is not None
    assert job.source == "workday:dow"
    assert job.company == "Dow"
    assert job.country == "Indonesia"
    assert job.location == "Cikarang, Indonesia"
    assert job.posted_at == NOW - timedelta(days=2)
    assert "Chemical Engineering" in job.description_text
    assert job.apply_url.startswith("https://dow.wd1.myworkdayjobs.com/")


def test_workday_rejects_non_indonesia_intern_and_senior() -> None:
    non_id = {
        "title": "Graduate Process Engineer",
        "externalPath": "/job/Texas/Grad_1",
        "locationsText": "Houston, TX, USA",
        "postedOn": "Posted Today",
    }
    assert workday_item_to_job(BOARD, non_id, now=NOW) is None

    intern = {
        "title": "P&G Indonesia Management Internship - PRODUCT SUPPLY",
        "externalPath": "/job/Jakarta/Intern_1",
        "locationsText": "JAKARTA PLANT",
        "postedOn": "Posted Today",
    }
    assert workday_item_to_job(BOARD, intern, now=NOW) is None

    senior = {
        "title": "Senior TS&D Specialist",
        "externalPath": "/job/Jakarta/Sr_1",
        "locationsText": "Jakarta (IDN)",
        "postedOn": "Posted Today",
    }
    assert workday_item_to_job(BOARD, senior, now=NOW) is None
    assert len(DEFAULT_WORKDAY_BOARDS) >= 8
