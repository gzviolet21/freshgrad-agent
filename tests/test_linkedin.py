from __future__ import annotations

import asyncio
import json

import httpx

from app.ingestion.external_push import push_jobs_to_server
from app.ingestion.linkedin import (
    LinkedInCard,
    fetch_linkedin_id_jobs,
    linkedin_card_to_job,
    parse_linkedin_detail,
    parse_linkedin_search_cards,
)
from app.models import Job

_SAMPLE_SEARCH_HTML = """
<ul>
  <li>
    <div class="base-card base-search-card job-search-card" data-entity-urn="urn:li:jobPosting:410000111">
      <a class="base-card__full-link" href="https://id.linkedin.com/jobs/view/junior-data-analyst-at-pt-bank-digital-410000111"></a>
      <h3 class="base-search-card__title">Junior Data Analyst</h3>
      <h4 class="base-search-card__subtitle"><a href="#">PT Bank Digital Nusantara</a></h4>
      <span class="job-search-card__location">Jakarta, Indonesia</span>
      <span class="job-search-card__salary-info">Rp 8.000.000 - Rp 10.000.000</span>
      <time class="job-search-card__listdate" datetime="2026-12-06">1 day ago</time>
    </div>
  </li>
  <li>
    <div class="base-card base-search-card job-search-card" data-entity-urn="urn:li:jobPosting:410000222">
      <h3 class="base-search-card__title">Senior Engineering Manager</h3>
      <h4 class="base-search-card__subtitle">PT Tech Giant</h4>
      <span class="job-search-card__location">Jakarta, Indonesia</span>
    </div>
  </li>
  <li>
    <div class="base-card base-search-card job-search-card" data-entity-urn="urn:li:jobPosting:410000333">
      <h3 class="base-search-card__title">Software Engineer</h3>
      <h4 class="base-search-card__subtitle">SG Startup</h4>
      <span class="job-search-card__location">Singapore</span>
    </div>
  </li>
</ul>
"""

_SAMPLE_DETAIL_HTML = """
<div class="show-more-less-html__markup">
  <p>Open for fresh graduates S1 Computer Science / Informatics. 0-2 years experience with Python and SQL.</p>
  <p>Hybrid work arrangement in Jakarta Selatan.</p>
</div>
<ul class="description__job-criteria-list">
  <li class="description__job-criteria-item">
    <h3 class="description__job-criteria-subheader">Seniority level</h3>
    <span class="description__job-criteria-text">Entry level</span>
  </li>
  <li class="description__job-criteria-item">
    <h3 class="description__job-criteria-subheader">Employment type</h3>
    <span class="description__job-criteria-text">Full-time</span>
  </li>
  <li class="description__job-criteria-item">
    <h3 class="description__job-criteria-subheader">Industries</h3>
    <span class="description__job-criteria-text">Financial Services</span>
  </li>
</ul>
"""


def test_parse_linkedin_search_cards_and_detail() -> None:
    cards = parse_linkedin_search_cards(_SAMPLE_SEARCH_HTML)
    assert len(cards) == 3
    assert cards[0].job_id == "410000111"
    assert cards[0].title == "Junior Data Analyst"
    assert cards[0].company == "PT Bank Digital Nusantara"
    assert cards[0].location == "Jakarta, Indonesia"
    assert cards[0].salary_text == "Rp 8.000.000 - Rp 10.000.000"
    assert cards[0].posted_at_raw == "2026-12-06"

    desc, criteria = parse_linkedin_detail(_SAMPLE_DETAIL_HTML)
    assert "Python and SQL" in desc
    assert criteria["seniority level"] == "Entry level"
    assert criteria["employment type"] == "Full-time"
    assert criteria["industries"] == "Financial Services"


def test_linkedin_card_to_job_filters_non_fg_and_non_indonesia() -> None:
    desc, criteria = parse_linkedin_detail(_SAMPLE_DETAIL_HTML)
    cards = parse_linkedin_search_cards(_SAMPLE_SEARCH_HTML)

    valid = linkedin_card_to_job(cards[0], description_text=desc, criteria=criteria)
    assert valid is not None
    assert valid.source == "linkedin:id"
    assert valid.apply_url == "https://www.linkedin.com/jobs/view/410000111"
    assert valid.work_mode == "hybrid"
    assert valid.industry == "Financial Services"
    assert valid.fresh_grad_hint is True

    # Senior title & Singapore location rejected
    assert linkedin_card_to_job(cards[1]) is None
    assert linkedin_card_to_job(cards[2]) is None

    # Mid-Senior / Part-time / 4+ YOE rejected via criteria or JD
    assert linkedin_card_to_job(
        LinkedInCard(job_id="9", title="Data Analyst", company="PT X", location="Jakarta"),
        description_text="0-1 years experience",
        criteria={"seniority level": "Mid-Senior level", "employment type": "Full-time"},
    ) is None
    assert linkedin_card_to_job(
        LinkedInCard(job_id="10", title="Data Analyst", company="PT X", location="Jakarta"),
        description_text="Minimal 5 tahun pengalaman",
        criteria={"seniority level": "Entry level", "employment type": "Full-time"},
    ) is None


def test_fetch_linkedin_id_jobs_end_to_end_and_circuit_breaker() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        if "seeMoreJobPostings" in str(request.url):
            return httpx.Response(200, text=_SAMPLE_SEARCH_HTML)
        if "jobPosting/410000111" in str(request.url):
            return httpx.Response(200, text=_SAMPLE_DETAIL_HTML)
        return httpx.Response(404)

    jobs = asyncio.run(
        fetch_linkedin_id_jobs(
            queries=(("Data Analyst", "Jakarta, Indonesia"),),
            request_delay=0.0,
            transport=httpx.MockTransport(ok_handler),
        )
    )
    assert len(jobs) == 1
    assert jobs[0].external_id == "410000111"

    attempts = 0

    def blocked_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(429, text="Rate limited")

    blocked_jobs = asyncio.run(
        fetch_linkedin_id_jobs(
            queries=(("A", "Indonesia"), ("B", "Indonesia"), ("C", "Indonesia"), ("D", "Indonesia")),
            max_blocked_responses=2,
            request_delay=0.0,
            transport=httpx.MockTransport(blocked_handler),
        )
    )
    assert blocked_jobs == []
    assert attempts == 2


def test_push_jobs_to_server_chunks_and_authenticates() -> None:
    seen_batches: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer secret-tok"
        body = json.loads(request.content.decode("utf-8"))
        seen_batches.append(body)
        n = len(body["jobs"])
        return httpx.Response(
            200,
            json={"fetched": n, "accepted_fresh_grad": n, "inserted": n, "updated": 0},
        )

    jobs = [
        Job(
            external_id=f"li-{i}",
            source="linkedin:id",
            title="Junior Analyst",
            company="PT Sample",
            location="Jakarta",
            country="Indonesia",
            apply_url=f"https://www.linkedin.com/jobs/view/{i}",
        )
        for i in range(3)
    ]

    totals = asyncio.run(
        push_jobs_to_server(
            "https://sharelok.example.com",
            "secret-tok",
            jobs,
            source_prefix="linkedin:",
            batch_size=2,
            transport=httpx.MockTransport(handler),
        )
    )
    assert len(seen_batches) == 2
    assert seen_batches[0]["source_prefix"] == "linkedin:"
    assert seen_batches[1]["source_prefix"] == ""
    assert totals == {"fetched": 3, "accepted_fresh_grad": 3, "inserted": 3, "updated": 0}


def test_fetch_linkedin_skips_cards_without_detail_unless_explicit_fg() -> None:
    search_html = """
    <ul>
      <li>
        <div class="base-card base-search-card job-search-card" data-entity-urn="urn:li:jobPosting:410000888">
          <h3 class="base-search-card__title">Account Executive</h3>
          <h4 class="base-search-card__subtitle">PT Unverified</h4>
          <span class="job-search-card__location">Jakarta, Indonesia</span>
        </div>
      </li>
      <li>
        <div class="base-card base-search-card job-search-card" data-entity-urn="urn:li:jobPosting:410000999">
          <h3 class="base-search-card__title">Management Trainee Operations</h3>
          <h4 class="base-search-card__subtitle">PT Terpercaya</h4>
          <span class="job-search-card__location">Jakarta, Indonesia</span>
        </div>
      </li>
    </ul>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if "seeMoreJobPostings" in str(request.url):
            return httpx.Response(200, text=search_html)
        return httpx.Response(404)

    jobs = asyncio.run(
        fetch_linkedin_id_jobs(
            queries=(("Operations", "Jakarta, Indonesia"),),
            fetch_details=True,
            request_delay=0.0,
            transport=httpx.MockTransport(handler),
        )
    )
    assert [j.external_id for j in jobs] == ["410000999"]

