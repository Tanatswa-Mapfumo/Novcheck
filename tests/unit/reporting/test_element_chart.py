"""element-chart-v1 (ADR-143): the chart read from Phase 6's element checks, and its
reader section (absent unless selected; adds lines only; never changes a verdict)."""

from types import SimpleNamespace as NS
from typing import Any

import pytest

from novelty_harness.application.element_chart_report import element_chart_for_report
from novelty_harness.domain.enums import VerdictState
from novelty_harness.evidence.element_chart import build_element_chart, names_from_graph
from novelty_harness.reporting import reader
from novelty_harness.reporting.element_chart import (
    UNNAMED,
    CellState,
    Column,
    ElementChartNotice,
    Finding,
    Row,
    TargetChart,
    chart_counts,
    code,
    evidence_lines,
    excerpt,
    finding_sentence,
    inert,
    rule_lines,
    sentences,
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
            passage_id=f"psg_{source}",
            text=f"quote *from* {source}",
            access_state=NS(value=access),
            attestation=NS(),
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
        source=NS(canonical_title=f"Title {source}", source_type="PAPER"),
        edge=_edge(complete),
    )
    return NS(
        comparison=NS(
            comparison=NS(mcu_id=target, source_id=source, chain=chain),
            classification=NS(
                classification_id=f"cls_{target}_{source}",
                relation=None,
                missing_elements=(),
                missing_relationships=(),
                configuration_gap=None,
            ),
        ),
        cited_passages=(),
        commit_id="commit_1",
        graph_edge_ids=(),
        projection_status="GRAPH_AUTHORIZED",
    )


ALL = {c: "SUPPORTED" for c, _ in ELEMENTS}


def _edge(complete: bool = True, *reasons: str) -> Any:
    """A stored edge's eligibility as verification/gates.py writes it (J1)."""
    chronology = NS(state="PREDATES_CUTOFF")
    written = ["Verification state is NOT_SUPPORTED"]
    if not complete:
        written.append("Verification context is TRUNCATED and cannot be decisive")
    return NS(
        chronology=chronology, eligibility=NS(chronology=chronology, reasons=(*written, *reasons))
    )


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
    # H3: the truncated source is left out of the finding, and the sentence says so.
    assert not truncated.columns[1].counted
    assert truncated.finding == Finding.NOT_SHOWN
    assert "1 compared source left out of this finding (the compared text is not complete)" in (
        finding_sentence(truncated)
    )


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
        # H2: one column a source; its comparisons disagree on the mechanism.
        assert len(chart.columns) == 1 and chart.columns[0].comparisons == 2
        assert chart.rows[0].cells[0].state == CellState.CANNOT_TELL
        assert chart.rows[1].cells[0].state == CellState.SHOWN
        assert chart.finding == Finding.CANNOT_TELL
        assert finding_sentence(chart).startswith("The one compared abstract cannot tell")


def test_two_halves_of_one_source_are_not_pieces_spread():
    first = _item("mcu_a", "src_1", {**ALL, "mech": "NOT_SUPPORTED"})
    second = _item("mcu_a", "src_1", {**ALL, "feat:1": "NOT_SUPPORTED"})
    second.comparison.comparison.chain.verification.verification_id = "v2"
    chart = _one(first, second)
    assert chart.finding != Finding.PIECES_SPREAD
    assert "not together" not in finding_sentence(chart)


def test_a_late_source_is_left_out_and_named():
    late = _item("mcu_a", "src_2", ALL)
    late.comparison.comparison.chain.edge.chronology.state = "POSTDATES_CUTOFF"
    chart = _one(_item("mcu_a", "src_1", {**ALL, "mech": "NOT_SUPPORTED"}), late)
    assert chart.shows_all() == ()
    assert chart.finding == Finding.NOT_SHOWN
    sentence = finding_sentence(chart)
    assert sentence.startswith("The one compared abstract does not show every stated element.")
    assert "left out of this finding (not dated before the cut-off)" in sentence
    assert "A source left out of this finding shows every stated element." in sentence
    only_late = _one(late)
    assert only_late.finding == Finding.CANNOT_TELL
    assert finding_sentence(only_late).startswith("No compared source can be counted")


def test_a_source_without_an_attested_complete_unit_is_left_out():
    # J1: Gate C's own test (verification/gates.py), read from the stored eligibility.
    item = _item("mcu_a", "src_1", ALL)
    item.comparison.comparison.chain.edge = _edge(
        True, "Verifier citations do not attest a complete evidence unit"
    )
    chart = _one(item)
    assert chart.columns[0].not_counted == "no cited passage is attested as a complete unit"
    assert chart.finding == Finding.CANNOT_TELL
    # An unattested bundle passage that is not cited does not stop the count.
    other = _item("mcu_a", "src_1", ALL)
    other.comparison.comparison.chain.bundle.passages[0].attestation = None
    assert _one(other).columns[0].counted
    # A reason the chart does not know leaves the source out (the safe side).
    odd = _item("mcu_a", "src_1", ALL)
    odd.comparison.comparison.chain.edge = _edge(True, "Some later reason")
    assert _one(odd).columns[0].not_counted == "Gate C does not count it"


def test_counted_sources_equal_gate_c_on_real_chains(tmp_path_factory):
    # J1: on real fixture chains, the chart counts exactly the sources whose stored edge
    # Gate C would count, recomputed here from the chain itself.
    from novelty_harness.evidence.element_chart import not_counted_reason
    from novelty_harness.evidence.verification.gates import validate_verified_chain
    from tests.unit.adjudication.test_roles import build_packet

    packet = build_packet(tmp_path_factory.mktemp("j1"))
    assert packet.comparisons
    for item in packet.comparisons:
        chain = item.comparison.comparison.chain
        cited = validate_verified_chain(chain)
        expected = (
            chain.edge.chronology.state == "PREDATES_CUTOFF"
            and chain.verification.context_completeness == "COMPLETE"
            and any(
                p.attestation is not None
                and p.attestation.unit_start == p.attestation.start_offset
                and p.attestation.unit_end == p.attestation.end_offset
                for p in cited
            )
        )
        assert (not_counted_reason(item) == "") == expected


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
    assert excerpt("The full stop is missing here", "full stop") == "The full stop is missing here"


def test_sentences_split_only_at_a_safe_boundary():
    text = (
        "Flow rose 3.5 fold with the heated sensor array. We used a valve, e.g. a ball "
        "valve. See Fig. 2 and U.S. Patent data of Smith et al. Then it worked! Done here."
    )
    parts = sentences(text)
    assert parts[0] == "Flow rose 3.5 fold with the heated sensor array."
    assert parts[1] == "We used a valve, e.g. a ball valve."
    assert all(p in text for p in parts)  # exact slices
    assert not any(p.startswith(("5 fold", "2 and", "Patent")) for p in parts)


def test_a_negated_sentence_is_never_quoted():
    passage = "A heated sensor array was not used. The heated sensor array was cheap."
    assert excerpt(passage, "heated sensor array") == "The heated sensor array was cheap."
    assert excerpt("The sensor isn't heated.", "sensor heated") is None
    assert excerpt("A heated sensor array was not used.", "heated sensor array") is None


@pytest.mark.parametrize(
    "sentence",
    [
        "In the absence of a heated array the reading drifts.",
        "Unlike a heated array, this one is passive.",
        "Instead of a heated array a cold plate is used.",
        "Rather than a heated array a plate is used.",
        "We avoid a heated array here.",
        "A heated array was omitted.",
        "The design is free of any heated array.",
        "All parts except the heated array are shown.",
        "The design excludes a heated array.",
        "The design eliminates the heated array.",
    ],
)
def test_more_negations_are_never_quoted(sentence):
    # J2: a heuristic; the evidence section prints every cited passage whole.
    assert excerpt(sentence, "heated array") is None


def test_link_names_resolve_from_the_sealed_decomposition_on_typed_ids():
    graph = NS(
        mcus=(
            NS(
                mcu_id="mcu_p1",
                label="Pump",
                features=(NS(feature_id="behaviour:A:p1:0", concept="runs on demand"),),
            ),
        ),
        combinations=(
            NS(
                combination_id="comb_whole_A",
                label="Whole device",
                features=(NS(feature_id="wrap:A:link:x:0", concept="valve opens pump line"),),
            ),
        ),
    )
    names = names_from_graph(graph)
    assert names["behaviour:A:p1:0"] == "runs on demand"
    assert names["wrap:A:link:x:0"] == "valve opens pump line"
    assert names["mcu_p1"] == "Pump"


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


def test_ids_cannot_end_their_code_span():
    assert code("psg_1") == "`psg_1`"
    assert code("a`b") == "a\\`b"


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
    assert "  - Compared source: A title (abstract)." in charted.summary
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


# --- ADR-144: the rule's own line, and selection from the sealed rules ------------------


def _rule_chart() -> TargetChart:
    return _one(
        _item("mcu_a", "src_1", {**ALL, "mech": "NOT_SUPPORTED"}),
        _item("mcu_a", "src_2", {**ALL, "feat:1": "NOT_SUPPORTED"}),
    )


def _finding(*factors: str, verdict: str = "UNASSESSABLE", decisive: tuple[str, ...] = ()):
    return NS(limiting_factors=factors, verdict=NS(value=verdict), decisive_phase6_ids=decisive)


def test_rule_lines_say_nothing_without_a_mark():
    assert rule_lines(_rule_chart(), _finding("phase6_coverage_limited"), 3) == []


def test_rule_lines_name_each_decision():
    chart = _rule_chart()
    below = rule_lines(chart, _finding("element_test_not_found_below_floor"), 3)
    assert "Not found in the 2 counted sources compared" in below[0]
    assert "needs at least 3 distinct works" in below[0]
    assert "for a combination, as many for each of its parts" in below[0]
    found = rule_lines(
        chart, _finding("element_test_not_found_floor_met", verdict="POTENTIALLY_NOVEL"), 3
    )
    assert "Not found in the 2 counted sources compared (not necessarily independent)" in (found[0])
    assert "complete context in the text compared" in found[0]
    assert "Not among the compared sources: " in found[0] and "patents" in found[0]
    held = rule_lines(chart, _finding("element_test_not_found_floor_met"), 3)
    assert "the other checks" in held[0] and "stays undecided" in held[0]
    exists = rule_lines(
        _one(_item("mcu_a", "src_1", ALL), _item("mcu_a", "src_2", ALL)),
        _finding(
            "element_test_one_source_shows_all",
            verdict="NOT_NOVEL_AT_CLAIMED_LEVEL",
            decisive=("cls_mcu_a_src_2",),
        ),
        3,
    )
    assert exists == [
        "  - Element rule: Already exists as described: Title src\\_2 shows every stated element."
    ]
    debate = rule_lines(
        chart,
        _finding(
            "element_test_undecided", "element_test_debate_would_say_not_novel_at_claimed_level"
        ),
        3,
    )
    assert debate[1] == (
        "  - The debate would have said already exists; that is recorded here and not applied."
    )


def test_a_held_exists_says_the_other_checks_held_it():
    # Second review m1: Gate D writes "undecided" when it blocks a chart that shows all.
    chart = _one(_item("mcu_a", "src_1", ALL))
    line = rule_lines(chart, _finding("element_test_undecided"), 3)[0]
    assert "the other checks" in line and "stays undecided" in line


def test_rule_lines_say_a_purpose_only_gap_in_words():
    # Ruling 10: the source shows the mechanism and every feature; only the purpose is not.
    chart = _one(_item("mcu_a", "src_1", {**ALL, "purpose": "NOT_SUPPORTED"}))
    line = rule_lines(chart, _finding("element_test_undecided"), 3)[0]
    assert "In Title src\\_1 the only elements not shown are not a mechanism" in line
    assert "(the stated purpose, target, context, constraint or outcome)" in line
    assert "every mechanism, feature and link is shown in it or cannot be told" in line


@pytest.fixture
def same_proposition(monkeypatch):
    from novelty_harness.adjudication import element_test

    monkeypatch.setattr(
        element_test,
        "build_proposition",
        lambda profile: NS(
            commitments=tuple(NS(commitment_id=c, text=f"element {c}") for c, _ in ELEMENTS)
        ),
    )


def _repository(rules, items=None):
    scope = None if rules is None else NS(rules=tuple(rules))
    context = NS(manifest=NS(disagreement_scope=scope, mcu_graph=NS(mcus=(), combinations=())))
    items = items if items is not None else (_item("mcu_a", "src_1", ALL),)
    targets = tuple(
        NS(
            target_id=t,
            target_kind="MCU",
            label=t,
            features=(),
            member_contributions=(),
            combination_members=(),
        )
        for t in dict.fromkeys(i.comparison.comparison.mcu_id for i in items)
    )
    return NS(
        load_phase7_context=lambda assessment_id, context_id: context,
        load_phase6_assessment=lambda assessment_id, snapshot_id: NS(
            committed_comparisons=items, targets=targets, authorized_graph_relations=(), lineage=()
        ),
    )


REPORT = NS(
    scope=NS(assessment_id="asm", assessment_context_id="ctx", phase6_snapshot_id="s"),
    ir=NS(target_findings=()),
)


def test_chart_selected_only_by_the_sealed_element_rule(same_proposition):
    assert element_chart_for_report(_repository(None), REPORT) is None
    assert element_chart_for_report(_repository(("typed-parts-v1",)), REPORT) is None
    with pytest.raises(ValueError, match="needs typed-parts-v1"):
        element_chart_for_report(_repository(("element-test-v1",)), REPORT)
    notice = element_chart_for_report(_repository(("element-test-v1", "typed-parts-v1")), REPORT)
    assert notice is not None and notice.targets[0].target_id == "mcu_a"
    assert notice.targets[0].columns[0].counted


def test_the_reader_chart_leaves_out_what_the_rule_leaves_out(same_proposition):
    # Finding 4: the reader and the rule read the same columns.
    unauthorized = _item("mcu_a", "src_2", ALL)
    unauthorized.projection_status = "NOT_AUTHORIZED"
    items = (_item("mcu_a", "src_1", ALL), unauthorized)
    notice = element_chart_for_report(
        _repository(("element-test-v1", "typed-parts-v1"), items), REPORT
    )
    assert notice is not None
    columns = {c.source_id: c for c in notice.targets[0].columns}
    assert columns["src_1"].counted
    assert columns["src_2"].not_counted == "not authorized for this part in the evidence graph"


def test_reader_places_the_rule_line_after_the_finding(report_shape):
    notice = _notice_for(report_shape)
    plain = reader.render_reader_report(report_shape, element_chart=notice).summary
    assert "Element rule:" not in plain  # the fixture's findings carry no element mark
    first = report_shape.ir.target_findings[0]
    marked = first.model_copy(
        update={"limiting_factors": (*first.limiting_factors, "element_test_not_found_below_floor")}
    )
    ir = report_shape.ir.model_copy(
        update={"target_findings": (marked, *report_shape.ir.target_findings[1:])}
    )
    summary = reader.render_reader_report(
        report_shape.model_copy(update={"ir": ir}), element_chart=notice
    ).summary
    lines = summary.splitlines()
    at = next(i for i, line in enumerate(lines) if "Element rule:" in line)
    assert lines[at - 1].startswith("- **")  # straight after the part's finding line
    assert lines[at + 1].startswith(("  - Closest compared source:", "  - Compared source:"))
    assert summary.count("Element rule:") == 1


# --- the Mac's read of ADR-144: counts, reasons, n4, and a byte-stable rebuild ---------


def _decision(kind, reason="", works=0, unrelated=0, sources=2):
    from novelty_harness.adjudication.element_test import ElementDecision

    return ElementDecision(kind, (), (), sources, reason, works, unrelated)


def test_rule_lines_count_distinct_related_works_and_the_unrelated():
    chart = _rule_chart()
    below = rule_lines(
        chart, _finding("element_test_not_found_below_floor"), 3, _decision("BELOW_FLOOR", "", 1, 1)
    )[0]
    assert (
        "Not found in the 1 distinct work compared that are related to it and found by its "
        "own searches."
    ) in (below)
    assert "1 further compared source was left out as unrelated" in below
    found = rule_lines(
        chart,
        _finding("element_test_not_found_floor_met", verdict="POTENTIALLY_NOVEL"),
        3,
        _decision("NOT_FOUND", "", 3, 2),
    )[0]
    assert (
        "Not found in the 3 distinct works compared that are related to it and found by its "
        "own searches: each"
    ) in found
    assert "2 further compared sources were left out as unrelated" in found
    # A decision whose mark is not the recorded one gives no counts.
    other = rule_lines(
        chart, _finding("element_test_not_found_below_floor"), 3, _decision("NOT_FOUND", "", 3)
    )
    assert "Not found in the 2 counted sources compared." in other[0]
    # ...and the reader says the recomputed decision differs from the recorded one.
    assert "differs from the one recorded; the recorded one is given" in other[1]
    same = rule_lines(
        chart, _finding("element_test_not_found_below_floor"), 3, _decision("BELOW_FLOOR", "", 1, 1)
    )
    assert not any("differs from the one recorded" in x for x in same)


def test_rule_lines_give_each_undecided_reason():
    shows_all = _one(_item("mcu_a", "src_1", ALL))
    undecided = _finding("element_test_undecided")
    guard = rule_lines(shows_all, undecided, 3, _decision("UNDECIDED", "GUARD"))[0]
    assert "One compared source shows every stated element, but its comparison" in guard
    assert "the other checks" not in guard
    blocked_lines = rule_lines(shows_all, undecided, 3, _decision("EXISTS"))
    blocked = blocked_lines[0]
    assert len(blocked_lines) == 1  # an "exists" the other checks held is no difference
    assert "the other checks" in blocked
    opened = rule_lines(_rule_chart(), undecided, 3, _decision("UNDECIDED", "OPEN"))[0]
    assert "could not be assessed, was left unresolved, or contradicts itself" in opened


def test_n4_a_run_selecting_the_rule_fails_without_its_sealed_rules(same_proposition):
    with pytest.raises(ValueError, match="sealed rules do not"):
        element_chart_for_report(_repository(("typed-parts-v1",)), REPORT, required=True)
    import inspect

    from novelty_harness.web import assessment

    source = inspect.getsource(assessment)
    assert (
        "element_chart_for_report(repository, result.report, required=True)\n"
        "                            if ELEMENT_TEST in settings.verdict_rule_names\n"
        "                            else None"
    ) in source
    assert source.count("element_chart_for_report(") == 1
    # n4': the report-only continuation too, from the job's own run settings.
    from scripts import job_continuation

    script = inspect.getsource(job_continuation)
    assert (
        "element_chart_for_report(repository, report, required=True) if element_rule else None"
    ) in script
    assert 'element_rule = "element-test-v1" in (job.settings.get("verdict_rules") or ())' in (
        script
    )
    # c1: a frozen element mark without the rule in the settings is refused, not dropped.
    assert "the frozen findings carry the element rule's marks" in script
    assert script.count("element_chart_for_report(") == 1
    assert 'run_settings["verdict_rules"] = list(settings.verdict_rule_names)' in source


def test_the_reader_rebuilt_twice_from_one_store_is_byte_identical(same_proposition, report_shape):
    items = (
        _item("mcu_a", "src_1", {**ALL, "mech": "NOT_SUPPORTED"}),
        _item("mcu_a", "src_2", ALL),
    )
    repo = _repository(("element-test-v1", "typed-parts-v1"), items)
    first = element_chart_for_report(repo, REPORT, required=True)
    second = element_chart_for_report(repo, REPORT, required=True)
    assert first == second and first is not None
    assert first.decision("mcu_a") is not None
    renders = [reader.render_reader_report(report_shape, element_chart=n) for n in (first, second)]
    assert renders[0].summary.encode() == renders[1].summary.encode()
    assert renders[0].evidence.encode() == renders[1].evidence.encode()


# --- commit B: framing words, link anchors, ruling 15 (a) scope -------------------------


def test_a_framing_block_is_named():
    shows_all = _one(_item("mcu_a", "src_1", ALL))
    line = rule_lines(
        shows_all, _finding("element_test_undecided"), 3, _decision("EXISTS"), framing=True
    )[0]
    assert "only restates the idea's own framing" in line
    assert "the other checks" not in line


def test_colliding_names_get_their_anchor():
    from novelty_harness.reporting.element_chart import anchored_names

    names = {"a": "Control", "b": "Control", "c": "Other", "f": "Control"}
    anchors = {"a": "E1", "b": "E2", "c": "E3"}
    assert anchored_names(names, anchors) == {
        "a": "Control [E1]",
        "b": "Control [E2]",
        "c": "Other",
        "f": "Control",
    }


def test_ruling_15a_the_scope_goes_with_potentially_new(report_shape):
    from novelty_harness.reporting.element_chart import rule_scope

    new = _finding(
        "element_test_not_found_floor_met",
        "element_test_not_searched_patent",
        "element_test_not_searched_general_web",
        verdict="POTENTIALLY_NOVEL",
    )
    assert rule_scope(new) == "among the sources compared; patents, the web were not searched"
    assert rule_scope(_finding("element_test_not_found_floor_met")) is None
    bare = _finding("element_test_not_found_floor_met", verdict="POTENTIALLY_NOVEL")
    assert rule_scope(bare) == "among the sources compared"
    line = rule_lines(_rule_chart(), new, 3)[0]
    assert "Potentially new among the sources compared; patents, the web were not searched." in (
        line
    )
    first = report_shape.ir.target_findings[0]
    marked = first.model_copy(
        update={
            "verdict": VerdictState.POTENTIALLY_NOVEL,
            "limiting_factors": (
                *first.limiting_factors,
                "element_test_not_found_floor_met",
                "element_test_not_searched_patent",
            ),
        }
    )
    ir = report_shape.ir.model_copy(
        update={"target_findings": (marked, *report_shape.ir.target_findings[1:])}
    )
    shaped = report_shape.model_copy(update={"ir": ir})
    summary = reader.render_reader_report(shaped).summary
    scoped = [line for line in summary.splitlines() if "[E1]" in line and "ossibly new" in line]
    assert scoped and all("patents was not searched" in line for line in scoped)
    # The reader refuses a line that prints the verdict without its scope.
    import novelty_harness.reporting.reader as module

    real = module._scoped
    try:
        module._scoped = lambda f: ""
        with pytest.raises(ValueError, match="lacks its scope"):
            reader.render_reader_report(shaped)
    finally:
        module._scoped = real


# --- the Mac's read of the rehearsal fixes: S1, S2 and ruling 15 (b) --------------------

_MARKS = ("element_test_not_found_floor_met", "element_test_not_searched_patent")
_SCOPE = "among the sources compared; patents was not searched"


def test_s1_the_wording_record_names_the_families(report_case):
    from novelty_harness.adjudication.frozen import LanguagePermissionClass
    from novelty_harness.reporting.wording import safe_claim_wording

    bundle = report_case.bundle
    first = bundle.language_envelopes[0].model_copy(
        update={
            "verdict": VerdictState.POTENTIALLY_NOVEL,
            "permitted_classes": (LanguagePermissionClass.SCOPED_POTENTIAL,),
            "required_limitations": (*bundle.language_envelopes[0].required_limitations, *_MARKS),
        }
    )
    changed = bundle.model_copy(
        update={"language_envelopes": (first, *bundle.language_envelopes[1:])}
    )
    wording = safe_claim_wording(changed)
    assert f"potentially novel within the accepted scope and qualifications ({_SCOPE})" in (
        wording[0].wording_text
    )
    # Without the rule's marks the record is as before.
    assert all("not searched" not in w.wording_text for w in safe_claim_wording(bundle))


def _scoped_report(report_shape):
    from novelty_harness.adjudication.frozen import LanguagePermissionClass

    first = report_shape.ir.target_findings[0]
    marked = first.model_copy(
        update={
            "verdict": VerdictState.POTENTIALLY_NOVEL,
            "limiting_factors": (*first.limiting_factors, *_MARKS),
        }
    )
    wordings = tuple(
        w.model_copy(
            update={
                "language_class": LanguagePermissionClass.SCOPED_POTENTIAL,
                "wording_text": f"Target {w.target.id} remains potentially novel ({_SCOPE}).",
            }
        )
        if w.target.id == first.target_id
        else w
        for w in report_shape.ir.supported_and_qualified_wording
    )
    ir = report_shape.ir.model_copy(
        update={
            "target_findings": (marked, *report_shape.ir.target_findings[1:]),
            "supported_and_qualified_wording": wordings,
        }
    )
    return report_shape.model_copy(update={"ir": ir})


def test_s2_every_place_without_the_scope_is_refused(report_shape):
    import novelty_harness.reporting.reader as module

    shaped = _scoped_report(report_shape)
    out = reader.render_reader_report(shaped)
    say = [line for line in out.summary.splitlines() if line.startswith("- Say:")]
    assert any(f"as of {shaped.ir.as_of.isoformat()} ({_SCOPE});" in line for line in say)
    view = module._View(shaped, None, None, None)
    module._check_rule_scope(view, out.summary, out.evidence)  # as rendered: accepted
    places = 0
    for name in ("summary", "evidence"):
        lines = getattr(out, name).splitlines()
        for i, line in enumerate(lines):
            if _SCOPE not in line:
                continue
            bare = line.replace(f" ({_SCOPE})", "").replace(_SCOPE, "")
            texts = {"summary": out.summary, "evidence": out.evidence}
            texts[name] = "\n".join([*lines[:i], bare, *lines[i + 1 :]])
            with pytest.raises(ValueError, match="lacks its scope"):
                module._check_rule_scope(view, texts["summary"], texts["evidence"])
            places += 1
    # The answer list, the table, section 4, the Say line, the evidence Verdict line and
    # the wording record (the overall lines carry it only when the whole idea is new).
    assert places == 6


def test_ruling_15b_a_held_floor_gives_the_planned_searches():
    chart = _rule_chart()
    held = _finding("element_test_not_found_floor_met", "budget_stopped")
    line = rule_lines(chart, held, 3, searches=(("Part", 2, 11),))[0]
    assert "2 of 11 planned searches were run" in line
    assert "the other checks" not in line
    combo = rule_lines(chart, held, 3, searches=(("A", 4, 10), ("B", 1, 1)))[0]
    assert (
        "for its parts, A: 4 of 10 planned searches were run; B: 1 of 1 planned search was run"
        in combo
    )
    # Every planned search run: the general words stay.
    assert "the other checks" in rule_lines(chart, held, 3, searches=(("Part", 3, 3),))[0]


def test_ruling_15b_planned_searches_from_the_record():
    from novelty_harness.adjudication import element_test
    from novelty_harness.domain.enums import TraceStatus

    OK = TraceStatus.SUCCESS  # q1's request has no answered call: not run

    packet = NS(
        manifest=NS(
            research_plan=NS(
                intents=tuple(NS(query_id=f"q{i}", mcu_id="a" if i < 3 else "b") for i in range(5))
            ),
            research_result=NS(
                request_events=tuple(
                    NS(compiled_query=NS(query_id=q), failure_code=None, call=NS(status=st))
                    for q, st in (("q0", OK), ("q0", OK), ("q3", OK), ("q1", None))
                )
            ),
        ),
        target_profiles=(
            NS(target_id="c", target_kind="COMBINATION", combination_members=("a", "b")),
        ),
    )
    assert element_test.planned_searches(packet, "c") == (("a", 1, 3), ("b", 1, 2))
    packet.manifest.research_result = None
    assert element_test.planned_searches(packet, "c") == ()


def test_s2_checks_the_rule_line_and_never_passed_through_text(report_shape):
    import novelty_harness.reporting.reader as module

    shaped = _scoped_report(report_shape)
    out = reader.render_reader_report(shaped)
    view = module._View(shaped, None, None, None)
    chart = "\n- **A part [E1]**: Across 3 compared sources.\n  - Element rule: {}\n"
    good = out.summary + chart.format(f"Potentially new {_SCOPE}. Each of them ...")
    module._check_rule_scope(view, good, out.evidence)
    bad = out.summary + chart.format("Potentially new. Each of them ...")
    with pytest.raises(ValueError, match="lacks its scope"):
        module._check_rule_scope(view, bad, out.evidence)
    # Text the renderer only passes through (a source title, element text, a reason)
    # never refuses a valid report.
    passed = (
        out.summary
        + chart.format(f"Potentially new {_SCOPE}.")
        + "  - Closest compared source: A potentially novel device (abstract).\n"
        + "  - mechanism: this may be new. \n"
        + "\n## 9. What was not checked\n\n- A reason: possibly new elsewhere.\n"
    )
    module._check_rule_scope(
        view, passed, out.evidence + "\n## U. Uncertainty\n\n- potentially novel\n"
    )


def test_ruling_16_the_reader_counts_works_found_for_other_parts():
    from novelty_harness.adjudication.element_test import ElementDecision, FloorWork

    other = FloorWork("source:s9", ("s9",), ("ANALOGOUS_PRECEDENT",), ("m",), ("f",))
    decision = ElementDecision("BELOW_FLOOR", (), (), 3, "", 2, 0, (), (other,))
    line = rule_lines(_rule_chart(), _finding("element_test_not_found_below_floor"), 3, decision)[0]
    assert "1 further related work was found only by the searches for other parts" in line
    assert "not counted toward the floor" in line
    unrouted = ElementDecision("BELOW_FLOOR", (), (), 3, "", 2, 0, (), (), (other,))
    line = rule_lines(_rule_chart(), _finding("element_test_not_found_below_floor"), 3, unrouted)[0]
    assert "1 further related work has no recorded search route" in line
    assert "found only by the searches for other parts" not in line


def test_s2_n1_the_idea_s_own_words_never_stand_for_the_scope(report_shape):
    import novelty_harness.reporting.reader as module

    shaped = _scoped_report(report_shape)
    first = shaped.ir.target_findings[0]
    own = first.model_copy(update={"claim_scope": f"{first.claim_scope} ({_SCOPE})"})
    ir = shaped.ir.model_copy(update={"target_findings": (own, *shaped.ir.target_findings[1:])})
    worded = shaped.model_copy(update={"ir": ir})
    out = reader.render_reader_report(worded)
    view = module._View(worded, None, None, None)
    lines = out.summary.splitlines()
    i = next(n for n, line in enumerate(lines) if line.startswith("- ") and "[E1]" in line)
    head, cut, tail = lines[i].rpartition(f" ({_SCOPE})")
    assert cut
    lines[i] = head + tail
    with pytest.raises(ValueError, match="lacks its scope"):
        module._check_rule_scope(view, "\n".join(lines), out.evidence)


def test_m2b_an_earlier_research_round_is_named():
    from novelty_harness.adjudication import element_test

    def packet(history):
        return NS(
            manifest=NS(
                query_history=history,
                research_result=NS(request_events=(NS(compiled_query=NS(query_id="q2")),)),
            )
        )

    assert not element_test.last_round_only(packet(("q2",)))
    assert element_test.last_round_only(packet(("q0", "q1", "q2")))
    # The Mac's n2: an escalation that sends every earlier query again adds no new id.
    assert element_test.last_round_only(packet(("q2", "q2")))
    line = rule_lines(
        _rule_chart(),
        _finding("element_test_not_found_floor_met", "budget_stopped"),
        3,
        searches=(("Part", 1, 4),),
        last_round_only=True,
    )[0]
    assert "1 of 4 planned searches were run, counting the last research round only" in line


def test_s2_a_claim_word_inside_the_rendered_scope_never_hides_it():
    from novelty_harness.reporting.reader import _rendered

    line = f'- "patents": possibly new ({_SCOPE}). [E1]'
    assert _rendered(line, _SCOPE, ['"patents"', "patents"])
    quoted = f'- "A part ({_SCOPE})": possibly new. [E1]'
    assert not _rendered(quoted, _SCOPE, [f'"A part ({_SCOPE})"'])
