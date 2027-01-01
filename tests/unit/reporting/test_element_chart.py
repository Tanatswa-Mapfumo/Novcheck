"""element-chart-v1 (ADR-143): the chart read from Phase 6's element checks, and its
reader section (absent unless selected; adds lines only; never changes a verdict)."""

from types import SimpleNamespace as NS
from typing import Any

import pytest

from novelty_harness.reporting import reader
from novelty_harness.reporting.element_chart import (
    UNNAMED,
    CellState,
    Column,
    ElementChartNotice,
    Finding,
    Row,
    TargetChart,
    build_element_chart,
    chart_counts,
    evidence_lines,
    excerpt,
    finding_sentence,
    inert,
    summary_lines,
)
from tests.unit.reporting.test_ir import build_ir, compiled_shape
from tests.unit.reporting.test_ir import ir_case as _ir_case
from tests.unit.reporting.test_ir import report_case as _report_case

report_case = _report_case
ir_case = _ir_case

ELEMENTS = (
    ("mech", "MECHANISM"),
    ("feat:1", "FEATURES"),
    ("rel:1", "RELATIONSHIPS"),
    ("purpose", "PURPOSE"),
)


def _item(
    target: str,
    source: str,
    states: dict[str, str],
    *,
    complete: bool = True,
    access: str = "ABSTRACT_ONLY",
    material: tuple[str, ...] | None = None,
) -> Any:
    commitments = tuple(
        NS(commitment_id=c, dimension=NS(value=d), text=f"element {c}", relationship=None)
        for c, d in ELEMENTS
    )
    passages = (
        NS(
            passage_id=f"psg_{source}", text=f"quote *from* {source}", access_state=NS(value=access)
        ),
    )
    records = tuple(
        NS(commitment_id=c, state=s, passage_ids=(f"psg_{source}",) if s != "INSUFFICIENT" else ())
        for c, s in states.items()
    )
    verification = NS(
        source_id=source,
        commitment_states=records,
        material_commitment_ids=material if material is not None else tuple(c for c, _ in ELEMENTS),
        context_completeness="COMPLETE" if complete else "TRUNCATED",
        state=NS(value="VERIFIED"),
        verification_id=f"ver_{source}",
    )
    chain = NS(
        proposition=NS(commitments=commitments),
        bundle=NS(passages=passages),
        verification=verification,
        source=NS(canonical_title=f"Title {source}"),
    )
    return NS(
        comparison=NS(comparison=NS(mcu_id=target, source_id=source, chain=chain)),
        cited_passages=(),
        commit_id="commit_1",
    )


ALL = {c: "SUPPORTED" for c, _ in ELEMENTS}


def _one(*items: Any) -> TargetChart:
    notice = build_element_chart(items)
    assert notice is not None and len(notice.targets) == 1
    return notice.targets[0]


def test_no_comparison_gives_no_chart():
    assert build_element_chart(()) is None


def test_one_source_showing_every_element():
    chart = _one(
        _item("mcu_a", "src_1", ALL), _item("mcu_a", "src_2", {**ALL, "mech": "NOT_SUPPORTED"})
    )
    assert chart.finding == Finding.ALL_IN_ONE
    assert chart.shows_all() == ("src_1",)
    assert chart.rows[0].cells[0].quote == "quote *from* src_1"
    assert chart.rows[0].cells[1].state == CellState.NOT_SHOWN


def test_pieces_spread_over_sources():
    chart = _one(
        _item("mcu_a", "src_1", {**ALL, "rel:1": "NOT_SUPPORTED"}),
        _item("mcu_a", "src_2", {**ALL, "mech": "NOT_SUPPORTED"}),
    )
    assert chart.finding == Finding.PIECES_SPREAD
    assert all(r.shown_anywhere for r in chart.rows)


def test_not_shown_needs_complete_context_in_every_source():
    missing = {**ALL, "feat:1": "NOT_SUPPORTED"}
    assert _one(_item("mcu_a", "src_1", missing)).finding == Finding.NOT_SHOWN
    # A truncated context turns not-supported into cannot-tell: no finding of absence.
    truncated = _one(
        _item("mcu_a", "src_1", missing), _item("mcu_a", "src_2", missing, complete=False)
    )
    assert truncated.rows[1].cells[1].state == CellState.CANNOT_TELL
    assert truncated.finding == Finding.CANNOT_TELL


def test_contradicted_is_its_own_mark_and_counts_as_not_shown():
    chart = _one(_item("mcu_a", "src_1", {**ALL, "mech": "CONTRADICTED"}))
    assert chart.rows[0].cells[0].state == CellState.CONTRADICTED
    assert chart.finding == Finding.NOT_SHOWN


@pytest.mark.parametrize("state", ["PARTIALLY_SUPPORTED", "INSUFFICIENT"])
def test_partial_and_insufficient_cannot_tell(state):
    chart = _one(_item("mcu_a", "src_1", {**ALL, "mech": state}))
    assert chart.rows[0].cells[0].state == CellState.CANNOT_TELL
    assert chart.finding == Finding.CANNOT_TELL


def test_supported_passage_without_text_cannot_tell():
    item = _item("mcu_a", "src_1", ALL)
    item.comparison.comparison.chain.bundle.passages = ()
    assert _one(item).rows[0].cells[0].state == CellState.CANNOT_TELL


def test_repeated_source_is_ordered_and_counted_once():
    first = _item("mcu_a", "src_1", {**ALL, "mech": "NOT_SUPPORTED"})
    second = _item("mcu_a", "src_1", ALL)
    first.commit_id, second.commit_id = "c2", "c1"
    for item, vid in ((first, "v2"), (second, "v1")):
        item.comparison.comparison.chain.verification.verification_id = vid
    for order in ((first, second), (second, first)):
        chart = _one(*order)
        assert chart.rows[0].cells[0].state == CellState.SHOWN  # c1 first, whatever the input
        assert "Across 1 compared source " in finding_sentence(chart)


def test_supported_without_a_passage_cannot_tell():
    item = _item("mcu_a", "src_1", ALL)
    item.comparison.comparison.chain.verification.commitment_states[0].passage_ids = ()
    assert _one(item).rows[0].cells[0].state == CellState.CANNOT_TELL


def test_missing_commitment_record_cannot_tell():
    chart = _one(_item("mcu_a", "src_1", {c: "SUPPORTED" for c, _ in ELEMENTS[1:]}))
    assert chart.rows[0].cells[0].state == CellState.CANNOT_TELL
    assert chart.finding == Finding.CANNOT_TELL


def test_only_purpose_missing_is_named():
    chart = _one(_item("mcu_a", "src_1", {**ALL, "purpose": "NOT_SUPPORTED"}))
    assert chart.finding == Finding.NOT_SHOWN
    assert chart.only_secondary_missing(0)
    assert "only the stated purpose, target, context or outcome is not shown" in (
        finding_sentence(chart)
    )
    other = _one(_item("mcu_a", "src_1", {**ALL, "mech": "NOT_SUPPORTED"}))
    assert not other.only_secondary_missing(0)
    assert "only the stated purpose" not in finding_sentence(other)


def test_non_material_elements_do_not_decide():
    chart = _one(
        _item(
            "mcu_a",
            "src_1",
            {**ALL, "purpose": "NOT_SUPPORTED"},
            material=("mech", "feat:1", "rel:1"),
        )
    )
    assert chart.finding == Finding.ALL_IN_ONE
    assert not chart.rows[3].material


def test_text_compared_and_order_are_stable():
    notice = build_element_chart(
        [
            _item("mcu_b", "src_2", ALL, access="FULL_TEXT"),
            _item("mcu_a", "src_9", ALL),
            _item("mcu_b", "src_1", ALL),
        ]
    )
    assert notice is not None
    assert [t.target_id for t in notice.targets] == ["mcu_a", "mcu_b"]
    b = notice.targets[1]
    assert [c.source_id for c in b.columns] == ["src_1", "src_2"]
    assert [c.text_compared for c in b.columns] == ["abstract", "full text"]
    assert "(abstract, full text)" in finding_sentence(b)
    assert b.target_kind == "PART"
    comb = build_element_chart([_item("mcu_comb_x", "src_1", ALL)])
    assert comb is not None and comb.targets[0].target_kind == "COMBINATION"


def test_counts_hold_ids_and_numbers_only():
    notice = build_element_chart([_item("mcu_a", "src_1", {**ALL, "mech": "NOT_SUPPORTED"})])
    assert notice is not None
    counts = chart_counts(notice)
    text = repr(counts)
    assert "quote" not in text and "element mech" not in text and "Title" not in text
    assert counts[0]["cells"] == {"NOT_SHOWN": 1, "SHOWN": 3}
    assert counts[0]["finding"] == "NOT_SHOWN"


def test_no_matching_sentence_gives_no_quote_in_the_summary():
    chart = _one(_item("mcu_a", "src_1", ALL))
    text = "\n".join(summary_lines(chart, "L"))
    assert text.count("The passage as a whole was cited (evidence appendix") == 4
    assert "quote" not in text


def test_excerpt_is_the_sentence_with_most_element_words():
    passage = "Engines burn fuel. A valve closes the pump line. The pump runs."
    assert excerpt(passage, "valve pump") == "A valve closes the pump line."
    assert excerpt(passage, "pump") == "A valve closes the pump line."  # earliest on a tie
    assert excerpt(passage, "gear shaft") is None
    assert excerpt(passage, "") is None
    assert excerpt("No full stop at the end", "full stop") == "No full stop at the end"


def test_link_rows_name_their_features():
    item = _item("mcu_a", "src_1", ALL)
    rel = NS(
        subject="ref_feature_aaaaaaaaaaaaaaaaaaaaaaaa",
        relation="controls",
        object="ref_feature_bbbbbbbbbbbbbbbbbbbbbbbb",
    )
    commitments = list(item.comparison.comparison.chain.proposition.commitments)
    commitments[2] = NS(
        commitment_id="rel:1",
        dimension=NS(value="CONTROL_FLOW"),
        text=f"{rel.subject} controls {rel.object}",
        relationship=rel,
    )
    item.comparison.comparison.chain.proposition.commitments = tuple(commitments)
    named = build_element_chart([item], names={rel.subject: "Valve"})
    assert named is not None
    row = named.targets[0].rows[2]
    assert row.display == f"Valve controls {UNNAMED}"
    assert row.match_words == "Valve"
    text = "\n".join(summary_lines(named.targets[0], "L"))
    assert "ref_feature_" not in text
    assert 'control link "Valve controls a feature whose name is not in the record"' in text
    evidence = "\n".join(evidence_lines(named.targets[0], "L"))
    assert "`rel:1`" in evidence


def test_arrangement_name_once_and_members_nested():
    item = _item("mcu_comb_x", "src_1", {})
    made = [
        NS(
            commitment_id="cfg",
            dimension=NS(value="ARCHITECTURE"),
            text="the whole",
            relationship=None,
        ),
        NS(
            commitment_id="member:m1",
            dimension=NS(value="ARCHITECTURE"),
            text="Valve: valve.",
            relationship=None,
        ),
        NS(
            commitment_id="member:m1:feat:0",
            dimension=NS(value="FEATURES"),
            text="counts down",
            relationship=None,
        ),
        NS(
            commitment_id="member:m2",
            dimension=NS(value="ARCHITECTURE"),
            text="Pump: a pump that runs",
            relationship=None,
        ),
    ]
    item.comparison.comparison.chain.proposition.commitments = tuple(made)
    item.comparison.comparison.chain.verification.commitment_states = tuple(
        NS(commitment_id=c.commitment_id, state="NOT_SUPPORTED", passage_ids=()) for c in made
    )
    item.comparison.comparison.chain.verification.material_commitment_ids = tuple(
        c.commitment_id for c in made
    )
    chart = _one(item)
    lines = summary_lines(chart, "L")
    assert '  - arrangement "Valve": not shown.' in lines
    assert '    - feature "counts down": not shown.' in lines
    assert '  - arrangement "Pump: a pump that runs": not shown.' in lines
    assert lines.index('    - feature "counts down": not shown.') == (
        lines.index('  - arrangement "Valve": not shown.') + 1
    )


def test_recorded_text_is_inert():
    assert inert("a [link](x) *b* <i>") == r"a \[link\](x) \*b\* \<i\>"
    chart = _one(_item("mcu_a", "src_1", ALL))
    text = "\n".join(summary_lines(chart, "L") + evidence_lines(chart, "L"))
    assert "quote \\*from\\* src\\_1" in text and "quote *from*" not in text


# --- the reader section -------------------------------------------------------------


@pytest.fixture(scope="module")
def report_shape(report_case, ir_case):
    return compiled_shape(build_ir(report_case, ir_case), ir_case)


def _notice_for(report: Any) -> ElementChartNotice:
    charts = []
    for f in report.ir.target_findings:
        column = Column("src_1", "A title", "abstract", True, "VERIFIED")
        rows = (
            Row(
                "mech",
                "MECHANISM",
                "the mechanism",
                True,
                (
                    NS(
                        source_id="src_1",
                        state=CellState.SHOWN,
                        passage_ids=("psg_1",),
                        quote="Other text here. The mechanism shown in words. More.",
                    ),
                ),
                match_words="the mechanism",
            ),
            Row(
                "purpose",
                "PURPOSE",
                "the purpose",
                True,
                (NS(source_id="src_1", state=CellState.NOT_SHOWN, passage_ids=(), quote=None),),
            ),
        )
        charts.append(TargetChart(f.target_id, "PART", (column,), rows))  # type: ignore[arg-type]
    return ElementChartNotice(tuple(charts))


def test_absent_chart_changes_no_byte(report_shape):
    assert reader.render_reader_report(report_shape) == reader.render_reader_report(
        report_shape, element_chart=None
    )


def test_chart_adds_lines_only_and_revalidates(report_shape):
    import difflib

    notice = _notice_for(report_shape)
    plain = reader.render_reader_report(report_shape)
    charted = reader.render_reader_report(report_shape, element_chart=notice)
    reader.validate_reader_renditions(report_shape, charted, element_chart=notice)
    for before, after in ((plain.summary, charted.summary), (plain.evidence, charted.evidence)):
        ops = difflib.SequenceMatcher(None, before.splitlines(), after.splitlines()).get_opcodes()
        assert {tag for tag, *_ in ops} <= {"equal", "insert"}
    assert "## What the compared sources show, element by element" in charted.summary
    assert "it does not change any verdict above" in charted.summary
    assert "Closest compared source: A title (abstract)." in charted.summary
    assert 'mechanism "the mechanism": shown. "The mechanism shown in words."' in charted.summary
    assert "the earliest on a tie, quoted exactly" in charted.summary
    assert 'purpose "the purpose": not shown.' in charted.summary
    assert "only the stated purpose, target, context or outcome is not shown" in charted.summary
    assert "## X. Element chart" in charted.evidence
    # The re-render check refuses renditions made without the same chart.
    with pytest.raises(Exception, match="re-render"):
        reader.validate_reader_renditions(report_shape, charted)


def test_chart_for_no_reported_part_adds_nothing(report_shape):
    notice = ElementChartNotice((TargetChart("mcu_not_in_report", "PART", (), ()),))
    assert reader.render_reader_report(report_shape, element_chart=notice) == (
        reader.render_reader_report(report_shape)
    )
