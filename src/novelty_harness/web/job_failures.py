"""Closed operational failure data subordinate to actual native supervision."""

import json
import os
import re
import stat
from pathlib import Path
from typing import Annotated, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, field_validator

from novelty_harness.web.supervision import OwnedResult

_JOB_ID = re.compile(r"[a-f0-9]{32}")
_GENERIC_FAILURE = "ASSESSMENT_OPERATION_FAILED"
_NATIVE_JOIN_FIELDS = frozenset(
    {
        "exit_code",
        "timed_out",
        "cleanup_complete",
        "result",
        "error_code",
        "ready_handshake",
        "dispatch_authorized",
        "platform",
        "fence_path",
    }
)


class TypedWorkerFailureV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    contract_kind: Literal["private-alpha-typed-worker-failure-v1"]
    schema_version: Literal[1]
    job_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    error_code: Literal["ASSESSMENT_BUDGET_INFEASIBLE", "ASSESSMENT_STOPPED_AFTER_DECOMPOSITION"]

    @field_validator("schema_version", mode="before")
    @classmethod
    def exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("failure schema version must be an exact integer")
        return value


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    value: dict[str, object] = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("failure data contains a duplicate key")
        value[key] = item
    return value


def _read_record(path: Path, *, limit: int) -> dict[str, object] | None:
    descriptor = None
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
            return None
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = None
            raw = stream.read(limit + 1)
            after = os.fstat(stream.fileno())
        if len(raw) > limit or (before.st_size, before.st_mtime_ns) != (
            after.st_size,
            after.st_mtime_ns,
        ):
            return None
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
        # JSON object keys are strings; the hook preserves object values verbatim.
        return cast(dict[str, object], value) if isinstance(value, dict) else None
    except (OSError, ValueError, UnicodeError, RecursionError):
        return None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def require_fresh_worker_outputs(directory: Path) -> None:
    """Preserve previous output arms, including dangling symbolic links."""
    for name in ("worker-failure.json", "worker-result.json"):
        try:
            (directory / name).lstat()
        except FileNotFoundError:
            continue
        raise ValueError("worker output slots must be fresh")


def safe_worker_error_code(directory: Path, outcome: OwnedResult) -> str | None:
    """A typed code may refine only a reaped, ready, generic native failure."""
    original = outcome.error_code
    if (
        directory.is_symlink()
        or _JOB_ID.fullmatch(directory.name) is None
        or type(outcome.exit_code) is not int
        or outcome.exit_code != 1
        or outcome.timed_out is not False
        or outcome.cleanup_complete is not True
        or outcome.result is not None
        or original != _GENERIC_FAILURE
    ):
        return original
    native = _read_record(directory / "supervision.json", limit=16_384)
    if (
        native is None
        or not _NATIVE_JOIN_FIELDS <= native.keys()
        or type(native["exit_code"]) is not int
        or native["exit_code"] != outcome.exit_code
        or native["timed_out"] is not False
        or native["cleanup_complete"] is not True
        or native["result"] is not None
        or native["error_code"] != original
        or native["ready_handshake"] is not True
        or native["dispatch_authorized"] is not True
        or native["platform"] != "darwin"
        or native["fence_path"] != str(directory.parent / "execution.blocked")
    ):
        return original
    record = _read_record(directory / "worker-failure.json", limit=4096)
    if record is None:
        return original
    try:
        failure = TypedWorkerFailureV1.model_validate(record)
    except ValueError:
        return original
    return failure.error_code if failure.job_id == directory.name else original
