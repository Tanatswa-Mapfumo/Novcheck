"""Closed command authority and honest constructor/wait accounting."""

import importlib
import json
import sys
from pathlib import Path

import pytest


def births_module():
    try:
        return importlib.import_module("scripts.recovery.test_cohort.births")
    except ModuleNotFoundError as exc:
        pytest.fail(f"approved birth interface is missing: {exc.name}")


def run_contract(births, tmp_path):
    return births.CohortRunV1.model_validate(
        {
            "contract_kind": "novcheck-cohort-run-v1",
            "schema_version": 1,
            "run_id": "11" * 32,
            "source_root": str(Path.cwd()),
            "runtime_manifest": str(tmp_path / "runtime.json"),
            "source_sha256": "22" * 32,
            "environment_sha256": "33" * 32,
            "runtime_sha256": "44" * 32,
            "machine_digest": "55" * 32,
            "boot_digest": "66" * 32,
            "owner_deadline_ns": 100_000_000_000,
            "startup_deadline_ns": 95_000_000_000,
            "cleanup_deadline_ns": 110_000_000_000,
            "owners": ["tests/fixed-owner.py"],
            "role_registry_sha256": births.catalogue_digest(Path.cwd()),
            "evidence_root": str(tmp_path),
            "fence": str(tmp_path / "subject.blocked"),
        }
    )


@pytest.mark.parametrize(
    "kind,ids",
    [
        ("batch-report-build", ("assessment", "adjudication")),
        ("batch-report-reload", ("assessment", "report", "adjudication")),
    ],
)
def test_batch_report_registration_requires_its_exact_admitted_owner(tmp_path, kind, ids):
    births = births_module()
    owner = "tests/integration/test_batch_report_identity.py"
    run = run_contract(births, tmp_path).model_copy(update={"owners": (owner,)})
    run.runtime_manifest.write_text(json.dumps({"guard": str(tmp_path / "guard.dylib")}))
    slots = {"command_kind": kind, "arguments": (str(tmp_path / "native.sqlite3"), *ids)}
    with births.registry_scope(run, executable=Path(sys.executable)):
        argv = births.command_argv("original-source-v1", slots)
        assert len(births.register_command("original-source-v1", slots, argv)) == 64
    wrong = run.model_copy(update={"owners": ("tests/unit/reporting/test_bundle_identity.py",)})
    with births.registry_scope(wrong, executable=Path(sys.executable)):
        with pytest.raises(ValueError):
            births.register_command("original-source-v1", slots, argv)
    assert not (tmp_path / "births").exists()


def test_mutated_unregistered_argv_is_rejected_before_birth(tmp_path):
    births = births_module()
    run = run_contract(births, tmp_path)
    slots = {"marker": str(tmp_path / "child.marker"), "mode": "fast", "delay_ms": 0}
    with births.registry_scope(run, executable=Path(sys.executable)):
        argv = births.command_argv("canary-child-v1", slots)
        command_id = births.register_command("canary-child-v1", slots, argv)
        assert len(command_id) == 64
        with pytest.raises(ValueError, match="argv"):
            births.register_command(
                "canary-child-v1", slots, (*argv[:-1], argv[-1] + ";print('INJECTED')")
            )
        with pytest.raises(ValueError):
            births.register_command("unregistered-user-code", {"code": "print('injected')"}, argv)
    assert not (tmp_path / "births").exists()
    assert not (tmp_path / "child.marker").exists()


@pytest.mark.parametrize("bad_slot", ["extra_source", "outside_marker", "negative_delay"])
def test_slot_authority_rejects_code_escape_and_unsupported_budget(tmp_path, bad_slot):
    births = births_module()
    run = run_contract(births, tmp_path)
    slots = {"marker": str(tmp_path / "child.marker"), "mode": "fast", "delay_ms": 0}
    if bad_slot == "extra_source":
        slots["source"] = "import os; os.execv('/bin/sh', [])"
    elif bad_slot == "outside_marker":
        slots["marker"] = str(tmp_path.parent / "outside")
    else:
        slots["delay_ms"] = -1
    with births.registry_scope(run, executable=Path(sys.executable)):
        with pytest.raises(ValueError):
            births.command_argv("canary-child-v1", slots)
    assert not (tmp_path / "births").exists()


def test_pending_birth_is_not_known_no_child_when_constructor_raises(tmp_path):
    births = births_module()
    run = run_contract(births, tmp_path)
    slots = {"marker": str(tmp_path / "child.marker"), "mode": "fast", "delay_ms": 0}
    with births.registry_scope(run, executable=Path(sys.executable)):
        argv = births.command_argv("canary-child-v1", slots)
        command_id = births.register_command("canary-child-v1", slots, argv)
        ledger = births.BirthJournal(run)
        intent = ledger.begin(command_id=command_id)
        outcome = ledger.constructor_failed(intent, category="OS_ERROR")
    assert outcome.status == "UNKNOWN"
    assert outcome.actual_pid is None and outcome.actual_wait is None
    assert outcome.payload_authorized is False
    saved = json.loads((tmp_path / "births" / intent.birth_id / "intent.json").read_text())
    assert saved["birth_id"] == intent.birth_id and saved["argv_sha256"]
    assert (tmp_path / "subject.blocked").exists()


def test_actual_wait_tuple_is_recorded_once_and_returned_unchanged():
    births = births_module()
    calls, events = [], []

    def consuming_wait(pid, options):
        calls.append((pid, options))
        return (407, 1792)

    wrapped = births.observational_wait(consuming_wait, events.append)
    assert wrapped(407, 0) == (407, 1792)
    assert calls == [(407, 0)]
    assert events == [{"requested": 407, "options": 0, "observed": 407, "status": 1792}]


def test_nonconsuming_wait_or_lost_ownership_does_not_manufacture_terminal_event():
    births = births_module()
    events = []
    assert births.observational_wait(lambda pid, options: (0, 0), events.append)(407, 1) == (0, 0)

    def lost_wait(pid, options):
        raise ChildProcessError("observed ownership loss")

    with pytest.raises(ChildProcessError):
        births.observational_wait(lost_wait, events.append)(407, 0)
    assert events == []


def test_startup_encoder_rejects_foreign_intent_before_reading_endpoints(tmp_path):
    births = births_module()
    wire = importlib.import_module("scripts.recovery.test_cohort.wire")
    encoder = getattr(wire, "encode_startup", None)
    assert callable(encoder), "missing approved run/birth startup encoder"
    run = run_contract(births, tmp_path)
    slots = {"marker": str(tmp_path / "child.marker"), "mode": "fast", "delay_ms": 0}
    with births.registry_scope(run, executable=Path(sys.executable)):
        argv = births.command_argv("canary-child-v1", slots)
        identifier = births.register_command("canary-child-v1", slots, argv)
        intent = births.BirthJournal(run).begin(command_id=identifier)
    foreign = intent.model_copy(update={"run_id": "99" * 32})
    with pytest.raises(ValueError, match="foreign"):
        encoder(run, foreign)
    assert not (tmp_path / "births" / intent.birth_id / "startup-frame.json").exists()
