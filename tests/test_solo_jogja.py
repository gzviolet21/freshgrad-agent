"""Tests for Solo (Soloraya) & Jogja (DIY) supply coverage, location matching, and UI."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.ai.matcher import _location_matches
from app.channels.telegram_bot import _NO_VISA_LOCATIONS, _location_keyboard
from app.ingestion.dedup import normalize_city
from app.ingestion.id_boards import DEFAULT_KALIBRR_QUERIES
from app.ingestion.jooble import DEFAULT_JOOBLE_KEYWORDS, DEFAULT_JOOBLE_LOCATIONS
from app.ingestion.karirhub import DEFAULT_KARIRHUB_REGION_KEYWORDS, city_tier
from app.ingestion.source_utils import is_indonesia_location
from app.models import Job, User


def _job(location: str, country: str = "Indonesia") -> Job:
    return Job(
        external_id="sj-1",
        source="karirhub:id",
        title="Process Engineer",
        company="PT Soloraya",
        location=location,
        country=country,
        apply_url="https://example.com/sj-1",
    )


def _user(locations: list[str]) -> User:
    return User(
        id=1,
        channel_user_id="1",
        name="Azmi",
        target_locations=locations,
        created_at=datetime.now(timezone.utc),
    )


@pytest.mark.parametrize(
    "city",
    [
        "KOTA YOGYAKARTA",
        "KAB. SLEMAN",
        "KAB. BANTUL",
        "KOTA SURAKARTA",
        "KAB. SUKOHARJO",
        "KAB. KARANGANYAR",
        "KAB. BOYOLALI",
        "KAB. KLATEN",
    ],
)
def test_karirhub_recognizes_soloraya_and_diy_cities(city: str) -> None:
    assert city_tier(city) == 1


def test_supply_queries_cover_solo_jogja_within_jooble_free_cap() -> None:
    assert "Yogyakarta" in DEFAULT_KARIRHUB_REGION_KEYWORDS
    assert "Surakarta" in DEFAULT_KARIRHUB_REGION_KEYWORDS
    assert "Solo" in DEFAULT_KARIRHUB_REGION_KEYWORDS

    assert "Yogyakarta" in DEFAULT_JOOBLE_LOCATIONS
    assert "Surakarta" in DEFAULT_JOOBLE_LOCATIONS
    # 2 runs/day at 12h interval must stay within Jooble's 100 req/day free limit.
    assert len(DEFAULT_JOOBLE_LOCATIONS) * len(DEFAULT_JOOBLE_KEYWORDS) * 2 <= 100

    assert "yogyakarta" in DEFAULT_KALIBRR_QUERIES
    assert "solo" in DEFAULT_KALIBRR_QUERIES


@pytest.mark.parametrize(
    "loc",
    [
        "Surakarta, Jawa Tengah",
        "Solo, Indonesia",
        "Sukoharjo",
        "Karanganyar, Central Java",
        "Boyolali",
        "Klaten",
        "Yogyakarta, DIY",
        "Sleman, Yogyakarta",
        "Bantul, DIY",
    ],
)
def test_matcher_and_source_utils_accept_solo_jogja(loc: str) -> None:
    assert is_indonesia_location(loc)
    job = _job(loc)
    assert _location_matches(_user(["Solo/Jogja"]), job)
    assert _location_matches(_user(["Indonesia"]), job)


def test_solo_jogja_filter_excludes_jakarta() -> None:
    jakarta_job = _job("Jakarta Selatan, DKI Jakarta")
    assert not _location_matches(_user(["Solo/Jogja"]), jakarta_job)
    assert _location_matches(_user(["Indonesia"]), jakarta_job)


def test_dedup_normalizes_solo_and_jogja_cities() -> None:
    assert normalize_city("Surakarta, Jawa Tengah") == "surakarta"
    assert normalize_city("Sukoharjo, Solo") == "surakarta"
    assert normalize_city("Sleman, DIY") == "yogyakarta"
    assert normalize_city("Bantul, Yogyakarta") == "yogyakarta"


def test_location_keyboard_includes_solo_jogja_and_skips_visa() -> None:
    for lang in ("en", "id"):
        kb = _location_keyboard(lang)
        callbacks = [b.callback_data for row in kb.inline_keyboard for b in row]
        labels = [b.text for row in kb.inline_keyboard for b in row]
        assert "loc:Solo/Jogja" in callbacks
        assert "🏛️ Solo / Jogja" in labels
    assert "solo/jogja" in _NO_VISA_LOCATIONS
