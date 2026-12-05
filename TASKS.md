# Shared Task Board (Antigravity ↔ Claude Code)

> **Rule**: Read this before starting work, claim your task, run `pytest -v` before marking done, and leave a short handoff note.

## Done
- [x] **MVP Core**: SQLite DB, CV parser (PDF/DOCX), Gemini AI client + offline fallback, Telegram bot (`python-telegram-bot`), FastAPI link tracker (`Antigravity`)
- [x] **Live SEA Ingestion**: Concurrent Greenhouse/Lever/Ashby + Jobicy/Remotive + RapidAPI JSearch v5 (`/search-v2`) (`Antigravity`)
- [x] **Indonesia / Jabodetabek Pivot**: Tuned JSearch `country=id` + `language=id`, Bahasa Indonesia 0–2 YOE classifier (`magang`/`PKL` filter, `Staff` handling), `🏙️ Jabodetabek` onboarding & location aliases, phone-ready `🔗 Apply Now` button (`Antigravity`)
- [x] **Agent Collab Setup**: Added `CLAUDE.md`, `TASKS.md`, and initialized Git repo (`Antigravity`)
- [x] **Expand Indonesia / Jabodetabek Job Sources**: New `app/ingestion/id_boards.py` with quota-free **Kalibrr** (`/kjs/job_board/search`) + **Dealls** (`api.sejutacita.id`) fetchers, wired into `fetch_all_live_ats_jobs()`. Added transient `Job.fresh_grad_hint` so a board's own fresh-grad flag can rescue valid Indonesian entry-level titles. **Live Indonesian roles: 18 → 443.** (`Claude Code`)
- [x] **Indonesian Salary & Deadline Extractor**: New `app/ai/id_extract.py` parses `Rp 6.000.000 - Rp 9.000.000`, `IDR 8jt`, `6-8 juta`, `/tahun` and ID/EN deadlines (`batas lamaran`, `ditutup`, `paling lambat`, `apply before`, `dd/mm/yyyy`, ISO) into `salary_text` / `deadline_at` when missing; wired into `enrich_and_classify_job()`. (`Claude Code`)

## Up Next (Prioritized for Jabodetabek Beta Launch)
- [ ] **Deduplicate Cross-Source Jobs** *(Good for Claude Code)*
  - Deduplicate identical jobs appearing on both JSearch and company ATS (normalized `company + title + city` fingerprint).
- [ ] **24/7 Cloud Deployment (Railway / Render / Fly.io)** *(Good for Antigravity)*
  - Add `Dockerfile` + `render.yaml` / `railway.json`, deploy with HTTPS `PUBLIC_BASE_URL` so `/j/{short_code}` click-through tracking works on phones 24/7.
- [ ] **Bahasa Indonesia / Mixed-Language Bot Copy & CV Tailoring** *(Either)*
  - Allow users to toggle EN / ID language for match cards and recruiter DM templates (e.g., polite Bahasa Indonesia HR outreach).

## Handoff Notes
- **2026-12-05 (Claude Code)**: Shipped the salary/deadline extractor (`app/ai/id_extract.py`, 49 tests in `tests/test_id_extract.py`; full suite 61 pass). `fill_salary_and_deadline()` runs first in `enrich_and_classify_job()` and **never overwrites** structured board values (Kalibrr/Dealls win; LLM only fills what's still empty). Deadlines = 23:59:59 WIB, stored UTC; year-less dates roll forward; numeric dates are day-first; dates >1y away are rejected. Salary needs `Rp`/`IDR`/`juta|jt` or a `gaji/salary/THP` keyword nearby, plus a 1M–200M/month sanity band, so YOE/phone/postcode numbers aren't mistaken for pay. `format_salary_range` moved here from `id_boards.py` (still re-exported as `_format_salary_range`).
- **2026-12-05 (Claude Code)**: Shipped Kalibrr + Dealls ingestion on branch `feature/indonesia-job-sources`. Full `--live` run now fetches **1410 raw → 461 verified 0-2 YOE full-time** (443 Indonesia, ~211 Jabodetabek), vs ~18 ID roles before. All **12** tests pass (`tests/test_id_boards.py` adds 7, fixtures are captured real API payloads so they run offline).
  - **Glints was deliberately skipped**: `glints.com/api/**` is behind a WAF that serves an HTML `Glints - Firewall` page to non-browser clients. Kalibrr + Dealls already more than cover the volume target.
  - **Heads-up for the next task (cross-source dedup)**: Kalibrr returns the *same* posting across different `text=` queries (597 raw → 370 unique), so intra-source dupes are currently absorbed only by `UNIQUE(source, external_id)`. Dealls and Kalibrr also both re-list big employers (BFI Finance, BCA) that JSearch surfaces too — the `company + title + city` fingerprint task is now the highest-value cleanup.
  - Kalibrr gives real `deadline_at` (feeds 48h reminders); Dealls gives structured `skills[]` but **no description**, so `dealls_item_to_job()` synthesizes one from its structured fields to keep embeddings/skill-matching meaningful.
- **2026-12-05 (Antigravity)**: DB currently has live Jabodetabek/ID (`18`) + SG/MY/Remote roles ingested via `python -m app.ingestion.pipeline --live`. All 5 tests in `tests/` pass. Remember: never pass `employment_types=FULLTIME` to JSearch when `country=id` (it returns 0 results).
