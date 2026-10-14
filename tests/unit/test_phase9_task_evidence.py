"""Task accountant controls; synthetic format fixtures never certify execution."""

import hashlib
import json
import sys
from dataclasses import asdict
from pathlib import Path

import pytest

from scripts.recovery.batch_evidence import digest_file, write_record
from scripts.recovery.resource_guard import ResourceLimits, RunReceipt

NODE = "tests/unit/example.py::test_contract"


def seal(root):
    files = {
        str(p.relative_to(root)): digest_file(p)
        for p in root.rglob("*")
        if p.is_file() and p != root / "manifest.json"
    }
    (root / "manifest.json").write_text(json.dumps({"files": files}) + "\n")


def write_receipt(path: Path, *, red: bool) -> Path:
    """Synthetic complete policy-v3 disk format; no live verification claim."""
    root = path / "synthetic-format"
    root.mkdir()
    job = root / "job.json"
    events = root / "pytest.events.jsonl"
    write_record(job, {"nodes": [NODE], "collect_only": False, "events_path": str(events)})
    command = [sys.executable, "-B", "-m", "scripts.recovery.pytest_child", str(job.resolve())]
    source = {
        "repository_root": str(Path.cwd().resolve()),
        "source_identity": "a" * 64,
        "source_tree_sha256": "b" * 64,
        "source_commit": "synthetic-source-never-executed",
        "source_diff_sha256": "d" * 64,
        "files": {},
        "environment": {"invoked_executable": sys.executable, "packages": []},
    }
    write_record(root / "source_before.json", source)
    write_record(root / "source_after.json", source)
    write_record(
        root / "command.json", {"command": command, "selectors": [NODE], "expected_nodes": [NODE]}
    )
    config = {
        "kind": "configured",
        "environment": source["environment"],
        "plugin_policy": "explicit-socket-asyncio-v1",
        "marker_policy": "not network",
        "asyncio_mode": "auto",
    }
    records = [
        {"kind": "job", "sha256": digest_file(job)},
        config,
        {
            "kind": "collection",
            "nodes": [NODE],
            "deselected": [],
            "async_items": [],
            "import_collection_seconds": 0.1,
        },
        *[
            {
                "kind": "phase",
                "nodeid": NODE,
                "when": when,
                "duration": 0.1,
                "outcome": "failed" if red and when == "call" else "passed",
            }
            for when in ("setup", "call", "teardown")
        ],
        {
            "kind": "session_finish",
            "exitstatus": 1 if red else 0,
            "subtest_count": 0,
            "elapsed_seconds": 0.4,
        },
    ]
    events.write_text("".join(json.dumps(row) + "\n" for row in records))
    receipt = RunReceipt(
        state="FAILED" if red else "PASSED",
        reason=None,
        returncode=1 if red else 0,
        elapsed_seconds=0.4,
        peak_rss_bytes=0,
        peak_footprint_bytes=0,
        samples=0,
        command_sha256=hashlib.sha256(json.dumps(command).encode()).hexdigest(),
        source_commit=source["source_commit"],
        source_diff_sha256=source["source_diff_sha256"],
        source_tree_sha256=source["source_tree_sha256"],
        cleanup_complete=True,
        limits=ResourceLimits(timeout_seconds=120),
    )
    write_record(root / "guard.json", asdict(receipt))
    (root / "guard.log").write_text("synthetic format only\nE AssertionError: missing invariant\n")
    (root / "guard.samples.jsonl").write_text("")
    # Complete separate precollection envelope, still explicitly synthetic.
    collection = root / "collection"
    collection.mkdir()
    for name in ("source_before.json", "source_after.json"):
        (collection / name).write_bytes((root / name).read_bytes())
    coljob = collection / "job.json"
    colevents = collection / "pytest.events.jsonl"
    write_record(coljob, {"nodes": [NODE], "collect_only": True, "events_path": str(colevents)})
    colcommand = [
        sys.executable,
        "-B",
        "-m",
        "scripts.recovery.pytest_child",
        str(coljob.resolve()),
    ]
    write_record(
        collection / "command.json",
        {"command": colcommand, "selectors": [NODE], "expected_nodes": [NODE]},
    )
    colrecords = [
        {"kind": "job", "sha256": digest_file(coljob)},
        config,
        dict(records[2]),
        {"kind": "session_finish", "exitstatus": 0, "subtest_count": 0, "elapsed_seconds": 0.1},
    ]
    colevents.write_text("".join(json.dumps(row) + "\n" for row in colrecords))
    colguard = asdict(receipt)
    colguard.update(
        state="PASSED",
        returncode=0,
        command_sha256=hashlib.sha256(json.dumps(colcommand).encode()).hexdigest(),
    )
    write_record(collection / "guard.json", colguard)
    (collection / "guard.log").write_text("synthetic collection only\n")
    (collection / "guard.samples.jsonl").write_text("")
    for packet, cmd, exit_code in ((root, command, 1 if red else 0), (collection, colcommand, 0)):
        signature = hashlib.sha256(json.dumps(cmd).encode()).hexdigest()
        write_record(
            packet / "guard.launch.json",
            {
                "command": cmd,
                "cwd": source["repository_root"],
                "grace_seconds": 0.5,
                "ready_path": str(packet / "guard.ready.json"),
                "status_path": str(packet / "guard.ownership.json"),
            },
        )
        write_record(
            packet / "guard.ready.json",
            {
                "command_sha256": signature,
                "anchor_pid": 101,
                "command_pid": 102,
                "subreaper_verified": True,
            },
        )
        write_record(
            packet / "guard.ownership.json",
            {
                "command_sha256": signature,
                "cwd": source["repository_root"],
                "anchor_pid": 101,
                "command_pid": 102,
                "actual_returncode": exit_code,
                "cleanup_complete": True,
                "descendants_after_exit": False,
                "error": None,
                "subreaper_verified": True,
            },
        )
    seal(collection)
    seal(root)
    return root


def write_red_receipt(path: Path) -> Path:
    return write_receipt(path, red=True)


def test_red_receipt_cannot_be_read_as_green(tmp_path):
    from scripts.recovery.phase9_tasks import account_task

    root = write_red_receipt(tmp_path)
    with pytest.raises(ValueError, match="expected RED is not GREEN"):
        account_task(root, expect_red=None)
    result = account_task(root, expect_red=NODE)
    assert result["outcome"] == "EXPECTED_RED"
    assert result["formal_acceptance"] is False


def test_complete_green_is_not_formal_acceptance(tmp_path):
    from scripts.recovery.phase9_tasks import account_task

    root = write_receipt(tmp_path, red=False)
    result = account_task(root, expect_red=None)
    assert result["outcome"] == "GREEN"
    assert result["formal_acceptance"] is False
    assert result["nodes"] == [NODE]
    with pytest.raises(ValueError, match="RED does not match"):
        account_task(root, expect_red=NODE)


@pytest.mark.parametrize(
    "damage",
    [
        "setup",
        "teardown",
        "unknown_exit",
        "cleanup",
        "source",
        "command",
        "job",
        "inventory",
        "mode",
        "plugin",
        "skip",
        "xfailed",
        "duplicate_phase",
        "subtest",
        "coroutine",
        "collection_error",
        "foreign_red",
    ],
)
def test_incomplete_or_incoherent_evidence_cannot_pass(tmp_path, damage):
    from scripts.recovery.phase9_tasks import account_task

    root = write_red_receipt(tmp_path)
    guard_path = root / "guard.json"
    guard = json.loads(guard_path.read_text())
    events_path = root / "pytest.events.jsonl"
    events = [json.loads(line) for line in events_path.read_text().splitlines()]
    if damage in {"setup", "teardown"}:
        events = [e for e in events if not (e["kind"] == "phase" and e["when"] == damage)]
    elif damage == "unknown_exit":
        guard["returncode"] = None
    elif damage == "cleanup":
        guard["cleanup_complete"] = False
    elif damage == "source":
        p = root / "source_after.json"
        value = json.loads(p.read_text())
        value["source_tree_sha256"] = "c" * 64
        p.write_text(json.dumps(value))
    elif damage == "command":
        guard["command_sha256"] = "c" * 64
    elif damage == "job":
        p = root / "job.json"
        value = json.loads(p.read_text())
        value["nodes"] = ["tests/unit/foreign.py::test_other"]
        p.write_text(json.dumps(value))
    elif damage == "inventory":
        events[2]["nodes"] = ["tests/unit/foreign.py::test_other"]
    elif damage == "mode":
        events[1]["asyncio_mode"] = "strict"
    elif damage == "plugin":
        events[1]["plugin_policy"] = "autoload"
    elif damage in {"skip", "xfailed"}:
        events[4]["outcome"] = "skipped" if damage == "skip" else "xfailed"
    elif damage == "duplicate_phase":
        events.insert(-1, dict(events[4]))
    elif damage == "subtest":
        events[-1]["subtest_count"] = 1
    elif damage == "coroutine":
        events[2]["async_items"] = [{"nodeid": NODE, "is_coroutine": True, "is_async_test": False}]
    elif damage == "collection_error":
        events.insert(3, {"kind": "collection_nonpass", "nodeid": NODE, "outcome": "failed"})
    else:
        for e in events:
            if e["kind"] == "phase":
                e["nodeid"] = "tests/foreign.py::test_other"
    guard_path.write_text(json.dumps(guard))
    events_path.write_text("".join(json.dumps(e) + "\n" for e in events))
    seal(root)  # Coherent updated file checksums alone must not grant correctness.
    with pytest.raises(ValueError):
        account_task(root, expect_red=NODE)


@pytest.mark.parametrize(
    "file",
    [
        "job.json",
        "guard.json",
        "pytest.events.jsonl",
        "guard.log",
        "guard.samples.jsonl",
        "source_before.json",
        "command.json",
    ],
)
def test_changed_sealed_dependency_is_rejected(tmp_path, file):
    from scripts.recovery.phase9_tasks import account_task

    root = write_receipt(tmp_path, red=False)
    with (root / file).open("a") as stream:
        stream.write("unaccounted alteration\n")
    with pytest.raises(ValueError, match="evidence hash"):
        account_task(root, expect_red=None)


@pytest.mark.asyncio
async def test_awaited_async_control(tmp_path):
    import asyncio

    marker = tmp_path / "awaited"
    await asyncio.sleep(0)
    marker.write_text("actual awaited effect")
    assert marker.read_text() == "actual awaited effect"


def test_precollection_from_other_source_cannot_authorise_execution(tmp_path):
    from scripts.recovery.phase9_tasks import account_task

    root = write_receipt(tmp_path, red=False)
    assert account_task(root, expect_red=None)["outcome"] == "GREEN"
    collection = root / "collection"
    for name in ("source_before.json", "source_after.json", "guard.json"):
        path = collection / name
        value = json.loads(path.read_text())
        value["source_tree_sha256"] = "c" * 64
        path.write_text(json.dumps(value))
    seal(collection)
    seal(root)
    with pytest.raises(ValueError, match="precollection source"):
        account_task(root, expect_red=None)


def test_boolean_session_exit_is_not_integer_success(tmp_path):
    from scripts.recovery.phase9_tasks import account_task

    root = write_receipt(tmp_path, red=False)
    assert account_task(root, expect_red=None)["outcome"] == "GREEN"
    path = root / "pytest.events.jsonl"
    events = [json.loads(line) for line in path.read_text().splitlines()]
    events[-1]["exitstatus"] = False
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    seal(root)
    with pytest.raises(ValueError, match="session exit"):
        account_task(root, expect_red=None)


@pytest.mark.parametrize(
    "error", ["ImportError", "ModuleNotFoundError", "TypeError", "ValidationError", "ValueError"]
)
def test_incidental_call_error_cannot_supply_intended_red(tmp_path, error):
    from scripts.recovery.phase9_tasks import account_task

    root = write_red_receipt(tmp_path)
    (root / "guard.log").write_text(f"synthetic format only\nE {error}: incidental error\n")
    seal(root)
    with pytest.raises(ValueError, match="intended assertion"):
        account_task(root, expect_red=NODE)


def test_exception_names_in_test_source_do_not_override_assertion_failure(tmp_path):
    from scripts.recovery.phase9_tasks import account_task

    root = write_red_receipt(tmp_path)
    (root / "guard.log").write_text(
        "synthetic format only\n    from pydantic import ValidationError\n"
        "    with pytest.raises(ValidationError):\nE Failed: DID NOT RAISE ValidationError\n"
    )
    seal(root)
    assert account_task(root, expect_red=NODE)["outcome"] == "EXPECTED_RED"


def test_execution_cannot_erase_precollected_coroutine_inventory(tmp_path):
    from scripts.recovery.phase9_tasks import account_task

    root = write_receipt(tmp_path, red=False)
    for directory in (root, root / "collection"):
        path = directory / "pytest.events.jsonl"
        events = [json.loads(line) for line in path.read_text().splitlines()]
        events[2]["async_items"] = [{"nodeid": NODE, "is_coroutine": True, "is_async_test": True}]
        path.write_text("".join(json.dumps(e) + "\n" for e in events))
    seal(root / "collection")
    seal(root)
    assert account_task(root, expect_red=None)["outcome"] == "GREEN"
    path = root / "pytest.events.jsonl"
    events = [json.loads(line) for line in path.read_text().splitlines()]
    events[2]["async_items"] = []
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    seal(root)
    with pytest.raises(ValueError, match="async inventory"):
        account_task(root, expect_red=None)


@pytest.mark.parametrize("value", ["true", "", 0, 1, None, [], {}])
def test_truthy_nonboolean_job_is_not_collection(tmp_path, value):
    from scripts.recovery.phase9_tasks import account_task

    root = write_receipt(tmp_path, red=False) / "collection"
    assert account_task(root, expect_red=None)["outcome"] == "COLLECTED"
    path = root / "job.json"
    job = json.loads(path.read_text())
    job["collect_only"] = value
    path.write_text(json.dumps(job))
    path = root / "pytest.events.jsonl"
    events = [json.loads(line) for line in path.read_text().splitlines()]
    events[0]["sha256"] = digest_file(root / "job.json")
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    seal(root)
    with pytest.raises(ValueError, match="job mode"):
        account_task(root, expect_red=None)


@pytest.mark.parametrize(
    "damage", ["exit", "command", "anchor", "child", "drain", "error", "subreaper"]
)
def test_native_containment_receipt_must_join_declared_command_and_exit(tmp_path, damage):
    from scripts.recovery.phase9_tasks import account_task

    root = write_receipt(tmp_path, red=False)
    assert account_task(root, expect_red=None)["outcome"] == "GREEN"
    path = root / "guard.ownership.json"
    value = json.loads(path.read_text())
    key, replacement = {
        "exit": ("actual_returncode", 7),
        "command": ("command_sha256", "f" * 64),
        "anchor": ("anchor_pid", 103),
        "child": ("command_pid", 104),
        "drain": ("cleanup_complete", False),
        "error": ("error", "UNPROVED_DRAIN"),
        "subreaper": ("subreaper_verified", False),
    }[damage]
    value[key] = replacement
    path.write_text(json.dumps(value) + "\n")
    seal(root)
    with pytest.raises(ValueError, match="containment"):
        account_task(root, expect_red=None)
