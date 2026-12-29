"""The sampling-batch scorer: order and pass marks fixed before any sample is paid for."""

import json
from pathlib import Path

from scripts import split_stability as score
from tests.fixtures.phase1 import make_fixture
from tests.unit.mcu.test_structural_scope import combo, part, reading

PUMP, VALVE = "The pump fills the tank.", "The valve drains the tank."


def _named(c, label):
    c["mcu"]["label"] = label
    return c


def _parts(extra):
    return [
        _named(part("mcu_pump", [PUMP], ["fills"]), "Pump"),
        _named(part("mcu_valve", [VALVE], ["drains"]), "Valve"),
        *[
            _named(part(f"mcu_x{i}", [f"Item {i} sits here."], [f"x{i}"]), f"Item {i}")
            for i in range(extra)
        ],
    ]


def _job(root: Path, name: str, extra: int = 0, targets: int = 3) -> Path:
    job = root / name / "job"
    prep = job / "preparation"
    prep.mkdir(parents=True)
    (job / "finish-check-v1.json").write_text(json.dumps({"targets": targets, "parts": targets}))
    device = combo(
        "comb_d", ["mcu_pump", "mcu_valve"], [f"{PUMP} {VALVE}"], [("mcu_pump", "mcu_valve")]
    )
    a = reading("INDEPENDENCE_FOCUSED", _parts(0), [device])
    b = reading("RELATIONSHIP_FOCUSED", _parts(extra), [device])
    (prep / "mcu_candidates_A.json").write_text(a.model_dump_json())
    (prep / "mcu_candidates_B.json").write_text(b.model_dump_json())
    (prep / "canonical_idea_initial.json").write_text(make_fixture().idea.model_dump_json())
    (job / "model-results.jsonl").write_text("")
    return job


GOLD = {"A:mcu_pump": "pump", "B:mcu_pump": "pump", "A:mcu_valve": "valve", "B:mcu_valve": "valve"}


def test_five_samples_within_the_cap_pass_every_mark(tmp_path, capsys) -> None:
    jobs = [_job(tmp_path, f"s{i}") for i in range(5)]
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({f"s{i}": GOLD for i in range(5)}))
    assert score.main([*map(str, jobs), "--labels", str(labels)]) == 0
    out = capsys.readouterr().out
    assert "s0 | 3 | 4 | 4 | 0 | 0 | 2" in out
    primary = [line for line in out.splitlines() if line.startswith("mark ")]
    assert len(primary) == 6 and all("PASS" in line for line in primary)
    # The secondary analysis is printed after, and never changes the exit code.
    assert "SECONDARY (pull-in order; analysis only)" in out
    assert sum(line.startswith("secondary mark ") for line in out.splitlines()) == 6
    assert "mark 6 few refusals: PASS (none refused)" in out


def test_a_split_over_the_cap_is_ranked_and_the_true_parts_stay_core(tmp_path, capsys) -> None:
    jobs = [_job(tmp_path, f"s{i}", extra=e, targets=4 + e) for i, e in enumerate((0, 0, 9))]
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({f"s{i}": GOLD for i in range(3)}))
    assert score.main([*map(str, jobs), "--labels", str(labels), "--sheet"]) == 1
    out = capsys.readouterr().out
    assert "s2 | 13 | 13 | 8 | 5 | 0 | 2" in out
    assert "mark 2 none demoted: PASS" in out and "mark 3 at most 8 core: PASS" in out
    assert "mark 5 stable count: FAIL" in out  # 4, 4 and 8
    assert "B:mcu_x8: Item 8  [element]" in out


def test_count_marks_for_five_and_three() -> None:
    def samples(counts):
        return [
            score.Sample(f"s{i}", c, c, c, frozenset(), frozenset(), (), 0, 0, {})
            for i, c in enumerate(counts)
        ]

    def stable(counts, n):
        return score.count_marks(samples(counts), n)[score.MARKS[4]][0]

    assert stable((6, 6, 6, 6, 7), 5)
    assert not stable((6, 6, 6, 7, 7), 5)
    assert not stable((6, 6, 6, 6, 8), 5)
    assert stable((6, 6, 7), 3)
    assert not stable((5, 6, 7), 3)
    assert not score.count_marks(samples((9, 9, 9)), 3)[score.MARKS[2]][0]
    assert not stable((6, 6), 3)


def test_a_sample_that_stopped_early_fails_every_mark(tmp_path, capsys) -> None:
    jobs = [_job(tmp_path, f"s{i}") for i in range(2)]
    early = tmp_path / "s2" / "job"
    early.mkdir(parents=True)
    (early / "worker-failure.json").write_text(json.dumps({"error_type": "ProviderError"}))
    assert score.main([*map(str, jobs), str(early)]) == 1
    out = capsys.readouterr().out
    assert "s2 | FAILED SAMPLE: stopped early (ProviderError)" in out
    assert "PASS" not in out


def test_a_demoted_or_wrongly_paired_gold_part_fails(tmp_path, capsys) -> None:
    jobs = [_job(tmp_path, f"s{i}") for i in range(3)]
    sheet = {**GOLD, "B:mcu_valve": "pump"}  # the labellers say B's valve is the pump
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({f"s{i}": sheet for i in range(3)}))
    score.main([*map(str, jobs), "--labels", str(labels)])
    assert "mark 4 no wrong pair: FAIL" in capsys.readouterr().out


def test_a_replay_that_would_empty_a_reading_is_a_failed_sample(
    tmp_path, capsys, monkeypatch
) -> None:
    jobs = [_job(tmp_path, f"s{i}") for i in range(3)]

    def stop(*args, **kwargs):
        raise ValueError("the ranking cap would leave reading A with no parts")

    monkeypatch.setattr(score, "apply_ranked_core", stop)
    assert score.main([str(j) for j in jobs]) == 1
    assert "FAILED SAMPLE: replay stopped (the ranking cap would leave" in capsys.readouterr().out


def test_a_sample_whose_cap_would_cut_an_open_pair_is_refused(
    tmp_path, capsys, monkeypatch
) -> None:
    """ADR-134 step 2: the run would be refused at the finish check. Marks 1 to 5 still
    score its capped replay; mark 6 counts the refusals (4 of 5, 2 of 3 must have none)."""
    jobs = [_job(tmp_path, f"s{i}") for i in range(3)]
    real = score.cut_ties

    def refuse_s2(aligned, before, after):
        found = real(aligned, before, after)
        return (("A:mcu_valve", "B:mcu_x0", "UNRESOLVED"),) if refuse_s2.calls == 2 else found

    def counted(aligned, before, after):
        result = refuse_s2(aligned, before, after)
        refuse_s2.calls += 1
        return result

    refuse_s2.calls = 0
    monkeypatch.setattr(score, "cut_ties", counted)
    score.main([str(j) for j in jobs])
    out = capsys.readouterr().out
    assert "refused: the cap would cut a tie [('A:mcu_valve', 'B:mcu_x0', 'UNRESOLVED')]" in out
    assert "mark 6 few refusals: PASS (refused ['s2'])" in out


def test_count_marks_refusals() -> None:
    def samples(refused):
        return [
            score.Sample(f"s{i}", 4, 4, 4, frozenset(), frozenset(), (), 0, 0, {}, r)
            for i, r in enumerate(refused)
        ]

    one = (("A:x", "B:y", "UNRESOLVED"),)
    mark = score.MARKS[5]
    assert score.count_marks(samples(((), (), (), (), one)), 5)[mark][0]
    assert not score.count_marks(samples(((), (), (), one, one)), 5)[mark][0]
    assert score.count_marks(samples(((), (), one)), 3)[mark][0]
    assert not score.count_marks(samples(((), one, one)), 3)[mark][0]


def test_the_secondary_order_pulls_in_open_partners_of_core_parts() -> None:
    from novelty_harness.mcu.ranked_core import apply_ranked_core
    from tests.unit.mcu.test_ranked_core import _lid_open

    a, b, opened = _lid_open()
    primary = [u.members for u in score._PRIMARY_RANK_UNITS(a, b, opened)]
    secondary = [u.members for u in score.pull_in_units(a, b, opened)]
    assert sorted(primary) == sorted(secondary)
    assert secondary.index((("B", "mcu_lid"),)) < secondary.index((("B", "mcu_gauge"),))
    assert primary.index((("B", "mcu_gauge"),)) < primary.index((("B", "mcu_lid"),))
    with __import__("unittest").mock.patch.object(
        score.ranked_core, "rank_units", score.pull_in_units
    ):
        _, right, _ = apply_ranked_core(a, b, opened, 3)
    assert {c.mcu.mcu_id for c in right.candidates} == {"mcu_pump", "mcu_valve", "mcu_lid"}
    assert score.ranked_core.rank_units is score._PRIMARY_RANK_UNITS
