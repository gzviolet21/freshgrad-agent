# ShareLok: Fresh-Grad Full-Time Job Agent (Indonesia · Telegram + WhatsApp)

[![Tests](https://github.com/gzviolet21/freshgrad-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/gzviolet21/freshgrad-agent/actions/workflows/tests.yml)

A **CV-first AI career agent** for fresh graduates (0–2 YOE) looking for **full-time** roles, focused on **Indonesia, especially Jabodetabek** (Jakarta, Bogor, Depok, Tangerang, Bekasi, Cikarang, BSD/Serpong), with secondary coverage for Remote APAC and SEA (Singapore, Malaysia).

Users chat with it on **Telegram** or **WhatsApp**. Both channels share one agent core, one SQLite database and the same matching pipeline.

## Features
- **CV-First Onboarding**: Send a PDF, DOCX or photo of a CV → auto-extracts degree, major, GPA, skills and projects, infers target roles, then lets the user toggle roles and set dealbreakers in a few taps. Scanned or Canva PDFs fall back to Gemini multimodal parsing.
- **Strict 0–2 YOE Filtering**: Drops internships (`intern`, `magang`, `PKL`) and roles asking for 3+ years (EN and Bahasa Indonesia), plus hard filters for location, visa, required major, GPA and mandatory languages.
- **CV-Aligned Match Cards**: Explains *why* each role fits the CV, shows salary, deadline urgency and freshness badges, and tracks click-through via `/j/{code}`.
- **1-Tap AI Actions**:
  - `⚡ Tailor CV & DM`: ATS keywords, 3 bullet rewrites and a concise recruiter DM (formal Bahasa Indonesia for Indonesian roles).
  - `🔖 Save`: adds to the `/saved` pipeline with automatic **48-hour deadline reminders**.
  - `➡️ Next Match` / `👎 Not for me`: next match, or a skip reason that teaches the agent what to avoid.
- **Instant Alerts & Digests**: ingestion every 2 hours by default, instant alerts for strong new matches (capped per day) and a daily digest.
- **English / Bahasa Indonesia**: full bot copy in both languages (`/lang`).
- **Job Sources**: Indonesian boards **Kalibrr**, **Dealls** and **Karirhub (Kemnaker)**, corporate **Workday** and **SmartRecruiters** career sites, Greenhouse, Lever, Ashby, Jobicy, Remotive, Adzuna, plus optional quota-limited APIs (RapidAPI JSearch and Active Jobs DB, Fantastic.jobs, Jooble). Cross-source duplicates are merged.

Telegram commands: `/start`, `/match`, `/saved`, `/cv`, `/settings`, `/lang`, `/invite`, `/reset`.

## Quickstart

1. **Copy the environment template**:
   ```powershell
   copy .env.example .env        # Windows
   ```
   ```bash
   cp .env.example .env          # Linux / macOS
   ```
   Fill in `TELEGRAM_BOT_TOKEN` (from `@BotFather`) and optionally `GEMINI_API_KEY` (from Google AI Studio). The bot also works offline with deterministic fallbacks if the Gemini key is left blank. WhatsApp is optional, see [WhatsApp](#whatsapp).

2. **Install dependencies** (Python 3.12+):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r requirements.txt
   ```
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

3. **Run the server + bots**:
   ```powershell
   .\.venv\Scripts\python.exe -m app.main
   ```
   ```bash
   .venv/bin/python -m app.main
   ```

4. **Run tests** (fully offline, no `.env` needed):
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -q
   ```
   ```bash
   .venv/bin/python -m pytest -q
   ```
   GitHub Actions runs the same suite on every push to `main` and every pull request ([`.github/workflows/tests.yml`](.github/workflows/tests.yml)).

5. **Run a live ingestion manually** (optional):
   ```bash
   python -m app.ingestion.pipeline --live
   ```

## WhatsApp

WhatsApp runs side by side with Telegram on the same server. Pick one of two options, or leave both unset to run Telegram only.

### Option 1: Official Meta WhatsApp Cloud API
1. In [Meta for Developers](https://developers.facebook.com/), create an app, add the **WhatsApp** product, and copy the values from **API Setup / Configuration** into `.env`:
   ```env
   WHATSAPP_ACCESS_TOKEN=...
   WHATSAPP_PHONE_NUMBER_ID=...
   WHATSAPP_VERIFY_TOKEN=<any random string you choose>
   WHATSAPP_APP_SECRET=...
   WHATSAPP_API_VERSION=v21.0
   ```
2. Set the webhook **Callback URL** to `https://<your-host>/webhook/whatsapp` and the **Verify token** to your `WHATSAPP_VERIFY_TOKEN`, then subscribe to the `messages` field.
3. Incoming webhooks are checked against `X-Hub-Signature-256` using `WHATSAPP_APP_SECRET`. Replies inside the 24-hour user-initiated window are free on the Cloud API.

### Option 2: Baileys WhatsApp Web bridge (GCP)
A small Node.js sidecar (`deploy/wa-baileys/`) links a regular WhatsApp number as a Linked Device and forwards messages to `POST /internal/whatsapp/baileys`.
1. Add a shared secret to `.env` (generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`):
   ```env
   WA_BRIDGE_SECRET=...
   WA_PAIRING_PHONE=628xxxxxxxxxx   # optional: use a pairing code instead of a QR code
   ```
2. With the main stack already running on the VM, start the bridge:
   ```bash
   cd ~/freshgrad-agent/deploy/gcp
   sudo docker compose --env-file ../../.env -f docker-compose.baileys.yml up -d --build
   docker logs -f sharelok-wa    # scan the QR code (or enter the pairing code) in WhatsApp → Linked Devices
   ```
   The login is kept in the `wa_auth` Docker volume, so restarts don't need a new scan. The bridge only receives `WA_BRIDGE_SECRET` and `WA_PAIRING_PHONE`, not the rest of `.env`; without `--env-file ../../.env` compose stops with a message asking for `WA_BRIDGE_SECRET`.

## Useful Endpoints
- `GET /health`: server, Gemini, Telegram and WhatsApp config status
- `GET /j/{short_code}?u={user_id}`: tracked redirect to the employer's apply URL
- `GET /api/stats` 🔒: live funnel metrics (CV upload rate, matches sent, saves, CTR)
- `GET /api/metrics?days=30` 🔒: match quality metrics over a lookback window
- `GET /api/referrals?top=10` 🔒: signups (and how many uploaded a CV) per deep-link source, plus top referral codes. Promo links are `t.me/<bot>?start=src_<tag>` (e.g. `src_tiktok`, `src_bem_ui`); `/invite` gives each user a `?start=ref_<code>` link with a 📤 Share button.
- `GET /api/demand` 🔒: search keywords from users' CV roles (no user data); the LinkedIn/JobStreet Actions runner uses it
- `POST /api/ingest?include_live_ats=true` 🔒: run live ingestion
- `GET /health/ai` 🔒: live Gemini probe (spends API quota)
- `GET|POST /webhook/whatsapp`: Meta Cloud API webhook (verify + messages)
- `POST /internal/whatsapp/baileys`: Baileys bridge inbound (needs `X-Bridge-Secret`)

🔒 = admin endpoint. Set `ADMIN_API_TOKEN` in `.env` (generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`) and send it as a header:
```bash
curl -H "Authorization: Bearer $ADMIN_API_TOKEN" https://<your-host>/api/stats
curl -X POST -H "Authorization: Bearer $ADMIN_API_TOKEN" "https://<your-host>/api/ingest?include_live_ats=true"
```
`X-Admin-Token: <token>` works too. If `ADMIN_API_TOKEN` is empty, these endpoints return `503` so they are never left open by accident; a wrong or missing token returns `401`.

## 24/7 Deployment

### Recommended: Google Cloud e2-micro (Always Free)
Production runs on a free-tier GCP `e2-micro` VM with Docker Compose, persistent SQLite and automatic HTTPS through Caddy on an `sslip.io` domain. The full guide is in [`deploy/gcp/README.md`](deploy/gcp/README.md). In short:

1. Create an `e2-micro` VM in `us-west1`, `us-central1` or `us-east1` with a 30 GB **Standard** persistent disk and HTTP/HTTPS allowed.
2. In the VM's SSH window run:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/gzviolet21/freshgrad-agent/main/deploy/gcp/setup_e2_micro.sh | bash
   ```
3. Fill in `~/freshgrad-agent/.env`, then start it with `APP_DOMAIN=<ip-with-dashes>.sslip.io sudo -E docker compose up -d --build` from `deploy/gcp`.
4. Optional but recommended: `bash ~/freshgrad-agent/deploy/gcp/install_auto_deploy.sh` installs auto-deploy. Every new commit on `main` is built, tested inside the image and health-checked before it goes live, with automatic rollback, plus a daily SQLite backup.

### Other hosts: Render / Railway

`render.yaml` and `railway.json` (plus the shared `Dockerfile`) still work if you prefer a managed host. Telegram allows only one polling instance per bot token, so run one deployment at a time.

#### Render (1-Click Blueprint via `render.yaml`)
1. Go to https://dashboard.render.com → **New +** → **Blueprint** → connect `gzviolet21/freshgrad-agent`.
2. Render automatically provisions the Docker web service (Singapore region) + a 1GB persistent disk at `/data`.
3. Fill in the prompted environment variables:
   - `TELEGRAM_BOT_TOKEN`
   - `GEMINI_API_KEY`
   - `RAPIDAPI_KEY` *(optional — Kalibrr + Dealls run quota-free without it)*
   - `PUBLIC_BASE_URL` = `https://<your-service>.onrender.com` *(automatically switches match links from direct URLs to tracked `/j/{short_code}` redirects!)*
   - `ADMIN_API_TOKEN` is generated for you by the blueprint. Copy it from the service's **Environment** tab to call the admin endpoints.

#### Railway (`railway.json` + `Dockerfile`)
1. Create a new project from your GitHub repo (`gzviolet21/freshgrad-agent`).
2. Add a **Volume** mounted at `/data` and set `DATABASE_PATH=/data/freshgrad.db`.
3. Generate a public domain in Railway Settings and set `PUBLIC_BASE_URL=https://<your-app>.up.railway.app` along with `TELEGRAM_BOT_TOKEN` and `GEMINI_API_KEY`.
4. Set the admin token: in the service's **Variables** tab click **New Variable**, name it `ADMIN_API_TOKEN`, and paste the output of `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Railway redeploys on save. Without it, `/api/stats`, `/api/ingest` and `/health/ai` return `503`.
   *Already deployed?* Add the variable **before** this change reaches the service, so the admin endpoints never go dark.
5. Verify deployment at `https://<your-app>/health` (`status: "ok"`, `telegram_configured: true`).
