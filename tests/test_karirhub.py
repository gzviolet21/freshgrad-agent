"""Offline tests for the Karirhub (Kemnaker RI) normalizer + fetcher.

`tests/fixtures/karirhub_payloads.json` holds real `industrial-vacancies` list items and
matching `/vacancies/{id}` detail payloads captured on 2026-12-06 (employer blocks trimmed).
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from app.ingestion import karirhub
from app.ingestion.karirhub import (
    _clean_city,
    city_tier,
    karirhub_item_to_job,
    karirhub_list_prefilter,
    karirhub_web_url,
)

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "karirhub_payloads.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 6, 3, 0, tzinfo=timezone.utc)

ID_PEMASARAN = "cce198fe-34e2-4f8d-b985-7c8a8f6ba111"  # S1, Jakarta Barat, Rp 5–20jt
ID_TEKNIK = "09e73d83-aaa4-42f5-abd3-bce953b3c2cc"  # S1, Kab. Tangerang, 1 YOE, Rp 3–5jt
ID_TUTOR = "e52243ea-63a6-4498-a255-e4c162656012"  # Diploma, Depok
ID_ADMIN_SMA = "7207e170-9766-4b65-b9fb-5ed7986a2bef"  # SMA-only
ID_SALES_SMK = "f42741bb-8cee-4e35-aaf1-84e7e5b0a4de"  # SMK-only
ID_TRANSLATOR = "aa8a4e4c-5b12-4fbd-89b1-9380fdc345e7"  # min_year_experience = 4
ID_MANAGER = "9c4d3b57-b1dd-4a60-8334-84e4139e1e0a"  # Manager, "Minimum 3–5 years"


def _list_item(vacancy_id: str) -> dict:
    return next(x for x in FIXTURE["list"] if x["id"] == vacancy_id)


def _by_title(title: str) -> dict:
    return next(x for x in FIXTURE["list"] if x["title"] == title)


def _enriched(vacancy_id: str) -> dict:
    return {**_list_item(vacancy_id), "detail": FIXTURE["details"][vacancy_id]}


# --------------------------------------------------------------------------- accepted roles


def test_jakarta_s1_role_normalizes_with_salary_deadline_and_url():
    job = karirhub_item_to_job(_enriched(ID_PEMASARAN), now=NOW)
    assert job is not None
    assert job.source == "karirhub:id"
    assert job.external_id == ID_PEMASARAN
    assert job.title == "Spesialis Pemasaran"
    assert job.location == "Jakarta Barat, DKI Jakarta"
    assert job.country == "Indonesia"
    assert job.salary_text == "Rp 5.000.000 – Rp 20.000.000/month"
    assert job.deadline_at == datetime.fromtimestamp(_list_item(ID_PEMASARAN)["expires_at"], tz=timezone.utc)
    assert job.deadline_at > NOW
    assert job.apply_url == (
        f"https://karirhub.kemnaker.go.id/lowongan-dalam-negeri/lowongan/spesialis-pemasaran-{ID_PEMASARAN}"
    )
    assert "Kualifikasi:" in job.description_text
    assert "Sarjana (S1)" in job.description_text
    assert "<p>" not in job.description_text
    # No stated experience requirement on an S1 role → board-level fresh-grad hint.
    assert job.fresh_grad_hint is True
    assert job.min_yoe == 0 and job.max_yoe <= 2


def test_tangerang_s1_role_with_one_year_keeps_structured_yoe():
    job = karirhub_item_to_job(_enriched(ID_TEKNIK), now=NOW)
    assert job is not None
    assert job.location == "Tangerang, Banten"
    assert job.salary_text == "Rp 3.000.000 – Rp 5.000.000/month"
    assert job.min_yoe == 1 and job.max_yoe == 2
    assert job.fresh_grad_hint is False
    assert "Pengalaman minimal: 1 tahun" in job.description_text


def test_depok_diploma_role_is_kept_without_salary():
    job = karirhub_item_to_job(_enriched(ID_TUTOR), now=NOW)
    assert job is not None
    assert job.location.startswith("Depok")
    assert job.salary_text == ""
    assert "Diploma (D3/D4)" in job.description_text


def test_board_skills_are_carried_into_skills_required():
    item = _enriched(ID_PEMASARAN)
    item["skills"] = ["Digital Marketing", "Content Strategy"]
    job = karirhub_item_to_job(item, now=NOW)
    assert job is not None
    assert job.skills_required[:2] == ["Digital Marketing", "Content Strategy"]
    assert len({s.lower() for s in job.skills_required}) == len(job.skills_required)


def test_list_only_item_still_maps_when_detail_missing():
    job = karirhub_item_to_job(_list_item(ID_TEKNIK), now=NOW)
    assert job is not None
    assert job.fresh_grad_hint is False  # no detail → no evidence for the hint
    assert job.max_yoe == 2


# --------------------------------------------------------------------------- rejected roles


@pytest.mark.parametrize("vacancy_id", [ID_ADMIN_SMA, ID_SALES_SMK])
def test_sma_smk_only_roles_are_rejected(vacancy_id):
    assert karirhub_item_to_job(_enriched(vacancy_id), now=NOW) is None
    assert karirhub_list_prefilter(_list_item(vacancy_id), NOW) is False


def test_structured_yoe_above_two_is_rejected_even_if_open_to_fresh_grads():
    item = _enriched(ID_TRANSLATOR)
    assert item["detail"]["min_year_experience"] == 4
    assert karirhub_list_prefilter(item, NOW) is True  # only the detail reveals it
    assert karirhub_item_to_job(item, now=NOW) is None


def test_manager_title_is_rejected():
    assert karirhub_item_to_job(_enriched(ID_MANAGER), now=NOW) is None


def test_text_yoe_above_two_is_rejected_when_structured_field_is_null():
    item = _enriched(ID_PEMASARAN)
    item["detail"] = {**item["detail"], "qualification": "<li>Pengalaman minimal 3 tahun di bidang pemasaran</li>"}
    assert item["detail"]["min_year_experience"] is None
    assert karirhub_item_to_job(item, now=NOW) is None


@pytest.mark.parametrize("title", ["Project Assistant", "Architectural Intern"])
def test_contract_and_internship_types_are_rejected(title):
    item = _by_title(title)
    assert item["job_type_name"] in {"Contract", "Internship"}
    assert karirhub_item_to_job(item, now=NOW) is None


def test_expired_posting_is_rejected():
    item = _by_title("Advertiser (Multikanal)")  # expired 2026-09-07 but still listed
    assert item["job_type_name"] == "Full time"
    assert karirhub_item_to_job(item, now=NOW) is None


def test_non_major_city_is_rejected():
    item = _by_title("Product Specialist")
    assert item["city_name"] == "KOTA SURAKARTA"
    # Surakarta (Solo) is now a supported Soloraya city.
    assert karirhub_item_to_job(item, now=NOW) is not None
    # Non-major rural regencies remain filtered out.
    rural = {**item, "city_name": "KAB. GROBOGAN"}
    assert karirhub_item_to_job(rural, now=NOW) is None


def test_closed_status_or_zero_quota_is_rejected():
    item = _enriched(ID_TEKNIK)
    item["detail"] = {**item["detail"], "status": "closed"}
    assert karirhub_item_to_job(item, now=NOW) is None
    item = {**_list_item(ID_TEKNIK), "available_quota": 0}
    assert karirhub_item_to_job(item, now=NOW) is None


def test_unknown_education_needs_degree_mention_in_jd():
    item = _enriched(ID_TEKNIK)
    item["education_id"] = None
    item["detail"] = {**item["detail"], "min_education": None, "qualification": "Jujur dan disiplin"}
    assert karirhub_item_to_job(item, now=NOW) is None
    item["detail"]["qualification"] = "Pendidikan minimal D3/S1 Teknik"
    assert karirhub_item_to_job(item, now=NOW) is not None


@pytest.mark.parametrize("title", ["Operator Produksi", "Driver", "Crew Outlet", "Senior Accountant", "Sales Supervisor"])
def test_manual_and_senior_titles_are_prefiltered(title):
    item = {**_list_item(ID_TEKNIK), "title": title}
    assert karirhub_list_prefilter(item, NOW) is False


# --------------------------------------------------------------------------- helpers


def test_double_encoded_entities_are_decoded():
    item = {**_enriched(ID_TEKNIK), "company_name": "Bariklana Catering &amp;amp; Aqiqah", "title": "Staf  R&amp;D"}
    job = karirhub_item_to_job(item, now=NOW)
    assert job is not None
    assert job.company == "Bariklana Catering & Aqiqah"
    assert job.title == "Staf R&D"


def test_city_helpers():
    assert _clean_city("KOTA ADM. JAKARTA TIMUR") == "Jakarta Timur"
    assert _clean_city("KAB. BEKASI") == "Bekasi"
    assert city_tier("KOTA DEPOK") == 0
    assert city_tier("KOTA BANDUNG") == 1
    assert city_tier("KAB. GROBOGAN") == 2
    assert karirhub_web_url("abc", "Staff Finance & Accounting (S1)") == (
        "https://karirhub.kemnaker.go.id/lowongan-dalam-negeri/lowongan/staff-finance-accounting-s1-abc"
    )


# --------------------------------------------------------------------------- fetcher


def test_fetch_karirhub_id_jobs_with_mock_transport(monkeypatch):
    # Pin "now" so fixture expiry dates stay valid regardless of when tests run.
    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(karirhub, "datetime", _FixedDatetime)

    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        if request.url.path.endswith("/industrial-vacancies"):
            page = int(request.url.params["page"])
            return httpx.Response(200, json={"data": FIXTURE["list"] if page == 1 else []})
        vacancy_id = request.url.path.rsplit("/", 1)[-1]
        if vacancy_id in FIXTURE["details"]:
            return httpx.Response(200, json={"data": FIXTURE["details"][vacancy_id]})
        return httpx.Response(404, json={"error": {"code": 404}})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        karirhub.httpx,
        "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )

    jobs = asyncio.run(karirhub.fetch_karirhub_id_jobs(max_pages=2, page_size=50, region_keywords=()))

    ids = [j.external_id for j in jobs]
    surakarta_id = _by_title("Product Specialist")["id"]
    assert set(ids) == {ID_PEMASARAN, ID_TEKNIK, ID_TUTOR, surakarta_id}
    assert all(j.source == "karirhub:id" for j in jobs)
    # Detail requests are only spent on prefiltered candidates (not on SMA/expired/contract).
    detail_calls = {p.rsplit("/", 1)[-1] for p in requested if "/vacancies/" in p}
    assert ID_ADMIN_SMA not in detail_calls and ID_SALES_SMK not in detail_calls
    assert ID_TRANSLATOR in detail_calls
    assert sum(1 for p in requested if p.endswith("/industrial-vacancies")) == 2
