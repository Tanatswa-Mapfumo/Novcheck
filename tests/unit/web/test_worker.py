"""Transport lifecycle with tiny owned processes, never native authority substitutes."""

import importlib.util
import json
import subprocess
import sys

import pytest


def execute(tmp_path, behavior, timeout=2):
    assert importlib.util.find_spec("novelty_harness.web.worker") is not None, (
        "The approved job-worker lifecycle is not implemented"
    )
    script = f"""
import os,time,json
from pathlib import Path
from novelty_harness.web.jobs import JobStore,AlphaSubmission
from novelty_harness.web.worker import run_job,WorkerReport
root=Path({str(tmp_path)!r})
held=[]
store=JobStore(root,launcher=lambda path,fd:held.append(os.dup(fd)) or 1)
job=store.submit(AlphaSubmission(idea="original input",consent=True))
def operation(request,directory,progress):
    assert request.idea=="original input"
    progress("Boundary operation running")
{behavior}
run_job(store.directory(job['job_id']),held[0],operation,timeout_seconds={timeout!r})
(root/'observed.json').write_text(json.dumps(store.get(job['job_id'])))
os.close(held[0])
"""
    result = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr.decode()
    return json.loads((tmp_path / "observed.json").read_text()), tmp_path


def test_complete_owned_operation_publishes_all_formats_after_cleanup(tmp_path):
    observed, root = execute(
        tmp_path,
        """    outputs={}
    for kind in ('md','json','yaml'):
        path=directory/('report.'+kind)
        path.write_text('Boundary file, not a scientific report')
        outputs[kind]=str(path)
    return WorkerReport(
        assessment_id='boundary-assessment',report_id='boundary-report',outputs=outputs)""",
    )
    assert observed["state"] == "succeeded"
    assert set(observed["formats"]) == {"md", "json", "yaml"}
    receipt = json.loads((root / observed["job_id"] / "supervision.json").read_text())
    assert receipt["cleanup_complete"] and receipt["exit_code"] == 0


@pytest.mark.parametrize(
    "behavior,code",
    [
        ("    raise ValueError('private input not for logs')", "ASSESSMENT_OPERATION_FAILED"),
        ("    time.sleep(60)", "ASSESSMENT_DEADLINE"),
        (
            "    return WorkerReport(assessment_id='a',report_id='r',outputs={})",
            "WORKER_RESULT_INVALID",
        ),
    ],
)
def test_failure_deadline_and_partial_outputs_never_enable_downloads(tmp_path, behavior, code):
    observed, root = execute(tmp_path, behavior, timeout=0.2)
    assert observed["state"] in {"failed", "interrupted"}
    assert observed["formats"] == [] and observed["error_code"] == code
    assert "private input not for logs" not in "".join(p.read_text() for p in root.glob("*/*.json"))
