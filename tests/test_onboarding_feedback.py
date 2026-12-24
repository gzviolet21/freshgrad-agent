"""Match Precision Phase 2: role-toggle calibration, dealbreakers, Next Match label, 👎 skip-reason learning."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.ai.client import AIClient
from app.ai.matcher import (
    MAX_NEGATIVE_KEYWORDS,
    SALES_DEALBREAKER_KEYWORDS,
    merge_negative_keywords,
    negative_keyword_from_title,
    negative_keywords_from_title,
    rank_jobs_for_user,
    title_hits_negative_keyword,
)
from app.channels.telegram_bot import (
    TelegramBotService,
    _cv_confirm_keyboard,
    _dealbreaker_keyboard,
    _match_keyboard,
    _skip_reason_keyboard,
)
from app.config import Settings
from app.db import Database
from app.i18n import t
from app.models import Job, StructuredCV

NOW = datetime.now(timezone.utc)


# ── Fakes ────────────────────────────────────────────────────────────────


class _Message:
    def __init__(self) -> None:
        self.replies: list[tuple[str, dict]] = []
        self.chat_id = 777

    async def reply_html(self, text, **kw):
        self.replies.append((text, kw))

    async def reply_text(self, text, **kw):
        self.replies.append((text, kw))


class _Query:
    def __init__(self, data: str) -> None:
        self.data = data
        self.message = _Message()
        self.edits: list[tuple[str, dict]] = []

    async def answer(self, *a, **kw):
        return None

    async def edit_message_text(self, text, **kw):
        self.edits.append((text, kw))


class _SentMessage:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.edits: list[tuple[str, dict]] = []

    async def edit_text(self, text: str, **kw):
        self.edits.append((text, kw))
        self.payload["text"] = text
        self.payload.update(kw)


class _Bot:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.messages: list[_SentMessage] = []

    async def send_message(self, **kw):
        self.sent.append(kw)
        msg = _SentMessage(kw)
        self.messages.append(msg)
        return msg


def _labels(markup) -> list[str]:
    return [b.text for row in markup.inline_keyboard for b in row]


def _callbacks(markup) -> list[str]:
    return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]


def _tg_user():
    return SimpleNamespace(id=777, first_name="Budi", language_code="en")


def _service(tmp_path, lang: str = "en"):
    svc = TelegramBotService.__new__(TelegramBotService)  # skip network-bound Application build
    svc.db = Database(tmp_path / "bot.db")
    svc.ai = AIClient(Settings(gemini_api_key=""))
    svc.settings = Settings(gemini_api_key="")
    bot = _Bot()
    svc.app = SimpleNamespace(bot=bot)
    user, _ = svc.db.get_or_create_user("777", "Budi")
    svc.db.update_user(user.id, language=lang)
    return svc, bot, user.id


def _press(svc, data: str) -> _Query:
    query = _Query(data)
    asyncio.run(svc.handle_callback(SimpleNamespace(effective_user=_tg_user(), callback_query=query), SimpleNamespace()))
    return query


def _store_cv(svc, user_id: int, roles: list[str], role_options: list[str] | None = None) -> None:
    structured = StructuredCV(
        full_name="Budi Santoso",
        degree="Bachelor of Computer Science",
        skills=["Python", "SQL", "FastAPI", "Docker"],
        inferred_roles=roles,
        role_options=role_options or [],
    )
    svc.db.upsert_user_cv(user_id, "budi.pdf", "Budi Santoso. Python, SQL, FastAPI.", structured, [0.0] * 8)


def _job(**overrides) -> Job:
    data = dict(
        external_id="j-1",
        source="kalibrr",
        title="Junior Software Engineer",
        company="PT Maju Jaya",
        location="Jakarta Selatan",
        country="Indonesia",
        min_yoe=0,
        max_yoe=1,
        apply_url="https://www.kalibrr.com/c/maju/jobs/1/junior-swe",
        description_text="Fresh graduate welcome. Python, SQL, FastAPI.",
        skills_required=["Python", "SQL", "FastAPI"],
    )
    data.update(overrides)
    return Job(**data)


def _ready_user_with_jobs(svc, user_id: int):
    """Ready Jabodetabek user + one dismissable Sales job and one good next-match SWE job."""
    _store_cv(svc, user_id, ["Software Engineer"])
    svc.db.update_user(user_id, target_locations=["Jabodetabek"], needs_visa=False, onboarding_step="ready")
    sales, _ = svc.db.upsert_job(
        _job(external_id="s-1", title="Junior Sales Executive (Fresh Graduate) - Jakarta", company="PT Jual Terus",
             description_text="Sales target, canvassing.", skills_required=["Sales"])
    )
    swe, _ = svc.db.upsert_job(_job())
    svc.db.create_match(user_id, sales.id, 0.5, ["x"])
    return sales, swe


# ── 1. Specific upfront calibration: role toggle pills ───────────────────


def test_cv_confirm_keyboard_shows_role_pills_and_actions() -> None:
    cv = StructuredCV(inferred_roles=["Process Engineer", "QA/QC Engineer"],
                      role_options=["Process Engineer", "Analyst", "QA/QC Engineer"])
    kb = _cv_confirm_keyboard("en", cv)
    assert _labels(kb) == [
        "✅ Process Engineer", "⬜ Analyst", "✅ QA/QC Engineer", "Confirm Roles ✅", "Type Custom Roles ✏️"
    ]
    assert _callbacks(kb) == ["role_toggle:0", "role_toggle:1", "role_toggle:2", "cv_ok", "cv_edit_roles"]
    assert _labels(_cv_confirm_keyboard("id", cv))[-2:] == ["Konfirmasi Posisi ✅", "Ketik Posisi Sendiri ✏️"]


def test_cv_confirm_keyboard_caps_at_five_pills_and_falls_back_to_inferred_roles() -> None:
    cv = StructuredCV(inferred_roles=[f"Role {i}" for i in range(7)])
    kb = _cv_confirm_keyboard("en", cv)
    pills = [c for c in _callbacks(kb) if c.startswith("role_toggle:")]
    assert pills == [f"role_toggle:{i}" for i in range(5)]
    assert all(label.startswith("✅") for label in _labels(kb)[:5])
    # Without a CV there are no pills (backwards compatible).
    assert _callbacks(_cv_confirm_keyboard("en")) == ["cv_ok", "cv_edit_roles"]


def test_role_toggle_deselects_and_reselects_preserving_order(tmp_path) -> None:
    svc, _, uid = _service(tmp_path)
    _store_cv(svc, uid, ["Process Engineer", "Analyst", "Production Engineer"])

    q = _press(svc, "role_toggle:1")
    cv = svc.db.get_user_cv(uid)
    assert cv.structured.inferred_roles == ["Process Engineer", "Production Engineer"]
    assert cv.structured.role_options == ["Process Engineer", "Analyst", "Production Engineer"]
    assert cv.embedding != [0.0] * 8  # re-embedded with the calibrated roles
    text, kw = q.edits[0]
    assert "Process Engineer, Production Engineer" in text
    assert _labels(kw["reply_markup"])[:3] == ["✅ Process Engineer", "⬜ Analyst", "✅ Production Engineer"]
    assert kw["parse_mode"] == "HTML"

    _press(svc, "role_toggle:1")  # toggle back on → original order, not appended
    assert svc.db.get_user_cv(uid).structured.inferred_roles == ["Process Engineer", "Analyst", "Production Engineer"]


def test_role_toggle_keeps_at_least_one_role_selected(tmp_path) -> None:
    svc, _, uid = _service(tmp_path, lang="id")
    _store_cv(svc, uid, ["Process Engineer", "Analyst"])
    _press(svc, "role_toggle:0")
    q = _press(svc, "role_toggle:1")  # last selected role
    assert svc.db.get_user_cv(uid).structured.inferred_roles == ["Analyst"]
    assert q.edits == []
    assert q.message.replies[0][0] == t("id", "role_min_one")


def test_role_toggle_ignores_bad_index_and_is_not_treated_as_job_action(tmp_path) -> None:
    svc, _, uid = _service(tmp_path)
    _store_cv(svc, uid, ["Process Engineer"])
    job, _ = svc.db.upsert_job(_job())
    for data in (f"role_toggle:{job.id + 10}", "role_toggle:abc", "role_toggle:9"):
        q = _press(svc, data)
        assert q.edits == [] and q.message.replies == []
    assert svc.db.get_user_cv(uid).structured.inferred_roles == ["Process Engineer"]


def test_custom_roles_text_resets_role_pills(tmp_path) -> None:
    svc, _, uid = _service(tmp_path)
    _store_cv(svc, uid, ["Analyst"], role_options=["Analyst", "Sales"])
    svc.db.update_user(uid, onboarding_step="editing_roles")
    msg = _Message()
    msg.text = "Data Analyst, Business Analyst"
    asyncio.run(svc.handle_text(SimpleNamespace(effective_user=_tg_user(), message=msg), SimpleNamespace()))
    s = svc.db.get_user_cv(uid).structured
    assert s.inferred_roles == s.role_options == ["Data Analyst", "Business Analyst"]


def test_cv_summary_hint_present_in_both_languages() -> None:
    assert "Tap a role" in t("en", "cv_roles_hint")
    assert "Klik posisi" in t("id", "cv_roles_hint")


# ── 1b. Dealbreakers step (<= 4 taps) ────────────────────────────────────


def test_dealbreaker_keyboard_labels_and_callbacks() -> None:
    assert _labels(_dealbreaker_keyboard("en")) == ["🚫 No Sales/Canvassing", "Skip ✅"]
    assert _labels(_dealbreaker_keyboard("id")) == ["🚫 Tanpa Sales/Canvassing", "Lanjut ✅"]
    assert _callbacks(_dealbreaker_keyboard("id")) == ["deal:nosales", "deal:skip"]


@pytest.mark.parametrize("loc", ["Jabodetabek", "Indonesia", "Jabodetabek,Remote"])
def test_indonesian_locations_skip_visa_and_ask_dealbreakers(tmp_path, loc) -> None:
    svc, _, uid = _service(tmp_path)
    q = _press(svc, f"loc:{loc}")
    user = svc.db.get_user(uid)
    assert user.needs_visa is False
    assert user.onboarding_step == "awaiting_dealbreakers"
    text, kw = q.message.replies[0]
    assert "Last tap (optional)" in text
    assert _callbacks(kw["reply_markup"]) == ["deal:nosales", "deal:skip"]


def test_sea_location_asks_visa_then_dealbreakers(tmp_path) -> None:
    svc, _, uid = _service(tmp_path)
    q = _press(svc, "loc:SEA,Remote")
    assert _callbacks(q.message.replies[0][1]["reply_markup"]) == ["visa:no", "visa:yes"]
    assert svc.db.get_user(uid).onboarding_step == "awaiting_visa"

    q = _press(svc, "visa:yes")
    user = svc.db.get_user(uid)
    assert user.needs_visa is True and user.onboarding_step == "awaiting_dealbreakers"
    assert _callbacks(q.message.replies[0][1]["reply_markup"]) == ["deal:nosales", "deal:skip"]


def test_no_sales_dealbreaker_adds_negative_keywords_and_finishes(tmp_path) -> None:
    svc, bot, uid = _service(tmp_path)
    _store_cv(svc, uid, ["Software Engineer"])
    _press(svc, "loc:Jabodetabek")
    q = _press(svc, "deal:nosales")
    user = svc.db.get_user(uid)
    assert user.onboarding_step == "ready"
    for kw in ("sales", "canvassing", "door-to-door", "telemarketing"):
        assert kw in user.negative_keywords
    assert q.message.replies[0][0].startswith(t("en", "deal_saved"))
    assert t("en", "all_set") in q.message.replies[0][0]
    assert bot.sent  # first matches (or caught-up notice) delivered right away

    # Pressing again never duplicates keywords.
    _press(svc, "deal:nosales")
    negs = svc.db.get_user(uid).negative_keywords
    assert len(negs) == len(set(negs))


def test_dealbreaker_skip_keeps_negatives_empty(tmp_path) -> None:
    svc, _, uid = _service(tmp_path, lang="id")
    _store_cv(svc, uid, ["Software Engineer"])
    q = _press(svc, "deal:skip")
    user = svc.db.get_user(uid)
    assert user.negative_keywords == [] and user.onboarding_step == "ready"
    assert q.message.replies[0][0] == t("id", "all_set")


def test_onboarding_ready_within_four_taps(tmp_path) -> None:
    svc, _, uid = _service(tmp_path)
    _store_cv(svc, uid, ["Software Engineer"])
    svc.db.update_user(uid, onboarding_step="confirm_cv")
    for tap in ("cv_ok", "loc:Jabodetabek", "deal:skip"):  # Jabodetabek: 3 taps
        _press(svc, tap)
    assert svc.db.get_user(uid).onboarding_step == "ready"

    svc2, _, uid2 = _service(tmp_path / "sea")
    _store_cv(svc2, uid2, ["Software Engineer"])
    for tap in ("cv_ok", "loc:SEA,Remote", "visa:no", "deal:nosales"):  # SEA: 4 taps
        _press(svc2, tap)
    assert svc2.db.get_user(uid2).onboarding_step == "ready"


def test_sales_dealbreaker_filters_sales_jobs_from_ranking(tmp_path) -> None:
    svc, _, uid = _service(tmp_path)
    _store_cv(svc, uid, ["Software Engineer"])
    svc.db.update_user(uid, target_locations=["Jabodetabek"], needs_visa=False,
                       negative_keywords=list(SALES_DEALBREAKER_KEYWORDS))
    user, cv = svc.db.get_user(uid), svc.db.get_user_cv(uid)
    jobs = [
        _job(id=1, title="Door to Door Sales Representative"),
        _job(id=2, title="Telemarketing Staff"),
        _job(id=3, title="Junior Software Engineer"),
    ]
    ranked = rank_jobs_for_user(user, cv, jobs, svc.ai, top_k=3)
    assert [j.id for j, _, _ in ranked] == [3]


# ── 2. Clear Next Match button ───────────────────────────────────────────


def test_next_match_button_labels() -> None:
    assert t("en", "btn_more") == "➡️ Next Match"
    assert t("id", "btn_more") == "➡️ Loker Berikutnya"
    kb = _match_keyboard(5, "https://x.co/apply", "id")
    assert "➡️ Loker Berikutnya" in _labels(kb)
    assert "more:5" in _callbacks(kb)
    assert all("👍" not in label for label in _labels(_match_keyboard(5, "", "en")))


# ── 3. 👎 feedback learning ──────────────────────────────────────────────


def test_skip_reason_keyboard_labels_and_callbacks() -> None:
    assert _labels(_skip_reason_keyboard(9, "en")) == [
        "Wrong field", "Too senior", "Location", "✍️ Other reason", "➡️ Next Match"
    ]
    assert _labels(_skip_reason_keyboard(9, "id")) == [
        "Beda bidang", "Terlalu senior", "Lokasi kejauhan", "✍️ Alasan lain", "➡️ Loker Berikutnya"
    ]
    assert _callbacks(_skip_reason_keyboard(9, "id")) == [
        "skip_reason:domain:9", "skip_reason:senior:9", "skip_reason:location:9", "skip_reason:custom:9", "more:9"
    ]


def test_skip_dismisses_and_offers_reason_keyboard(tmp_path) -> None:
    svc, _, uid = _service(tmp_path)
    sales, _ = _ready_user_with_jobs(svc, uid)
    q = _press(svc, f"skip:{sales.id}")
    match, _ = svc.db.list_user_matches(uid, statuses=["dismissed"])[0]
    assert match.job_id == sales.id
    text, kw = q.message.replies[0]
    assert text == t("en", "skip_reason_prompt")
    assert _callbacks(kw["reply_markup"])[0] == f"skip_reason:domain:{sales.id}"


def test_skip_reason_domain_learns_keyword_and_sends_next_match(tmp_path) -> None:
    svc, bot, uid = _service(tmp_path)
    sales, swe = _ready_user_with_jobs(svc, uid)
    _press(svc, f"skip:{sales.id}")
    q = _press(svc, f"skip_reason:domain:{sales.id}")

    user = svc.db.get_user(uid)
    assert user.negative_keywords == ["sales", "canvassing", "telemarketing"]
    assert q.message.replies[0][0] == t("en", "skip_learned_domain", keyword="sales")
    # Next match is sent automatically, and it's the SWE role.
    assert len(bot.sent) == 1
    assert "Junior Software Engineer" in bot.sent[0]["text"]
    assert "more:" in str(_callbacks(bot.sent[0]["reply_markup"]))

    # Both the exact role and sibling sales roles no longer pass the hard filters.
    cv = svc.db.get_user_cv(uid)
    repost = _job(id=99, title="Sales Executive - Bekasi", location="Bekasi")
    sibling = _job(id=100, title="Sales Staff - Jakarta", location="Jakarta")
    assert rank_jobs_for_user(user, cv, [repost, sibling], svc.ai, top_k=2) == []


def test_skip_reason_domain_in_indonesian_and_no_duplicate_keyword(tmp_path) -> None:
    svc, _, uid = _service(tmp_path, lang="id")
    sales, _ = _ready_user_with_jobs(svc, uid)
    q = _press(svc, f"skip_reason:domain:{sales.id}")
    assert "<b>sales</b>" in q.message.replies[0][0]
    assert "Ini lowongan berikutnya" in q.message.replies[0][0]
    _press(svc, f"skip_reason:domain:{sales.id}")
    assert svc.db.get_user(uid).negative_keywords == ["sales", "canvassing", "telemarketing"]


@pytest.mark.parametrize("reason", ["senior", "location"])
def test_skip_reason_senior_or_location_thanks_and_moves_on(tmp_path, reason) -> None:
    svc, bot, uid = _service(tmp_path)
    sales, _ = _ready_user_with_jobs(svc, uid)
    q = _press(svc, f"skip_reason:{reason}:{sales.id}")
    assert svc.db.get_user(uid).negative_keywords == []
    assert q.message.replies[0][0] == t("en", "skip_thanks")
    assert len(bot.sent) == 1
    match, job = svc.db.list_user_matches(uid, statuses=["dismissed"])[0]
    assert job.id == sales.id
    assert match.dismiss_reason == reason


def test_skip_reason_custom_captures_note_and_sends_next_match(tmp_path) -> None:
    svc, bot, uid = _service(tmp_path, lang="id")
    sales, _ = _ready_user_with_jobs(svc, uid)

    q = _press(svc, f"skip_reason:custom:{sales.id}")
    assert q.message.replies[0][0] == t("id", "skip_custom_prompt")
    assert bot.sent == []

    msg = _Message()
    msg.text = "Shift malam dan gaji di bawah UMR"
    asyncio.run(svc.handle_text(SimpleNamespace(effective_user=_tg_user(), message=msg), SimpleNamespace()))

    assert msg.replies[0][0] == t("id", "skip_thanks")
    assert len(bot.sent) == 1
    assert "Junior Software Engineer" in bot.sent[0]["text"]
    match, job = svc.db.list_user_matches(uid, statuses=["dismissed"])[0]
    assert job.id == sales.id
    assert match.dismiss_reason == "custom"
    assert match.dismiss_note == "Shift malam dan gaji di bawah UMR"
    assert uid not in getattr(svc, "_pending_skip_note", {})


def test_skip_reason_custom_cancel_clears_pending_without_saving_note(tmp_path) -> None:
    svc, bot, uid = _service(tmp_path, lang="id")
    sales, _ = _ready_user_with_jobs(svc, uid)

    _press(svc, f"skip_reason:custom:{sales.id}")
    msg = _Message()
    msg.text = "/batal"
    asyncio.run(svc.cmd_cancel(SimpleNamespace(effective_user=_tg_user(), message=msg), SimpleNamespace()))

    assert msg.replies[0][0] == t("id", "skip_thanks")
    assert len(bot.sent) == 1
    match, _ = svc.db.list_user_matches(uid, statuses=["dismissed"])[0]
    assert match.dismiss_reason == "custom"
    assert match.dismiss_note is None
    assert uid not in getattr(svc, "_pending_skip_note", {})


def test_skip_reason_domain_generic_title_learns_nothing(tmp_path) -> None:
    svc, _, uid = _service(tmp_path)
    _ready_user_with_jobs(svc, uid)
    generic, _ = svc.db.upsert_job(_job(external_id="g-1", title="Staff", company="PT Umum"))
    q = _press(svc, f"skip_reason:domain:{generic.id}")
    assert svc.db.get_user(uid).negative_keywords == []
    assert q.message.replies[0][0] == t("en", "skip_thanks")


@pytest.mark.parametrize("data", ["skip_reason:domain", "skip_reason:domain:abc", "skip_reason:weird:1", "skip_reason:domain:9999"])
def test_skip_reason_malformed_is_ignored(tmp_path, data) -> None:
    svc, bot, uid = _service(tmp_path)
    _ready_user_with_jobs(svc, uid)
    q = _press(svc, data)
    assert q.message.replies == [] and bot.sent == []
    assert svc.db.get_user(uid).negative_keywords == []


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Junior Sales Executive (Fresh Graduate) - Jakarta", "sales executive"),
        ("Sr. Sales Exec | WFO", "sales executive"),
        ("Finance Staff", "finance staff"),
        ("Graduate Trainee Telemarketing", "telemarketing"),
        ("Customer Service Officer - Tangerang", "customer service officer"),
        ("Enterprise Account Officer for Retail", "enterprise account officer"),
        ("Management Trainee Production MT", "management trainee production"),
        ("Staff", ""),
        ("Management Trainee", ""),
        ("", ""),
    ],
)
def test_negative_keyword_from_title(title, expected) -> None:
    assert negative_keyword_from_title(title) == expected


def test_title_hits_negative_keyword_variants() -> None:
    assert title_hits_negative_keyword("Door to Door Sales Rep", ["door-to-door"])
    assert title_hits_negative_keyword("Sr. Sales Exec - Jakarta", ["sales executive"])
    assert title_hits_negative_keyword("SALES & MARKETING Staff", ["sales"])
    assert title_hits_negative_keyword("QA/QC Engineer - Cikarang", ["quality", "qa/qc", "qc", "qa"])
    assert title_hits_negative_keyword("Staff Quality Control", ["quality", "qa/qc", "qc", "qa"])
    assert title_hits_negative_keyword("HR Generalist", ["hr"])
    # Short keywords (<= 3 chars) require word boundaries and never false-match inside words.
    assert not title_hits_negative_keyword("Through-hole Process Engineer", ["hr"])
    assert not title_hits_negative_keyword("Production Engineer", ["quality", "qa/qc", "qc", "qa"])
    assert not title_hits_negative_keyword("Process Engineer", ["sales", "telemarketing"])
    assert not title_hits_negative_keyword("Process Engineer", [])
    assert not title_hits_negative_keyword("Process Engineer", ["", "  "])


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Quality Assurance Staff", ["quality", "qa/qc", "qc", "qa"]),
        ("Quality Control Analyst - Cikarang", ["quality", "qa/qc", "qc", "qa"]),
        ("QA/QC Engineer", ["quality", "qa/qc", "qc", "qa"]),
        ("Staff Material Planning", ["material planning"]),
        ("Material Planning Officer", ["material planning"]),
        ("Staff", []),
    ],
)
def test_negative_keywords_from_title_expands_families_and_trims_nouns(title, expected) -> None:
    assert negative_keywords_from_title(title) == expected


def test_merge_negative_keywords_dedupes_and_caps() -> None:
    assert merge_negative_keywords(["Sales"], ["sales", " Canvassing "]) == ["Sales", "canvassing"]
    many = merge_negative_keywords([], [f"kw{i}" for i in range(MAX_NEGATIVE_KEYWORDS + 5)])
    assert len(many) == MAX_NEGATIVE_KEYWORDS
    assert many[-1] == f"kw{MAX_NEGATIVE_KEYWORDS + 4}"  # newest kept



def test_reset_user_feed_clears_sent_dismissed_and_keeps_saved(tmp_path) -> None:
    from app.db import Database
    from app.models import Job

    db = Database(tmp_path / "reset.db")
    user, _ = db.get_or_create_user("777", name="Azmi")
    db.update_user(user.id, negative_keywords=["sales executive", "canvassing"])

    jobs = []
    for idx in range(3):
        j, _ = db.upsert_job(
            Job(
                external_id=f"r-{idx}",
                source="kalibrr:id",
                title=f"Process Engineer {idx}",
                company=f"PT Karya {idx}",
                location="Jakarta",
                country="Indonesia",
                apply_url=f"https://example.com/{idx}",
            )
        )
        assert j.id is not None
        jobs.append(j)
        db.create_match(user.id, j.id, 0.85, ["Good fit"])

    db.update_match_status(user.id, jobs[0].id, "saved")
    db.update_match_status(user.id, jobs[1].id, "dismissed")
    # jobs[2] stays 'sent'

    cleared = db.reset_user_feed(user.id)
    assert cleared == 2

    refreshed = db.get_user(user.id)
    assert refreshed is not None
    assert refreshed.negative_keywords == []

    remaining = db.list_user_matches(user.id)
    assert len(remaining) == 1
    assert remaining[0][0].status == "saved"
    assert remaining[0][1].id == jobs[0].id


def test_more_match_shows_loading_and_edits_in_place(tmp_path) -> None:
    svc, bot, uid = _service(tmp_path, lang="id")
    sales, _ = _ready_user_with_jobs(svc, uid)
    svc.db.create_match(uid, sales.id, 0.8, ["ok"])

    _press(svc, f"more:{sales.id}")

    # First sends loading message, then edits it in place with the match card.
    assert len(bot.messages) == 1
    assert len(bot.messages[0].edits) == 1
    edited_text, edited_kw = bot.messages[0].edits[0]
    assert "Junior Software Engineer" in edited_text
    assert "more:" in str(_callbacks(edited_kw["reply_markup"]))

    # Pressing again when caught up edits the loading message to caught_up.
    _press(svc, f"more:{sales.id}")
    assert len(bot.messages) == 2
    assert bot.messages[1].edits[0][0] == t("id", "caught_up")


def test_more_match_ignores_double_click_while_in_flight(tmp_path) -> None:
    svc, bot, uid = _service(tmp_path, lang="id")
    sales, _ = _ready_user_with_jobs(svc, uid)
    user = svc.db.get_user(uid)
    assert user is not None

    # Simulate an in-flight lookup for this user.
    svc._matching_users = {uid}
    sent_count = asyncio.run(svc._send_top_matches(777, user, count=1, show_loading=True))
    assert sent_count == 0
    assert bot.sent == []


def test_daily_digest_skips_caught_up_spam_when_no_matches(tmp_path) -> None:
    svc, bot, uid = _service(tmp_path, lang="id")
    sales, swe = _ready_user_with_jobs(svc, uid)
    # Mark both available jobs as already seen/dismissed so 0 unmatched remain.
    svc.db.create_match(uid, sales.id, 0.7, ["ok"])
    svc.db.create_match(uid, swe.id, 0.9, ["ok"])

    sent = asyncio.run(svc.send_daily_digests())
    assert sent == 0
    assert bot.sent == []


def test_tailor_ignores_double_click_while_in_flight(tmp_path) -> None:
    svc, bot, uid = _service(tmp_path, lang="id")
    sales, _ = _ready_user_with_jobs(svc, uid)

    svc._tailoring_users = {uid}
    q = _press(svc, f"tailor:{sales.id}")
    assert q.message.replies == []
    assert bot.sent == []
