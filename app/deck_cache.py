"""Per-user ranked deck cache for the web feed.

Every ``/api/web/match/batch`` call used to re-rank the whole pool and make one Gemini judge
call (~15-20 s in production), so the feed stalled between batches. Now one ranking fills a
deck of ``fill_size`` jobs for the user. Later batches are sliced from it at once, and when
fewer than ``low_water`` unseen jobs are left, a background thread ranks the next jobs (the
current deck excluded) and appends them, so the user should never wait after the first load.

A deck is dropped when it expires (``ttl_seconds``) or when anything that changes ranking
changes: target locations, visa, blocked keywords, industries, salary filters, or the CV.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from app.models import Job, User, UserCV

logger = logging.getLogger(__name__)

Ranked = tuple[Job, float, list[str]]
# compute(extra_exclude_ids) -> ranked jobs, best first
ComputeFn = Callable[[set[int]], list[Ranked]]


@dataclass
class _Deck:
    signature: tuple
    created: float
    items: list[tuple[int, float, list[str]]] = field(default_factory=list)
    filling: bool = False
    exhausted: bool = False  # the last fill found nothing new


def deck_signature(user: User, cv: Optional[UserCV]) -> tuple:
    return (
        tuple(sorted(x.lower() for x in user.target_locations)),
        user.needs_visa,
        tuple(sorted(x.lower() for x in user.negative_keywords)),
        tuple(sorted(x.lower() for x in user.preferred_industries)),
        tuple(sorted(x.lower() for x in user.blocked_industries)),
        user.min_salary_idr,
        bool(user.salary_only),
        user.language,
        cv.updated_at.isoformat() if cv is not None and cv.updated_at else None,
        tuple(cv.structured.inferred_roles) if cv is not None else (),
    )


class DeckCache:
    def __init__(
        self,
        ttl_seconds: float = 1800.0,
        fill_size: int = 24,
        low_water: int = 8,
        on_new_items: Callable[[list[Ranked]], None] | None = None,
        background: bool = True,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.fill_size = fill_size
        self.low_water = low_water
        self.on_new_items = on_new_items
        self.background = background
        self._decks: dict[int, _Deck] = {}
        self._lock = threading.Lock()

    def invalidate(self, user_id: int) -> None:
        with self._lock:
            self._decks.pop(user_id, None)

    def _append(self, deck: _Deck, ranked: list[Ranked]) -> list[Ranked]:
        known = {jid for jid, _, _ in deck.items}
        fresh = [r for r in ranked if r[0].id is not None and r[0].id not in known]
        deck.items.extend((r[0].id, r[1], r[2]) for r in fresh)
        deck.exhausted = not fresh
        return fresh

    def _notify(self, fresh: list[Ranked]) -> None:
        if fresh and self.on_new_items is not None:
            try:
                self.on_new_items(fresh)
            except Exception:
                logger.exception("deck cache on_new_items hook failed")

    def take(
        self,
        user: User,
        cv: UserCV,
        *,
        limit: int,
        exclude_ids: set[int],
        compute: ComputeFn,
        is_available: Callable[[int], Optional[Job]],
    ) -> list[Ranked]:
        """Up to ``limit`` ranked jobs the user hasn't seen, best first.

        ``is_available(job_id)`` returns the current Job, or None when it was matched / acted on,
        left the pool, or has a dead link since the deck was built.
        """
        assert user.id is not None
        sig = deck_signature(user, cv)
        now = time.monotonic()
        with self._lock:
            deck = self._decks.get(user.id)
            if deck is None or deck.signature != sig or now - deck.created > self.ttl_seconds:
                deck = _Deck(signature=sig, created=now)
                self._decks[user.id] = deck
                needs_fill = True
            else:
                needs_fill = False

        if needs_fill:
            fresh = self._append(deck, compute(set()))
            self._notify(fresh)

        picked, remaining = self._select(deck, limit, exclude_ids, is_available)
        if not picked and not needs_fill:
            # Deck used up (or everything in it went stale): rank again now, the deck excluded.
            fresh = self._append(deck, compute({jid for jid, _, _ in deck.items}))
            self._notify(fresh)
            picked, remaining = self._select(deck, limit, exclude_ids, is_available)

        if remaining < self.low_water and not deck.exhausted:
            self._refill_later(user.id, deck, compute)
        return picked

    def _select(
        self,
        deck: _Deck,
        limit: int,
        exclude_ids: set[int],
        is_available: Callable[[int], Optional[Job]],
    ) -> tuple[list[Ranked], int]:
        picked: list[Ranked] = []
        remaining = 0
        for jid, score, reasons in list(deck.items):
            if jid in exclude_ids:
                continue
            job = is_available(jid)
            if job is None:
                continue
            if len(picked) < limit:
                picked.append((job, score, reasons))
            else:
                remaining += 1
        return picked, remaining

    def _refill_later(self, user_id: int, deck: _Deck, compute: ComputeFn) -> None:
        with self._lock:
            if deck.filling or self._decks.get(user_id) is not deck:
                return
            deck.filling = True

        def run() -> None:
            try:
                fresh = self._append(deck, compute({jid for jid, _, _ in deck.items}))
                self._notify(fresh)
            except Exception:
                logger.exception("background deck refill failed for user %s", user_id)
            finally:
                deck.filling = False

        if self.background:
            threading.Thread(target=run, name=f"deck-refill-{user_id}", daemon=True).start()
        else:
            run()
