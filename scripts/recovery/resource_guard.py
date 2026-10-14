"""Sequential timeout supervisor; does not import the application.

Execution policy v3 imposes no memory limits or memory preflight. Versions 1/2
remain replay-only definitions for historical receipts; execution always uses v3.
Receipts describe execution only, never repository acceptance or report authority.
"""

import argparse
import ctypes
import errno
import fcntl
import hashlib
import json
import math
import os
import re
import select
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class HistoricalResourceLimits:
    soft_bytes: int = 1_500_000_000
    hard_bytes: int = 2_000_000_000
    min_headroom_bytes: int = 1_500_000_000
    # Zero preserves the original identical launch/runtime floor. An explicit
    # calibrated recipe can reserve more before dispatch than during execution.
    launch_headroom_bytes: int = 0
    max_swap_bytes: int = 2_000_000_000
    sample_seconds: float = 0.1
    timeout_seconds: float = 60
    grace_seconds: float = 0.5
    # Versions 1/2 are retained solely for interpreting historical receipts.
    policy_version: int = 2
    allow_warning: bool = False
    max_paging_bytes_per_second: int = 16_000_000
    paging_window_seconds: float = 3.0

    def __post_init__(self):
        if self.policy_version == 3:
            if not all(
                math.isfinite(value) and value > 0
                for value in (self.sample_seconds, self.timeout_seconds, self.grace_seconds)
            ):
                raise ValueError("poll interval, timeout and grace must be finite and positive")
            # Compatibility arguments cannot restore a memory restriction.
            for name in (
                "soft_bytes",
                "hard_bytes",
                "min_headroom_bytes",
                "launch_headroom_bytes",
                "max_swap_bytes",
                "max_paging_bytes_per_second",
                "paging_window_seconds",
            ):
                object.__setattr__(self, name, 0)
            object.__setattr__(self, "allow_warning", True)
            return
        if not all(math.isfinite(value) for value in asdict(self).values()):
            raise ValueError("limits must be finite")
        if not 0 < self.soft_bytes <= self.hard_bytes <= 3_000_000_000:
            raise ValueError("memory limits must be positive and at most 3 GB")
        if not 0 < self.sample_seconds <= 0.2:
            raise ValueError("sample cadence must be at most 0.2 seconds")
        if min(self.min_headroom_bytes, self.timeout_seconds, self.grace_seconds) <= 0:
            raise ValueError("headroom, timeout and grace must be positive")
        if self.launch_headroom_bytes < 0:
            raise ValueError("launch headroom cannot be negative")
        if self.max_swap_bytes < 0:
            raise ValueError("swap limit cannot be negative")
        if self.policy_version not in (1, 2) or type(self.allow_warning) is not bool:
            raise ValueError("invalid risk policy")
        if self.max_paging_bytes_per_second <= 0 or self.paging_window_seconds < 1:
            raise ValueError("paging policy requires a positive rate and one-second window")
        # Medium warning execution is calibrated only after a measured small
        # attempt; require extra native headroom while retaining runtime stops.
        warning_headroom = (
            1_500_000_000
            if self.soft_bytes > 256_000_000 or self.hard_bytes > 384_000_000
            else 1_000_000_000
        )
        calibrated_small_report = (
            self.launch_headroom_bytes >= 1_400_000_000
            and self.soft_bytes <= 320_000_000
            and self.hard_bytes <= 448_000_000
            and (self.soft_bytes > 256_000_000 or self.hard_bytes > 384_000_000)
        )
        calibrated_ir = self.launch_headroom_bytes >= 1_500_000_000
        calibrated_validation = (
            self.launch_headroom_bytes >= 1_700_000_000 and self.soft_bytes > 640_000_000
        )
        warning_soft = (
            704_000_000 if calibrated_validation else 640_000_000 if calibrated_ir else 384_000_000
        )
        warning_hard = 896_000_000 if calibrated_ir else 512_000_000
        if calibrated_validation:
            # Measured complete report validation reached 650 MB. Retain the
            # existing hard ceiling and require extra launch/runtime reserves.
            warning_headroom = 1_100_000_000
        elif calibrated_ir:
            warning_headroom = 1_000_000_000
        elif calibrated_small_report:
            # Measured smaller native report load: narrower caps, explicit
            # launch reserve, and more runtime reserve than the IR profile.
            warning_headroom = 1_100_000_000
        if self.allow_warning and (
            self.policy_version != 2
            or self.soft_bytes > warning_soft
            or self.hard_bytes > warning_hard
            or self.min_headroom_bytes < warning_headroom
        ):
            raise ValueError("warning-pressure execution exceeds bounded profile or headroom")


@dataclass(frozen=True)
class ResourceLimits(HistoricalResourceLimits):
    """Current execution: only polling, timeout and cleanup grace govern lifetime."""

    policy_version: int = 3

    def __post_init__(self):
        object.__setattr__(self, "policy_version", 3)
        super().__post_init__()


@dataclass(frozen=True)
class ResourceSample:
    monotonic_seconds: float
    rss_bytes: int
    footprint_bytes: int
    peak_footprint_bytes: int
    pressure: int | None
    headroom_bytes: int | None
    swap_bytes: int | None
    pids: tuple[int, ...]
    pageins_bytes: int | None = None
    pageouts_bytes: int | None = None
    swapins_bytes: int | None = None
    swapouts_bytes: int | None = None


@dataclass(frozen=True)
class RunReceipt:
    state: str
    reason: str | None
    returncode: int | None
    elapsed_seconds: float
    peak_rss_bytes: int
    peak_footprint_bytes: int
    samples: int
    command_sha256: str
    source_commit: str
    source_diff_sha256: str
    source_tree_sha256: str
    cleanup_complete: bool
    limits: ResourceLimits


def stop_reason(sample: ResourceSample, limits: ResourceLimits) -> str | None:
    if limits.policy_version == 3:
        return None
    peak = max(sample.rss_bytes, sample.footprint_bytes, sample.peak_footprint_bytes)
    if peak >= limits.hard_bytes:
        return "HARD_MEMORY_LIMIT"
    if peak >= limits.soft_bytes:
        return "SOFT_MEMORY_LIMIT"
    if sample.pressure != 1 and not (
        limits.policy_version == 2 and limits.allow_warning and sample.pressure == 2
    ):
        return "MEMORY_PRESSURE_UNKNOWN" if sample.pressure is None else "MEMORY_PRESSURE"
    if sample.headroom_bytes is None or sample.swap_bytes is None:
        return "UNKNOWN_SYSTEM_MEMORY"
    if sample.headroom_bytes < limits.min_headroom_bytes:
        return "LOW_HEADROOM"
    if limits.policy_version == 1 and sample.swap_bytes > limits.max_swap_bytes:
        return "SWAP_LIMIT"
    return None


class RiskMonitor:
    """Replayable capacity/paging decisions; allocated swap is not a v2 veto.

    Output paging includes page-outs and swap-outs conservatively. A three-second
    rolling window avoids treating a single counter burst as sustained thrashing.
    Critical/unknown pressure, unreadable counters and low headroom stop at once.
    """

    def __init__(self, limits: ResourceLimits):
        self.limits = limits
        self.history: list[ResourceSample] = []
        self.started: float | None = None

    def ready(self, sample: ResourceSample) -> bool:
        return self.limits.policy_version in (1, 3) or (
            self.started is not None
            and sample.monotonic_seconds - self.started >= self.limits.paging_window_seconds
        )

    def check(self, sample: ResourceSample) -> str | None:
        reason = stop_reason(sample, self.limits)
        if reason or self.limits.policy_version in (1, 3):
            return reason
        counters = ("pageins_bytes", "pageouts_bytes", "swapins_bytes", "swapouts_bytes")
        if any(
            type(getattr(sample, key)) is not int or getattr(sample, key) < 0 for key in counters
        ):
            return "PAGING_UNKNOWN"
        if self.started is None:
            self.started = sample.monotonic_seconds
        if self.history:
            previous = self.history[-1]
            if sample.monotonic_seconds <= previous.monotonic_seconds or any(
                getattr(sample, key) < getattr(previous, key) for key in counters
            ):
                return "PAGING_COUNTER_INVALID"
        self.history.append(sample)
        window = self.limits.paging_window_seconds
        while len(self.history) > 2 and (
            sample.monotonic_seconds - self.history[1].monotonic_seconds >= window
        ):
            self.history.pop(0)
        first = self.history[0]
        elapsed = sample.monotonic_seconds - first.monotonic_seconds
        if elapsed >= window:
            output_rate = (
                sample.pageouts_bytes
                - first.pageouts_bytes
                + sample.swapouts_bytes
                - first.swapouts_bytes
            ) / elapsed
            input_rate = (sample.swapins_bytes - first.swapins_bytes) / elapsed
            swap_growth = max(0, sample.swap_bytes - first.swap_bytes) / elapsed
            paging_rate = max(output_rate, swap_growth)
            # Moderate background paging is only dangerous with shrinking
            # capacity or growing children; severe paging remains an absolute stop.
            headroom_loss = first.headroom_bytes - sample.headroom_bytes
            process_growth = max(sample.rss_bytes, sample.footprint_bytes) - max(
                first.rss_bytes, first.footprint_bytes
            )
            capacity_risk = (
                sample.headroom_bytes < self.limits.min_headroom_bytes + self.limits.soft_bytes
                or headroom_loss >= 128_000_000
                or (
                    process_growth >= 64_000_000
                    and max(sample.rss_bytes, sample.footprint_bytes)
                    >= 0.75 * self.limits.soft_bytes
                )
            )
            if paging_rate >= 4 * self.limits.max_paging_bytes_per_second or (
                paging_rate >= self.limits.max_paging_bytes_per_second and capacity_risk
            ):
                return "SUSTAINED_PAGING"
            if input_rate >= 16 * self.limits.max_paging_bytes_per_second or (
                input_rate >= 4 * self.limits.max_paging_bytes_per_second and capacity_risk
            ):
                return "SUSTAINED_SWAPINS"
        return None


def execution_limits(limits: ResourceLimits) -> ResourceLimits:
    """Preserve lifecycle options; force unrestricted memory policy for every run."""
    return ResourceLimits(
        sample_seconds=limits.sample_seconds,
        timeout_seconds=limits.timeout_seconds,
        grace_seconds=limits.grace_seconds,
    )


def approved_local_limits(limits: ResourceLimits) -> bool:
    if limits.policy_version == 3:
        return True
    headroom = (
        1_000_000_000
        if limits.policy_version == 2
        and limits.allow_warning
        and (
            (limits.soft_bytes <= 256_000_000 and limits.hard_bytes <= 384_000_000)
            or (
                limits.launch_headroom_bytes >= 1_500_000_000
                and limits.soft_bytes <= 640_000_000
                and limits.hard_bytes <= 896_000_000
            )
        )
        else 1_500_000_000
    )
    if (
        limits.policy_version == 2
        and limits.allow_warning
        and 1_400_000_000 <= limits.launch_headroom_bytes < 1_500_000_000
        and limits.soft_bytes <= 320_000_000
        and limits.hard_bytes <= 448_000_000
        and (limits.soft_bytes > 256_000_000 or limits.hard_bytes > 384_000_000)
    ):
        headroom = 1_100_000_000
    if (
        limits.policy_version == 2
        and limits.allow_warning
        and limits.launch_headroom_bytes >= 1_700_000_000
        and 640_000_000 < limits.soft_bytes <= 704_000_000
        and limits.hard_bytes <= 896_000_000
    ):
        headroom = 1_100_000_000
    return (
        limits.soft_bytes <= 1_500_000_000
        and limits.hard_bytes <= 2_000_000_000
        and limits.min_headroom_bytes >= headroom
        and limits.sample_seconds <= 0.1
        and (limits.policy_version == 2 or limits.max_swap_bytes <= 2_000_000_000)
        and limits.max_paging_bytes_per_second <= 16_000_000
        and limits.paging_window_seconds == 3.0
    )


def _output(command: tuple[str, ...]) -> str:
    return subprocess.check_output(command, text=True, stderr=subprocess.PIPE, timeout=2)


def _process_table(*, parents: bool) -> str:
    columns = "pid=,ppid=,pgid=,stat=" if parents else "pid=,pgid=,stat="
    try:
        return _output(("/bin/ps", "-axo", columns))
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        if sys.platform != "linux":
            raise  # Unavailable membership remains unknown; never claim cleanup.
        # Independent native membership observation when ps is unavailable during
        # interruption/cleanup. Ignore only confirmed process-departure races.
        rows = []
        for entry in Path("/proc").iterdir():
            if not entry.name.isdecimal():
                continue
            try:
                stat = (entry / "stat").read_text()
            except (FileNotFoundError, ProcessLookupError):
                continue
            values = stat[stat.rindex(")") + 2 :].split()
            state, parent, group = values[:3]
            columns = (entry.name, parent, group, state) if parents else (entry.name, group, state)
            rows.append(" ".join(columns))
        return "\n".join(rows)


class _NativePidfds:
    """Linux libc's public pidfd ABI; this Python build omits os.pidfd_open."""

    def __init__(self):
        if sys.platform != "linux":
            raise RuntimeError("incarnation-bound supervision is not qualified on this platform")
        self.library = ctypes.CDLL("libc.so.6", use_errno=True)
        self.library.pidfd_open.argtypes = [ctypes.c_int, ctypes.c_uint]
        self.library.pidfd_open.restype = ctypes.c_int
        self.library.pidfd_send_signal.argtypes = [
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint,
        ]
        self.library.pidfd_send_signal.restype = ctypes.c_int

    def open(self, pid):
        descriptor = self.library.pidfd_open(pid, 0)
        if descriptor < 0:
            raise OSError(ctypes.get_errno(), "native process handle unavailable")
        return descriptor

    def send(self, descriptor, signum):
        if self.library.pidfd_send_signal(descriptor, signum, None, 0) != 0:
            raise OSError(ctypes.get_errno(), "native process signal failed")

    def alive(self, descriptor):
        poll = select.poll()
        poll.register(descriptor, select.POLLIN)
        return not poll.poll(0)


def _birth(pid):
    try:
        text = (Path("/proc") / str(pid) / "stat").read_text()
    except (FileNotFoundError, ProcessLookupError):
        return None
    values = text[text.rindex(")") + 2 :].split()
    # parent, group, session, state, kernel start ticks; identity is pid+ticks.
    return (int(values[1]), int(values[2]), int(values[3]), values[0], values[19])


class _OwnedProcessTree:
    """Trusted native handles from an observed launched family, never bare PIDs."""

    def __init__(self, root, native=None):
        self.root = root
        self.native = _NativePidfds() if native is None else native
        self.bound = {}
        self.root_birth = None

    def bind(self, pid, birth):
        descriptor = self.native.open(pid)
        try:
            after = _birth(pid)
            if after is None or (after[:3], after[4]) != (birth[:3], birth[4]):
                return False
            self.bound[pid] = (birth, descriptor)
            descriptor = None
            return True
        finally:
            if descriptor is not None:
                os.close(descriptor)

    def observe(self, rows):
        if self.root_birth is None:
            birth = _birth(self.root)
            if birth is None or birth[0] != os.getpid() or birth[1:3] != (self.root, self.root):
                raise RuntimeError("launched native process ownership unavailable")
            if not self.bind(self.root, birth):
                raise RuntimeError("launched process incarnation changed")
            self.root_birth = birth
        living = set()
        live_births = {}
        for pid, (birth, descriptor) in list(self.bound.items()):
            if not self.native.alive(descriptor):
                os.close(descriptor)
                del self.bound[pid]
                continue
            current = _birth(pid)
            if current is None:
                if self.native.alive(descriptor):
                    raise RuntimeError("live process incarnation unavailable")
                os.close(descriptor)
                del self.bound[pid]
                continue
            if current[4] != birth[4]:
                # A reused number is never an incarnation continuation.
                os.close(descriptor)
                del self.bound[pid]
                continue
            if current[3] != "Z":
                living.add(pid)
                live_births[pid] = current
        root_current = _birth(self.root)
        root_anchor = root_current is not None and (root_current[:3], root_current[4]) == (
            self.root_birth[:3],
            self.root_birth[4],
        )
        group_anchor = root_anchor or any(
            current[1:3] == (self.root, self.root) for current in live_births.values()
        )
        while True:
            changed = False
            for raw_pid, raw_parent, raw_group, state in rows:
                pid, parent, group = int(raw_pid), int(raw_parent), int(raw_group)
                if state.startswith("Z") or pid in living:
                    continue
                if parent not in living and not (group_anchor and group == self.root):
                    continue
                # An existing native handle is never rebound from bare known
                # numbers. Newly discovered identities require fresh ancestry.
                if pid in self.bound:
                    continue
                birth = _birth(pid)
                if birth is None or birth[:2] != (parent, group) or birth[3] == "Z":
                    continue
                try:
                    bound = self.bind(pid, birth)
                except ProcessLookupError:
                    continue
                if bound:
                    living.add(pid)
                    changed = True
            if not changed:
                return tuple(sorted(living))

    def send(self, pid, signum):
        if pid not in self.bound:
            raise RuntimeError("unverified process cannot be signalled")
        birth, descriptor = self.bound[pid]
        # The kernel handle addresses its exact incarnation even across an
        # observation-to-signal PID reuse; never use numeric kill/killpg here.
        try:
            self.native.send(descriptor, signum)
        except ProcessLookupError:
            pass

    def close(self):
        for birth, descriptor in self.bound.values():
            os.close(descriptor)
        self.bound.clear()


_OWNED_TREE = ContextVar("novcheck_owned_process_tree", default=None)


def group_members(pgid: int) -> tuple[int, ...]:
    table = _process_table(parents=False)
    return tuple(
        int(pid)
        for line in table.splitlines()
        for pid, group, state in [line.split()]
        if int(group) == pgid and not state.startswith("Z")
    )


def process_tree_members(pgid: int, known: set[int]) -> tuple[int, ...]:
    table = _process_table(parents=True)
    rows = [line.split() for line in table.splitlines()]
    owner = _OWNED_TREE.get()
    if owner is not None and owner.root == pgid:
        return owner.observe(rows)
    living = {int(pid) for pid, parent, group, state in rows if not state.startswith("Z")}
    # A caller's unbound remembered number is not process-incarnation evidence.
    selected = {pgid} & living
    while True:
        expanded = selected | {
            int(pid)
            for pid, parent, group, state in rows
            if int(parent) in selected or int(group) == pgid
        }
        expanded &= living
        if expanded == selected:
            return tuple(sorted(selected))
        selected = expanded


# Exact RUSAGE_INFO_V4 layout from the installed macOS SDK sys/resource.h.
_RUSAGE_FIELDS = (
    "user_time system_time pkg_idle_wkups interrupt_wkups pageins wired_size "
    "resident_size phys_footprint proc_start_abstime proc_exit_abstime child_user_time "
    "child_system_time child_pkg_idle_wkups child_interrupt_wkups child_pageins "
    "child_elapsed_abstime diskio_bytesread diskio_byteswritten cpu_time_qos_default "
    "cpu_time_qos_maintenance cpu_time_qos_background cpu_time_qos_utility "
    "cpu_time_qos_legacy cpu_time_qos_user_initiated cpu_time_qos_user_interactive "
    "billed_system_time serviced_system_time logical_writes lifetime_max_phys_footprint "
    "instructions cycles billed_energy serviced_energy interval_max_phys_footprint runnable_time"
).split()


class _Rusage(ctypes.Structure):
    _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [
        (name, ctypes.c_uint64) for name in _RUSAGE_FIELDS
    ]


class MacCollector:
    def __init__(self):
        if sys.platform != "darwin":
            raise RuntimeError("native collector requires macOS")
        self.libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        self.libproc.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        self.libproc.proc_pid_rusage.restype = ctypes.c_int
        self.peaks: dict[int, int] = {}
        self.known: set[int] = set()

    def __call__(self, pgid: int | None) -> ResourceSample:
        pressure = int(_output(("/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level")))
        vm = _output(("/usr/bin/vm_stat",))
        page_size = int(re.search(r"page size of (\d+) bytes", vm).group(1))
        # Conservative estimate, explicitly excludes compressed/speculative/purgeable pages.
        free = int(re.search(r"Pages free:\s+(\d+)", vm).group(1))
        inactive = int(re.search(r"Pages inactive:\s+(\d+)", vm).group(1))
        swap = _output(("/usr/sbin/sysctl", "vm.swapusage"))
        used, unit = re.search(r"used\s*=\s*([\d.]+)([KMGT])", swap).groups()
        swap_bytes = int(float(used) * 1024 ** ("KMGT".index(unit) + 1))
        rss = footprint = 0
        pids = process_tree_members(pgid, self.known) if pgid else ()
        self.known = set(pids)
        for pid in pids:
            usage = _Rusage()
            if self.libproc.proc_pid_rusage(pid, 4, ctypes.byref(usage)) != 0:
                error = ctypes.get_errno()
                if error == errno.ESRCH or pid not in process_tree_members(pid, set()):
                    continue  # Independently confirmed gone/zombie, including macOS EPERM race.
                raise OSError(ctypes.get_errno(), "cannot sample child memory")
            rss += usage.resident_size
            footprint += usage.phys_footprint
            self.peaks[pid] = max(self.peaks.get(pid, 0), usage.lifetime_max_phys_footprint)
        self.peaks = {pid: peak for pid, peak in self.peaks.items() if pid in pids}
        return ResourceSample(
            time.monotonic(),
            rss,
            footprint,
            sum(self.peaks.values()),
            pressure,
            (free + inactive) * page_size,
            swap_bytes,
            pids,
            *(
                int(re.search(rf"{name}:\s+(\d+)", vm).group(1)) * page_size
                for name in ("Pageins", "Pageouts", "Swapins", "Swapouts")
            ),
        )


def _anchor_children():
    # Only this isolated anchor launches the workload. It runs no ps/helper
    # subprocesses, so adopted direct children belong to this execution alone.
    path = Path(f"/proc/self/task/{os.getpid()}/children")
    return tuple(int(value) for value in path.read_text().split())


def _owned_anchor(recipe_path):
    """Dedicated Linux subreaper; the shared calling process is never changed."""
    recipe = json.loads(recipe_path.read_text())
    command = tuple(recipe["command"])
    native = _NativePidfds()
    library = native.library
    library.prctl.argtypes = [ctypes.c_int, *([ctypes.c_ulong] * 4)]
    library.prctl.restype = ctypes.c_int
    # PR_SET/GET_CHILD_SUBREAPER, public Linux prctl ABI; establish before fork.
    if library.prctl(36, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "dedicated subreaper unavailable")
    enabled = ctypes.c_int()
    if library.prctl(37, ctypes.addressof(enabled), 0, 0, 0) != 0 or enabled.value != 1:
        raise RuntimeError("dedicated subreaper not established")
    stopping = False

    def interrupted(signum, frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    process = subprocess.Popen(command, cwd=recipe["cwd"])
    ready_path = Path(recipe["ready_path"])
    ready_temp = ready_path.with_suffix(".partial")
    with ready_temp.open("x") as stream:
        json.dump(
            {
                "anchor_pid": os.getpid(),
                "command_pid": process.pid,
                "command_sha256": hashlib.sha256(json.dumps(command).encode()).hexdigest(),
                "subreaper_verified": True,
            },
            stream,
        )
        stream.flush()
        os.fsync(stream.fileno())
    os.link(ready_temp, ready_path)  # Atomic no-clobber publication.
    handles = {}
    command_exit = None
    descendants_after_exit = False
    cleanup_complete = False
    cleanup_started = None
    error = None
    try:
        while True:
            command_exit = process.poll()
            children = _anchor_children()
            if command_exit is not None and children:
                descendants_after_exit = True
            if stopping or command_exit is not None:
                if cleanup_started is None:
                    cleanup_started = time.monotonic()
                for pid in children:
                    if pid not in handles:
                        before = _birth(pid)
                        if before is None:
                            continue
                        if before[0] != os.getpid():
                            raise RuntimeError("foreign direct child in dedicated anchor")
                        try:
                            fd = native.open(pid)
                        except ProcessLookupError:
                            continue
                        after = _birth(pid)
                        if after is None or (after[:3], after[4]) != (before[:3], before[4]):
                            os.close(fd)
                            continue
                        handles[pid] = fd
                signum = (
                    signal.SIGKILL
                    if time.monotonic() - cleanup_started >= recipe["grace_seconds"]
                    else signal.SIGTERM
                )
                for pid, fd in list(handles.items()):
                    if native.alive(fd):
                        try:
                            native.send(fd, signum)
                        except ProcessLookupError:
                            pass
                    else:
                        if pid != process.pid:
                            try:
                                os.waitpid(pid, os.WNOHANG)
                            except ChildProcessError:
                                pass
                        os.close(fd)
                        del handles[pid]
                # Orphans created while a killed child exits are atomically
                # adopted by this subreaper and found on the next iteration.
                command_exit = process.poll()
                if command_exit is not None and not _anchor_children():
                    cleanup_complete = True
                    break
                if time.monotonic() - cleanup_started > recipe["grace_seconds"] + 2:
                    error = "OWNED_CHILDREN_NOT_DRAINED"
                    break
            time.sleep(0.005)
    except Exception as exc:
        error = type(exc).__name__
    finally:
        for fd in handles.values():
            os.close(fd)
        result = {
            "command_sha256": hashlib.sha256(json.dumps(command).encode()).hexdigest(),
            "cwd": recipe["cwd"],
            "anchor_pid": os.getpid(),
            "command_pid": process.pid,
            "actual_returncode": command_exit,
            "cleanup_complete": cleanup_complete,
            "descendants_after_exit": descendants_after_exit,
            "error": error,
            "subreaper_verified": True,
        }
        with Path(recipe["status_path"]).open("x") as stream:
            json.dump(result, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
    return 0 if cleanup_complete else 1


def _launch_owned(command, *, cwd, log, output, grace_seconds):
    recipe_path = output.with_suffix(".launch.json")
    status_path = output.with_suffix(".ownership.json")
    recipe = {
        "command": command,
        "cwd": str(cwd.resolve()),
        "grace_seconds": grace_seconds,
        "status_path": str(status_path.resolve()),
        "ready_path": str(output.with_suffix(".ready.json").resolve()),
    }
    with recipe_path.open("x") as stream:
        json.dump(recipe, stream, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    # A private trusted stdlib-only anchor executes the exact command, preserving
    # its real exit separately from the instrumentation process's own exit.
    process = subprocess.Popen(
        (
            sys.executable,
            "-I",
            "-S",
            "-B",
            str(Path(__file__).resolve()),
            "--owned-anchor",
            str(recipe_path.resolve()),
        ),
        cwd=cwd,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return process


def _await_anchor_ready(output, process, command):
    path = output.with_suffix(".ready.json")
    deadline = time.monotonic() + 2
    while not path.exists() and process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.002)
    value = json.loads(path.read_text())
    if (
        value.get("anchor_pid") != process.pid
        or type(value.get("command_pid")) is not int
        or value["command_pid"] <= 0
        or value.get("subreaper_verified") is not True
        or value.get("command_sha256") != hashlib.sha256(json.dumps(command).encode()).hexdigest()
    ):
        raise RuntimeError("dedicated containment launch handshake invalid")


def _anchor_result(output, process, command, cwd):
    value = json.loads(output.with_suffix(".ownership.json").read_text())
    if (
        set(value)
        != {
            "command_sha256",
            "cwd",
            "anchor_pid",
            "command_pid",
            "actual_returncode",
            "cleanup_complete",
            "descendants_after_exit",
            "error",
            "subreaper_verified",
        }
        or value["command_sha256"] != hashlib.sha256(json.dumps(command).encode()).hexdigest()
        or value["cwd"] != str(cwd.resolve())
        or value["anchor_pid"] != process.pid
        or type(value["command_pid"]) is not int
        or value["command_pid"] <= 0
        or type(value["cleanup_complete"]) is not bool
        or type(value["descendants_after_exit"]) is not bool
        or value["subreaper_verified"] is not True
        or (value["actual_returncode"] is not None and type(value["actual_returncode"]) is not int)
    ):
        raise RuntimeError("dedicated containment identity/exit mismatch")
    return value


def _cleanup(process: subprocess.Popen, grace: float, known: set[int]) -> bool:
    owner = _OWNED_TREE.get()
    if owner is None or owner.root != process.pid:
        raise RuntimeError("native owned-process context unavailable")

    def members():
        return process_tree_members(process.pid, known)

    def signal_tree(sig):
        for pid in members():
            # The anchor must survive to adopt/reap late orphans and publish
            # the actual workload exit/drain proof; terminate its children first.
            if sig != signal.SIGKILL or pid != process.pid:
                owner.send(pid, sig)

    if process.poll() is not None and not members():
        return True
    signal_tree(signal.SIGTERM)
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        process.poll()
        if not members():
            break
        time.sleep(0.02)
    signal_tree(signal.SIGKILL)
    try:
        process.wait(timeout=2.5)
    except subprocess.TimeoutExpired:
        owner.send(process.pid, signal.SIGKILL)
        process.wait(timeout=2)
        return False  # No verified drain; never infer cleanup from anchor death.
    deadline = time.monotonic() + 2
    while members() and time.monotonic() < deadline:
        time.sleep(0.02)
    return not members()


def run_guarded(
    command: tuple[str, ...],
    *,
    cwd: Path,
    limits: ResourceLimits,
    output: Path,
    collector: Callable[[int | None], ResourceSample] | None = None,
    lock_path: Path | None = None,
) -> RunReceipt:
    if not command:
        raise ValueError("empty command")
    limits = execution_limits(limits)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Reserve receipt before launch; no replay may overwrite previous evidence.
    receipt_file = output.open("x")
    started = time.monotonic()
    process = None
    state, reason, code = "REFUSED", None, None
    peak_rss = peak_footprint = count = 0
    cleanup_complete = True
    known: set[int] = set()
    previous_term = previous_int = previous_hup = None
    cleaning_up = False
    receipt_published = False
    owner = owner_token = None
    commit = _output(("git", "--no-optional-locks", "-C", str(cwd), "rev-parse", "HEAD")).strip()
    diff = _output(("git", "--no-optional-locks", "-C", str(cwd), "diff", "HEAD", "--binary"))
    files = (
        subprocess.check_output(
            ("git", "-C", str(cwd), "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        )
        .decode()
        .split("\0")
    )
    tree_digest = hashlib.sha256()
    for name in sorted(set(files) - {""}):
        path = cwd / name
        tree_digest.update(name.encode() + b"\0")
        if not path.exists():
            tree_digest.update(b"MISSING\0")
            continue
        tree_digest.update(str(path.stat().st_mode & 0o7777).encode() + b"\0")
        with path.open("rb") as source:
            for part in iter(lambda: source.read(1024 * 1024), b""):
                tree_digest.update(part)
        tree_digest.update(b"\0")
    if lock_path is None:
        common = _output(("git", "-C", str(cwd), "rev-parse", "--git-common-dir")).strip()
        lock_path = (cwd / common).resolve() / "novcheck-resource.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with (
        lock_path.open("a") as lock,
        output.with_suffix(".log").open("x") as log,
        output.with_suffix(".samples.jsonl").open("x") as samples,
    ):
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            reason = "ANOTHER_RUN_ACTIVE"
        else:

            def interrupted(signum, frame):
                nonlocal state, reason
                if receipt_published:
                    return  # Completion linearizes after durable publication.
                if cleaning_up:
                    # Teardown and receipt writing remain finite and cannot be
                    # recursively cancelled; retain the interruption truthfully.
                    if state != "ABORTED":
                        state, reason = "ABORTED", "INTERRUPTED"
                    return
                raise KeyboardInterrupt("termination requested")

            previous_term = signal.signal(signal.SIGTERM, interrupted)
            previous_int = signal.signal(signal.SIGINT, interrupted)
            # Losing an attached client must not kill the receipt writer/child.
            # Explicit INT/TERM still interrupt; no memory/pressure policy added.
            previous_hup = signal.signal(signal.SIGHUP, signal.SIG_IGN)
            try:
                # Launch immediately under the global lock. macOS manages RAM/swap.
                # Memory observers are optional diagnostics, never execution gates.
                native = _NativePidfds()
                # Prove the host ABI before launching any owned workload.
                probe = native.open(os.getpid())
                os.close(probe)
                process = _launch_owned(
                    command, cwd=cwd, log=log, output=output, grace_seconds=limits.grace_seconds
                )
                owner = _OwnedProcessTree(process.pid, native)
                owner_token = _OWNED_TREE.set(owner)
                _await_anchor_ready(output, process, command)
                collect = collector
                while True:
                    before = time.monotonic()
                    try:
                        known = set(process_tree_members(process.pid, known))
                    except subprocess.TimeoutExpired:
                        # A slow process listing is not a test failure. Retain
                        # the last live membership until the next observation.
                        log.write("Process listing timed out; observing again\n")
                    if collect is not None:
                        try:
                            sample = collect(process.pid)
                        except Exception as exc:
                            log.write(
                                "Optional memory observation unavailable: "
                                + type(exc).__name__
                                + "\n"
                            )
                            collect = None
                        else:
                            count += 1
                            peak_rss = max(peak_rss, sample.rss_bytes)
                            peak_footprint = max(
                                peak_footprint,
                                sample.peak_footprint_bytes,
                                sample.footprint_bytes,
                            )
                            samples.write(json.dumps(asdict(sample)) + "\n")
                            samples.flush()
                    if process.poll() is not None:
                        code = process.returncode
                        try:
                            remaining = process_tree_members(process.pid, known)
                        except subprocess.TimeoutExpired:
                            # Do not infer that descendants are gone. Wait for
                            # a confirmed observation under the run timeout.
                            log.write("Exit process listing timed out; observing again\n")
                        else:
                            if remaining:
                                state, reason = "ABORTED", "DESCENDANTS_AFTER_EXIT"
                            else:
                                state = "PASSED" if code == 0 else "FAILED"
                            break
                    if time.monotonic() - started >= limits.timeout_seconds:
                        state, reason = "ABORTED", "TIME_LIMIT"
                        break
                    time.sleep(max(0, limits.sample_seconds - (time.monotonic() - before)))
            except KeyboardInterrupt:
                state, reason = "ABORTED" if process else "REFUSED", "INTERRUPTED"
            except Exception as exc:
                state, reason = "ABORTED" if process else "REFUSED", "MONITOR_FAILURE"
                log.write(type(exc).__name__ + ": " + str(exc) + "\n")
            finally:
                cleaning_up = True
                try:
                    if process:
                        code = None  # Instrumentation exit is never workload evidence.
                        cleanup_complete = _cleanup(process, limits.grace_seconds, known)
                        containment = _anchor_result(output, process, command, cwd)
                        cleanup_complete = cleanup_complete and containment["cleanup_complete"]
                        code = containment["actual_returncode"]
                        if containment["error"] is not None or code is None:
                            state, reason = "ABORTED", "MONITOR_FAILURE"
                        elif state in {"PASSED", "FAILED"}:
                            if containment["descendants_after_exit"]:
                                state, reason = "ABORTED", "DESCENDANTS_AFTER_EXIT"
                            else:
                                state = "PASSED" if code == 0 else "FAILED"
                except Exception as exc:
                    cleanup_complete = False
                    log.write("Cleanup failure: " + type(exc).__name__ + "\n")
                if not cleanup_complete:
                    state, reason = "ABORTED", "CLEANUP_INCOMPLETE"
                if owner_token is not None:
                    _OWNED_TREE.reset(owner_token)
                if owner is not None:
                    owner.close()
    try:
        with receipt_file:
            while True:
                receipt = RunReceipt(
                    state,
                    reason,
                    code,
                    time.monotonic() - started,
                    peak_rss,
                    peak_footprint,
                    count,
                    hashlib.sha256(json.dumps(command).encode()).hexdigest(),
                    commit,
                    hashlib.sha256(diff.encode()).hexdigest(),
                    tree_digest.hexdigest(),
                    cleanup_complete,
                    limits,
                )
                receipt_file.seek(0)
                receipt_file.truncate()
                json.dump(asdict(receipt), receipt_file, indent=2)
                receipt_file.write("\n")
                receipt_file.flush()
                os.fsync(receipt_file.fileno())
                receipt_published = True
                if (receipt.state, receipt.reason) == (state, reason):
                    break
                receipt_published = False
    finally:
        # Restore caller policy only after the final receipt is durable.
        for signum, previous in (
            (signal.SIGTERM, previous_term),
            (signal.SIGINT, previous_int),
            (signal.SIGHUP, previous_hup),
        ):
            if previous is not None:
                signal.signal(signum, previous)
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--soft-bytes", type=int, default=0, help="Deprecated; ignored")
    parser.add_argument("--hard-bytes", type=int, default=0, help="Deprecated; ignored")
    parser.add_argument("--timeout", type=float, default=60)
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument("--small-workload", action="store_true")
    profile.add_argument(
        "--qualified-medium",
        action="store_true",
        help="Deprecated compatibility flag; memory is unrestricted",
    )
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = tuple(args.command[1:] if args.command[:1] == ["--"] else args.command)
    result = run_guarded(
        command,
        cwd=Path.cwd(),
        limits=ResourceLimits(
            soft_bytes=args.soft_bytes,
            hard_bytes=args.hard_bytes,
            timeout_seconds=args.timeout,
            policy_version=3,
            allow_warning=args.small_workload or args.qualified_medium,
        ),
        output=args.output,
    )
    print(json.dumps(asdict(result), indent=2))
    return 0 if result.state == "PASSED" else 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--owned-anchor":
        raise SystemExit(_owned_anchor(Path(sys.argv[2])))
    raise SystemExit(main())
