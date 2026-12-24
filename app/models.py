from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal, Optional
from pydantic import BaseModel, Field


ChannelType = Literal["telegram", "whatsapp", "web"]
MatchStatus = Literal["sent", "saved", "applied", "interviewing", "dismissed"]


class StructuredCV(BaseModel):
    full_name: str = ""
    degree: str = ""
    university: str = ""
    graduation_year: Optional[int] = None
    skills: list[str] = Field(default_factory=list)
    inferred_roles: list[str] = Field(default_factory=list)
    # Up to 5 role pills offered in the bot's calibration keyboard. `inferred_roles` holds the
    # currently selected subset; keeping the full list lets users toggle a role back on.
    role_options: list[str] = Field(default_factory=list)
    projects_and_experience: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    summary: str = ""
    # Production CV parser fields (all defaulted so CVs stored before these existed still load).
    major: str = ""  # e.g. "Teknik Kimia" / "Computer Science"
    gpa: Optional[str] = None  # as written on the CV, e.g. "3.65/4.00" (IPK)
    certifications: list[str] = Field(default_factory=list)  # e.g. "Brevet A & B", "AK3 Umum"
    industries: list[str] = Field(default_factory=list)  # e.g. "Oil & Gas", "FMCG", "Banking"
    # Paid full-time work only; magang/internship, organisasi, asisten lab and volunteering excluded.
    estimated_fulltime_yoe: float = 0.0
    # How the CV was read and structured, e.g. "pdf:gemini", "pdf_multimodal:gemini", "docx:heuristic".
    parse_method: str = ""


class User(BaseModel):
    id: int
    channel: ChannelType = "telegram"
    channel_user_id: str
    name: str = ""
    target_locations: list[str] = Field(default_factory=list)
    needs_visa: Optional[bool] = None
    min_salary_usd: Optional[int] = None
    onboarding_step: str = "awaiting_cv"
    referral_code: str = ""
    referred_by: Optional[str] = None
    plan: Literal["free", "pro"] = "free"
    negative_keywords: list[str] = Field(default_factory=list)
    preferred_industries: list[str] = Field(default_factory=list)
    # Industries the user blocked from the feed (e.g. from the Lewati sheet); empty = none.
    blocked_industries: list[str] = Field(default_factory=list)
    min_salary_idr: Optional[int] = None
    salary_only: bool = False
    # Bot copy, match cards, CV tailoring and recruiter DMs language (see app/i18n.py).
    language: Literal["en", "id"] = "en"
    created_at: datetime


class UserCV(BaseModel):
    id: int
    user_id: int
    filename: str = ""
    raw_text: str
    structured: StructuredCV
    embedding: list[float] = Field(default_factory=list)
    updated_at: datetime


class Job(BaseModel):
    id: Optional[int] = None
    external_id: str
    source: str
    title: str
    company: str
    company_summary: str = ""
    location: str
    country: str = ""
    is_remote: bool = False
    work_mode: str = ""  # "remote", "hybrid", "onsite", or ""
    industry: str = ""
    min_yoe: int = 0
    max_yoe: int = 2
    is_fresh_grad: bool = True
    visa_sponsored: bool = True
    salary_text: str = ""
    posted_at: Optional[datetime] = None
    deadline_at: Optional[datetime] = None
    recruiter_contact: str = ""
    apply_url: str
    # The aggregator post we ingested this job from (Disnakerja, Loker.id, ...).
    # ``apply_url`` is the most direct link found in that post (careers page / ATS /
    # form) or the post itself when none was found. Empty for direct sources.
    source_url: str = ""
    short_code: str = ""
    description_text: str = ""
    skills_required: list[str] = Field(default_factory=list)
    embedding: list[float] = Field(default_factory=list)
    created_at: Optional[datetime] = None
    # Normalized company + title + city hash used for cross-source dedup
    # (see app/ingestion/dedup.py). Empty when the job can't be safely fingerprinted.
    fingerprint: str = ""
    # Transient ingestion-only signal: the source board itself flagged this posting
    # as open to fresh graduates (e.g. Kalibrr `is_open_to_fresh_grads`). Used by the
    # classifier to rescue valid entry-level titles our regex taxonomy doesn't know;
    # never persisted, since `is_fresh_grad` is the stored verdict.
    fresh_grad_hint: bool = False
    # Result of the last apply-link check (app/ingestion/link_check.py):
    # "" = never checked, "ok", "dead" (404/410/expired page; hidden from users), "unknown".
    link_status: str = ""


class Match(BaseModel):
    id: int
    user_id: int
    job_id: int
    score: float
    fit_reasons: list[str] = Field(default_factory=list)
    status: MatchStatus = "sent"
    dismiss_reason: Optional[str] = None
    dismiss_note: Optional[str] = None
    clicked_at: Optional[datetime] = None
    reminder_sent_at: Optional[datetime] = None
    created_at: datetime


class TailoringResult(BaseModel):
    ats_keywords: list[str] = Field(default_factory=list)
    bullet_rewrites: list[str] = Field(default_factory=list)
    recruiter_dm: str = ""
    email_subject: str = ""
    email_body: str = ""
    # Set by channels.base.vet_tailoring(): job-ad keywords the CV doesn't show, and
    # whether rewrites were fact-checked against the CV (the card then never shows unchecked ones).
    unbacked_keywords: list[str] = Field(default_factory=list)
    vetted: bool = False


def sanitize_posted_at(posted_at: Optional[datetime], now: Optional[datetime] = None) -> Optional[datetime]:
    """Repair a posting date that lands in the future.

    Boards often print dates without a year ("23 Des"); parsing assumes the current year, so a
    post from last December shows up as "posted 23 Dec" eleven days from now. More than a day
    ahead means: last year if that lands in the past, otherwise unknown (None).
    """
    if posted_at is None:
        return None
    ref = now or datetime.now(timezone.utc)
    dt = posted_at if posted_at.tzinfo else posted_at.replace(tzinfo=timezone.utc)
    if dt <= ref + timedelta(days=1):
        return posted_at
    try:
        last_year = dt.replace(year=dt.year - 1)
    except ValueError:  # 29 Feb
        last_year = dt.replace(year=dt.year - 1, day=28)
    return last_year if last_year <= ref else None


# Company names that are really a missing field ("Employer" with an "EM" avatar on the card).
PLACEHOLDER_COMPANIES = frozenset(
    {
        "", "-", "--", "n/a", "na", "none", "null", "unknown", "tba", "tbd",
        "employer", "company", "the company", "hiring company", "our client", "client",
        "confidential", "confidential company", "undisclosed", "anonymous", "private company",
        "perusahaan", "perusahaan swasta", "dirahasiakan", "rahasia", "pt", "pt.", "cv",
    }
)


def is_placeholder_company(company: str) -> bool:
    return " ".join((company or "").lower().split()).strip(" .,:;") in PLACEHOLDER_COMPANIES
