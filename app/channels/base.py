from __future__ import annotations

from datetime import datetime, timezone
from html import escape
from urllib.parse import urlparse

from app.channels.prep import psikotes_link
from app.i18n import DEFAULT_LANG, Lang, greeting_for_hour, lang_of, short_date, t
from app.models import Job, StructuredCV, TailoringResult, User, UserCV


def is_local_url(url: str) -> bool:
    if not url:
        return True
    host = (urlparse(url).hostname or "").lower()
    return host in ("", "localhost", "127.0.0.1", "0.0.0.0")


def resolve_apply_link(
    job: Job,
    user_id: int,
    public_base_url: str,
    *,
    track_clicks: bool = False,
) -> str:
    """Return direct employer/job-site URL by default for maximum user trust.

    Only routes through /j/{short_code} when track_clicks=True and public_base_url is public.
    """
    if (
        not track_clicks
        or is_local_url(public_base_url)
        or not job.short_code
        or (job.apply_url or "").strip().lower().startswith("mailto:")
    ):
        return job.apply_url
    return f"{public_base_url.rstrip('/')}/j/{job.short_code}?u={user_id}"


_FORM_HOST_NEEDLES = (
    "forms.gle", "docs.google.com/forms", "forms.office.com", "forms.microsoft.com",
    "typeform.com", "jotform.com", "heyform.net", "//s.id/", "bit.ly", "tinyurl.com", "linktr.ee",
)


def apply_kind(url: str) -> str:
    """'email', 'form' (Google Form, short link...) or 'web' for an apply link."""
    u = (url or "").strip().lower()
    if u.startswith("mailto:"):
        return "email"
    if any(n in u for n in _FORM_HOST_NEEDLES):
        return "form"
    return "web"


def original_post_url(job: Job) -> str:
    """The aggregator post the job came from, when "Lamar" goes somewhere else.

    A form link (Google Form) usually doesn't say which position it is for, so people want to
    read the original post first.
    """
    src = (job.source_url or "").strip()
    if not src.lower().startswith(("http://", "https://")):
        return ""
    if src.rstrip("/") == (job.apply_url or "").strip().rstrip("/"):
        return ""
    return src


def url_host(url: str) -> str:
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def description_excerpt(text: str, max_len: int = 700) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= max_len:
        return clean
    return clean[:max_len].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"


def _compact_company_summary(company: str, summary: str, max_len: int = 90) -> str:
    text = " ".join((summary or "").split()).strip()
    if not text:
        return ""
    # Avoid repeating the company name if the summary starts with it
    if company and text.lower().startswith(company.lower()):
        return ""
    if len(text) <= max_len:
        return text
    cut = text[:max_len].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{cut}…"


def _greeting_prefix(lang: Lang = DEFAULT_LANG) -> str:
    hour = datetime.now(timezone.utc).hour + 7  # WIB/SGT approximate greeting
    return greeting_for_hour(hour, lang)


def format_deadline(deadline_at: datetime | None, lang: Lang = DEFAULT_LANG) -> str:
    if deadline_at is None:
        return t(lang, "deadline_rolling")
    now = datetime.now(timezone.utc)
    delta = deadline_at - now
    days = max(0, delta.days)
    date_str = short_date(deadline_at, lang)
    if days == 0:
        return t(lang, "deadline_today", date=date_str)
    if days == 1:
        return t(lang, "deadline_tomorrow", date=date_str)
    return t(lang, "deadline_days", days=days, date=date_str)


def format_freshness_badge(posted_at: datetime | None, lang: Lang = DEFAULT_LANG) -> str:
    """Return a concise urgency badge for jobs posted within the last 7 days."""
    if posted_at is None:
        return ""
    now = datetime.now(timezone.utc)
    posted = posted_at if posted_at.tzinfo else posted_at.replace(tzinfo=timezone.utc)
    age_hours = (now - posted).total_seconds() / 3600.0
    if age_hours < 0 or age_hours > 24 * 7:
        return ""
    if age_hours <= 24:
        return t(lang, "fresh_today")
    if age_hours <= 48:
        return t(lang, "fresh_yesterday")
    days = max(2, int(age_hours // 24))
    return t(lang, "fresh_days", days=days)


def format_posted_date(
    posted_at: datetime | None,
    created_at: datetime | None = None,
    lang: Lang = DEFAULT_LANG,
) -> str:
    """Always-visible human posting/discovery date label for job cards."""
    if posted_at is not None:
        dt_str = short_date(posted_at, lang)
        return f"Diposting {dt_str}" if lang == "id" else f"Posted {dt_str}"
    if created_at is not None:
        dt_str = short_date(created_at, lang)
        return f"Ditemukan {dt_str}" if lang == "id" else f"Listed {dt_str}"
    return ""


def format_cv_summary_html(cv: StructuredCV, lang: Lang = DEFAULT_LANG) -> str:
    roles = ", ".join(cv.inferred_roles) or t(lang, "cv_default_roles")
    skills = ", ".join(cv.skills[:10]) or t(lang, "cv_default_skills")
    degree = cv.degree or t(lang, "cv_default_degree")
    grad = t(lang, "cv_class_of", year=cv.graduation_year) if cv.graduation_year else ""
    lines = [
        t(lang, "cv_title"),
        "",
        t(lang, "cv_education", degree=escape(degree), grad=escape(grad)),
    ]
    # Optional production-parser fields: only shown when present (and not already in the degree line).
    major = (cv.major or "").strip()
    if major and major.lower() not in degree.lower():
        gpa = t(lang, "cv_gpa", gpa=escape(cv.gpa)) if cv.gpa else ""
        lines.append(t(lang, "cv_major", major=escape(major)) + gpa)
    elif cv.gpa:
        lines[-1] += t(lang, "cv_gpa", gpa=escape(cv.gpa))
    lines.append(t(lang, "cv_roles", roles=escape(roles)))
    lines.append(t(lang, "cv_skills", skills=escape(skills)))
    if cv.certifications:
        lines.append(t(lang, "cv_certs", certs=escape(", ".join(cv.certifications[:5]))))
    lines.extend(["", t(lang, "cv_confirm")])
    return "\n".join(lines)


def format_match_card_html(
    user: User,
    job: Job,
    score: float,
    fit_reasons: list[str],
    public_base_url: str,
    *,
    track_clicks: bool = False,
    aptly_base_url: str = "",
) -> str:
    lang = lang_of(user)
    first_name = (user.name or t(lang, "name_fallback")).split()[0]
    pct = max(0, min(99, int(round(score * 100))))  # truthful: no artificial floor
    apply_link = resolve_apply_link(job, user.id, public_base_url, track_clicks=track_clicks)
    compact_summary = _compact_company_summary(job.company, job.company_summary)

    lines = [
        t(lang, "card_header", greeting=_greeting_prefix(lang), name=escape(first_name), pct=pct),
        "",
        f"<b>{escape(job.title)}</b>",
        f"{escape(job.company)}" + (f" · {escape(compact_summary)}" if compact_summary else ""),
        f"📍 {escape(job.location)} · " + t(lang, "card_yoe", min_yoe=job.min_yoe, max_yoe=job.max_yoe),
    ]
    if job.salary_text:
        lines.append(f"💰 {escape(job.salary_text)}")
    fresh_badge = format_freshness_badge(job.posted_at, lang)
    deadline_line = f"⏳ {escape(format_deadline(job.deadline_at, lang))}"
    if fresh_badge:
        lines.append(f"{escape(fresh_badge)} · {deadline_line}")
    else:
        lines.append(deadline_line)

    if fit_reasons:
        lines.append("")
        lines.append(t(lang, "card_why"))
        for r in fit_reasons[:2]:
            lines.append(f"• {escape(r)}")

    if job.recruiter_contact:
        lines.append(f"\n👤 {escape(job.recruiter_contact)}")

    source = original_post_url(job)
    if source:
        lines.append(t(lang, "card_source", url=escape(source)))
    lines.append(f"🔗 {escape(apply_link)}")
    if user.channel == "whatsapp":
        # Telegram shows this as a URL button (AgentCore.match_buttons); WhatsApp can't.
        prep_url, prep_test = psikotes_link(job, aptly_base_url)
        if prep_url:
            lines.append(t(lang, "card_psikotes", test=escape(prep_test), url=escape(prep_url)))
    return "\n".join(lines)


def format_reminder_html(job: Job, apply_link: str, lang: Lang = DEFAULT_LANG) -> str:
    return t(
        lang,
        "reminder",
        title=escape(job.title),
        company=escape(job.company),
        deadline=escape(format_deadline(job.deadline_at, lang)),
        link=escape(apply_link),
    )


def vet_tailoring(user: User, cv: UserCV, job: Job, result: TailoringResult) -> TailoringResult:
    """Keep only what the tailored CV itself would print.

    Runs the same fact checks as the PDF/.docx renderers (``cv_docx.build_cv_content``, no AI
    call): AI bullet rewrites that the CV can't back up are dropped, and job-ad keywords the
    CV doesn't show move to ``unbacked_keywords`` so the card can list them as gaps.
    """
    from app.ai.cv_docx import build_cv_content

    try:
        content = build_cv_content(user, cv, job, result)
    except Exception:
        # Never let a renderer bug break the chat card; drop all rewrites to stay safe.
        return result.model_copy(update={"bullet_rewrites": [], "vetted": True})
    rejected = set(content.rejected_rewrites)
    unbacked = set(content.unbacked_keywords)
    return result.model_copy(
        update={
            "bullet_rewrites": [b for b in result.bullet_rewrites if b not in rejected],
            "ats_keywords": [k for k in result.ats_keywords if k not in unbacked],
            "unbacked_keywords": [k for k in result.ats_keywords if k in unbacked],
            "vetted": True,
        }
    )


def format_tailoring_html(job: Job, result: TailoringResult, lang: Lang = DEFAULT_LANG) -> str:
    """Tailoring card. Pass a result from ``vet_tailoring`` so only CV-backed bullets show."""
    from app.ai.id_extract import extract_hr_email

    kw = ", ".join(result.ats_keywords[:6])
    bullets = "\n".join(f"• {escape(b)}" for b in result.bullet_rewrites[:3])
    if not bullets and result.vetted:
        bullets = t(lang, "tailor_bullets_none")
    parts = [f"{t(lang, 'tailor_title', title=escape(job.title), company=escape(job.company))}\n"]
    if kw:
        parts.append(f"{t(lang, 'tailor_keywords')}\n<code>{escape(kw)}</code>\n")
    if result.unbacked_keywords:
        parts.append(f"{t(lang, 'tailor_gaps', keywords=escape(', '.join(result.unbacked_keywords[:6])))}\n")
    if bullets:
        parts.append(f"{t(lang, 'tailor_bullets')}\n{bullets}\n")
    parts.append(f"{t(lang, 'tailor_dm')}\n<i>{escape(result.recruiter_dm)}</i>")
    if result.email_subject or result.email_body:
        hr_email = (
            job.recruiter_contact.strip()
            if "@" in (job.recruiter_contact or "")
            else extract_hr_email(job.description_text)
        )
        email_lines = ["", t(lang, "tailor_email")]
        if hr_email:
            email_lines.append(f"To: <code>{escape(hr_email)}</code>")
        if result.email_subject:
            email_lines.append(f"Subject: <code>{escape(result.email_subject)}</code>")
        if result.email_body:
            email_lines.append(f"<i>{escape(result.email_body)}</i>")
        parts.append("\n".join(email_lines))
    return "\n".join(parts)
