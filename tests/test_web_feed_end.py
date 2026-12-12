"""Feed end state (Vi's recording, issue #1): the deck must never end on a blank screen.

The blank screen came from prefetchDeck() returning early while a background prefetch was
in flight: the flown-out card stayed on screen with nothing replacing it. These checks pin
the fix in app.js (no JS runtime in CI beyond `node --check`).
"""
from __future__ import annotations

from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "app" / "web" / "app.js").read_text(encoding="utf-8")


def _fn(name: str) -> str:
    start = JS.index(f"function {name}(")
    end = JS.index("\nfunction ", start + 1)
    return JS[start:end]


def test_prefetch_waits_for_in_flight_request_instead_of_returning() -> None:
    body = _fn("prefetchDeck")
    assert "if (state.prefetching) return;" not in body
    assert "await state.prefetchPromise;" in body
    # When the in-flight request filled only the queue, its first job is promoted.
    assert "state.currentJob = state.jobQueue.shift();" in body
    assert "release();" in body


def test_advance_deck_shows_loading_before_refetching() -> None:
    body = _fn("advanceDeck")
    tail = body[body.rindex("state.currentJob = null;"):]
    assert "state.loadingMatch = true;" in tail and "renderLoker();" in tail
    assert tail.index("renderLoker();") < tail.index("await prefetchDeck(true);")


def test_empty_state_offers_filters_retry_and_reset() -> None:
    body = _fn("renderLoker")
    for needle in ('id="feed-end-card"', "btn_change_filters", 'id="btn-retry-match"', 'id="btn-empty-reset"',
                   "confirmResetFeed()", "feed_error_title"):
        assert needle in body, needle
    for key in ("btn_change_filters:", "feed_error_title:", "feed_error_desc:"):
        assert JS.count(key) == 2, key  # both languages
