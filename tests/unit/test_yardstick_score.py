"""ADR-138: the yardstick scorer, on a made-up two-idea yardstick (no yardstick text)."""

import hashlib
import json
from pathlib import Path

import pytest

from scripts import yardstick_score as ys


def _yardstick(root: Path) -> Path:
    folder = root / "yardstick"
    (folder / "gold").mkdir(parents=True)
    (folder / "ideas").mkdir()
    labels = {
        "revision": 1,
        "ideas": {
            "D01": {
                "half": "development",
                "parts": [
                    {"part": "P1", "true": "exists", "reachable": "exists"},
                    {"part": "P2", "true": "new", "reachable": "new"},
                    {"part": "P3", "true": "exists", "reachable": "uncertain"},
                ],
            },
            "H01": {
                "half": "held back",
                "parts": [{"part": "P1", "true": "new", "reachable": "new"}],
            },
        },
    }
    (folder / "gold" / "LABELS.json").write_text(json.dumps(labels))
    (folder / "ideas" / "D01.md").write_text("made-up idea\n")
    lines = [
        f"{hashlib.sha256((folder / n).read_bytes()).hexdigest()}  {n}"
        for n in ("ideas/D01.md", "gold/LABELS.json")
    ]
    (folder / "MANIFEST.txt").write_text("# test\n" + "\n".join(lines) + "\n")
    return folder


def _result(results: Path, name: str, **data: object) -> None:
    results.mkdir(exist_ok=True)
    (results / name).write_text(json.dumps(data))


def test_scores_both_answers_halves_and_wrong_exists(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _yardstick(tmp_path)
    results = tmp_path / "results"
    _result(
        results,
        "a.json",
        idea="D01",
        system="novcheck",
        parts={"P1": "NOT_NOVEL_AT_CLAIMED_LEVEL", "P2": "exists"},
        calls=8,
        usd=0.3,
        minutes=20,
    )
    _result(results, "b.json", idea="H01", system="novcheck", parts={"P1": "undecided"})
    _result(results, "c.json", idea="D01", system="baseline", parts={"P2": "new", "P3": "new"})
    assert ys.main(["--results", str(results), "--yardstick", str(folder)]) == 0
    out = json.loads(capsys.readouterr().out)
    dev = out["novcheck"]["development"]
    assert (dev["right_true"], dev["scored_true"]) == (1, 3)  # P3 missing counts as not right
    assert (dev["right_reachable"], dev["scored_reachable"]) == (1, 2)  # P3 uncertain left out
    assert dev["wrong_exists_true"] == 1 and dev["share_kept"] == round(2 / 3, 4)
    assert (dev["calls"], dev["usd"], dev["minutes"]) == (8, 0.3, 20)
    held = out["novcheck"]["held back"]
    assert held["undecided"] == 1 and held["right_true"] == 0
    assert out["baseline"]["development"]["right_true"] == 1
    assert out["baseline"]["held back"]["ideas_missing"] == ["H01"]


def test_a_moved_yardstick_or_bad_result_is_refused(tmp_path: Path) -> None:
    folder = _yardstick(tmp_path)
    results = tmp_path / "results"
    _result(results, "a.json", idea="D01", system="novcheck", parts={"P9": "new"})
    assert ys.main(["--results", str(results), "--yardstick", str(folder)]) == 2
    (results / "a.json").write_text(json.dumps({"idea": "D01", "system": "x", "parts": {}}))
    assert ys.main(["--results", str(results), "--yardstick", str(folder)]) == 0
    (folder / "ideas" / "D01.md").write_text("changed\n")
    assert ys.main(["--results", str(results), "--yardstick", str(folder)]) == 2


# Fixed with ADR-138: changing the baseline instruction changes this digest.
BASELINE_PROMPT_SHA256 = "50bcea728fbad8672add02118c00d26495c01cfc3895a51f341baa093bcb753e"


def test_the_baseline_prompt_is_fixed() -> None:
    text = ys.BASELINE_PROMPT.format(idea="I", as_of="2024-03-01")
    assert "2024-03-01" in text and '"verdict"' in text
    assert hashlib.sha256(ys.BASELINE_PROMPT.encode()).hexdigest() == BASELINE_PROMPT_SHA256
