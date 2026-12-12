"""Suite-wide test setup."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True, scope="session")
def _no_live_apply_link_checks():
    """Keep the suite offline: serve-time apply-link checks report "unknown" (= keep the job).

    Session-scoped so module-scoped fixtures (the multi-phone simulation) are covered too.
    tests/test_card_data_checks.py injects its own checker to cover the real behaviour.
    """
    from app.ingestion import link_check

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(link_check, "check_url", lambda url, timeout=0: "unknown")
        yield
