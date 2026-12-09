"""Simulate many phones using ShareLok at once, each with a different fake CV.

Offline only: one in-process bot (Telegram handlers + WhatsApp Baileys-bridge handler),
one temporary SQLite DB, a fictional job pool. No Telegram, WhatsApp or Gemini calls,
no .env needed.

    python scripts/simulate_users.py                       # 18 phones, offline AI
    python scripts/simulate_users.py --ai scripted --copies 5 --report sim.md
    python scripts/simulate_users.py --export-cvs out/fake_cvs   # files for manual phone tests

--ai offline   : no Gemini, like a prod outage or an exhausted daily cap (photos fail).
--ai scripted  : Gemini's multimodal CV read is simulated, so photos and scans parse.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from multiuser_sim.cv_files import export_all  # noqa: E402
from multiuser_sim.harness import render_markdown, run_simulation  # noqa: E402
from multiuser_sim.personas import PERSONAS  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ai", choices=("offline", "scripted"), default="offline")
    ap.add_argument("--copies", type=int, default=1, help="phones per persona (default 1 = 18 phones)")
    ap.add_argument("--jitter", type=float, default=0.02, help="max random pause between steps, seconds")
    ap.add_argument("--report", type=Path, help="also write the Markdown report here")
    ap.add_argument("--export-cvs", type=Path, help="write the fake CV files here and exit")
    args = ap.parse_args()

    if args.export_cvs:
        for path in export_all(args.export_cvs, PERSONAS):
            print(path)
        return 0

    with tempfile.TemporaryDirectory() as tmp:
        report = asyncio.run(
            run_simulation(tmp, ai_mode=args.ai, copies=max(1, args.copies), jitter=args.jitter)
        )
    md = render_markdown(report)
    print(md)
    if args.report:
        args.report.write_text(md, encoding="utf-8")
    failed = report.leaks or any(r.errors for r in report.results)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
