"""Web feed deck cache: one ranking (one Gemini judge call) serves many batches."""
from __future__ import annotations

import time
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app import web_routes
from app.ai.client import AIClient
from app.config import Settings
from app.db import Database
from app.deck_cache import DeckCache
from app.models import Job, StructuredCV, User, UserCV
from app.server import create_app

NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)


def _job(i: int) -> Job:
    return Job(id=i, external_id=f"j{i}", source="kalibrr:id", title=f"Role {i}", company=f"PT {i}",
               location="Jakarta", apply_url=f"https://example.com/{i}")


def _user(**kw) -> User:
    return User(id=1, channel_user_id="1", created_at=NOW, target_locations=["Jabodetabek"], **kw)


def _cv(**kw) -> UserCV:
    return UserCV(id=1, user_id=1, raw_text="cv", structured=StructuredCV(**kw), updated_at=NOW)


class _Compute:
    def __init__(self, n_total: int, per_fill: int) -> None:
        self.calls: list[set[int]] = []
        self.jobs = [_job(i) for i in range(1, n_total + 1)]
        self.per_fill = per_fill

    def __call__(self, exclude: set[int]):
        self.calls.append(set(exclude))
        fresh = [j for j in self.jobs if j.id not in exclude][: self.per_fill]
        return [(j, 0.9 - j.id * 0.01, ["fit"]) for j in fresh]


def _take(cache, compute, seen: set[int], limit=8, user=None, cv=None):
    jobs = {j.id: j for j in compute.jobs}
    return cache.take(user or _user(), cv or _cv(), limit=limit, exclude_ids=set(), compute=compute,
                      is_available=lambda jid: None if jid in seen else jobs[jid])


def test_batches_come_from_one_ranking_and_refill_before_running_out() -> None:
    compute = _Compute(n_total=60, per_fill=24)
    cache = DeckCache(fill_size=24, low_water=8, background=False)
    seen: set[int] = set()
    first = _take(cache, compute, seen)
    assert [j.id for j, _, _ in first] == list(range(1, 9))
    assert len(compute.calls) == 1
    seen |= {j.id for j, _, _ in first}

    second = _take(cache, compute, seen)
    assert [j.id for j, _, _ in second] == list(range(9, 17))
    # 8 left after this batch -> not below low water yet: still one ranking.
    assert len(compute.calls) == 1
    seen |= {j.id for j, _, _ in second}

    third = _take(cache, compute, seen)
    assert [j.id for j, _, _ in third] == list(range(17, 25))
    # 0 left -> refilled (in the background in production), the deck's jobs excluded.
    assert len(compute.calls) == 2 and compute.calls[1] == set(range(1, 25))
    seen |= {j.id for j, _, _ in third}
    assert [j.id for j, _, _ in _take(cache, compute, seen)][:1] == [25]


def test_deck_resets_when_filters_or_cv_change() -> None:
    compute = _Compute(n_total=30, per_fill=24)
    cache = DeckCache(background=False)
    _take(cache, compute, set())
    _take(cache, compute, set(), user=_user(negative_keywords=["sales"]))
    _take(cache, compute, set(), user=_user(negative_keywords=["sales"]), cv=_cv(inferred_roles=["Analyst"]))
    assert len(compute.calls) == 3


def test_used_up_deck_ranks_again_and_stops_when_nothing_is_new() -> None:
    compute = _Compute(n_total=5, per_fill=24)
    cache = DeckCache(background=False)
    seen: set[int] = set()
    seen |= {j.id for j, _, _ in _take(cache, compute, seen)}
    assert len(seen) == 5
    assert _take(cache, compute, seen) == []
    calls = len(compute.calls)
    assert _take(cache, compute, seen) == []
    assert len(compute.calls) <= calls + 1  # no refill storm once exhausted


def test_web_batches_after_the_first_skip_the_slow_ranking(tmp_path, monkeypatch) -> None:
    cfg = Settings(gemini_api_key="", telegram_bot_token="", admin_api_token="a", web_session_secret="s",
                   verify_apply_links=False)
    db = Database(tmp_path / "web.db")
    ai = AIClient(cfg)
    for i in range(30):
        db.upsert_job(Job(external_id=f"w{i}", source="kalibrr:id", title=f"Junior Data Analyst {i}",
                          company=f"PT Data {i}", location="Jakarta Selatan", country="Indonesia",
                          apply_url=f"https://example.com/{i}", min_yoe=0, max_yoe=1,
                          description_text="Fresh graduate. Python SQL Excel.", skills_required=["Python", "SQL"],
                          embedding=ai.embed("Junior Data Analyst Python SQL")))
    real_rank = web_routes.rank_jobs_for_user
    calls: list[int] = []

    def slow_rank(*args, **kwargs):  # stands in for the Gemini judge call
        calls.append(1)
        time.sleep(0.6)
        return real_rank(*args, **kwargs)

    monkeypatch.setattr(web_routes, "rank_jobs_for_user", slow_rank)
    client = TestClient(create_app(db=db, ai=ai, settings=cfg))
    cv = b"BUDI\nbudi@example.com\nS1 Statistika, UI (2025)\nTarget: Junior Data Analyst\nSkills: Python, SQL, Excel\n"
    assert client.post("/api/web/cv", content=cv, headers={"X-Filename": "cv.txt"}).status_code == 200

    t0 = time.monotonic()
    b1 = client.post("/api/web/match/batch", json={"limit": 8, "exclude_ids": [], "mark_first_sent": True}).json()
    first_s = time.monotonic() - t0
    ids1 = [j["id"] for j in b1["jobs"]]
    assert len(ids1) == 8

    t0 = time.monotonic()
    b2 = client.post("/api/web/match/batch", json={"limit": 8, "exclude_ids": ids1, "mark_first_sent": False}).json()
    second_s = time.monotonic() - t0
    ids2 = [j["id"] for j in b2["jobs"]]
    assert ids2 and not set(ids1) & set(ids2)
    assert first_s >= 0.6 and second_s < 0.3, (first_s, second_s)
