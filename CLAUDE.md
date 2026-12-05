# CLAUDE.md — Fresh-Grad Full-Time Job Agent (Indonesia / Jabodetabek-First)

Shared engineering guide for **Claude Code** and **Antigravity** collaborating on `freshgrad-agent`.

---

## 1. Product Focus & Non-Negotiables
- **Target Audience**: Fresh graduates (0–2 YOE) seeking **full-time** roles, starting with **Indonesia — especially Jabodetabek** (Jakarta, Bogor, Depok, Tangerang, Tangsel, BSD, Serpong, Bekasi, Cikarang, Karawaci), with secondary coverage for Remote APAC & SEA (SG/MY).
- **Core Wedge**: **CV-first Telegram Bot** — users drop a PDF/DOCX CV → auto-extracted skills & inferred roles → verified 0–2 YOE full-time matches with *"Why it fits your CV"* + 1-tap `🔗 Apply Now`, `⚡ Tailor CV & DM`, and `🔖 Save` (with 48h deadline reminders).
- **Strict Filtering**: Never surface internships (`intern`, `magang`, `pkl`) or senior/mid roles (`3+` years required, `Senior`, `Lead`, `Manager`, `Staff Engineer`). Note: Indonesian entry-level titles like `Finance Staff` or `Admin Staff` *are* valid fresh-grad roles.

---

## 2. Architecture Map
```text
app/
├── config.py              # Pydantic settings (always resolves freshgrad-agent/.env)
├── models.py              # Pydantic models: User, UserCV, StructuredCV, Job, Match, TailoringResult
├── db.py                  # SQLite (WAL) repository (designed for future Postgres + pgvector swap)
├── ai/
│   ├── client.py          # google-genai wrapper (Gemini Flash + embeddings) with offline hash fallback
│   ├── cv_parser.py       # PDF (pypdf) & DOCX (python-docx) text extraction + structured CV JSON
│   ├── classifier.py      # 0-2 YOE full-time classifier (EN + Bahasa Indonesia) + JD skill extraction
│   └── matcher.py         # Hard filters (Jabodetabek/ID/visa/0-2 YOE) + vector/skill ranking + CV tailoring & DM
├── ingestion/
│   ├── ats.py             # Concurrent fetchers: JSearch v5 (/search-v2), Greenhouse, Lever, Ashby, Jobicy, Remotive, Adzuna
│   ├── seed_sea.py        # Fallback curated dataset (auto-cleared once live jobs ingest)
│   └── pipeline.py        # Ingestion orchestrator + CLI (`python -m app.ingestion.pipeline --live`)
├── channels/
│   ├── base.py            # Channel-agnostic card formatting + smart link resolver (direct URL on localhost, /j/{code} in prod)
│   └── telegram_bot.py    # python-telegram-bot v22 handlers (/start, /match, /saved, /cv, /settings, /invite)
├── server.py              # FastAPI app (/health, /j/{short_code}, /api/stats, /api/ingest)
└── main.py                # Unified entrypoint: FastAPI + Telegram polling + periodic ingestion/digest/reminders
```

---

## 3. Environment & Commands (Windows PowerShell)
- **Python runtime**: `.\.venv\Scripts\python.exe` (Python 3.14; Node.js is not installed on this machine).
- **Secrets**: Stored in `.env` (gitignored — **never** commit or print `.env` contents).
- **Run full test suite**:
  ```powershell
  .\.venv\Scripts\python.exe -m pytest -v
  ```
- **Run live Jabodetabek & SEA job ingestion**:
  ```powershell
  .\.venv\Scripts\python.exe -m app.ingestion.pipeline --live
  ```
- **Start Telegram bot + FastAPI server**:
  ```powershell
  .\.venv\Scripts\python.exe -m app.main
  ```

---

## 4. Known API Quirks (Save Yourself Debugging Time!)
- **RapidAPI JSearch (`v5`)**:
  - Endpoint is `GET https://jsearch.p.rapidapi.com/search-v2` (NOT `/search`), and jobs live at `response["data"]["jobs"]`.
  - For **`country="id"`** (Indonesia), you **MUST** set `language="id"` and **OMIT** `employment_types="FULLTIME"` and `job_requirements` — otherwise Google for Jobs Indonesia returns `0` results. Our local classifier in `app/ai/classifier.py` handles `magang` / `0–2 YOE` filtering instead.
- **Telegram Inline URL Buttons**:
  - Telegram rejects `http://localhost:...` URLs in `InlineKeyboardButton(url=...)`. `resolve_apply_link()` in `app/channels/base.py` automatically returns the direct employer `apply_url` when `PUBLIC_BASE_URL` is local, and switches to `/j/{short_code}?u={user_id}` when deployed on HTTPS.

---

## 5. Multi-Agent Collaboration Protocol (Antigravity + Claude Code)
1. **Before starting work**: Read `TASKS.md` and run `git status` / `git log -n 5` to see what the other agent just shipped.
2. **Claim a task**: Mark the task `[IN PROGRESS - Claude Code]` or `[IN PROGRESS - Antigravity]` in `TASKS.md` (and work on a feature branch if making large changes).
3. **Before finishing**:
   - Run `.\.venv\Scripts\python.exe -m pytest -v` and ensure all tests pass.
   - Update `TASKS.md` (move task to `Done` + add a 1-line handoff note).
   - Commit cleanly with a descriptive message (never commit `.env`, `.venv/`, or `data/*.db`).
