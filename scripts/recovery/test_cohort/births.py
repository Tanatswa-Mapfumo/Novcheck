"""Source-bound registrations and append-only actual-birth accounting."""

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

from pydantic import JsonValue

from scripts.recovery.test_cohort.bootstrap import write_record_new
from scripts.recovery.test_cohort.models import (
    BirthIntentV1,
    BirthOutcomeV1,
    BoundCommandV1,
    CanaryChildSlotsV1,
    OriginalCommandSlotsV1,
)
from scripts.recovery.test_cohort.models import (
    CohortRunV1 as CohortRunV1,
)
from scripts.recovery.test_cohort.templates import catalogue_digest as catalogue_digest
from scripts.recovery.test_cohort.templates import command_digest, render_child
from scripts.recovery.test_cohort.wire import argv_digest

if TYPE_CHECKING:
    from scripts.recovery.test_cohort._entry_helper import NativeBridge, NativeContext

# Capture before any reviewed production fault prefix mutates Python's os API.
_OPEN, _CLOSE, _WRITE, _FSYNC, _FSTAT, _PIPE = (
    os.open,
    os.close,
    os.write,
    os.fsync,
    os.fstat,
    os.pipe,
)
_POPEN = subprocess.Popen


class PollInternals(Protocol):
    def original_internal_poll(
        self, state: int | None, *, _waitpid: Callable[[int, int], tuple[int, int]]
    ) -> int | None: ...


def _empty_commands() -> dict[str, BoundCommandV1]:
    return {}


@dataclass
class _Registry:
    run: CohortRunV1
    executable: Path
    parent_birth_id: str = field(default_factory=lambda: os.urandom(32).hex())
    commands: dict[str, BoundCommandV1] = field(default_factory=_empty_commands)
    unresolved: bool = False
    root_writer: int | None = None
    root_lease_reader: int | None = None


_CURRENT: ContextVar[_Registry | None] = ContextVar("novcheck_cohort_registry", default=None)


def _registry() -> _Registry:
    value = _CURRENT.get()
    if value is None:
        raise ValueError("no admitted source-bound command registry")
    return value


@contextmanager
def registry_scope(run: CohortRunV1, *, executable: Path) -> Generator[None]:
    if run.role_registry_sha256 != catalogue_digest(run.source_root):
        raise ValueError("command producer source differs from admitted catalogue")
    token = _CURRENT.set(_Registry(run, executable))
    try:
        yield
    finally:
        _CURRENT.reset(token)


def command_argv(template_id: str, slots: dict[str, JsonValue]) -> tuple[str, ...]:
    registry = _registry()
    return render_child(
        template_id,
        slots,
        executable=registry.executable,
        evidence_root=registry.run.evidence_root,
        source_root=registry.run.source_root,
        guard=_guard(registry.run, template_id),
    )[2]


def register_command(template_id: str, slots: dict[str, JsonValue], argv: tuple[str, ...]) -> str:
    registry = _registry()
    typed, role, expected = render_child(
        template_id,
        slots,
        executable=registry.executable,
        evidence_root=registry.run.evidence_root,
        source_root=registry.run.source_root,
        guard=_guard(registry.run, template_id),
    )
    if argv != expected:
        raise ValueError("actual argv differs from the reviewed producer and validated slots")
    if isinstance(typed, OriginalCommandSlotsV1):
        _authorize_original_owner(registry.run, typed)
    command = BoundCommandV1(
        run_id=registry.run.run_id,
        template_id=template_id,
        producer_sha256=registry.run.role_registry_sha256,
        role=role,
        slots=typed,
        argv=argv,
        argv_sha256=argv_digest(argv),
    )
    identifier = command_digest(command.model_dump(mode="json"))
    registry.commands[identifier] = command
    directory = registry.run.evidence_root / "registered"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{identifier}.json"
    if not path.exists():
        write_record_new(path, command.model_dump(mode="json"))
    return identifier


def _guard(run: CohortRunV1, template: str) -> Path | None:
    if template != "original-source-v1":
        return None
    return Path(json.loads(run.runtime_manifest.read_bytes())["guard"])


def _authorize_original_owner(run: CohortRunV1, slots: OriginalCommandSlotsV1) -> None:
    from scripts.recovery.test_cohort.original_templates import (
        BATCH_REPORT,
        BUDGET_FAILURE,
        BUNDLE,
        GUARD,
        HOST_QUALIFICATION,
        PROJECTION,
        SUPERVISION,
        WORKER,
    )

    owners = {
        "report-build": {BUNDLE},
        "report-reload": {BUNDLE},
        "batch-report-build": {BATCH_REPORT},
        "batch-report-reload": {BATCH_REPORT},
        "projection": {PROJECTION},
        "guard": {GUARD},
        "supervisor": {SUPERVISION},
        "live-worker": {WORKER},
        "direct-negative": {WORKER},
        "production-child": {SUPERVISION, WORKER, HOST_QUALIFICATION},
        "budget-production-child": {BUDGET_FAILURE},
        "launch-supervisor": {HOST_QUALIFICATION},
        "budget-launch-supervisor": {BUDGET_FAILURE},
        "pytest-controller": {
            BUNDLE,
            PROJECTION,
            GUARD,
            SUPERVISION,
            WORKER,
            HOST_QUALIFICATION,
            BATCH_REPORT,
            BUDGET_FAILURE,
        },
    }
    if not set(run.owners).intersection(owners[slots.command_kind]):
        raise ValueError("original source producer is outside the exact admitted owner scope")


class BirthJournal:
    def __init__(self, run: CohortRunV1):
        self.run = run

    def begin(self, *, command_id: str, hash_seed_environment: str | None = None) -> BirthIntentV1:
        registry = _registry()
        if registry.run != self.run or command_id not in registry.commands:
            raise ValueError("birth has no admitted registered command")
        command = registry.commands[command_id]
        intent = BirthIntentV1(
            run_id=self.run.run_id,
            birth_id=os.urandom(32).hex(),
            command_id=command_id,
            parent_pid=os.getpid(),
            parent_birth_id=registry.parent_birth_id,
            template_id=command.template_id,
            role=command.role,
            argv_sha256=command.argv_sha256,
            registered_command=command,
            pytest_node=os.environ.get("PYTEST_CURRENT_TEST", "").split(" (", 1)[0] or None,
            hash_seed_environment=hash_seed_environment,
        )
        directory = self.run.evidence_root / "births" / intent.birth_id
        directory.mkdir(parents=True, exist_ok=False)
        write_record_new(directory / "intent.json", intent.model_dump(mode="json"))
        if not self.run.fence.exists():
            write_record_new(
                self.run.fence,
                {"run_id": self.run.run_id, "birth_id": intent.birth_id, "state": "PENDING"},
            )
        return intent

    def constructor_failed(self, intent: BirthIntentV1, *, category: str) -> BirthOutcomeV1:
        if intent.run_id != self.run.run_id or category != "OS_ERROR":
            raise ValueError("foreign constructor failure")
        outcome = BirthOutcomeV1(
            run_id=self.run.run_id,
            birth_id=intent.birth_id,
            status="UNKNOWN",
            actual_pid=None,
            actual_wait=None,
            payload_authorized=False,
            error_category="OS_ERROR",
        )
        write_record_new(
            self.run.evidence_root / "births" / intent.birth_id / "outcome.json",
            outcome.model_dump(mode="json"),
        )
        return outcome


def observational_wait(
    consuming_wait: Callable[[int, int], tuple[int, int]],
    append: Callable[[dict[str, int]], None],
) -> Callable[[int, int], tuple[int, int]]:
    def wait(pid: int, options: int) -> tuple[int, int]:
        observed = consuming_wait(pid, options)
        if observed[0] > 0:
            append(
                {
                    "requested": pid,
                    "options": options,
                    "observed": observed[0],
                    "status": observed[1],
                }
            )
        return observed

    return wait


def admitted_run(context: "NativeContext") -> CohortRunV1:
    from scripts.recovery.test_cohort.bootstrap import current_host_identity, digest_file

    run = CohortRunV1.model_validate_json((Path(context["paths"][5]) / "run.json").read_bytes())
    if (
        run.run_id != context["digests"][0]
        or run.source_sha256 != context["digests"][2]
        or run.runtime_sha256 != context["digests"][3]
        or run.runtime_sha256 != digest_file(run.runtime_manifest)
        or run.source_root != Path(context["paths"][1])
        or run.runtime_manifest != Path(context["paths"][2]) / "runtime-manifest.json"
        or run.evidence_root != Path(context["paths"][5])
        or run.fence != Path(context["paths"][6])
        or run.cleanup_deadline_ns != context["outer_deadline_ns"]
        or run.role_registry_sha256 != catalogue_digest(run.source_root)
    ):
        raise ValueError("run differs from the actual native capability")
    runtime = json.loads(run.runtime_manifest.read_bytes())
    if run.environment_sha256 != runtime["environment_sha256"]:
        raise ValueError("run environment differs from the actual manifest")
    host = current_host_identity()
    if run.machine_digest != host["machine_digest"] or run.boot_digest != host["boot_digest"]:
        raise ValueError("run machine or actual boot session differs")
    return run


def admit_registered_child(context: "NativeContext", actual_argv: tuple[str, ...]) -> CohortRunV1:
    run = admitted_run(context)
    intent = BirthIntentV1.model_validate_json(
        (run.evidence_root / "births" / context["digests"][1] / "intent.json").read_bytes()
    )
    command = intent.registered_command
    _, role, expected = render_child(
        command.template_id,
        command.slots.model_dump(mode="json"),
        executable=Path(sys.executable),
        evidence_root=run.evidence_root,
        source_root=run.source_root,
        guard=_guard(run, command.template_id),
    )
    registered = BoundCommandV1.model_validate_json(
        (run.evidence_root / "registered" / f"{intent.command_id}.json").read_bytes()
    )
    if (
        intent.run_id != run.run_id
        or intent.birth_id != context["digests"][1]
        or intent.parent_pid != context["parent_pid"]
        or command != registered
        or command_digest(command.model_dump(mode="json")) != intent.command_id
        or command.producer_sha256 != run.role_registry_sha256
        or command.run_id != run.run_id
        or intent.role != role
        or role.value != context["role"]
        or command.argv != actual_argv
        or actual_argv != expected
        or intent.argv_sha256 != argv_digest(actual_argv)
        or intent.argv_sha256 != context["digests"][4]
    ):
        raise ValueError("registered child does not match its source-bound intent")
    if isinstance(command.slots, CanaryChildSlotsV1) and command.slots.mode == "reject-startup":
        raise RuntimeError("fixed missing-startup rejection before native READY")
    return run


def _child_frame(
    registry: _Registry,
    native: "NativeBridge",
    intent: BirthIntentV1,
    deadline: int,
    fds: dict[int, int],
) -> bytes:
    from scripts.recovery.test_cohort.models import StartupFrameV1
    from scripts.recovery.test_cohort.wire import encode_startup

    context = native.context()
    descriptors: list[dict[str, int]] = []
    for kind, fd in fds.items():
        info = _FSTAT(fd)
        descriptors.append({"kind": kind, "fd": fd, "device": info.st_dev, "inode": info.st_ino})
    frame = StartupFrameV1.model_validate(
        {
            "role": intent.role,
            "run_nonce": registry.run.run_id,
            "birth_nonce": intent.birth_id,
            "source_sha256": context["digests"][2],
            "environment_sha256": context["digests"][3],
            "argv_sha256": intent.argv_sha256,
            "helper_sha256": context["digests"][5],
            "guard_sha256": context["digests"][6],
            "outer_deadline_ns": registry.run.cleanup_deadline_ns,
            "startup_deadline_ns": deadline,
            "descriptors": descriptors,
            "paths": [{"kind": k, "path": v} for k, v in context["paths"].items()],
        }
    )
    write_record_new(
        registry.run.evidence_root / "births" / intent.birth_id / "startup-frame.json",
        frame.model_dump(mode="json"),
    )
    return encode_startup(registry.run, intent)


def install_birth_observer(run: CohortRunV1) -> None:
    """Observe the original Popen and its consuming waits; never add a reaper."""
    from scripts.recovery.test_cohort._entry_helper import native_bridge

    native = native_bridge()
    context = native.context()
    if run.role_registry_sha256 != catalogue_digest(run.source_root) or _CURRENT.get() is not None:
        raise ValueError("foreign or repeated registry installation")
    registry = _Registry(run, Path(sys.executable), parent_birth_id=context["digests"][1])
    _CURRENT.set(registry)
    journal = BirthJournal(run)

    def actual_wait(pid: int, options: int) -> tuple[int, int]:
        result = native.raw_waitpid(pid, options)
        if result[0] > 0:
            native.record_wait(pid, options, *result)
        return result

    class ObservedPopen(_POPEN[bytes]):
        original_internal_poll = getattr(_POPEN, "_internal_poll")

        def __init__(self, args: Any, *positional: Any, **kwargs: Any):
            if positional or isinstance(args, (str, bytes)):
                raise ValueError("registered argv sequence and keyword options required")
            argv = tuple(os.fspath(value) for value in cast(list[str | os.PathLike[str]], args))
            matches = [key for key, value in registry.commands.items() if value.argv == argv]
            if not matches and not registry.unresolved:
                from scripts.recovery.test_cohort.original_templates import match_original_argv

                guard = _guard(run, "original-source-v1")
                if guard is None:
                    raise ValueError("missing original guard authority")
                template, slots = match_original_argv(
                    argv, root=run.source_root, evidence=run.evidence_root, guard=guard
                )
                matches = [register_command(template, slots, argv)]
            if registry.unresolved or len(matches) != 1:
                raise ValueError("unregistered argv or unresolved previous birth")
            if kwargs.get("shell") or kwargs.get("executable") or kwargs.get("close_fds") is False:
                raise ValueError("uncovered executable, shell or descriptor semantics")
            command = registry.commands[matches[0]]
            stall = (
                isinstance(command.slots, CanaryChildSlotsV1)
                and command.slots.mode == "preexec-stall"
            )
            if kwargs.get("preexec_fn") is not None and not (
                stall and kwargs["preexec_fn"] is native.stall_preexec
            ):
                raise ValueError("unregistered pre-exec producer")
            lifetime = context["fds"][3]
            if (
                context["role"] == 1
                and command.role.value == 2
                and registry.root_writer is not None
            ):
                lifetime = registry.root_writer
            if lifetime < 0:
                raise ValueError("coordinator root writer requires its dedicated admission path")
            original_env = kwargs.get("env")
            environment = dict(os.environ if original_env is None else original_env)
            intent = journal.begin(
                command_id=matches[0], hash_seed_environment=environment.get("PYTHONHASHSEED")
            )
            registry.unresolved = True
            directory = run.evidence_root / "births" / intent.birth_id
            ready_r, ready_w = _PIPE()
            ack_r, ack_w = _PIPE()
            cap_write = _OPEN(directory / "startup.bin", os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
            cap_read = _OPEN(directory / "startup.bin", os.O_RDONLY)
            allowance = 1_000_000_000 if stall else 5_000_000_000
            deadline = min(native.now_ns() + allowance, run.owner_deadline_ns)
            fds = {
                1: context["fds"][1],
                2: registry.root_lease_reader
                if context["role"] == 1 and registry.root_lease_reader is not None
                else context["fds"][2],
                3: lifetime,
                4: ready_w,
                5: ack_r,
                6: context["fds"][6],
                7: cap_read,
            }
            data = _child_frame(registry, native, intent, deadline, fds)
            if _WRITE(cap_write, data) != len(data):
                raise OSError("short capability write")
            _FSYNC(cap_write)
            _CLOSE(cap_write)
            write_record_new(
                directory / "startup-endpoints.json",
                {
                    "birth_id": intent.birth_id,
                    "frame_sha256": hashlib.sha256(data).hexdigest(),
                    "descriptors": [
                        {
                            "kind": kind,
                            "fd": fd,
                            "device": _FSTAT(fd).st_dev,
                            "inode": _FSTAT(fd).st_ino,
                        }
                        for kind, fd in fds.items()
                    ],
                    "deadline_ns": deadline,
                },
            )
            kwargs["env"] = environment
            kwargs["env"]["NOVCHECK_COHORT_STARTUP_FD"] = str(cap_read)
            kwargs["pass_fds"] = tuple(dict.fromkeys((*kwargs.get("pass_fds", ()), *fds.values())))
            generation = native.begin_launch(deadline)
            try:
                try:
                    super().__init__(args, **kwargs)
                except BaseException:
                    journal.constructor_failed(intent, category="OS_ERROR")
                    raise
                write_record_new(
                    directory / "born.json", {"birth_id": intent.birth_id, "pid": self.pid}
                )
                _CLOSE(ready_w)
                _CLOSE(ack_r)
                ready_w = ack_r = -1
                accepted = native.accept_child(
                    ready_r,
                    ack_w,
                    self.pid,
                    intent.role.value,
                    intent.birth_id,
                    intent.argv_sha256,
                    deadline,
                )
                from scripts.recovery.test_cohort.interpreter import diagnostic_path

                interpreter_path = diagnostic_path(run.evidence_root, intent.birth_id)
                interpreter_sha = (
                    hashlib.sha256(interpreter_path.read_bytes()).hexdigest() if accepted else None
                )
                outcome = BirthOutcomeV1(
                    run_id=run.run_id,
                    birth_id=intent.birth_id,
                    status="ACCEPTED_START" if accepted else "UNKNOWN",
                    actual_pid=self.pid,
                    actual_wait=None,
                    payload_authorized=accepted,
                    error_category="NONE" if accepted else "STARTUP_ERROR",
                    interpreter_diagnostic_sha256=interpreter_sha,
                )
                write_record_new(directory / "outcome.json", outcome.model_dump(mode="json"))
                if accepted:
                    native.finish_launch(generation)
                    registry.unresolved = False
                # An unknown startup keeps its armed deadline and actual object.
                # Raising here would introduce destructor waits hidden from the caller.
            finally:
                for fd in (ready_r, ready_w, ack_r, ack_w, cap_read):
                    if fd >= 0:
                        _CLOSE(fd)

        def _internal_poll(self, _deadstate: int | None = None) -> int | None:
            poll = cast(PollInternals, self).original_internal_poll
            return poll(_deadstate, _waitpid=actual_wait)

    os.waitpid = actual_wait
    setattr(subprocess, "Popen", ObservedPopen)


def launch_controller(
    argv: tuple[str, ...], *, lifetime_writer: int, lease_reader: int, options: dict[str, Any]
) -> subprocess.Popen[bytes]:
    from scripts.recovery.test_cohort._entry_helper import native_bridge

    registry = _registry()
    if native_bridge().context()["role"] != 1 or registry.root_writer is not None:
        raise ValueError("root birth requires the actual zero-writer coordinator")
    guard = _guard(registry.run, "original-source-v1")
    if guard is None:
        raise ValueError("missing root guard authority")
    from scripts.recovery.test_cohort.original_templates import match_original_argv

    template, slots = match_original_argv(
        argv, root=registry.run.source_root, evidence=registry.run.evidence_root, guard=guard
    )
    identifier = register_command(template, slots, argv)
    if registry.commands[identifier].role.value != 2:
        raise ValueError("coordinator may create only its exact pytest-controller root")
    registry.root_writer = lifetime_writer
    registry.root_lease_reader = lease_reader
    try:
        return cast(subprocess.Popen[bytes], subprocess.Popen(argv, **options))
    finally:
        registry.root_writer = None
        registry.root_lease_reader = None
        _CLOSE(lifetime_writer)
