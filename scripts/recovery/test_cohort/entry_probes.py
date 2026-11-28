"""Fixed P1 controls with an independent direct-parent/witness observer."""

import json
import os
import platform
import select
import signal
import struct
import subprocess
import time
from pathlib import Path
from typing import Any

from scripts.recovery.test_cohort import bootstrap, environment
from scripts.recovery.test_cohort.models import (
    CohortRunV1,
    CoordinatorOperationV1,
    DarwinOSObservationV1,
    InventoryEntryV1,
    RuntimeManifestV1,
    StartupFrameV1,
)
from scripts.recovery.test_cohort.probes import startup_script
from scripts.recovery.test_cohort.wire import argv_digest, encode_frame


def source_inventory(root: Path) -> tuple[InventoryEntryV1, ...]:
    paths = [
        path
        for directory in ("src", "scripts", "tests")
        for path in (root / directory).rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix not in (".pyc", ".pyo")
        and not path.name.startswith(".")
    ]
    paths += [
        root / name
        for name in ("uv.lock", "pyproject.toml", "pytest.ini")
        if (root / name).exists()
    ]
    if any(path.is_symlink() for path in paths):
        raise ValueError("source authority cannot silently follow symlinks")
    return tuple(
        InventoryEntryV1(
            path=path.relative_to(root).as_posix(),
            kind="file",
            mode=path.stat().st_mode & 0o7777,
            sha256=bootstrap.digest_file(path),
        )
        for path in sorted(paths)
    )


def prepare_runtime(
    root: Path, evidence: Path, *, reuse_build: Path | None = None
) -> RuntimeManifestV1:
    bootstrap.qualify_tools(root=root, evidence=evidence / "tool-bootstrap")
    if reuse_build is None:
        binary = environment.build_native_entry(root, evidence / "native-build")
        build = json.loads((evidence / "native-build/build.json").read_bytes())
    else:
        build = json.loads(reuse_build.read_bytes())
        for path, expected in build["source_digests"].items():
            if bootstrap.digest_file(Path(path)) != expected:
                raise ValueError("native build input changed; rebuild is required")
        binary = Path(build["executable"])
        if bootstrap.digest_file(binary) != build["executable_sha256"]:
            raise ValueError("reused native executable changed")
        bootstrap.write_record_new(
            evidence / "reused-native-build.json",
            {
                "build_receipt": str(reuse_build),
                "build_sha256": bootstrap.digest_file(reuse_build),
                "executable": str(binary),
                "executable_sha256": build["executable_sha256"],
            },
        )
    source = source_inventory(root)
    original = environment.file_inventory(root / ".venv")
    guard = (
        root
        / ".novelty-harness/alpha-evidence/20261115/native-guard/macos-guard-77923bb737a26d7b.dylib"
    )
    receipt = json.loads(guard.with_suffix(".json").read_bytes())
    if receipt["machine"] != platform.machine() or receipt[
        "binary_sha256"
    ] != bootstrap.digest_file(guard):
        raise ValueError("prebuilt guard provenance differs")
    runtime = RuntimeManifestV1(
        contract_kind="novcheck-runtime-manifest-v1",
        schema_version=1,
        source_root=root,
        source_sha256=environment.inventory_digest(source),
        environment_sha256=environment.inventory_digest(original),
        executable=binary,
        executable_sha256=bootstrap.digest_file(binary),
        libpython=Path(build["libpython"]),
        libpython_sha256=build["libpython_sha256"],
        helper=root / "scripts/recovery/test_cohort/_entry_helper.py",
        helper_sha256=bootstrap.digest_file(root / "scripts/recovery/test_cohort/_entry_helper.py"),
        guard=guard,
        guard_sha256=bootstrap.digest_file(guard),
        guard_source_sha256=receipt["source_sha256"],
        guard_receipt_sha256=bootstrap.digest_file(guard.with_suffix(".json")),
        uv_lock_sha256=bootstrap.digest_file(root / "uv.lock"),
        python_version="3.12.13",
        machine=platform.machine(),
        platform=receipt["platform"],
        os_observation=DarwinOSObservationV1.model_validate(environment.observe_darwin_os()),
        platform_provenance="GUARD_BUILD_WITH_NATIVE_DARWIN_COMPATIBILITY",
        compiler_receipts=tuple(Path(path) for path in build["compiler_receipts"]),
        files=(),
        symlinks=(),
        source_files=source,
        stdlib_platform=bootstrap.platform_source_path(),
        stdlib_platform_sha256=bootstrap.digest_file(bootstrap.platform_source_path()),
    )
    with bootstrap.admission(root):
        copied = environment.build_test_environment(root, evidence / "runtime", runtime)
    return copied.runtime


def _read_ready(fd: int, deadline: float) -> bytes:
    message = bytearray()
    while time.monotonic() < deadline and len(message) < 144:
        if select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
            part = os.read(fd, 144 - len(message))
            if not part:
                break
            message.extend(part)
    return bytes(message)


def fixed_entry_environment(*, control: str, seed: str, capability_fd: int) -> dict[str, str]:
    environment = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C",
        "LC_ALL": "C",
        "PYTHONHASHSEED": seed,
        "NOVCHECK_COHORT_STARTUP_FD": str(capability_fd),
    }
    if control.startswith("host-"):
        environment["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    return environment


def fixed_entry_case(
    root: Path,
    runtime: RuntimeManifestV1,
    directory: Path,
    control: str,
    *,
    seed: str = "1",
    isolated: bool = False,
    continuation: Path | None = None,
    admitted_run_spec: CohortRunV1 | None = None,
    operation: CoordinatorOperationV1 | None = None,
) -> dict[str, Any]:
    if continuation is not None and control != "ordinary-admission-refusal":
        raise ValueError("owned continuation is limited to its positive refusal control")
    if (control == "coordinator-operation") != (
        admitted_run_spec is not None and operation is not None
    ):
        raise ValueError("coordinator operation requires its exact typed run and command")
    directory.mkdir(parents=True, exist_ok=False)
    if operation is not None:
        bootstrap.write_record_new(directory / "operation.json", operation.model_dump(mode="json"))
    startup_id = (
        control
        if control
        in {
            "diagnostic",
            "public-close",
            "observer",
            "held-gil",
            "constructor-stall",
            "coordinator-canary",
            "metadata-canary",
            "ordinary-admission-refusal",
            "coordinator-operation",
        }
        or control.startswith(("birth-parent-", "host-"))
        else "payload"
    )
    coordinator = control in {
        "coordinator-canary",
        "metadata-canary",
        "ordinary-admission-refusal",
        "coordinator-operation",
    }
    role = 1 if control == "observer" or coordinator else 4
    marker = directory / "payload.marker"
    slots = {"marker": str(marker)}
    argv = [
        str(runtime.executable),
        *(["-I"] if isolated else []),
        "-B",
        "-c",
        startup_script(startup_id, slots),
    ]
    bootstrap.write_record_new(
        directory / "command.json",
        {"control_id": startup_id, "slots": slots, "argv": argv, "role": role},
    )
    from scripts.recovery.test_cohort.owned_control import (
        continuation_admission,
        continuation_record,
    )

    admission = (
        bootstrap.admission(root)
        if continuation is None
        else continuation_admission(root, continuation)
    )
    with admission as lock:
        started_ns = time.monotonic_ns()
        outer_ns = started_ns + (299 if control.startswith("host-") else 12) * 1_000_000_000
        nonce, birth = os.urandom(32).hex(), os.urandom(32).hex()
        if admitted_run_spec is not None:
            spec = admitted_run_spec
            maximum = (
                1800
                if operation is not None and operation.owner.startswith("tests/unit/reporting/")
                else 300
            )
            if (
                spec.source_root != root
                or spec.evidence_root != directory
                or spec.runtime_manifest
                != runtime.executable.parent.parent / "runtime-manifest.json"
                or spec.runtime_sha256 != bootstrap.digest_file(spec.runtime_manifest)
                or spec.source_sha256 != runtime.source_sha256
                or spec.environment_sha256 != runtime.environment_sha256
                or spec.fence != directory / "subject-fence.json"
                or not started_ns < spec.startup_deadline_ns <= started_ns + 5_000_000_000
                or spec.cleanup_deadline_ns + 1_000_000_000 > started_ns + maximum * 1_000_000_000
            ):
                raise ValueError("coordinator run identity/startup/enclosing allowance differs")
            nonce, outer_ns = spec.run_id, spec.cleanup_deadline_ns
        if control.startswith(("birth-parent-", "host-")) or coordinator:
            from scripts.recovery.test_cohort.templates import catalogue_digest

            host = bootstrap.current_host_identity()
            run = (
                admitted_run_spec
                if admitted_run_spec is not None
                else CohortRunV1(
                    contract_kind="novcheck-cohort-run-v1",
                    schema_version=1,
                    run_id=nonce,
                    source_root=root,
                    runtime_manifest=runtime.executable.parent.parent / "runtime-manifest.json",
                    source_sha256=runtime.source_sha256,
                    environment_sha256=runtime.environment_sha256,
                    runtime_sha256=bootstrap.digest_file(
                        runtime.executable.parent.parent / "runtime-manifest.json"
                    ),
                    machine_digest=host["machine_digest"],
                    boot_digest=host["boot_digest"],
                    owner_deadline_ns=outer_ns
                    - (10 if control.startswith("host-") else 2) * 1_000_000_000,
                    startup_deadline_ns=started_ns + 5_000_000_000,
                    cleanup_deadline_ns=outer_ns,
                    owners=(
                        "tests/unit/web/test_macos_guard.py",
                        "tests/unit/web/test_macos_supervision.py",
                        "tests/unit/web/test_macos_live_worker.py",
                        "tests/integration/test_local_cohort_qualification.py",
                    )
                    if control.startswith("host-")
                    else (control,),
                    role_registry_sha256=catalogue_digest(root),
                    evidence_root=directory,
                    fence=directory / "subject-fence.json",
                )
            )
            bootstrap.write_record_new(directory / "run.json", run.model_dump(mode="json"))
        incident = bootstrap.birth_incident(
            run_id=nonce,
            evidence=directory,
            started_ns=started_ns,
            identity=bootstrap.current_host_identity(),
        )
        global_fence = root / ".git" / bootstrap.FENCE_NAME
        if control in {"metadata-canary", "ordinary-admission-refusal"}:
            incident["kind"] = "novcheck-owned-admission-refusal-control-v1"
        if continuation is None:
            bootstrap.write_record_new(global_fence, incident)
            marker_record = incident
        else:
            marker_record = json.loads(global_fence.read_bytes())
            continuation_record(
                root,
                continuation,
                run_id=nonce,
                source=runtime.source_sha256,
                runtime=bootstrap.digest_file(
                    runtime.executable.parent.parent / "runtime-manifest.json"
                ),
                evidence=directory,
            )
        fence_identity = global_fence.stat()
        bootstrap.write_record_new(directory / "outer-intent.json", incident)
        lease_r, lease_w = os.pipe()
        life_r, life_w = os.pipe()
        ready_r, ready_w = os.pipe()
        ack_r, ack_w = os.pipe()
        event_fd = os.open(
            directory / "native-events.jsonl",
            os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_EXCL,
            0o600,
        )
        cap_path = directory / "startup.bin"
        cap_write = os.open(cap_path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
        cap_read = os.open(cap_path, os.O_RDONLY)
        fds = {
            1: lock,
            2: lease_r,
            3: -1 if role == 1 else life_w,
            4: ready_w,
            5: ack_r,
            6: event_fd,
            7: cap_read,
        }
        descriptors: list[dict[str, int]] = []
        for kind, fd in fds.items():
            info = os.fstat(fd) if fd >= 0 else None
            descriptors.append(
                {
                    "kind": kind,
                    "fd": fd if fd >= 0 else 0xFFFFFFFF,
                    "device": info.st_dev if info else 0,
                    "inode": info.st_ino if info else 0,
                }
            )
        helper = runtime.helper
        helper_sha = runtime.helper_sha256
        if control == "missing-helper":
            helper = directory / "missing-helper.py"
        if control == "raising-helper":
            helper = directory / "raising-helper.py"
            helper.write_text("raise RuntimeError('fixed startup rejection')\n")
            helper_sha = bootstrap.digest_file(helper)
        frame = StartupFrameV1.model_validate(
            {
                "role": role,
                "run_nonce": nonce,
                "birth_nonce": birth,
                "source_sha256": runtime.source_sha256,
                "environment_sha256": bootstrap.digest_file(
                    runtime.executable.parent.parent / "runtime-manifest.json"
                ),
                "argv_sha256": argv_digest(tuple(argv)),
                "helper_sha256": helper_sha,
                "guard_sha256": runtime.guard_sha256,
                "outer_deadline_ns": outer_ns,
                "startup_deadline_ns": admitted_run_spec.startup_deadline_ns
                if admitted_run_spec is not None
                else started_ns + 5_000_000_000,
                "descriptors": descriptors,
                "paths": [
                    {"kind": i, "path": str(path)}
                    for i, path in enumerate(
                        (
                            root,
                            runtime.executable.parent.parent,
                            helper,
                            runtime.guard,
                            directory,
                            directory / "subject-fence.json",
                        ),
                        1,
                    )
                ],
            }
        )
        data = bytearray(encode_frame(frame))
        if control == "wrong-role":
            data[16:20] = struct.pack(">I", 999)
        elif control == "wrong-endpoint":
            # Descriptor1 inode, after header/role/digests/deadlines/count.
            position = 16 + 4 + 7 * 32 + 16 + 4 + 16
            data[position : position + 8] = struct.pack(">Q", descriptors[0]["inode"] + 1)
        elif control == "wrong-argv":
            data[20 + 4 * 32 : 20 + 5 * 32] = b"\0" * 32
        elif control in ("noncanonical-path", "noncanonical-parent-path"):
            # Preserve every other field while introducing a dot component in
            # the first path; Python's encoder itself refuses this representation.
            size = struct.unpack(">I", data[440:444])[0]
            prefix = b"/." if control == "noncanonical-path" else b"/private/.."
            data[440:444] = struct.pack(">I", size + len(prefix))
            data[444:444] = prefix
            data[12:16] = struct.pack(">I", len(data) - 16)
        os.write(cap_write, data)
        os.fsync(cap_write)
        os.close(cap_write)
        env = fixed_entry_environment(control=control, seed=seed, capability_fd=cap_read)
        if control == "missing-capability":
            env.pop("NOVCHECK_COHORT_STARTUP_FD")
        raw_wait: tuple[int, int] | None = None
        wait_ns: int | None = None
        eof_ns: int | None = None
        ready = b""
        actual_ack = False
        pin_observed = observer_eof = held_gil_observed = False
        proc: subprocess.Popen[bytes] | None = None
        failure: str | None = None
        hard_seconds = (
            max(0.001, (outer_ns - time.monotonic_ns()) / 1e9 + 1)
            if admitted_run_spec is not None or control.startswith("host-")
            else 14
        )
        with bootstrap.hard_deadline(hard_seconds):
            try:
                with (directory / "stdout.log").open("xb") as output:
                    proc = subprocess.Popen(
                        argv,
                        cwd=root,
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=output,
                        stderr=subprocess.STDOUT,
                        pass_fds=tuple(fd for fd in fds.values() if fd >= 0),
                        start_new_session=True,
                    )
                    for fd in (lease_r, life_w, ready_w, ack_r, event_fd, cap_read):
                        os.close(fd)
                    lease_r = life_w = ready_w = ack_r = event_fd = cap_read = -1
                    ready = _read_ready(
                        ready_r, min(started_ns / 1e9 + 5.5, time.monotonic() + 5.5)
                    )
                    expected = (
                        b"NVCHRDY1"
                        + bytes.fromhex(nonce)
                        + bytes.fromhex(birth)
                        + struct.pack(">II", proc.pid, role)
                        + bytes.fromhex(frame.argv_sha256)
                        + bytes.fromhex(helper_sha)
                    )
                    if ready:
                        if ready != expected:
                            raise ValueError("foreign native startup READY")
                        if control != "missing-ack":
                            ack = b"NVCHKACK" + bytes.fromhex(nonce) + bytes.fromhex(birth)
                            os.write(
                                ack_w, b"BAD_ACK!" + ack[8:] if control == "wrong-ack" else ack
                            )
                            actual_ack = True
                    while time.monotonic_ns() < outer_ns:
                        if (
                            control in ("public-close", "observer")
                            and marker.exists()
                            and not pin_observed
                            and not observer_eof
                        ):
                            observed = os.waitpid(proc.pid, os.WNOHANG)
                            if observed[0]:
                                raw_wait, wait_ns = observed, time.monotonic_ns()
                                break
                            readable = bool(select.select([life_r], [], [], 0)[0])
                            if control == "public-close":
                                if readable:
                                    raise ValueError(
                                        "public close released lifetime before actual process exit"
                                    )
                                pin_observed = True
                            else:
                                if not readable or os.read(life_r, 1) != b"":
                                    raise ValueError("observer retained a lifetime writer")
                                observer_eof = True
                        if control == "held-gil" and lease_w >= 0:
                            events = (directory / "native-events.jsonl").read_text()
                            if '"event":"FIXED_HELD_GIL"' in events:
                                held_gil_observed = True
                                os.close(lease_w)
                                lease_w = -1
                        observed = os.waitpid(proc.pid, os.WNOHANG)
                        if observed[0]:
                            raw_wait, wait_ns = observed, time.monotonic_ns()
                            break
                        time.sleep(0.005)
                    if raw_wait is None:
                        raise TimeoutError("fixed startup control outer budget")
                    if (
                        select.select([life_r], [], [], max(0, outer_ns / 1e9 - time.monotonic()))[
                            0
                        ]
                        and os.read(life_r, 1) == b""
                    ):
                        eof_ns = time.monotonic_ns()
            except Exception as exc:
                failure = f"{type(exc).__name__}: {exc}"
            finally:
                if proc is not None and raw_wait is None:
                    observed = os.waitpid(proc.pid, os.WNOHANG)
                    if not observed[0]:
                        os.kill(proc.pid, signal.SIGKILL)
                        observed = os.waitpid(proc.pid, 0)
                    raw_wait, wait_ns = observed, time.monotonic_ns()
                if proc is not None and raw_wait is not None:
                    proc.returncode = os.waitstatus_to_exitcode(raw_wait[1])
                for fd in (
                    lease_r,
                    lease_w,
                    life_w,
                    ready_w,
                    ack_r,
                    event_fd,
                    cap_read,
                    ready_r,
                    ack_w,
                ):
                    if fd >= 0:
                        os.close(fd)
                if (
                    eof_ns is None
                    and select.select([life_r], [], [], 0.5)[0]
                    and os.read(life_r, 1) == b""
                ):
                    eof_ns = time.monotonic_ns()
                os.close(life_r)
        actual = os.waitstatus_to_exitcode(raw_wait[1]) if raw_wait else None
        result: dict[str, Any] = {
            "contract_kind": "novcheck-fixed-entry-control-v1",
            "schema_version": 1,
            "control": control,
            "role": role,
            "actual_pid": proc.pid if proc else None,
            "raw_wait": raw_wait,
            "exit_code": actual,
            "wait_ns": wait_ns,
            "natural_eof_ns": eof_ns,
            "native_ready": bool(ready),
            "ack_sent": actual_ack,
            "payload_marker": marker.exists(),
            "pin_retained_after_public_close": pin_observed,
            "observer_zero_writers_observed": observer_eof,
            "actual_held_gil_observed": held_gil_observed,
            "failure": failure,
            "subject_fence_retained": (directory / "subject-fence.json").exists(),
        }
        complete = raw_wait is not None and eof_ns is not None
        if control == "coordinator-operation":
            terminal = directory / "operation-terminal.json"
            complete = (
                complete
                and terminal.is_file()
                and json.loads(terminal.read_bytes()).get("all_child_cleanup_accounted") is True
            )
        if control == "metadata-canary":
            for intent in directory.glob("metadata-canary/metadata-*/intent.json"):
                tool = intent.with_name("receipt.json")
                if not tool.is_file() or not json.loads(tool.read_bytes()).get("cleanup_complete"):
                    complete = False
        if control == "ordinary-admission-refusal":
            proof = directory / "fixed-control.json"
            complete = (
                complete
                and proof.is_file()
                and json.loads(proof.read_bytes()).get("state") == "ACTUAL_ORDINARY_FENCE_REFUSAL"
            )
        if complete:
            current = global_fence.lstat()
            if (current.st_dev, current.st_ino) == (
                fence_identity.st_dev,
                fence_identity.st_ino,
            ) and json.loads(global_fence.read_bytes()) == marker_record:
                global_fence.unlink()
            else:
                complete = False
        result["outer_cleanup_complete"] = complete
        bootstrap.write_record_new(directory / "receipt.json", result)
        if not complete:
            raise RuntimeError("unobserved outer cleanup; global fence retained")
        return result


def qualify_native_entry(
    *, root: Path, evidence: Path, runtime: RuntimeManifestV1 | None = None
) -> dict[str, Any]:
    root, evidence = root.resolve(), evidence.resolve()
    evidence.mkdir(parents=True, exist_ok=False)
    outcomes: list[dict[str, Any]] = []
    with bootstrap.hard_deadline(300):
        if runtime is None:
            runtime = prepare_runtime(root, evidence)
        else:
            if source_inventory(root) != runtime.source_files:
                raise ValueError("reused runtime source authority changed")
            environment.verify_runtime_inventory(
                runtime,
                manifest_sha256=bootstrap.digest_file(
                    runtime.executable.parent.parent / "runtime-manifest.json"
                ),
            )
        for control in (
            "missing-capability",
            "missing-helper",
            "raising-helper",
            "wrong-role",
            "wrong-endpoint",
            "wrong-argv",
            "noncanonical-path",
            "noncanonical-parent-path",
            "wrong-ack",
            "missing-ack",
        ):
            result = fixed_entry_case(root, runtime, evidence / control, control)
            assert result["exit_code"] in (70, 71) and not result["payload_marker"], result
            assert result["failure"] is None, result
            if control in ("wrong-ack", "missing-ack"):
                assert result["native_ready"], result
            outcomes.append(result)
        diagnostics: list[dict[str, Any]] = []
        for label, seed, isolated in (
            ("seed1-a", "1", False),
            ("seed1-b", "1", False),
            ("seed2", "2", False),
            ("isolated-invalid-seed", "invalid", True),
        ):
            result = fixed_entry_case(
                root, runtime, evidence / label, "diagnostic", seed=seed, isolated=isolated
            )
            assert (
                result["exit_code"] == 0 and result["payload_marker"] and result["failure"] is None
            ), result
            diagnostic = json.loads((evidence / label / "stdout.log").read_bytes())
            assert Path(diagnostic["executable"]) == runtime.executable, diagnostic
            assert Path(diagnostic["prefix"]) == runtime.executable.parent.parent, diagnostic
            assert Path(diagnostic["pydantic_origin"]).is_relative_to(
                runtime.executable.parent.parent
            ), diagnostic
            assert (
                Path(diagnostic["application_origin"]) == root / "src/novelty_harness/__init__.py"
            ), diagnostic
            assert abs(diagnostic["native_ns"] - diagnostic["python_ns"]) < 10_000_000, diagnostic
            assert diagnostic["dont_write_bytecode"] == 1 and diagnostic["isolated"] == int(
                isolated
            ), diagnostic
            if isolated:
                assert (
                    diagnostic["ignore_environment"] == 1 and diagnostic["seed_env"] == "invalid"
                ), diagnostic
            diagnostics.append(diagnostic)
            outcomes.append(result)
        assert diagnostics[0]["hash"] == diagnostics[1]["hash"] != diagnostics[2]["hash"], (
            diagnostics
        )
        for control in ("public-close", "observer", "held-gil", "constructor-stall"):
            result = fixed_entry_case(root, runtime, evidence / control, control)
            assert result["failure"] is None, result
            if control in ("public-close", "observer"):
                assert result["exit_code"] == 0 and result["payload_marker"], result
                assert (
                    result["pin_retained_after_public_close"]
                    or result["observer_zero_writers_observed"]
                ), result
            elif control == "held-gil":
                assert result["actual_held_gil_observed"] and result["exit_code"] == 71, result
            else:
                assert (
                    result["exit_code"] == 71
                    and result["subject_fence_retained"]
                    and not result["payload_marker"]
                ), result
                events = [
                    json.loads(line)
                    for line in (evidence / control / "native-events.jsonl")
                    .read_text()
                    .splitlines()
                ]
                fixture = [event for event in events if event["event"] == "FIXED_PREEXEC_STALL"]
                deadline = [event for event in events if event["event"] == "STARTUP_DEADLINE"]
                assert fixture and deadline and result["wait_ns"] < fixture[0]["first"], result
                assert result["natural_eof_ns"] >= fixture[0]["first"] - 200_000_000, result
                bootstrap.write_record_new(
                    evidence / control / "subject-disposition.json",
                    {
                        "state": "INCOMPLETE",
                        "birth": "PENDING",
                        "child_exit_status": None,
                        "child_reaper": None,
                        "child_terminal_receipt": None,
                        "separate_outer_natural_quiescence": True,
                    },
                )
            outcomes.append(result)
    summary: dict[str, Any] = {
        "state": "QUALIFIED_FIXED_NATIVE_ENTRY_CONTROLS",
        "controls": len(outcomes),
        "runtime": str(runtime.executable),
        "diagnostics": diagnostics,
        "not_general_cohort_or_T8_T9_qualification": True,
    }
    bootstrap.write_record_new(evidence / "result.json", summary)
    return summary
