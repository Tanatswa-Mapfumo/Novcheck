"""ADR-150 (Proposed): the kit's --search-follow-up-requests. Offline."""

import pytest

from scripts import live_smoke
from tests.unit.web.test_live_smoke_kit import approval, namespace

KEY = "NOVCHECK_ALPHA_SEARCH_FOLLOW_UP_REQUESTS"


def test_off_by_default_nothing_changes() -> None:
    assert KEY not in live_smoke.overrides(33, 5400, max_targets=8)
    assert live_smoke.validate_approval(approval(), cap=33, deadline=5400, prior_calls=136) == []


def test_the_number_reaches_the_run_settings() -> None:
    values = live_smoke.overrides(
        33, 5400, max_targets=8, copy_with_text=True, search_follow_up_requests=16
    )
    assert values[KEY] == "16"


@pytest.mark.parametrize("value", [0, 17, True])
def test_the_number_is_bounded(value) -> None:
    with pytest.raises(ValueError, match="within 1..16"):
        live_smoke.overrides(
            33, 5400, max_targets=8, copy_with_text=True, search_follow_up_requests=value
        )


def test_it_needs_copy_with_text() -> None:
    with pytest.raises(ValueError, match="copy-with-text"):
        live_smoke.overrides(33, 5400, max_targets=8, search_follow_up_requests=16)


def test_it_needs_the_finish_check() -> None:
    with pytest.raises(ValueError, match="finish check"):
        live_smoke.overrides(33, 5400, search_follow_up_requests=16)


def test_the_record_names_the_same_number_or_none() -> None:
    run = {"cap": 33, "deadline": 5400, "prior_calls": 136}
    check = live_smoke.validate_approval
    named = approval(search_follow_up_requests=16)
    assert check(named, **run, search_follow_up_requests=16) == []
    assert check(named, **run)
    assert check(approval(), **run, search_follow_up_requests=16)
    assert check(approval(search_follow_up_requests=16.0), **run, search_follow_up_requests=16)


@pytest.mark.parametrize(
    ("changes", "refused"),
    [
        ({}, None),
        ({"search_follow_up_requests": 16, "copy_with_text": True}, None),
        ({"search_follow_up_requests": 16}, "--copy-with-text"),
        ({"search_follow_up_requests": 17}, "within 1..16"),
        ({"search_follow_up_requests": 4, "max_targets": None}, "finish check"),
        ({"search_follow_up_requests": 4, "stop_after_decomposition": True}, "full run"),
    ],
)
def test_a_bad_request_is_refused_first(tmp_path, changes, refused) -> None:
    args = namespace(tmp_path, **{"max_targets": 8, "stop_after_decomposition": False} | changes)
    answer = live_smoke.resolve_search_follow_up(args)
    assert answer is None if refused is None else refused in (answer or "")
