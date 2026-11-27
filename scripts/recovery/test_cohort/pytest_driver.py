"""Exact pytest entry using the existing EvidencePlugin and explicit policy."""

import hashlib
import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Protocol, cast

from scripts.recovery.test_cohort._entry_helper import native_bridge
from scripts.recovery.test_cohort.births import admitted_run
from scripts.recovery.test_cohort.original_templates import OWNERS


class EventPlugin(Protocol):
    def emit(self, kind: str, **fields: Any) -> None: ...
    def close(self) -> None: ...


def main() -> int:
    context = native_bridge().context()
    run = admitted_run(context)
    if context["role"] != 2 or len(sys.argv) != 2:
        raise ValueError("actual admitted pytest controller required")
    job_path = Path(sys.argv[1])
    if not job_path.resolve().is_relative_to(run.evidence_root):
        raise ValueError("foreign pytest job")
    raw = job_path.read_bytes()
    job = json.loads(raw)
    if (
        set(job) != {"nodes", "collect_only", "events_path"}
        or not isinstance(job["nodes"], list)
        or not job["nodes"]
        or len(set(job["nodes"])) != len(job["nodes"])
        or type(job["collect_only"]) is not bool
        or any(
            not isinstance(node, str)
            or node.split("::", 1)[0] not in OWNERS
            or node.split("::", 1)[0] not in run.owners
            for node in job["nodes"]
        )
    ):
        raise ValueError("unregistered exact pytest scope")
    for key in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONPATH"):
        if os.environ.get(key):
            raise ValueError("ambient pytest injection is not allowed")
    if os.environ.get("PYTEST_DISABLE_PLUGIN_AUTOLOAD") != "1":
        raise ValueError("pytest autoload must be explicitly disabled")
    events = Path(job["events_path"])
    if events.parent != job_path.parent or events.exists():
        raise ValueError("fresh local event path required")
    plugin_factory = getattr(
        importlib.import_module("scripts.recovery.pytest_child"), "EvidencePlugin"
    )
    plugin = cast(EventPlugin, plugin_factory(events))
    plugin.emit("job", sha256=hashlib.sha256(raw).hexdigest())
    try:
        import pytest

        arguments = [
            "-p",
            "pytest_socket",
            "-p",
            "pytest_asyncio.plugin",
            "-q",
            "--basetemp",
            str(job_path.parent / "pytest-temp"),
        ]
        if job["collect_only"]:
            arguments.append("--collect-only")
        return int(pytest.main([*arguments, *job["nodes"]], plugins=[plugin]))
    finally:
        plugin.close()


if __name__ == "__main__":
    raise SystemExit(main())
