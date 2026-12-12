"""Fixed production worker entry and result accounting, without live provider calls."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Darwin-only alpha")


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    from tests.fixtures.test_cohort.roles import guard_library

    return guard_library(tmp_path_factory, "native-live-worker")


def test_actual_guarded_worker_fails_closed_on_missing_configuration(tmp_path, library):
    directory = tmp_path / ("a" * 32)
    directory.mkdir()
    (directory / "request.json").write_text(
        json.dumps({"idea": "non-confidential idea", "consent": True})
    )
    script = f"""
import os, json
from pathlib import Path
from dataclasses import asdict
from novelty_harness.web.macos_supervision import run_guarded_module
root=Path({str(tmp_path)!r})
fd=os.open(root/'execution.lock',os.O_CREAT|os.O_RDWR,0o600)
result=run_guarded_module('novelty_harness.web.worker',
    ({str(directory)!r},{str(tmp_path / "missing.env")!r},{str(library)!r}),
    cwd=Path({str(ROOT)!r}),directory=Path({str(directory)!r}),lock_fd=fd,
    native_library=Path({str(library)!r}),timeout_seconds=10)
(root/'observed.json').write_text(json.dumps(asdict(result)))
os.close(fd)
"""
    process = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script], capture_output=True, timeout=15
    )
    assert process.returncode == 0, process.stderr.decode()
    result = json.loads((tmp_path / "observed.json").read_text())
    assert result["exit_code"] != 0 and result["cleanup_complete"]
    assert result["error_code"] == "ASSESSMENT_OPERATION_FAILED"
    assert result["result"] is None
    assert (directory / "ready.json").exists()
    assert not (directory / "model-attempts.jsonl").exists()
    assert not (tmp_path / "execution.blocked").exists()


@pytest.mark.parametrize("content", [None, "not json", "[]", '{"outputs":{}}'])
def test_missing_or_invalid_worker_result_is_an_accounted_failure(tmp_path, content):
    from novelty_harness.web import macos_supervision

    assert hasattr(macos_supervision, "_read_worker_result"), "live result validation missing"
    if content is not None:
        (tmp_path / "worker-result.json").write_text(content)
    assert macos_supervision._read_worker_result(tmp_path) is None


def test_valid_worker_result_is_strictly_round_tripped(tmp_path):
    from novelty_harness.web import macos_supervision

    assert hasattr(macos_supervision, "_read_worker_result"), "live result validation missing"
    result = {
        "assessment_id": "a",
        "report_id": "r",
        "outputs": {
            "md": "/owned/report.md",
            "json": "/owned/report.json",
            "yaml": "/owned/report.yaml",
        },
    }
    (tmp_path / "worker-result.json").write_text(json.dumps(result))
    assert macos_supervision._read_worker_result(tmp_path) == result


def test_direct_worker_entry_cannot_dispatch_without_native_guard(tmp_path):
    process = subprocess.run(
        [sys.executable, "-I", "-B", "-m", "novelty_harness.web.worker"],
        capture_output=True,
        timeout=5,
    )
    assert process.returncode != 0, "unbootstrapped worker must not be a successful no-op"
    assert not (tmp_path / "model-attempts.jsonl").exists()


@pytest.mark.parametrize(
    "outputs,accepted",
    [
        (
            {
                "md": "/o/r.md",
                "json": "/o/r.json",
                "yaml": "/o/r.yaml",
                "summary.md": "/o/s.md",
                "evidence.md": "/o/e.md",
            },
            True,
        ),
        ({"md": "/o/r.md", "json": "/o/r.json", "summary.md": "/o/s.md"}, False),
        ({"md": "/o/r.md", "json": "/o/r.json", "yaml": "/o/r.yaml", "pdf": "/o/r.pdf"}, False),
    ],
)
def test_worker_result_admits_only_the_reader_extras(tmp_path, outputs, accepted):
    from novelty_harness.web import macos_supervision

    result = {"assessment_id": "a", "report_id": "r", "outputs": outputs}
    (tmp_path / "worker-result.json").write_text(json.dumps(result))
    expected = result if accepted else None
    assert macos_supervision._read_worker_result(tmp_path) == expected
