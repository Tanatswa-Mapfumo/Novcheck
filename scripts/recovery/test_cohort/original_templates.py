"""Closed original source producers. Only pinned AST literals/f-strings are evaluated.

The source files are repository code already authorized by the owner, never
retrieved evidence or model output. Slots select constants and paths, not code.
"""

import ast
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from scripts.recovery.test_cohort.models import OriginalCommandSlotsV1, Role

GUARD = "tests/unit/web/test_macos_guard.py"
SUPERVISION = "tests/unit/web/test_macos_supervision.py"
WORKER = "tests/unit/web/test_macos_live_worker.py"
BUNDLE = "tests/unit/reporting/test_bundle_identity.py"
PROJECTION = "tests/unit/reporting/test_record_projection_policy.py"
HOST_QUALIFICATION = "tests/integration/test_local_cohort_qualification.py"
BATCH_REPORT = "tests/integration/test_batch_report_identity.py"
BUDGET_FAILURE = "tests/integration/test_private_alpha_budget_failure.py"
OWNERS = (
    GUARD,
    SUPERVISION,
    WORKER,
    BUNDLE,
    PROJECTION,
    HOST_QUALIFICATION,
    BATCH_REPORT,
    BUDGET_FAILURE,
)


def owner_allowance(owner: str) -> tuple[int, int]:
    """Closed complete-owner outer/cleanup allocation, never an operation deadline."""
    if owner not in OWNERS:
        raise ValueError("unregistered owner has no execution allowance")
    return (1800, 30) if owner in {BUNDLE, PROJECTION, BATCH_REPORT} else (300, 10)


def _tree(root: Path, path: str) -> ast.Module:
    return ast.parse((root / path).read_text())


def _function(root: Path, path: str, name: str) -> ast.FunctionDef:
    return next(
        node
        for node in _tree(root, path).body
        if isinstance(node, ast.FunctionDef) and node.name == name
    )


def _assignment(nodes: list[ast.stmt], name: str) -> ast.expr:
    for node in nodes:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return node.value
    raise ValueError("pinned source producer no longer has its reviewed assignment")


def _evaluate(expression: ast.expr, **slots: Any) -> str:
    if not isinstance(expression, (ast.Constant, ast.JoinedStr)):
        raise ValueError("only reviewed source literals/f-strings are producers")
    value = eval(
        compile(ast.Expression(expression), "<pinned-test-producer>", "eval"),
        {"__builtins__": {"str": str}},
        slots,
    )
    if not isinstance(value, str):
        raise ValueError("source producer did not yield program bytes")
    return value


def _constant(root: Path, owner: str, name: str) -> str:
    return _evaluate(_assignment(_tree(root, owner).body, name))


def _prefixes(root: Path) -> tuple[str, ...]:
    values = [""]
    for node in ast.walk(_tree(root, SUPERVISION)):
        if isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if (
                "prefix" in names
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            ):
                values.append(node.value.value)
            if "prefixes" in names and isinstance(node.value, ast.Dict):
                values.extend(str(ast.literal_eval(value)) for value in node.value.values)
        if (
            isinstance(node, ast.keyword)
            and node.arg == "prefix"
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            values.append(node.value.value)
    return tuple(dict.fromkeys(values))


def _confined(value: str | Path, evidence: Path) -> Path:
    path = Path(value)
    if (
        not path.is_absolute()
        or path.is_symlink()
        or not path.resolve().is_relative_to(evidence.resolve())
    ):
        raise ValueError("original command path escapes owned test evidence")
    return path


def _exact_slots(slots: OriginalCommandSlotsV1, fields: set[str]) -> None:
    present = {key for key, value in slots.model_dump().items() if value not in (None, ())}
    if present != {"command_kind", *fields}:
        raise ValueError("unregistered original command slot set")


def render_original(
    value: object, *, executable: Path, root: Path, evidence: Path, guard: Path
) -> tuple[Role, tuple[str, ...]]:
    slots = OriginalCommandSlotsV1.model_validate(value)
    kind, arguments = slots.command_kind, slots.arguments
    if kind in {
        "report-build",
        "report-reload",
        "batch-report-build",
        "batch-report-reload",
        "projection",
    }:
        _exact_slots(slots, set() if kind == "projection" else {"arguments"})
        if kind == "projection":
            script = _constant(root, PROJECTION, "_CHILD")
        else:
            expected_count = {
                "report-build": 1,
                "report-reload": 4,
                "batch-report-build": 3,
                "batch-report-reload": 4,
            }[kind]
            if len(arguments) != expected_count:
                raise ValueError("unregistered report argument shape")
            _confined(arguments[0], evidence)
            if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", token) for token in arguments[1:]):
                raise ValueError("invalid persisted report identifier slot")
            script = _constant(
                root,
                BATCH_REPORT if kind.startswith("batch-report-") else BUNDLE,
                "_NATIVE_BUILD" if kind.endswith("-build") else "_NATIVE_RELOAD",
            )
        return Role.REPORT_LEAF, (str(executable), "-B", "-c", script, *arguments)
    if kind == "guard":
        _exact_slots(
            slots, {"variant"} if slots.variant == "invalid-lease" else {"variant", "descriptor"}
        )
        if slots.variant == "invalid-lease":
            script = _evaluate(
                _assignment(
                    _function(root, GUARD, "test_invalid_lease_fails_before_guard_ready").body,
                    "code",
                ),
                library=guard,
            )
        else:
            if slots.variant == "held-gil":
                calls = [
                    node
                    for node in ast.walk(
                        _function(
                            root, GUARD, "test_parent_lease_ends_work_while_python_holds_the_gil"
                        )
                    )
                    if isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "child_program"
                ]
                body = str(ast.literal_eval(calls[0].args[2]))
            else:
                operation = {
                    "fork": "os.fork()",
                    "exec": "os.execv(sys.executable,[sys.executable,'-c','pass'])",
                    "spawn": "os.posix_spawn(sys.executable,[sys.executable,'-c','pass'],{})",
                }.get(str(slots.variant))
                if operation is None:
                    raise ValueError("unregistered guard operation")
                function = _function(
                    root, GUARD, "test_native_policy_denies_fork_exec_and_posix_spawn"
                )
                protected = [node for node in function.body if isinstance(node, ast.Try)]
                if len(protected) != 1:
                    raise ValueError("original guard producer's descriptor cleanup shape changed")
                body = _evaluate(_assignment(protected[0].body, "body"), operation=operation)
            producer = _function(root, GUARD, "child_program")
            expression = next(node.value for node in producer.body if isinstance(node, ast.Return))
            if expression is None:
                raise ValueError("missing guard producer")
            script = _evaluate(expression, library=guard, descriptor=slots.descriptor, body=body)
        return Role.GUARD_PROBE, (str(executable), "-I", "-c", script)
    if kind == "supervisor":
        _exact_slots(slots, {"directory", "prefix_id", "timeout"})
        if slots.directory is None or slots.prefix_id is None or slots.timeout not in (1, 5):
            raise ValueError("invalid supervisor slots")
        directory = _confined(slots.directory, evidence)
        prefixes = _prefixes(root)
        if slots.prefix_id >= len(prefixes):
            raise ValueError("unregistered prefix selector")
        script = _evaluate(
            _assignment(_function(root, SUPERVISION, "recipe").body, "script"),
            directory=directory,
            job=directory / "job.json",
            ROOT=root,
            library=guard,
            timeout=slots.timeout,
            prefix=prefixes[slots.prefix_id],
        )
        return Role.GUARD_PROBE, (str(executable), "-I", "-c", script)
    if kind == "live-worker":
        _exact_slots(slots, {"directory"})
        if slots.directory is None:
            raise ValueError("missing live worker directory")
        directory = _confined(slots.directory, evidence)
        script = _evaluate(
            _assignment(
                _function(
                    root, WORKER, "test_actual_guarded_worker_fails_closed_on_missing_configuration"
                ).body,
                "script",
            ),
            tmp_path=directory.parent,
            directory=directory,
            ROOT=root,
            library=guard,
        )
        return Role.GUARD_PROBE, (str(executable), "-I", "-B", "-c", script)
    if kind == "direct-negative":
        _exact_slots(slots, set())
        return Role.DIRECT_WORKER_NEGATIVE, (
            str(executable),
            "-I",
            "-B",
            "-m",
            "novelty_harness.web.worker",
        )
    if kind in {"launch-supervisor", "budget-launch-supervisor"}:
        _exact_slots(slots, {"arguments", "artifact_sha256"})
        if len(arguments) != 4 or not arguments[1].isdigit() or int(arguments[1]) < 3:
            raise ValueError("invalid fixed production launch arguments")
        directory, config = _confined(arguments[0], evidence), _confined(arguments[2], evidence)
        if (
            Path(arguments[3]) != guard
            or hashlib.sha256(config.read_bytes()).hexdigest() != slots.artifact_sha256
        ):
            raise ValueError("production launch config/guard differs")
        if kind == "budget-launch-supervisor":
            from scripts.recovery.test_cohort.budget_failure import verify_budget_authority

            authority = verify_budget_authority(evidence, config=config)
            if authority["job_id"] != directory.name:
                raise ValueError("typed-budget launch differs from its exact owned job")
        else:
            from scripts.recovery.test_cohort.neutral import verify_neutral_authority

            verify_neutral_authority(evidence, config=config)
        # The exact unchanged create_launcher producer must still name this module.
        source = _function(root, "src/novelty_harness/web/launch.py", "create_launcher")
        if "novelty_harness.web.launch" not in {
            n.value
            for n in ast.walk(source)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        }:
            raise ValueError("original production launch producer changed")
        return Role.GUARD_PROBE, (
            str(executable),
            "-I",
            "-B",
            "-m",
            "novelty_harness.web.launch",
            str(directory),
            *arguments[1:],
        )
    if kind in {"production-child", "budget-production-child", "pytest-controller"}:
        _exact_slots(slots, {"arguments", "artifact_sha256"})
        if len(arguments) != 1:
            raise ValueError("one fixed recipe path is required")
        recipe = _confined(arguments[0], evidence)
        if hashlib.sha256(recipe.read_bytes()).hexdigest() != slots.artifact_sha256:
            raise ValueError("original recipe bytes changed")
        if kind == "pytest-controller":
            return Role.PYTEST_CONTROLLER, (
                str(executable),
                "-I",
                "-B",
                "-m",
                "scripts.recovery.test_cohort.pytest_driver",
                *arguments,
            )
        data = json.loads(recipe.read_bytes())
        if kind == "budget-production-child" and data["module"] != "novelty_harness.web.worker":
            raise ValueError("typed-budget child requires the fixed worker module")
        if data["module"] == "scripts.recovery.pytest_child":
            job = _confined(data["arguments"][0], evidence)
            actual = json.loads(job.read_bytes())
            names = {
                node.name
                for node in _tree(root, "tests/fixtures/alpha_macos_cases.py").body
                if isinstance(node, ast.FunctionDef)
            }
            if not actual["nodes"] or any(
                node not in {"tests/fixtures/alpha_macos_cases.py::" + name for name in names}
                for node in actual["nodes"]
            ):
                raise ValueError("unregistered production pytest fixture")
        elif data["module"] == "novelty_harness.web.worker":
            if len(data["arguments"]) != 3 or Path(data["arguments"][2]) != guard:
                raise ValueError("unregistered production worker arguments")
            for argument in data["arguments"][:2]:
                _confined(argument, evidence)
            if kind == "budget-production-child":
                from scripts.recovery.test_cohort.budget_failure import verify_budget_authority

                authority = verify_budget_authority(evidence, config=Path(data["arguments"][1]))
                if authority["job_id"] != Path(data["arguments"][0]).name:
                    raise ValueError("typed-budget child differs from its exact owned job")
            elif Path(data["arguments"][1]).exists():
                from scripts.recovery.test_cohort.neutral import verify_neutral_authority

                verify_neutral_authority(evidence, config=Path(data["arguments"][1]))
        else:
            raise ValueError("unregistered production module")
        return Role.PRODUCTION_CHILD, (
            str(executable),
            "-I",
            "-B",
            "-m",
            "novelty_harness.web.macos_child",
            *arguments,
        )
    raise ValueError("unregistered original command kind")


def _path_assignment(script: str, name: str) -> Path:
    expression = _assignment(ast.parse(script).body, name)
    if (
        not isinstance(expression, ast.Call)
        or not isinstance(expression.func, ast.Name)
        or expression.func.id != "Path"
        or len(expression.args) != 1
    ):
        raise ValueError("unregistered path producer")
    value = ast.literal_eval(expression.args[0])
    if not isinstance(value, str):
        raise ValueError("invalid path slot")
    return Path(value)


def match_original_argv(
    argv: tuple[str, ...], *, root: Path, evidence: Path, guard: Path
) -> tuple[str, dict[str, Any]]:
    if len(argv) < 2:
        raise ValueError("empty argv")
    candidates: list[dict[str, Any]] = []
    if argv[1:3] == ("-B", "-c") and len(argv) >= 4:
        for kind, owner, name in (
            ("report-build", BUNDLE, "_NATIVE_BUILD"),
            ("report-reload", BUNDLE, "_NATIVE_RELOAD"),
            ("batch-report-build", BATCH_REPORT, "_NATIVE_BUILD"),
            ("batch-report-reload", BATCH_REPORT, "_NATIVE_RELOAD"),
            ("projection", PROJECTION, "_CHILD"),
        ):
            if argv[3] == _constant(root, owner, name):
                candidates.append({"command_kind": kind, "arguments": argv[4:]})
    if argv[1:3] == ("-I", "-c") and len(argv) == 4:
        script = argv[3]
        try:
            directory = _path_assignment(script, "directory")
        except (ValueError, SyntaxError):
            directory = None
        if directory is not None:
            for index in range(len(_prefixes(root))):
                for timeout in (1, 5):
                    candidates.append(
                        {
                            "command_kind": "supervisor",
                            "directory": directory,
                            "prefix_id": index,
                            "timeout": timeout,
                        }
                    )
        descriptors = {
            node.value
            for node in ast.walk(ast.parse(script))
            if isinstance(node, ast.Constant) and type(node.value) is int and node.value >= 0
        }
        for variant in ("fork", "exec", "spawn", "held-gil"):
            for descriptor in descriptors:
                candidates.append(
                    {"command_kind": "guard", "variant": variant, "descriptor": descriptor}
                )
        candidates.append({"command_kind": "guard", "variant": "invalid-lease"})
    if argv[1:4] == ("-I", "-B", "-c") and len(argv) == 5:
        try:
            candidates.append(
                {
                    "command_kind": "live-worker",
                    "directory": _path_assignment(argv[4], "root") / ("a" * 32),
                }
            )
        except (ValueError, SyntaxError):
            pass
    if argv[1:] == ("-I", "-B", "-m", "novelty_harness.web.worker"):
        candidates.append({"command_kind": "direct-negative"})
    if argv[1:5] == ("-I", "-B", "-m", "novelty_harness.web.launch") and len(argv) == 9:
        config = _confined(argv[7], evidence)
        candidates.append(
            {
                "command_kind": "budget-launch-supervisor"
                if (evidence / "budget-failure-authority.json").exists()
                or (evidence / "budget-failure-authority.json").is_symlink()
                else "launch-supervisor",
                "arguments": argv[5:],
                "artifact_sha256": hashlib.sha256(config.read_bytes()).hexdigest(),
            }
        )
    if (
        argv[1:5]
        in (
            ("-I", "-B", "-m", "novelty_harness.web.macos_child"),
            ("-I", "-B", "-m", "scripts.recovery.test_cohort.pytest_driver"),
        )
        and len(argv) == 6
    ):
        path = _confined(argv[5], evidence)
        candidates.append(
            {
                "command_kind": (
                    "budget-production-child"
                    if (evidence / "budget-failure-authority.json").exists()
                    or (evidence / "budget-failure-authority.json").is_symlink()
                    else "production-child"
                )
                if argv[4] == "novelty_harness.web.macos_child"
                else "pytest-controller",
                "arguments": (str(path),),
                "artifact_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    for candidate in candidates:
        try:
            _, expected = render_original(
                candidate, executable=Path(argv[0]), root=root, evidence=evidence, guard=guard
            )
        except (ValueError, IndexError, KeyError):
            continue
        if expected == argv:
            return "original-source-v1", OriginalCommandSlotsV1.model_validate(
                candidate
            ).model_dump(mode="json")
    raise ValueError("argv does not match any pinned original source producer")
