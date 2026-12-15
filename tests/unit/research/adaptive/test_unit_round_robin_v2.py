"""ADR-068: unit-round-robin-v2 adds a page floor k to the fair document share."""

import pytest

from novelty_harness.research.adaptive.scheduling import (
    PAGE_RULE,
    UNIT_ROUND_ROBIN_V1,
    UNIT_ROUND_ROBIN_V2,
    fair_page_size,
    page_rule_text,
    schedule_limitation,
    validate_page_floor,
)


@pytest.mark.parametrize(
    ("documents", "actions"), [(12, 112), (12, 4), (1, 5), (36, 1), (0, 3), (None, 4), (7, 0)]
)
def test_floor_one_is_exactly_the_v1_rule(documents, actions):
    v1 = (
        documents
        if documents is None or actions <= 0
        else 0
        if documents == 0
        else max(1, documents // actions)
    )
    assert fair_page_size(documents, actions) == v1
    assert fair_page_size(documents, actions, floor=1) == v1


@pytest.mark.parametrize(
    ("documents", "actions", "page"),
    [
        (36, 112, 3),  # run 11's plan at 36 documents: three per request
        (36, 4, 9),  # fair share above the floor wins
        (2, 50, 2),  # never more than what remains
        (0, 50, 0),
        (36, 0, 36),  # outside initial screening: the plain remainder
    ],
)
def test_v2_page_is_min_of_remainder_and_floor_or_share(documents, actions, page):
    assert fair_page_size(documents, actions, floor=3) == page


def test_at_36_documents_and_floor_3_twelve_full_requests_fit_24_calls():
    remaining, actions, pages = 36, 112, []
    while remaining:
        size = fair_page_size(remaining, actions, floor=3)
        assert size is not None
        pages.append(size)
        remaining -= size
        actions -= 1
    assert pages == [3] * 12
    assert len(pages) <= 24


def test_floor_below_one_is_refused():
    with pytest.raises(ValueError):
        fair_page_size(12, 4, floor=0)


def test_rule_text_v1_is_unchanged_and_v2_names_its_floor():
    assert page_rule_text(UNIT_ROUND_ROBIN_V1) == PAGE_RULE
    assert page_rule_text(UNIT_ROUND_ROBIN_V2, 3) == (
        "page = min(remaining_documents, max(3, remaining_documents // remaining_initial_actions))"
    )
    assert schedule_limitation(UNIT_ROUND_ROBIN_V1).endswith(PAGE_RULE)
    assert "max(3," in schedule_limitation(UNIT_ROUND_ROBIN_V2, 3)


@pytest.mark.parametrize(
    ("scheduling", "floor"),
    [
        (UNIT_ROUND_ROBIN_V1, 3),
        (UNIT_ROUND_ROBIN_V2, None),
        (UNIT_ROUND_ROBIN_V2, 1),
        (UNIT_ROUND_ROBIN_V2, 4),
        (UNIT_ROUND_ROBIN_V2, True),
        ("unit-round-robin-v9", 3),
    ],
)
def test_floor_must_match_the_schedule(scheduling, floor):
    with pytest.raises(ValueError):
        validate_page_floor(scheduling, floor)


@pytest.mark.parametrize(
    ("scheduling", "floor"),
    [(UNIT_ROUND_ROBIN_V1, None), (UNIT_ROUND_ROBIN_V2, 2), (UNIT_ROUND_ROBIN_V2, 3)],
)
def test_valid_schedule_floors(scheduling, floor):
    validate_page_floor(scheduling, floor)
