"""Show the original post when "Lamar" goes to a Google Form (Vi, 2026-12-12).

A form link rarely names the position, so the card links the post it came from and the
Apply button opens a sheet with the post excerpt before the form.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.channels.base import (
    apply_kind,
    description_excerpt,
    format_match_card_html,
    original_post_url,
    url_host,
)
from app.config import Settings
from app.models import Job, User
from app.web_routes import _serialize_job

NOW = datetime.now(timezone.utc)
WEB = Path(__file__).resolve().parents[1] / "app" / "web"
JS = (WEB / "app.js").read_text(encoding="utf-8")
CSS = (WEB / "app.css").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")

FORM = "https://docs.google.com/forms/d/e/abc/viewform"
POST = "https://www.loker.id/lowongan-kerja-pt-kimia-farma-trading.html"


def _job(**kw) -> Job:
    data = dict(
        id=7,
        external_id="j7",
        source="jsearch:id",
        title="Lowongan Kerja PT. Kimia Farma Trading & Distribution",
        company="PT Kimia Farma Trading & Distribution",
        location="Jakarta",
        country="Indonesia",
        min_yoe=0,
        max_yoe=1,
        apply_url=FORM,
        source_url=POST,
        description_text="Dibutuhkan segera:\n  Apoteker Penanggung Jawab   (S1 Farmasi).  Fresh graduate welcome.",
    )
    data.update(kw)
    return Job(**data)


def _user() -> User:
    return User(id=1, channel_user_id="1", target_locations=["Indonesia"], created_at=NOW)


def test_apply_kind() -> None:
    assert apply_kind(FORM) == "form"
    assert apply_kind("https://forms.gle/xyz") == "form"
    assert apply_kind("mailto:hr@x.co.id") == "email"
    assert apply_kind("https://www.kalibrr.com/c/x/jobs/1/y") == "web"
    assert apply_kind("") == "web"


def test_original_post_url_only_when_it_adds_something() -> None:
    assert original_post_url(_job()) == POST
    assert original_post_url(_job(source_url="")) == ""
    assert original_post_url(_job(source_url=FORM + "/")) == ""
    assert original_post_url(_job(source_url="javascript:alert(1)")) == ""
    assert url_host(POST) == "loker.id"


def test_description_excerpt_collapses_whitespace_and_cuts_on_a_word() -> None:
    assert description_excerpt("a\n  b   c") == "a b c"
    out = description_excerpt("kata " * 300, 50)
    assert out.endswith("…") and len(out) <= 51 and "  " not in out


def test_telegram_card_shows_original_post_line() -> None:
    html = format_match_card_html(_user(), _job(), 0.8, ["S1 Farmasi"], "http://localhost:8000")
    assert "Postingan asli" in html or "Original post" in html
    assert POST in html
    assert html.index(POST) < html.index("🔗")
    plain = format_match_card_html(_user(), _job(source_url=""), 0.8, [], "http://localhost:8000")
    assert "Postingan asli" not in plain and "Original post" not in plain


def test_serialized_job_carries_source_and_form_kind() -> None:
    cfg = Settings(public_base_url="http://localhost:8000")
    data = _serialize_job(_user(), _job(), cfg, score=0.8, reasons=[])
    assert data["apply_kind"] == "form"
    assert data["source_url"] == POST and data["source_host"] == "loker.id"
    assert data["description_excerpt"].startswith("Dibutuhkan segera: Apoteker")


def test_web_card_links_post_and_form_apply_opens_sheet() -> None:
    assert "${sourceLinkHtml(job)}" in JS
    assert JS.count("${sourceLinkHtml(job)}") == 2  # feed card + saved list
    assert 'job.apply_kind === "form"' in JS and "data-form-apply" in JS
    assert "function openFormApplySheet(job)" in JS and 'tr("form_open_post")' in JS
    assert JS.count("${applyButtonHtml(job,") == 2
    assert "bindFormApply(root, () => job);" in JS
    assert "bindFormApply(root, (id) => state.savedItems.find" in JS
    assert 'source_link: "Lihat postingan asli · {host}"' in JS
    assert ".source-link {" in CSS and ".form-excerpt {" in CSS
    assert "app.js?v=14" in HTML and "app.css?v=14" in HTML
