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
│   ├── id_boards.py       # Indonesian boards: Kalibrr + Dealls public JSON APIs (no quota, Jabodetabek-heavy)
│   ├── seed_sea.py        # Fallback curated dataset (auto-cleared once live jobs ingest)
│   └── pipeline.py        # Ingestion orchestrator + CLI (`python -m app.ingestion.pipeline --live`)
├── channels/
│   ├── base.py            # Channel-agnostic card formatting + smart link resolver (direct URL on localhost, /j/{code} in prod)
│   └── telegram_bot.py    # python-telegram-bot v22 handlers (/start, /match, /saved, /cv, /settings, /invite, /lang)
├── i18n.py                # EN / Bahasa Indonesia bot copy (`t(lang, key)`), ID day/month names, WIB greetings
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
- **Kalibrr (`https://www.kalibrr.com/kjs/job_board/search`)**:
  - Params: `country=Indonesia`, `text=<keyword>`, `limit` (100 is fine), `offset` for paging. Jobs live at `response["jobs"]`.
  - `work_experience` is a **coded band**, not a year count: `100` = fresh grad/<1yr, `200` = 1–2 yrs, `300` = 2–4 yrs. We drop anything `> 200`.
  - `tenure` must be `"Full time"` (other values: `Contractual`, `Part time`, `Internship/OJT`).
  - `apply_redirect_url` is often empty — fall back to `https://www.kalibrr.com/c/{company.code}/jobs/{id}/{slug}` (verified 200).
  - `is_open_to_fresh_grads` is gold: it sets `Job.fresh_grad_hint` so the classifier keeps valid Indonesian titles (`Community Officer`) that our regex taxonomy doesn't know.
- **Dealls (`https://api.sejutacita.id/v1/explore-job/job`)**:
  - Note the host is **`api.sejutacita.id`** (Dealls' former name) — `api.dealls.com` does not resolve.
  - `employmentTypes` is **case-sensitive**: use `fullTime` (NOT `FULLTIME`). Valid values: `fullTime, partTime, internship, contract, freelance, projectBased, volunteer, temporary`.
  - `limit` is hard-capped at **55**; page with `page=1..N`. Free-text search is `search=` (`q`/`keyword` are silently ignored).
  - The list endpoint returns **no job description** and there is no public detail endpoint, so we synthesize a description from `skills[]`, `salaryRange`, `workplaceType`, and company benefits.
  - Apply URL is `https://dealls.com/loker/{slug}`.
- **Glints**: skipped on purpose — `glints.com/api/**` sits behind a WAF that returns an HTML `Glints - Firewall` page to non-browser clients.
- **Telegram Inline URL Buttons**:
  - Telegram rejects `http://localhost:...` URLs in `InlineKeyboardButton(url=...)`. `resolve_apply_link()` in `app/channels/base.py` automatically returns the direct employer `apply_url` when `PUBLIC_BASE_URL` is local, and switches to `/j/{short_code}?u={user_id}` when deployed on HTTPS.

---

## 5. Multi-Agent Collaboration Protocol (Antigravity + Claude Code)
1. **Task Sizing & Division of Labor**:
   - **Small/medium tasks (<3 files, quick UX tweaks, endpoints, bug fixes)**: Implemented, tested, and pushed directly by Antigravity (no `claude -p` cold-start overhead).
   - **2+ independent features or a heavy module + other work**: Run in **true parallel using `git worktree`** (e.g. `git worktree add ../freshgrad-claude -b claude/<task>`) so Claude Code builds an isolated backend/test module while Antigravity simultaneously builds a non-overlapping feature on `main`, then merge, run `pytest`, and push once.
2. **Before starting work**: Read `TASKS.md` and run `git status` / `git log -n 5` to see what the other agent just shipped.
3. **Before finishing**:
   - Run `.\.venv\Scripts\python.exe -m pytest -q` and ensure all tests pass.
   - Update `TASKS.md` (move task to `Done` + add a 1-line handoff note).
   - Commit cleanly with a descriptive message (never commit `.env`, `.venv/`, or `data/*.db`).
