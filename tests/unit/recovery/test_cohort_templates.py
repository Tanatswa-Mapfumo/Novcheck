"""Original program bytes are selected from pinned producers, never returned text."""

import ast
import importlib
from pathlib import Path

import pytest


def templates():
    try:
        return importlib.import_module("scripts.recovery.test_cohort.original_templates")
    except ModuleNotFoundError as exc:
        pytest.fail(f"missing original source producer: {exc.name}")


def test_actual_batch_report_owner_keeps_report_allowance_without_expanding_mechanical_owners():
    module = templates()
    assert module.owner_allowance("tests/integration/test_batch_report_identity.py") == (1800, 30)
    assert module.owner_allowance("tests/unit/reporting/test_bundle_identity.py") == (1800, 30)
    assert module.owner_allowance("tests/unit/reporting/test_record_projection_policy.py") == (
        1800,
        30,
    )
    for owner in (module.GUARD, module.SUPERVISION, module.WORKER, module.HOST_QUALIFICATION):
        assert module.owner_allowance(owner) == (300, 10)
    with pytest.raises(ValueError):
        module.owner_allowance("tests/unit/reporting/unregistered.py")


@pytest.mark.parametrize(
    "kind,name,ids",
    [
        ("batch-report-build", "_NATIVE_BUILD", ("assessment", "adjudication")),
        ("batch-report-reload", "_NATIVE_RELOAD", ("assessment", "report", "adjudication")),
    ],
)
def test_batch_report_producer_uses_only_pinned_literal_and_confined_arguments(
    tmp_path, kind, name, ids
):
    module = templates()
    root = Path.cwd()
    program = literal(root, "tests/integration/test_batch_report_identity.py", name)
    argv = (
        "/owned/runtime/bin/python",
        "-B",
        "-c",
        program,
        str(tmp_path / "native.sqlite3"),
        *ids,
    )
    template, slots = module.match_original_argv(
        argv, root=root, evidence=tmp_path, guard=tmp_path / "guard.dylib"
    )
    assert template == "original-source-v1" and slots["command_kind"] == kind
    role, actual = module.render_original(
        slots,
        executable=Path(argv[0]),
        root=root,
        evidence=tmp_path,
        guard=tmp_path / "guard.dylib",
    )
    assert role.value == 3 and actual == argv
    for altered in [
        (*argv[:3], program + "\nprint('injected')", *argv[4:]),
        (*argv[:4], "/outside", *ids),
        (*argv, "extra"),
    ]:
        with pytest.raises(ValueError):
            module.match_original_argv(
                altered, root=root, evidence=tmp_path, guard=tmp_path / "guard.dylib"
            )


def literal(root, path, name):
    tree = ast.parse((root / path).read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(name)


def test_original_report_program_and_slots_are_recomputed_without_rewriting(tmp_path):
    module = templates()
    root = Path.cwd()
    program = literal(root, "tests/unit/reporting/test_bundle_identity.py", "_NATIVE_BUILD")
    argv = ("/owned/runtime/bin/python", "-B", "-c", program, str(tmp_path))
    template, slots = module.match_original_argv(
        argv, root=root, evidence=tmp_path, guard=tmp_path / "guard.dylib"
    )
    assert template == "original-source-v1"
    role, actual = module.render_original(
        slots,
        executable=Path(argv[0]),
        root=root,
        evidence=tmp_path,
        guard=tmp_path / "guard.dylib",
    )
    assert role.value == 3 and actual == argv
    with pytest.raises(ValueError):
        module.match_original_argv(
            (*argv[:3], program + "\nprint('injected')", argv[4]),
            root=root,
            evidence=tmp_path,
            guard=tmp_path / "guard.dylib",
        )


def test_unregistered_program_slots_and_path_escape_are_rejected(tmp_path):
    module = templates()
    with pytest.raises(ValueError):
        module.render_original(
            {
                "command_kind": "report-build",
                "arguments": [str(tmp_path)],
                "source": "print('injected')",
            },
            executable=Path("/owned/python"),
            root=Path.cwd(),
            evidence=tmp_path,
            guard=tmp_path / "guard.dylib",
        )
    program = literal(Path.cwd(), "tests/unit/reporting/test_bundle_identity.py", "_NATIVE_BUILD")
    with pytest.raises(ValueError):
        module.match_original_argv(
            ("/owned/python", "-B", "-c", program, "/outside"),
            root=Path.cwd(),
            evidence=tmp_path,
            guard=tmp_path / "guard.dylib",
        )


@pytest.mark.parametrize(
    "operation",
    [
        "os.fork()",
        "os.execv(sys.executable,[sys.executable,'-c','pass'])",
        "os.posix_spawn(sys.executable,[sys.executable,'-c','pass'],{})",
    ],
)
def test_guard_try_block_producer_preserves_actual_original_program(
    tmp_path, monkeypatch, operation
):
    import sys
    from types import SimpleNamespace

    from tests.unit.web import test_macos_guard as original

    actual = []

    def capture(args, **kwargs):
        actual.append(tuple(args))
        return SimpleNamespace(returncode=0, stdout="NATIVE_OPERATION_DENIED\n", stderr="")

    monkeypatch.setattr(original.subprocess, "run", capture)
    guard = tmp_path / "guard.dylib"
    original.test_native_policy_denies_fork_exec_and_posix_spawn(guard, operation)
    producer, slots = templates().match_original_argv(
        actual[0], root=Path.cwd(), evidence=tmp_path, guard=guard
    )
    role, reproduced = templates().render_original(
        slots, executable=Path(sys.executable), root=Path.cwd(), evidence=tmp_path, guard=guard
    )
    assert producer == "original-source-v1" and role.value == 4 and reproduced == actual[0]


def test_fork_exec_fixture_child_cannot_truncate_parent_evidence(tmp_path, monkeypatch):
    import os
    import sys

    from scripts.recovery.test_cohort.templates import render_child

    marker = tmp_path / "parent.marker"
    _, _, argv = render_child(
        "canary-child-v1",
        {"marker": str(marker), "mode": "fork-exec", "delay_ms": 0},
        executable=Path(sys.executable),
        evidence_root=tmp_path,
    )

    def stop_exec(*args, **kwargs):
        raise RuntimeError("simulated exec boundary")

    monkeypatch.setattr(os, "fork", lambda: 0)
    monkeypatch.setattr(os, "setsid", lambda: None)
    monkeypatch.setattr(os, "execve", stop_exec)
    with pytest.raises(RuntimeError, match="simulated exec boundary"):
        exec(argv[-1], {})
    assert not marker.exists(), "forked child must not truncate the parent's durable marker"
