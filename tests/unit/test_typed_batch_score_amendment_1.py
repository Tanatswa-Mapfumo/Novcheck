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


def test_mark_3_leaves_the_long_idea_out_and_reports_it_as_3l():
    samples = [sample(f"r{i}", 6) for i in range(5)] + [sample(n, 8) for n in ("d02", "d05", "d07")]
    long_idea = sample("d10", 11, ["TARGETS_ABOVE_MAXIMUM"])
    marks = score.count_marks([*samples, long_idea], {}, IDEAS)
    assert marks[score.MARKS[2]][0]
    assert "D10" not in marks[score.MARKS[2]][1]
    (line,) = score.long_idea_lines([*samples, long_idea], {}, IDEAS)
    assert line.startswith("reported 3L (not a mark) d10:")
    assert "not held (targets 11, refusals ['TARGETS_ABOVE_MAXIMUM'])" in line
    (line,) = score.long_idea_lines([*samples, sample("d10", 8)], {}, IDEAS)
    assert " held (targets 8, refusals [])" in line and "not held" not in line
    (line,) = score.long_idea_lines(samples, {"d10": "stopped early (X)"}, IDEAS)
    assert "d10: not held (failed sample: stopped early (X))" in line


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


def _files(a, b):
    return [{"samples": {"d05": {"idea": "D05", "items": x}}} for x in (a, b)]


def test_the_third_reader_may_label_only_items_the_two_files_differ_on():
    files = _files({"A:mcu_a": "P1+FRAMING"}, {"A:mcu_a": "P1+FRAMING"})
    third = {"samples": {"d05": {"items": {"A:mcu_a": ""}}}}
    kept, outside = score.disputed_third(files, third)
    assert outside == ["d05:A:mcu_a"] and kept == {"samples": {}}
    files = _files({"A:mcu_a": "P1+FRAMING"}, {"A:mcu_a": "P1"})
    kept, outside = score.disputed_third(files, third)
    assert outside == [] and kept == {"samples": {"d05": {"items": {"A:mcu_a": ""}}}}
    assert score.disputed_third(files, None) == (None, [])


def test_a_word_that_is_not_allowed_is_refused_so_a_misspelt_tag_is_never_no_tag():
    for label in ("P1+framing", "P1 + FRAMING", "P1+FRAMING ", "Framing", "whole", "P9", "P1+"):
        assert score.bad_labels(_files({"A:mcu_a": label}, {})), label
    for label in ("P1+CORE", "CORE+P2", "STEP+CORE", "PARTLIST", "", "P1+P2"):
        assert not score.bad_labels(_files({"A:mcu_a": label}, {})), label
    assert score.bad_labels(_files({"C:x": "P1"}, {}))
    assert score.bad_labels(_files({"": "P1"}, {}))
    for word in ("WHOLE", "P1", "STEP"):
        third = {"samples": {"d05": {"items": {"A:mcu_a": word}}}}
        assert score.bad_labels(_files({}, {}), third) == [f"third:d05:A:mcu_a={word!r}"]
    third = {"samples": {"d05": {"items": {"A:mcu_a": "CORE", "B:mcu_b": ""}}}}
    assert not score.bad_labels(_files({}, {}), third)


def test_a_label_without_a_tag_is_read_exactly_as_before():
    assert score._split("P1+") == ("P1+", frozenset())
    assert score._split("+") == ("+", frozenset())
    assert score._split("P1+P2+PARTLIST") == ("P1+P2", frozenset({"PARTLIST"}))


def test_the_third_reader_settles_only_the_tags_in_dispute():
    files = _files({"A:mcu_a": "P1+FRAMING"}, {"A:mcu_a": "P1+FRAMING+CORE"})
    third = {"samples": {"d05": {"items": {"A:mcu_a": ""}}}}
    kept, _ = score.disputed_third(files, third)
    assert kept == {"samples": {"d05": {"items": {"A:mcu_a": "FRAMING"}}}}
    third = {"samples": {"d05": {"items": {"A:mcu_a": "CORE+PARTLIST"}}}}
    kept, _ = score.disputed_third(files, third)
    assert kept == {"samples": {"d05": {"items": {"A:mcu_a": "CORE+FRAMING"}}}}
    d05, labels, _ = _d05({"A:mcu_a": "P1+FRAMING", "A:mcu_b": "P2"})
    assert not score.label_marks([d05], {}, labels, kept)[score.MARKS[12]][0]


def test_a_null_label_is_still_no_label():
    assert not score.bad_labels(_files({"A:mcu_a": None}, {}))
    assert score._untagged({"items": {"A:mcu_a": None}}) == {"items": {"A:mcu_a": None}}
