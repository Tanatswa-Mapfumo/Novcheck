"""ADR-159 (Proposed): the kit's --guaranteed-searches. Offline."""

import pytest

from scripts import live_smoke
from tests.unit.web.test_live_smoke_kit import approval, by_name, namespace

KEY = "NOVCHECK_ALPHA_GUARANTEED_SEARCHES"


def test_off_by_default_and_carried_when_chosen() -> None:
    assert KEY not in live_smoke.overrides(33, 5400)
    assert KEY not in live_smoke.overrides(33, 5400, openalex_first=True)
    chosen = live_smoke.overrides(33, 5400, openalex_first=True, guaranteed_searches=2)
    assert chosen[KEY] == "2"
    for searches, first in ((2, False), (1, True), (5, True), (True, True)):
        with pytest.raises(ValueError, match="openalex-first"):
            live_smoke.overrides(33, 5400, openalex_first=first, guaranteed_searches=searches)


def test_the_record_names_the_number_exactly() -> None:
    run = {"cap": 33, "deadline": 5400, "prior_calls": 136, "openalex_first": True}
    check = live_smoke.validate_approval
    first = {"openalex_first": True}
    assert check(approval(**first), **run) == []
    named = approval(**first, guaranteed_searches=2)
    assert check(named, **run, guaranteed_searches=2) == []
    assert check(named, **run)
    assert check(named, **run, guaranteed_searches=3)
    assert check(approval(**first), **run, guaranteed_searches=2)
    for other in (True, 2.0, "2", None):
        record = approval(**first, guaranteed_searches=other)
        assert check(record, **run, guaranteed_searches=2)


def test_the_flag_is_a_number() -> None:
    assert live_smoke.parse(["--dry-run"]).guaranteed_searches is None
    chosen = live_smoke.parse(["--dry-run", "--openalex-first", "--guaranteed-searches", "3"])
    assert chosen.guaranteed_searches == 3


def test_the_preflight_names_it_only_when_chosen(tmp_path) -> None:
    def look(**chosen):
        checks, facts = live_smoke.preflight(namespace(tmp_path, **chosen))
        return by_name(checks).get("guaranteed_searches"), facts["effective_overlay"].get(KEY)

    assert look() == (None, None)
    check, value = look(openalex_first=True, guaranteed_searches=2)
    assert check.ok and value == "2"
    for chosen in ({"guaranteed_searches": 2}, {"openalex_first": True, "guaranteed_searches": 9}):
        check, value = look(**chosen)
        assert not check.ok and value is None
