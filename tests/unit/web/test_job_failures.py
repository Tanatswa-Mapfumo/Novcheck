"""Typed operational failure data cannot override native supervision."""

import json
from dataclasses import replace

import pytest

from novelty_harness.web.supervision import OwnedResult

JOB_ID = "a" * 32
SAFE_CODE = "ASSESSMENT_BUDGET_INFEASIBLE"


def failures():
    import importlib
    import importlib.util

    name = "novelty_harness.web.job_failures"
    assert importlib.util.find_spec(name) is not None, "closed typed failure relay is missing"
    return importlib.import_module(name)


def payload(job_id=JOB_ID):
    return {
        "contract_kind": "private-alpha-typed-worker-failure-v1",
        "schema_version": 1,
        "job_id": job_id,
        "error_code": SAFE_CODE,
    }


def failed_native(directory):
    outcome = OwnedResult(1, False, True, None, "ASSESSMENT_OPERATION_FAILED")
    directory.joinpath("supervision.json").write_text(
        json.dumps(
            {
                "exit_code": 1,
                "timed_out": False,
                "cleanup_complete": True,
                "error_code": "ASSESSMENT_OPERATION_FAILED",
                "ready_handshake": True,
                "dispatch_authorized": True,
                "result": None,
                "platform": "darwin",
                "fence_path": str(directory.parent / "execution.blocked"),
            }
        )
    )
    return outcome


def test_typed_failure_contract_has_only_safe_code_and_exact_job_identity(tmp_path):
    module = failures()
    record = module.TypedWorkerFailureV1.model_validate(payload())
    assert record.model_dump(mode="json") == payload()
    for wrong in (
        payload() | {"error_code": "arbitrary secret exception text"},
        payload() | {"detail": "api-key-must-never-escape"},
        payload() | {"contract_kind": "unknown"},
        payload() | {"schema_version": 2},
        payload() | {"schema_version": True},
        payload() | {"job_id": "../other"},
        {k: v for k, v in payload().items() if k != "contract_kind"},
        {k: v for k, v in payload().items() if k != "schema_version"},
    ):
        with pytest.raises(ValueError):
            module.TypedWorkerFailureV1.model_validate(wrong)


def test_ready_reaped_failure_adopts_only_the_exact_typed_operational_code(tmp_path):
    module = failures()
    directory = tmp_path / JOB_ID
    directory.mkdir()
    outcome = failed_native(directory)
    directory.joinpath("worker-failure.json").write_text(json.dumps(payload()))
    assert module.safe_worker_error_code(directory, outcome) == SAFE_CODE


@pytest.mark.parametrize(
    "attack",
    ["missing", "generic", "foreign", "extra", "unsupported", "symlink", "directory", "malformed"],
)
def test_failure_reader_rejects_stale_foreign_extra_or_nonregular_data(tmp_path, attack):
    module = failures()
    directory = tmp_path / JOB_ID
    directory.mkdir()
    outcome = failed_native(directory)
    candidate = directory / "worker-failure.json"
    value = payload()
    if attack == "missing":
        pass
    elif attack == "symlink":
        target = tmp_path / "preserved.json"
        target.write_text(json.dumps(value))
        candidate.symlink_to(target)
    elif attack == "directory":
        candidate.mkdir()
    else:
        if attack == "generic":
            value = {"error_code": "ASSESSMENT_OPERATION_FAILED"}
        elif attack == "foreign":
            value["job_id"] = "b" * 32
        elif attack == "extra":
            value["details"] = "secret-bearing arbitrary exception prose"
        elif attack == "unsupported":
            value["error_code"] = "PROVIDER_SECRET_ERROR"
        candidate.write_text("not json" if attack == "malformed" else json.dumps(value))
    assert module.safe_worker_error_code(directory, outcome) == "ASSESSMENT_OPERATION_FAILED"
    if attack != "missing":
        assert candidate.exists() or candidate.is_symlink()


@pytest.mark.parametrize(
    "change",
    [
        {"timed_out": True, "error_code": "ASSESSMENT_DEADLINE"},
        {"cleanup_complete": False, "error_code": "WORKER_CLEANUP_INCOMPLETE"},
        {"exit_code": None, "error_code": "WORKER_CLEANUP_INCOMPLETE"},
        {"exit_code": -15, "error_code": "WORKER_INTERRUPTED"},
        {"error_code": "WORKER_BOOTSTRAP_FAILED"},
        {"exit_code": 0, "error_code": None, "result": {"report_id": "ordinary-result"}},
    ],
)
def test_typed_file_never_overrides_deadline_cleanup_bootstrap_or_success(tmp_path, change):
    module = failures()
    directory = tmp_path / JOB_ID
    directory.mkdir()
    normal = failed_native(directory)
    directory.joinpath("worker-failure.json").write_text(json.dumps(payload()))
    outcome = replace(normal, **change)
    assert module.safe_worker_error_code(directory, outcome) == outcome.error_code


@pytest.mark.parametrize("flag", ["ready_handshake", "dispatch_authorized"])
def test_missing_actual_native_startup_flags_cannot_authorize_typed_relay(tmp_path, flag):
    module = failures()
    directory = tmp_path / JOB_ID
    directory.mkdir()
    outcome = failed_native(directory)
    directory.joinpath("worker-failure.json").write_text(json.dumps(payload()))
    path = directory / "supervision.json"
    value = json.loads(path.read_bytes())
    value[flag] = False
    path.write_text(json.dumps(value))
    assert module.safe_worker_error_code(directory, outcome) == outcome.error_code


@pytest.mark.parametrize("name", ["worker-failure.json", "worker-result.json"])
@pytest.mark.parametrize("kind", ["regular", "dangling_link"])
def test_fresh_output_admission_preserves_preexisting_failure_and_result_files(
    tmp_path, name, kind
):
    module = failures()
    directory = tmp_path / JOB_ID
    directory.mkdir()
    candidate = directory / name
    if kind == "regular":
        candidate.write_bytes(b"preserved earlier work")
    else:
        candidate.symlink_to(tmp_path / "does-not-exist")
    with pytest.raises(ValueError):
        module.require_fresh_worker_outputs(directory)
    assert (
        candidate.read_bytes() == b"preserved earlier work"
        if kind == "regular"
        else candidate.is_symlink()
    )


@pytest.mark.parametrize(
    "change",
    [
        {"exit_code": True},
        {"timed_out": 0},
        {"cleanup_complete": 1},
        {"platform": "linux"},
        {"fence_path": "/other-job/execution.blocked"},
        {"error_code": "WORKER_BOOTSTRAP_FAILED"},
        {"result": {"report_id": "unexpected-success"}},
    ],
)
def test_relay_requires_exact_native_receipt_join(tmp_path, change):
    module = failures()
    directory = tmp_path / JOB_ID
    directory.mkdir()
    outcome = failed_native(directory)
    directory.joinpath("worker-failure.json").write_text(json.dumps(payload()))
    path = directory / "supervision.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | change))
    assert module.safe_worker_error_code(directory, outcome) == outcome.error_code


@pytest.mark.parametrize("attack", ["oversize", "duplicate", "bad_utf8", "deeply_nested"])
def test_bounded_failure_json_rejects_ambiguous_or_oversized_content(tmp_path, attack):
    module = failures()
    directory = tmp_path / JOB_ID
    directory.mkdir()
    outcome = failed_native(directory)
    path = directory / "worker-failure.json"
    if attack == "oversize":
        path.write_bytes(json.dumps(payload()).encode() + b" " * 8192)
    elif attack == "duplicate":
        path.write_text(json.dumps(payload())[:-1] + ', "error_code": "' + SAFE_CODE + '"}')
    elif attack == "deeply_nested":
        path.write_bytes(b"[" * 1100 + b"]" * 1100)
    else:
        path.write_bytes(bytes([255, 254]))
    assert module.safe_worker_error_code(directory, outcome) == outcome.error_code


@pytest.mark.parametrize("attack", ["missing", "symlink", "directory", "malformed"])
def test_native_receipt_itself_must_be_current_regular_and_valid(tmp_path, attack):
    module = failures()
    directory = tmp_path / JOB_ID
    directory.mkdir()
    outcome = failed_native(directory)
    directory.joinpath("worker-failure.json").write_text(json.dumps(payload()))
    path = directory / "supervision.json"
    previous = path.read_bytes()
    path.unlink()
    if attack == "symlink":
        other = tmp_path / "foreign-supervision.json"
        other.write_bytes(previous)
        path.symlink_to(other)
    elif attack == "directory":
        path.mkdir()
    elif attack == "malformed":
        path.write_bytes(b"{}")
    assert module.safe_worker_error_code(directory, outcome) == outcome.error_code


@pytest.mark.parametrize(
    "field",
    [
        "exit_code",
        "timed_out",
        "cleanup_complete",
        "result",
        "error_code",
        "ready_handshake",
        "dispatch_authorized",
        "platform",
        "fence_path",
    ],
)
def test_missing_native_join_field_cannot_authorize_failure_data(tmp_path, field):
    module = failures()
    directory = tmp_path / JOB_ID
    directory.mkdir()
    outcome = failed_native(directory)
    directory.joinpath("worker-failure.json").write_text(json.dumps(payload()))
    path = directory / "supervision.json"
    native = json.loads(path.read_bytes())
    del native[field]
    path.write_text(json.dumps(native))
    assert module.safe_worker_error_code(directory, outcome) == outcome.error_code
