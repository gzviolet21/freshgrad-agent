from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.ai.client import AIClient, cosine_similarity
from app.models import Job, TailoringResult, User, UserCV


class _FitReasonOutput(BaseModel):
    fit_reasons: list[str] = Field(default_factory=list)


_LOCATION_ALIASES: dict[str, list[str]] = {
    "jabodetabek": [
        "jabodetabek",
        "jakarta",
        "jakarta selatan",
        "jakarta pusat",
        "jakarta barat",
        "jakarta timur",
        "jakarta utara",
        "dki jakarta",
        "bogor",
        "depok",
        "tangerang",
        "tangerang selatan",
        "bsd",
        "serpong",
        "bekasi",
        "cikarang",
        "karawaci",
    ],
    "indonesia": [
        "indonesia",
        "jabodetabek",
        "jakarta",
        "bogor",
        "depok",
        "tangerang",
        "bekasi",
        "bsd",
        "serpong",
        "cikarang",
        "bandung",
        "surabaya",
        "yogyakarta",
        "bali",
        "id",
    ],
    "singapore": ["singapore", "sg"],
    "malaysia": ["malaysia", "kuala lumpur", "penang", "cyberjaya", "kl", "my"],
    "sea": ["indonesia", "jabodetabek", "jakarta", "singapore", "malaysia", "kuala lumpur", "sea", "southeast asia"],
    "remote": ["remote"],
}


def _location_matches(user: User, job: Job) -> bool:
    if not user.target_locations:
        return True
    job_loc = f"{job.location} {job.country}".lower()
    if job.is_remote and any("remote" in loc.lower() for loc in user.target_locations):
        return True

    for target in user.target_locations:
        t = target.lower().strip()
        if t in ("any", "all", "sea", "all sea"):
            return True
        aliases = _LOCATION_ALIASES.get(t, [t])
        if any(re.search(rf"\b{re.escape(alias)}\b", job_loc) for alias in aliases):
            return True
    return False


def _passes_hard_filters(user: User, job: Job) -> bool:
    if not job.is_fresh_grad or job.max_yoe > 2:
        return False
    if user.needs_visa is True and not job.visa_sponsored:
        return False
    if not _location_matches(user, job):
        return False
    title_lower = job.title.lower()
    for neg in user.negative_keywords:
        if neg.lower() in title_lower:
            return False
    return True


def _skill_and_role_overlap(cv: UserCV, job: Job) -> tuple[float, list[str]]:
    cv_skills = {s.lower() for s in cv.structured.skills}
    job_skills = {s.lower() for s in job.skills_required}
    job_text = f"{job.title} {job.description_text}".lower()

    matched_skills = [s for s in cv.structured.skills if s.lower() in job_skills or s.lower() in job_text]
    skill_score = min(1.0, len(matched_skills) / max(3, min(len(job_skills), 6))) if matched_skills else 0.0

    role_hit = any(
        any(tok in job.title.lower() for tok in role.lower().split() if len(tok) > 3)
        for role in cv.structured.inferred_roles
    )
    role_score = 1.0 if role_hit else 0.2

    reasons: list[str] = []
    if matched_skills:
        reasons.append(f"Matches your {', '.join(matched_skills[:4])} skills")
    if role_hit and cv.structured.inferred_roles:
        reasons.append(f"Aligned with your inferred track ({cv.structured.inferred_roles[0]})")
    if job.min_yoe == 0:
        reasons.append(f"Verified 0–{job.max_yoe} YOE fresh-grad full-time role")
    if not reasons:
        reasons.append(f"Strong overall profile fit for {job.company}")

    combined = 0.65 * skill_score + 0.35 * role_score
    return combined, reasons[:2]


def rank_jobs_for_user(
    user: User,
    cv: UserCV,
    candidates: list[Job],
    ai: AIClient,
    top_k: int = 3,
) -> list[tuple[Job, float, list[str]]]:
    """Hard-filter, score via vector similarity + CV overlap, and generate CV-specific reasons."""
    scored: list[tuple[Job, float, list[str]]] = []

    for job in candidates:
        if not _passes_hard_filters(user, job):
            continue

        vec_sim = cosine_similarity(cv.embedding, job.embedding)
        overlap_score, reasons = _skill_and_role_overlap(cv, job)
        final_score = round(min(0.99, 0.45 * vec_sim + 0.55 * overlap_score), 3)
        scored.append((job, final_score, reasons))

    scored.sort(key=lambda item: item[1], reverse=True)
    top = scored[:top_k]

    # Optionally enrich top match reasons with Gemini when live
    if ai.is_live:
        enriched: list[tuple[Job, float, list[str]]] = []
        for job, score, fallback_reasons in top:
            prompt = (
                "Write exactly 2 ultra-concise bullet points (max 14 words each) explaining why this "
                "full-time fresh-grad job fits the candidate's CV. Be specific to their skills/projects.\n\n"
                f"CV SUMMARY: {cv.structured.model_dump_json()}\n"
                f"JOB: {job.title} at {job.company} ({job.location}). Skills: {', '.join(job.skills_required)}. "
                f"Desc: {job.description_text[:1500]}"
            )
            res = ai.generate_json(prompt, _FitReasonOutput)
            reasons = res.fit_reasons[:2] if (res and res.fit_reasons) else fallback_reasons
            enriched.append((job, score, reasons))
        return enriched

    return top


def tailor_cv_and_dm(user: User, cv: UserCV, job: Job, ai: AIClient) -> TailoringResult:
    """Generate ATS keywords, CV bullet rewrites, and a cold DM tailored to the job."""
    if ai.is_live:
        prompt = (
            "You are a sharp career coach for fresh graduates in Southeast Asia. "
            "Given the candidate's CV and the target full-time job, produce:\n"
            "1. ats_keywords: 4-6 high-priority keywords from the JD to include in the CV\n"
            "2. bullet_rewrites: 3 concise, metrics-oriented CV bullet suggestions tailored to this role\n"
            "3. recruiter_dm: a warm, concise (<80 words) LinkedIn DM or email to the hiring team.\n\n"
            f"CANDIDATE CV:\n{cv.raw_text[:5000]}\n\n"
            f"TARGET JOB:\n{job.title} at {job.company} ({job.location})\n"
            f"Recruiter: {job.recruiter_contact}\n"
            f"Description:\n{job.description_text[:3000]}"
        )
        res = ai.generate_json(prompt, TailoringResult)
        if res is not None and res.recruiter_dm:
            return res

    # Deterministic fallback when offline / no API key
    cv_skills_lower = {s.lower() for s in cv.structured.skills}
    missing = [s for s in job.skills_required if s.lower() not in cv_skills_lower][:5]
    ats_keywords = missing or job.skills_required[:5] or ["Entry-Level", "Cross-Functional", "Problem Solving"]

    first_skill = cv.structured.skills[0] if cv.structured.skills else "analytical"
    second_skill = cv.structured.skills[1] if len(cv.structured.skills) > 1 else "project delivery"
    name = cv.structured.full_name or user.name or "a fresh graduate"

    bullets = [
        f"Highlight measurable impact from your {first_skill} / {second_skill} project directly tied to {job.title} requirements.",
        f"Mirror JD terminology ({', '.join(ats_keywords[:3])}) in your Skills and Experience sections to pass ATS screening.",
        f"Lead with your {cv.structured.degree or 'degree'} and availability for full-time work in {job.location}.",
    ]
    dm = (
        f"Hi {job.company} Early Careers team, I'm {name}, a {cv.structured.degree or 'fresh graduate'} "
        f"with hands-on experience in {', '.join(cv.structured.skills[:3]) or 'this domain'}. "
        f"I just applied for the {job.title} ({job.location}) role and would love to connect or share how "
        f"my projects align with your team. Thank you!"
    )
    return TailoringResult(ats_keywords=ats_keywords, bullet_rewrites=bullets, recruiter_dm=dm)
