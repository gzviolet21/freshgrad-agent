from __future__ import annotations

from datetime import datetime, timezone
from html import escape
from urllib.parse import urlparse

from app.models import Job, StructuredCV, TailoringResult, User


def is_local_url(url: str) -> bool:
    if not url:
        return True
    host = (urlparse(url).hostname or "").lower()
    return host in ("", "localhost", "127.0.0.1", "0.0.0.0")


def resolve_apply_link(job: Job, user_id: int, public_base_url: str) -> str:
    """Use direct employer URL when running locally so phones can open it; use tracked short URL in production."""
    if is_local_url(public_base_url) or not job.short_code:
        return job.apply_url
    return f"{public_base_url.rstrip('/')}/j/{job.short_code}?u={user_id}"


def _greeting_prefix() -> str:
    hour = datetime.now(timezone.utc).hour + 7  # WIB/SGT approximate greeting
    hour %= 24
    if hour < 12:
        return "Morning"
    if hour < 18:
        return "Afternoon"
    return "Evening"


def format_deadline(deadline_at: datetime | None) -> str:
    if deadline_at is None:
        return "Rolling applications"
    now = datetime.now(timezone.utc)
    delta = deadline_at - now
    days = max(0, delta.days)
    date_str = deadline_at.strftime("%a %d %b")
    if days == 0:
        return f"Closes today ({date_str})"
    if days == 1:
        return f"Closes tomorrow ({date_str})"
    return f"Closes in {days} days ({date_str})"


def format_cv_summary_html(cv: StructuredCV) -> str:
    roles = ", ".join(cv.inferred_roles) or "Generalist Graduate"
    skills = ", ".join(cv.skills[:10]) or "Not explicitly listed"
    degree = cv.degree or "Fresh Graduate"
    grad = f" (Class of {cv.graduation_year})" if cv.graduation_year else ""
    return (
        "<b>Got your CV! Here's what I extracted:</b>\n\n"
        f"🎓 <b>Education:</b> {escape(degree)}{escape(grad)}\n"
        f"🎯 <b>Inferred Target Roles:</b> {escape(roles)}\n"
        f"🛠 <b>Top Skills:</b> {escape(skills)}\n\n"
        "Does this look right?"
    )


def format_match_card_html(
    user: User,
    job: Job,
    score: float,
    fit_reasons: list[str],
    public_base_url: str,
) -> str:
    first_name = (user.name or "there").split()[0]
    pct = max(60, min(99, int(round(score * 100))))
    apply_link = resolve_apply_link(job, user.id, public_base_url)

    lines = [
        f"{_greeting_prefix()} {escape(first_name)}, 1 new match 🎯 <b>({pct}% CV fit)</b>",
        "",
        f"<b>{escape(job.title)}</b>",
        f"{escape(job.company)}" + (f" · {escape(job.company_summary)}" if job.company_summary else ""),
        f"📍 {escape(job.location)} · ✅ {job.min_yoe}–{job.max_yoe} YOE verified",
    ]
    if job.salary_text:
        lines.append(f"💰 {escape(job.salary_text)}")
    lines.append(f"⏳ {escape(format_deadline(job.deadline_at))}")

    if fit_reasons:
        lines.append("")
        lines.append("<b>✨ Why it fits your CV:</b>")
        for r in fit_reasons[:2]:
            lines.append(f"• {escape(r)}")

    if job.recruiter_contact:
        lines.append(f"\n👤 {escape(job.recruiter_contact)}")

    lines.append(f"🔗 {escape(apply_link)}")
    return "\n".join(lines)


def format_tailoring_html(job: Job, result: TailoringResult) -> str:
    kw = ", ".join(result.ats_keywords[:6])
    bullets = "\n".join(f"• {escape(b)}" for b in result.bullet_rewrites[:3])
    return (
        f"⚡ <b>Tailored Kit for {escape(job.title)} @ {escape(job.company)}</b>\n\n"
        f"<b>1. Priority ATS Keywords:</b>\n<code>{escape(kw)}</code>\n\n"
        f"<b>2. CV Bullet Tweaks:</b>\n{bullets}\n\n"
        f"<b>3. Ready-to-Send Recruiter DM:</b>\n"
        f"<i>{escape(result.recruiter_dm)}</i>"
    )
