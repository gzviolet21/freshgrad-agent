# Shared Task Board (Antigravity ↔ Claude Code)

> **Rule**: Read this before starting work, claim your task, run `pytest -v` before marking done, and leave a short handoff note.

## Done
- [x] **MVP Core**: SQLite DB, CV parser (PDF/DOCX), Gemini AI client + offline fallback, Telegram bot (`python-telegram-bot`), FastAPI link tracker (`Antigravity`)
- [x] **Live SEA Ingestion**: Concurrent Greenhouse/Lever/Ashby + Jobicy/Remotive + RapidAPI JSearch v5 (`/search-v2`) (`Antigravity`)
- [x] **Indonesia / Jabodetabek Pivot**: Tuned JSearch `country=id` + `language=id`, Bahasa Indonesia 0–2 YOE classifier (`magang`/`PKL` filter, `Staff` handling), `🏙️ Jabodetabek` onboarding & location aliases, phone-ready `🔗 Apply Now` button (`Antigravity`)
- [x] **Agent Collab Setup**: Added `CLAUDE.md`, `TASKS.md`, and initialized Git repo (`Antigravity`)

## Up Next (Prioritized for Jabodetabek Beta Launch)
- [ ] **Expand Indonesia / Jabodetabek Job Sources** *(Good for Claude Code)*
  - Add direct fetchers/scrapers for **Glints ID**, **Dealls**, or **Kalibrr** (public JSON/GraphQL endpoints) so we aren't limited to RapidAPI free-tier quota and get 100+ fresh Jabodetabek roles (Tech, Data, MT, Finance, Ops, Marketing).
- [ ] **Indonesian Salary & Deadline Extractor** *(Good for Claude Code)*
  - Parse `Rp 6.000.000 - Rp 9.000.000`, `IDR 8jt`, and Indonesian deadline dates (`batas lamaran`, `ditutup ...`) from raw JSearch/Dealls descriptions into `salary_text` and `deadline_at`.
- [ ] **Deduplicate Cross-Source Jobs** *(Good for Claude Code)*
  - Deduplicate identical jobs appearing on both JSearch and company ATS (normalized `company + title + city` fingerprint).
- [ ] **24/7 Cloud Deployment (Railway / Render / Fly.io)** *(Good for Antigravity)*
  - Add `Dockerfile` + `render.yaml` / `railway.json`, deploy with HTTPS `PUBLIC_BASE_URL` so `/j/{short_code}` click-through tracking works on phones 24/7.
- [ ] **Bahasa Indonesia / Mixed-Language Bot Copy & CV Tailoring** *(Either)*
  - Allow users to toggle EN / ID language for match cards and recruiter DM templates (e.g., polite Bahasa Indonesia HR outreach).

## Handoff Notes
- **2026-12-05 (Antigravity)**: DB currently has live Jabodetabek/ID (`18`) + SG/MY/Remote roles ingested via `python -m app.ingestion.pipeline --live`. All 5 tests in `tests/` pass. Remember: never pass `employment_types=FULLTIME` to JSearch when `country=id` (it returns 0 results).
