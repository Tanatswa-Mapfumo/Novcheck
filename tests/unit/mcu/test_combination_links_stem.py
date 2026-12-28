"""ADR-122: combination links compared by member pair, direction and relation stem."""

import pytest

from novelty_harness.mcu.reconciliation import _stem_links_disagree, relation_stem

A, B, C = "mcu_a", "mcu_b", "mcu_c"


def links(*items: tuple[str, str, str]) -> set[frozenset[tuple[str, str, str]]]:
    return {frozenset(items)}


def disagree(left, right) -> bool:
    return _stem_links_disagree(left, right)


@pytest.mark.parametrize(
    ("relation", "stem"),
    [
        ("activates", "activates"),
        ("Triggers", "activates"),
        ("switches to", "switches"),
        ("powers the", "powers"),
        ("drives", "text:drives"),
        ("latches", "text:latches"),
        ("detects", "text:detects"),
        ("works with", "text:works with"),
        ("does not activate", "text:does not activate"),
        ("never powers", "text:never powers"),
        # Re-review: particles, inverse noun phrases and other negations keep the text.
        ("switches on", "text:switches on"),
        ("switches off", "text:switches off"),
        ("receives power from", "text:receives power from"),
        ("fails to trigger", "text:fails to trigger"),
        ("powers down", "text:powers down"),
    ],
)
def test_stems_come_from_a_fixed_vocabulary(relation, stem) -> None:
    assert relation_stem(relation) == stem


def test_same_links_worded_differently_agree() -> None:
    left = links((A, "triggers", B), (B, "switches", C))
    right = links((A, "activates", B), (B, "toggles", C))
    assert not disagree(left, right)


def test_a_reading_with_no_links_never_disagrees() -> None:
    assert not disagree(links(), links((A, "activates", B)))
    assert not disagree(links((A, "activates", B)), links())


@pytest.mark.parametrize(
    ("left", "right"),
    [
        # Opposite direction.
        (links((A, "activates", B)), links((B, "activates", A))),
        # A pair linked in one reading only.
        (links((A, "activates", B), (B, "switches", C)), links((A, "activates", B))),
        # Different known stems.
        (links((A, "powers", B)), links((A, "measures", B))),
        # Review 1: a whole structure reversed, and a reversal hidden by another link.
        (
            links((A, "controls", B), (B, "feeds", A)),
            links((B, "controls", A), (A, "feeds", B)),
        ),
        (links((A, "controls", B)), links((B, "controls", A), (A, "is near", B))),
        # Review 2: an extra link on a pair already linked.
        (links((A, "activates", B)), links((A, "activates", B), (B, "stops", A))),
        # Review 3: negation.
        (links((A, "powers", B)), links((A, "does not power", B))),
        # Unknown verbs only agree word for word.
        (links((A, "inhibits", B)), links((A, "enables", B))),
        (links((A, "controls", A)), links((A, "related to", A))),
        (links((A, "switches on", B)), links((A, "switches off", B))),
        (links((A, "receives power from", B)), links((A, "powers", B))),
        (links((A, "fails to trigger", B)), links((A, "triggers", B))),
    ],
)
def test_different_structures_disagree(left, right) -> None:
    assert disagree(left, right)


def test_two_combinations_of_one_member_set_are_not_merged() -> None:
    # Review 4: compared as separate combinations, as exact-v1 does.
    left = {frozenset({(A, "activates", B)}), frozenset({(B, "stops", A)})}
    right = links((A, "activates", B), (B, "stops", A))
    assert disagree(left, right)
    assert not disagree(left, {frozenset({(A, "triggers", B)}), frozenset({(B, "halts", A)})})


def test_unknown_rule_is_refused() -> None:
    from novelty_harness.mcu.reconciliation import derive_reconciliation_result

    with pytest.raises(ValueError, match="combination links rule"):
        derive_reconciliation_result(None, None, None, None, combination_links="loose")  # type: ignore[arg-type]
