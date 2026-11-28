"""Exact cohort accounting, retained negative evidence and explicit recovery."""

import fcntl
import importlib
import json
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, cast

from pydantic import JsonValue, ValidationError

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort.models import (
    ArtifactPinV1,
    CohortReceiptV1,
    CohortRunV1,
    CollectionReceiptV1,
    NegativeCaseV1,
    OwnerObservationV1,
    RecoveryReceiptV1,
)

# Design section 4 terminal matrix. Expected negative facts are not repaired.
TERMINAL_MATRIX = (
    "| Actual case | Required distinct retained evidence |\n| --- | ---"
    " |\n| Normal report/controller/worker flow | Original subprocess/p"
    "roduction results and required statuses, actual native READY/ACK "
    "where applicable, root raw wait, all pytest phases and independen"
    "t natural witness. |\n| Deliberate competing reaper | Actual consu"
    "ming raw tuple if observed, while production retains `exit_code=N"
    "one`, false inner cleanup and its inner fence. Neither is rewritt"
    "en to match the other. |\n| Hard supervisor death with held-GIL or"
    "phan | Actual supervisor kill/wait and original marker/worker-loc"
    "k-reacquisition/fence assertions. The worker terminal supervision"
    " receipt is **absent**, not a fabricated cleanup-false JSON. Orph"
    "an exit status/reaper stays unknown. Separate natural cohort witn"
    "ess may establish only outer user-execution quiescence. |\n| Unexp"
    "ected missing result, pending birth, invalid instrumentation or t"
    "imeout | Owner INCOMPLETE; preserve actual/unknown facts and reta"
    "ined global fence if cleanup remains uncertain. |"
)
ORPHAN_NODE = (
    "tests/unit/web/test_macos_supervision.py::"
    "test_hard_supervisor_death_releases_actual_worker_lock_despite_held_gil"
)
REAPER_NODE = (
    "tests/unit/web/test_macos_supervision.py::"
    "test_lost_reaping_ownership_preserves_fence_and_never_signals_pid"
)


def assess_observation(observation: object) -> dict[str, JsonValue]:
    try:
        actual = OwnerObservationV1.model_validate(observation)
    except ValidationError:
        return {"state": "INCOMPLETE", "reasons": ["INVALID_OBSERVATION"]}
    reasons: list[JsonValue] = []
    if actual.root_wait != (actual.root_pid, 0) or actual.session_exit != 0:
        reasons.append("ACTUAL_ROOT_OR_SESSION_RESULT")
    if (
        actual.timed_out
        or actual.natural_eof_ns is None
        or actual.forced_cleanup_ns is not None
        or not actual.observer_zero_writers
        or actual.pending_births
        or actual.surviving_births
        or actual.uncovered_births
    ):
        reasons.append("INCOMPLETE_NATURAL_COHORT")
    if (
        actual.source_before != actual.source_after
        or actual.environment_before != actual.environment_after
        or actual.expected_seed != actual.actual_seed
    ):
        reasons.append("IDENTITY_CHANGED")
    accountant = cast(
        Callable[..., dict[str, Any]],
        getattr(importlib.import_module("scripts.recovery.sequential"), "account_batch"),
    )
    accounting = accountant(
        list(actual.expected_nodes),
        [phase.model_dump() for phase in actual.phases],
        child_state="PASSED" if not reasons else "INCOMPLETE",
        returncode=actual.session_exit,
        subtests=list(actual.subtests),
    )
    if accounting["state"] != "PASSED":
        reasons.append("INCOMPLETE_PHASE_ACCOUNTING")
    return {
        "state": "INCOMPLETE" if reasons else "PASSED",
        "reasons": reasons,
        "accounting": cast(JsonValue, accounting),
    }


def verify_negative_case(facts: object) -> dict[str, str]:
    case = NegativeCaseV1.model_validate(facts)
    expected = ORPHAN_NODE if case.classification == "INTENTIONAL_ORPHAN" else REAPER_NODE
    if case.nodeid != expected:
        raise ValueError("negative exception requires the exact original source case")
    if not case.fence.is_file() or case.fence.is_symlink():
        raise ValueError("original negative fence must be retained")
    if case.individual_exit_status is not None or case.individual_reaper is not None:
        raise ValueError("original negative unknowns must stay unknown")
    if case.classification == "INTENTIONAL_ORPHAN":
        if case.terminal_receipt.exists() or case.terminal_receipt.is_symlink():
            raise ValueError("orphan terminal receipt must remain absent")
        return {"terminal_receipt": "ABSENT", "individual_status": "UNKNOWN", "reaper": "UNKNOWN"}
    if not case.terminal_receipt.is_file() or case.terminal_receipt.is_symlink():
        raise ValueError("competing reaper requires its original negative receipt")
    record = json.loads(case.terminal_receipt.read_bytes())
    if record.get("exit_code") is not None or record.get("cleanup_complete") is not False:
        raise ValueError("competing reaper inner unknown/false-cleanup must be retained")
    return {
        "terminal_receipt": "PRESENT_NEGATIVE",
        "individual_status": "UNKNOWN",
        "reaper": "UNKNOWN",
    }


def assert_clear_admission(root: Path, *, operation: str) -> None:
    if operation not in {"collect", "run", "ordinary-admission-refusal", "linux", "provision"}:
        raise ValueError("unregistered demanding operation")
    fence = root.resolve() / ".git" / bootstrap.FENCE_NAME
    if fence.exists() or fence.is_symlink():
        raise ValueError("retained global fence prevents demanding admission")


def validate_recovery_authority(
    incident: Mapping[str, Any],
    authorization: Mapping[str, Any] | None,
    *,
    current: Mapping[str, str],
    incident_sha256: str,
) -> None:
    if (
        authorization is None
        or authorization.get("action") != "ATTENDED_RESTART_AND_RECOVERY"
        or authorization.get("incident_sha256") != incident_sha256
        or incident.get("machine_digest") != current["machine_digest"]
        or incident.get("boot_digest") == current["boot_digest"]
        or not incident.get("boot_digest")
    ):
        raise ValueError(
            "separate exact authority, same machine and changed real boot are required"
        )


def recover_incident(
    incident: Path, authorization: Path, *, root: Path, evidence: Path
) -> RecoveryReceiptV1:
    """Unavailable without separately recorded authority and an actual changed boot."""
    root, incident = root.resolve(), incident.absolute()
    expected = root / ".git" / bootstrap.FENCE_NAME
    if incident != expected or incident.is_symlink() or not incident.is_file():
        raise ValueError("exact retained incident fence required")
    if not evidence.resolve().is_relative_to(root) or evidence.exists():
        raise ValueError("fresh owned recovery evidence required")
    descriptor = os.open(
        root / ".git/novcheck-resource.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
    )
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        identity, raw = incident.stat(), incident.read_bytes()
        digest = bootstrap.digest_file(incident)
        authority_bytes = authorization.read_bytes()
        authority = json.loads(authority_bytes)
        old = json.loads(raw)
        observed = bootstrap.current_host_identity()
        validate_recovery_authority(old, authority, current=observed, incident_sha256=digest)
        evidence.mkdir(parents=True, exist_ok=False)
        archive = evidence / "original-incident.json"
        with archive.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        result = RecoveryReceiptV1(
            contract_kind="novcheck-cohort-recovery-v1",
            schema_version=1,
            incident=incident,
            incident_sha256=digest,
            authorization=ArtifactPinV1(
                path=authorization, sha256=bootstrap.digest_file(authorization)
            ),
            machine_digest=observed["machine_digest"],
            old_boot_digest=old["boot_digest"],
            new_boot_digest=observed["boot_digest"],
            archive=ArtifactPinV1(path=archive, sha256=digest),
            outcome="ARCHIVED_AFTER_AUTHORIZED_CHANGED_BOOT",
            interrupted_receipt_promoted=False,
        )
        bootstrap.write_record_new(evidence / "recovery.json", result.model_dump(mode="json"))
        current = incident.stat()
        if (current.st_dev, current.st_ino) != (
            identity.st_dev,
            identity.st_ino,
        ) or incident.read_bytes() != raw:
            raise ValueError("incident changed during recovery; retained")
        incident.unlink()
        return result
    finally:
        os.close(descriptor)


def _verify_pin(pin: ArtifactPinV1, *, evidence: Path) -> None:
    if (
        not pin.path.is_absolute()
        or pin.path.is_symlink()
        or not pin.path.is_file()
        or not pin.path.resolve().is_relative_to(evidence.resolve())
        or bootstrap.digest_file(pin.path) != pin.sha256
    ):
        raise ValueError("missing, foreign or changed receipt artifact")


def verify_cohort_receipt(path: Path, *, root: Path) -> CohortReceiptV1:
    """Recompute actual events and all identity joins; declared PASS has no authority."""
    from scripts.recovery.test_cohort import environment
    from scripts.recovery.test_cohort.entry_probes import source_inventory
    from scripts.recovery.test_cohort.models import (
        BirthIntentV1,
        BirthOutcomeV1,
        CohortInventoryV1,
        CohortReceiptV1,
        RuntimeManifestV1,
    )
    from scripts.recovery.test_cohort.wire import argv_digest

    receipt = CohortReceiptV1.model_validate_json(path.read_bytes())
    run = receipt.run
    root = root.resolve()
    observed_host = bootstrap.current_host_identity()
    if (
        run.machine_digest != observed_host["machine_digest"]
        or run.boot_digest != observed_host["boot_digest"]
    ):
        raise ValueError("receipt is not for the currently observed host/boot")
    if run.source_root != root or not path.resolve().is_relative_to(run.evidence_root):
        raise ValueError("foreign receipt/source scope")
    _verify_pin(receipt.inventory, evidence=root / ".novelty-harness/alpha-evidence")
    for pin in (receipt.job, receipt.pytest_events, receipt.native_events):
        _verify_pin(pin, evidence=run.evidence_root)
    if bootstrap.digest_file(run.runtime_manifest) != run.runtime_sha256:
        raise ValueError("runtime authority changed")
    runtime = RuntimeManifestV1.model_validate_json(run.runtime_manifest.read_bytes())
    if (
        runtime.source_sha256 != run.source_sha256
        or source_inventory(root) != runtime.source_files
        or runtime.environment_sha256 != run.environment_sha256
        or environment.inventory_digest(runtime.source_files) != run.source_sha256
    ):
        raise ValueError("current source/environment differs from the recorded execution")
    environment.verify_runtime_inventory(runtime, manifest_sha256=run.runtime_sha256)
    inventory = CohortInventoryV1.model_validate_json(receipt.inventory.path.read_bytes())
    expected = inventory.nodes_by_owner.get(receipt.owner)
    observation = receipt.observation
    if (
        receipt.owner not in run.owners
        or receipt.owner not in inventory.owners
        or not expected
        or tuple(observation.expected_nodes) != expected
        or inventory.source_sha256 != run.source_sha256
        or inventory.environment_sha256 != run.environment_sha256
        or inventory.runtime_sha256 != run.runtime_sha256
        or inventory.executable != runtime.executable
        or receipt.actual_executable != runtime.executable
        or inventory.seed != observation.expected_seed
        or inventory.flags != receipt.flags
    ):
        raise ValueError("foreign collection/source/seed/executable scope")
    for pin in inventory.collection_receipts:
        # Collection has its own native receipt; hashes alone cannot supply phases.
        _verify_pin(pin, evidence=receipt.inventory.path.parent)
        verify_collection_receipt(pin.path, run=run, owner=receipt.owner)
    if not inventory.collection_receipts:
        raise ValueError("fresh native collection proof is missing")
    inspector = cast(
        Callable[..., dict[str, Any]],
        getattr(importlib.import_module("scripts.recovery.batch_evidence"), "inspect_events"),
    )
    events = inspector(
        receipt.pytest_events.path, job_digest=receipt.job.sha256, expected_nodes=list(expected)
    )
    if events["phases"] != [phase.model_dump() for phase in observation.phases] or events[
        "subtests"
    ] != list(observation.subtests):
        raise ValueError("declared phases differ from actual pytest evidence")
    if assess_observation(observation)["state"] != "PASSED" or receipt.state != "PASSED":
        raise ValueError("incomplete cohort cannot be accepted or resumed")
    native = [json.loads(line) for line in receipt.native_events.path.read_text().splitlines()]
    if not native or any(not isinstance(event, dict) for event in native):
        raise ValueError("native observations are missing")
    disk = tuple(sorted((run.evidence_root / "births").glob("*/intent.json")))
    if len(disk) != len(receipt.births) or len({birth.birth_id for birth in receipt.births}) != len(
        disk
    ):
        raise ValueError("birth inventory is incomplete or duplicated")
    orphan_pids: set[int] = set()
    if {case.nodeid for case in receipt.negative_cases} != set(expected).intersection(
        {ORPHAN_NODE, REAPER_NODE}
    ) or len({case.nodeid for case in receipt.negative_cases}) != len(receipt.negative_cases):
        raise ValueError("required original negative-case evidence is missing or duplicated")
    for case in receipt.negative_cases:
        if case.nodeid not in expected:
            raise ValueError("negative case is not in the actual complete owner")
        for file in (case.terminal_receipt, case.fence):
            if not file.resolve().is_relative_to(run.evidence_root):
                raise ValueError("foreign negative evidence path")
        verify_negative_case(case)
        if case.classification == "INTENTIONAL_ORPHAN":
            # The absent production terminal path identifies the exact child recipe;
            # individual status and reaper remain absent rather than inferred from EOF.
            for intent_path in disk:
                intent = BirthIntentV1.model_validate_json(intent_path.read_bytes())
                command = intent.registered_command
                if (
                    command.template_id == "original-source-v1"
                    and command.role.value == 5
                    and intent.pytest_node == case.nodeid
                ):
                    argv_path = Path(command.argv[-1])
                    if argv_path.parent / "supervision.json" == case.terminal_receipt:
                        outcome = BirthOutcomeV1.model_validate_json(
                            intent_path.with_name("outcome.json").read_bytes()
                        )
                        if outcome.actual_pid is not None:
                            orphan_pids.add(outcome.actual_pid)
    for birth in receipt.births:
        directory = run.evidence_root / "births" / birth.birth_id
        actual = BirthOutcomeV1.model_validate_json((directory / "outcome.json").read_bytes())
        intent = BirthIntentV1.model_validate_json((directory / "intent.json").read_bytes())
        if (
            birth != actual
            or birth.status != "ACCEPTED_START"
            or birth.run_id != run.run_id
            or intent.birth_id != birth.birth_id
            or intent.run_id != run.run_id
            or argv_digest(intent.registered_command.argv) != intent.argv_sha256
        ):
            raise ValueError("unresolved or foreign actual birth")
        from scripts.recovery.test_cohort.interpreter import verify_birth_interpreter

        verify_birth_interpreter(run, intent, birth, runtime)
        if intent.role.value != 2 and intent.pytest_node not in expected:
            raise ValueError("child birth is outside the actual selected pytest case")
        starts = [
            event
            for event in native
            if event.get("pid") == birth.actual_pid and event.get("event") == "PAYLOAD_AUTHORIZED"
        ]
        waits = [
            event
            for event in native
            if event.get("observed") == birth.actual_pid and event.get("event") == "ACTUAL_WAIT"
        ]
        if len(starts) != 1:
            raise ValueError("native authorization evidence is incomplete")
        if birth.actual_pid in orphan_pids:
            if waits:
                raise ValueError("orphan exception cannot replace an observed individual wait")
        elif len(waits) != 1:
            raise ValueError("required actual consuming child status is missing or duplicated")
        if birth.actual_pid == observation.root_pid and (not waits or waits[0]["status"] != 0):
            raise ValueError("actual pytest controller wait was not zero")
        if birth.actual_pid == observation.root_pid and (
            intent.registered_command.argv != receipt.actual_argv
            or receipt.actual_argv[-1] != str(receipt.job.path)
            or receipt.actual_argv[0] != str(receipt.actual_executable)
        ):
            raise ValueError("recorded controller argv differs from its actual admitted birth")
    return receipt


def verify_collection_receipt(path: Path, *, run: CohortRunV1, owner: str) -> CollectionReceiptV1:
    from scripts.recovery.test_cohort.interpreter import verify_birth_interpreter
    from scripts.recovery.test_cohort.models import (
        BirthIntentV1,
        BirthOutcomeV1,
        CollectionReceiptV1,
        RuntimeManifestV1,
    )

    actual = CollectionReceiptV1.model_validate_json(path.read_bytes())
    if (
        actual.owner != owner
        or actual.run_id != actual.run.run_id
        or actual.source_sha256 != run.source_sha256
        or actual.environment_sha256 != run.environment_sha256
        or actual.runtime_sha256 != run.runtime_sha256
        or actual.root_wait != (actual.root_pid, 0)
        or not actual.nodes
        or len(set(actual.nodes)) != len(actual.nodes)
        or any(not node.startswith(owner + "::") for node in actual.nodes)
    ):
        raise ValueError("foreign or incomplete actual collection")
    for pin in (actual.job, actual.events, actual.native_events):
        _verify_pin(pin, evidence=actual.run.evidence_root)
    job = json.loads(actual.job.path.read_bytes())
    if job.get("collect_only") is not True or job.get("nodes") != [owner]:
        raise ValueError("collection did not use the exact complete owner")
    inspector = cast(
        Callable[..., dict[str, Any]],
        getattr(importlib.import_module("scripts.recovery.batch_evidence"), "inspect_events"),
    )
    events = inspector(
        actual.events.path, job_digest=actual.job.sha256, expected_nodes=list(actual.nodes)
    )
    if events["phases"] or events["subtests"]:
        raise ValueError("collection receipt unexpectedly contains execution")
    native = [json.loads(line) for line in actual.native_events.path.read_text().splitlines()]
    starts = [
        event
        for event in native
        if event.get("pid") == actual.root_pid and event.get("event") == "PAYLOAD_AUTHORIZED"
    ]
    waits = [
        event
        for event in native
        if event.get("observed") == actual.root_pid and event.get("event") == "ACTUAL_WAIT"
    ]
    if len(starts) != 1 or len(waits) != 1 or waits[0]["status"] != 0:
        raise ValueError("actual native collection startup/wait is missing")
    roots: list[tuple[Path, BirthOutcomeV1]] = []
    for file in (actual.run.evidence_root / "births").glob("*/outcome.json"):
        birth = BirthOutcomeV1.model_validate_json(file.read_bytes())
        if birth.actual_pid == actual.root_pid:
            roots.append((file, birth))
    if len(roots) != 1:
        raise ValueError("collection root interpreter birth is missing or duplicated")
    file, birth = roots[0]
    intent = BirthIntentV1.model_validate_json(file.with_name("intent.json").read_bytes())
    runtime = RuntimeManifestV1.model_validate_json(actual.run.runtime_manifest.read_bytes())
    verify_birth_interpreter(actual.run, intent, birth, runtime)
    return actual


def _event_facts(path: Path) -> dict[str, Any]:
    events = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    sessions = [event for event in events if event.get("kind") == "session_finish"]
    collections = [event for event in events if event.get("kind") == "collection"]
    return {
        "phases": [
            {key: event[key] for key in ("nodeid", "when", "outcome", "duration")}
            for event in events
            if event.get("kind") == "phase"
        ],
        "subtests": [
            {key: event[key] for key in ("nodeid", "outcome", "duration", "identity")}
            for event in events
            if event.get("kind") == "subtest"
        ],
        "session_exit": sessions[0]["exitstatus"] if len(sessions) == 1 else None,
        "nodes": collections[0]["nodes"] if len(collections) == 1 else [],
    }


def collect_owner(run: CohortRunV1, *, owner: str, evidence: Path) -> ArtifactPinV1:
    from scripts.recovery.test_cohort.cohort_execution import artifact, run_pytest_root
    from scripts.recovery.test_cohort.models import CohortInventoryV1

    root = run_pytest_root(run, owner=owner, evidence=evidence / "collection", collect_only=True)
    facts = _event_facts(Path(root["events"]))
    if (
        root["root_wait"] != (root["root_pid"], 0)
        or root["timed_out"]
        or root["natural_eof_ns"] is None
        or root["forced_cleanup_ns"] is not None
        or root["pending_births"]
        or root["surviving_births"]
        or not root["source_same"]
        or facts["session_exit"] != 0
        or not facts["nodes"]
    ):
        raise ValueError("actual collection did not finish safely")
    receipt = CollectionReceiptV1(
        contract_kind="novcheck-cohort-collection-v1",
        schema_version=1,
        run_id=run.run_id,
        run=run,
        owner=owner,
        source_sha256=run.source_sha256,
        environment_sha256=run.environment_sha256,
        runtime_sha256=run.runtime_sha256,
        job=artifact(Path(root["job"])),
        events=artifact(Path(root["events"])),
        native_events=artifact(Path(root["native_events"])),
        root_pid=root["root_pid"],
        root_wait=root["root_wait"],
        natural_eof_ns=root["natural_eof_ns"],
        observer_zero_writers=True,
        forced_cleanup_ns=None,
        session_exit=0,
        nodes=facts["nodes"],
        seed=root["seed"],
        flags=("-I", "-B"),
        executable=Path(root["argv"][0]),
    )
    path = evidence / "collection.json"
    bootstrap.write_record_new(path, receipt.model_dump(mode="json"))
    verify_collection_receipt(path, run=run, owner=owner)
    inventory = CohortInventoryV1(
        contract_kind="novcheck-cohort-inventory-v1",
        schema_version=1,
        source_sha256=run.source_sha256,
        environment_sha256=run.environment_sha256,
        runtime_sha256=run.runtime_sha256,
        owners=(owner,),
        seed=root["seed"],
        flags=("-I", "-B"),
        executable=Path(root["argv"][0]),
        nodes_by_owner={owner: tuple(facts["nodes"])},
        collection_receipts=(artifact(path),),
    )
    destination = evidence / "inventory.json"
    bootstrap.write_record_new(destination, inventory.model_dump(mode="json"))
    return artifact(destination)


def _negative_cases(run: CohortRunV1) -> tuple[NegativeCaseV1, ...]:
    from scripts.recovery.test_cohort.models import BirthIntentV1

    result: list[NegativeCaseV1] = []
    for path in sorted((run.evidence_root / "births").glob("*/intent.json")):
        intent = BirthIntentV1.model_validate_json(path.read_bytes())
        if intent.role.value != 5 or intent.pytest_node not in (ORPHAN_NODE, REAPER_NODE):
            continue
        directory = Path(intent.registered_command.argv[-1]).parent
        case = NegativeCaseV1(
            classification="INTENTIONAL_ORPHAN"
            if intent.pytest_node == ORPHAN_NODE
            else "COMPETING_REAPER",
            nodeid=intent.pytest_node,
            terminal_receipt=directory / "supervision.json",
            fence=directory.parent / "execution.blocked",
            individual_exit_status=None,
            individual_reaper=None,
        )
        verify_negative_case(case)
        result.append(case)
    return tuple(result)


def execute_owner(
    run: CohortRunV1, *, inventory: Path, owner: str, evidence: Path
) -> CohortReceiptV1:
    from scripts.recovery.test_cohort.cohort_execution import artifact, run_pytest_root
    from scripts.recovery.test_cohort.models import BirthOutcomeV1, CohortInventoryV1

    selection = CohortInventoryV1.model_validate_json(inventory.read_bytes())
    if (
        owner not in selection.owners
        or owner not in run.owners
        or selection.source_sha256 != run.source_sha256
        or selection.environment_sha256 != run.environment_sha256
        or selection.runtime_sha256 != run.runtime_sha256
    ):
        raise ValueError("actual current collection identity is required")
    root = run_pytest_root(run, owner=owner, evidence=evidence, collect_only=False)
    facts = _event_facts(Path(root["events"]))
    observation = OwnerObservationV1.model_validate(
        {
            "expected_nodes": selection.nodes_by_owner[owner],
            "phases": facts["phases"],
            "subtests": facts["subtests"],
            "session_exit": facts["session_exit"],
            "root_pid": root["root_pid"],
            "root_wait": root["root_wait"],
            "timed_out": root["timed_out"],
            "natural_eof_ns": root["natural_eof_ns"],
            "forced_cleanup_ns": root["forced_cleanup_ns"],
            "observer_zero_writers": root["observer_zero_writers"],
            "pending_births": root["pending_births"],
            "surviving_births": root["surviving_births"],
            "uncovered_births": root["uncovered_births"],
            "source_before": run.source_sha256,
            "source_after": run.source_sha256 if root["source_same"] else "0" * 64,
            "environment_before": run.environment_sha256,
            "environment_after": run.environment_sha256,
            "expected_seed": selection.seed,
            "actual_seed": root["seed"],
        }
    )
    state = assess_observation(observation)["state"]
    if facts["nodes"] != list(selection.nodes_by_owner[owner]):
        state = "INCOMPLETE"
    receipt = CohortReceiptV1.model_validate(
        {
            "contract_kind": "novcheck-cohort-receipt-v1",
            "schema_version": 1,
            "run": run,
            "owner": owner,
            "state": state,
            "inventory": artifact(inventory),
            "job": artifact(Path(root["job"])),
            "pytest_events": artifact(Path(root["events"])),
            "native_events": artifact(Path(root["native_events"])),
            "observation": observation,
            "births": [BirthOutcomeV1.model_validate(value) for value in root["births"]],
            "negative_cases": _negative_cases(run),
            "actual_argv": root["argv"],
            "actual_executable": root["argv"][0],
            "flags": ("-I", "-B"),
        }
    )
    path = evidence / "receipt.json"
    bootstrap.write_record_new(path, receipt.model_dump(mode="json"))
    if receipt.state == "PASSED":
        verify_cohort_receipt(path, root=run.source_root)
    return receipt
