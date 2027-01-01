"""ADR-137 (Proposed): the kit's --source-guard and --exclude-sources. Offline."""

from scripts import live_smoke
from tests.unit.web.test_live_smoke_kit import approval, namespace


def test_off_by_default_nothing_changes(tmp_path) -> None:
    args = namespace(tmp_path, source_guard=None, exclude_sources=None)
    assert live_smoke.resolve_source_guard(args) is None
    assert args.excluded_source_ids == ()
    values = live_smoke.overrides(33, 5400)
    assert "NOVCHECK_ALPHA_SOURCE_GUARD" not in values
    assert live_smoke.validate_approval(approval(), cap=33, deadline=5400, prior_calls=136) == []


def test_the_guard_needs_a_dated_idea_file(tmp_path) -> None:
    args = namespace(tmp_path, source_guard="source-guard-v1", exclude_sources=None)
    assert "idea-file" in (live_smoke.resolve_source_guard(args) or "")
    loose = namespace(tmp_path, source_guard=None, exclude_sources=tmp_path / "x.txt")
    assert "needs --source-guard" in (live_smoke.resolve_source_guard(loose) or "")


def test_exclusions_are_read_normalized_and_carried(tmp_path) -> None:
    listing = tmp_path / "exclude.txt"
    listing.write_text("https://doi.org/10.5/GOLD\nW9\n")
    args = namespace(
        tmp_path,
        source_guard="source-guard-v1",
        exclude_sources=listing,
        idea_file=tmp_path / "idea.txt",
        as_of="2024-01-01",
    )
    assert live_smoke.resolve_source_guard(args) is None
    assert args.excluded_source_ids == ("10.5/gold", "w9")
    values = live_smoke.overrides(
        33, 5400, source_guard="source-guard-v1", excluded_sources=args.excluded_source_ids
    )
    assert values["NOVCHECK_ALPHA_SOURCE_GUARD"] == "source-guard-v1"
    assert values["NOVCHECK_ALPHA_EXCLUDED_SOURCES"] == "10.5/gold,w9"


def test_the_record_names_guard_and_exclusions_exactly() -> None:
    check = live_smoke.validate_approval
    run = {"source_guard": "source-guard-v1", "excluded_sources": ("10.5/gold", "w9")}
    named = approval(source_guard="source-guard-v1", excluded_sources=["10.5/gold", "w9"])
    assert check(named, cap=33, deadline=5400, prior_calls=136, **run) == []
    assert check(approval(), cap=33, deadline=5400, prior_calls=136, **run)
    assert check(named, cap=33, deadline=5400, prior_calls=136)
    fewer = approval(source_guard="source-guard-v1", excluded_sources=["w9"])
    assert check(fewer, cap=33, deadline=5400, prior_calls=136, **run)
