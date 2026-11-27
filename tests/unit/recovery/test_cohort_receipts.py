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
