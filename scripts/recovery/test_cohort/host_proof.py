"""Join native host evidence without converting failures or absent results."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort._entry_helper import native_bridge
from scripts.recovery.test_cohort.births import admitted_run
from scripts.recovery.test_cohort.controller import verify_cohort_receipt
from scripts.recovery.test_cohort.host_canaries import CONTROLS
from scripts.recovery.test_cohort.models import HostProofV1
from scripts.recovery.test_cohort.original_templates import (
    BUNDLE,
    GUARD,
    PROJECTION,
    SUPERVISION,
    WORKER,
)


def term_resistance_reached(record: Mapping[str, Any]) -> bool:
    return (
        record.get("timeout_seconds") == 1
        and record.get("exit_code") == -9
        and record.get("timed_out") is True
        and record.get("cleanup_complete") is True
        and record.get("ready_handshake") is True
        and record.get("dispatch_authorized") is True
    )


def verify_current_host_proof() -> HostProofV1:
    context = native_bridge().context()
    run = admitted_run(context)
    path = run.runtime_manifest.parent.parent / "host-proof.json"
    proof = HostProofV1.model_validate_json(path.read_bytes())
    if (
        proof.source_sha256 != run.source_sha256
        or proof.runtime_sha256 != run.runtime_sha256
        or len(proof.canary_receipts) != 3
        or len(proof.owner_receipts) != 5
    ):
        raise ValueError("current complete host qualification evidence is required")
    observed: set[str] = set()
    for pin in proof.canary_receipts:
        if pin.path.is_symlink() or bootstrap.digest_file(pin.path) != pin.sha256:
            raise ValueError("host canary evidence changed")
        receipt = json.loads(pin.path.read_bytes())
        control = receipt["control"]
        if (
            control not in CONTROLS
            or control in observed
            or receipt["exit_code"] != 0
            or not receipt["outer_cleanup_complete"]
            or not receipt["native_ready"]
            or not receipt["ack_sent"]
            or receipt["failure"] is not None
        ):
            raise ValueError("host canary lacks actual startup/status/cleanup")
        observed.add(control)
        result = json.loads((pin.path.parent / "host-canary-result.json").read_bytes())
        if control == "host-guard-socket":
            if result != {
                "native_guard_ready": True,
                "actual_kernel_denials": 2,
                "offline_socket_denied": True,
            }:
                raise ValueError("actual native kernel/offline policy was not reached")
        elif control == "host-negative-preflight":
            if (
                result.get("orphan_terminal_receipt") != "ABSENT"
                or result.get("competing_inner_cleanup") is not False
            ):
                raise ValueError("original negative outcomes were not preserved")
            if (pin.path.parent / "intentional-orphan/job/supervision.json").exists():
                raise ValueError("orphan terminal receipt was fabricated")
            inner = json.loads(
                (pin.path.parent / "competing-reaper/job/supervision.json").read_bytes()
            )
            if inner["exit_code"] is not None or inner["cleanup_complete"] is not False:
                raise ValueError("competing reaper outcome was rewritten")
            native = [
                json.loads(line)
                for line in (pin.path.parent / "native-events.jsonl").read_text().splitlines()
            ]
            if any(
                event["event"] in {"LEASE_LOST", "OUTER_DEADLINE", "STARTUP_DEADLINE"}
                for event in native
            ):
                raise ValueError("outer guardian intervention masked original negative control")
        else:
            if (
                result.get("actual_jobstore_state") != "failed"
                or result.get("formats") != []
                or result.get("inner_timeout_seconds") != 60
                or result.get("provider_dispatches") != 0
                or result.get("actual_boundary", {}).get("native_guard_ready") is not True
            ):
                raise ValueError("actual neutral production worker boundary is incomplete")
    owners: set[str] = set()
    for pin in proof.owner_receipts:
        if pin.path.is_symlink() or bootstrap.digest_file(pin.path) != pin.sha256:
            raise ValueError("host owner receipt changed")
        actual = verify_cohort_receipt(pin.path, root=run.source_root)
        owners.add(actual.owner)
        if actual.owner == SUPERVISION:
            from scripts.recovery.test_cohort.models import BirthIntentV1

            resistant: list[Path] = []
            for intent_file in (actual.run.evidence_root / "births").glob("*/intent.json"):
                intent = BirthIntentV1.model_validate_json(intent_file.read_bytes())
                if (
                    intent.role.value == 5
                    and intent.pytest_node is not None
                    and intent.pytest_node.endswith("[test_control_resists_term]")
                ):
                    resistant.append(
                        Path(intent.registered_command.argv[-1]).parent / "supervision.json"
                    )
            if len(resistant) != 1 or not term_resistance_reached(
                json.loads(resistant[0].read_bytes())
            ):
                raise ValueError(
                    "original one-second timeout was masked before TERM-resistant body"
                )
    if owners != {GUARD, SUPERVISION, WORKER, BUNDLE, PROJECTION}:
        raise ValueError("all five complete original host owners are required")
    return proof
