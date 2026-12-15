from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    telegram_bot_token: str = ""
    gemini_api_key: str = ""
    gemini_fast_model: str = "gemini-3.5-flash-lite"
    gemini_embed_model: str = "gemini-embedding-001"
    gemini_embed_dim: int = 768
    # CV reading is plain extraction, so the model doesn't need to "think" first; thinking
    # added seconds to every upload. "" leaves the model's default. Values: minimal/low/medium/high.
    gemini_cv_thinking_level: str = "minimal"
    # Past this, CV reading gives up on Gemini and uses the offline parser instead of hanging.
    gemini_cv_timeout_seconds: float = 20.0
    # Web UI AI-backed requests per UTC day (all web users together); persists across deploys.
    max_daily_ai_calls: int = 2500
    # Hard cap on Gemini generation calls per UTC day across web, Telegram, WhatsApp and chat.
    # Past it, features fall back to the offline heuristics. 0 disables the cap.
    max_daily_gemini_calls: int = 1000
    enable_api_docs: bool = False

    # Optional Official Meta WhatsApp Cloud API (side-by-side with Telegram)
    whatsapp_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_api_version: str = "v21.0"

    # Optional Baileys WhatsApp Web bridge shared secret (POST /internal/whatsapp/baileys)
    wa_bridge_secret: str = ""

    # Optional local SEA job-board APIs
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    rapidapi_key: str = ""

    # Active Jobs DB on RapidAPI (reuses RAPIDAPI_KEY; separate subscription/quota from JSearch)
    active_jobs_enabled: bool = True
    active_jobs_interval_hours: int = 24
    active_jobs_host: str = "active-jobs-db.p.rapidapi.com"

    # Fantastic.jobs direct API (fantastic.jobs, NOT RapidAPI). Bearer key from dashboard.fantastic.jobs.
    fantastic_jobs_api_key: str = ""
    fantastic_jobs_base_url: str = "https://data.fantastic.jobs/v1"
    fantastic_jobs_interval_hours: int = 12

    # Jooble REST API (free key per country; 100 requests/day).
    # Disabled by default: Jooble only provides wrapper links that add extra redirects and often 403/reject users.
    jooble_enabled: bool = False
    jooble_api_key: str = ""
    jooble_base_url: str = "https://jooble.org/api"
    jooble_interval_hours: int = 12

    public_base_url: str = "http://localhost:8000"
    # Aptly psikotes practice site (app/channels/prep.py). MT/ODP/BUMN/CPNS match cards link to
    # the matching test there. Leave empty to hide the link.
    aptly_base_url: str = "https://aptly-600852558382.asia-southeast1.run.app"
    track_apply_links: bool = True
    # Fetch apply links before showing a job and hide dead ones (app/ingestion/link_check.py).
    verify_apply_links: bool = True
    link_check_interval_hours: int = 6
    database_path: str = "./data/freshgrad.db"

    # Shared secret for the admin endpoints (/api/stats, /api/ingest, /health/ai).
    # Send it as "Authorization: Bearer <token>" or "X-Admin-Token: <token>".
    # When empty, those endpoints are disabled (503) so a deploy never ships them open.
    admin_api_token: str = ""

    # Optional HMAC signing key for anonymous Mobile Web UI cookies (falls back to admin_api_token).
    web_session_secret: str = ""

    host: str = "0.0.0.0"
    port: int = 8000

    ingest_interval_hours: int = 2
    jsearch_interval_hours: int = 24
    digest_interval_hours: int = 24
    reminder_interval_hours: int = 12
    instant_alert_min_score: float = 0.78
    instant_alert_daily_cap: int = 2

    @property
    def db_path(self) -> Path:
        path = Path(self.database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def has_gemini(self) -> bool:
        return bool(self.gemini_api_key and not self.gemini_api_key.startswith("your_"))

    @property
    def has_admin_token(self) -> bool:
        token = self.admin_api_token.strip()
        return bool(token and not token.startswith("your_"))

    @property
    def has_telegram(self) -> bool:
        return bool(self.telegram_bot_token and not self.telegram_bot_token.startswith("your_"))

    @property
    def has_whatsapp(self) -> bool:
        token = self.whatsapp_access_token.strip()
        phone_id = self.whatsapp_phone_number_id.strip()
        return bool(
            token
            and phone_id
            and not token.lower().startswith("your_")
            and not phone_id.lower().startswith("your_")
        )

    @property
    def has_wa_bridge(self) -> bool:
        secret = self.wa_bridge_secret.strip()
        return bool(secret and not secret.lower().startswith("your_"))


@lru_cache
def get_settings() -> Settings:
    return Settings()
