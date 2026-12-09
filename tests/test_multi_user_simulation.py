"""Many phones, many fake CVs, one bot: concurrency, isolation, parsing and matching.

See tests/multiuser_sim/ for the personas, CV renderers and the harness, and
scripts/simulate_users.py for the CLI report. Everything runs offline.

Tests marked xfail(strict=True) pin down known gaps found by the simulation; when one
gets fixed the test starts passing, pytest reports XPASS as a failure, and the marker
should be removed.
"""
from __future__ import annotations

import asyncio
import collections

import pytest

from multiuser_sim import harness as H
from multiuser_sim.cv_files import build_cv_file, export_all
from multiuser_sim.personas import BAD_UPLOADS, PERSONAS

IMAGE_FORMATS = {"photo_jpeg", "photo_png", "scanned_pdf"}
# Offline heuristic can't place these majors yet (see the xfail below).
OFFLINE_ROLE_GAPS = {"SIM-09", "SIM-10"}


@pytest.fixture(scope="module")
def offline_run(tmp_path_factory) -> H.RunReport:
    return asyncio.run(H.run_simulation(tmp_path_factory.mktemp("offline"), ai_mode="offline"))


@pytest.fixture(scope="module")
def scripted_run(tmp_path_factory) -> H.RunReport:
    return asyncio.run(H.run_simulation(tmp_path_factory.mktemp("scripted"), ai_mode="scripted"))


def _by_key(report: H.RunReport) -> dict[str, H.PersonaResult]:
    return {r.persona.key: r for r in report.results}


def test_personas_are_distinct_and_clearly_fake() -> None:
    keys = [p.key for p in PERSONAS]
    assert len(set(keys)) == len(keys)
    assert len({p.email for p in PERSONAS}) == len(PERSONAS)
    assert len({p.tg_user_id for p in PERSONAS}) == len(PERSONAS)
    assert len({p.wa_sender for p in PERSONAS}) == len(PERSONAS)
    for p in PERSONAS:
        assert p.email.endswith("@example.com")
        assert any(w in p.name for w in ("Contoh", "Fiktif", "Sampel"))
    formats = {p.fmt for p in PERSONAS}
    assert formats >= {"pdf", "pdf_2col", "docx", "docx_table", "txt", "photo_jpeg", "photo_png", "scanned_pdf"}
    assert {p.lang for p in PERSONAS} == {"en", "id"}
    assert {p.channel for p in PERSONAS} == {"telegram", "whatsapp"}


def test_no_cross_user_leaks_with_concurrent_phones(offline_run) -> None:
    assert offline_run.leaks == []
    assert [r.persona.key for r in offline_run.results if r.errors] == []


def test_every_text_cv_parses_and_image_cvs_need_gemini(offline_run) -> None:
    for r in offline_run.results:
        if r.persona.fmt in IMAGE_FORMATS:
            assert r.parsed is None, r.persona.key
            assert "foto CV" in r.parse_error or "photo" in r.parse_error
        else:
            assert r.parsed is not None, (r.persona.key, r.parse_error)
            checks = H.parse_checks(r)
            assert checks["major"] and checks["gpa"] and checks["grad_year"], (r.persona.key, checks)


def test_bad_uploads_get_the_right_error(offline_run) -> None:
    for b in BAD_UPLOADS:
        reply = H._plain(offline_run.bad_upload_replies[b.key])
        assert reply == H._plain(H.expected_bad_text(b)), b.key


def test_matches_fit_each_persona_and_hard_filters_hold(offline_run) -> None:
    for r in offline_run.results:
        assert offline_run.forbidden_hits(r) == [], (r.persona.key, r.matches)
        assert not any(m in ("Senior Process Engineer", "Magang Data Analyst") for m in r.matches)
        if r.parsed and r.persona.key not in OFFLINE_ROLE_GAPS:
            assert offline_run.expected_hit(r), (r.persona.key, r.matches)
    joko = _by_key(offline_run)["SIM-11"]
    assert "Sales Canvasser" not in joko.matches  # tapped the No Sales dealbreaker


def test_no_duplicate_cards_per_chat_on_telegram_double_tap(offline_run) -> None:
    for r in offline_run.results:
        if r.persona.channel != "telegram":
            continue
        seen = collections.Counter(
            b for o in offline_run.outbox.for_chat(r.channel_id) for b in o.buttons if b.startswith("save:")
        )
        assert [k for k, v in seen.items() if v > 1] == [], r.persona.key


def test_tailored_pdf_is_built_from_the_owners_cv(offline_run) -> None:
    for r in offline_run.results:
        if r.persona.channel != "telegram" or not r.parsed or not r.matches:
            continue
        docs = [o for o in offline_run.outbox.for_chat(r.channel_id) if o.kind == "document"]
        assert docs, r.persona.key
        text = H._doc_text(docs[-1]).casefold()
        assert r.persona.name.casefold() in text, r.persona.key
        assert r.persona.email in text


def test_scripted_gemini_reads_photo_and_scanned_cvs(scripted_run) -> None:
    assert scripted_run.leaks == []
    results = _by_key(scripted_run)
    for p in PERSONAS:
        if p.fmt in IMAGE_FORMATS:
            r = results[p.key]
            assert r.parsed is not None, p.key
            assert r.parsed["method"].endswith(":gemini")
            assert scripted_run.expected_hit(r), (p.key, r.matches)


def test_three_copies_of_every_persona_at_once(tmp_path) -> None:
    report = asyncio.run(H.run_simulation(tmp_path, ai_mode="scripted", copies=3, bad_uploads=()))
    assert len(report.results) == 3 * len(PERSONAS)
    assert report.leaks == []
    assert [r.persona.key for r in report.results if r.errors] == []
    assert all(r.parsed for r in report.results)


def test_export_writes_every_cv(tmp_path) -> None:
    written = export_all(tmp_path, PERSONAS)
    assert len(written) == len(PERSONAS) + len(BAD_UPLOADS) - 1  # oversized file skipped
    name, data = build_cv_file(PERSONAS[0])
    assert (tmp_path / f"{PERSONAS[0].key}_{name}").read_bytes() == data


# ── Known gaps found by the simulation ───────────────────────────────────


def test_degree_university_and_name_come_out_clean(offline_run) -> None:
    # Every CV opens with "Fresh graduate <degree> from <university>." and an all-caps name
    # banner; the degree must come from the education section and the name in Title Case.
    for r in offline_run.results:
        if not r.parsed:
            continue
        checks = H.parse_checks(r)
        assert checks["degree"] and checks["university"], (r.persona.key, r.parsed["degree"], r.parsed["university"])
        assert r.parsed["full_name"] == r.persona.name, r.parsed["full_name"]
        tailored = r.tailored_text
        if tailored:
            assert "Fresh graduate" not in tailored, r.persona.key
            assert r.persona.name.upper() not in tailored, r.persona.key


@pytest.mark.xfail(strict=True, reason="Offline heuristic has no nursing / law skills or roles, so these grads "
                   "fall back to Management Trainee and their own field's job scores under the cut-off")
def test_offline_nursing_and_law_grads_get_their_field(offline_run) -> None:
    results = _by_key(offline_run)
    assert "Perawat Pelaksana" in results["SIM-09"].matches
    assert "Legal Staff" in results["SIM-10"].matches


def test_whatsapp_concurrent_next_does_not_repeat_a_job(tmp_path, monkeypatch) -> None:
    import time

    import app.channels.core as core
    from app.channels.whatsapp_bot import WhatsAppBotService
    from app.db import Database

    real_rank = core.rank_jobs_for_user

    def slow_rank(*args, **kwargs):
        time.sleep(0.2)  # the live Gemini judge takes seconds; impatient users tap again
        return real_rank(*args, **kwargs)

    monkeypatch.setattr(core, "rank_jobs_for_user", slow_rank)

    async def run() -> list[str]:
        settings = H._settings(tmp_path / "wa.db")
        db = Database(tmp_path / "wa.db")
        ai = H.AIClient(settings)
        for job in H.build_job_pool(ai):
            db.upsert_job(job)
        wa = WhatsAppBotService(db=db, ai=ai, settings=settings)
        phone = H.WhatsAppPhone(wa, H.Outbox(), "6281277777001", "Sari")
        await phone.send_file(*build_cv_file(PERSONAS[1]))
        await phone.choose("cv_ok")
        await phone.choose("loc:Jabodetabek")
        await phone.choose("deal:skip")
        number = phone.choice_for("more:")
        replies = await asyncio.gather(*[phone.send_text(number) for _ in range(3)])
        return [r[0].splitlines()[2] for r in replies if r and "\n" in r[0]]

    titles = asyncio.run(run())
    assert len(titles) == len(set(titles)), titles


def test_whatsapp_location_menu_matches_telegram() -> None:
    from app.channels.core import BotReply
    from app.channels.telegram_bot import LOCATION_CHOICES
    from app.channels.whatsapp_bot import _location_buttons, build_wa_payloads

    buttons = _location_buttons("id")
    wa = [b.callback_data for row in buttons for b in row]
    assert wa == [f"loc:{value}" for _, value in LOCATION_CHOICES]

    # Meta lists hold 10 rows max: the 11th region continues in a second list.
    payloads = build_wa_payloads("62812", BotReply(text_html="Lokasi?", buttons=buttons), lang="id")
    rows = [
        row["id"]
        for p in payloads
        for section in p["interactive"]["action"]["sections"]
        for row in section["rows"]
    ]
    assert rows == wa
    assert all(len(sec["rows"]) <= 10 for p in payloads for sec in p["interactive"]["action"]["sections"])


def test_whatsapp_bandung_user_can_pick_bandung(tmp_path) -> None:
    from app.channels.whatsapp_bot import WhatsAppBotService
    from app.db import Database

    async def run():
        settings = H._settings(tmp_path / "wa.db")
        db = Database(tmp_path / "wa.db")
        ai = H.AIClient(settings)
        for job in H.build_job_pool(ai):
            db.upsert_job(job)
        wa = WhatsAppBotService(db=db, ai=ai, settings=settings)
        phone = H.WhatsAppPhone(wa, H.Outbox(), "6281277777012", "Kartika")
        kartika = _by_persona("SIM-12")
        await phone.send_file(*build_cv_file(kartika))
        await phone.choose("cv_ok")
        await phone.choose("loc:Bandung/Jabar")
        await phone.choose("deal:skip")
        user, _ = db.get_or_create_user("6281277777012", channel="whatsapp")
        return user, [job.title for _, job in db.list_user_matches(user.id)]

    user, titles = asyncio.run(run())
    assert user.target_locations == ["Bandung/Jabar"]
    assert titles and all(t in ("Junior UI/UX Designer", "Graphic Designer") for t in titles), titles


def _by_persona(key: str):
    return next(p for p in PERSONAS if p.key == key)
