"""ADR-113: the kit names the finish check's settings, carries them through the overlay
and checks them against the owner's approval record. No job, no network, no call."""

import pytest

from novelty_harness.web.config import read_private_settings
from scripts import live_smoke
from tests.unit.web.test_live_smoke_kit import BASE_TEXT, approval, private


def test_the_kit_runs_with_the_check_by_default() -> None:
    args = live_smoke.parse(["--dry-run"])
    assert (args.max_targets, args.stop_after_decomposition) == (8, False)


def test_the_overlay_carries_the_finish_check(tmp_path) -> None:
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    overlay = tmp_path / "overlay.env"
    values = live_smoke.overrides(
        33,
        5400,
        max_targets=8,
        assumed_input_tokens_per_call=270_000,
        stop_after_decomposition=True,
        probe_full_run_cap=75,
    )
    live_smoke.write_smoke_overlay(base, overlay, values)
    settings = read_private_settings(overlay)
    assert (
        settings.max_targets,
        settings.assumed_input_tokens_per_call,
        settings.stop_after_decomposition,
        settings.probe_full_run_calls,
    ) == (8, 270_000, True, 75)
    plain = tmp_path / "plain.env"
    live_smoke.write_smoke_overlay(base, plain, live_smoke.overrides(33, 5400))
    assert "MAX_TARGETS" not in plain.read_text()
    with pytest.raises(ValueError, match="maximum of targets"):
        live_smoke.overrides(33, 5400, stop_after_decomposition=True)
    with pytest.raises(ValueError, match="maximum targets"):
        live_smoke.overrides(33, 5400, max_targets=0)
    with pytest.raises(ValueError, match="go together"):  # a probe needs its full-run cap
        live_smoke.overrides(15, 5400, max_targets=8, stop_after_decomposition=True)
    with pytest.raises(ValueError, match="go together"):
        live_smoke.overrides(15, 5400, max_targets=8, probe_full_run_cap=75)
    with pytest.raises(ValueError, match="call cap"):
        live_smoke.overrides(
            15, 5400, max_targets=8, stop_after_decomposition=True, probe_full_run_cap=500
        )
    # ADR-109: the probe's full-run cap has the same bound as the run's cap.
    live_smoke.overrides(
        15, 5400, max_targets=8, stop_after_decomposition=True, probe_full_run_cap=100
    )
    with pytest.raises(ValueError, match="call cap"):
        live_smoke.overrides(
            15, 5400, max_targets=8, stop_after_decomposition=True, probe_full_run_cap=101
        )


def test_the_record_names_a_maximum_other_than_eight_and_the_probe() -> None:
    check = live_smoke.validate_approval
    run = {"cap": 33, "deadline": 5400, "prior_calls": 136}
    assert check(approval(), **run, max_targets=8) == []  # the default needs no key
    assert check(approval(maximum_targets=8), **run, max_targets=8) == []
    assert check(approval(), **run, max_targets=12)  # 12 must be named
    assert check(approval(maximum_targets=12), **run, max_targets=12) == []
    assert check(approval(maximum_targets=12), **run, max_targets=8)
    assert check(approval(maximum_targets=12.0), **run, max_targets=12)
    assert check(approval(maximum_targets=8), **run)  # named but not set
    probe = approval(stop_after_decomposition=True, probe_full_run_cap=75)
    assert (
        check(probe, **run, max_targets=8, stop_after_decomposition=True, probe_full_run_cap=75)
        == []
    )
    assert check(probe, **run, max_targets=8, stop_after_decomposition=True, probe_full_run_cap=60)
    assert check(probe, **run, max_targets=8)
    assert check(approval(), **run, max_targets=8, stop_after_decomposition=True)


def test_the_typed_worker_failure_accepts_the_probe_and_nothing_else_new() -> None:
    from pydantic import ValidationError

    from novelty_harness.application.execution_budget import (
        AssessmentBudgetInfeasible,
        AssessmentCannotFinish,
    )
    from novelty_harness.web.job_failures import TypedWorkerFailureV1

    def failure(code: str) -> TypedWorkerFailureV1:
        return TypedWorkerFailureV1.model_validate(
            {
                "contract_kind": "private-alpha-typed-worker-failure-v1",
                "schema_version": 1,
                "job_id": "a" * 32,
                "error_code": code,
            }
        )

    assert failure("ASSESSMENT_STOPPED_AFTER_DECOMPOSITION").error_code.endswith("DECOMPOSITION")
    assert failure("ASSESSMENT_BUDGET_INFEASIBLE")
    with pytest.raises(ValidationError):
        failure("ASSESSMENT_CANNOT_FINISH")
    # A refusal is the worker's existing budget failure (web/worker.py catches it first).
    assert issubclass(AssessmentCannotFinish, AssessmentBudgetInfeasible)
