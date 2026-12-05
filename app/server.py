from __future__ import annotations

from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import RedirectResponse

from app.ai.client import AIClient
from app.config import Settings, get_settings
from app.db import Database
from app.ingestion.pipeline import run_ingestion


def create_app(
    db: Optional[Database] = None,
    ai: Optional[AIClient] = None,
    settings: Optional[Settings] = None,
) -> FastAPI:
    cfg = settings or get_settings()
    database = db or Database(cfg.db_path)
    ai_client = ai or AIClient(cfg)

    app = FastAPI(title="Fresh-Grad Job Agent API", version="0.1.0")
    app.state.db = database
    app.state.ai = ai_client
    app.state.settings = cfg

    @app.get("/health")
    async def health() -> dict[str, object]:
        return {
            "status": "ok",
            "gemini_live": ai_client.is_live,
            "telegram_configured": cfg.has_telegram,
        }

    @app.get("/j/{short_code}")
    async def redirect_job_link(
        short_code: str,
        u: Optional[int] = Query(default=None, description="Optional user ID for CTR attribution"),
    ) -> RedirectResponse:
        job = database.record_click(short_code, user_id=u)
        if not job:
            raise HTTPException(status_code=404, detail="Job link not found")
        return RedirectResponse(url=job.apply_url, status_code=302)

    @app.get("/api/stats")
    async def stats() -> dict[str, object]:
        return database.get_stats()

    @app.post("/api/ingest")
    async def trigger_ingest(
        include_seed: bool = True,
        include_live_ats: bool = False,
    ) -> dict[str, int]:
        summary = await run_ingestion(
            database,
            ai_client,
            include_seed=include_seed,
            include_live_ats=include_live_ats,
        )
        return {
            "fetched": summary.fetched,
            "accepted_fresh_grad": summary.accepted_fresh_grad,
            "inserted": summary.inserted,
            "updated": summary.updated,
        }

    return app
