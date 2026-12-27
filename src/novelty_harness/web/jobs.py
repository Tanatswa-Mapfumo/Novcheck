"""Private durable job bookkeeping. Neither status nor files confer report authority."""

import fcntl
import hashlib
import json
import os
import re
import tempfile
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

# ADR-051: the reader report and evidence appendix are optional extras; the three
# complete exports stay mandatory for every succeeded job.
REQUIRED_FORMATS = frozenset({"md", "json", "yaml"})
# ADR-062: a run that continued past a failed search-plan review also exports its record.
REPORT_FORMATS = REQUIRED_FORMATS | {
    "summary.md",
    "evidence.md",
    "search-plan-review-failure.json",
}
# ADR-105: a marked live smoke run that stops at the Phase 7 freeze succeeds with this one
# output alone (its frozen record); the report is written afterwards at no cost.
FROZEN_OUTPUTS = frozenset({"frozen"})


def valid_output_kinds(kinds: set[str]) -> bool:
    """Either a report (the three exports plus optional extras) or a frozen stop."""
    return kinds == set(FROZEN_OUTPUTS) or REQUIRED_FORMATS <= kinds <= REPORT_FORMATS


class AlphaSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    idea: str = Field(min_length=1, max_length=32000)
    as_of: date = Field(default_factory=lambda: datetime.now(UTC).date())
    consent: Literal[True]

    @field_validator("idea")
    @classmethod
    def preserve_nonempty_idea(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("enter a nonempty idea")
        return value

    @field_validator("as_of")
    @classmethod
    def reject_future_cutoff(cls, value: date) -> date:
        if value > datetime.now(UTC).date():
            raise ValueError("assessment date cannot be in the future")
        return value


class ArtifactFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    path: str
    sha256: str


class JobRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: str
    state: Literal["queued", "running", "succeeded", "failed", "interrupted"]
    stage: str
    created_at: datetime
    error_code: str | None = None
    assessment_id: str | None = None
    report_id: str | None = None
    artifacts: dict[str, ArtifactFile] = Field(default_factory=dict)


def file_digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def atomic_json(path: Path, value: JsonValue) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix="." + path.name, dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        parent = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


Launcher = Callable[[Path, int], int]


class JobStore:
    def __init__(self, root: Path, *, launcher: Launcher, recover: bool = True) -> None:
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        if root.is_symlink():
            raise ValueError("job directory must not be a symlink")
        self.root = root.resolve()
        self.launcher = launcher
        for path in self.root.glob("*/status.json") if recover else ():
            with self._locked(path.parent.name) as record:
                if record.state in {"queued", "running"}:
                    record.state, record.stage = (
                        "interrupted",
                        "Server restarted; checking prior worker",
                    )
                    record.error_code = "SERVER_RESTARTED"
                    self._save(record)

    def directory(self, job_id: str) -> Path:
        if re.fullmatch(r"[0-9a-f]{32}", job_id) is None:
            raise FileNotFoundError("unknown job")
        path = self.root / job_id
        if path.is_symlink() or path.resolve().parent != self.root:
            raise FileNotFoundError("unknown job")
        return path

    def _load(self, job_id: str) -> JobRecord:
        path = self.directory(job_id) / "status.json"
        if not path.is_file() or path.is_symlink():
            raise FileNotFoundError("unknown job")
        record = JobRecord.model_validate_json(path.read_text())
        if record.job_id != job_id:
            raise FileNotFoundError("unknown job")
        return record

    def _save(self, record: JobRecord) -> None:
        atomic_json(self.directory(record.job_id) / "status.json", record.model_dump(mode="json"))

    @contextmanager
    def _locked(self, job_id: str) -> Generator[JobRecord]:
        # Separate short transition lock: the inherited execution admission lock
        # intentionally stays held for the entire assessment, across restarts.
        descriptor = os.open(
            self.directory(job_id) / "status.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
        )
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield self._load(job_id)
        finally:
            os.close(descriptor)

    def get(self, job_id: str) -> dict[str, JsonValue]:
        record = self._load(job_id)
        formats: list[JsonValue] = [kind for kind in sorted(record.artifacts)]
        return {
            "job_id": record.job_id,
            "state": record.state,
            "stage": record.stage,
            "error_code": record.error_code,
            "assessment_id": record.assessment_id,
            "report_id": record.report_id,
            "formats": formats,
            "formal_acceptance": False,
        }

    def submit(self, submission: AlphaSubmission) -> dict[str, JsonValue]:
        # Never unlock explicitly: a launched supervisor/worker inherits this
        # open-file description and keeps admission locked across server exits.
        descriptor = os.open(
            self.root / "execution.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
        )
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if (self.root / "execution.blocked").exists():
                raise BlockingIOError("prior operation requires confirmed cleanup")
            job_id = uuid.uuid4().hex
            path = self.directory(job_id)
            path.mkdir(mode=0o700)
            atomic_json(path / "request.json", submission.model_dump(mode="json"))
            record = JobRecord(
                job_id=job_id,
                state="queued",
                stage="Preparing assessment",
                created_at=datetime.now(UTC),
            )
            self._save(record)
            try:
                self.launcher(path, descriptor)
            except Exception:
                self.fail(job_id, "WORKER_LAUNCH_FAILED")
                raise RuntimeError("worker launch failed") from None
            return self.get(job_id)
        finally:
            os.close(descriptor)

    def progress(self, job_id: str, stage: str) -> None:
        with self._locked(job_id) as record:
            if record.state in {"queued", "running", "interrupted"}:
                record.state, record.stage, record.error_code = "running", stage, None
                self._save(record)

    def fail(self, job_id: str, code: str, *, interrupted: bool = False) -> None:
        with self._locked(job_id) as record:
            if record.state in {"succeeded", "failed"}:
                return
            record.state = "interrupted" if interrupted else "failed"
            record.stage = (
                "Assessment interrupted" if interrupted else "Assessment could not complete"
            )
            record.error_code = code
            record.artifacts = {}
            self._save(record)

    def complete(
        self,
        job_id: str,
        outputs: dict[str, Path],
        *,
        assessment_id: str,
        report_id: str,
    ) -> None:
        with self._locked(job_id) as record:
            self._complete(record, outputs, assessment_id=assessment_id, report_id=report_id)

    def _complete(
        self, record: JobRecord, outputs: dict[str, Path], *, assessment_id: str, report_id: str
    ) -> None:
        job_id = record.job_id
        if record.state not in {"queued", "running", "interrupted"}:
            raise ValueError("job already terminated")
        frozen = set(outputs) == set(FROZEN_OUTPUTS)
        if not frozen and not REQUIRED_FORMATS <= set(outputs):
            raise ValueError("all three report formats are required")
        if frozen and not report_id.startswith("p7frozen_"):
            raise ValueError("a frozen stop names its frozen adjudication")
        if frozen and not self._stops_after_freeze(job_id):
            raise ValueError("only a job run with stop_after_freeze may end at the freeze")
        artifacts: dict[str, ArtifactFile] = {}
        for kind, path in outputs.items():
            if kind not in REPORT_FORMATS and not frozen:
                raise ValueError("unsupported report format")
            checked = self._checked_path(job_id, path)
            artifacts[kind] = ArtifactFile(
                path=str(checked.relative_to(self.directory(job_id))), sha256=file_digest(checked)
            )
        if not artifacts or not assessment_id or not report_id:
            raise ValueError("native report outputs and identity required")
        record.state, record.stage = (
            "succeeded",
            "Frozen; report step owed" if frozen else "Report ready",
        )
        record.error_code = None
        record.assessment_id, record.report_id, record.artifacts = (
            assessment_id,
            report_id,
            artifacts,
        )
        self._save(record)

    def _stops_after_freeze(self, job_id: str) -> bool:
        """ADR-105 (Mac review, 27 Dec): the job's own run settings, as the worker
        wrote them, must say the run stops at the freeze."""
        path = self.directory(job_id) / "run-settings.json"
        if path.is_symlink() or not path.is_file():
            return False
        try:
            settings: object = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(settings, dict):
            return False
        return cast(dict[str, object], settings).get("stop_after_freeze") is True

    def _checked_path(self, job_id: str, path: Path) -> Path:
        directory = self.directory(job_id)
        resolved = path.resolve()
        if not resolved.is_relative_to(directory) or path.is_symlink() or not path.is_file():
            raise ValueError("report path is not an owned regular file")
        for parent in path.parents:
            if parent == directory:
                break
            if parent.is_symlink():
                raise ValueError("report path contains a symlink")
        return resolved

    def artifact(self, job_id: str, kind: str) -> Path:
        record = self._load(job_id)
        if kind not in REPORT_FORMATS or record.state != "succeeded":
            raise FileNotFoundError("report is not available")
        artifact = record.artifacts.get(kind)
        if artifact is None:
            raise FileNotFoundError("report is not available")
        try:
            path = self._checked_path(job_id, self.directory(job_id) / artifact.path)
        except ValueError:
            raise FileNotFoundError("report is not available") from None
        if file_digest(path) != artifact.sha256:
            raise FileNotFoundError("report output has changed")
        return path
