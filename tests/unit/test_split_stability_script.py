"""The split-only batch scorer: pass marks fixed before any sample is paid for."""

import json
from pathlib import Path

from novelty_harness.mcu.alignment import CONFIRMED_NOTE
from scripts import split_stability as score


def _candidate(mcu_id: str, label: str) -> dict[str, object]:
    return {"mcu": {"mcu_id": mcu_id, "label": label}}


def _job(root: Path, name: str, targets: int, pairs=(("mcu_pump", "mcu_bpump"),)) -> Path:
    job = root / name / "job"
    prep = job / "preparation"
    prep.mkdir(parents=True)
    (job / "finish-check-v1.json").write_text(
        json.dumps({"targets": targets, "parts": targets - 1, "max_targets": 8})
    )
    (prep / "mcu_alignment.json").write_text(
        json.dumps(
            {
                "pairs": [
                    {
                        "left_mcu_id": a,
                        "right_mcu_id": b,
                        "relation": "RIGHT_SUBSUMES_LEFT",
                        "structural_reasons": [CONFIRMED_NOTE],
                    }
                    for a, b in pairs
                ],
                "unmatched_left": [],
                "unmatched_right": [],
            }
        )
    )
    (prep / "mcu_reconciliation.json").write_text(json.dumps({"mcus": [], "combinations": []}))
    left = [_candidate(a, a.removeprefix("mcu_")) for a, _ in pairs]
    right = [_candidate(b, b.removeprefix("mcu_")) for _, b in pairs]
    (prep / "mcu_candidates_A.json").write_text(json.dumps({"candidates": left}))
    (prep / "mcu_candidates_B.json").write_text(json.dumps({"candidates": right}))
    return job


def test_five_samples_pass_the_count_with_one_off_by_one(tmp_path, capsys) -> None:
    jobs = [_job(tmp_path, f"s{i}", t) for i, t in enumerate((6, 6, 6, 6, 7))]
    assert score.main([str(j) for j in jobs]) == 1  # labels still needed
    out = capsys.readouterr().out
    assert "mark 2 count: PASS" in out and "needs labels" in out


def test_count_marks_for_five_and_three() -> None:
    def samples(counts):
        return [score.Sample(f"s{i}", c, c, 1, 1, 1, (), 0, 0, 0, {}) for i, c in enumerate(counts)]

    assert score.count_mark(samples((6, 6, 6, 6, 7)), 5)[0]
    assert not score.count_mark(samples((6, 6, 6, 7, 7)), 5)[0]  # only 3 of 5 agree
    assert not score.count_mark(samples((6, 6, 6, 6, 8)), 5)[0]  # off by 2
    assert not score.count_mark(samples((9, 9, 9, 9, 9)), 5)[0]  # over 8
    assert score.count_mark(samples((6, 6, 7)), 3)[0]
    assert not score.count_mark(samples((5, 6, 7)), 3)[0]
    assert not score.count_mark(samples((6, 6)), 3)[0]  # a sample missing


def test_a_sample_that_stopped_early_fails_every_mark(tmp_path, capsys) -> None:
    jobs = [_job(tmp_path, f"s{i}", 6) for i in range(2)]
    early = tmp_path / "s2" / "job"
    early.mkdir(parents=True)
    (early / "worker-failure.json").write_text(json.dumps({"error_type": "ProviderError"}))
    assert score.main([*map(str, jobs), str(early)]) == 1
    out = capsys.readouterr().out
    assert "s2 | FAILED SAMPLE: stopped early (ProviderError)" in out
    assert "mark 2 count: FAIL" in out and "mark 1 same components: FAIL" in out


def test_labels_catch_a_lost_part_and_a_wrong_pair(tmp_path, capsys) -> None:
    good = (("mcu_pump", "mcu_bpump"), ("mcu_valve", "mcu_bvalve"))
    jobs = [_job(tmp_path, f"s{i}", 6, good) for i in range(2)]
    jobs.append(_job(tmp_path, "s2", 6, (("mcu_pump", "mcu_bvalve"),)))
    labels = {
        "s0": {
            "mcu_pump": "pump",
            "mcu_bpump": "pump",
            "mcu_valve": "valve",
            "mcu_bvalve": "valve",
        },
        "s1": {
            "mcu_pump": "pump",
            "mcu_bpump": "pump",
            "mcu_valve": "valve",
            "mcu_bvalve": "valve",
        },
        "s2": {"mcu_pump": "pump", "mcu_bvalve": "valve"},
    }
    path = tmp_path / "labels.json"
    path.write_text(json.dumps(labels))
    assert score.main([*map(str, jobs), "--labels", str(path)]) == 1
    out = capsys.readouterr().out
    assert "mark 2 count: PASS" in out
    assert "mark 1 same components: PASS" in out
    assert "mark 4 no wrong pair: FAIL" in out and "('mcu_pump', 'mcu_bvalve')" in out
    labels["s2"] = {"mcu_pump": "pump"}
    path.write_text(json.dumps(labels))
    score.main([*map(str, jobs), "--labels", str(path)])
    assert "mark 3 no gold part lost: FAIL" in capsys.readouterr().out
