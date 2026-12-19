"""ADR-094: the paid continuation ends at freeze; the report is a separate zero-call step.

Fast checks of the report step's refusals and its network block. The slow equivalence
test in test_job_continuation.py runs the paid step to freeze, then the report step twice
from the same frozen store (byte-identical outputs, the store unchanged)."""

import hashlib
import json
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from scripts import job_continuation as cont

JOB = "c" * 32
DIGEST = "d" * 64


@dataclass
class FakeJob:
    path: Path
    packet_digest: str = DIGEST
    assessment_id: str = "asm_test"


def paid_dir(tmp_path: Path, *, store: bool = True, **changes: Any) -> Path:
    source = tmp_path / "probe-01"
    (source / "work").mkdir(parents=True)
    record = {
        "mode": "paid-continuation",
        "kind": cont.KIND,
        "job": JOB,
        "packet_digest": DIGEST,
        "adjudication_id": "p7frozen_test",
        "run_id": "p7run_test",
        "stop": None,
        "report_id": None,
        "report_step": cont.report_step(owed=True),
        "frozen_store_sha256": hashlib.sha256(b"frozen").hexdigest(),
    } | changes
    (source / "summary.json").write_text(json.dumps(record))
    if store:
        (source / "work" / cont.PAID_STORE).write_bytes(b"frozen")
    return source


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"job": "e" * 32}, "another job"),
        ({"packet_digest": "e" * 64}, "another job"),
        ({"mode": "render"}, "another job"),
        ({"adjudication_id": None}, "did not end at a frozen adjudication"),
        ({"stop": "TimeoutError: deadline"}, "did not end at a frozen adjudication"),
        ({"report_id": "p8report_x"}, "did not end at a frozen adjudication"),
        ({"report_step": cont.report_step(owed=False)}, "did not end at a frozen adjudication"),
        ({"frozen_store_sha256": "0" * 64}, "frozen store differs"),
    ],
)
def test_the_report_step_needs_a_frozen_paid_step_of_this_job(
    tmp_path: Path, changes: dict[str, Any], message: str
) -> None:
    source = paid_dir(tmp_path, **changes)
    with pytest.raises(cont.ContinuationRefused, match=message):
        cont.report_only(FakeJob(tmp_path / JOB), source, tmp_path / "out")  # type: ignore[arg-type]
    assert not (tmp_path / "out").exists()


def test_a_missing_store_or_a_used_directory_is_refused(tmp_path: Path) -> None:
    job = FakeJob(tmp_path / JOB)
    with pytest.raises(cont.ContinuationRefused, match="frozen store is missing"):
        cont.report_only(job, paid_dir(tmp_path, store=False), tmp_path / "out")  # type: ignore[arg-type]
    other = tmp_path / "second"
    other.mkdir()
    source = paid_dir(other)
    used = tmp_path / "used"
    used.mkdir()
    (used / "x").write_text("x")
    with pytest.raises(cont.ContinuationRefused, match="not empty"):
        cont.report_only(job, source, used)  # type: ignore[arg-type]


def test_no_network_blocks_every_connection_and_restores_after() -> None:
    names = ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr", "getnameinfo")
    methods = ("connect", "connect_ex", "sendto", "sendmsg")
    before = [getattr(socket, n) for n in names] + [getattr(socket.socket, n) for n in methods]
    with cont.no_network():
        for name in names:
            with pytest.raises(cont.ContinuationRefused, match="network"):
                getattr(socket, name)("example.invalid")
        # pytest-socket forbids creating a socket here; the patched methods refuse
        # before using their socket argument.
        for name in methods:
            with pytest.raises(cont.ContinuationRefused, match="network"):
                getattr(socket.socket, name)(object(), ("127.0.0.1", 9))
    after = [getattr(socket, n) for n in names] + [getattr(socket.socket, n) for n in methods]
    assert all(x is y for x, y in zip(before, after, strict=True))


def test_render_and_paid_state_that_the_report_is_separate_and_owed() -> None:
    step = cont.report_step(owed=True)
    assert step["separate"] is True and step["owed"] is True and step["model_calls"] == 0
    assert "--report-only" in step["how"]


def test_the_values_the_paid_step_printed_must_match(tmp_path: Path) -> None:
    job = FakeJob(tmp_path / JOB)
    source = paid_dir(tmp_path)
    with pytest.raises(cont.ContinuationRefused, match="adjudication ID differs"):
        cont.report_only(job, source, tmp_path / "out", expect_adjudication_id="p7frozen_other")  # type: ignore[arg-type]
    with pytest.raises(cont.ContinuationRefused, match="store hash differs"):
        cont.report_only(job, source, tmp_path / "out", expect_frozen_store_sha256="0" * 64)  # type: ignore[arg-type]
    assert not (tmp_path / "out").exists()


def test_the_command_line_report_step_needs_both_expected_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def load(*_args: object, **_kwargs: object) -> FakeJob:
        return FakeJob(tmp_path / JOB)

    monkeypatch.setattr(cont.Job, "load", load)
    base = ["--job", str(tmp_path / JOB), "--expect-packet-digest", DIGEST, "--report-only"]
    base += ["--report-from", str(paid_dir(tmp_path)), "--out", str(tmp_path / "out")]
    assert cont.main([*base, "--expect-adjudication-id", "p7frozen_test"]) == 2
    assert (
        "needs --expect-adjudication-id and --expect-frozen-store-sha256" in capsys.readouterr().out
    )
    assert not (tmp_path / "out").exists()
