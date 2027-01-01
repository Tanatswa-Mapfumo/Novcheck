"""Amendment 1 of the ADR-140 marks (docs/evaluation/ADR-140-marks-amendment-1.md):
mark 12 split into 12 (FRAMING, PARTLIST) and 12m (CORE, reported), WHOLE retired, a
third reader for those tags, mark 3's D10 clause reported as 3L, and the structural
review read as ADR-148's native view when that rule is selected (0 calls)."""

import sys
import types

from scripts import typed_batch_score as score
from tests.unit.test_typed_batch_score_script import IDEAS, reading, sample


def _d05(items, third=None):
    a = reading("A", {"A:mcu_a": "part", "A:mcu_b": "part", "A:mcu_s": "sub"})
    d05 = sample("d05", a=a)
    labels = {"samples": {"d05": {"idea": "D05", "items": items}}}
    return d05, labels, third


def test_mark_3_leaves_the_long_idea_out_and_reports_it_as_3l(capsys):
    samples = [sample(f"r{i}", 6) for i in range(5)] + [sample(n, 8) for n in ("d02", "d05", "d07")]
    long_idea = sample("d10", 11, ["TARGETS_ABOVE_MAXIMUM"])
    marks = score.count_marks([*samples, long_idea], {}, IDEAS)
    assert marks[score.MARKS[2]][0]
    assert "D10" not in marks[score.MARKS[2]][1]
    out = capsys.readouterr().out
    assert "reported 3L (not a mark)" in out
    assert "not held: [(11, ['TARGETS_ABOVE_MAXIMUM'])]" in out
    marks = score.count_marks([*samples, sample("d10", 8)], {}, IDEAS)
    assert "held: [(8, [])]" in capsys.readouterr().out


def test_framing_or_partlist_on_a_top_level_part_fails_mark_12_and_core_does_not():
    for label in ("FRAMING", "PARTLIST", "P1+FRAMING", "PARTLIST+P2"):
        d05, labels, _ = _d05({"A:mcu_a": label, "A:mcu_b": "P2"})
        assert not score.label_marks([d05], {}, labels)[score.MARKS[12]][0], label
    d05, labels, _ = _d05({"A:mcu_a": "P1+CORE", "A:mcu_b": "P2"})
    marks = score.label_marks([d05], {}, labels)
    assert marks[score.MARKS[12]] == (True, "none")
    assert score.core_parts([d05], labels) == ["d05:A:mcu_a"]


def test_a_tag_joined_to_a_gold_id_keeps_the_gold_id_for_the_other_marks():
    d05, labels, _ = _d05({"A:mcu_a": "P1+CORE", "A:mcu_b": "CORE+P2"})
    why = score.label_marks([d05], {}, labels)[score.MARKS[9]][1]
    assert "d05:A" not in why  # P1 and P2 both stand on top-level parts of reading A
    assert "d05:B P1 not a top-level part" in why


def test_a_tag_on_a_sub_part_is_not_counted():
    d05, labels, _ = _d05({"A:mcu_s": "FRAMING"})
    assert score.label_marks([d05], {}, labels)[score.MARKS[12]][0]
    d05, labels, _ = _d05({"A:mcu_s": "CORE"})
    assert score.core_parts([d05], labels) == []


def test_the_third_readers_tags_stand_for_marks_12_and_12m_only():
    third = {"samples": {"d05": {"items": {"A:mcu_a": "CORE"}}}}
    d05, labels, _ = _d05({"A:mcu_a": "P1+FRAMING", "A:mcu_b": "P2"})
    assert not score.label_marks([d05], {}, labels)[score.MARKS[12]][0]
    marks = score.label_marks([d05], {}, labels, third)
    assert marks[score.MARKS[12]][0]
    assert "d05:A" not in marks[score.MARKS[9]][1]  # the gold id P1 is kept
    assert score.core_parts([d05], labels, third) == ["d05:A:mcu_a"]
    third = {"samples": {"d05": {"items": {"A:mcu_a": "PARTLIST"}}}}
    d05, labels, _ = _d05({"A:mcu_a": "P1+CORE", "A:mcu_b": "P2"})
    assert not score.label_marks([d05], {}, labels, third)[score.MARKS[12]][0]
    assert score.core_parts([d05], labels, third) == []


def test_whole_is_retired_and_still_fails_on_the_strict_side():
    d05, labels, _ = _d05({"A:mcu_a": "WHOLE"})
    assert score.retired_labels([labels]) == ["d05:A:mcu_a"]
    assert not score.label_marks([d05], {}, labels)[score.MARKS[12]][0]
    _, labels, _ = _d05({"A:mcu_a": "P1+CORE"})
    assert score.retired_labels([labels]) == []


def test_the_review_is_read_as_adr_148s_view_only_when_that_rule_is_selected(tmp_path, monkeypatch):
    path = tmp_path / "mcu_structural_review_v2.json"
    path.write_text("{}")
    seen: list[str] = []

    class Listed:
        @staticmethod
        def model_validate_json(text):
            seen.append("listed")

    class Plain:
        @staticmethod
        def model_validate_json(text):
            seen.append("plain")

    module = types.ModuleType("novelty_harness.mcu.review_lists")
    module.StructuralReviewListedV1 = Listed  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "novelty_harness.mcu.review_lists", module)
    monkeypatch.setattr(score, "StructuralReviewV2", Plain)
    score._review(path, ("structural-scope-v2",))
    score._review(path, ("structural-scope-v2", "review-failed-parts-v1"))
    assert seen == ["plain", "listed"]
