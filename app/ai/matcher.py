from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.ai.client import AIClient, cosine_similarity
from app.i18n import DEFAULT_LANG, Lang, lang_of, t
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


# Appended to Gemini prompts so generated text comes back in the user's language.
_LANG_INSTRUCTIONS: dict[str, str] = {
    "en": "",
    "id": (
        "\n\nLANGUAGE: Write every human-readable output field in natural Bahasa Indonesia "
        "as used by Jakarta fresh graduates and HR teams. Keep job titles, tool/skill names and "
        "ATS keywords exactly as they appear in the job description (do not translate them)."
    ),
}

_DM_SPEC: dict[str, str] = {
    "en": "a warm, concise (<80 words) LinkedIn DM or email to the hiring team.",
    "id": (
        "a polite, concise (<90 words) LinkedIn DM or email to the HR / recruitment team in formal "
        "Bahasa Indonesia: open with 'Yth. Tim Rekrutmen <company>' or 'Selamat pagi/siang Bapak/Ibu', "
        "use 'saya' and 'Bapak/Ibu' (never 'kamu' or 'gue'), mention the role applied for, and close "
        "with 'Terima kasih atas waktu dan perhatiannya'."
    ),
}


def _skill_and_role_overlap(cv: UserCV, job: Job, lang: Lang = DEFAULT_LANG) -> tuple[float, list[str]]:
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
        reasons.append(t(lang, "reason_skills", skills=", ".join(matched_skills[:4])))
    if role_hit and cv.structured.inferred_roles:
        reasons.append(t(lang, "reason_track", role=cv.structured.inferred_roles[0]))
    if job.min_yoe == 0:
        reasons.append(t(lang, "reason_verified", max_yoe=job.max_yoe))
    if not reasons:
        reasons.append(t(lang, "reason_overall", company=job.company))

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
    lang = lang_of(user)
    scored: list[tuple[Job, float, list[str]]] = []

    for job in candidates:
        if not _passes_hard_filters(user, job):
            continue

        vec_sim = cosine_similarity(cv.embedding, job.embedding)
        overlap_score, reasons = _skill_and_role_overlap(cv, job, lang)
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
                f"{_LANG_INSTRUCTIONS[lang]}"
            )
            res = ai.generate_json(prompt, _FitReasonOutput)
            reasons = res.fit_reasons[:2] if (res and res.fit_reasons) else fallback_reasons
            enriched.append((job, score, reasons))
        return enriched

    return top


def tailor_cv_and_dm(user: User, cv: UserCV, job: Job, ai: AIClient) -> TailoringResult:
    """Generate ATS keywords, CV bullet rewrites, and a cold DM tailored to the job.

    For ``user.language == 'id'`` the bullets and DM are in Bahasa Indonesia, and
    the DM uses the formal register Indonesian HR expects (saya, Bapak/Ibu).
    """
    lang = lang_of(user)
    if ai.is_live:
        prompt = (
            "You are a sharp career coach for fresh graduates in Southeast Asia. "
            "Given the candidate's CV and the target full-time job, produce:\n"
            "1. ats_keywords: 4-6 high-priority keywords from the JD to include in the CV\n"
            "2. bullet_rewrites: 3 concise, metrics-oriented CV bullet suggestions tailored to this role\n"
            f"3. recruiter_dm: {_DM_SPEC[lang]}\n\n"
            f"CANDIDATE CV:\n{cv.raw_text[:5000]}\n\n"
            f"TARGET JOB:\n{job.title} at {job.company} ({job.location})\n"
            f"Recruiter: {job.recruiter_contact}\n"
            f"Description:\n{job.description_text[:3000]}"
            f"{_LANG_INSTRUCTIONS[lang]}"
        )
        res = ai.generate_json(prompt, TailoringResult)
        if res is not None and res.recruiter_dm:
            return res

    # Deterministic fallback when offline / no API key
    cv_skills_lower = {s.lower() for s in cv.structured.skills}
    missing = [s for s in job.skills_required if s.lower() not in cv_skills_lower][:5]
    ats_keywords = missing or job.skills_required[:5] or ["Entry-Level", "Cross-Functional", "Problem Solving"]

    skills = cv.structured.skills
    first_skill = skills[0] if skills else t(lang, "fb_skill_1")
    second_skill = skills[1] if len(skills) > 1 else t(lang, "fb_skill_2")
    name = cv.structured.full_name or user.name or t(lang, "fb_name")
    degree = cv.structured.degree
    degree_phrase = t(lang, "fb_degree_phrase", degree=degree) if degree else t(lang, "fb_degree_phrase_empty")

    bullets = [
        t(lang, "fb_bullet_1", skill_1=first_skill, skill_2=second_skill, title=job.title),
        t(lang, "fb_bullet_2", keywords=", ".join(ats_keywords[:3])),
        t(lang, "fb_bullet_3", degree=degree or t(lang, "fb_degree"), location=job.location),
    ]
    dm = t(
        lang,
        "fb_dm",
        company=job.company,
        name=name,
        degree_phrase=degree_phrase,
        skills=", ".join(skills[:3]) or t(lang, "fb_domain"),
        title=job.title,
        location=job.location,
    )
    return TailoringResult(ats_keywords=ats_keywords, bullet_rewrites=bullets, recruiter_dm=dm)
