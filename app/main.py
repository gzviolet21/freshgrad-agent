from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

import uvicorn

from app.ai.client import AIClient
from app.channels.telegram_bot import TelegramBotService
from app.config import get_settings
from app.db import Database
from app.ingestion.apply_backfill import PROMOTER_URL_NEEDLES, backfill_direct_apply_links
from app.ingestion.link_check import check_pool_links
from app.ingestion.pipeline import run_ingestion
from app.server import create_app

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
# Prevent httpx / httpx2 from logging Telegram bot tokens or noisy per-request traces
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


_MIN_STARTUP_DELAY_SECONDS = 60


def seconds_until_due(
    last_run: Optional[datetime],
    interval_hours: float,
    now: Optional[datetime] = None,
) -> float:
    """Seconds to wait before a periodic task's next run, given when it last ran.

    The schedule is anchored on the last run stored in the DB, so restarts and
    auto-deploys don't push a 24h digest back by another 24h each time.
    Overdue tasks wait a short startup delay instead of firing mid-boot.
    """
    interval_seconds = max(60.0, interval_hours * 3600)
    if last_run is None:
        return interval_seconds
    ref = now or datetime.now(timezone.utc)
    if last_run.tzinfo is None:
        last_run = last_run.replace(tzinfo=timezone.utc)
    remaining = interval_seconds - (ref - last_run).total_seconds()
    return max(float(_MIN_STARTUP_DELAY_SECONDS), remaining)


async def _periodic_loop(db: Database, interval_hours: int, name: str, coro_fn) -> None:
    interval_seconds = max(60, interval_hours * 3600)
    last_run = db.get_task_last_run(name)
    if last_run is None:
        # First boot with this table: start the clock now instead of firing at once
        # (e.g. sending every user a digest right after a deploy).
        db.mark_task_run(name)
    delay = seconds_until_due(last_run, interval_hours)
    while True:
        await asyncio.sleep(delay)
        delay = interval_seconds
        try:
            # Mark before running so a crash or restart mid-run can't resend.
            db.mark_task_run(name)
            logger.info("Running scheduled task: %s", name)
            await coro_fn()
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.exception("Scheduled task %s failed: %s", name, exc)


async def run_all() -> None:
    settings = get_settings()
    db = Database(settings.db_path)
    if not settings.jooble_enabled:
        removed_jooble = db.delete_unmatched_jobs_by_source_prefix("jooble:")
        if removed_jooble:
            logger.info("Removed %d unmatched Jooble jobs on startup (jooble_enabled=False).", removed_jooble)
    ai = AIClient(settings)

    # Ensure live SEA fresh-grad jobs are loaded on boot (fallback to demo seed only if offline)
    if db.count_live_jobs() == 0:
        logger.info("No live SEA jobs in database yet — fetching live ATS & APAC remote feeds...")
        live_summary = await run_ingestion(
            db,
            ai,
            include_seed=False,
            include_live_ats=True,
            clear_seed_on_live=True,
            settings=settings,
        )
        if live_summary.accepted_fresh_grad == 0 and db.get_stats()["jobs_active_fresh_grad"] == 0:
            logger.warning("Live ingestion returned 0 roles (offline?) — falling back to curated SEA seed.")
            await run_ingestion(db, ai, include_seed=True, include_live_ats=False)

    fastapi_app = create_app(db=db, ai=ai, settings=settings)
    uv_config = uvicorn.Config(
        fastapi_app,
        host=settings.host,
        port=settings.port,
        log_level="info",
    )
    server = uvicorn.Server(uv_config)

    tasks: list[asyncio.Task] = []
    bot_service: TelegramBotService | None = None

    if settings.has_telegram:
        bot_service = TelegramBotService(db=db, ai=ai, settings=settings)
        await bot_service.app.initialize()
        await bot_service.app.start()
        await bot_service.set_bot_commands()
        await bot_service.app.updater.start_polling(drop_pending_updates=True)
        fastapi_app.state.telegram_poller_running = True
        fastapi_app.state.telegram_poller_status = bot_service.poller_status
        logger.info("Telegram bot polling started.")

        tasks.append(
            asyncio.create_task(
                _periodic_loop(
                    db,
                    settings.digest_interval_hours,
                    "daily_match_digest",
                    bot_service.send_daily_digests,
                )
            )
        )
        tasks.append(
            asyncio.create_task(
                _periodic_loop(
                    db,
                    settings.reminder_interval_hours,
                    "deadline_reminders",
                    bot_service.send_due_reminders,
                )
            )
        )
    else:
        logger.warning(
            "TELEGRAM_BOT_TOKEN is not set in .env — starting Web & WhatsApp backend without Telegram poller."
        )

    async def _ingest_and_alert() -> None:
        summary = await run_ingestion(
            db,
            ai,
            include_seed=False,
            include_live_ats=True,
            clear_seed_on_live=True,
            settings=settings,
        )
        if summary.inserted > 0 and bot_service is not None:
            sent = await bot_service.send_instant_alerts(max_age_hours=24)
            if sent:
                logger.info("Sent %d proactive instant alerts for fresh matches.", sent)

    tasks.append(
        asyncio.create_task(
            _periodic_loop(
                db,
                settings.ingest_interval_hours,
                "live_ats_ingestion_and_alerts",
                _ingest_and_alert,
            )
        )
    )

    if settings.verify_apply_links:
        async def _sweep_apply_links() -> None:
            await asyncio.to_thread(check_pool_links, db)

        tasks.append(
            asyncio.create_task(
                _periodic_loop(db, settings.link_check_interval_hours, "apply_link_sweep", _sweep_apply_links)
            )
        )

    async def _startup_apply_backfill() -> None:
        try:
            await asyncio.sleep(15)
            if db.list_unchecked_promoter_jobs(PROMOTER_URL_NEEDLES, limit=1):
                res = await backfill_direct_apply_links(db)
                if res:
                    logger.info("Startup apply-link backfill finished: %s", res)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.warning("Startup apply-link backfill failed: %s", exc)

    tasks.append(asyncio.create_task(_startup_apply_backfill()))

    try:
        await server.serve()
    finally:
        fastapi_app.state.telegram_poller_running = False
        for t in tasks:
            t.cancel()
        if bot_service is not None:
            await bot_service.app.updater.stop()
            await bot_service.app.stop()
            await bot_service.app.shutdown()


if __name__ == "__main__":
    asyncio.run(run_all())
