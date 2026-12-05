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
- `GET /api/stats` — live funnel metrics (CV upload rate, matches sent, saves, CTR)
- `POST /api/ingest?include_live_ats=true` — run live ingestion (Kalibrr, Dealls, Greenhouse, Lever, Ashby, Jobicy, Remotive, JSearch)
