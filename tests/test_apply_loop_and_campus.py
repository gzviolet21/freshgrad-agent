"""Offline tests for Priority #1 (Tailored ATS PDF CV + HR Email Apply) and #2 (CDC UNS)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pymupdf

from app.ai.client import AIClient
from app.ai.cv_pdf import build_tailored_cv_pdf
from app.ai.id_extract import extract_email_subject_hint, extract_hr_email, fill_salary_and_deadline
from app.ai.matcher import tailor_cv_and_dm
from app.channels.base import format_tailoring_html
from app.channels.telegram_bot import TelegramBotService
from app.config import Settings
from app.db import Database
from app.ingestion.campus_boards import extract_cdc_uns_links, fetch_cdc_uns_jobs, parse_cdc_uns_detail
from app.models import Job, StructuredCV, TailoringResult, User, UserCV

NOW = datetime(2026, 12, 6, 6, 0, tzinfo=timezone.utc)


def _sample_cv(user_id: int) -> UserCV:
    return UserCV(
        id=1,
        user_id=user_id,
        filename="cv.pdf",
        raw_text="Rina Wijaya\nrina.wijaya@gmail.com | 081234567890 | linkedin.com/in/rinawijaya\nS1 Psikologi UGM 2025, IPK 3.72",
        structured=StructuredCV(
            full_name="Rina Wijaya",
            degree="S1 Psikologi",
            major="Psikologi Industri",
            university="Universitas Gadjah Mada",
            graduation_year=2025,
            gpa="3.72/4.00",
            skills=["Recruitment", "HRIS", "Interviewing", "Excel"],
            inferred_roles=["HR Generalist"],
            projects_and_experience=["Coordinated campus career expo with 400+ applicants"],
            certifications=["Certified HR Staff"],
            languages=["Indonesian", "English"],
        ),
        embedding=[],
        updated_at=NOW,
    )


def test_extract_hr_email_and_subject_hint() -> None:
    jd = (
        "Hubungi support@portal.com atau noreply@company.com untuk info teknis.\n"
        "Kirim CV terbaru Anda ke recruitment@solotekstil.co.id dengan subjek: HRD_NamaLengkap.\n"
        "Pertanyaan umum ke info@solotekstil.co.id atau dakm@unit.uns.ac.id."
    )
    assert extract_hr_email(jd) == "recruitment@solotekstil.co.id"
    assert extract_email_subject_hint(jd) == "HRD_NamaLengkap"

    job = Job(
        external_id="e1",
        source="lokerjogja:id",
        title="HR Generalist",
        company="PT Solo Tekstil",
        location="Surakarta, Indonesia",
        apply_url="https://example.com/e1",
        description_text=jd,
    )
    fill_salary_and_deadline(job, now=NOW)
    assert job.recruiter_contact == "recruitment@solotekstil.co.id"


def test_tailor_generates_email_and_format_renders_section_4() -> None:
    user = User(id=1, channel_user_id="1", name="Rina", language="id", created_at=NOW)
    cv = _sample_cv(user.id)
    job = Job(
        external_id="j1",
        source="lokerid:surakarta",
        title="HR Generalist",
        company="PT Batik Maju",
        location="Surakarta, Indonesia",
        recruiter_contact="hr@batikmaju.co.id",
        apply_url="https://example.com/j1",
        description_text="Kirim lamaran ke hr@batikmaju.co.id Subjek: Lamaran_HR_Nama. Skill: HRIS, Recruitment.",
        skills_required=["HRIS", "Onboarding"],
    )
    res = tailor_cv_and_dm(user, cv, job, AIClient(Settings(gemini_api_key="")))
    assert "Lamaran_HR_Nama" in res.email_subject
    assert "Rina Wijaya" in res.email_body
    html_card = format_tailoring_html(job, res, lang="id")
    assert "Email Lamaran Siap Kirim" in html_card
    assert "hr@batikmaju.co.id" in html_card
    assert "Lamaran_HR_Nama" in html_card


def test_build_tailored_cv_pdf_generates_selectable_ats_pdf() -> None:
    user = User(id=1, channel_user_id="1", name="Rina", target_locations=["Solo/Jogja"], language="id", created_at=NOW)
    cv = _sample_cv(user.id)
    job = Job(
        external_id="j1",
        source="lokerjogja:id",
        title="HR Generalist",
        company="PT Borneo Jogja",
        location="Sleman, DIY",
        apply_url="https://example.com/j1",
    )
    tailoring = TailoringResult(
        ats_keywords=["HRIS", "Talent Acquisition", "Onboarding"],
        bullet_rewrites=["Managed end-to-end campus screening for 400+ fresh-grad candidates."],
        recruiter_dm="Yth. Tim Rekrutmen",
    )
    filename, pdf_bytes = build_tailored_cv_pdf(user, cv, job, tailoring)
    assert filename.endswith(".pdf") and "Rina_Wijaya" in filename
    assert pdf_bytes.startswith(b"%PDF")

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    extracted = "\n".join(page.get_text() for page in doc)
    doc.close()
    assert "Rina Wijaya" in extracted
    assert "HR Generalist" in extracted
    # Job-ad keywords / rewrites the CV can't back up are not printed; the CV's own facts are.
    assert "Talent Acquisition" not in extracted
    assert "400+ fresh-grad candidates" not in extracted
    assert "400+ applicants" in extracted


def test_telegram_tailor_shows_pdf_button_and_sends_pdf_document(tmp_path) -> None:
    db = Database(tmp_path / "tg_pdf.db")
    cfg = Settings(gemini_api_key="", telegram_bot_token="")
    ai = AIClient(cfg)
    svc = TelegramBotService.__new__(TelegramBotService)
    svc.db = db
    svc.ai = ai
    svc.settings = cfg

    user, _ = db.get_or_create_user("777", name="Rina")
    user = db.update_user(user.id, language="id", onboarding_step="ready")
    cv = _sample_cv(user.id)
    db.upsert_user_cv(user.id, "cv.pdf", cv.raw_text, cv.structured, [])
    job, _ = db.upsert_job(
        Job(
            external_id="pdf-1",
            source="lokerjogja:id",
            title="HR Generalist",
            company="PT Jogja Karya",
            location="Yogyakarta",
            country="Indonesia",
            apply_url="https://example.com/pdf1",
            description_text="Kirim CV ke hrd@jogjakarya.co.id",
        )
    )
    assert job.id is not None

    edits: list[tuple[str, dict]] = []
    docs: list[dict] = []

    class _WaitMsg:
        async def edit_text(self, text, **kw):
            edits.append((text, kw))

        async def delete(self):
            return None

    class _Msg:
        chat_id = 777

        async def reply_text(self, text, **kw):
            return _WaitMsg()

        async def reply_document(self, **kw):
            docs.append(kw)

    async def _press(cb_data: str) -> None:
        q = SimpleNamespace(
            data=cb_data,
            message=_Msg(),
            answer=lambda *a, **k: asyncio.sleep(0),
        )
        upd = SimpleNamespace(
            callback_query=q,
            effective_user=SimpleNamespace(id=777, first_name="Rina"),
        )
        await svc.handle_callback(upd, SimpleNamespace())

    asyncio.run(_press(f"tailor:{job.id}"))
    assert len(edits) == 1
    markup = edits[0][1]["reply_markup"]
    assert markup.inline_keyboard[0][0].callback_data == f"cv_pdf:{job.id}"

    asyncio.run(_press(f"cv_pdf:{job.id}"))
    assert len(docs) == 1
    assert docs[0]["filename"].endswith(".pdf")
    assert docs[0]["document"].getvalue().startswith(b"%PDF")


CDC_LIST_HTML = """
<html><body>
  <a href="https://cdc.uns.ac.id/lowongan/site/9501/hr-generalist-solo">HR</a>
  <a href="https://cdc.uns.ac.id/lowongan/site/9502/operator-produksi">Op</a>
</body></html>
"""

_ID_MONTHS_SHORT = ("", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
_ID_MONTHS_LONG = (
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
)
from datetime import timedelta as _timedelta

_CDC_TODAY = datetime.now(timezone.utc)
_CDC_POSTED = _CDC_TODAY - _timedelta(days=2)
_CDC_DEADLINE = _CDC_TODAY + _timedelta(days=19)

CDC_OPEN_HTML = f"""
<html><body>
  <span>Lowongan Buka</span>
  <h1>HR Generalist</h1>
  <a href="https://cdc.uns.ac.id/lowongan/perusahaan/10/solo-tekstil">PT Solo Tekstil</a>
  <i class="fas fa-map-marker-alt"></i> Kota Surakarta, Jawa Tengah
  <span>Diposting {_CDC_POSTED.day:02d} {_ID_MONTHS_SHORT[_CDC_POSTED.month]} {_CDC_POSTED.year}</span>
  <div>Deskripsi Lowongan Membuka posisi HR Generalist S1 Psikologi/Manajemen. Kirim CV ke hr@solotekstil.co.id paling lambat {_CDC_DEADLINE.day} {_ID_MONTHS_LONG[_CDC_DEADLINE.month]} {_CDC_DEADLINE.year}.</div>
  <div>Lowongan Terkait</div>
</body></html>
"""

CDC_CLOSED_HTML = CDC_OPEN_HTML.replace("Lowongan Buka", "Lowongan Tutup")


def test_cdc_uns_parsing_and_mock_fetch() -> None:
    links = extract_cdc_uns_links(CDC_LIST_HTML)
    assert links == [
        "https://cdc.uns.ac.id/lowongan/site/9501/hr-generalist-solo",
        "https://cdc.uns.ac.id/lowongan/site/9502/operator-produksi",
    ]

    job = parse_cdc_uns_detail(CDC_OPEN_HTML, links[0], now=_CDC_TODAY)
    assert job is not None
    assert job.source == "cdc_uns:id"
    assert job.title == "HR Generalist"
    assert job.company == "PT Solo Tekstil"
    assert "Surakarta" in job.location
    assert job.recruiter_contact == "hr@solotekstil.co.id"
    assert job.deadline_at is not None

    assert parse_cdc_uns_detail(CDC_CLOSED_HTML, links[0], now=NOW) is None

    def handler(req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        if "/lowongan/site/index" in u:
            return httpx.Response(200, text=CDC_LIST_HTML if "page=1" in u else "<html></html>")
        if u.endswith("/9501/hr-generalist-solo"):
            return httpx.Response(200, text=CDC_OPEN_HTML)
        if u.endswith("/9502/operator-produksi"):
            return httpx.Response(200, text=CDC_OPEN_HTML.replace("HR Generalist", "Operator Produksi"))
        return httpx.Response(404)

    fetched = asyncio.run(fetch_cdc_uns_jobs(max_pages=1, transport=httpx.MockTransport(handler)))
    assert len(fetched) == 1
    assert fetched[0].external_id == "9501"
