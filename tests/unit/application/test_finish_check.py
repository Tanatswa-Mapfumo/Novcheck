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
    # 34 known + 6 planning re-asks + 48 Phase 6 + 2 rebuttals + 36 judge calls.
    assert check.finish_floor == 34 + 6 + 48 + 2 + 36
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
