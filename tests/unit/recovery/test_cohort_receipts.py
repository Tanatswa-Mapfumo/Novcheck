"""Receipt predicates cannot turn incomplete native evidence into a pass."""

import importlib
from pathlib import Path

import pytest


def controller():
    try:
        return importlib.import_module("scripts.recovery.test_cohort.controller")
    except ModuleNotFoundError as exc:
        pytest.fail(f"approved cohort receipt interface is missing: {exc.name}")


def complete_observation():
    return {
        "expected_nodes": ["tests/fixed.py::test_one"],
        "phases": [
            {
                "nodeid": "tests/fixed.py::test_one",
                "when": phase,
                "outcome": "passed",
                "duration": 0.1,
            }
            for phase in ("setup", "call", "teardown")
        ],
        "subtests": [],
        "session_exit": 0,
        "root_pid": 407,
        "root_wait": [407, 0],
        "timed_out": False,
        "natural_eof_ns": 99,
        "forced_cleanup_ns": None,
        "observer_zero_writers": True,
        "pending_births": [],
        "surviving_births": [],
        "uncovered_births": [],
        "source_before": "11" * 32,
        "source_after": "11" * 32,
        "environment_before": "22" * 32,
        "environment_after": "22" * 32,
        "expected_seed": "1",
        "actual_seed": "1",
    }


@pytest.mark.parametrize("fault", ["zero_phases", "missing_session", "missing_wait"])
def test_zero_phases_or_missing_session_exit_cannot_pass(fault):
    module = controller()
    observation = complete_observation()
    assert module.assess_observation(observation)["state"] == "PASSED"
    if fault == "zero_phases":
        observation["phases"] = []
    elif fault == "missing_session":
        observation["session_exit"] = None
    else:
        observation["root_wait"] = None
    assert module.assess_observation(observation)["state"] == "INCOMPLETE"


@pytest.mark.parametrize("fault", ["forced", "writer", "pending", "survivor", "uncovered"])
def test_forced_drain_after_root_exit_cannot_make_owner_pass(fault):
    module = controller()
    observation = complete_observation()
    if fault == "forced":
        observation["forced_cleanup_ns"] = 50
    elif fault == "writer":
        observation["observer_zero_writers"] = False
    else:
        field = {
            "pending": "pending_births",
            "survivor": "surviving_births",
            "uncovered": "uncovered_births",
        }[fault]
        observation[field] = ["birth-unknown"]
    assert module.assess_observation(observation)["state"] == "INCOMPLETE"


def test_orphan_absent_receipt_is_distinct_from_competing_reaper_false_cleanup(tmp_path):
    module = controller()
    orphan_node = (
        "tests/unit/web/test_macos_supervision.py::"
        "test_hard_supervisor_death_releases_actual_worker_lock_despite_held_gil"
    )
    receipt = tmp_path / "supervision.json"
    fence = tmp_path / "execution.blocked"
    fence.write_text("retained original fence")
    facts = {
        "classification": "INTENTIONAL_ORPHAN",
        "nodeid": orphan_node,
        "terminal_receipt": str(receipt),
        "fence": str(fence),
        "individual_exit_status": None,
        "individual_reaper": None,
    }
    assert module.verify_negative_case(facts)["terminal_receipt"] == "ABSENT"
    receipt.write_text('{"exit_code":null,"cleanup_complete":false}')
    with pytest.raises(ValueError, match="absent"):
        module.verify_negative_case(facts)
    facts["classification"] = "COMPETING_REAPER"
    facts["nodeid"] = (
        "tests/unit/web/test_macos_supervision.py::test_lost_reaping_ownership_preserves_fence_and_never_signals_pid"
    )
    assert module.verify_negative_case(facts)["terminal_receipt"] == "PRESENT_NEGATIVE"
    facts["nodeid"] = "tests/fixed.py::test_one"
    with pytest.raises(ValueError, match="exact"):
        module.verify_negative_case(facts)


@pytest.mark.parametrize("fault", ["source", "environment", "seed"])
def test_foreign_source_or_seed_is_not_replayed_as_current(fault):
    observation = complete_observation()
    field = {"source": "source_after", "environment": "environment_after", "seed": "actual_seed"}[
        fault
    ]
    observation[field] = "foreign"
    assert controller().assess_observation(observation)["state"] == "INCOMPLETE"


def test_any_demanding_entry_refuses_uncertain_global_fence(tmp_path):
    module = controller()
    (tmp_path / ".git").mkdir()
    fence = tmp_path / ".git/novcheck-macos-execution.blocked"
    fence.write_bytes(b'{"state":"UNKNOWN","run_id":"original"}')
    before = fence.stat(), fence.read_bytes()
    for operation in ("collect", "run", "ordinary-admission-refusal", "linux", "provision"):
        with pytest.raises(ValueError, match="fence"):
            module.assert_clear_admission(tmp_path, operation=operation)
        assert fence.read_bytes() == before[1] and fence.stat().st_ino == before[0].st_ino


@pytest.mark.parametrize(
    "fault", ["same_boot", "wrong_machine", "missing_authority", "wrong_incident"]
)
def test_recovery_refuses_unchanged_boot_wrong_machine_or_missing_authority(fault):
    module = controller()
    incident = {"machine_digest": "11" * 32, "boot_digest": "22" * 32}
    current = {"machine_digest": "11" * 32, "boot_digest": "33" * 32}
    authority = {"action": "ATTENDED_RESTART_AND_RECOVERY", "incident_sha256": "44" * 32}
    if fault == "same_boot":
        current["boot_digest"] = incident["boot_digest"]
    elif fault == "wrong_machine":
        current["machine_digest"] = "55" * 32
    elif fault == "missing_authority":
        authority = None
    else:
        authority["incident_sha256"] = "66" * 32
    with pytest.raises(ValueError):
        module.validate_recovery_authority(
            incident, authority, current=current, incident_sha256="44" * 32
        )


def test_recorded_receipt_requires_artifact_hashes_and_recomputed_accounting(tmp_path):
    module = controller()
    assert callable(getattr(module, "verify_cohort_receipt", None)), (
        "missing exact disk receipt verifier"
    )
    receipt = tmp_path / "receipt.json"
    receipt.write_text(
        '{"contract_kind":"novcheck-cohort-receipt-v1","schema_version":1,"state":"PASSED"}'
    )
    with pytest.raises(ValueError):
        module.verify_cohort_receipt(receipt, root=Path.cwd())


@pytest.mark.parametrize("fault", ["shell", "executable", "owner", "output_escape"])
def test_coordinator_operation_rejects_unregistered_execution_before_birth(tmp_path, fault):
    cli = importlib.import_module("scripts.recovery.test_cohort.cli")
    validator = getattr(cli, "validate_operation", None)
    assert callable(validator), "missing closed coordinator-operation validator"
    from tests.unit.recovery.test_cohort_births import births_module, run_contract

    run = run_contract(births_module(), tmp_path).model_copy(
        update={"owners": ("tests/unit/web/test_macos_guard.py",)}
    )
    command = {
        "contract_kind": "novcheck-coordinator-operation-v1",
        "schema_version": 1,
        "operation": "collect",
        "owner": run.owners[0],
        "output": str(tmp_path / "collection"),
        "inventory": None,
        "receipt": None,
    }
    assert validator(run, command).operation == "collect"
    if fault == "shell":
        command["operation"] = "shell"
    elif fault == "executable":
        command["executable"] = "/bin/sh"
    elif fault == "owner":
        command["owner"] = "tests/arbitrary.py"
    else:
        command["output"] = str(tmp_path.parent / "outside")
    with pytest.raises(ValueError):
        validator(run, command)
    assert not (tmp_path / "births").exists()


def test_missing_native_entry_qualification_refuses_dispatch_before_birth(tmp_path):
    module = (
        importlib.import_module("scripts.recovery.test_cohort.qualification")
        if importlib.util.find_spec("scripts.recovery.test_cohort.qualification")
        else None
    )
    assert module is not None, "missing source-bound native entry qualification gate"
    from tests.unit.recovery.test_cohort_births import births_module, run_contract

    run = run_contract(births_module(), tmp_path)
    with pytest.raises(ValueError, match="qualification"):
        module.require_qualified_entry(run, tmp_path / "absent-qualification.json")
    assert not (tmp_path / "births").exists()


def test_unmatched_runtime_object_cannot_substitute_an_arbitrary_helper(tmp_path):
    bootstrap = importlib.import_module("scripts.recovery.test_cohort.bootstrap")
    checker = getattr(bootstrap, "validate_runtime_input", None)
    assert callable(checker), "missing exact supplied-runtime binding"
    import hashlib

    from tests.unit.recovery.test_cohort_births import births_module, run_contract
    from tests.unit.recovery.test_cohort_environment import module, runtime_values

    runtime = module("models").RuntimeManifestV1.model_validate(runtime_values(tmp_path))
    path = tmp_path / "runtime.json"
    path.write_text(runtime.model_dump_json())
    run = run_contract(births_module(), tmp_path).model_copy(
        update={
            "source_root": runtime.source_root,
            "source_sha256": runtime.source_sha256,
            "environment_sha256": runtime.environment_sha256,
            "runtime_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    )
    assert checker(run, runtime) == runtime
    substituted = runtime.model_copy(
        update={"helper": tmp_path / "arbitrary-helper.py", "helper_sha256": "99" * 32}
    )
    with pytest.raises(ValueError, match="runtime"):
        checker(run, substituted)
    assert not (tmp_path / "births").exists()


def test_qualification_cannot_accept_missing_positive_payload_marker(tmp_path):
    import json
    import struct

    qualification = importlib.import_module("scripts.recovery.test_cohort.qualification")
    from tests.unit.recovery.test_cohort_births import births_module, run_contract

    run = run_contract(births_module(), tmp_path)
    wire = bytearray(148)
    wire[:8] = b"NVCHKCF1"
    wire[84:116] = bytes.fromhex(run.source_sha256)
    wire[116:148] = bytes.fromhex(run.runtime_sha256)
    wire[8:12] = struct.pack(">I", 1)
    (tmp_path / "startup.bin").write_bytes(wire)
    (tmp_path / "outer-intent.json").write_text(
        json.dumps(
            {
                "machine_digest": run.machine_digest,
                "boot_digest": run.boot_digest,
            }
        )
    )
    (tmp_path / "receipt.json").write_text(
        json.dumps(
            {
                "failure": None,
                "outer_cleanup_complete": True,
                "exit_code": 0,
                "actual_pid": 407,
                "raw_wait": [407, 0],
                "payload_marker": True,
                "natural_eof_ns": 99,
            }
        )
    )
    with pytest.raises(ValueError, match="marker"):
        getattr(qualification, "_case")(tmp_path, run, exits=(0,), payload=True)


def test_short_native_timeout_requires_body_term_resistance_not_startup_termination():
    module = importlib.import_module("scripts.recovery.test_cohort.host_proof")
    predicate = getattr(module, "term_resistance_reached", None)
    assert callable(predicate), "missing short native timeout masking check"
    record = {
        "timeout_seconds": 1,
        "exit_code": -9,
        "timed_out": True,
        "cleanup_complete": True,
        "ready_handshake": True,
        "dispatch_authorized": True,
    }
    assert predicate(record)
    assert not predicate({**record, "exit_code": -15})
    assert not predicate({**record, "dispatch_authorized": False})
    assert not predicate({**record, "ready_handshake": False})
