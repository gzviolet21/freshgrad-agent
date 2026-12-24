"""Job card fits one phone screen + smaller fixes (Vi's recording #5-#10). Static checks on app.js/app.css."""
from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "app" / "web"
JS = (WEB / "app.js").read_text(encoding="utf-8")
CSS = (WEB / "app.css").read_text(encoding="utf-8")


def _fn(name: str) -> str:
    start = JS.index(f"function {name}(")
    return JS[start:JS.index("\nfunction ", start + 1)]


def test_card_facts_are_a_two_column_grid_without_industry_or_email() -> None:
    body = _fn("renderLoker")
    assert 'class="meta-pills meta-grid"' in body
    assert "job.industry ?" not in body and "ICONS.mail} ${esc(job.hr_email)}" not in body
    assert "fit_reasons.slice(0, 2)" in body
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in CSS
    assert "-webkit-line-clamp: 2" in CSS


def test_new_card_scrolls_to_top() -> None:
    assert "window.scrollTo({ top: 0 })" in _fn("renderLoker")


def test_compact_facts() -> None:
    assert "compactSalary(job.salary_text)" in JS and "compactDeadline(job.deadline_text)" in JS
    assert "compactLocation(job.location)" in JS


def test_one_apply_label_and_one_score() -> None:
    assert "bar_portal" not in _fn("applyLabel")
    assert "_PORTAL_HOST_RE" not in JS
    assert 'id="ctx-ats-btn"' not in _fn("renderLoker").replace('$("#ctx-ats-btn")', "")


def test_skip_button_is_not_muted_and_swipe_demo_runs_once() -> None:
    body = _fn("renderLoker")
    assert 'class="btn-bar is-skip" id="btn-skip"' in body
    assert ".btn-bar.is-skip { color: var(--text);" in CSS  # neutral, not red (round 2 #7)
    demo = _fn("maybePlaySwipeDemo")
    assert 'localStorage.getItem("sl_swipe_demo")' in demo and "prefers-reduced-motion" in demo
    assert "maybePlaySwipeDemo();" in body


def test_location_chip_says_what_jabodetabek_includes_and_profile_cta_is_sticky() -> None:
    assert '"Jabodetabek + Karawang, Serang"' in JS
    assert 'add_neg_ph: "Mis. outbound"' in JS
    assert 'class="btn btn-primary sticky-cta" id="btn-start-hunting"' in JS
    assert ".sticky-cta {" in CSS and "position: sticky;" in CSS


def test_anti_slop_and_ten_high_craft_transitions() -> None:
    assert "ICONS.spark" not in JS
    assert (WEB / "logo.jpg").exists() and (WEB / "logo.jpg").stat().st_size > 0
    for marker in (
        "toggleSquash",
        "attachHoldToConfirm",
        "attachMagnetic",
        "nav-pill-glider",
        "skeleton-handoff",
        "setButtonProgress",
        "--sheet-ox",
        "search-expand",
        "smoothVx",
        "liquid-heart",
    ):
        assert marker in JS or marker in CSS, marker
