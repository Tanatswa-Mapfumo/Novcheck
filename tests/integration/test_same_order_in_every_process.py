"""ADR-160: the same input gives the same model requests in every process.

Python gives the strings of a set another order in every process (PYTHONHASHSEED). Each
case runs in three processes of its own, with fixed ids, clock and answers. Any set whose
order reaches a request on the way makes them differ.

Covered: every request of the recorded reference run, from the first understanding step to
the last judge, and every search request. Not covered: the report's model steps, retries and
re-asks the recording does not need, the typed decomposition, follow-up research, the older
profile legacy-v1 (its judges' packet still shows sets in their own order), and sets that
hold at most one thing in this recording.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEEDS = ("1", "2", "3")


def asked(mode: str, folder: Path) -> list[dict]:
    started = [
        subprocess.Popen(
            [sys.executable, "-m", "tests.fixtures.same_order_child", mode, str(folder / seed)],
            cwd=ROOT,
            env={
                **os.environ,
                "PYTHONHASHSEED": seed,
                "PYTHONPATH": os.pathsep.join((str(ROOT), str(ROOT / "src"))),
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        for seed in SEEDS
    ]
    try:
        for process in started:
            _, errors = process.communicate(timeout=900)
            assert process.returncode == 0, errors[-2000:]
    finally:
        for process in started:
            if process.poll() is None:
                process.kill()
    return [json.loads((folder / seed / "asked.json").read_text("utf-8")) for seed in SEEDS]


def test_a_recorded_run_asks_the_same_in_every_process(tmp_path) -> None:
    first, *others = asked("run", tmp_path)
    assert sum(body.startswith("{") for body in first["requests"]) >= 26
    for other in others:
        # Named one by one: a whole run in an assertion message helps nobody.
        differ = [
            n
            for n, (a, b) in enumerate(zip(first["requests"], other["requests"], strict=True))
            if a != b
        ]
        assert differ == []
        assert [
            name for name in first["files"] if first["files"][name] != other["files"][name]
        ] == []


def test_features_attached_from_context_keep_the_plans_order(tmp_path) -> None:
    for found in (runs := asked("attached", tmp_path)):
        assert len(found["attached"]) == 6
        # The part's own two features first, then the attached ones not already there.
        own = ["Sensor", "relay"]
        assert found["features"] == [*own, *(c for c in found["attached"] if c not in own)]
    assert all(found["requests"] == runs[0]["requests"] for found in runs)
