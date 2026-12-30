"""ADR-152 (Proposed): the kit's --patent-search-requests. Offline."""

import pytest

from scripts import live_smoke
from tests.unit.web.test_live_smoke_kit import approval, namespace

KEY = "NOVCHECK_ALPHA_PATENT_SEARCH_REQUESTS"


def test_off_by_default_nothing_changes() -> None:
    assert KEY not in live_smoke.overrides(33, 5400, max_targets=8)
    assert live_smoke.validate_approval(approval(), cap=33, deadline=5400, prior_calls=136) == []


def test_the_number_reaches_the_run_settings_within_its_bounds() -> None:
    values = live_smoke.overrides(33, 5400, max_targets=8, patent_search_requests=16)
    assert values[KEY] == "16"
    for wrong in (0, 17, True):
        with pytest.raises(ValueError, match="within 1..16"):
            live_smoke.overrides(33, 5400, max_targets=8, patent_search_requests=wrong)
    with pytest.raises(ValueError, match="finish check"):
        live_smoke.overrides(33, 5400, patent_search_requests=16)


def test_the_record_names_the_same_number_or_none() -> None:
    run = {"cap": 33, "deadline": 5400, "prior_calls": 136}
    check = live_smoke.validate_approval
    named = approval(patent_search_requests=16)
    assert check(named, **run, patent_search_requests=16) == []
    assert check(named, **run)
    assert check(approval(), **run, patent_search_requests=16)
    assert check(approval(patent_search_requests=16.0), **run, patent_search_requests=16)


@pytest.mark.parametrize(
    ("changes", "key_file", "refused"),
    [
        ({}, False, None),
        ({"patent_search_requests": 16}, True, None),
        ({"patent_search_requests": 16}, False, "epo-ops.env"),
        ({"patent_search_requests": 17}, True, "within 1..16"),
        ({"patent_search_requests": 4, "max_targets": None}, True, "finish check"),
        ({"patent_search_requests": 4, "stop_after_decomposition": True}, True, "full run"),
        (
            {"patent_search_requests": 4, "source_guard": "source-guard-v1"},
            True,
            "lookup was not done",
        ),
        (
            {
                "patent_search_requests": 4,
                "source_guard": "source-guard-v1",
                "excluded_source_ids": ("family:12", "patent-lookup:done"),
            },
            True,
            None,
        ),
    ],
)
def test_a_bad_request_is_refused_first(tmp_path, changes, key_file, refused) -> None:
    base = {"max_targets": 8, "stop_after_decomposition": False, "excluded_source_ids": ()}
    args = namespace(tmp_path, **base | changes)
    if key_file:
        file = args.config.parent / "epo-ops.env"
        file.write_text("EPO_OPS_KEY=made-up\nEPO_OPS_SECRET=made-up-too\n")
        file.chmod(0o600)
    answer = live_smoke.resolve_patent_search(args)
    assert answer is None if refused is None else refused in (answer or "")


@pytest.mark.parametrize(
    ("targets", "sources", "round_", "extra", "room"),
    [
        (8, None, None, "16 extra model calls (8 parts", 16 + 36),  # 6 combinations, 3 papers
        (8, 1, 16, "16 extra model calls (8 parts", 16 + 12 + 4),
        (32, 1, None, "16 extra model calls (8 parts", 16 + 60),
        (3, 3, 16, "6 extra model calls (3 parts", 16),  # as in the recorded run
    ],
)
def test_the_preflight_states_the_most_the_flag_can_add(
    tmp_path, targets, sources, round_, extra, room
) -> None:
    args = namespace(
        tmp_path,
        max_targets=targets,
        phase6_max_sources_per_mcu=sources,
        search_follow_up_requests=round_,
        patent_search_requests=9,
    )
    text = live_smoke.patent_worst_case(args)
    assert "at most 9 free patent requests" in text and extra in text
    assert f"up to {room} calls above" in text
