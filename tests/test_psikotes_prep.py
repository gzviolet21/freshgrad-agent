"""Psikotes practice links to Aptly on MT / ODP / BUMN / CPNS match cards (app/channels/prep.py)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.channels.base import format_match_card_html
from app.channels.core import AgentCore, BotReply
from app.channels.prep import NUMERICAL, TIU_SKD, TKD_BUMN, psikotes_link, psikotes_test_for, psikotes_url
from app.channels.telegram_bot import _match_keyboard
from app.channels.whatsapp_bot import build_wa_payloads
from app.config import Settings
from app.models import Job, User

APTLY = "https://aptly.example.run.app"


def _job(title: str, company: str = "PT Maju Jaya", description: str = "", industry: str = "") -> Job:
    return Job(
        id=7,
        external_id="x1",
        source="test",
        title=title,
        company=company,
        location="Jakarta",
        apply_url="https://example.com/apply",
        description_text=description,
        industry=industry,
    )


def _user(channel: str = "telegram", language: str = "id") -> User:
    return User(
        id=1,
        channel=channel,
        channel_user_id="123",
        name="Sari",
        language=language,
        created_at=datetime.now(timezone.utc),
    )


@pytest.mark.parametrize(
    ("job", "expected"),
    [
        (_job("Management Trainee - Finance", "PT Unilever Indonesia"), NUMERICAL),
        (_job("Officer Development Program (ODP) Batch 2026", "Bank Central Asia"), NUMERICAL),
        (_job("Graduate Trainee Programme", "Astra International"), NUMERICAL),
        (_job("Staff Keuangan", "PT Pertamina (Persero)"), TKD_BUMN),
        (_job("Management Trainee", "PT Bank Rakyat Indonesia (Persero) Tbk"), TKD_BUMN),
        (_job("Analis Data", "Telkom Indonesia"), TKD_BUMN),
        (_job("Engineer", "PT Contoh", industry="BUMN & Government"), TKD_BUMN),
        (_job("Formasi CPNS Analis Kebijakan", "Kementerian Keuangan"), TIU_SKD),
        (_job("Admin Staff", description="Tahapan seleksi: administrasi, psikotes, interview user."), NUMERICAL),
    ],
)
def test_psikotes_test_for_matches_hiring_with_a_psikotes_stage(job: Job, expected) -> None:
    assert psikotes_test_for(job) == expected


@pytest.mark.parametrize(
    "job",
    [
        _job("Backend Engineer", "Tokopedia", "Go, Kubernetes, PostgreSQL"),
        _job("Admin Staff", "PT Maju Jaya", "Menguasai Excel, teliti."),
        # A private consultancy that lists ASN as a client sector is not a CPNS job.
        _job("Junior Consultant", "PT Konsultan Prima", "Klien kami termasuk instansi ASN dan swasta."),
    ],
)
def test_psikotes_test_for_skips_ordinary_jobs(job: Job) -> None:
    assert psikotes_test_for(job) is None


def test_psikotes_url_points_to_aptly_category_with_source_tag() -> None:
    job = _job("Staff Keuangan", "PT Pertamina (Persero)")
    assert psikotes_url(job, APTLY + "/") == f"{APTLY}/tests/tkd-bumn?src=sharelok"
    assert psikotes_link(job, APTLY, src="sharelok_web") == (f"{APTLY}/tests/tkd-bumn?src=sharelok_web", "TKD BUMN")


@pytest.mark.parametrize("base", ["", "  ", "http://localhost:3000", "https://localhost", "http://aptly.example.com"])
def test_psikotes_link_needs_a_public_https_base(base: str) -> None:
    # Telegram rejects localhost URL buttons, and an empty setting turns the feature off.
    assert psikotes_link(_job("Management Trainee"), base) == ("", "")


def test_default_settings_point_to_live_aptly() -> None:
    cfg = Settings(_env_file=None)
    assert cfg.aptly_base_url.startswith("https://")
    assert psikotes_url(_job("Management Trainee"), cfg.aptly_base_url).endswith("/tests/numerical-reasoning?src=sharelok")


def test_telegram_match_keyboard_adds_psikotes_url_button_under_apply() -> None:
    job = _job("Management Trainee", "PT Pupuk Indonesia (Persero)")
    kb = _match_keyboard(7, "https://example.com/apply", "id", prep=psikotes_link(job, APTLY))
    rows = kb.inline_keyboard
    assert rows[0][0].text == "🔗 Lamar Sekarang"
    assert rows[1][0].text == "📝 Latihan psikotes: TKD BUMN"
    assert rows[1][0].url == f"{APTLY}/tests/tkd-bumn?src=sharelok"
    # The 1-tap callback actions are unchanged.
    callbacks = [b.callback_data for row in rows for b in row if b.callback_data]
    assert callbacks == ["tailor:7", "save:7", "more:7", "skip:7"]


def test_telegram_match_keyboard_unchanged_for_ordinary_jobs() -> None:
    job = _job("Backend Engineer", "Tokopedia")
    kb = _match_keyboard(7, "https://example.com/apply", "en", prep=psikotes_link(job, APTLY))
    labels = [b.text for row in kb.inline_keyboard for b in row]
    assert not any("psikotes" in label for label in labels)
    assert len(kb.inline_keyboard) == 3


def test_whatsapp_card_carries_link_in_text_and_keeps_reply_buttons() -> None:
    job = _job("Officer Development Program", "Bank Mandiri")
    wa_user = _user("whatsapp", "id")
    card = format_match_card_html(wa_user, job, 0.8, [], "http://localhost:8000", aptly_base_url=APTLY)
    assert "Latihan TKD BUMN gratis" in card
    assert f"{APTLY}/tests/tkd-bumn?src=sharelok" in card

    prep_url, prep_test = psikotes_link(job, APTLY)
    btns = AgentCore.match_buttons(7, "https://example.com/apply", "id", prep_url=prep_url, prep_test=prep_test)
    payloads = build_wa_payloads("628123", BotReply(text_html=card, buttons=btns), lang="id")
    reply_ids = [b["reply"]["id"] for b in payloads[0]["interactive"]["action"]["buttons"]]
    assert reply_ids == ["tailor:7", "save:7", "more:7"]


def test_telegram_card_text_has_no_duplicate_link() -> None:
    # Telegram gets the URL button instead, so the card text stays as before.
    job = _job("Management Trainee")
    card = format_match_card_html(_user("telegram", "en"), job, 0.8, [], "http://localhost:8000", aptly_base_url=APTLY)
    assert "aptly" not in card.lower()


def test_english_card_copy() -> None:
    card = format_match_card_html(
        _user("whatsapp", "en"), _job("Management Trainee"), 0.8, [], "http://localhost:8000", aptly_base_url=APTLY
    )
    assert "Practise Numerical Reasoning free" in card


def test_web_job_payload_includes_psikotes_link() -> None:
    from app.web_routes import _serialize_job

    cfg = Settings(_env_file=None, aptly_base_url=APTLY)
    mt = _serialize_job(_user("web"), _job("Management Trainee"), cfg)
    assert mt["psikotes_url"] == f"{APTLY}/tests/numerical-reasoning?src=sharelok_web"
    assert mt["psikotes_test"] == "Numerical Reasoning"
    plain = _serialize_job(_user("web"), _job("Backend Engineer", "Tokopedia"), cfg)
    assert plain["psikotes_url"] == "" and plain["psikotes_test"] == ""
