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
    # 34 known + 7 planning re-asks (as run 16 had) + 48 Phase 6 + 2 rebuttals + 36 judges.
    assert check.planning_revisions == 7
    assert check.finish_floor == 34 + 7 + 48 + 2 + 36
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
    assert check.finish_floor == 9 + 2 + 10 + 2 + 8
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
    # ADR-134 step 2: the ranking cap would have cut an open pair.
    assert refusals(open_pairs_across_cut=1) == ("OPEN_PAIR_ACROSS_CUT",)
    assert refusals(open_pairs_across_cut=0) == ()
    assert refusals(sources_per_part=3) == ()  # 9 + 2 + 30 + 2 + 8 = 51 <= 54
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
    assert check.finish_floor == check.known_calls + 1 + 2 * parts + 2 + 2 * 2
    assert check.refusals == ()
