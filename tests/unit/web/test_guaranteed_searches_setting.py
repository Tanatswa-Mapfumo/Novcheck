"""ADR-159 (Proposed): who may select guaranteed searches. Offline."""

import pytest

from novelty_harness.web.config import AlphaSettings

BASE = {
    "DEEPSEEK_API_KEY": "recorded-only-key",
    "password": "recorded-only-owner-password",
    "execution_profile": "private-alpha-reference-batch-v1",
}


def test_only_a_marked_reference_run_with_openalex_first_may_select_it() -> None:
    assert AlphaSettings.model_validate(BASE).guaranteed_searches is None
    marked = {**BASE, "live_smoke_run": True, "openalex_first": True}
    for k in (2, 3, 4):
        found = AlphaSettings.model_validate({**marked, "guaranteed_searches": k})
        assert found.guaranteed_searches == k
    for k in (0, 1, 5):
        with pytest.raises(ValueError):
            AlphaSettings.model_validate({**marked, "guaranteed_searches": k})
    for name in ("openalex_first", "live_smoke_run"):
        with pytest.raises(ValueError, match="openalex-first"):
            AlphaSettings.model_validate({**marked, name: False, "guaranteed_searches": 2})
