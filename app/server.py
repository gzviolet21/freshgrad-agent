from __future__ import annotations

import asyncio
import base64
import os
import secrets
import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.ai.client import AIClient
from app.channels.whatsapp_bot import WhatsAppBotService, verify_meta_signature
from app.config import Settings, get_settings
from app.db import Database
from app.ingestion.apply_backfill import backfill_direct_apply_links
from app.ingestion.pipeline import ingest_jobs, run_ingestion
from app.ingestion.source_utils import demand_search_terms
from app.models import Job
from app.web_routes import register_web_routes


class BatchIngestRequest(BaseModel):
    jobs: list[Job] = Field(default_factory=list, max_length=2000)
    source_prefix: str = ""
    clear_seed: bool = False


class BaileysInbound(BaseModel):
    message_id: str = ""
    sender: str
    sender_name: str = ""
    text: str = ""
    media_filename: str = ""
    media_mime: str = ""
    media_base64: str = ""


def create_app(
    db: Optional[Database] = None,
    ai: Optional[AIClient] = None,
    settings: Optional[Settings] = None,
) -> FastAPI:
    cfg = settings or get_settings()
    database = db or Database(cfg.db_path)
    ai_client = ai or AIClient(cfg)

    hide_docs = cfg.has_admin_token and not cfg.enable_api_docs
    app = FastAPI(
        title="Fresh-Grad Job Agent API",
        version="0.1.0",
        docs_url=None if hide_docs else "/docs",
        redoc_url=None if hide_docs else "/redoc",
        openapi_url=None if hide_docs else "/openapi.json",
    )
    wa_service = WhatsAppBotService(db=database, ai=ai_client, settings=cfg)
    app.state.db = database
    app.state.ai = ai_client
    app.state.settings = cfg
    app.state.wa_service = wa_service
    app.state.telegram_poller_running = False

    async def require_admin(
        authorization: Optional[str] = Header(default=None),
        x_admin_token: Optional[str] = Header(default=None),
    ) -> None:
        """Guard admin endpoints with the ADMIN_API_TOKEN shared secret (fails closed)."""
        if not cfg.has_admin_token:
            raise HTTPException(
                status_code=503,
                detail="Admin endpoints are disabled: set ADMIN_API_TOKEN to enable them",
            )
        supplied = x_admin_token
        if supplied is None and authorization:
            scheme, _, value = authorization.partition(" ")
            if scheme.lower() == "bearer":
                supplied = value
        if not supplied or not secrets.compare_digest(
            supplied.strip().encode("utf-8"), cfg.admin_api_token.strip().encode("utf-8")
        ):
            raise HTTPException(
                status_code=401,
                detail="Invalid or missing admin token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    _HEALTH_CACHE_TTL = 30.0
    _HEALTH_DB_TIMEOUT = 1.5
    _health_cache: dict[str, object] = {
        "ts": 0.0,
        "has_value": False,
        "last_ingest": None,
        "gemini_calls_today": None,
    }
    _health_refreshing = False

    def _read_health_db_snapshot() -> tuple[Optional[datetime], Optional[int]]:
        last_ingest_val = database.get_task_last_run("live_ats_ingestion_and_alerts")
        budget_obj = getattr(ai_client, "budget", None)
        calls_val = budget_obj.used_today() if budget_obj else None
        return last_ingest_val, calls_val

    @app.get("/ping")
    async def ping() -> dict[str, str]:
        """Lightweight zero-DB readiness probe."""
        return {"status": "ok"}

    @app.get("/health")
    async def health() -> dict[str, object]:
        nonlocal _health_refreshing
        now = time.monotonic()
        stale = (not _health_cache["has_value"]) or (
            (now - float(_health_cache["ts"])) >= _HEALTH_CACHE_TTL  # type: ignore[arg-type]
        )
        if stale and not _health_refreshing:
            _health_refreshing = True
            try:
                last_ingest_val, calls_val = await asyncio.wait_for(
                    asyncio.to_thread(_read_health_db_snapshot),
                    timeout=_HEALTH_DB_TIMEOUT,
                )
                _health_cache["last_ingest"] = last_ingest_val
                _health_cache["gemini_calls_today"] = calls_val
                _health_cache["ts"] = time.monotonic()
                _health_cache["has_value"] = True
            except Exception:
                # Keep previous cached snapshot so SQLite locks never stall /health.
                pass
            finally:
                _health_refreshing = False

        last_ingest: Optional[datetime] = _health_cache["last_ingest"]  # type: ignore[assignment]
        calls_today: Optional[int] = _health_cache["gemini_calls_today"]  # type: ignore[assignment]
        age_hours: Optional[float] = None
        if last_ingest is not None:
            ref = last_ingest if last_ingest.tzinfo else last_ingest.replace(tzinfo=timezone.utc)
            age_hours = round(max(0.0, (datetime.now(timezone.utc) - ref).total_seconds() / 3600.0), 2)

        problems: list[str] = []
        poller_running = bool(getattr(app.state, "telegram_poller_running", False))
        poll_age: Optional[float] = None
        status_fn = getattr(app.state, "telegram_poller_status", None)
        if callable(status_fn):
            try:
                poller = status_fn()
                poller_running = bool(poller.get("running"))
                poll_age = poller.get("last_poll_age_seconds")  # type: ignore[assignment]
                if not poller.get("healthy"):
                    problems.append("telegram_poller_stale")
            except Exception:
                problems.append("telegram_poller_unknown")
        # Ingestion runs every ingest_interval_hours; three missed runs means the scheduler is stuck.
        if age_hours is not None and age_hours > 3 * max(1, cfg.ingest_interval_hours) + 0.5:
            problems.append("ingestion_stale")

        budget = getattr(ai_client, "budget", None)
        # Always HTTP 200 (the Docker healthcheck only means "process is serving");
        # uptime monitors should alert when status != "ok".
        return {
            "status": "degraded" if problems else "ok",
            "problems": problems,
            "version": os.getenv("SHARELOK_VERSION", "dev"),
            "gemini_live": ai_client.is_live,
            "gemini_fast_model": cfg.gemini_fast_model,
            "gemini_embed_model": cfg.gemini_embed_model,
            "gemini_calls_today": calls_today if budget else None,
            "gemini_daily_cap": cfg.max_daily_gemini_calls if budget else None,
            "telegram_configured": cfg.has_telegram,
            "telegram_poller_running": poller_running,
            "telegram_last_poll_age_seconds": poll_age,
            "whatsapp_configured": cfg.has_whatsapp,
            "whatsapp_bridge_configured": cfg.has_wa_bridge,
            "last_ingest_at": last_ingest.isoformat() if last_ingest else None,
            "last_ingest_age_hours": age_hours,
        }

    @app.get("/health/ai", dependencies=[Depends(require_admin)])
    def health_ai() -> dict[str, object]:
        """Run a tiny live probe against Gemini generation + embedding models."""
        if not ai_client.is_live or ai_client._client is None:
            return {"ok": False, "reason": "GEMINI_API_KEY is not configured"}

        fast_ok = False
        fast_error = ""
        embed_ok = False
        embed_dim = 0
        embed_error = ""

        try:
            res = ai_client._client.models.generate_content(
                model=cfg.gemini_fast_model,
                contents="Reply with OK",
            )
            fast_ok = bool(res.text)
        except Exception as exc:
            fast_error = str(exc)[:300]

        try:
            emb = ai_client._client.models.embed_content(
                model=cfg.gemini_embed_model,
                contents="health check",
            )
            if emb.embeddings and emb.embeddings[0].values:
                embed_ok = True
                embed_dim = len(emb.embeddings[0].values)
        except Exception as exc:
            embed_error = str(exc)[:300]

        return {
            "ok": fast_ok and embed_ok,
            "fast_model": cfg.gemini_fast_model,
            "fast_ok": fast_ok,
            "fast_error": fast_error,
            "embed_model": cfg.gemini_embed_model,
            "embed_ok": embed_ok,
            "embed_dim": embed_dim,
            "embed_error": embed_error,
        }

    @app.get("/j/{short_code}")
    def redirect_job_link(
        short_code: str,
        u: Optional[int] = Query(default=None, description="Optional user ID for CTR attribution"),
    ) -> RedirectResponse:
        job = database.record_click(short_code, user_id=u)
        if not job:
            raise HTTPException(status_code=404, detail="Job link not found")
        return RedirectResponse(
            url=job.apply_url,
            status_code=302,
            headers={"Referrer-Policy": "no-referrer"},
        )

    @app.get("/api/stats", dependencies=[Depends(require_admin)])
    def stats() -> dict[str, object]:
        return database.get_stats()

    @app.get("/api/referrals", dependencies=[Depends(require_admin)])
    def referrals(
        top: int = Query(default=10, ge=1, le=100, description="How many top referrers to list"),
    ) -> dict[str, object]:
        """Signups per deep-link source (src_<tag>, referral, direct) and top referral codes."""
        return database.get_referral_stats(top_n=top)

    @app.get("/api/metrics", dependencies=[Depends(require_admin)])
    def metrics(
        days: int = Query(default=30, ge=1, le=365, description="Lookback window in days"),
    ) -> dict[str, object]:
        return database.get_match_metrics(days=days)

    @app.get("/api/demand", dependencies=[Depends(require_admin)])
    def demand() -> dict[str, object]:
        """Search keywords from users' confirmed CV roles (no user data), for off-VM scrapers."""
        return {"roles": demand_search_terms(database.list_active_target_roles(limit=16), limit=8)}

    @app.post("/api/ingest", dependencies=[Depends(require_admin)])
    async def trigger_ingest(
        include_seed: bool = False,
        include_live_ats: bool = True,
    ) -> dict[str, int]:
        summary = await run_ingestion(
            database,
            ai_client,
            include_seed=include_seed,
            include_live_ats=include_live_ats,
            clear_seed_on_live=True,
        )
        return {
            "fetched": summary.fetched,
            "accepted_fresh_grad": summary.accepted_fresh_grad,
            "inserted": summary.inserted,
            "updated": summary.updated,
        }

    @app.post("/api/ingest/jobs", dependencies=[Depends(require_admin)])
    async def ingest_external_jobs(payload: BatchIngestRequest) -> dict[str, object]:
        """Accept pre-normalized Job objects from external runners (e.g. GitHub Actions)."""
        summary = await asyncio.to_thread(ingest_jobs, database, ai_client, payload.jobs)
        if payload.source_prefix.strip():
            database.mark_source_run(payload.source_prefix.strip())
        if payload.clear_seed and summary.accepted_fresh_grad > 0:
            summary.seed_cleared = database.delete_jobs_by_source("curated_sea")
        pruned = 0
        if summary.accepted_fresh_grad > 0:
            pruned = await asyncio.to_thread(database.prune_stale_jobs, 14)
        return {
            "fetched": summary.fetched,
            "accepted_fresh_grad": summary.accepted_fresh_grad,
            "inserted": summary.inserted,
            "updated": summary.updated,
            "deduped_in_batch": summary.deduped_in_batch,
            "embedded_new": summary.embedded_new,
            "reused_cached_embeddings": summary.reused_cached_embeddings,
            "seed_cleared": summary.seed_cleared,
            "pruned": pruned,
            "by_country": summary.by_country,
            "by_source": summary.by_source,
        }

    @app.post("/api/ingest/backfill-links", dependencies=[Depends(require_admin)])
    async def trigger_backfill_links(
        limit: int = Query(default=150, ge=1, le=500),
    ) -> dict[str, int]:
        """Resolve direct employer apply links for unchecked promoter-sourced jobs."""
        return await backfill_direct_apply_links(database, limit=limit)

    @app.get("/webhook/whatsapp")
    async def whatsapp_verify(
        hub_mode: Optional[str] = Query(default=None, alias="hub.mode"),
        hub_verify_token: Optional[str] = Query(default=None, alias="hub.verify_token"),
        hub_challenge: Optional[str] = Query(default=None, alias="hub.challenge"),
    ) -> PlainTextResponse:
        expected = cfg.whatsapp_verify_token.strip()
        if not expected:
            raise HTTPException(
                status_code=503,
                detail="WhatsApp webhook disabled: set WHATSAPP_VERIFY_TOKEN to enable it",
            )
        if (
            hub_mode == "subscribe"
            and hub_verify_token is not None
            and secrets.compare_digest(hub_verify_token.strip(), expected)
        ):
            return PlainTextResponse(hub_challenge or "")
        raise HTTPException(status_code=403, detail="Invalid WhatsApp verify token")

    @app.post("/webhook/whatsapp")
    async def whatsapp_webhook(
        request: Request,
        background_tasks: BackgroundTasks,
        x_hub_signature_256: Optional[str] = Header(default=None),
    ) -> dict[str, object]:
        raw_body = await request.body()
        if not verify_meta_signature(raw_body, x_hub_signature_256, cfg.whatsapp_app_secret):
            raise HTTPException(status_code=401, detail="Invalid X-Hub-Signature-256")
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Expected JSON object payload")
        if not cfg.has_whatsapp:
            return {"status": "ignored", "reason": "whatsapp_not_configured"}

        background_tasks.add_task(wa_service.process_webhook_payload, payload)
        return {"status": "ok"}

    @app.post("/internal/whatsapp/baileys")
    async def whatsapp_baileys_inbound(
        payload: BaileysInbound,
        x_bridge_secret: Optional[str] = Header(default=None),
    ) -> dict[str, list[str]]:
        if not cfg.has_wa_bridge:
            raise HTTPException(
                status_code=503,
                detail="WhatsApp Baileys bridge disabled: set WA_BRIDGE_SECRET to enable it",
            )
        if not x_bridge_secret or not secrets.compare_digest(
            x_bridge_secret.strip().encode("utf-8"), cfg.wa_bridge_secret.strip().encode("utf-8")
        ):
            raise HTTPException(status_code=401, detail="Invalid or missing X-Bridge-Secret")

        media_bytes: Optional[bytes] = None
        if payload.media_base64:
            try:
                media_bytes = base64.b64decode(payload.media_base64, validate=True)
            except Exception as exc:
                raise HTTPException(status_code=400, detail="Invalid base64 media payload") from exc

        replies = await wa_service.handle_bridge_message(
            message_id=payload.message_id,
            sender=payload.sender,
            sender_name=payload.sender_name,
            text=payload.text,
            media_filename=payload.media_filename,
            media_mime=payload.media_mime,
            media_bytes=media_bytes,
        )
        return {"replies": replies}

    register_web_routes(app, database, ai_client, cfg)
    return app
