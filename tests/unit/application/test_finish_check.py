"""ADR-113: the finish check counted right after decomposition. The two cases are the
numbers of run 16 (refused: 24 parts, 27 targets) and run 15 (passes: 5 parts, 6
targets) as their saved execution-budget plans recorded them; no evidence is read."""

from types import SimpleNamespace
from typing import Any, cast

import pytest

from novelty_harness.application.execution_budget import (
    AssessmentBudgetInfeasible,
    AssessmentCannotFinish,
    expected_phase7_input_tokens,
    finish_check,
    require_finishable,
)


def _plan(targets: int, known: int, remaining: int) -> Any:
    return cast(
        Any,
        SimpleNamespace(
            partition=SimpleNamespace(target_ids=tuple(f"t{i}" for i in range(targets))),
            known_mandatory_calls=known,
            snapshot=SimpleNamespace(remaining=remaining),
        ),
    )


def test_run_16_is_refused_right_after_decomposition() -> None:
    plan = _plan(targets=27, known=34, remaining=66)
    check = finish_check(
        plan,
        parts=24,
        sources_per_part=1,
        documents=36,
        max_targets=8,
        assumed_input_tokens_per_call=270_000,
    )
    # 34 known + 7 planning re-asks (as run 16 had) + 48 Phase 6 + 6 for its 3
    # combinations (ADR-141) + 2 rebuttals + 36 judges.
    assert check.planning_revisions == 7
    assert check.combination_phase6_calls == 6
    assert check.finish_floor == 34 + 7 + 48 + 6 + 2 + 36
    assert check.refusals == (
        "TARGETS_ABOVE_MAXIMUM",
        "FINISH_FLOOR_ABOVE_CALLS_LEFT",
        "PHASE7_REQUEST_ABOVE_ASSUMED_INPUT",
    )
    with pytest.raises(AssessmentCannotFinish) as refused:
        require_finishable(plan, check)
    assert isinstance(refused.value, AssessmentBudgetInfeasible)  # the same typed failure
    assert refused.value.code == "ASSESSMENT_BUDGET_INFEASIBLE"
    assert refused.value.check.as_json()["contract_kind"] == "finish-check-v1"


def test_run_15_passes() -> None:
    plan = _plan(targets=6, known=9, remaining=54)
    check = finish_check(
        plan,
        parts=5,
        sources_per_part=1,
        documents=12,
        max_targets=8,
        assumed_input_tokens_per_call=160_000,
    )
    # ADR-141: + 2 for its combination (run 15 made 6 map_evidence and 6 verify_support).
    assert check.finish_floor == 9 + 2 + 10 + 2 + 2 + 8
    assert check.refusals == ()
    require_finishable(plan, check)


def test_the_expected_request_size_matches_run_15s_first_phase7_request() -> None:
    # Run 15: 6 targets, 1 source, 12 documents; its first request was 89,563 tokens.
    assert abs(expected_phase7_input_tokens(6, 1, 12) - 89_563) < 500


def test_each_refusal_stands_alone() -> None:
    def refusals(**overrides: Any) -> tuple[str, ...]:
        values: dict[str, Any] = {
            "parts": 5,
            "sources_per_part": 1,
            "documents": 12,
            "max_targets": 8,
            "assumed_input_tokens_per_call": 160_000,
        }
        values.update(overrides)
        return finish_check(_plan(6, 9, 54), **values).refusals

    assert refusals(max_targets=5) == ("TARGETS_ABOVE_MAXIMUM",)
    # ADR-141: 9 + 2 + 30 + 6 (its combination at 3 sources) + 2 + 8 = 57 > 54; the same
    # run at 3 sources passed before the combination was counted.
    assert refusals(sources_per_part=3) == ("FINISH_FLOOR_ABOVE_CALLS_LEFT",)
    assert finish_check(
        _plan(6, 9, 50),
        parts=5,
        sources_per_part=3,
        documents=12,
        max_targets=8,
        assumed_input_tokens_per_call=None,
    ).refusals == ("FINISH_FLOOR_ABOVE_CALLS_LEFT",)
    assert refusals(assumed_input_tokens_per_call=80_000) == ("PHASE7_REQUEST_ABOVE_ASSUMED_INPUT",)
    assert refusals(assumed_input_tokens_per_call=None) == ()


def test_nonsense_counts_are_refused() -> None:
    with pytest.raises(ValueError):
        finish_check(
            _plan(1, 1, 1),
            parts=0,
            sources_per_part=1,
            documents=12,
            max_targets=8,
            assumed_input_tokens_per_call=None,
        )


def test_planning_re_asks_are_counted_at_run_16s_rate() -> None:
    """Mac review of 10e789ca, minor 1: run 16 had 7 planning re-asks for 24 parts."""

    def revisions(parts: int) -> int:
        return finish_check(
            _plan(6, 9, 54),
            parts=parts,
            sources_per_part=1,
            documents=12,
            max_targets=8,
            assumed_input_tokens_per_call=None,
        ).planning_revisions

    assert [revisions(n) for n in (1, 4, 5, 8, 12, 24, 25)] == [1, 2, 2, 3, 4, 7, 8]


def test_the_known_calls_come_from_a_real_plan(tmp_path) -> None:
    """Mac review of 10e789ca, minor 3: the known calls are the real planner's count, as
    the live path builds it (two first passes per group plus the known Phase 3 tail:
    family, one planner per part, critic), not a number fed in by hand."""
    from novelty_harness.application.execution_budget import (
        graph_target_ids,
        initial_pending_work,
        partition_targets,
        plan_execution_budget,
    )
    from novelty_harness.domain.mcu import MCUGraph
    from novelty_harness.web.assessment import WireBudget, phase3_known_tail
    from tests.fixtures.reference_batch import reference_inputs

    idea, decomposition, _ = reference_inputs()
    graph = MCUGraph(
        idea_id=idea.idea_id,
        mcus=tuple(c.mcu for c in decomposition.candidates),
        combinations=tuple(c.combination for c in decomposition.combinations),
        provenance=idea.provenance,
    )
    parts = len(graph.mcus)
    partition = partition_targets(graph_target_ids(graph))
    plan = plan_execution_budget(
        graph=graph,
        snapshot=WireBudget(tmp_path / "attempts.jsonl", limit=54, category="model").snapshot(),
        partition=partition,
        pending=initial_pending_work(
            graph, partition, known_tail=phase3_known_tail(parts, per_mcu_planning=True)
        ),
    )
    check = finish_check(
        plan,
        parts=parts,
        sources_per_part=1,
        documents=12,
        max_targets=8,
        assumed_input_tokens_per_call=160_000,
    )
    assert (parts, check.targets) == (2, 3)  # two parts and their combination
    assert check.known_calls == plan.known_mandatory_calls == 2 + 1 + parts + 1
    assert check.remaining_calls == 54
    assert check.combination_phase6_calls == 2  # ADR-141: their combination
    assert check.finish_floor == check.known_calls + 1 + 2 * parts + 2 + 2 + 2 * 2
    assert check.refusals == ()


# ADR-141: Phase 6 for every combination too.
def _run_18(**values: Any) -> Any:
    # Run 18's finish-check-v1.json: 10 parts, 13 targets, 16 known, 67 calls left, the
    # scoped rule; it was refused for its targets with a floor of 67 against 67 left.
    plan = _plan(targets=13, known=16, remaining=67)
    common: dict[str, Any] = {
        "parts": 10,
        "sources_per_part": 1,
        "documents": 36,
        "max_targets": 8,
        "assumed_input_tokens_per_call": 270_000,
        "every_target_judged": True,
    }
    return finish_check(plan, **{**common, **values})


def test_run_18_counts_its_three_combinations_and_is_refused_for_calls_too() -> None:
    check = _run_18()
    assert (check.phase6_calls, check.combination_phase6_calls) == (20, 6)
    assert check.finish_floor == 67 + 6 == 73
    assert check.refusals == ("TARGETS_ABOVE_MAXIMUM", "FINISH_FLOOR_ABOVE_CALLS_LEFT")
    assert check.as_json()["combination_phase6_calls"] == 6


def test_no_combinations_no_change_and_never_a_negative_count() -> None:
    plan = _plan(targets=5, known=9, remaining=54)
    values: dict[str, Any] = {
        "sources_per_part": 3,
        "documents": 12,
        "max_targets": 8,
        "assumed_input_tokens_per_call": None,
    }
    check = finish_check(plan, parts=5, **values)
    assert check.combination_phase6_calls == 0
    assert check.finish_floor == 9 + 2 + 30 + 2 + 8
    # More parts than targets (a caller's mismatch, or a refusal for too many targets
    # read on a reduced partition): no negative or stray number.
    check = finish_check(_plan(targets=3, known=9, remaining=54), parts=5, **values)
    assert check.combination_phase6_calls == 0
    too_many = finish_check(_plan(targets=12, known=9, remaining=999), parts=12, **values)
    assert too_many.refusals == ("TARGETS_ABOVE_MAXIMUM",)
    assert too_many.combination_phase6_calls == 0


def test_the_count_agrees_with_the_patent_refs_phase6_estimate() -> None:
    # claude/v12-search-patents d95d3e27 counts Phase 6 still to come as
    # phase6_calls * (parts + combinations) // parts; both must agree when both are in.
    for parts, combinations, sources in ((10, 3, 1), (5, 1, 3), (4, 0, 2), (24, 3, 1)):
        check = finish_check(
            _plan(targets=parts + combinations, known=9, remaining=999),
            parts=parts,
            sources_per_part=sources,
            documents=12,
            max_targets=99,
            assumed_input_tokens_per_call=None,
        )
        theirs = check.phase6_calls * (parts + combinations) // parts
        assert check.phase6_calls + check.combination_phase6_calls == theirs
