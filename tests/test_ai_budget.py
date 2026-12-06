from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

from app.ai.budget import DailyBudget
from app.ai.client import AIClient
from app.config import Settings


def test_budget_caps_and_resets_next_day(tmp_path) -> None:
    budget = DailyBudget(tmp_path / "b.db", "gemini_generate", 3)
    day1 = datetime(2026, 12, 6, 10, tzinfo=timezone.utc)
    assert [budget.consume(day1) for _ in range(4)] == [True, True, True, False]
    assert budget.used_today(day1) == 3
    assert budget.consume(day1 + timedelta(days=1)) is True


def test_budget_persists_across_instances(tmp_path) -> None:
    now = datetime(2026, 12, 6, 10, tzinfo=timezone.utc)
    DailyBudget(tmp_path / "b.db", "x", 2).consume(now)
    DailyBudget(tmp_path / "b.db", "x", 2).consume(now)
    assert DailyBudget(tmp_path / "b.db", "x", 2).consume(now) is False
    # Buckets are independent.
    assert DailyBudget(tmp_path / "b.db", "y", 2).consume(now) is True


def test_budget_is_atomic_under_threads(tmp_path) -> None:
    budget = DailyBudget(tmp_path / "b.db", "t", 50)
    results: list[bool] = []
    lock = threading.Lock()

    def worker() -> None:
        for _ in range(10):
            ok = budget.consume()
            with lock:
                results.append(ok)

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 50
    assert budget.used_today() == 50


def test_zero_limit_disables_budget(tmp_path) -> None:
    budget = DailyBudget(tmp_path / "b.db", "off", 0)
    assert all(budget.consume() for _ in range(5))


class _FakeModels:
    def __init__(self) -> None:
        self.calls = 0

    def generate_content(self, **kwargs):
        self.calls += 1

        class _Res:
            text = '{"value": "ok"}'

        return _Res()


class _FakeGenai:
    def __init__(self) -> None:
        self.models = _FakeModels()


def test_ai_client_stops_generating_past_daily_cap(tmp_path) -> None:
    from pydantic import BaseModel

    class Out(BaseModel):
        value: str

    cfg = Settings(gemini_api_key="", database_path=str(tmp_path / "ai.db"), max_daily_gemini_calls=2)
    ai = AIClient(cfg)
    fake = _FakeGenai()
    ai._client = fake  # simulate a live client
    ai.budget = DailyBudget(cfg.db_path, "gemini_generate", cfg.max_daily_gemini_calls)

    assert ai.generate_json("p", Out) is not None
    assert ai.generate_json_from_file("p", b"%PDF", "application/pdf", Out) is not None
    assert ai.generate_json("p", Out) is None  # capped: falls back to offline path
    assert fake.models.calls == 2


def test_offline_client_has_no_budget() -> None:
    assert AIClient(Settings(gemini_api_key="")).budget is None
