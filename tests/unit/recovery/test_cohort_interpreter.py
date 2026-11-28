"""Per-interpreter records bind actual runtime identity and effective seed evidence."""

import importlib

import pytest

from tests.unit.recovery.test_cohort_environment import module, runtime_values


def diagnostics():
    try:
        return importlib.import_module("scripts.recovery.test_cohort.interpreter")
    except ModuleNotFoundError as exc:
        pytest.fail(f"missing mandatory interpreter record: {exc.name}")


def specimen(tmp_path):
    runtime = module("models").RuntimeManifestV1.model_validate(runtime_values(tmp_path))
    argv = (str(runtime.executable), "-B", "-c", "fixed original report program")
    wire = module("wire")
    record = {
        "contract_kind": "novcheck-interpreter-diagnostic-v1",
        "schema_version": 1,
        "run_id": "11" * 32,
        "birth_id": "22" * 32,
        "pid": 407,
        "role": 3,
        "argv_sha256": wire.argv_digest(argv),
        "executable": str(runtime.executable),
        "prefix": str(runtime.executable.parent.parent),
        "base_prefix": str(runtime.libpython.parent.parent),
        "python_version": runtime.python_version,
        "libpython_origin": str(runtime.libpython),
        "flags": {
            "isolated": 0,
            "ignore_environment": 0,
            "dont_write_bytecode": 1,
            "hash_randomization": 1,
        },
        "module_origins": {
            "novelty_harness": str(runtime.source_root / "src/novelty_harness/__init__.py"),
            "pydantic": str(
                runtime.executable.parent.parent
                / "lib/python3.12/site-packages/pydantic/__init__.py"
            ),
        },
        "pydantic_version": "2.12.0",
        "hash_seed_environment": "1",
        "effective_seed_mode": "ENVIRONMENT",
        "builtin_string_hash": 1234567,
    }
    expected = {
        "runtime": runtime,
        "run_id": "11" * 32,
        "birth_id": "22" * 32,
        "pid": 407,
        "role": 3,
        "argv": argv,
        "seed_environment": "1",
        "expected_builtin_hash": 1234567,
    }
    return record, expected


def test_valid_report_interpreter_record_is_bound_to_real_invocation(tmp_path):
    record, expected = specimen(tmp_path)
    parsed = diagnostics().validate_interpreter_record(record, **expected)
    assert parsed.pid == 407 and parsed.builtin_string_hash == 1234567


@pytest.mark.parametrize(
    "fault", ["executable", "version", "flags", "origin", "seed", "hash", "pid", "argv", "extra"]
)
def test_foreign_or_incomplete_interpreter_record_cannot_qualify_report(tmp_path, fault):
    record, expected = specimen(tmp_path)
    if fault == "executable":
        record["executable"] = "/foreign/python"
    elif fault == "version":
        record["python_version"] = "3.12.3"
    elif fault == "flags":
        record["flags"]["isolated"] = 1
    elif fault == "origin":
        record["module_origins"]["pydantic"] = "/foreign/pydantic/__init__.py"
    elif fault == "seed":
        record["hash_seed_environment"] = "2"
    elif fault == "hash":
        record["builtin_string_hash"] = 999
    elif fault == "pid":
        record["pid"] = 408
    elif fault == "argv":
        record["argv_sha256"] = "ff" * 32
    else:
        record["unregistered"] = True
    with pytest.raises(ValueError):
        diagnostics().validate_interpreter_record(record, **expected)


def test_ignored_seed_cannot_be_represented_as_effective_report_seed(tmp_path):
    record, expected = specimen(tmp_path)
    record["effective_seed_mode"] = "IGNORED_ENVIRONMENT"
    with pytest.raises(ValueError):
        diagnostics().validate_interpreter_record(record, **expected)
