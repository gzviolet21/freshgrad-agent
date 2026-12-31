"""Mobile-first Web UI routes & signed anonymous sessions on top of FastAPI + AgentCore."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import re
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import unquote

from fastapi import FastAPI, Header, HTTPException, Query, Request, Response

logger = logging.getLogger(__name__)
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from app.ai.client import AIClient
from app.ai.cv_parser import MAX_CV_BYTES, SUPPORTED_EXTS, CVValidationError, embed_cv, parse_cv_upload
from app.ai.cv_score import compute_cv_ats_score
from app.ai.id_extract import INDUSTRY_OPTIONS, classify_industry, extract_hr_email, extract_work_mode
from app.ai.matcher import (
    has_complete_card,
    merge_negative_keywords,
    negative_keyword_from_title,
    negative_keywords_from_title,
    rank_jobs_for_user,
    tailor_cv_and_dm,
    with_preview_locations,
)
from app.ai.cv_docx import (
    DOCX_MIME,
    build_blank_ats_template_docx,
    build_tailored_cv_docx,
)
from app.ai.cv_pdf import build_tailored_cv_pdf
from app.deck_cache import DeckCache
from app.ingestion.link_check import filter_dead_links
from app.channels.base import (
    _compact_company_summary,
    apply_kind,
    description_excerpt,
    original_post_url,
    url_host,
    format_deadline,
    format_freshness_badge,
    format_posted_date,
    resolve_apply_link,
    vet_tailoring,
)
from app.ai.budget import DailyBudget
from app.channels.core import AgentCore
from app.channels.prep import psikotes_link
from app.config import Settings
from app.db import Database
from app.i18n import SUPPORTED_LANGS, Lang, lang_of, t
from app.ingestion.dedup import normalize_company, normalize_title
from app.models import Job, MatchStatus, User, UserCV
from app.referral import parse_start_payload

WEB_DIR = Path(__file__).resolve().parent / "web"
_STATIC_ALLOWLIST: dict[str, str] = {
    "app.css": "text/css; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
    "logo.jpg": "image/jpeg",
}
_SESSION_COOKIE = "sharelok_sid"
_SESSION_MAX_AGE = 60 * 60 * 24 * 90  # 90 days
_NO_VISA_LOCATIONS = {
    "jabodetabek",
    "bandung/jabar",
    "solo/jogja",
    "solo_jogja",
    "semarang/jateng",
    "surabaya/jatim",
    "bali/nusra",
    "sumatera",
    "kalimantan/sulawesi",
    "indonesia",
    "remote",
}
_TAG_STRIP_RE = re.compile(r"<[^>]+>")


class _RateLimiter:
    """Thread-safe sliding-window rate limiter for AI-backed web endpoints."""

    def __init__(self, max_requests: int = 20, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        if self.max_requests <= 0:
            return
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                raise HTTPException(
                    status_code=429,
                    detail="Terlalu banyak permintaan. Tunggu sebentar lalu coba lagi ya.",
                )
            bucket.append(now)


class _DailyBudgetLimiter:
    """Global UTC-day cap across all AI-backed web routes.

    Persisted in SQLite (``ai_usage`` table, bucket ``web_ai``) so auto-deploys and
    restarts no longer reset today's count.
    """

    def __init__(self, max_daily: int = 2500, db_path: Optional[Path] = None) -> None:
        self.max_daily = max_daily
        self._budget = DailyBudget(db_path, "web_ai", max_daily) if db_path is not None else None
        self._lock = threading.Lock()
        self._day = ""
        self._count = 0

    def check(self) -> None:
        if self.max_daily <= 0:
            return
        if self._budget is not None:
            allowed = self._budget.consume()
        else:
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            with self._lock:
                if self._day != today:
                    self._day = today
                    self._count = 0
                allowed = self._count < self.max_daily
                if allowed:
                    self._count += 1
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Batas harian AI ShareLok sedang penuh. Coba lagi besok ya.",
            )


def _client_ip(request: Request) -> str:
    fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if fwd:
        return fwd
    return request.client.host if request.client else "unknown"


class WebPreferencesPatch(BaseModel):
    name: Optional[str] = None
    target_locations: Optional[list[str]] = None
    inferred_roles: Optional[list[str]] = None
    negative_keywords: Optional[list[str]] = None
    preferred_industries: Optional[list[str]] = None
    blocked_industries: Optional[list[str]] = None
    min_salary_idr: Optional[int] = None
    salary_only: Optional[bool] = None
    language: Optional[Literal["en", "id"]] = None
    needs_visa: Optional[bool] = None


class WebMatchAction(BaseModel):
    action: Literal["save", "saved", "applied", "interviewing", "dismiss", "undo", "seen"]
    reason: Optional[Literal["domain", "senior", "location", "industry", "custom"]] = None
    custom_reason: Optional[str] = None
    block_custom_keyword: bool = False
    # undo only: also drop the keyword(s) that skipping this job ("domain" or custom block) added.
    unblock: bool = False
    unblock_keyword: Optional[str] = None
    unblock_keywords: Optional[list[str]] = None
    # undo only: also drop the industry that skipping this job ("industry" reason) blocked.
    unblock_industry: bool = False
    score: Optional[float] = None
    fit_reasons: Optional[list[str]] = None


class WebMatchBatchRequest(BaseModel):
    limit: int = 3
    exclude_ids: list[int] = []
    mark_first_sent: bool = True


_ACTION_STATUS_MAP: dict[str, MatchStatus] = {
    "save": "saved",
    "saved": "saved",
    "applied": "applied",
    "interviewing": "interviewing",
    "dismiss": "dismissed",
    "undo": "sent",
    "seen": "sent",
}


class WebChatRequest(BaseModel):
    message: str


def _resolve_signing_secret(cfg: Settings, db: Database) -> str:
    web_secret = (cfg.web_session_secret or "").strip()
    if web_secret and not web_secret.lower().startswith("your_"):
        return web_secret
    admin_secret = (cfg.admin_api_token or "").strip()
    if admin_secret and not admin_secret.lower().startswith("your_"):
        logger.warning("WEB_SESSION_SECRET is unset; falling back to ADMIN_API_TOKEN for web cookie signing.")
        return admin_secret
    secret_file = db.db_path.parent / ".web_session_secret"
    try:
        if secret_file.exists():
            stored = secret_file.read_text(encoding="utf-8").strip()
            if stored:
                return stored
        generated = secrets.token_hex(32)
        secret_file.write_text(generated, encoding="utf-8")
        return generated
    except Exception:
        return secrets.token_hex(32)


def _sign_sid(sid: str, secret: str) -> str:
    sig = hmac.new(secret.encode("utf-8"), sid.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return f"{sid}.{sig}"


def _verify_sid(cookie_val: Optional[str], secret: str) -> Optional[str]:
    if not cookie_val or "." not in cookie_val:
        return None
    sid, _, supplied = cookie_val.partition(".")
    if not sid or len(supplied) != 32:
        return None
    expected = hmac.new(secret.encode("utf-8"), sid.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    if secrets.compare_digest(supplied, expected):
        return sid
    return None


def _clean_industries(values: Optional[list[str]]) -> Optional[list[str]]:
    """Keep only canonical industry names, deduped, in the given order (None = unchanged)."""
    if values is None:
        return None
    canon = {i.lower(): i for i in INDUSTRY_OPTIONS}
    out: list[str] = []
    for v in values:
        name = canon.get((v or "").strip().lower())
        if name and name not in out:
            out.append(name)
    return out


def _job_industry(job: Job) -> str:
    return job.industry or classify_industry(job.title, job.company, job.company_summary, job.description_text)


def _plain(html_text: str) -> str:
    return _TAG_STRIP_RE.sub("", html_text or "").strip()


def _serialize_cv(cv: Optional[UserCV], lang: Lang) -> tuple[Optional[dict], Optional[dict]]:
    if cv is None:
        return None, None
    s = cv.structured
    return (
        {
            "filename": cv.filename,
            "full_name": s.full_name,
            "degree": s.degree,
            "major": s.major,
            "university": s.university,
            "graduation_year": s.graduation_year,
            "gpa": s.gpa,
            "skills": s.skills[:15],
            "inferred_roles": s.inferred_roles,
            "role_options": s.role_options or s.inferred_roles,
            "certifications": s.certifications[:6],
            "projects_and_experience": s.projects_and_experience[:5],
            "parse_method": s.parse_method,
        },
        compute_cv_ats_score(cv, lang=lang),
    )


def _serialize_user(user: User) -> dict[str, object]:
    return {
        "id": user.id,
        "name": user.name,
        "channel": user.channel,
        "target_locations": user.target_locations,
        "needs_visa": user.needs_visa,
        "negative_keywords": user.negative_keywords,
        "preferred_industries": user.preferred_industries,
        "blocked_industries": user.blocked_industries,
        "min_salary_idr": user.min_salary_idr,
        "salary_only": user.salary_only,
        "language": user.language,
        "onboarding_step": user.onboarding_step,
    }


def _serialize_job(
    user: User,
    job: Job,
    cfg: Settings,
    *,
    score: Optional[float] = None,
    reasons: Optional[list[str]] = None,
    status: Optional[MatchStatus] = None,
) -> dict[str, object]:
    lang = lang_of(user)
    hr_email = (
        job.recruiter_contact.strip()
        if "@" in (job.recruiter_contact or "")
        else extract_hr_email(job.description_text)
    )
    apply_url = resolve_apply_link(job, user.id, cfg.public_base_url, track_clicks=cfg.track_apply_links)
    psikotes_url, psikotes_test = psikotes_link(job, cfg.aptly_base_url, src="sharelok_web")
    work_mode = job.work_mode or extract_work_mode(job.description_text, is_remote=job.is_remote)
    industry = job.industry or classify_industry(
        job.title, job.company, job.company_summary, job.description_text
    )
    return {
        "id": job.id,
        "title": job.title,
        "company": job.company,
        "company_summary": _compact_company_summary(job.company, job.company_summary, max_len=110),
        "location": job.location,
        "is_remote": job.is_remote,
        "work_mode": work_mode,
        "industry": industry,
        "min_yoe": job.min_yoe,
        "max_yoe": job.max_yoe,
        "salary_text": job.salary_text,
        "has_salary": bool((job.salary_text or "").strip()),
        "posted_date_text": format_posted_date(job.posted_at, job.created_at, lang),
        "freshness_badge": format_freshness_badge(job.posted_at, lang),
        "deadline_text": format_deadline(job.deadline_at, lang),
        "apply_url": apply_url,
        "apply_target_url": job.apply_url,
        "apply_kind": apply_kind(job.apply_url),
        "psikotes_url": psikotes_url,
        "psikotes_test": psikotes_test,
        "source_url": original_post_url(job),
        "source_host": url_host(original_post_url(job)),
        "description_excerpt": description_excerpt(job.description_text),
        "hr_email": hr_email,
        "fit_reasons": reasons or [],
        "score_pct": max(0, min(99, int(round(score * 100)))) if score is not None else None,
        "status": status,
        "skills_required": job.skills_required[:8],
    }


def register_web_routes(
    app: FastAPI,
    db: Database,
    ai: AIClient,
    cfg: Settings,
    *,
    rate_limit: int = 20,
    rate_window_seconds: int = 60,
) -> None:
    """Mount the mobile-first Web UI and `/api/web/*` JSON routes onto ``app``."""
    secret = _resolve_signing_secret(cfg, db)
    core = AgentCore(db=db, ai=ai, settings=cfg)
    limiter = _RateLimiter(max_requests=rate_limit, window_seconds=rate_window_seconds)
    daily_limiter = _DailyBudgetLimiter(max_daily=cfg.max_daily_ai_calls, db_path=db.db_path)
    app.state.web_rate_limiter = limiter
    app.state.web_daily_limiter = daily_limiter

    def _check_links_in_background(ranked: list[tuple[Job, float, list[str]]]) -> None:
        # Link checks stay off the request path: dead links found here are hidden from the
        # next batch (and the 6-hourly sweep covers the rest of the pool).
        if not cfg.verify_apply_links or not ranked:
            return
        threading.Thread(
            target=filter_dead_links, args=(db, list(ranked), lambda r: r[0]), daemon=True,
            name="deck-link-check",
        ).start()

    deck_cache = DeckCache(on_new_items=_check_links_in_background)
    app.state.deck_cache = deck_cache

    def _check_ai_limits(request: Request, user_id: Optional[int] = None) -> None:
        limiter.check(f"ip:{_client_ip(request)}")
        if user_id is not None and user_id != 0:
            limiter.check(f"ai:{user_id}")
        daily_limiter.check()

    def _get_existing_session(request: Request) -> Optional[User]:
        raw_cookie = request.cookies.get(_SESSION_COOKIE)
        sid = _verify_sid(raw_cookie, secret)
        if not sid:
            return None
        return db.get_user_by_channel_id("web", sid)

    def _anonymous_user_payload() -> dict[str, object]:
        return {
            "id": None,
            "name": "",
            "channel": "web",
            "target_locations": [],
            "needs_visa": None,
            "negative_keywords": [],
            "preferred_industries": [],
            "blocked_industries": [],
            "min_salary_idr": None,
            "salary_only": False,
            "language": "id",
            "onboarding_step": "awaiting_cv",
        }

    def _extract_web_attribution(request: Request):
        raw = (request.headers.get("x-sharelok-ref") or request.query_params.get("ref") or "").strip()
        if not raw:
            src_param = (request.query_params.get("src") or "").strip()
            if src_param:
                raw = src_param if src_param.lower().startswith("src_") else f"src_{src_param}"
        return parse_start_payload(raw)

    def _get_or_init_session(request: Request) -> tuple[User, bool, str]:
        raw_cookie = request.cookies.get(_SESSION_COOKIE)
        sid = _verify_sid(raw_cookie, secret)
        is_new_cookie = False
        if not sid:
            sid = uuid.uuid4().hex
            is_new_cookie = True
        payload = _extract_web_attribution(request)
        # Default Web UI users to Bahasa Indonesia on first visit in a single write.
        user, _ = db.get_or_create_user(
            sid,
            name="",
            channel="web",
            default_language="id",
            referred_by=payload.referral_code,
            signup_source=payload.source,
        )
        return user, is_new_cookie, _sign_sid(sid, secret)

    def _recent_match_summary(user: User) -> tuple[int, Optional[dict[str, object]]]:
        recent_matches = db.list_user_matches(user.id, limit=50)
        saved_count = sum(1 for m, _ in recent_matches if m.status in ("saved", "applied", "interviewing"))
        last_job_data = None
        if recent_matches:
            m0, j0 = recent_matches[0]
            if m0.status != "dismissed":
                last_job_data = _serialize_job(
                    user,
                    j0,
                    cfg,
                    score=m0.score,
                    reasons=m0.fit_reasons,
                    status=m0.status,
                )
        return saved_count, last_job_data

    def _attach_cookie(response: Response, signed_cookie: str, is_new: bool) -> None:
        if not is_new:
            return
        response.set_cookie(
            key=_SESSION_COOKIE,
            value=signed_cookie,
            max_age=_SESSION_MAX_AGE,
            httponly=True,
            samesite="lax",
            secure=cfg.public_base_url.lower().startswith("https://"),
            path="/",
        )

    @app.get("/", response_class=HTMLResponse)
    def web_index() -> HTMLResponse:
        index_path = WEB_DIR / "index.html"
        if not index_path.exists():
            raise HTTPException(status_code=404, detail="Web UI not found")
        return HTMLResponse(index_path.read_text(encoding="utf-8"))

    @app.get("/static/{filename}")
    def web_static(filename: str, v: Optional[str] = Query(default=None)) -> FileResponse:
        media_type = _STATIC_ALLOWLIST.get(filename)
        if not media_type:
            raise HTTPException(status_code=404, detail="Asset not found")
        target = WEB_DIR / filename
        if not target.exists():
            raise HTTPException(status_code=404, detail="Asset not found")
        if v:
            cache_hdr = "public, max-age=604800, immutable"
        elif filename == "logo.jpg":
            cache_hdr = "public, max-age=86400"
        else:
            cache_hdr = "no-cache"
        return FileResponse(target, media_type=media_type, headers={"Cache-Control": cache_hdr})

    @app.get("/api/web/sample-match")
    def web_sample_match(lang: str = Query(default="id")) -> JSONResponse:
        """Read-only sample match card for visitors before uploading a CV."""
        ui_lang: Lang = "en" if lang == "en" else "id"
        active = [j for j in db._get_active_fresh_grad_jobs(max_stale_days=7, limit=40) if has_complete_card(j)]
        if not active:
            return JSONResponse({"job": None, "active_jobs_count": 0})
        # Prefer an Indonesian role with salary/skills so the preview showcases rich metadata.
        best = max(
            active,
            key=lambda j: (
                1 if j.country == "Indonesia" else 0,
                1 if (j.salary_text or "").strip() else 0,
                len(j.skills_required),
            ),
        )
        sample_user = User(
            id=0,
            channel="web",
            channel_user_id="preview",
            language=ui_lang,
            created_at=datetime.now(timezone.utc),
        )
        reasons = (
            [
                "Sample match preview — upload your CV for personalized AI fit scoring.",
                "Includes tailored ATS CV (.docx / .pdf) and ready-to-send HR DM.",
            ]
            if ui_lang == "en"
            else [
                "Contoh kartu kecocokan — upload CV kamu untuk skor AI personal.",
                "Termasuk CV ATS tailored (.docx / .pdf) & template DM HR siap kirim.",
            ]
        )
        card = _serialize_job(sample_user, best, cfg, score=0.89, reasons=reasons)
        card["apply_url"] = best.apply_url
        return JSONResponse({"job": card, "active_jobs_count": len(active)})

    @app.get("/api/web/me")
    def web_me(request: Request) -> JSONResponse:
        user = _get_existing_session(request)
        active_count = db.count_active_fresh_grad_jobs()
        if user is None:
            return JSONResponse(
                {
                    "user": _anonymous_user_payload(),
                    "cv": None,
                    "ats_score": None,
                    "saved_count": 0,
                    "active_jobs_count": active_count,
                    "last_job": None,
                }
            )
        lang = lang_of(user)
        cv_obj = db.get_user_cv(user.id)
        cv_data, ats_score = _serialize_cv(cv_obj, lang)
        saved_count, last_job_data = _recent_match_summary(user)
        return JSONResponse(
            {
                "user": _serialize_user(user),
                "cv": cv_data,
                "ats_score": ats_score,
                "saved_count": saved_count,
                "active_jobs_count": active_count,
                "last_job": last_job_data,
            }
        )

    @app.post("/api/web/cv")
    async def web_upload_cv(
        request: Request,
        x_filename: Optional[str] = Header(default="cv.pdf"),
        content_length: Optional[int] = Header(default=None),
    ) -> JSONResponse:
        existing = await asyncio.to_thread(_get_existing_session, request)
        _check_ai_limits(request, existing.id if existing is not None else None)
        lang = lang_of(existing) if existing is not None else "id"

        filename = Path(unquote(x_filename or "cv.pdf")).name or "cv.pdf"
        if Path(filename).suffix.lower() not in SUPPORTED_EXTS:
            raise HTTPException(status_code=400, detail=_plain(t(lang, "cv_err_unsupported_type")))

        if content_length is not None and content_length > MAX_CV_BYTES:
            raise HTTPException(status_code=413, detail=_plain(t(lang, "cv_err_too_large")))

        chunks: list[bytes] = []
        total_bytes = 0
        async for chunk in request.stream():
            total_bytes += len(chunk)
            if total_bytes > MAX_CV_BYTES:
                raise HTTPException(status_code=413, detail=_plain(t(lang, "cv_err_too_large")))
            chunks.append(chunk)
        file_bytes = b"".join(chunks)
        if not file_bytes:
            raise HTTPException(status_code=400, detail=_plain(t(lang, "cv_err_empty_cv")))

        user, is_new, cookie_val = await asyncio.to_thread(_get_or_init_session, request)
        lang = lang_of(user)

        try:
            structured, _ = await asyncio.to_thread(core.handle_cv_bytes, user, filename, file_bytes)
        except CVValidationError as exc:
            raise HTTPException(status_code=400, detail=_plain(t(lang, f"cv_err_{exc.code}"))) from exc

        def _finish_upload() -> tuple[User, Optional[dict[str, object]], Optional[dict[str, object]]]:
            nonlocal user
            if structured.full_name and not user.name:
                user = db.update_user(user.id, name=structured.full_name)
            else:
                user = db.get_user(user.id) or user

            # Auto-ready once user has CV + locations (or preserve ready).
            if user.target_locations:
                user = db.update_user(user.id, onboarding_step="ready")

            cv_obj = db.get_user_cv(user.id)
            cv_data, ats_score = _serialize_cv(cv_obj, lang_of(user))
            return user, cv_data, ats_score

        user, cv_data, ats_score = await asyncio.to_thread(_finish_upload)
        resp = JSONResponse({"user": _serialize_user(user), "cv": cv_data, "ats_score": ats_score})
        _attach_cookie(resp, cookie_val, is_new)
        return resp

    @app.patch("/api/web/preferences")
    def web_preferences(request: Request, body: WebPreferencesPatch) -> JSONResponse:
        user, is_new, cookie_val = _get_or_init_session(request)

        new_locs = body.target_locations
        needs_visa = body.needs_visa
        if new_locs is not None and needs_visa is None:
            if new_locs and all(loc.lower() in _NO_VISA_LOCATIONS for loc in new_locs):
                needs_visa = False

        if body.language is not None and body.language not in SUPPORTED_LANGS:
            raise HTTPException(status_code=400, detail="Unsupported language")

        cv_obj = db.get_user_cv(user.id)
        if body.inferred_roles is not None and cv_obj is not None:
            cleaned_roles = [r.strip() for r in body.inferred_roles if r.strip()][:5]
            if cleaned_roles:
                cv_obj.structured.inferred_roles = cleaned_roles
                options = list(cv_obj.structured.role_options or [])
                for r in cleaned_roles:
                    if r not in options:
                        options.append(r)
                cv_obj.structured.role_options = options[:6]
                emb = embed_cv(cv_obj.structured, ai)
                db.upsert_user_cv(user.id, cv_obj.filename, cv_obj.raw_text, cv_obj.structured, emb)

        next_step = None
        if cv_obj is not None and (new_locs if new_locs is not None else user.target_locations):
            next_step = "ready"

        user = db.update_user(
            user.id,
            name=body.name,
            target_locations=new_locs,
            needs_visa=needs_visa,
            negative_keywords=body.negative_keywords,
            preferred_industries=body.preferred_industries,
            blocked_industries=_clean_industries(body.blocked_industries),
            min_salary_idr=body.min_salary_idr,
            salary_only=body.salary_only,
            language=body.language,
            onboarding_step=next_step,
        )
        lang = lang_of(user)
        cv_data, ats_score = _serialize_cv(db.get_user_cv(user.id), lang)
        resp = JSONResponse({"user": _serialize_user(user), "cv": cv_data, "ats_score": ats_score})
        _attach_cookie(resp, cookie_val, is_new)
        return resp

    @app.post("/api/web/match/next")
    def web_next_match(request: Request) -> JSONResponse:
        user, is_new, cookie_val = _get_or_init_session(request)
        _check_ai_limits(request, user.id)
        lang = lang_of(user)
        cv_obj = db.get_user_cv(user.id)
        if cv_obj is None:
            resp = JSONResponse({"job": None, "message": t(lang, "need_cv_first")})
            _attach_cookie(resp, cookie_val, is_new)
            return resp

        candidates = db.list_unmatched_fresh_grad_jobs(user.id)
        # No locations picked yet: match Indonesia-wide + remote so the deck shows right after upload.
        ranked = rank_jobs_for_user(with_preview_locations(user), cv_obj, candidates, ai, 4)
        ranked = filter_dead_links(db, ranked, lambda r: r[0], enabled=cfg.verify_apply_links)[:1]
        if not ranked:
            resp = JSONResponse({"job": None, "message": t(lang, "caught_up")})
            _attach_cookie(resp, cookie_val, is_new)
            return resp

        job, score, reasons = ranked[0]
        assert job.id is not None
        db.create_match(user.id, job.id, score, reasons)
        resp = JSONResponse(
            {
                "job": _serialize_job(user, job, cfg, score=score, reasons=reasons, status="sent"),
                "message": None,
            }
        )
        _attach_cookie(resp, cookie_val, is_new)
        return resp

    @app.post("/api/web/match/batch")
    def web_match_batch(
        request: Request,
        body: Optional[WebMatchBatchRequest] = None,
    ) -> JSONResponse:
        user, is_new, cookie_val = _get_or_init_session(request)
        _check_ai_limits(request, user.id)
        lang = lang_of(user)
        cv_obj = db.get_user_cv(user.id)
        if cv_obj is None:
            resp = JSONResponse({"jobs": [], "message": t(lang, "need_cv_first")})
            _attach_cookie(resp, cookie_val, is_new)
            return resp

        req = body or WebMatchBatchRequest()
        limit = max(1, min(10, req.limit))
        excluded = set(req.exclude_ids or [])

        def compute(extra_exclude: set[int]) -> list[tuple[Job, float, list[str]]]:
            # One ranking (and one Gemini judge call) fills the user's deck; see app/deck_cache.py.
            seen_role_keys: set[tuple[str, str]] = set()
            for _m, mj in db.list_user_matches(user.id, limit=200):
                comp = normalize_company(mj.company)
                title = normalize_title(mj.title)
                if comp and title:
                    seen_role_keys.add((comp, title))
            candidates = []
            for j in db.list_unmatched_fresh_grad_jobs(user.id):
                if j.id is None or j.id in extra_exclude or j.link_status == "dead":
                    continue
                comp = normalize_company(j.company)
                title = normalize_title(j.title)
                if comp and title and (comp, title) in seen_role_keys:
                    continue
                candidates.append(j)
            size = deck_cache.fill_size
            return rank_jobs_for_user(
                with_preview_locations(user), cv_obj, candidates, ai, size, judge_pool_size=size
            )

        matched_ids = db.matched_job_ids(user.id)
        matched_role_keys: set[tuple[str, str]] = set()
        for _m, mj in db.list_user_matches(user.id, limit=200):
            comp, title = normalize_company(mj.company), normalize_title(mj.title)
            if comp and title:
                matched_role_keys.add((comp, title))

        def is_available(job_id: int) -> Optional[Job]:
            # Re-checked on every batch: the deck may be minutes old.
            if job_id in matched_ids:
                return None
            job = db.get_job(job_id)
            if job is None or job.link_status == "dead":
                return None
            comp, title = normalize_company(job.company), normalize_title(job.title)
            if comp and title and (comp, title) in matched_role_keys:
                return None  # another city's copy of a role the user already saw
            return job

        ranked = deck_cache.take(
            user, cv_obj, limit=limit, exclude_ids=excluded, compute=compute, is_available=is_available
        )
        if not ranked:
            resp = JSONResponse({"jobs": [], "message": t(lang, "caught_up")})
            _attach_cookie(resp, cookie_val, is_new)
            return resp

        serialized: list[dict[str, object]] = []
        for idx, (job, score, reasons) in enumerate(ranked):
            assert job.id is not None
            status_val: Optional[MatchStatus] = None
            if idx == 0 and req.mark_first_sent:
                db.create_match(user.id, job.id, score, reasons)
                status_val = "sent"
            item = _serialize_job(user, job, cfg, score=score, reasons=reasons, status=status_val)
            item["raw_score"] = score
            serialized.append(item)

        resp = JSONResponse({"jobs": serialized, "message": None})
        _attach_cookie(resp, cookie_val, is_new)
        return resp

    @app.post("/api/web/matches/{job_id}/action")
    def web_match_action(request: Request, job_id: int, body: WebMatchAction) -> JSONResponse:
        user, is_new, cookie_val = _get_or_init_session(request)
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")

        status: MatchStatus = _ACTION_STATUS_MAP[body.action]
        clean_custom = " ".join((body.custom_reason or "").split()).strip()[:200]
        dismiss_reason = body.reason if body.action == "dismiss" else None
        dismiss_note = clean_custom if (body.action == "dismiss" and body.reason == "custom" and clean_custom) else None
        if body.action == "seen":
            # Record queued card as sent without overwriting an existing saved/dismissed status.
            existing = next(
                (m for m, j in db.list_user_matches(user.id, limit=200) if j.id == job_id),
                None,
            )
            if existing is None:
                raw_score = body.score if body.score is not None else 0.75
                db.create_match(user.id, job_id, raw_score, body.fit_reasons or [])
            else:
                status = existing.status
        else:
            updated = db.update_match_status(
                user.id,
                job_id,
                status,
                dismiss_reason=dismiss_reason,
                dismiss_note=dismiss_note,
                # "save" is the feed card's button; "saved" is the user picking a stage in Tersimpan.
                keep_progress=body.action == "save",
            )
            if updated is not None:
                status = updated.status
            else:
                raw_score = body.score if body.score is not None else 0.75
                db.create_match(user.id, job_id, raw_score, body.fit_reasons or [])
                if status != "sent":
                    db.update_match_status(
                        user.id,
                        job_id,
                        status,
                        dismiss_reason=dismiss_reason,
                        dismiss_note=dismiss_note,
                    )

        learned_keyword = ""
        learned_keywords: list[str] = []
        blocked_industry = ""
        if body.action == "dismiss" and body.reason == "industry":
            ind = _job_industry(job)
            if ind:
                current = list(user.blocked_industries or [])
                if ind not in current:
                    # A blocked industry can't also be a wanted one, or the feed would empty out.
                    wanted = [i for i in (user.preferred_industries or []) if i.strip().lower() != ind.lower()]
                    user = db.update_user(
                        user.id, blocked_industries=current + [ind], preferred_industries=wanted
                    )
                blocked_industry = ind
        if body.action == "dismiss" and body.reason == "domain":
            kws = negative_keywords_from_title(job.title)
            if kws:
                negs = merge_negative_keywords(user.negative_keywords, kws)
                user = db.update_user(user.id, negative_keywords=negs)
                learned_keywords = kws
                learned_keyword = kws[0]
        elif body.action == "dismiss" and body.reason == "custom" and body.block_custom_keyword and clean_custom:
            kw = clean_custom[:60].strip().lower()
            if len(kw) >= 3:
                negs = merge_negative_keywords(user.negative_keywords, [kw])
                user = db.update_user(user.id, negative_keywords=negs)
                learned_keywords = [kw]
                learned_keyword = kw
        elif body.action == "undo" and body.unblock:
            to_drop_raw = (
                body.unblock_keywords
                if body.unblock_keywords
                else ([body.unblock_keyword] if body.unblock_keyword else negative_keywords_from_title(job.title))
            )
            to_drop = {k.strip().lower() for k in (to_drop_raw or []) if k and k.strip()}
            current = user.negative_keywords or []
            if to_drop and any(k.strip().lower() in to_drop for k in current):
                negs = [k for k in current if k.strip().lower() not in to_drop]
                user = db.update_user(user.id, negative_keywords=negs)
        if body.action == "undo" and body.unblock_industry:
            ind = _job_industry(job)
            if ind and ind in (user.blocked_industries or []):
                user = db.update_user(
                    user.id, blocked_industries=[i for i in user.blocked_industries if i != ind]
                )

        saved = db.list_user_matches(user.id, statuses=["saved", "applied", "interviewing"], limit=50)
        resp = JSONResponse(
            {
                "ok": True,
                "status": status,
                "learned_keyword": learned_keyword,
                "learned_keywords": learned_keywords,
                "blocked_industry": blocked_industry,
                "user": _serialize_user(user),
                "saved_count": len(saved),
            }
        )
        _attach_cookie(resp, cookie_val, is_new)
        return resp

    @app.get("/api/web/matches/{job_id}/tailor")
    def web_tailor_job(request: Request, job_id: int) -> JSONResponse:
        user = _get_existing_session(request)
        _check_ai_limits(request, user.id if user is not None else None)
        lang = lang_of(user) if user is not None else "id"
        if user is None:
            raise HTTPException(status_code=400, detail=t(lang, "upload_cv_first"))
        cv_obj = db.get_user_cv(user.id)
        if cv_obj is None:
            raise HTTPException(status_code=400, detail=t(lang, "upload_cv_first"))
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")

        # Same fact checks as the PDF/.docx: drop unbacked bullets, list missing keywords as gaps.
        res = vet_tailoring(user, cv_obj, job, tailor_cv_and_dm(user, cv_obj, job, ai))
        hr_email = (
            job.recruiter_contact.strip()
            if "@" in (job.recruiter_contact or "")
            else extract_hr_email(job.description_text)
        )
        return JSONResponse(
            {
                "job_id": job.id,
                "job_title": job.title,
                "company": job.company,
                "ats_keywords": res.ats_keywords,
                "unbacked_keywords": res.unbacked_keywords,
                "bullet_rewrites": res.bullet_rewrites,
                "vetted": res.vetted,
                "recruiter_dm": res.recruiter_dm,
                "email_subject": res.email_subject,
                "email_body": res.email_body,
                "hr_email": hr_email,
            }
        )

    @app.get("/api/web/matches/{job_id}/cv.pdf")
    def web_download_tailored_pdf(request: Request, job_id: int) -> Response:
        user = _get_existing_session(request)
        _check_ai_limits(request, user.id if user is not None else None)
        lang = lang_of(user) if user is not None else "id"
        if user is None:
            raise HTTPException(status_code=400, detail=t(lang, "upload_cv_first"))
        cv_obj = db.get_user_cv(user.id)
        if cv_obj is None:
            raise HTTPException(status_code=400, detail=t(lang, "upload_cv_first"))
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")

        res = tailor_cv_and_dm(user, cv_obj, job, ai)
        filename, pdf_bytes = build_tailored_cv_pdf(user, cv_obj, job, res)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/web/matches/{job_id}/cv.docx")
    def web_download_tailored_docx(request: Request, job_id: int) -> Response:
        user = _get_existing_session(request)
        _check_ai_limits(request, user.id if user is not None else None)
        lang = lang_of(user) if user is not None else "id"
        if user is None:
            raise HTTPException(status_code=400, detail=t(lang, "upload_cv_first"))
        cv_obj = db.get_user_cv(user.id)
        if cv_obj is None:
            raise HTTPException(status_code=400, detail=t(lang, "upload_cv_first"))
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")

        res = tailor_cv_and_dm(user, cv_obj, job, ai)
        filename, docx_bytes = build_tailored_cv_docx(user, cv_obj, job, res)
        return Response(
            content=docx_bytes,
            media_type=DOCX_MIME,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/web/cv/template.docx")
    def web_download_blank_cv_template(
        request: Request,
        lang: Optional[Literal["en", "id"]] = None,
    ) -> Response:
        user = _get_existing_session(request)
        chosen_lang = lang if lang in ("en", "id") else (lang_of(user) if user is not None else "id")
        filename, docx_bytes = build_blank_ats_template_docx(chosen_lang)
        return Response(
            content=docx_bytes,
            media_type=DOCX_MIME,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/web/saved")
    def web_saved(request: Request) -> JSONResponse:
        user = _get_existing_session(request)
        if user is None:
            return JSONResponse({"items": [], "saved_count": 0})
        items = db.list_user_matches(user.id, statuses=["saved", "applied", "interviewing"], limit=25)
        serialized = [
            _serialize_job(user, job, cfg, score=match.score, reasons=match.fit_reasons, status=match.status)
            for match, job in items
        ]
        return JSONResponse({"items": serialized, "saved_count": len(serialized)})

    @app.get("/api/web/chat")
    def web_chat_history(request: Request) -> JSONResponse:
        user = _get_existing_session(request)
        if user is None:
            return JSONResponse({"history": []})
        history = db.list_recent_chat_messages(user.id, limit=12)
        return JSONResponse({"history": history})

    @app.post("/api/web/chat")
    def web_chat_send(request: Request, body: WebChatRequest) -> JSONResponse:
        user, is_new, cookie_val = _get_or_init_session(request)
        _check_ai_limits(request, user.id)
        clean_msg = (body.message or "").strip()
        if not clean_msg:
            raise HTTPException(status_code=400, detail="Message cannot be empty")

        replies = core.handle_free_text(user, clean_msg)
        refreshed = db.get_user(user.id) or user
        history = db.list_recent_chat_messages(user.id, limit=12)
        saved_count, last_job_data = _recent_match_summary(refreshed)
        resp = JSONResponse(
            {
                "replies": [
                    {
                        "text_html": r.text_html,
                        "parse_html": r.parse_html,
                        "buttons": [
                            [
                                {"label": b.label, "callback_data": b.callback_data, "url": b.url}
                                for b in row
                            ]
                            for row in r.buttons
                        ],
                    }
                    for r in replies
                ],
                "history": history,
                "user": _serialize_user(refreshed),
                "saved_count": saved_count,
                "last_job": last_job_data,
            }
        )
        _attach_cookie(resp, cookie_val, is_new)
        return resp

    @app.post("/api/web/reset")
    def web_reset(request: Request) -> JSONResponse:
        user, is_new, cookie_val = _get_or_init_session(request)
        cleared = db.reset_user_feed(user.id)
        refreshed = db.get_user(user.id) or user
        resp = JSONResponse({"cleared": cleared, "user": _serialize_user(refreshed)})
        _attach_cookie(resp, cookie_val, is_new)
        return resp
