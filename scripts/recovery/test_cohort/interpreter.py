"""Real per-entry runtime/seed observations, kept outside program stdout."""

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort.models import (
    BirthIntentV1,
    BirthOutcomeV1,
    CohortRunV1,
    InterpreterDiagnosticV1,
    RuntimeManifestV1,
)
from scripts.recovery.test_cohort.wire import argv_digest

if TYPE_CHECKING:
    from scripts.recovery.test_cohort._entry_helper import NativeContext

STRING_HASH_PROBE = "novcheck-seed-diagnostic"


def diagnostic_path(evidence: Path, birth_id: str) -> Path:
    return evidence / "interpreter-diagnostics" / (birth_id + ".json")


def record_current_interpreter(context: "NativeContext") -> InterpreterDiagnosticV1:
    import pydantic

    import novelty_harness

    seed = os.environ.get("PYTHONHASHSEED")
    record = InterpreterDiagnosticV1.model_validate(
        {
            "contract_kind": "novcheck-interpreter-diagnostic-v1",
            "schema_version": 1,
            "run_id": context["digests"][0],
            "birth_id": context["digests"][1],
            "pid": os.getpid(),
            "role": context["role"],
            "argv_sha256": argv_digest(tuple(sys.orig_argv)),
            "executable": sys.executable,
            "prefix": sys.prefix,
            "base_prefix": sys.base_prefix,
            "python_version": sys.version.split()[0],
            "libpython_origin": context["libpython_origin"],
            "flags": {
                name: getattr(sys.flags, name)
                for name in (
                    "isolated",
                    "ignore_environment",
                    "dont_write_bytecode",
                    "hash_randomization",
                )
            },
            "module_origins": {
                "novelty_harness": novelty_harness.__file__,
                "pydantic": pydantic.__file__,
            },
            "pydantic_version": pydantic.__version__,
            "hash_seed_environment": seed,
            "effective_seed_mode": "IGNORED_ENVIRONMENT"
            if sys.flags.ignore_environment
            else "ENVIRONMENT"
            if seed is not None
            else "RANDOM",
            "builtin_string_hash": hash(STRING_HASH_PROBE),
        }
    )
    if record.pid != context["pid"] or record.argv_sha256 != context["digests"][4]:
        raise ValueError("actual interpreter differs from native startup identity")
    path = diagnostic_path(Path(context["paths"][5]), context["digests"][1])
    path.parent.mkdir(parents=True, exist_ok=True)
    bootstrap.write_record_new(path, record.model_dump(mode="json"))
    return record


def validate_interpreter_record(
    value: object,
    *,
    runtime: RuntimeManifestV1,
    run_id: str,
    birth_id: str,
    pid: int,
    role: int,
    argv: tuple[str, ...],
    seed_environment: str | None,
    expected_builtin_hash: int | None = None,
) -> InterpreterDiagnosticV1:
    actual = InterpreterDiagnosticV1.model_validate(value)
    isolated = int("-I" in argv[1:])
    ignored = int(isolated or "-E" in argv[1:])
    mode = (
        "IGNORED_ENVIRONMENT"
        if ignored
        else "ENVIRONMENT"
        if seed_environment is not None
        else "RANDOM"
    )
    root = runtime.executable.parent.parent
    if (
        actual.run_id != run_id
        or actual.birth_id != birth_id
        or actual.pid != pid
        or actual.role.value != role
        or actual.argv_sha256 != argv_digest(argv)
        or actual.executable != runtime.executable
        or actual.prefix != root
        or actual.base_prefix != runtime.libpython.parent.parent
        or actual.python_version != runtime.python_version
        or actual.libpython_origin.resolve() != runtime.libpython.resolve()
        or actual.flags.isolated != isolated
        or actual.flags.ignore_environment != ignored
        or actual.flags.dont_write_bytecode != int("-B" in argv[1:])
        or actual.hash_seed_environment != seed_environment
        or actual.effective_seed_mode != mode
        or actual.module_origins
        != {
            "novelty_harness": str(runtime.source_root / "src/novelty_harness/__init__.py"),
            "pydantic": str(root / "lib/python3.12/site-packages/pydantic/__init__.py"),
        }
    ):
        raise ValueError(
            "interpreter diagnostic has a foreign runtime, invocation, flags or origins"
        )
    if role == 3 and (
        isolated
        or ignored
        or seed_environment not in ("1", "2")
        or expected_builtin_hash is None
        or actual.builtin_string_hash != expected_builtin_hash
        or actual.flags.hash_randomization != 1
    ):
        raise ValueError("actual report seed/hash diagnostic differs from qualified seed reference")
    return actual


def verify_birth_interpreter(
    run: CohortRunV1, intent: BirthIntentV1, outcome: BirthOutcomeV1, runtime: RuntimeManifestV1
) -> InterpreterDiagnosticV1:
    import hashlib
    import json

    from scripts.recovery.test_cohort.models import EntryQualificationV1

    path = diagnostic_path(run.evidence_root, intent.birth_id)
    if (
        outcome.actual_pid is None
        or outcome.interpreter_diagnostic_sha256 is None
        or path.is_symlink()
        or not path.is_file()
        or hashlib.sha256(path.read_bytes()).hexdigest() != outcome.interpreter_diagnostic_sha256
    ):
        raise ValueError("accepted child is missing its sealed actual interpreter diagnostic")
    expected_hash = None
    if intent.role.value == 3:
        qualification = EntryQualificationV1.model_validate_json(
            (run.runtime_manifest.parent.parent / "entry-qualification.json").read_bytes()
        )
        if (
            qualification.source_sha256 != run.source_sha256
            or qualification.runtime_sha256 != run.runtime_sha256
            or hashlib.sha256(qualification.entry_result.path.read_bytes()).hexdigest()
            != qualification.entry_result.sha256
        ):
            raise ValueError("report seed reference has foreign source/runtime evidence")
        seed_records = json.loads(qualification.entry_result.path.read_bytes())["diagnostics"]
        references = {
            item["seed_env"]: item["hash"]
            for item in seed_records
            if item["isolated"] == 0 and item["seed_env"] in ("1", "2")
        }
        if set(references) != {"1", "2"} or references["1"] == references["2"]:
            raise ValueError("distinct native seed references are missing")
        expected_hash = references.get(intent.hash_seed_environment)
    return validate_interpreter_record(
        json.loads(path.read_bytes()),
        runtime=runtime,
        run_id=run.run_id,
        birth_id=intent.birth_id,
        pid=outcome.actual_pid,
        role=intent.role.value,
        argv=intent.registered_command.argv,
        seed_environment=intent.hash_seed_environment,
        expected_builtin_hash=expected_hash,
    )
