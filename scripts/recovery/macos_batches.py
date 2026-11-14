"""Opt-in Darwin batches for the reviewed no-subprocess native owner manifest.

Never call the Linux resource supervisor on Darwin. This runner reuses only its
portable identity/event/accounting helpers. Collection and execution remain
separate receipts; neither confers dependency readiness or formal acceptance.
"""

import fcntl
import hashlib
import json
import os
import platform
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

import novelty_harness
from novelty_harness.web.macos_guard import verify_native_guard
from novelty_harness.web.macos_supervision import run_guarded_module
from novelty_harness.web.supervision import validate_deadline
from scripts.recovery.batch_evidence import digest_file, inspect_events, read_json, write_record
from scripts.recovery.local_batches import execution_identity
from scripts.recovery.sequential import account_batch

POLICY = "darwin-native-no-descendants-unrestricted-v1"
# launchd replaces XPC_SERVICE_NAME for each exec. It is process observation,
# not execution configuration; retaining it made identical coordinators differ.
SANITIZE = ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONPATH", "NODE_OPTIONS", "XPC_SERVICE_NAME")
EVIDENCE = {
    "job": "job.json",
    "events": "pytest.jsonl",
    "log": "worker.log",
    "recipe": "bootstrap.json",
    "ready": "ready.json",
    "supervision": "supervision.json",
}


def source_identity(cwd, native_library):
    cwd = cwd.resolve()
    if (
        Path(novelty_harness.__file__).resolve() != cwd / "src/novelty_harness/__init__.py"
        or Path(__file__).resolve() != cwd / "scripts/recovery/macos_batches.py"
    ):
        raise ValueError("runner/application imports do not match source checkout")
    identity, tree, environment = execution_identity(cwd, Path(sys.executable))
    names = (
        subprocess.check_output(
            [
                "git",
                "--no-optional-locks",
                "-C",
                str(cwd),
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
            ]
        )
        .decode()
        .split("\0")
    )
    files = {}
    for name in sorted(set(names) - {""}):
        path = cwd / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("source manifest requires existing regular files")
        files[name] = {"mode": path.stat().st_mode & 0o7777, "sha256": digest_file(path)}
    return {
        "identity": identity,
        "environment_sha256_by_name": {
            name: hashlib.sha256(value.encode()).hexdigest()
            for name, value in sorted(environment.items())
        },
        "source_tree_sha256": tree,
        "commit": subprocess.check_output(
            ["git", "--no-optional-locks", "-C", str(cwd), "rev-parse", "HEAD"], text=True
        ).strip(),
        "files": files,
        "python_binary_sha256": digest_file(Path(sys.executable)),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "sqlite_version": sqlite3.sqlite_version,
        "native_binary_sha256": verify_native_guard(native_library),
        "native_receipt_sha256": digest_file(native_library.with_suffix(".json")),
    }


@contextmanager
def _admission(cwd, inherited):
    path = cwd / ".git/novcheck-resource.lock"
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600) if inherited is None else inherited
    try:
        actual, expected = os.fstat(descriptor), path.stat()
        if (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino):
            raise ValueError("admission descriptor does not own the repository resource lock")
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield descriptor
    finally:
        if inherited is None:
            os.close(descriptor)


def _command(directory):
    return [
        sys.executable,
        "-I",
        "-B",
        "-m",
        "novelty_harness.web.macos_child",
        str(directory / "bootstrap.json"),
    ]


def _inspect(directory, *, cwd, source, selectors, collect_only, outcome, timeout_seconds):
    validate_deadline(timeout_seconds)
    if (
        outcome["exit_code"] != 0
        or type(outcome["exit_code"]) is not int
        or outcome["cleanup_complete"] is not True
        or outcome["timed_out"] is not False
        or outcome["error_code"] is not None
        or outcome["ready_handshake"] is not True
        or outcome["dispatch_authorized"] is not True
        or outcome["native_binary_sha256"] != source["native_binary_sha256"]
        or outcome["platform"] != "darwin"
        or outcome["result"] != {"pytest_exit_code": 0}
        or outcome["timeout_seconds"] != timeout_seconds
        or outcome["fence_path"] != str(cwd.resolve() / ".git/novcheck-macos-execution.blocked")
    ):
        raise ValueError("native execution did not complete successfully")
    job_path = directory / "job.json"
    job = read_json(job_path)
    if job != {
        "nodes": selectors,
        "collect_only": collect_only,
        "events_path": str(directory / "pytest.jsonl"),
    }:
        raise ValueError("job/selector identity mismatch")
    recipe = read_json(directory / "bootstrap.json")
    ready = read_json(directory / "ready.json")
    if (
        recipe["module"] != "scripts.recovery.pytest_child"
        or recipe["arguments"] != [str(job_path)]
        or recipe["binary_sha256"] != source["native_binary_sha256"]
        or ready["binary_sha256"] != source["native_binary_sha256"]
        or ready["policy"] != "darwin-no-descendants-v1"
    ):
        raise ValueError("native bootstrap/ready invocation differs")
    evidence = inspect_events(directory / "pytest.jsonl", job_digest=digest_file(job_path))
    environment = evidence["configuration"]["environment"]
    if (
        environment["invoked_executable"] != sys.executable
        or Path(environment["executable"]).resolve() != Path(sys.executable).resolve()
    ):
        raise ValueError("pytest used a different interpreter")
    if collect_only:
        if evidence["phases"] or evidence["subtests"]:
            raise ValueError("collection executed tests")
        accounting = None
    else:
        if evidence["nodes"] != selectors or evidence["deselected"]:
            raise ValueError("actual selected node inventory differs")
        accounting = account_batch(
            selectors,
            evidence["phases"],
            child_state="PASSED",
            returncode=outcome["exit_code"],
            subtests=evidence["subtests"],
        )
        if accounting["state"] != "PASSED":
            raise ValueError("incomplete actual pytest phase accounting")
    return evidence, accounting


def execute(
    *,
    cwd,
    directory,
    native_library,
    nodes,
    collect_only,
    timeout_seconds,
    lock_fd=None,
    expected_source=None,
    expected_configuration=None,
):
    """Only a fresh single-threaded trusted coordinator may call this function."""
    validate_deadline(timeout_seconds)
    cwd, directory = cwd.resolve(), directory.absolute()
    if (
        not nodes
        or len(set(nodes)) != len(nodes)
        or any(not isinstance(node, str) or not node.startswith("tests/") for node in nodes)
    ):
        raise ValueError("nonempty exact pytest selectors required")
    if type(collect_only) is not bool:
        raise ValueError("explicit collection mode required")
    original = dict(os.environ)
    try:
        for name in SANITIZE:
            os.environ.pop(name, None)
        os.environ.update(
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1", UV_OFFLINE="1"
        )
        with _admission(cwd, lock_fd) as descriptor:
            before = source_identity(cwd, native_library)
            if expected_source is not None and before != expected_source:
                raise ValueError("inventory source changed before admitted dispatch")
            directory.mkdir(parents=True, mode=0o700, exist_ok=False)
            write_record(
                directory / "job.json",
                {
                    "nodes": nodes,
                    "collect_only": collect_only,
                    "events_path": str(directory / "pytest.jsonl"),
                },
            )
            result = run_guarded_module(
                "scripts.recovery.pytest_child",
                (str(directory / "job.json"),),
                cwd=cwd,
                directory=directory,
                lock_fd=descriptor,
                native_library=native_library,
                timeout_seconds=timeout_seconds,
                fence_path=cwd / ".git/novcheck-macos-execution.blocked",
            )
            outcome = read_json(directory / "supervision.json")
            record = {
                "schema_version": 1,
                "state": "INCOMPLETE",
                "source": before,
                "policy": POLICY,
                "platform": "darwin",
                "memory_policy": "unrestricted-no-observer",
                "selectors": nodes,
                "collect_only": collect_only,
                "timeout_seconds": timeout_seconds,
                "selected_nodes": [],
                "network_exclusions": [],
                "configuration": None,
                "accounting": None,
                "supervision": outcome,
                "command": _command(directory),
                "readiness": False,
                "formal_acceptance": False,
                "evidence": {
                    kind: {"name": name, "sha256": digest_file(directory / name)}
                    for kind, name in EVIDENCE.items()
                    if (directory / name).is_file()
                },
            }
            try:
                if source_identity(cwd, native_library) != before:
                    raise ValueError("source/environment changed during run")
                if any(outcome[key] != value for key, value in asdict(result).items()):
                    raise ValueError("supervisor outcome/receipt mismatch")
                evidence, accounting = _inspect(
                    directory,
                    cwd=cwd,
                    source=before,
                    selectors=nodes,
                    collect_only=collect_only,
                    outcome=outcome,
                    timeout_seconds=timeout_seconds,
                )
                if (
                    expected_configuration is not None
                    and evidence["configuration"] != expected_configuration
                ):
                    raise ValueError("actual pytest configuration differs from inventory")
                record.update(
                    state="COLLECTED" if collect_only else "PASSED",
                    selected_nodes=evidence["nodes"],
                    network_exclusions=evidence["deselected"],
                    configuration=evidence["configuration"],
                    accounting=accounting,
                )
            except (OSError, ValueError, TypeError, KeyError):
                record["accounting_error"] = "INCOMPLETE_OR_CHANGED_EXECUTION_EVIDENCE"
            write_record(directory / "batch.json", record)
            return record
    finally:
        os.environ.clear()
        os.environ.update(original)


def verify_receipt(path, *, cwd, native_library):
    """Reopen exact evidence and recompute accounting; do not trust stored labels."""
    record = read_json(path)
    directory = path.parent.absolute()
    # Configuration sanitization matches execute; environment values are hashed.
    original = dict(os.environ)
    try:
        for name in SANITIZE:
            os.environ.pop(name, None)
        os.environ.update(
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1", UV_OFFLINE="1"
        )
        current = source_identity(cwd, native_library)
        if record["source"] != current:
            changed = [key for key in current if record["source"].get(key) != current[key]]
            if "environment_sha256_by_name" in changed:
                old_env = record["source"]["environment_sha256_by_name"]
                new_env = current["environment_sha256_by_name"]
                changed.extend(
                    name
                    for name in old_env.keys() | new_env.keys()
                    if old_env.get(name) != new_env.get(name)
                )
            raise ValueError("receipt belongs to another source/environment: " + ",".join(changed))
    finally:
        os.environ.clear()
        os.environ.update(original)
    if record["policy"] != POLICY or record["command"] != _command(directory):
        raise ValueError("execution policy/invocation mismatch")
    if set(record["evidence"]) != set(EVIDENCE):
        raise ValueError("incomplete execution evidence")
    for kind, name in EVIDENCE.items():
        entry = record["evidence"][kind]
        artifact = directory / name
        if artifact.is_symlink() or entry != {"name": name, "sha256": digest_file(artifact)}:
            raise ValueError("execution dependency changed")
    outcome = read_json(directory / "supervision.json")
    if outcome != record["supervision"]:
        raise ValueError("supervisor receipt changed")
    evidence, accounting = _inspect(
        directory,
        cwd=cwd,
        source=record["source"],
        selectors=record["selectors"],
        collect_only=record["collect_only"],
        outcome=outcome,
        timeout_seconds=record["timeout_seconds"],
    )
    if (
        record["state"] != ("COLLECTED" if record["collect_only"] else "PASSED")
        or record["selected_nodes"] != evidence["nodes"]
        or record["network_exclusions"] != evidence["deselected"]
        or record["configuration"] != evidence["configuration"]
        or record["accounting"] != accounting
    ):
        raise ValueError("receipt differs from actual pytest evidence")
    return record


def run_batch(inventory_path, *, cwd, directory, native_library, owner, timeout_seconds):
    inventory = verify_receipt(inventory_path, cwd=cwd, native_library=native_library)
    if inventory["state"] != "COLLECTED" or (
        "tests/" not in inventory["selectors"] and owner not in inventory["selectors"]
    ):
        raise ValueError("complete owner collection required")
    nodes = [node for node in inventory["selected_nodes"] if node.split("::")[0] == owner]
    if not nodes:
        raise ValueError("owner is absent from inventory")
    return execute(
        cwd=cwd,
        directory=directory,
        native_library=native_library,
        nodes=nodes,
        collect_only=False,
        timeout_seconds=timeout_seconds,
        expected_source=inventory["source"],
        expected_configuration=inventory["configuration"],
    )


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--timeout", type=float, required=True)
    parser.add_argument("--collect", nargs="+")
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--owner")
    args = parser.parse_args()
    if args.collect:
        if args.inventory or args.owner:
            parser.error("collection does not accept inventory/owner")
        result = execute(
            cwd=Path.cwd(),
            directory=args.output,
            native_library=args.library,
            nodes=args.collect,
            collect_only=True,
            timeout_seconds=args.timeout,
        )
    else:
        if not args.inventory or not args.owner:
            parser.error("execution requires inventory and complete owner")
        result = run_batch(
            args.inventory,
            cwd=Path.cwd(),
            directory=args.output,
            native_library=args.library,
            owner=args.owner,
            timeout_seconds=args.timeout,
        )
    print(
        json.dumps(
            {
                key: result[key]
                for key in (
                    "state",
                    "selected_nodes",
                    "supervision",
                    "readiness",
                    "formal_acceptance",
                )
            }
        )
    )
    return 0 if result["state"] in {"PASSED", "COLLECTED"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
