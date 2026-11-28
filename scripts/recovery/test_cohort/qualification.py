"""Actual fixed-ID entry evidence is required before any general owner dispatch."""

import hashlib
import json
from pathlib import Path
from typing import Any

from scripts.recovery.test_cohort.models import CohortRunV1, EntryQualificationV1

ENTRY_NEGATIVES = (
    "missing-capability",
    "missing-helper",
    "raising-helper",
    "wrong-role",
    "wrong-endpoint",
    "wrong-argv",
    "noncanonical-path",
    "noncanonical-parent-path",
    "wrong-ack",
    "missing-ack",
)
ENTRY_POSITIVES = (
    "seed1-a",
    "seed1-b",
    "seed2",
    "isolated-invalid-seed",
    "public-close",
    "observer",
)
BIRTH_CONTROLS = (
    "normal",
    "fast",
    "close-public",
    "dup-public",
    "fault-prefix",
    "unregistered",
    "constructor-stall",
    "missing-startup",
    "fork-exec",
    "readonly-runtime",
)


def _read_result(path: Path, expected: str) -> dict[str, Any]:
    if (
        path.is_symlink()
        or not path.is_file()
        or hashlib.sha256(path.read_bytes()).hexdigest() != expected
    ):
        raise ValueError("qualification result is missing or changed")
    return json.loads(path.read_bytes())


def _case(path: Path, run: CohortRunV1, *, exits: tuple[int, ...], payload: bool) -> dict[str, Any]:
    data = json.loads((path / "receipt.json").read_bytes())
    identity = json.loads((path / "outer-intent.json").read_bytes())
    wire = (path / "startup.bin").read_bytes()
    # Intentionally malformed-role/path/argv cases cannot be coerced into a valid
    # Python frame. Their unmodified source/runtime header bytes remain bound.
    if (
        identity["machine_digest"] != run.machine_digest
        or identity["boot_digest"] != run.boot_digest
        or len(wire) < 148
        or wire[:8] != b"NVCHKCF1"
        or wire[84:116].hex() != run.source_sha256
        or wire[116:148].hex() != run.runtime_sha256
        or data["failure"] is not None
        or not data["outer_cleanup_complete"]
        or data["exit_code"] not in exits
        or data["raw_wait"] != [data["actual_pid"], data["exit_code"] << 8]
        or data["payload_marker"] is not payload
        or (path / "payload.marker").is_file() is not payload
        or (path / "payload.marker").is_symlink()
        or data["natural_eof_ns"] is None
    ):
        raise ValueError("qualification lacks actual source-bound status/marker/cleanup")
    if payload:
        from scripts.recovery.test_cohort.interpreter import diagnostic_path
        from scripts.recovery.test_cohort.models import InterpreterDiagnosticV1

        diagnostic = InterpreterDiagnosticV1.model_validate_json(
            diagnostic_path(path, wire[52:84].hex()).read_bytes()
        )
        if (
            diagnostic.run_id != wire[20:52].hex()
            or diagnostic.birth_id != wire[52:84].hex()
            or diagnostic.pid != data["actual_pid"]
            or diagnostic.role.value != data["role"]
            or diagnostic.argv_sha256 != wire[148:180].hex()
        ):
            raise ValueError("fixed qualification is missing its actual interpreter identity")
    return data


def require_qualified_entry(run: CohortRunV1, qualification: Path) -> EntryQualificationV1:
    try:
        proof = EntryQualificationV1.model_validate_json(qualification.read_bytes())
    except (OSError, ValueError) as exc:
        raise ValueError(
            "source-bound native entry qualification is required before dispatch"
        ) from exc
    if proof.source_sha256 != run.source_sha256 or proof.runtime_sha256 != run.runtime_sha256:
        raise ValueError("qualification is for a different source/runtime")
    entry = _read_result(proof.entry_result.path, proof.entry_result.sha256)
    births = _read_result(proof.birth_result.path, proof.birth_result.sha256)
    coordinator = _read_result(proof.coordinator_result.path, proof.coordinator_result.sha256)
    if (
        entry.get("state") != "QUALIFIED_FIXED_NATIVE_ENTRY_CONTROLS"
        or entry.get("controls") != 18
        or births.get("state") != "QUALIFIED_FIXED_NATIVE_BIRTH_CONTROLS"
        or births.get("controls") != 10
        or coordinator.get("state") != "QUALIFIED_FIXED_COORDINATOR_CONTROLS"
        or coordinator.get("controls") != 3
    ):
        raise ValueError("qualification fixed tranches are incomplete")
    base = proof.entry_result.path.parent
    for control in ENTRY_NEGATIVES:
        _case(base / control, run, exits=(70, 71), payload=False)
    for control in ENTRY_POSITIVES:
        actual = _case(base / control, run, exits=(0,), payload=True)
        if control == "public-close" and not actual["pin_retained_after_public_close"]:
            raise ValueError("qualification lacks actual native pin retention")
        if control == "observer" and not actual["observer_zero_writers_observed"]:
            raise ValueError("qualification observer retained a lifetime writer")
    for control in ("held-gil", "constructor-stall"):
        actual = _case(base / control, run, exits=(71,), payload=control == "held-gil")
        if control == "held-gil" and not actual["actual_held_gil_observed"]:
            raise ValueError("qualification lacks the actual held-GIL fixture")
        if control == "constructor-stall" and not actual["subject_fence_retained"]:
            raise ValueError("qualification lost its unknown constructor fence")
    diagnostics = [
        json.loads((base / name / "stdout.log").read_bytes())
        for name in ("seed1-a", "seed1-b", "seed2", "isolated-invalid-seed")
    ]
    if (
        diagnostics[0]["hash"] != diagnostics[1]["hash"]
        or diagnostics[0]["hash"] == diagnostics[2]["hash"]
        or diagnostics[3]["isolated"] != 1
        or diagnostics[3]["ignore_environment"] != 1
    ):
        raise ValueError("qualification actual seed/isolation behavior differs")
    for control in BIRTH_CONTROLS:
        _case(
            proof.birth_result.path.parent / control,
            run,
            exits=(71,) if control == "constructor-stall" else (0,),
            payload=control != "constructor-stall",
        )
    for control in ("coordinator-canary", "metadata-canary", "ordinary-admission-refusal"):
        _case(proof.coordinator_result.path.parent / control, run, exits=(0,), payload=True)
    ordinary = json.loads(
        (
            proof.coordinator_result.path.parent / "ordinary-admission-refusal/fixed-control.json"
        ).read_bytes()
    )
    if (
        ordinary.get("state") != "ACTUAL_ORDINARY_FENCE_REFUSAL"
        or ordinary.get("metadata_tool_waits") != 5
    ):
        raise ValueError("qualification lacks the real original retained-fence refusal")
    return proof


def publish_qualification(
    run: CohortRunV1, *, entry_result: Path, birth_result: Path, coordinator_result: Path
) -> EntryQualificationV1:
    from scripts.recovery.test_cohort.bootstrap import write_record_new
    from scripts.recovery.test_cohort.models import ArtifactPinV1

    def pin(path: Path) -> ArtifactPinV1:
        return ArtifactPinV1(path=path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    proof = EntryQualificationV1(
        contract_kind="novcheck-entry-qualification-v1",
        schema_version=1,
        source_sha256=run.source_sha256,
        runtime_sha256=run.runtime_sha256,
        entry_result=pin(entry_result),
        birth_result=pin(birth_result),
        coordinator_result=pin(coordinator_result),
    )
    path = run.runtime_manifest.parent.parent / "entry-qualification.json"
    write_record_new(path, proof.model_dump(mode="json"))
    return require_qualified_entry(run, path)
