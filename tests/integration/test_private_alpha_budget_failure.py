"""Actual typed planner failure crosses the native worker/launcher/JobStore boundary."""

import json
import sys
import time

import pytest

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort._entry_helper import native_bridge
from scripts.recovery.test_cohort.births import admitted_run

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Darwin native boundary")


def test_darwin_budget_failure_reaches_failed_job_without_downloads(tmp_path, tmp_path_factory):
    from novelty_harness.web.jobs import AlphaSubmission, JobStore
    from novelty_harness.web.launch import create_launcher
    from tests.fixtures.test_cohort.roles import guard_library

    native = native_bridge()
    context = native.context()
    run = admitted_run(context)
    assert context["role"] == 2
    guard = guard_library(tmp_path_factory, "typed-budget-worker")
    config = tmp_path / "budget.env"
    config.write_text(
        "DEEPSEEK_API_KEY=non-secret-never-dispatched\n"
        "NOVCHECK_ALPHA_PASSWORD=recorded-budget-fixture-password\n"
        "NOVCHECK_ALPHA_MAX_MODEL_CALLS=1\n"
        "NOVCHECK_ALPHA_DEADLINE_SECONDS=60\n"
    )
    config.chmod(0o600)
    original_launcher = create_launcher(config=config, library=guard, cwd=run.source_root)

    def launch_exact_job(directory, descriptor):
        bootstrap.write_record_new(
            run.evidence_root / "budget-failure-authority.json",
            {
                "contract_kind": "novcheck-budget-failure-after-native-ack-v1",
                "schema_version": 1,
                "run_id": run.run_id,
                "source_sha256": run.source_sha256,
                "job_id": directory.name,
                "config": str(config),
                "config_sha256": bootstrap.digest_file(config),
                "deadline_seconds": 60,
                "max_model_calls": 1,
            },
        )
        return original_launcher(directory, descriptor)

    store = JobStore(tmp_path / "jobs", launcher=launch_exact_job)
    job_id = str(
        store.submit(AlphaSubmission(idea="Offline budget failure proof", consent=True))["job_id"]
    )
    while native.now_ns() < run.owner_deadline_ns:
        status = store.get(job_id)
        if status["state"] in {"failed", "interrupted", "succeeded"}:
            break
        time.sleep(0.01)
    else:
        pytest.fail("typed budget failure did not reach a terminal job state")
    directory = store.directory(job_id)
    inner = json.loads((directory / "supervision.json").read_bytes())
    boundary = json.loads((directory / "budget-boundary.json").read_bytes())
    plan = json.loads((directory / "native-budget-plan.json").read_bytes())
    failure = json.loads((directory / "worker-failure.json").read_bytes())
    assert status["state"] == "failed"
    assert status["error_code"] == "ASSESSMENT_BUDGET_INFEASIBLE"
    assert status["formats"] == []
    assert failure["job_id"] == job_id
    assert set(failure) == {"contract_kind", "schema_version", "job_id", "error_code"}
    assert inner["exit_code"] == 1 and inner["cleanup_complete"] is True
    assert inner["timed_out"] is False and inner["ready_handshake"] is True
    assert inner["dispatch_authorized"] is True and inner["timeout_seconds"] == 60
    assert boundary["state"] == "ACTUAL_POST_NATIVE_ACK_TYPED_BUDGET_PLANNER"
    assert boundary["native_guard_ready"] is True and boundary["provider_dispatches"] == 0
    assert boundary["source_sha256"] == run.source_sha256
    assert plan["disposition"] == "KNOWN_INFEASIBLE"
    assert plan["first_pass_calls"] == 2 and plan["snapshot"]["remaining"] == 1
    assert not (directory / "worker-result.json").exists()
    assert not (directory / "model-attempts.jsonl").exists()
    assert not (directory.parent / "execution.blocked").exists()
    while native.now_ns() < run.owner_deadline_ns:
        events = [
            json.loads(line)
            for line in (run.evidence_root / "native-events.jsonl").read_text().splitlines()
        ]
        launches = [
            json.loads((p.parent / "born.json").read_bytes())["pid"]
            for p in (run.evidence_root / "births").glob("*/intent.json")
            if json.loads(p.read_bytes())["registered_command"]["slots"].get("command_kind")
            == "budget-launch-supervisor"
        ]
        if len(launches) == 1 and any(
            e.get("event") == "ACTUAL_WAIT" and e.get("observed") == launches[0] for e in events
        ):
            break
        time.sleep(0.005)
    else:
        pytest.fail("the original launcher did not observe its supervisor's consuming wait")
