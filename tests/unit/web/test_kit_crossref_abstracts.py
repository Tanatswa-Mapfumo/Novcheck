"""ADR-156 (Proposed): the kit's --crossref-abstracts and its run setting. Offline."""

import pytest

from novelty_harness.web.config import AlphaSettings
from scripts import live_smoke
from tests.unit.web.test_live_smoke_kit import approval

KEY = "NOVCHECK_ALPHA_CROSSREF_ABSTRACTS"
BASE = {
    "DEEPSEEK_API_KEY": "recorded-only-key",
    "password": "recorded-only-owner-password",
    "execution_profile": "private-alpha-reference-batch-v1",
}


def test_off_by_default_and_carried_when_chosen() -> None:
    assert KEY not in live_smoke.overrides(33, 5400)
    assert live_smoke.overrides(33, 5400, crossref_abstracts=True)[KEY] == "true"


def test_the_record_names_it_exactly() -> None:
    run = {"cap": 33, "deadline": 5400, "prior_calls": 136}
    check = live_smoke.validate_approval
    assert check(approval(), **run) == []
    assert check(approval(crossref_abstracts=True), **run, crossref_abstracts=True) == []
    assert check(approval(crossref_abstracts=True), **run)
    assert check(approval(), **run, crossref_abstracts=True)
    assert check(approval(crossref_abstracts=1), **run, crossref_abstracts=True)


def test_only_a_marked_reference_run_may_select_it() -> None:
    assert AlphaSettings.model_validate(BASE).crossref_abstracts is False
    marked = AlphaSettings.model_validate(
        {**BASE, "live_smoke_run": True, "crossref_abstracts": True}
    )
    assert marked.crossref_abstracts is True
    with pytest.raises(ValueError, match="crossref-abstracts"):
        AlphaSettings.model_validate({**BASE, "crossref_abstracts": True})
