"""Fresh dedicated Darwin supervisors; admission ownership survives web restart."""

import os
import subprocess
import sys
import threading
from pathlib import Path

from novelty_harness.web.config import read_private_settings
from novelty_harness.web.job_failures import require_fresh_worker_outputs, safe_worker_error_code
from novelty_harness.web.jobs import JobStore, Launcher
from novelty_harness.web.macos_supervision import run_guarded_module
from novelty_harness.web.worker import WorkerReport, reject_nested_launch


def create_launcher(*, config: Path, library: Path, cwd: Path) -> Launcher:
    if sys.platform != "darwin":
        raise RuntimeError("Production private alpha currently requires Darwin")

    def launch(directory: Path, descriptor: int) -> int:
        environment = os.environ.copy()
        for name in tuple(environment):
            if (
                name == "DEEPSEEK_API_KEY"
                or name.startswith("NOVCHECK_ALPHA_")
                or name
                in {
                    "PYTHONPATH",
                    "PYTHONHOME",
                    "PYTHONSTARTUP",
                    "PYTHONINSPECT",
                    "DYLD_INSERT_LIBRARIES",
                    "DYLD_LIBRARY_PATH",
                    "LD_PRELOAD",
                }
            ):
                environment.pop(name, None)
        with (directory / "supervisor.log").open("xb") as log:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-m",
                    "novelty_harness.web.launch",
                    str(directory),
                    str(descriptor),
                    str(config.absolute()),
                    str(library.absolute()),
                ],
                cwd=cwd,
                env=environment,
                pass_fds=(descriptor,),
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        # Reap only the supervisor this server started. The supervisor alone owns
        # and reaps its native child; no global wait/reaper can race that owner.
        threading.Thread(target=process.wait, daemon=True).start()
        return process.pid

    return launch


def main() -> int:
    if sys.platform != "darwin" or len(sys.argv) != 5:
        return 70
    directory, config, library = Path(sys.argv[1]), Path(sys.argv[3]), Path(sys.argv[4])
    descriptor = int(sys.argv[2])
    store = JobStore(directory.parent, launcher=reject_nested_launch, recover=False)
    try:
        require_fresh_worker_outputs(directory)
        settings = read_private_settings(config)
        outcome = run_guarded_module(
            "novelty_harness.web.worker",
            (str(directory.absolute()), str(config.absolute()), str(library.absolute())),
            cwd=Path.cwd(),
            directory=directory,
            lock_fd=descriptor,
            native_library=library,
            timeout_seconds=settings.deadline_seconds,
        )
        if outcome.error_code is not None or outcome.result is None:
            store.fail(
                directory.name,
                safe_worker_error_code(directory, outcome) or "WORKER_RESULT_INVALID",
                interrupted=outcome.timed_out or not outcome.cleanup_complete,
            )
            return 1
        result = WorkerReport.model_validate(outcome.result, strict=True)
        store.complete(
            directory.name,
            {kind: Path(path) for kind, path in result.outputs.items()},
            assessment_id=result.assessment_id,
            report_id=result.report_id,
        )
        return 0
    except Exception:
        store.fail(directory.name, "WORKER_SUPERVISOR_FAILED")
        return 1
    finally:
        os.close(descriptor)


if __name__ == "__main__":
    raise SystemExit(main())
