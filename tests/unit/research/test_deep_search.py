"""ADR-158 (Proposed): the order of a pool and the choice of few. Offline."""

from dataclasses import dataclass

import pytest

from novelty_harness.research.deep_search import DeepSearch, keep, orders_of, words_of


@dataclass(frozen=True)
class Work:
    id: str
    words: frozenset[str] = frozenset()
    has_text: bool = True


def ids(works) -> list[str]:
    return [w.id for w in works]


def test_places_and_rare_words_both_lift_a_work() -> None:
    plain = [Work(f"w{n}", words_of("relay")) for n in range(1, 30)]
    rare = Work("rare", words_of("relay opening gates"))
    orders = orders_of("A relay opens a gate", [[*plain, rare]])
    assert ids(orders[1]) == [*ids(plain), "rare"] and ids(orders[2])[0] == "rare"
    assert ids(orders[1]).index("rare") == 29 and ids(orders[0]).index("rare") < 15
    twice = orders_of("x", [[Work("a"), Work("b")], [Work("c"), Work("b")]])
    assert ids(twice[1])[0] == "b"


def test_a_work_without_text_comes_last_and_ties_go_by_id() -> None:
    lists = [[Work("t", has_text=False), Work("b")], [Work("a")]]
    assert ids(orders_of("words", lists)[0]) == ["a", "b", "t"]
    assert orders_of("words", []) == ([], [], [])


def test_each_part_in_turn_until_the_limit() -> None:
    a, b, c, d = (Work(x) for x in "abcd")
    assert ids(keep([[a, b, d], [a, c]], 3)) == ["a", "c", "b"]
    assert ids(keep([[a], []], 9)) == ["a"] and keep([[a]], 0) == []


@pytest.mark.parametrize("size", [0, 101, 2.5, True, "9"])
def test_the_number_of_results_has_bounds(size) -> None:
    with pytest.raises(ValueError):
        DeepSearch(results_per_request=size)
