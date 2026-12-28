"""Worker/launcher wiring; native execution is proved separately by integration."""

import json
import os
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from novelty_harness.application.execution_budget import (
    initial_pending_work,
    partition_targets,
    plan_execution_budget,
    require_budget_feasible,
)
from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.web.assessment import WireBudget
from novelty_harness.web.jobs import AlphaSubmission, JobStore
from novelty_harness.web.supervision import OwnedResult
from tests.fixtures.reference_batch import reference_inputs


def fixture_job(tmp_path):
    store = JobStore(tmp_path / "jobs", launcher=lambda directory, descriptor: 1)
    job_id = str(
        store.submit(AlphaSubmission(idea="A magnet attracts iron", consent=True))["job_id"]
    )
    config = tmp_path / "fixture.env"
    config.write_text(
        "DEEPSEEK_API_KEY=non-secret-fixture\n"
        "NOVCHECK_ALPHA_PASSWORD=recorded-fixture-password\n"
        "NOVCHECK_ALPHA_MAX_MODEL_CALLS=1\n"
    )
    config.chmod(0o600)
    return store, job_id, config


@pytest.mark.parametrize("failure", ["budget", "generic"])
def test_worker_writes_only_allowlisted_budget_failure_or_redacted_generic(
    tmp_path, monkeypatch, failure
):
    from novelty_harness.web import assessment, macos_guard, worker

    store, job_id, config = fixture_job(tmp_path)
    directory = store.directory(job_id)

    def ready():
        return 1

    monkeypatch.setattr(
        worker.ctypes, "CDLL", lambda path: SimpleNamespace(novcheck_guard_is_ready=ready)
    )
    monkeypatch.setattr(macos_guard, "verify_native_guard", lambda library: "fixture-verified")
    monkeypatch.setattr(worker.sys, "platform", "darwin")
    monkeypatch.setattr(
        worker.sys, "argv", ["worker", str(directory), str(config), "fixture.dylib"]
    )

    async def reject(request, *, settings, data_dir, progress):
        if failure == "generic":
            raise RuntimeError("secret-bearing exception must not escape")
        idea, decomposition, _ = reference_inputs()
        graph = MCUGraph(
            idea_id=idea.idea_id,
            mcus=(decomposition.candidates[0].mcu,),
            provenance=idea.provenance,
        )
        partition = partition_targets(tuple(m.mcu_id for m in graph.mcus))
        plan = plan_execution_budget(
            graph=graph,
            snapshot=WireBudget(data_dir / "attempts.jsonl", limit=1, category="model").snapshot(),
            partition=partition,
            pending=initial_pending_work(graph, partition),
        )
        assert plan.first_pass_calls == 2 and plan.snapshot.remaining == 1
        require_budget_feasible(plan)
        pytest.fail("the real planner did not reject the infeasible floor")

    monkeypatch.setattr(assessment, "run_live_assessment", reject)
    assert worker.main() == 1
    value = json.loads((directory / "worker-failure.json").read_bytes())
    if failure == "budget":
        assert value == {
            "contract_kind": "private-alpha-typed-worker-failure-v1",
            "schema_version": 1,
            "job_id": job_id,
            "error_code": "ASSESSMENT_BUDGET_INFEASIBLE",
        }
    else:
        assert value == {"error_code": "ASSESSMENT_OPERATION_FAILED"}
    assert not (directory / "worker-result.json").exists()


def test_launcher_relays_the_typed_code_to_failed_job_with_no_downloads(tmp_path, monkeypatch):
    from novelty_harness.web import launch

    store, job_id, config = fixture_job(tmp_path)
    directory = store.directory(job_id)
    descriptor = os.open(tmp_path / "owned.lock", os.O_CREAT | os.O_RDWR, 0o600)
    monkeypatch.setattr(launch.sys, "platform", "darwin")
    monkeypatch.setattr(
        launch.sys,
        "argv",
        ["launch", str(directory), str(descriptor), str(config), "fixture.dylib"],
    )

    def supervised(*args, **kwargs):
        outcome = OwnedResult(1, False, True, None, "ASSESSMENT_OPERATION_FAILED")
        (directory / "supervision.json").write_text(
            json.dumps(
                asdict(outcome)
                | {
                    "ready_handshake": True,
                    "dispatch_authorized": True,
                    "platform": "darwin",
                    "fence_path": str(directory.parent / "execution.blocked"),
                }
            )
        )
        (directory / "worker-failure.json").write_text(
            json.dumps(
                {
                    "contract_kind": "private-alpha-typed-worker-failure-v1",
                    "schema_version": 1,
                    "job_id": job_id,
                    "error_code": "ASSESSMENT_BUDGET_INFEASIBLE",
                }
            )
        )
        return outcome

    monkeypatch.setattr(launch, "run_guarded_module", supervised)
    assert launch.main() == 1
    status = store.get(job_id)
    assert status["state"] == "failed"
    assert status["error_code"] == "ASSESSMENT_BUDGET_INFEASIBLE"
    assert status["formats"] == []


@pytest.mark.parametrize("name", ["worker-failure.json", "worker-result.json"])
@pytest.mark.parametrize("kind", ["regular", "dangling_link"])
def test_launcher_preserves_stale_outputs_and_does_not_dispatch(tmp_path, monkeypatch, name, kind):
    from novelty_harness.web import launch

    store, job_id, config = fixture_job(tmp_path)
    directory = store.directory(job_id)
    previous = directory / name
    if kind == "regular":
        previous.write_bytes(b"preserved previous output")
    else:
        previous.symlink_to(tmp_path / "absent")
    descriptor = os.open(tmp_path / "owned.lock", os.O_CREAT | os.O_RDWR, 0o600)
    monkeypatch.setattr(launch.sys, "platform", "darwin")
    monkeypatch.setattr(
        launch.sys,
        "argv",
        ["launch", str(directory), str(descriptor), str(config), "fixture.dylib"],
    )
    monkeypatch.setattr(
        launch, "run_guarded_module", lambda *args, **kwargs: pytest.fail("stale job dispatched")
    )
    assert launch.main() == 1
    if kind == "regular":
        assert previous.read_bytes() == b"preserved previous output"
    else:
        assert previous.is_symlink() and not previous.exists()
    assert store.get(job_id)["state"] == "failed"
    assert store.get(job_id)["formats"] == []


@pytest.mark.parametrize(
    ("probe", "code"),
    [(False, "ASSESSMENT_BUDGET_INFEASIBLE"), (True, "ASSESSMENT_STOPPED_AFTER_DECOMPOSITION")],
)
def test_worker_writes_the_finish_check_outcome_as_its_typed_failure(
    tmp_path, monkeypatch, probe, code
):
    """ADR-113 (Mac review of 10e789ca, minor 4), in process: a run the finish check
    refuses, and an owner's probe that ends after decomposition, each leave only their
    allowlisted typed failure, built from the real planner and finish check."""
    from novelty_harness.application.execution_budget import (
        AssessmentStoppedAfterDecomposition,
        finish_check,
        require_finishable,
    )
    from novelty_harness.web import assessment, macos_guard, worker

    store, job_id, config = fixture_job(tmp_path)
    directory = store.directory(job_id)
    monkeypatch.setattr(
        worker.ctypes, "CDLL", lambda path: SimpleNamespace(novcheck_guard_is_ready=lambda: 1)
    )
    monkeypatch.setattr(macos_guard, "verify_native_guard", lambda library: "fixture-verified")
    monkeypatch.setattr(worker.sys, "platform", "darwin")
    monkeypatch.setattr(
        worker.sys, "argv", ["worker", str(directory), str(config), "fixture.dylib"]
    )

    async def stop(request, *, settings, data_dir, progress):
        idea, decomposition, _ = reference_inputs()
        graph = MCUGraph(
            idea_id=idea.idea_id,
            mcus=(decomposition.candidates[0].mcu,),
            provenance=idea.provenance,
        )
        partition = partition_targets(tuple(m.mcu_id for m in graph.mcus))
        plan = plan_execution_budget(
            graph=graph,
            snapshot=WireBudget(data_dir / "attempts.jsonl", limit=60, category="model").snapshot(),
            partition=partition,
            pending=initial_pending_work(graph, partition),
        )
        check = finish_check(
            plan,
            parts=1,
            sources_per_part=1,
            documents=12,
            max_targets=8,
            # The refused run: a Phase 7 request above the assumed input per call.
            assumed_input_tokens_per_call=None if probe else 1,
        )
        if probe:
            assert check.refusals == ()
            raise AssessmentStoppedAfterDecomposition(check)
        assert check.refusals == ("PHASE7_REQUEST_ABOVE_ASSUMED_INPUT",)
        require_finishable(plan, check)
        pytest.fail("the finish check did not refuse")

    monkeypatch.setattr(assessment, "run_live_assessment", stop)
    assert worker.main() == 1
    value = json.loads((directory / "worker-failure.json").read_bytes())
    assert value == {
        "contract_kind": "private-alpha-typed-worker-failure-v1",
        "schema_version": 1,
        "job_id": job_id,
        "error_code": code,
    }
    assert not (directory / "worker-result.json").exists()
