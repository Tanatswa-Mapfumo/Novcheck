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
