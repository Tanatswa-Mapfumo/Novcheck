"""ADR-094: the paid continuation ends at freeze; the report is a separate zero-call step.

Fast checks of the report step's refusals and its network block. The slow equivalence
test in test_job_continuation.py runs the paid step to freeze, then the report step twice
from the same frozen store (byte-identical outputs, the store unchanged)."""

import hashlib
import json
import socket
import sqlite3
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


# --- review fixes (19 Dec, Mac) ------------------------------------------------------------


def _returns(value: Any) -> Any:
    def stand_in(*_args: Any, **_kwargs: Any) -> Any:
        return value

    return stand_in


def _fake_continue(*, adjudication: bool = True, owed: bool = True, stop: str | None = None) -> Any:
    """Stands in for ``continue_job``: writes a small SQLite store where the paid step's
    frozen store lives and fills the result as a run that froze (or stopped) would."""

    async def fake(job: Any, workdir: Path, **kwargs: Any) -> cont.Continued:
        result: cont.Continued = kwargs.get("result") or cont.Continued()
        workdir.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(workdir / cont.PAID_STORE) as db:
            db.execute("CREATE TABLE frozen (adjudication_id TEXT)")
            db.execute("INSERT INTO frozen VALUES ('p7frozen_fake')")
        db.close()
        result.packet_digest = job.packet_digest
        result.run_id = "p7run_fake"
        result.adjudication_id = "p7frozen_fake" if adjudication else None
        result.report_owed = owed and kwargs.get("stop_after_freeze", False)
        result.stop = stop
        return result

    return fake


@pytest.mark.parametrize(
    ("adjudication", "owed", "stop", "expected"),
    [
        (True, True, None, True),
        # A render that stopped at a later request (complete) or a first pass (incomplete).
        (False, False, "RenderStop: x | RenderStop: render stops at phase7_rebuttal: y", False),
        (
            False,
            False,
            "RenderStop: x | RenderStop: render stops at phase7_batch_defense: y",
            False,
        ),
        # Froze, then stopped (the denied-call check).
        (True, True, "ContinuationRefused: a model call was denied by the call budget", False),
    ],
)
def test_the_render_says_the_report_is_owed_only_when_it_reached_freeze(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    adjudication: bool,
    owed: bool,
    stop: str | None,
    expected: bool,
) -> None:
    """Review fixes 19 Dec: the render's ``report_step.owed`` reflects the render (it was
    true even for an incomplete render). Here no render is complete (no first passes)."""
    monkeypatch.setattr(cont, "_allowed", _returns({}))
    monkeypatch.setattr(cont, "RenderFirstPasses", _returns(None))
    monkeypatch.setattr(
        cont, "continue_job", _fake_continue(adjudication=adjudication, owed=owed, stop=stop)
    )
    summary = cont.render(FakeJob(tmp_path / JOB), tmp_path / "render")  # type: ignore[arg-type]
    assert summary["report_step"] == cont.report_step(owed=expected)
    stored = json.loads((tmp_path / "render" / "render.json").read_text())
    assert stored["report_step"]["owed"] is expected


def test_a_complete_render_that_stops_at_the_rebuttals_owes_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The usual render stops at the first request after the first passes; it is complete,
    and the paid step it approves runs on to freeze, so the report is owed."""
    monkeypatch.setattr(cont, "_allowed", _returns({}))
    monkeypatch.setattr(cont, "RenderFirstPasses", _returns(None))
    monkeypatch.setattr(cont, "render_complete", _returns(True))
    stop = "RenderStop: x | RenderStop: render stops at phase7_rebuttal: y"
    monkeypatch.setattr(
        cont, "continue_job", _fake_continue(adjudication=False, owed=False, stop=stop)
    )
    summary = cont.render(FakeJob(tmp_path / JOB), tmp_path / "render")  # type: ignore[arg-type]
    assert summary["complete"] is True
    assert summary["report_step"] == cont.report_step(owed=True)


def _paid_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **fake: Any
) -> tuple[dict[str, Any], Path, cont.Job]:
    from tests.unit.web.test_job_continuation import (
        OFF_PEAK,
        RUN11_DIGEST,
        _args,  # pyright: ignore[reportPrivateUsage]
        _fake_render,  # pyright: ignore[reportPrivateUsage]
        _kit,  # pyright: ignore[reportPrivateUsage]
        _record,  # pyright: ignore[reportPrivateUsage]
        _request,  # pyright: ignore[reportPrivateUsage]
        run11_job,  # pyright: ignore[reportPrivateUsage]
    )

    folder = run11_job(tmp_path / "jobfolder")
    _request(folder)
    kit = _kit(tmp_path)
    job = cont.Job.load(folder, expect_packet_digest=RUN11_DIGEST, need_answers=True)
    args = _args(kit, folder, RUN11_DIGEST, _record(RUN11_DIGEST))
    args.rendered = _fake_render(
        tmp_path / "render.json", folder, dict.fromkeys(cont.FIRST_PASS_TASKS, "0" * 64)
    )
    monkeypatch.setattr(cont, "continue_job", _fake_continue(**fake))
    summary = cont.paid(args, job, transport=None, read_key=lambda _c: "sk-fake", now=OFF_PEAK)
    return summary, next(kit["evidence"].glob("*/probe-01")), job


def test_the_paid_summary_binds_the_frozen_store_by_its_sha256(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review fixes 19 Dec: the paid summary's ``frozen_store_sha256`` is the SHA-256 of
    the frozen store file the paid step left, and the report is owed."""
    summary, evidence, _ = _paid_summary(tmp_path, monkeypatch)
    store = evidence / "work" / cont.PAID_STORE
    assert summary["frozen_store_sha256"] == hashlib.sha256(store.read_bytes()).hexdigest()
    assert summary["adjudication_id"] == "p7frozen_fake" and summary["stop"] is None
    assert summary["report_step"] == cont.report_step(owed=True)
    assert json.loads((evidence / "summary.json").read_text()) == summary


def test_a_paid_step_that_stopped_binds_no_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    summary, _, _ = _paid_summary(tmp_path, monkeypatch, stop="TimeoutError: deadline")
    assert summary["frozen_store_sha256"] is None
    assert summary["report_step"] == cont.report_step(owed=False)


class _FakeRepository:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load_frozen_adjudication(self, assessment_id: Any, *, adjudication_id: str) -> Any:
        from types import SimpleNamespace

        return SimpleNamespace(assessment_id=assessment_id, adjudication_id=adjudication_id)

    def close(self) -> None:
        pass


def test_the_report_step_accepts_the_values_the_paid_step_printed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review fixes 19 Dec: from a paid summary written by ``paid``, the command line
    ``--report-only`` with the printed adjudication ID and store hash runs the report step
    (the compile is faked); a wrong ID or hash is refused before any work."""
    import novelty_harness.evidence.graph.sqlalchemy_repository as repository_module

    summary, evidence, job = _paid_summary(tmp_path, monkeypatch)
    store = evidence / "work" / cont.PAID_STORE
    before = store.read_bytes()
    compiled: list[str] = []

    async def compile_fake(
        _job: Any, _repo: Any, _asm: Any, adjudication_id: str, workdir: Path, *_rest: Any
    ) -> None:
        compiled.append(adjudication_id)
        result: cont.Continued = _rest[-1]
        result.report_id = "p8report_fake"
        result.outputs = {"md": str(workdir / "report.md")}

    monkeypatch.setattr(repository_module, "SqlAlchemyEvidenceGraphRepository", _FakeRepository)
    monkeypatch.setattr(cont, "compile_and_export", compile_fake)
    monkeypatch.setattr(cont.Job, "load", _returns(job))
    base = ["--job", str(job.path), "--expect-packet-digest", job.packet_digest, "--report-only"]
    base += ["--report-from", str(evidence)]
    right_id = ["--expect-adjudication-id", str(summary["adjudication_id"])]
    right_hash = ["--expect-frozen-store-sha256", str(summary["frozen_store_sha256"])]
    wrong_id = ["--expect-adjudication-id", "p7frozen_other"]
    wrong_hash = ["--expect-frozen-store-sha256", "0" * 64]
    for argv, message in (
        ([*wrong_id, *right_hash], "frozen adjudication ID differs"),
        ([*right_id, *wrong_hash], "frozen store hash differs"),
    ):
        out = tmp_path / "refused"
        assert cont.main([*base, "--out", str(out), *argv]) == 2
        assert message in capsys.readouterr().out
        assert not out.exists() and compiled == []
    out = tmp_path / "report"
    assert cont.main([*base, "--out", str(out), *right_id, *right_hash]) == 0
    capsys.readouterr()
    assert compiled == ["p7frozen_fake"]
    report = json.loads((out / "report-summary.json").read_text())
    assert report["adjudication_id"] == summary["adjudication_id"]
    assert report["frozen_store_sha256"] == summary["frozen_store_sha256"]
    assert report["report_id"] == "p8report_fake" and report["stop"] is None
    assert report["model_calls"] == 0
    assert (out / "work" / cont.PAID_STORE).is_file()
    assert store.read_bytes() == before


class _NoticeRepository:
    """Direct-match note inputs: a frozen adjudication and its Phase 7 artifacts."""

    def __init__(self, *, fail: bool) -> None:
        self.fail = fail

    def load_frozen_adjudication(self, assessment_id: Any, *, adjudication_id: str) -> Any:
        from types import SimpleNamespace

        from novelty_harness.domain.enums import VerdictState

        finding = SimpleNamespace(
            verdict=VerdictState.UNASSESSABLE,
            target_id="mcu_a",
            gate_a_id="p7gate_a",
            gate_c_id="p7gate_c",
        )
        return SimpleNamespace(run_id="p7run_x", target_findings=(finding,))

    def load_phase7_artifacts(self, run_id: str) -> Any:
        from types import SimpleNamespace

        if self.fail:
            raise ValueError("an artifact does not validate")
        documents = (
            {"gate_id": "p7gate_a", "state": "INSUFFICIENT", "target_id": "mcu_a"},
            {
                "gate_id": "p7gate_c",
                "state": "DIRECT_ESTABLISHED",
                "target_id": "mcu_a",
                "comparison_ids": ["cls_1"],
            },
        )
        return tuple(SimpleNamespace(document_json=json.dumps(d)) for d in documents)


def test_the_report_step_builds_the_direct_match_note() -> None:
    notice = cont.direct_matches_or_none(_NoticeRepository(fail=False), "asm_x", "p7frozen_x")
    assert notice is not None
    (part,) = notice.parts
    assert part.target_id == "mcu_a" and part.comparison_ids == ("cls_1",)
    assert part.description_too_vague is True


def test_a_note_that_fails_to_build_leaves_the_report_step_intact(capsys) -> None:
    """Mac review, 27 Dec: the note is optional reader text, as on the web path."""
    notice = cont.direct_matches_or_none(_NoticeRepository(fail=True), "asm_x", "p7frozen_x")
    assert notice is None
    err = capsys.readouterr().err
    assert "Direct-match note unavailable (ValueError)" in err
    assert "does not validate" not in err  # the type only


def test_compile_and_export_takes_the_note_through_the_guard() -> None:
    import inspect

    source = inspect.getsource(cont.compile_and_export)
    assert "direct_matches=direct_matches_or_none(" in source
    assert "direct_match_notice(" not in source


def test_a_network_refusal_while_building_the_note_still_stops_the_step(monkeypatch) -> None:
    """Independent review, 27 Dec: only ordinary failures become 'note unavailable'."""
    import novelty_harness.reporting.direct_match_notice as notice_module

    def refused(*args, **kwargs):
        raise cont.ContinuationRefused("network blocked")

    monkeypatch.setattr(notice_module, "direct_match_notice", refused)
    with pytest.raises(cont.ContinuationRefused):
        cont.direct_matches_or_none(_NoticeRepository(fail=False), "asm_x", "p7frozen_x")
