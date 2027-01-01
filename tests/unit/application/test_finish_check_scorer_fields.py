"""ADR-141: the added key leaves the frozen ADR-140 batch scorer's reading unchanged.

The scorer (scripts/typed_batch_score.py, frozen before the typed batch) reads the
finish check's record. This loads one saved finish-check file with and without the
ADR-141 key and checks the scorer builds the same sample and prints the same report and
count marks; everything else the scorer reads is stubbed, since only the record differs.
"""

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from scripts import typed_batch_score as score

# Run 18's finish-check-v1.json values as saved (counts only), before ADR-141.
SAVED: dict[str, Any] = {
    "contract_kind": "finish-check-v1",
    "parts": 10,
    "targets": 13,
    "max_targets": 8,
    "known_calls": 16,
    "planning_revisions": 3,
    "phase6_calls": 20,
    "rebuttal_calls": 2,
    "judge_calls": 26,
    "finish_floor": 67,
    "remaining_calls": 67,
    "expected_phase7_input_tokens": 196761,
    "assumed_input_tokens_per_call": 270000,
    "refusals": ["TARGETS_ABOVE_MAXIMUM"],
}


def _job(root: Path, name: str, record: dict[str, Any]) -> Path:
    job = root / name / "job"
    (job / "preparation").mkdir(parents=True)
    (job / "finish-check-v1.json").write_text(json.dumps(record))
    for file in ("mcu_candidates_A", "mcu_candidates_B", "mcu_reconciliation", "mcu_alignment"):
        (job / "preparation" / f"{file}.json").write_text("{}")
    return job


def _stub(monkeypatch: pytest.MonkeyPatch) -> None:
    reading = score.Reading("A", True, "DEVICE", "AS_ANSWERED", 0, 0, {}, (), 0, 0, True)
    parse = SimpleNamespace
    monkeypatch.setattr(score, "_answers", lambda job: {"decompose_a": {}, "decompose_b": {}})
    monkeypatch.setattr(score, "_reading", lambda name, data, saved: reading)
    monkeypatch.setattr(score, "MCUDecomposition", parse(model_validate_json=lambda text: None))
    monkeypatch.setattr(
        score,
        "ReconciliationResultV2",
        parse(model_validate_json=lambda text: parse(resolutions=(), combinations=())),
    )
    monkeypatch.setattr(
        score, "DecompositionAlignment", parse(model_validate_json=lambda text: parse(pairs=()))
    )
    monkeypatch.setattr(score, "_blocking", lambda job, prep, reconciliation: ())


def test_the_scorer_reads_the_same_with_and_without_the_added_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub(monkeypatch)
    before = score.load(_job(tmp_path / "before", "s1", SAVED))
    after_record = {**SAVED, "combination_phase6_calls": 6, "finish_floor": 73}
    after_record["refusals"] = ["TARGETS_ABOVE_MAXIMUM", "FINISH_FLOOR_ABOVE_CALLS_LEFT"]
    # Same record plus the added key only: the sample is identical.
    same = score.load(_job(tmp_path / "same", "s1", {**SAVED, "combination_phase6_calls": 6}))
    assert same == before

    def printed(sample: score.Sample) -> str:
        out = io.StringIO()
        with redirect_stdout(out):
            score._report([sample], {}, {"s1": "relay"})  # pyright: ignore[reportPrivateUsage]
            print(score.count_marks([sample], {}, {"s1": "relay"}))
        return out.getvalue()

    assert printed(same) == printed(before)
    # A refusal the larger floor adds is read as a refusal like any other (mark 3).
    after = score.load(_job(tmp_path / "after", "s1", after_record))
    assert after.refusals == ("TARGETS_ABOVE_MAXIMUM", "FINISH_FLOOR_ABOVE_CALLS_LEFT")
