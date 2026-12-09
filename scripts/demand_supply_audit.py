"""Read-only demand vs supply audit. Prints AGGREGATES ONLY (logs may be public).

Usage (inside the app container): python scripts/demand_supply_audit.py /data/freshgrad.db
The prod DB is opened mode=ro and copied to a temp file via the sqlite backup API;
everything else runs on the copy, so prod is never written.
"""
from __future__ import annotations

import json
import os
import sqlite3
import statistics
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from app.ai import matcher as M
from app.ai.eligibility import check_eligibility
from app.ai.id_extract import classify_industry, parse_salary_monthly_idr
from app.db import Database

REGIONS = ["jabodetabek", "bandung/jabar", "solo/jogja", "semarang/jateng", "surabaya/jatim",
           "bali/nusra", "sumatera", "kalimantan/sulawesi", "singapore", "malaysia"]


_TMP_DIRS: list[str] = []


def region_of(job) -> str:
    loc = f"{job.location} {job.country}".lower()
    if job.is_remote or "remote" in loc:
        return "remote"
    import re
    for r in REGIONS:
        if any(re.search(rf"\b{re.escape(a)}\b", loc) for a in M._LOCATION_ALIASES[r]):
            return r
    if "indonesia" in loc:
        return "indonesia(unspecified)"
    return "other"


def fam(source: str) -> str:
    return source.split(":", 1)[0]


def pct(a, b):
    return f"{(100 * a / b):.0f}%" if b else "-"


def show(title, counter, n=25):
    print(f"\n== {title} ==")
    for k, v in counter.most_common(n):
        print(f"  {v:5d}  {k}")


def main(src_path: str) -> None:
    d = tempfile.mkdtemp()
    _TMP_DIRS.append(d)
    tmp = os.path.join(d, "copy.db")
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    dst = sqlite3.connect(tmp)
    src.backup(dst)
    src.close(); dst.close()
    db = Database(tmp)
    now = datetime.now(timezone.utc)

    # ---------------- supply ----------------
    active = db._get_active_fresh_grad_jobs(limit=100000)
    window = {j.id for j in db._get_active_fresh_grad_jobs()}  # what users actually see (LIMIT 600)
    print(f"ACTIVE fresh-grad jobs: {len(active)}  | in matcher window (600 newest): {len(window)}"
          f"  | invisible to matcher: {len(active) - len(window)}")
    by_src, by_reg, by_ind, by_fam = Counter(), Counter(), Counter(), Counter()
    sal, direct, new48 = Counter(), Counter(), Counter()
    outside_by_src = Counter()
    for j in active:
        s = fam(j.source)
        by_src[s] += 1
        by_reg[region_of(j)] += 1
        by_ind[j.industry or classify_industry(j.title, j.company, j.company_summary, j.description_text) or "(none)"] += 1
        fs = M._title_families(j.title) or {"(no family)"}
        for f in fs:
            by_fam[f] += 1
        lo, hi = parse_salary_monthly_idr(j.salary_text)
        if lo or hi:
            sal[s] += 1
        if "jooble" not in (j.apply_url or "") and not j.apply_url.startswith("mailto:") and (not j.source_url or j.apply_url != j.source_url):
            direct[s] += 1
        if j.created_at and (now - j.created_at.replace(tzinfo=j.created_at.tzinfo or timezone.utc)) < timedelta(hours=48):
            new48[s] += 1
        if j.id not in window:
            outside_by_src[s] += 1
    print("\n== Supply by source family (active | new 48h | with salary | outside 600 window) ==")
    for s, v in by_src.most_common():
        print(f"  {v:5d}  {s:22s} new48h={new48[s]:4d} salary={pct(sal[s], v):>4s} outside_window={outside_by_src[s]}")
    show("Supply by region", by_reg)
    show("Supply by industry", by_ind)
    show("Supply by role family (title)", by_fam, 40)

    # ---------------- demand ----------------
    with db._conn() as c:
        n_users = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        by_chan = Counter(r[0] for r in c.execute("SELECT channel FROM users"))
        steps = Counter(r[0] for r in c.execute("SELECT onboarding_step FROM users"))
        active14 = c.execute("SELECT COUNT(DISTINCT user_id) FROM matches WHERE created_at >= ?",
                             ((now - timedelta(days=14)).isoformat(),)).fetchone()[0]
    print(f"\nUSERS total={n_users} channels={dict(by_chan)} steps={dict(steps)} active_14d={active14}")

    users = db.list_ready_users()
    loc_d, ind_d, fam_d, major_d, deg_d, role_d, neg_d = (Counter() for _ in range(7))
    unmapped_roles = Counter()
    sal_filter = 0
    per_user = []
    kill = Counter()
    fam_supply = defaultdict(list)
    for u in users:
        for l in u.target_locations or ["(any)"]:
            loc_d[l.lower()] += 1
        for i in u.preferred_industries:
            ind_d[i] += 1
        for k in u.negative_keywords:
            neg_d[k.lower()] += 1
        if u.salary_only or u.min_salary_idr:
            sal_filter += 1
        cv = db.get_user_cv(u.id)
        if not cv:
            continue
        st = cv.structured
        major_d[(st.major or "(none)").strip().lower()] += 1
        deg_d[(st.degree or "(none)").split()[0].strip(".,").upper() if st.degree else "(none)"] += 1
        ufams = set()
        for r in st.inferred_roles:
            role_d[r.strip()] += 1
            f = M._role_families(r)
            if not f:
                unmapped_roles[r.strip()] += 1
            ufams |= f
        for f in ufams or {"(unmapped)"}:
            fam_d[f] += 1
        # funnel on the FULL active pool
        n_loc = n_hard = n_elig = n_good = n_good_window = 0
        n_role = 0
        for j in active:
            if not M._location_matches(u, j):
                kill["location"] += 1; continue
            n_loc += 1
            if not M._passes_hard_filters(u, j):
                kill["industry/salary/negative kw"] += 1; continue
            n_hard += 1
            if not check_eligibility(cv, j).passed:
                kill["eligibility (major/GPA/lang/degree)"] += 1; continue
            n_elig += 1
            rs, _ = M._match_role(st.inferred_roles, j)
            if rs >= 0.6:
                n_role += 1
        ranked = M.rank_jobs_for_user(u, cv, active, _Offline(), top_k=10000)
        n_good = len(ranked)
        n_good_window = sum(1 for jj, _, _ in ranked if jj.id in window)
        with db._conn() as c:
            seen = {r[0] for r in c.execute("SELECT job_id FROM matches WHERE user_id=?", (u.id,))}
        unseen_good = sum(1 for jj, _, _ in ranked if jj.id in window and jj.id not in seen)
        per_user.append((n_loc, n_hard, n_elig, n_role, n_good, n_good_window, unseen_good))
        for f in ufams or {"(unmapped)"}:
            fam_supply[f].append(n_role)

    print(f"\nREADY users={len(users)}  with CV funnel rows={len(per_user)}  salary filter on={sal_filter}")
    show("Demand: target locations", loc_d)
    show("Demand: preferred industries", ind_d)
    show("Demand: role families (users)", fam_d, 40)
    show("Demand: raw inferred roles", role_d, 40)
    show("Demand: roles with NO family (matcher can only use phrase match)", unmapped_roles, 30)
    show("Demand: majors", major_d, 30)
    show("Demand: degree level", deg_d)
    show("Demand: negative keywords learned", neg_d)
    show("Jobs dropped per stage (summed over users)", kill)

    print("\n== Per-user funnel distribution (median / min / max) on full active pool ==")
    labels = ["in location", "pass hard filters", "pass eligibility", "role match>=adjacent",
              "offline score>=0.45", "...of those inside 600 window", "...not yet shown"]
    for i, lab in enumerate(labels):
        col = [p[i] for p in per_user]
        if col:
            print(f"  {lab:32s} median={statistics.median(col):6.0f} min={min(col):5d} max={max(col):5d}"
                  f" users<10={sum(1 for x in col if x < 10)}")
    print("\n== Role-matched supply per demanded family (median jobs / users) ==")
    for f, lst in sorted(fam_supply.items(), key=lambda kv: statistics.median(kv[1])):
        print(f"  {f:22s} users={len(lst):3d} median_jobs={statistics.median(lst):6.0f} min={min(lst)}")

    # ---------------- behaviour ----------------
    with db._conn() as c:
        rows = c.execute("SELECT j.source, j.title, m.status FROM matches m JOIN jobs j ON j.id=m.job_id").fetchall()
        clicks = c.execute("SELECT j.source FROM click_events e JOIN jobs j ON j.id=e.job_id").fetchall()
    st_src, st_fam = defaultdict(Counter), defaultdict(Counter)
    for r in rows:
        st_src[fam(r["source"])][r["status"]] += 1
        for f in M._title_families(r["title"]) or {"(no family)"}:
            st_fam[f][r["status"]] += 1
    print("\n== Match outcomes by source family (sent/saved/applied/dismissed) ==")
    for s, cnt in sorted(st_src.items(), key=lambda kv: -sum(kv[1].values())):
        print(f"  {s:22s} {dict(cnt)}")
    print("\n== Match outcomes by job role family ==")
    for s, cnt in sorted(st_fam.items(), key=lambda kv: -sum(kv[1].values())):
        print(f"  {s:22s} {dict(cnt)}")
    show("Apply clicks by source family", Counter(fam(r["source"]) for r in clicks))


class _Offline:
    is_live = False


if __name__ == "__main__":
    import shutil
    try:
        main(sys.argv[1])
    finally:
        for d in _TMP_DIRS:
            shutil.rmtree(d, ignore_errors=True)
