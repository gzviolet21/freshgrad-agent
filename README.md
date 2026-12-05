# Fresh-Grad Full-Time Job Agent (SEA · Telegram MVP)

A **CV-aligned, Telegram-first AI career agent** for fresh graduates seeking full-time roles across **Southeast Asia (Indonesia, Singapore, Malaysia, and Remote SEA)**.

## Features
- **CV-First Onboarding**: Drop a PDF or DOCX resume right in Telegram → auto-extracts degree, skills, projects, and inferred full-time target roles.
- **Strict 0–2 YOE Filtering**: Strips out internships and fake "entry-level" roles requiring 3+ years of experience, plus hard-filters by location and visa sponsorship.
- **CV-Aligned Match Cards**: Explains *why* each role fits the user's CV, shows salary & application deadline urgency, and tracks click-through rates via `/j/{code}`.
- **1-Tap AI Actions**:
  - `⚡ Tailor CV & DM` — generates ATS keywords, 3 bullet rewrites, and a concise recruiter cold DM.
  - `🔖 Save` — adds to `/saved` pipeline and triggers automatic **48-hour deadline reminders**.
  - `👍 More` / `👎 Not for me` — instant next match or preference refinement.
- **Public ATS + Indonesian Board Ingestion**: Seeds 12 verified SEA fresh-grad roles on first boot, then ingests live roles from **Kalibrr** and **Dealls** (quota-free Indonesian boards, Jabodetabek-heavy) alongside Greenhouse, Lever, Ashby, Jobicy, Remotive, Adzuna, and RapidAPI JSearch.

## Quickstart

1. **Copy environment template**:
   ```powershell
   copy .env.example .env
   ```
   Fill in `TELEGRAM_BOT_TOKEN` (from `@BotFather`) and optionally `GEMINI_API_KEY` (from Google AI Studio — the bot also works offline with deterministic fallbacks if left blank).

2. **Install dependencies**:
   ```powershell
   .\.venv\Scripts\pip.exe install -r requirements.txt
   ```

3. **Run the server + Telegram bot**:
   ```powershell
   .\.venv\Scripts\python.exe -m app.main
   ```

4. **Run tests**:
   ```powershell
   .\.venv\Scripts\pytest.exe -v
   ```

## Useful Endpoints
- `GET /health` — check server, Gemini, and Telegram config status
- `GET /j/{short_code}?u={user_id}` — tracked redirect to the employer's apply URL
- `GET /api/stats` 🔒 — live funnel metrics (CV upload rate, matches sent, saves, CTR)
- `POST /api/ingest?include_live_ats=true` 🔒 — run live ingestion (Kalibrr, Dealls, Greenhouse, Lever, Ashby, Jobicy, Remotive, JSearch)
- `GET /health/ai` 🔒 — live Gemini probe (spends API quota)

🔒 = admin endpoint. Set `ADMIN_API_TOKEN` in `.env` (generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`) and send it as a header:
```bash
curl -H "Authorization: Bearer $ADMIN_API_TOKEN" https://<your-host>/api/stats
curl -X POST -H "Authorization: Bearer $ADMIN_API_TOKEN" "https://<your-host>/api/ingest?include_live_ats=true"
```
`X-Admin-Token: <token>` works too. If `ADMIN_API_TOKEN` is empty, these endpoints return `503` so they are never left open by accident; a wrong or missing token returns `401`.


## 24/7 Cloud Deployment (Railway / Render)

Deployment configs (`Dockerfile`, `.dockerignore`, `render.yaml`, `railway.json`) are included so you can run the bot 24/7 with persistent SQLite storage and HTTPS click-through tracking:

### Option A: Render (1-Click Blueprint via `render.yaml`)
1. Go to https://dashboard.render.com → **New +** → **Blueprint** → connect `gzviolet21/freshgrad-agent`.
2. Render automatically provisions the Docker web service (Singapore region) + a 1GB persistent disk at `/data`.
3. Fill in the prompted environment variables:
   - `TELEGRAM_BOT_TOKEN`
   - `GEMINI_API_KEY`
   - `RAPIDAPI_KEY` *(optional — Kalibrr + Dealls run quota-free without it)*
   - `PUBLIC_BASE_URL` = `https://<your-service>.onrender.com` *(automatically switches match links from direct URLs to tracked `/j/{short_code}` redirects!)*
   - `ADMIN_API_TOKEN` is generated for you by the blueprint. Copy it from the service's **Environment** tab to call the admin endpoints.

### Option B: Railway (`railway.json` + `Dockerfile`)
1. Create a new project from your GitHub repo (`gzviolet21/freshgrad-agent`).
2. Add a **Volume** mounted at `/data` and set `DATABASE_PATH=/data/freshgrad.db`.
3. Generate a public domain in Railway Settings and set `PUBLIC_BASE_URL=https://<your-app>.up.railway.app` along with `TELEGRAM_BOT_TOKEN` and `GEMINI_API_KEY`.
4. Set the admin token: in the service's **Variables** tab click **New Variable**, name it `ADMIN_API_TOKEN`, and paste the output of `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Railway redeploys on save. Without it, `/api/stats`, `/api/ingest` and `/health/ai` return `503`.
   *Already deployed?* Add the variable **before** this change reaches the service, so the admin endpoints never go dark.
5. Verify deployment at `https://<your-app>/health` (`status: "ok"`, `telegram_configured: true`).
