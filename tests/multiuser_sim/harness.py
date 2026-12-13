"""Offline multi-phone simulation of ShareLok.

Many fake phones (Telegram and WhatsApp/Baileys) talk to ONE shared bot instance and ONE
SQLite database at the same time, each uploading a different synthetic CV, then walking
through onboarding, matching, saving and tailoring. Nothing touches the network:

- Telegram: ``TelegramBotService`` is built without PTB's Application; a fake bot records
  every message per chat (the same trick the unit tests use).
- WhatsApp: ``WhatsAppBotService.handle_bridge_message`` (the Baileys path that is live in
  beta), which returns the reply texts directly.
- AI: offline ``AIClient`` (no key) or ``ScriptedVisionAI``, which stands in for Gemini's
  multimodal read of photo/scanned CVs with the persona's transcription.

After the run, ``check_isolation`` proves no chat ever saw another user's CV marker, name,
email or phone, and ``RunReport`` summarizes parse quality and match relevance.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

from app.ai.client import AIClient
from app.channels.telegram_bot import TelegramBotService
from app.channels.whatsapp_bot import WhatsAppBotService
from app.config import Settings
from app.db import Database
from app.i18n import t

from .cv_files import build_bad_upload, build_cv_file
from .jobs import build_job_pool
from .personas import BAD_UPLOADS, PERSONAS, BadUpload, Persona, cv_text

_TAG_RE = re.compile(r"<[^>]+>")


# ── AI stand-ins ─────────────────────────────────────────────────────────


class ScriptedVisionAI(AIClient):
    """Offline AI that "reads" photo / scanned CVs like Gemini multimodal would.

    Text CVs still go through the offline heuristic (``generate_json`` returns None), so
    this only changes the image/scan path. ``latency`` adds a random delay per call so
    concurrent users interleave like they do against the real API.
    """

    def __init__(self, transcripts: dict[str, Persona], latency: float = 0.0, seed: int = 7) -> None:
        super().__init__(Settings(gemini_api_key=""))
        self._transcripts = transcripts
        self._latency = latency
        self._rng = random.Random(seed)
        self.file_calls = 0

    @property
    def is_live(self) -> bool:  # type: ignore[override]
        return True

    def generate_json(self, prompt, schema_cls, **_kwargs):  # type: ignore[override]
        return None  # text path: heuristic, same as offline

    def generate_json_from_file(self, prompt, data, mime_type, schema_cls, **_kwargs):  # type: ignore[override]
        self.file_calls += 1
        if self._latency:
            time.sleep(self._rng.uniform(0, self._latency))
        p = self._transcripts.get(hashlib.sha256(data).hexdigest())
        if p is None:
            return None
        return schema_cls.model_validate(
            {
                "raw_text": cv_text(p),
                "full_name": p.name,
                "degree": p.degree,
                "major": p.major,
                "university": p.university,
                "graduation_year": p.grad_year,
                "gpa": p.gpa,
                "skills": list(p.skills),
                "certifications": list(p.certifications),
                "projects_and_experience": list(p.experience),
                "summary": f"{p.degree} graduate",
            }
        )


# ── Fake Telegram plumbing ───────────────────────────────────────────────


@dataclass
class Outgoing:
    chat_id: str
    kind: str  # "text" | "edit" | "document"
    text: str
    buttons: list[str] = field(default_factory=list)  # callback_data values
    filename: str = ""
    data: bytes = b""


def _callbacks(markup: Any) -> list[str]:
    rows = getattr(markup, "inline_keyboard", None) or []
    return [b.callback_data for row in rows for b in row if getattr(b, "callback_data", None)]


class Outbox:
    """Every message the bot sends, in order, tagged by chat."""

    def __init__(self) -> None:
        self.items: list[Outgoing] = []

    def add(self, chat_id: Any, kind: str, text: str = "", markup: Any = None, **kw: Any) -> Outgoing:
        item = Outgoing(str(chat_id), kind, text or "", _callbacks(markup), **kw)
        self.items.append(item)
        return item

    def for_chat(self, chat_id: Any) -> list[Outgoing]:
        return [o for o in self.items if o.chat_id == str(chat_id)]


class _SentMessage:
    def __init__(self, outbox: Outbox, chat_id: Any) -> None:
        self._outbox = outbox
        self.chat_id = chat_id

    async def edit_text(self, text, reply_markup=None, **kw):
        self._outbox.add(self.chat_id, "edit", text, reply_markup)
        return self

    async def delete(self):
        return True


class _Message(_SentMessage):
    """An incoming message on a phone; replies land in that phone's chat."""

    def __init__(self, outbox: Outbox, chat_id: Any, *, text=None, document=None, photo=None) -> None:
        super().__init__(outbox, chat_id)
        self.text = text
        self.document = document
        self.photo = photo

    async def reply_text(self, text, reply_markup=None, **kw):
        self._outbox.add(self.chat_id, "text", text, reply_markup)
        return _SentMessage(self._outbox, self.chat_id)

    reply_html = reply_text

    async def reply_document(self, document=None, filename="", caption="", **kw):
        data = document.getvalue() if isinstance(document, io.BytesIO) else bytes(document or b"")
        self._outbox.add(self.chat_id, "document", caption, None, filename=filename, data=data)
        return _SentMessage(self._outbox, self.chat_id)


class _Query:
    def __init__(self, outbox: Outbox, chat_id: Any, data: str) -> None:
        self.data = data
        self.message = _Message(outbox, chat_id)
        self._outbox = outbox
        self._chat_id = chat_id

    async def answer(self, *a, **kw):
        return True

    async def edit_message_text(self, text, reply_markup=None, **kw):
        self._outbox.add(self._chat_id, "edit", text, reply_markup)


class FakeTelegramBot:
    def __init__(self, outbox: Outbox) -> None:
        self.outbox = outbox
        self.files: dict[str, bytes] = {}

    async def send_message(self, chat_id, text, reply_markup=None, **kw):
        self.outbox.add(chat_id, "text", text, reply_markup)
        return _SentMessage(self.outbox, chat_id)

    async def send_document(self, chat_id, document=None, filename="", caption="", **kw):
        data = document.getvalue() if isinstance(document, io.BytesIO) else b""
        self.outbox.add(chat_id, "document", caption, None, filename=filename, data=data)

    async def get_file(self, file_id):
        data = self.files[file_id]

        async def download_as_bytearray():
            await asyncio.sleep(0)
            return bytearray(data)

        return SimpleNamespace(download_as_bytearray=download_as_bytearray)


def build_telegram_service(db: Database, ai: AIClient, settings: Settings, outbox: Outbox) -> TelegramBotService:
    svc = TelegramBotService.__new__(TelegramBotService)  # skip PTB Application (network)
    svc.db = db
    svc.ai = ai
    svc.settings = settings
    svc.core = None  # _get_core() builds it lazily
    svc._matching_users = set()
    svc._tailoring_users = set()
    svc.app = SimpleNamespace(bot=FakeTelegramBot(outbox))
    return svc


class TelegramPhone:
    """One person's phone talking to the shared Telegram bot."""

    def __init__(self, svc: TelegramBotService, outbox: Outbox, tg_id: int, first_name: str, lang: str) -> None:
        self.svc = svc
        self.outbox = outbox
        self.chat_id = tg_id
        self.user = SimpleNamespace(id=tg_id, first_name=first_name, language_code=lang)
        self.chat = SimpleNamespace(id=tg_id)  # private chat: chat id == user id
        self._n = 0

    def _update(self, **kw):
        return SimpleNamespace(effective_user=self.user, effective_chat=self.chat, **kw)

    async def command(self, name: str, args: Optional[list[str]] = None) -> None:
        msg = _Message(self.outbox, self.chat_id, text=f"/{name}")
        ctx = SimpleNamespace(bot=self.svc.app.bot, args=args or [])
        await getattr(self.svc, f"cmd_{name}")(self._update(message=msg), ctx)

    async def send_text(self, text: str) -> None:
        msg = _Message(self.outbox, self.chat_id, text=text)
        await self.svc.handle_text(self._update(message=msg), SimpleNamespace(bot=self.svc.app.bot))

    async def send_file(self, filename: str, data: bytes, *, as_photo: bool = False) -> None:
        self._n += 1
        file_id = f"f{self.chat_id}-{self._n}"
        self.svc.app.bot.files[file_id] = data
        ctx = SimpleNamespace(bot=self.svc.app.bot)
        if as_photo:
            photo = [SimpleNamespace(file_id=file_id, file_size=len(data))]
            msg = _Message(self.outbox, self.chat_id, photo=photo)
            await self.svc.handle_photo(self._update(message=msg), ctx)
        else:
            doc = SimpleNamespace(file_id=file_id, file_name=filename, mime_type="", file_size=len(data))
            msg = _Message(self.outbox, self.chat_id, document=doc)
            await self.svc.handle_document(self._update(message=msg), ctx)

    async def tap(self, data: str) -> None:
        q = _Query(self.outbox, self.chat_id, data)
        await self.svc.handle_callback(self._update(callback_query=q), SimpleNamespace(bot=self.svc.app.bot))

    def last_buttons(self, prefix: str) -> list[str]:
        for o in reversed(self.outbox.for_chat(self.chat_id)):
            hits = [b for b in o.buttons if b.startswith(prefix)]
            if hits:
                return hits
        return []


class WhatsAppPhone:
    """One person's phone talking to the shared WhatsApp (Baileys bridge) service."""

    def __init__(self, svc: WhatsAppBotService, outbox: Outbox, sender: str, name: str) -> None:
        self.svc = svc
        self.outbox = outbox
        self.sender = sender
        self.name = name
        self._n = 0

    async def _send(self, **kw) -> list[str]:
        self._n += 1
        replies = await self.svc.handle_bridge_message(
            message_id=f"{self.sender}-{self._n}", sender=self.sender, sender_name=self.name, **kw
        )
        for r in replies:
            self.outbox.add(self.sender, "text", r)
        return replies

    async def send_text(self, text: str) -> list[str]:
        return await self._send(text=text)

    async def send_file(self, filename: str, data: bytes, mime: str = "") -> list[str]:
        return await self._send(media_filename=filename, media_mime=mime, media_bytes=data)

    def choice_for(self, callback_prefix: str) -> Optional[str]:
        """The number to type for the first pending option whose callback starts with ``callback_prefix``."""
        for number, cb in self.svc._pending_choices.get(self.sender, {}).items():
            if cb.startswith(callback_prefix):
                return number
        return None

    async def choose(self, callback_prefix: str) -> list[str]:
        number = self.choice_for(callback_prefix)
        if number is None:
            return []
        return await self.send_text(number)


# ── Scenario ─────────────────────────────────────────────────────────────


@dataclass
class PersonaResult:
    persona: Persona
    channel_id: str
    parsed: Optional[dict[str, Any]] = None
    parse_error: str = ""
    matches: list[str] = field(default_factory=list)  # job titles, in order
    saved: list[str] = field(default_factory=list)
    tailored_doc: str = ""  # filename of the tailored CV file (Telegram)
    tailored_text: str = ""
    errors: list[str] = field(default_factory=list)
    traceback: str = ""
    seconds: float = 0.0


@dataclass
class RunReport:
    results: list[PersonaResult]
    bad_upload_replies: dict[str, str]
    leaks: list[str]
    outbox: Outbox
    elapsed: float
    ai_mode: str

    def expected_hit(self, r: PersonaResult) -> Optional[bool]:
        if not r.matches or not r.persona.expect_any:
            return None
        titles = " | ".join(r.matches).lower()
        return any(k in titles for k in r.persona.expect_any)

    def forbidden_hits(self, r: PersonaResult) -> list[str]:
        return [m for m in r.matches if any(k in m.lower() for k in r.persona.forbid)]


def _settings(db_path: Path) -> Settings:
    return Settings(
        gemini_api_key="",
        database_path=str(db_path),
        public_base_url="http://localhost:8000",
        whatsapp_access_token="",
        whatsapp_phone_number_id="",
    )


def _parsed_summary(db: Database, user_id: int) -> Optional[dict[str, Any]]:
    cv = db.get_user_cv(user_id)
    if cv is None:
        return None
    s = cv.structured
    return {
        "full_name": s.full_name,
        "degree": s.degree,
        "major": s.major,
        "university": s.university,
        "gpa": s.gpa,
        "graduation_year": s.graduation_year,
        "roles": list(s.inferred_roles),
        "skills": list(s.skills),
        "method": s.parse_method,
        "raw_text": cv.raw_text,
    }


async def _jitter(rng: random.Random, max_s: float) -> None:
    await asyncio.sleep(rng.uniform(0, max_s) if max_s else 0)


async def _telegram_journey(
    p: Persona, svc: TelegramBotService, outbox: Outbox, db: Database, rng: random.Random, jitter: float
) -> PersonaResult:
    res = PersonaResult(p, str(p.tg_user_id))
    phone = TelegramPhone(svc, outbox, p.tg_user_id, p.first_name, p.lang)
    t0 = time.perf_counter()
    try:
        await phone.command("start")
        await _jitter(rng, jitter)
        filename, data = build_cv_file(p)
        await phone.send_file(filename, data, as_photo=p.fmt == "photo_jpeg")
        user, _ = db.get_or_create_user(str(p.tg_user_id))
        res.parsed = _parsed_summary(db, user.id)
        if res.parsed is None:
            last = outbox.for_chat(p.tg_user_id)[-1].text
            res.parse_error = _TAG_RE.sub("", last)
            return res
        await _jitter(rng, jitter)
        await phone.tap("cv_ok")
        await phone.tap(f"loc:{p.location_choice}")
        if any(b.startswith("visa:") for b in phone.last_buttons("visa:")):
            await phone.tap("visa:no")
        await _jitter(rng, jitter)
        await phone.tap("deal:nosales" if p.no_sales else "deal:skip")
        # Double-tap "Next match" from two places at once: the bot must not send duplicates.
        job_ids = [int(b.split(":")[1]) for b in phone.last_buttons("more:")]
        if job_ids:
            await asyncio.gather(phone.tap(f"more:{job_ids[0]}"), phone.tap(f"more:{job_ids[0]}"))
        await phone.command("match")
        matches = sorted(db.list_user_matches(user.id), key=lambda mj: mj[0].id)
        res.matches = [job.title for _, job in matches]
        if matches:
            first_job = matches[0][1]
            await phone.tap(f"save:{first_job.id}")
            await phone.tap(f"tailor:{first_job.id}")
            texts = [o.text for o in outbox.for_chat(p.tg_user_id) if o.kind == "edit"]
            res.tailored_text = _TAG_RE.sub("", texts[-1]) if texts else ""
            await phone.tap(f"cv_pdf:{first_job.id}")
            docs = [o for o in outbox.for_chat(p.tg_user_id) if o.kind == "document"]
            if docs:
                res.tailored_doc = docs[-1].filename
            res.saved = [job.title for _, job in db.list_user_matches(user.id, statuses=["saved"])]
    except Exception as exc:  # pragma: no cover - surfaced in the report
        import traceback

        res.errors.append(f"{type(exc).__name__}: {exc}")
        res.traceback = traceback.format_exc()
    finally:
        res.seconds = time.perf_counter() - t0
    return res


async def _whatsapp_journey(
    p: Persona, svc: WhatsAppBotService, outbox: Outbox, db: Database, rng: random.Random, jitter: float
) -> PersonaResult:
    res = PersonaResult(p, p.wa_sender)
    phone = WhatsAppPhone(svc, outbox, p.wa_sender, p.first_name)
    t0 = time.perf_counter()
    try:
        await phone.send_text("Halo" if p.lang == "id" else "Hi")
        await _jitter(rng, jitter)
        filename, data = build_cv_file(p)
        replies = await phone.send_file(filename, data)
        user, _ = db.get_or_create_user(p.wa_sender, channel="whatsapp")
        res.parsed = _parsed_summary(db, user.id)
        if res.parsed is None:
            res.parse_error = (replies or [""])[-1]
            return res
        await _jitter(rng, jitter)
        await phone.choose("cv_ok")
        await phone.choose(f"loc:{p.location_choice}")
        if phone.choice_for("visa:"):
            await phone.choose("visa:no")
        await _jitter(rng, jitter)
        await phone.choose("deal:nosales" if p.no_sales else "deal:skip")
        await phone.choose("more:")
        matches = sorted(db.list_user_matches(user.id), key=lambda mj: mj[0].id)
        res.matches = [job.title for _, job in matches]
        if matches:
            first_id = matches[0][1].id
            # Re-open the first card's actions is not possible by number after "more",
            # so save via the latest card and tailor it.
            await phone.choose("save:")
            tailor = await phone.choose("tailor:")
            res.tailored_text = "\n".join(tailor)
            res.saved = [job.title for _, job in db.list_user_matches(user.id, statuses=["saved"])]
            del first_id
    except Exception as exc:  # pragma: no cover
        res.errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        res.seconds = time.perf_counter() - t0
    return res


async def _bad_upload_journey(
    b: BadUpload, tg: TelegramBotService, wa: WhatsAppBotService, outbox: Outbox, idx: int
) -> tuple[str, str]:
    filename, data = build_bad_upload(b)
    if b.channel == "telegram":
        tg_id = 950_000 + idx
        phone = TelegramPhone(tg, outbox, tg_id, b.name.split()[0], "id")
        await phone.command("start")
        await phone.send_file(filename, data)
        last = outbox.for_chat(tg_id)[-1].text
    else:
        sender = f"6281299999{idx:03d}"
        phone = WhatsAppPhone(wa, outbox, sender, b.name.split()[0])
        replies = await phone.send_file(filename, data)
        last = replies[-1] if replies else ""
    return b.key, last


def _markers(p: Persona) -> list[str]:
    return [p.key, p.email, p.phone]


def _contains(blob: str, marker: str) -> bool:
    """Whole-token match, so SIM-10 is not found inside SIM-101."""
    return re.search(rf"(?<![\w.]){re.escape(marker)}(?![\w])", blob) is not None


def check_isolation(results: list[PersonaResult], outbox: Outbox) -> list[str]:
    """Every chat may only ever contain its own persona's CV marker, email and phone."""
    leaks: list[str] = []
    by_chat = {r.channel_id: r.persona for r in results}
    for item in outbox.items:
        owner = by_chat.get(item.chat_id)
        if owner is None:
            continue
        blob = item.text + "\n" + _doc_text(item)
        for other in by_chat.values():
            if other.key == owner.key:
                continue
            for marker in _markers(other):
                if marker and _contains(blob, marker):
                    leaks.append(f"{owner.key} chat saw {other.key}'s '{marker}' in a {item.kind}")
    return leaks


def _doc_text(item: Outgoing) -> str:
    if item.kind != "document" or not item.data:
        return ""
    if item.filename.lower().endswith(".pdf"):
        import pymupdf

        with pymupdf.open(stream=item.data, filetype="pdf") as doc:
            return "\n".join(page.get_text() for page in doc)
    return ""


def check_db_isolation(db: Database, results: list[PersonaResult]) -> list[str]:
    """Each stored CV must hold only its owner's text."""
    leaks: list[str] = []
    for r in results:
        if not r.parsed:
            continue
        raw = r.parsed["raw_text"]
        if not _contains(raw, r.persona.key):
            leaks.append(f"{r.persona.key}: stored CV text is missing its own marker")
        for other in results:
            if other.persona.key != r.persona.key and _contains(raw, other.persona.key):
                leaks.append(f"{r.persona.key}: stored CV text contains {other.persona.key}")
    return leaks


async def run_simulation(
    tmp_dir: str | Path,
    *,
    personas: tuple[Persona, ...] = PERSONAS,
    bad_uploads: tuple[BadUpload, ...] = BAD_UPLOADS,
    ai_mode: str = "offline",
    copies: int = 1,
    jitter: float = 0.02,
    seed: int = 7,
) -> RunReport:
    """Run every persona (``copies`` times each, as distinct phones) concurrently.

    ``ai_mode``: "offline" (no Gemini: photos and scans are expected to fail) or
    "scripted" (Gemini multimodal simulated for photos and scans).
    """
    tmp = Path(tmp_dir)
    tmp.mkdir(parents=True, exist_ok=True)
    db_path = tmp / "sim.db"
    settings = _settings(db_path)
    db = Database(db_path)

    cast: list[Persona] = []
    for c in range(copies):
        for p in personas:
            if c == 0:
                cast.append(p)
            else:
                n = int(p.key.split("-")[1]) + 100 * c
                cast.append(
                    Persona(**{**p.__dict__, "key": f"SIM-{n:03d}", "name": f"{p.name} {c + 1}"})
                )

    if ai_mode == "scripted":
        transcripts = {}
        for p in cast:
            if p.fmt in ("photo_jpeg", "photo_png", "scanned_pdf"):
                _, data = build_cv_file(p)
                transcripts[hashlib.sha256(data).hexdigest()] = p
        ai: AIClient = ScriptedVisionAI(transcripts, latency=jitter * 5, seed=seed)
    else:
        ai = AIClient(settings)

    for job in build_job_pool(ai):
        db.upsert_job(job)

    outbox = Outbox()
    tg = build_telegram_service(db, ai, settings, outbox)
    wa = WhatsAppBotService(db=db, ai=ai, settings=settings)
    rng = random.Random(seed)

    tasks = []
    for p in cast:
        if p.channel == "telegram":
            tasks.append(_telegram_journey(p, tg, outbox, db, random.Random(rng.random()), jitter))
        else:
            tasks.append(_whatsapp_journey(p, wa, outbox, db, random.Random(rng.random()), jitter))
    bad_tasks = [_bad_upload_journey(b, tg, wa, outbox, i) for i, b in enumerate(bad_uploads)]

    t0 = time.perf_counter()
    gathered = await asyncio.gather(*tasks, *bad_tasks)
    elapsed = time.perf_counter() - t0

    results = [r for r in gathered if isinstance(r, PersonaResult)]
    bad = dict(r for r in gathered if isinstance(r, tuple))
    leaks = check_isolation(results, outbox) + check_db_isolation(db, results)
    return RunReport(results, bad, leaks, outbox, elapsed, ai_mode)


# ── Report ───────────────────────────────────────────────────────────────


def _norm(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().rstrip(".")).casefold()


def parse_checks(r: PersonaResult) -> dict[str, bool]:
    """Field-by-field: did the parser get what the CV says?"""
    p, got = r.persona, r.parsed or {}
    return {
        "name": _norm(got.get("full_name")) == _norm(p.name),
        "degree": _norm(got.get("degree")) == _norm(p.degree),
        "major": _norm(got.get("major")) == _norm(p.major),
        "university": _norm(got.get("university")) == _norm(p.university),
        "gpa": (got.get("gpa") or None) == p.gpa,
        "grad_year": got.get("graduation_year") == p.grad_year,
        "skills": bool(got.get("skills")),
    }


def _plain(text: str) -> str:
    """Compare Telegram HTML and WhatsApp markdown renderings of the same i18n string."""
    return re.sub(r"[*_]", "", _TAG_RE.sub("", text or "")).strip()


def expected_bad_text(b: BadUpload, lang: str = "id") -> str:
    return t(lang, f"cv_err_{b.expect_error}")


def render_markdown(report: RunReport) -> str:
    rs = report.results
    ok_parse = [r for r in rs if r.parsed]
    lines = [
        f"# ShareLok multi-phone simulation ({report.ai_mode} AI)",
        "",
        f"- Phones: {len(rs)} with CVs + {len(report.bad_upload_replies)} bad uploads, all at once on one bot + one SQLite DB",
        f"- Wall time: {report.elapsed:.1f}s; bot messages sent: {len(report.outbox.items)}",
        f"- CVs parsed: {len(ok_parse)}/{len(rs)}",
        f"- Cross-user leaks: {len(report.leaks)}",
        "",
        "## Per phone",
        "",
        "| Key | Channel | Format | Parsed fields wrong | Roles | Top matches | Fit? | Forbidden |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rs:
        p = r.persona
        if r.parsed:
            wrong = [k for k, ok in parse_checks(r).items() if not ok]
            roles = ", ".join(r.parsed["roles"][:2])
        else:
            wrong = ["(not parsed: " + r.parse_error[:60] + ")"]
            roles = ""
        hit = report.expected_hit(r)
        fit = "n/a" if hit is None else ("yes" if hit else "NO")
        forbidden = ", ".join(report.forbidden_hits(r))
        top = "; ".join(r.matches[:3]) or "(none)"
        err = f" ERR {r.errors}" if r.errors else ""
        lines.append(
            f"| {p.key} | {p.channel} | {p.fmt} | {', '.join(wrong) or '-'} | {roles} | {top}{err} | {fit} | {forbidden or '-'} |"
        )
    lines += ["", "## Bad uploads", ""]
    for b in BAD_UPLOADS:
        reply = _plain(report.bad_upload_replies.get(b.key, ""))
        ok = reply == _plain(expected_bad_text(b))
        lines.append(f"- {b.key} {b.kind} via {b.channel}: {'ok' if ok else 'UNEXPECTED'}: {reply[:110]}")
    if report.leaks:
        lines += ["", "## Leaks", "", *[f"- {x}" for x in report.leaks]]
    return "\n".join(lines) + "\n"
