"""Offline tests for Official Meta WhatsApp Cloud API adapter and webhooks."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json

import httpx
from fastapi.testclient import TestClient

from app.ai.client import AIClient
from app.channels.core import ActionButton, AgentCore, BotReply
from app.channels.whatsapp_bot import (
    WhatsAppBotService,
    build_wa_payloads,
    format_wa_bridge_text,
    html_to_wa_markdown,
    verify_meta_signature,
)
from app.config import Settings
from app.db import Database
from app.models import Job

SECRET = "meta-app-secret-xyz"
VERIFY = "verify-token-123"


def _wa_settings(**overrides) -> Settings:
    defaults = {
        "gemini_api_key": "",
        "telegram_bot_token": "",
        "whatsapp_access_token": "EAAG_test_token",
        "whatsapp_phone_number_id": "1234567890",
        "whatsapp_verify_token": VERIFY,
        "whatsapp_app_secret": SECRET,
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


def _sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def test_html_to_wa_markdown_converts_tags_and_entities() -> None:
    src = "<b>HR Generalist</b> &amp; <i>People Ops</i><br><code>SQL, HRIS</code>"
    assert html_to_wa_markdown(src) == "*HR Generalist* & _People Ops_\n`SQL, HRIS`"


def test_verify_meta_signature() -> None:
    body = b'{"entry":[]}'
    assert verify_meta_signature(body, _sign(body), SECRET) is True
    assert verify_meta_signature(body, "sha256=deadbeef", SECRET) is False
    assert verify_meta_signature(body, None, SECRET) is False
    assert verify_meta_signature(body, None, "") is True


def test_build_wa_payloads_buttons_list_and_long_split() -> None:
    # 1. Match card (4 callback buttons -> keeps 3 priority reply buttons, 20-char title limit)
    btns = AgentCore.match_buttons(42, "https://example.com/apply", lang="id")
    payloads = build_wa_payloads("628123", BotReply(text_html="<b>Lowongan HR</b>", buttons=btns), lang="id")
    assert len(payloads) == 1
    assert payloads[0]["type"] == "interactive"
    inter = payloads[0]["interactive"]
    assert inter["type"] == "button"
    reply_btns = inter["action"]["buttons"]
    assert len(reply_btns) == 3
    assert all(len(b["reply"]["title"]) <= 20 for b in reply_btns)
    assert [b["reply"]["id"] for b in reply_btns] == ["tailor:42", "save:42", "more:42"]

    # 2. >3 buttons -> Interactive List (24-char row title limit)
    many = [[ActionButton(label=f"Option Very Long Title Number {i}", callback_data=f"loc:{i}")] for i in range(5)]
    list_payloads = build_wa_payloads("628123", BotReply(text_html="Pilih lokasi:", buttons=many), lang="id")
    assert len(list_payloads) == 1
    assert list_payloads[0]["interactive"]["type"] == "list"
    rows = list_payloads[0]["interactive"]["action"]["sections"][0]["rows"]
    assert len(rows) == 5
    assert all(len(r["title"]) <= 24 for r in rows)

    # 3. Body >1024 chars with buttons splits into text + interactive prompt
    long_text = "A" * 1200
    split_payloads = build_wa_payloads("628123", BotReply(text_html=long_text, buttons=btns), lang="id")
    assert len(split_payloads) == 2
    assert split_payloads[0]["type"] == "text"
    assert split_payloads[1]["type"] == "interactive"


def test_webhook_get_verification_and_post_hmac(tmp_path) -> None:
    from app.server import create_app

    # Verify token unset -> 503 fail closed
    cfg_no_verify = _wa_settings(whatsapp_verify_token="")
    app_no_verify = create_app(db=Database(tmp_path / "a.db"), ai=AIClient(cfg_no_verify), settings=cfg_no_verify)
    c1 = TestClient(app_no_verify)
    assert c1.get("/webhook/whatsapp?hub.mode=subscribe&hub.verify_token=x&hub.challenge=999").status_code == 503

    # Configured verify token + HMAC secret
    cfg = _wa_settings()
    app = create_app(db=Database(tmp_path / "b.db"), ai=AIClient(cfg), settings=cfg)
    client = TestClient(app)

    assert client.get("/health").json()["whatsapp_configured"] is True
    assert client.get("/webhook/whatsapp?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=999").status_code == 403
    ok = client.get(f"/webhook/whatsapp?hub.mode=subscribe&hub.verify_token={VERIFY}&hub.challenge=112233")
    assert ok.status_code == 200
    assert ok.text == "112233"

    # Invalid HMAC -> 401
    raw = json.dumps({"entry": []}).encode("utf-8")
    assert client.post("/webhook/whatsapp", content=raw, headers={"X-Hub-Signature-256": "sha256=bad"}).status_code == 401

    # Valid status-only payload -> 200 ok
    res = client.post("/webhook/whatsapp", content=raw, headers={"X-Hub-Signature-256": _sign(raw)})
    assert res.status_code == 200 and res.json()["status"] == "ok"


def test_whatsapp_end_to_end_cv_onboarding_and_chat(tmp_path) -> None:
    cfg = _wa_settings()
    db = Database(tmp_path / "e2e_wa.db")
    ai = AIClient(cfg)

    hr_job, _ = db.upsert_job(
        Job(
            external_id="wa-hr-1",
            source="lokerjogja:id",
            title="HR Generalist",
            company="PT Borneo Jogja",
            location="Sleman, DI Yogyakarta, Indonesia",
            country="Indonesia",
            salary_text="Rp 4.500.000",
            apply_url="https://example.com/hr-jogja",
            description_text="Open for S1 Psikologi / Manajemen HRD fresh graduate. Recruitment, HRIS, onboarding.",
            skills_required=["Recruitment", "HRIS"],
            embedding=ai.embed("HR Generalist Recruitment HRIS Yogyakarta"),
        )
    )

    sent_payloads: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url.endswith("/messages"):
            body = json.loads(req.content.decode("utf-8"))
            if body.get("status") != "read":
                sent_payloads.append(body)
            return httpx.Response(200, json={"messages": [{"id": "wamid.out"}]})
        if url.endswith("/media-cv-1"):
            return httpx.Response(200, json={"url": "https://cdn.example.com/cv.txt", "mime_type": "text/plain", "file_size": 120})
        if url == "https://cdn.example.com/cv.txt":
            cv_txt = (
                "RINA WIJAYA\nS1 Psikologi, Universitas Gadjah Mada (2025)\n"
                "Target: HR Generalist\nSkills: Recruitment, HRIS, Interviewing, Excel\n"
            ).encode("utf-8")
            return httpx.Response(200, content=cv_txt)
        return httpx.Response(404)

    svc = WhatsAppBotService(db=db, ai=ai, settings=cfg, transport=httpx.MockTransport(handler))

    def _msg_event(msg: dict) -> dict:
        return {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "contacts": [{"wa_id": "628123456789", "profile": {"name": "Rina"}}],
                                "messages": [{"from": "628123456789", **msg}],
                            }
                        }
                    ]
                }
            ]
        }

    # 1. Greeting -> auto creates WA user (62... defaults to Indonesian) & sends start_intro
    asyncio.run(svc.process_webhook_payload(_msg_event({"id": "m1", "type": "text", "text": {"body": "Halo"}})))
    # Duplicate delivery of m1 is ignored
    assert asyncio.run(svc.process_webhook_payload(_msg_event({"id": "m1", "type": "text", "text": {"body": "Halo"}}))) == 0
    assert "Halo Rina" in sent_payloads[-1]["text"]["body"]

    # 2. Document CV upload -> downloads media, parses CV, returns confirm interactive payload
    sent_payloads.clear()
    asyncio.run(
        svc.process_webhook_payload(
            _msg_event(
                {
                    "id": "m2",
                    "type": "document",
                    "document": {"id": "media-cv-1", "filename": "cv_rina.txt", "mime_type": "text/plain"},
                }
            )
        )
    )
    assert any("CV kamu" in p.get("interactive", {}).get("body", {}).get("text", "") for p in sent_payloads)

    # 3. Confirm roles -> choose Solo/Jogja -> skip dealbreaker -> gets HR match in Jogja!
    asyncio.run(
        svc.process_webhook_payload(
            _msg_event({"id": "m3", "type": "interactive", "interactive": {"type": "button_reply", "button_reply": {"id": "cv_ok"}}})
        )
    )
    assert sent_payloads[-1]["interactive"]["type"] == "list"

    asyncio.run(
        svc.process_webhook_payload(
            _msg_event({"id": "m4", "type": "interactive", "interactive": {"type": "list_reply", "list_reply": {"id": "loc:Solo/Jogja"}}})
        )
    )
    sent_payloads.clear()
    asyncio.run(
        svc.process_webhook_payload(
            _msg_event({"id": "m5", "type": "interactive", "interactive": {"type": "button_reply", "button_reply": {"id": "deal:skip"}}})
        )
    )
    assert any("HR Generalist" in (p.get("interactive", {}).get("body", {}).get("text", "") + p.get("text", {}).get("body", "")) for p in sent_payloads)

    # 4. Natural chat follow-up on WhatsApp: ask salary + save job!
    sent_payloads.clear()
    asyncio.run(svc.process_webhook_payload(_msg_event({"id": "m6", "type": "text", "text": {"body": "gajinya berapa?"}})))
    assert "4.500.000" in sent_payloads[-1]["text"]["body"]

    asyncio.run(svc.process_webhook_payload(_msg_event({"id": "m7", "type": "text", "text": {"body": "simpan loker tadi"}})))
    user, _ = db.get_or_create_user("628123456789", channel="whatsapp")
    saved = db.list_user_matches(user.id, statuses=["saved"])
    assert len(saved) == 1 and saved[0][1].id == hr_job.id


def test_format_wa_bridge_text_renders_numbered_choices() -> None:
    btns = AgentCore.match_buttons(7, "https://example.com/apply", lang="id")
    rendered, choices = format_wa_bridge_text(BotReply(text_html="<b>HR Staff</b>", buttons=btns), lang="id")
    assert "*HR Staff*" in rendered
    assert "1. " in rendered and "2. " in rendered and "3. " in rendered
    assert choices == {"1": "tailor:7", "2": "save:7", "3": "more:7"}


def test_baileys_bridge_endpoint_auth_and_end_to_end_flow(tmp_path) -> None:
    import base64
    from app.server import create_app

    # 1. Fail-closed 503 when WA_BRIDGE_SECRET is unset
    cfg_off = _wa_settings(whatsapp_access_token="", whatsapp_phone_number_id="", wa_bridge_secret="")
    c_off = TestClient(create_app(db=Database(tmp_path / "off.db"), ai=AIClient(cfg_off), settings=cfg_off))
    assert c_off.post("/internal/whatsapp/baileys", json={"sender": "6281", "text": "hi"}).status_code == 503

    # 2. Live bridge secret + DB seeded with HR Jogja role
    bridge_secret = "bridge-secret-xyz"
    cfg = _wa_settings(whatsapp_access_token="", whatsapp_phone_number_id="", wa_bridge_secret=bridge_secret)
    db = Database(tmp_path / "bridge.db")
    ai = AIClient(cfg)
    hr_job, _ = db.upsert_job(
        Job(
            external_id="br-hr-1",
            source="lokerjogja:id",
            title="HR Generalist",
            company="PT Borneo Jogja",
            location="Sleman, DI Yogyakarta, Indonesia",
            country="Indonesia",
            salary_text="Rp 4.500.000",
            apply_url="https://example.com/hr-jogja",
            description_text="Open for S1 Psikologi / Manajemen HRD fresh graduate. Recruitment, HRIS.",
            skills_required=["Recruitment", "HRIS"],
            embedding=ai.embed("HR Generalist Recruitment HRIS Yogyakarta"),
        )
    )
    client = TestClient(create_app(db=db, ai=ai, settings=cfg))
    assert client.get("/health").json()["whatsapp_bridge_configured"] is True

    # Invalid / missing secret -> 401
    assert client.post("/internal/whatsapp/baileys", json={"sender": "6281", "text": "Halo"}).status_code == 401
    assert client.post("/internal/whatsapp/baileys", json={"sender": "6281", "text": "Halo"}, headers={"X-Bridge-Secret": "bad"}).status_code == 401

    hdr = {"X-Bridge-Secret": bridge_secret}
    sender = "6281999888777"

    # Greeting -> Indonesian start_intro
    r1 = client.post("/internal/whatsapp/baileys", json={"message_id": "b1", "sender": sender, "sender_name": "Rina", "text": "Halo"}, headers=hdr)
    assert r1.status_code == 200
    assert "Halo Rina" in r1.json()["replies"][0]

    # Duplicate message_id -> ignored
    r_dup = client.post("/internal/whatsapp/baileys", json={"message_id": "b1", "sender": sender, "sender_name": "Rina", "text": "Halo"}, headers=hdr)
    assert r_dup.json()["replies"] == []

    # Base64 CV upload -> CV summary + numbered choice (1 = Konfirmasi Posisi)
    cv_b64 = base64.b64encode(b"RINA WIJAYA\nS1 Psikologi UGM (2025)\nTarget: HR Generalist\nSkills: Recruitment, HRIS, Excel\n").decode()
    r2 = client.post(
        "/internal/whatsapp/baileys",
        json={"message_id": "b2", "sender": sender, "media_filename": "cv.txt", "media_mime": "text/plain", "media_base64": cv_b64},
        headers=hdr,
    )
    assert "CV kamu" in r2.json()["replies"][0]
    assert "1. Konfirmasi Posisi" in r2.json()["replies"][0]

    # Reply "1" -> location menu, same 11 regions as Telegram (3 = Solo / Jogja, 11 = SEA)
    r3 = client.post("/internal/whatsapp/baileys", json={"message_id": "b3", "sender": sender, "text": "1"}, headers=hdr)
    assert "3. 🏛️ Solo / Jogja" in r3.json()["replies"][0]
    assert "\n11. " in r3.json()["replies"][0]

    # Reply "3" -> Solo/Jogja selected -> dealbreaker menu
    r4 = client.post("/internal/whatsapp/baileys", json={"message_id": "b4", "sender": sender, "text": "3"}, headers=hdr)
    assert "1. 🚫" in r4.json()["replies"][0]

    # Reply "2" -> deal:skip -> returns live HR match card in Jogja with 1/2/3 actions
    r5 = client.post("/internal/whatsapp/baileys", json={"message_id": "b5", "sender": sender, "text": "2"}, headers=hdr)
    combined = "\n".join(r5.json()["replies"])
    assert "HR Generalist" in combined
    assert "2. 🔖 Simpan" in combined

    # Reply "2" -> saves job in SQLite!
    r6 = client.post("/internal/whatsapp/baileys", json={"message_id": "b6", "sender": sender, "text": "2"}, headers=hdr)
    assert "disimpan" in r6.json()["replies"][0].lower()
    user, _ = db.get_or_create_user(sender, channel="whatsapp")
    saved = db.list_user_matches(user.id, statuses=["saved"])
    assert len(saved) == 1 and saved[0][1].id == hr_job.id

    # Natural free-text Q&A still works right after numbered menus!
    r7 = client.post("/internal/whatsapp/baileys", json={"message_id": "b7", "sender": sender, "text": "gajinya berapa?"}, headers=hdr)
    assert "4.500.000" in r7.json()["replies"][0]
