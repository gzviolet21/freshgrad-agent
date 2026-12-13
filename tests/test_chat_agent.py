"""Tests for Phase 1: chat memory, channel isolation, conversational AI agent, and AgentCore."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.ai.chat_agent import ChatTurnDecision, decide_chat_turn, filter_candidates_for_query
from app.ai.client import AIClient
from app.channels.core import AgentCore
from app.channels.telegram_bot import TelegramBotService
from app.config import Settings
from app.db import Database
from app.models import Job, StructuredCV


def _setup_db(tmp_path) -> tuple[Database, AIClient, Settings]:
    db = Database(tmp_path / "chat.db")
    cfg = Settings(gemini_api_key="", telegram_bot_token="")
    ai = AIClient(cfg)
    return db, ai, cfg


def _seed_user_and_jobs(db: Database, ai: AIClient) -> tuple[int, Job, Job]:
    user, _ = db.get_or_create_user("111", name="Budi", channel="telegram")
    structured = StructuredCV(
        full_name="Budi Santoso",
        degree="S1 Manajemen",
        major="Manajemen SDM",
        skills=["Recruitment", "HRIS", "Excel", "Employer Branding"],
        inferred_roles=["HR Generalist", "People Operations"],
        role_options=["HR Generalist", "People Operations"],
    )
    db.upsert_user_cv(user.id, "cv.pdf", "S1 Manajemen SDM. Skill: Recruitment, HRIS, Excel.", structured, ai.embed("HR Generalist HRIS"))
    user = db.update_user(user.id, onboarding_step="ready", target_locations=["Jabodetabek"], needs_visa=False, language="id")

    hr_solo, _ = db.upsert_job(
        Job(
            external_id="hr-solo-1",
            source="lokerid:surakarta",
            title="HR Generalist Fresh Graduate",
            company="PT Soloraya Textile",
            location="Surakarta, Indonesia",
            country="Indonesia",
            is_remote=False,
            salary_text="Rp 5.000.000 - Rp 6.000.000",
            apply_url="https://example.com/hr-solo",
            description_text="Open for S1 Psikologi/Manajemen HRD, fresh graduate 0-1 tahun. Penempatan WFO Surakarta. Minimal IPK 3.20.",
            skills_required=["Recruitment", "HRIS"],
            embedding=ai.embed("HR Generalist Recruitment HRIS Surakarta"),
        )
    )
    sales_jkt, _ = db.upsert_job(
        Job(
            external_id="sales-jkt-1",
            source="kalibrr:id",
            title="Sales Executive",
            company="PT Jualan",
            location="Jakarta Selatan, Indonesia",
            country="Indonesia",
            apply_url="https://example.com/sales-jkt",
            description_text="B2B sales executive fresh graduate Jakarta.",
            skills_required=["Sales"],
            embedding=ai.embed("Sales Executive Jakarta"),
        )
    )
    return user.id, hr_solo, sales_jkt


def test_chat_messages_history_and_last_shown_job(tmp_path) -> None:
    db, ai, _ = _setup_db(tmp_path)
    uid, hr_solo, _ = _seed_user_and_jobs(db, ai)

    assert db.get_last_shown_job(uid) is None
    db.create_match(uid, hr_solo.id, 0.88, ["cocok"])
    last = db.get_last_shown_job(uid)
    assert last is not None and last.id == hr_solo.id

    for i in range(15):
        db.append_chat_message(uid, "user" if i % 2 == 0 else "assistant", f"msg-{i}", keep_last=6)
    recent = db.list_recent_chat_messages(uid, limit=8)
    assert len(recent) == 6
    assert [m["content"] for m in recent] == [f"msg-{i}" for i in range(9, 15)]


def test_channel_filtering_isolates_telegram_and_whatsapp(tmp_path) -> None:
    db, ai, _ = _setup_db(tmp_path)
    tg_user, _ = db.get_or_create_user("tg-1", name="TG", channel="telegram")
    wa_user, _ = db.get_or_create_user("628123", name="WA", channel="whatsapp")
    db.update_user(tg_user.id, onboarding_step="ready")
    db.update_user(wa_user.id, onboarding_step="ready")

    assert [u.id for u in db.list_ready_users()] == [tg_user.id, wa_user.id]
    assert [u.id for u in db.list_ready_users(channel="telegram")] == [tg_user.id]
    assert [u.id for u in db.list_ready_users(channel="whatsapp")] == [wa_user.id]

    closing_soon = datetime.now(timezone.utc) + timedelta(hours=12)
    job, _ = db.upsert_job(
        Job(
            external_id="rem-1",
            source="kalibrr:id",
            title="HR Staff",
            company="PT Karya",
            location="Jakarta",
            country="Indonesia",
            deadline_at=closing_soon,
            apply_url="https://example.com/rem",
        )
    )
    assert job.id is not None
    for u in (tg_user, wa_user):
        db.create_match(u.id, job.id, 0.9, ["fit"])
        db.update_match_status(u.id, job.id, "saved")

    assert len(db.find_due_reminders(within_hours=48)) == 2
    tg_due = db.find_due_reminders(within_hours=48, channel="telegram")
    assert len(tg_due) == 1 and tg_due[0][0].id == tg_user.id


@pytest.mark.parametrize(
    "msg,expected_intent",
    [
        ("loker", "next_match"),
        ("cariin loker HR di Solo/Jogja dong", "search_jobs"),
        ("ganti lokasi ke Solo/Jogja", "update_location"),
        ("jangan kasih sales ya", "add_dealbreaker"),
        ("simpan loker tadi", "save_last"),
        ("bikinin pesan HR untuk loker tadi", "tailor_last"),
        ("loker tersimpan", "show_saved"),
        ("reset loker", "reset_feed"),
        ("switch to english", "switch_lang"),
        ("review cv aku dong", "cv_review"),
        ("latih interview dong", "mock_interview"),
        ("ini gajinya berapa dan syarat IPK nya apa?", "job_qa"),
    ],
)
def test_decide_chat_turn_offline_heuristics(tmp_path, msg: str, expected_intent: str) -> None:
    db, ai, _ = _setup_db(tmp_path)
    uid, hr_solo, _ = _seed_user_and_jobs(db, ai)
    user = db.get_user(uid)
    cv = db.get_user_cv(uid)
    assert user is not None

    dec = decide_chat_turn(user, cv, hr_solo, [], msg, ai)
    assert dec.intent == expected_intent
    if expected_intent == "job_qa":
        assert "5.000.000" in dec.reply_text or "IPK" in dec.reply_text


def test_decide_chat_turn_uses_live_gemini_when_available(tmp_path) -> None:
    db, ai, _ = _setup_db(tmp_path)
    uid, hr_solo, _ = _seed_user_and_jobs(db, ai)
    user = db.get_user(uid)
    cv = db.get_user_cv(uid)
    assert user is not None

    class _LiveAI:
        is_live = True

        def generate_json(self, prompt: str, schema_cls, **_kwargs):
            assert "PT Soloraya Textile" in prompt
            assert "USER MESSAGE: ini WFO?" in prompt
            return ChatTurnDecision(intent="job_qa", reply_text="Kerja WFO di Surakarta, syarat minimal IPK 3.20.")

    dec = decide_chat_turn(user, cv, hr_solo, [{"role": "user", "content": "halo"}], "ini WFO?", _LiveAI())  # type: ignore[arg-type]
    assert dec.intent == "job_qa"
    assert "WFO" in dec.reply_text


def test_filter_candidates_for_query_prioritizes_role_tokens() -> None:
    j1 = Job(external_id="1", source="x", title="HR Generalist", company="A", location="Solo", apply_url="https://a/1", description_text="HRD & recruitment")
    j2 = Job(external_id="2", source="x", title="Backend Developer", company="B", location="Jakarta", apply_url="https://a/2", description_text="Python API")
    res = filter_candidates_for_query([j1, j2], "cariin loker HR di Solo dong")
    assert [j.external_id for j in res] == ["1"]


def test_agent_core_free_text_flows(tmp_path) -> None:
    db, ai, cfg = _setup_db(tmp_path)
    uid, hr_solo, _ = _seed_user_and_jobs(db, ai)
    core = AgentCore(db, ai, cfg)
    user = db.get_user(uid)
    assert user is not None

    # 1. Dealbreaker update
    r_block = core.handle_free_text(user, "jangan kasih sales")
    assert "sales" in r_block[0].text_html.lower()
    user = db.get_user(uid)
    assert user is not None and "sales" in user.negative_keywords

    # 2. Ad-hoc search in Solo/Jogja even while profile is Jabodetabek
    r_search = core.handle_free_text(user, "cariin loker HR di Solo/Jogja dong")
    assert len(r_search) == 1
    assert "HR Generalist Fresh Graduate" in r_search[0].text_html
    assert r_search[0].buttons

    # 3. Job Q&A follows up on that matched job + save_last saves it
    r_qa = core.handle_free_text(user, "gajinya berapa?")
    assert "5.000.000" in r_qa[0].text_html

    r_save = core.handle_free_text(user, "simpan loker tadi")
    assert "disimpan" in r_save[0].text_html.lower()
    saved = db.list_user_matches(uid, statuses=["saved"])
    assert len(saved) == 1 and saved[0][1].id == hr_solo.id

    # 4. Update location persists Solo/Jogja
    core.handle_free_text(user, "ganti lokasi ke Solo/Jogja")
    refreshed = db.get_user(uid)
    assert refreshed is not None and refreshed.target_locations == ["Solo/Jogja"]

    # History persisted
    assert len(db.list_recent_chat_messages(uid, limit=12)) >= 8


def test_telegram_handle_text_routes_ready_user_through_agent_core(tmp_path) -> None:
    db, ai, cfg = _setup_db(tmp_path)
    uid, hr_solo, _ = _seed_user_and_jobs(db, ai)
    db.create_match(uid, hr_solo.id, 0.9, ["fit"])

    svc = TelegramBotService.__new__(TelegramBotService)
    svc.db = db
    svc.ai = ai
    svc.settings = cfg

    replies: list[tuple[str, dict]] = []

    class _FakeMsg:
        text = "simpan loker tadi"

        async def reply_html(self, txt, **kw):
            replies.append((txt, kw))

        async def reply_text(self, txt, **kw):
            replies.append((txt, kw))

    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=111, first_name="Budi"),
        effective_chat=SimpleNamespace(),
        message=_FakeMsg(),
    )
    asyncio.run(svc.handle_text(update, SimpleNamespace()))
    assert len(replies) == 1
    assert "HR Generalist Fresh Graduate" in replies[0][0]
    assert len(db.list_user_matches(uid, statuses=["saved"])) == 1
