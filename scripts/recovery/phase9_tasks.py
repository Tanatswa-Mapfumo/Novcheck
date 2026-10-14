"""Bounded, source-bound development receipts. Never formal acceptance.

Disk joins protect against missing, stale or accidentally edited evidence; an
attacker replacing the entire trusted source/receipt set is outside that claim.
Expected RED retains the actual failed child exit and never becomes GREEN.
"""

import argparse
import hashlib
import importlib.metadata
import json
import math
import os
import re
import sys
from dataclasses import asdict, fields
from pathlib import Path, PurePosixPath

from scripts.recovery.batch_evidence import (
    digest_file,
    inspect_events,
    read_json,
    verify_guard,
    verify_invocation,
    write_record,
)
from scripts.recovery.local_batches import execution_identity
from scripts.recovery.resource_guard import ResourceLimits, ResourceSample, RunReceipt, run_guarded
from scripts.recovery.sequential import account_batch

_REQUIRED = {
    "job.json",
    "pytest.events.jsonl",
    "guard.json",
    "guard.log",
    "guard.samples.jsonl",
    "source_before.json",
    "source_after.json",
    "command.json",
    "guard.launch.json",
    "guard.ready.json",
    "guard.ownership.json",
}


def _events(path):
    # Same duplicate-key protection as the existing strict evidence reader.
    from scripts.recovery.batch_evidence import _unique

    return [json.loads(line, object_pairs_hook=_unique) for line in path.read_text().splitlines()]


def _red_guard(guard, samples_path):
    if set(guard) != {field.name for field in fields(RunReceipt)}:
        raise ValueError("unexpected supervisor receipt fields")
    limits = ResourceLimits(**guard["limits"])
    if (
        guard["state"] != "FAILED"
        or type(guard["returncode"]) is not int
        or guard["returncode"] != 1
        or guard["reason"] is not None
        or guard["cleanup_complete"] is not True
        or guard["limits"] != asdict(limits)
    ):
        raise ValueError("RED setup/teardown/cleanup incomplete or supervisor failed")
    count = rss = footprint = 0
    previous = -math.inf
    for row in _events(samples_path):
        sample = ResourceSample(**row)
        if not math.isfinite(sample.monotonic_seconds) or sample.monotonic_seconds <= previous:
            raise ValueError("invalid sample chronology")
        values = (sample.rss_bytes, sample.footprint_bytes, sample.peak_footprint_bytes)
        if any(type(v) is not int or v < 0 for v in values):
            raise ValueError("invalid sample observation")
        previous = sample.monotonic_seconds
        count += 1
        rss = max(rss, sample.rss_bytes)
        footprint = max(footprint, sample.footprint_bytes, sample.peak_footprint_bytes)
    if (count, rss, footprint) != (
        guard["samples"],
        guard["peak_rss_bytes"],
        guard["peak_footprint_bytes"],
    ):
        raise ValueError("native sample/peak accounting mismatch")


def _verify_containment(root, before, command, guard):
    recipe = read_json(root / "guard.launch.json")
    ready = read_json(root / "guard.ready.json")
    owned = read_json(root / "guard.ownership.json")
    signature = hashlib.sha256(json.dumps(command["command"]).encode()).hexdigest()
    if (
        set(recipe) != {"command", "cwd", "grace_seconds", "ready_path", "status_path"}
        or recipe["command"] != command["command"]
        or recipe["cwd"] != before["repository_root"]
        or recipe["grace_seconds"] != guard["limits"]["grace_seconds"]
        or Path(recipe["ready_path"]).resolve() != root / "guard.ready.json"
        or Path(recipe["status_path"]).resolve() != root / "guard.ownership.json"
        or set(ready) != {"command_sha256", "anchor_pid", "command_pid", "subreaper_verified"}
        or set(owned)
        != {
            "command_sha256",
            "cwd",
            "anchor_pid",
            "command_pid",
            "actual_returncode",
            "cleanup_complete",
            "descendants_after_exit",
            "error",
            "subreaper_verified",
        }
        or any(type(ready[k]) is not int or ready[k] <= 0 for k in ("anchor_pid", "command_pid"))
        or any(
            owned[k] != ready[k] or type(owned[k]) is not int for k in ("anchor_pid", "command_pid")
        )
        or ready["command_sha256"] != signature
        or owned["command_sha256"] != signature
        or owned["cwd"] != recipe["cwd"]
        or ready["subreaper_verified"] is not True
        or owned["subreaper_verified"] is not True
        or type(owned["actual_returncode"]) is not int
        or owned["actual_returncode"] != guard["returncode"]
        or owned["cleanup_complete"] is not True
        or guard["cleanup_complete"] is not True
        or owned["descendants_after_exit"] is not False
        or owned["error"] is not None
    ):
        raise ValueError("native containment/command/exit evidence mismatch")


def account_task(root: Path, *, expect_red: str | None) -> dict[str, object]:
    """Reopen exact sealed job/source/configuration/phases/exit/cleanup bytes."""
    root = root.resolve()
    manifest = read_json(root / "manifest.json")
    entries = manifest["files"]
    if not _REQUIRED <= set(entries):
        raise ValueError("required evidence dependency missing")
    for name, digest in entries.items():
        rel = PurePosixPath(name)
        path = root / rel
        if (
            rel.is_absolute()
            or ".." in rel.parts
            or path.is_symlink()
            or not path.is_file()
            or not path.resolve().is_relative_to(root)
        ):
            raise ValueError("unsafe or missing evidence path")
        if digest_file(path) != digest:
            raise ValueError("evidence hash mismatch")
    job = read_json(root / "job.json")
    before = read_json(root / "source_before.json")
    after = read_json(root / "source_after.json")
    command = read_json(root / "command.json")
    guard = read_json(root / "guard.json")
    _verify_containment(root, before, command, guard)
    if before != after:
        raise ValueError("source/environment changed during task")
    if any(
        guard[key] != before[key]
        for key in ("source_tree_sha256", "source_commit", "source_diff_sha256")
    ):
        raise ValueError("supervisor source identity mismatch")
    if set(job) != {"nodes", "collect_only", "events_path"} or job["nodes"] != command["selectors"]:
        raise ValueError("job selection differs from declaration")
    if Path(job["events_path"]).resolve() != root / "pytest.events.jsonl":
        raise ValueError("foreign event path")
    expected = command["expected_nodes"]
    if not expected or len(set(expected)) != len(expected):
        raise ValueError("empty or duplicate selected inventory")
    events = _events(root / "pytest.events.jsonl")
    kinds = {
        "job",
        "configured",
        "collection",
        "session_finish",
        "phase",
        "subtest",
        "collection_nonpass",
    }
    if any(not isinstance(e, dict) or e.get("kind") not in kinds for e in events):
        raise ValueError("unknown pytest evidence event")
    by_kind = {kind: [e for e in events if e["kind"] == kind] for kind in kinds}
    if any(len(by_kind[k]) != 1 for k in ("job", "configured", "collection", "session_finish")):
        raise ValueError("incomplete job/configuration/collection/session evidence")
    config = by_kind["configured"][0]
    collected = by_kind["collection"][0]
    finish = by_kind["session_finish"][0]
    if type(finish.get("exitstatus")) is not int:
        raise ValueError("session exit must be an actual integer")
    if (
        by_kind["job"][0]["sha256"] != digest_file(root / "job.json")
        or config.get("plugin_policy") != "explicit-socket-asyncio-v1"
        or config.get("marker_policy") != "not network"
        or config.get("asyncio_mode") != "auto"
        or config["environment"] != before["environment"]
        or by_kind["collection_nonpass"]
    ):
        raise ValueError("pytest configuration/source/collection mismatch")
    if collected["nodes"] != expected:
        raise ValueError("selected node/parameter inventory mismatch")
    deselected = collected["deselected"]
    if any(e.get("network") is not True for e in deselected) or len(
        {e["nodeid"] for e in deselected}
    ) != len(deselected):
        raise ValueError("non-network or duplicate exclusion")
    async_items = collected.get("async_items")
    if not isinstance(async_items, list):
        raise ValueError("async collection handling metadata missing")
    if any(
        e["nodeid"] not in expected
        or e.get("is_coroutine") is not True
        or e.get("is_async_test") is not True
        for e in async_items
    ):
        raise ValueError("required coroutine was not handled by explicit asyncio plugin")
    if len({e["nodeid"] for e in async_items}) != len(async_items):
        raise ValueError("duplicate async item")
    verify_invocation(guard, root / "job.json", config, command["command"])
    phases = [
        {k: e[k] for k in ("nodeid", "when", "outcome", "duration")} for e in by_kind["phase"]
    ]
    subtests = [
        {k: e[k] for k in ("nodeid", "outcome", "duration", "identity")} for e in by_kind["subtest"]
    ]
    if type(finish.get("subtest_count")) is not int or finish["subtest_count"] != len(subtests):
        raise ValueError("incomplete subtest evidence")
    if type(job["collect_only"]) is not bool:
        raise ValueError("invalid job mode")
    if job["collect_only"]:
        if expect_red is not None or phases or subtests or finish["exitstatus"] != 0:
            raise ValueError("collection cannot supply execution proof")
        verify_guard(root / "guard.json", root / "guard.samples.jsonl")
        return {"outcome": "COLLECTED", "nodes": expected, "formal_acceptance": False}
    if type(job["collect_only"]) is not bool:
        raise ValueError("invalid job mode")
    collection = root / "collection"
    if not collection.is_dir() or collection.is_symlink():
        raise ValueError("precollection source evidence missing")
    # Fresh selected inventory is bound to the same source/environment, not a
    # caller declaration or a previously passing count from another checkpoint.
    if read_json(collection / "source_after.json") != before:
        raise ValueError("precollection source/environment mismatch")
    inventory = account_task(collection, expect_red=None)
    if inventory["outcome"] != "COLLECTED" or inventory["nodes"] != expected:
        raise ValueError("precollection inventory mismatch")
    precollection = [
        e for e in _events(collection / "pytest.events.jsonl") if e.get("kind") == "collection"
    ][0]
    if precollection["async_items"] != async_items:
        raise ValueError("async inventory differs from precollection")
    if expect_red is None:
        if finish["exitstatus"] != 0:
            raise ValueError("expected RED is not GREEN")
        verify_guard(root / "guard.json", root / "guard.samples.jsonl")
        evidence = inspect_events(
            root / "pytest.events.jsonl",
            job_digest=digest_file(root / "job.json"),
            expected_nodes=expected,
        )
        accounting = account_batch(
            expected,
            evidence["phases"],
            child_state=guard["state"],
            returncode=guard["returncode"],
            subtests=evidence["subtests"],
        )
        if accounting["state"] != "PASSED":
            raise ValueError("required phase/subtest did not pass")
        return {
            "outcome": "GREEN",
            "nodes": expected,
            "accounting": accounting,
            "formal_acceptance": False,
        }
    failed = [p["nodeid"] for p in phases if p["when"] == "call" and p["outcome"] == "failed"]
    if type(finish["exitstatus"]) is not int or finish["exitstatus"] != 1 or failed != [expect_red]:
        raise ValueError("RED does not match intended call failure")
    _red_guard(guard, root / "guard.samples.jsonl")
    # RED is checked directly with its actual outcomes, never relabelled PASS.
    for node in expected:
        observed = [p for p in phases if p["nodeid"] == node]
        if [p["when"] for p in observed] != ["setup", "call", "teardown"]:
            raise ValueError("RED setup/teardown/other phases incomplete")
        for p in observed:
            intended = "failed" if node == expect_red and p["when"] == "call" else "passed"
            if (
                p["outcome"] != intended
                or type(p["duration"]) not in (int, float)
                or not math.isfinite(p["duration"])
                or p["duration"] < 0
            ):
                raise ValueError("RED contains unrelated phase failure")
    if len(phases) != 3 * len(expected) or any(p["nodeid"] not in expected for p in phases):
        raise ValueError("RED foreign/duplicate phase")
    for p in subtests:
        if (
            p["nodeid"] not in expected
            or p["outcome"] != "passed"
            or type(p["duration"]) not in (int, float)
            or not math.isfinite(p["duration"])
            or p["duration"] < 0
            or not re.fullmatch(r"[0-9a-f]{64}", p["identity"])
        ):
            raise ValueError("RED unrelated/incomplete subtest")
    log = (root / "guard.log").read_text()
    failure_types = re.findall(r"^E\s+([A-Za-z_][\w.]*)(?::|$)", log, re.MULTILINE)
    if not failure_types or any(
        t.rsplit(".", 1)[-1] not in {"AssertionError", "Failed"} for t in failure_types
    ):
        raise ValueError("RED is not the intended assertion invariant")
    return {
        "outcome": "EXPECTED_RED",
        "nodes": expected,
        "failed_call": expect_red,
        "actual_returncode": guard["returncode"],
        "phases": phases,
        "formal_acceptance": False,
    }


def _snapshot(cwd, python):
    identity, tree, _ = execution_identity(cwd, python)
    import subprocess

    names = (
        subprocess.check_output(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=cwd
        )
        .decode()
        .split("\0")
    )
    files = {
        n: {
            "sha256": digest_file(cwd / n),
            "mode": (cwd / n).stat().st_mode & 0o7777,
            "bytes": (cwd / n).stat().st_size,
        }
        for n in sorted(set(names) - {""})
    }

    def git(*args):
        return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=cwd)

    return {
        "repository_root": str(cwd.resolve()),
        "source_identity": identity,
        "source_tree_sha256": tree,
        "files": files,
        "source_commit": git("rev-parse", "HEAD").decode().strip(),
        "source_diff_sha256": hashlib.sha256(git("diff", "HEAD", "--binary")).hexdigest(),
        "environment": {
            "python": sys.version,
            "executable": str(Path(sys.executable).resolve()),
            "invoked_executable": str(python.absolute()),
            "packages": sorted(
                [d.metadata["Name"], d.version] for d in importlib.metadata.distributions()
            ),
        },
    }


def _seal(root):
    write_record(
        root / "manifest.json",
        {
            "files": {
                str(p.relative_to(root)): digest_file(p)
                for p in root.rglob("*")
                if p.is_file() and p != root / "manifest.json"
            }
        },
    )


def _dispatch(root, cwd, python, selectors, collect_only, timeout, expected=None, *, reserve=True):
    if reserve:
        root.mkdir(parents=True, exist_ok=False, mode=0o700)
    before = _snapshot(cwd, python)
    write_record(root / "source_before.json", before)
    job = root / "job.json"
    events = root / "pytest.events.jsonl"
    write_record(
        job,
        {"nodes": selectors, "collect_only": collect_only, "events_path": str(events.resolve())},
    )
    command = (
        str(python.absolute()),
        "-B",
        "-m",
        "scripts.recovery.pytest_child",
        str(job.resolve()),
    )
    receipt = run_guarded(
        command, cwd=cwd, limits=ResourceLimits(timeout_seconds=timeout), output=root / "guard.json"
    )
    after = _snapshot(cwd, python)
    write_record(root / "source_after.json", after)
    collected = (
        [e for e in _events(events) if e.get("kind") == "collection"] if events.exists() else []
    )
    inventory = (
        expected if expected is not None else (collected[0]["nodes"] if len(collected) == 1 else [])
    )
    write_record(
        root / "command.json",
        {"command": list(command), "selectors": selectors, "expected_nodes": inventory},
    )
    _seal(root)
    return receipt, inventory


def run_task(
    root: Path,
    *,
    selectors: list[str],
    timeout: float,
    collect_only: bool = False,
    expect_red: str | None = None,
) -> dict[str, object]:
    """Finite sequential collection then execution, each under the common-Git lock."""
    if (
        not math.isfinite(timeout)
        or timeout <= 0
        or not selectors
        or len(set(selectors)) != len(selectors)
    ):
        raise ValueError("finite timeout and nonempty unique selection required")
    cwd = Path.cwd()
    python = cwd / ".venv/bin/python"
    if not python.is_file() or Path(sys.executable).absolute() != python.absolute():
        raise ValueError("fresh worktree interpreter required")
    for s in selectors:
        file = s.split("::", 1)[0]
        rel = PurePosixPath(file)
        if not file.startswith("tests/") or ".." in rel.parts or not (cwd / rel).is_file():
            raise ValueError("exact repository tests/file or node selectors required")
    if collect_only and expect_red is not None:
        raise ValueError("collection cannot be RED")
    if root.exists():
        raise FileExistsError(root)
    original = dict(os.environ)
    for key in (
        "PYTEST_ADDOPTS",
        "PYTEST_PLUGINS",
        "PYTHONPATH",
        "PYTEST_CURRENT_TEST",
        "NODE_OPTIONS",
    ):
        os.environ.pop(key, None)
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        if collect_only:
            _dispatch(root, cwd, python, selectors, True, timeout)
            result = account_task(root, expect_red=None)
        else:
            # Collection root is separate immutable evidence, never execution PASS.
            root.mkdir(parents=True, exist_ok=False, mode=0o700)
            _, nodes = _dispatch(root / "collection", cwd, python, selectors, True, timeout)
            account_task(root / "collection", expect_red=None)
            if expect_red is not None and expect_red not in nodes:
                raise ValueError("expected RED node not selected")
            # Main receipt uses the root specified by the approved CLI.
            # It has only the already-created collection child until this point.
            _dispatch(root, cwd, python, selectors, False, timeout, nodes, reserve=False)
            result = account_task(root, expect_red=expect_red)
        write_record(root / "accounting.json", result)
        return result
    finally:
        os.environ.clear()
        os.environ.update(original)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--timeout", type=float, required=True)
    parser.add_argument("--collect-only", action="store_true")
    parser.add_argument("--expect-red")
    parser.add_argument("selectors", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    selectors = args.selectors[1:] if args.selectors[:1] == ["--"] else args.selectors
    try:
        result = run_task(
            args.root,
            selectors=selectors,
            timeout=args.timeout,
            collect_only=args.collect_only,
            expect_red=args.expect_red,
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(
            json.dumps(
                {
                    "outcome": "INCOMPLETE",
                    "reason": type(exc).__name__,
                    "detail": str(exc),
                    "formal_acceptance": False,
                }
            )
        )
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0 if result["outcome"] in {"GREEN", "COLLECTED"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
