"""ADR-159: what the reader is told about the guaranteed searches."""

from types import SimpleNamespace

import pytest

from novelty_harness.application.search_share import reader_notice, search_share_notice
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.reporting import reader
from novelty_harness.reporting.search_share_notice import SearchShareNotice
from novelty_harness.research.adaptive.guaranteed_share import (
    RECORD_PATH,
    GuaranteedSearch,
    ShareRecord,
    Tally,
    TargetShare,
    share_rule,
    share_state,
)
from tests.unit.reporting.test_ir import build_ir, compiled_shape
from tests.unit.reporting.test_ir import ir_case as _ir_case
from tests.unit.reporting.test_ir import report_case as _report_case

report_case = _report_case
ir_case = _ir_case
RULE = share_rule(2, "openalex", {EvidenceFamily.SCHOLARLY: ("openalex",)})


@pytest.fixture(scope="module")
def report_shape(report_case, ir_case):
    return compiled_shape(build_ir(report_case, ir_case), ir_case)


def search(number, state, asked=4, kept=0):
    return GuaranteedSearch(
        kind="WORDS",
        query_id=f"qry_{number}",
        sent=state != "NOT_SENT",
        state=state,
        not_sent_reason="DOCUMENTS" if state == "NOT_SENT" else None,
        results_asked=None if state == "NOT_SENT" else asked,
        results_kept=3 if state == "ANSWERED" else kept,
    )


def target(name, *states, combination=False, extras=(1, 0, 3), asked=(4, 4)):
    searches = tuple(search(i, s, n) for i, (s, n) in enumerate(zip(states, asked, strict=False)))
    needed = 1 if combination else 2
    cut_short, nothing_found = share_state(searches, needed)
    return TargetShare(
        target_id=name,
        target_kind="COMBINATION" if combination else "PART",
        required=needed,
        guaranteed=searches,
        extras=Tally(sent=extras[0], failed=extras[1], not_run=extras[2]),
        cut_short=cut_short,
        nothing_found=nothing_found,
    )


def record(*targets, fits=True):
    return ShareRecord(
        rule=RULE, fits=fits, later_steps=Tally(sent=1, failed=1, not_run=9), targets=targets
    )


def told(report, notice):
    found = reader.render_reader_report(report, search_share=notice)
    reader.validate_reader_renditions(report, found, search_share=notice)
    plain = reader.render_reader_report(report)
    new = [x for x in found.summary.splitlines() if x not in plain.summary.splitlines()]
    return new, [x for x in found.evidence.splitlines() if x not in plain.evidence.splitlines()]


def test_without_the_setting_no_byte_changes(report_shape) -> None:
    assert reader.render_reader_report(report_shape) == reader.render_reader_report(
        report_shape, search_share=None
    )
    nobody = SimpleNamespace()  # no lookup at all: it has nothing to look up with
    assert search_share_notice(nobody, "asm", "ctx", setting=None, asm_dir=None) is None


def test_the_exact_sentences(report_shape) -> None:
    ids = [f.target_id for f in report_shape.ir.target_findings]
    rows = [target(i, "ANSWERED", "ANSWERED", asked=(4, 3)) for i in ids]
    rows.append(target("combox", "EMPTY", combination=True, extras=(0, 0, 0), asked=(1,)))
    summary, evidence = told(report_shape, reader_notice(record(*rows), {}, confirmed=True))
    total = 2 * len(ids) + 1
    (line,) = [x for x in summary if "fewest results" in x]
    labels = line.partition("; 3 for ")[2].removesuffix(". [C]")
    assert labels.count('"') == 2 * len(ids)  # every part once, by its own wording
    assert summary == [
        "- 2 searches were guaranteed for each part and 1 for each combination. "
        f"{total} of {total} searches were run and answered. [C]",
        "- An answered search is not a full search: each reads only the first results. The "
        'fewest results that one of these searches was allowed: 1 for "combox"; 3 for '
        f"{labels}. [C]",
        "- The guaranteed searches that were answered found nothing, which can also be due to "
        'their wording, for: "combox". [C]',
        f"- Beyond these, {3 * len(ids)} planned searches and 9 later steps (more results, "
        "citations, searches by meaning) were not run. [C]",
        "- Of those that were run, 0 planned searches and 1 later step failed or came "
        "back incomplete. [C]",
    ]
    assert any(
        "| answered (3 kept of 4 allowed); answered (3 kept of 3 allowed) |" in x for x in evidence
    )
    nothing = "answered, nothing found (0 kept of 1 allowed)"
    assert f"| combox | {nothing} | 0 answered, 0 failed or incomplete, 0 not run |" in evidence
    assert (
        "Later steps of the whole run: 0 answered, 1 failed or incomplete, 9 not run." in evidence
    )


def test_what_went_wrong_is_named(report_shape) -> None:
    ids = [f.target_id for f in report_shape.ir.target_findings]
    rows = [target(i, "ANSWERED", "ANSWERED") for i in ids[1:]]
    rows += [
        target(ids[0], "FAILED", "NOT_SENT"),
        target("combox", combination=True),
    ]
    summary, evidence = told(
        report_shape, reader_notice(record(*rows, fits=False), {}, confirmed=False)
    )
    text = "\n".join(summary)
    assert f"{2 * len(ids) - 2} of {2 * len(ids) + 1} searches were run and answered" in text
    assert "too small for these searches" in text
    (line,) = [x for x in summary if "cut short for" in x]
    assert '"combox"' in line and line.count('"') == 4
    assert "missing or says something else" in summary[-1]
    assert any(
        "| failed (0 kept of 4 allowed); not run (no documents left) |" in x for x in evidence
    )
    assert any("| combox | not planned |" in x for x in evidence)


def test_a_depth_nothing_tells_is_called_unknown(report_shape) -> None:
    ids = [f.target_id for f in report_shape.ir.target_findings]
    rows = [target(i, "ANSWERED", "ANSWERED", asked=(None, 5)) for i in ids]
    summary, evidence = told(report_shape, reader_notice(record(*rows), {}, confirmed=True))
    assert any("was allowed: 5 (1 not known) for " in x for x in summary)
    searches = tuple(search(i, "ANSWERED", n) for i, n in enumerate((None, 5, None)))
    row = rows[0].model_copy(update={"guaranteed": searches})
    (line,) = [
        x
        for x in told(report_shape, reader_notice(record(row, *rows[1:]), {}, confirmed=True))[0]
        if "fewest results" in x
    ]
    assert "5 (2 not known) for " in line and "(1 not known)" in line
    rows = [target(i, "ANSWERED", "ANSWERED", asked=(None, None)) for i in ids]
    found, _ = told(report_shape, reader_notice(record(*rows), {}, confirmed=True))
    assert any("was allowed: not known for " in x for x in found)
    assert any("answered (3 kept of an unknown number allowed)" in x for x in evidence)


@pytest.mark.parametrize(("state", "kept"), [("INCOMPLETE", 2), ("INCOMPLETE", 0), ("FAILED", 0)])
def test_incomplete_is_said_of_an_incomplete_answer_alone(report_shape, state, kept) -> None:
    ids = [f.target_id for f in report_shape.ir.target_findings]
    rows = [target(i, "ANSWERED", "ANSWERED") for i in ids]
    part = rows[0].model_dump()
    cut = (search(0, state, kept=kept).model_dump(), part["guaranteed"][1])
    rows[0] = TargetShare.model_validate({**part, "guaranteed": cut, "cut_short": True})
    summary, evidence = told(report_shape, reader_notice(record(*rows), {}, confirmed=True))
    word = "failed" if state == "FAILED" else "incomplete"
    assert any(f"| {word} ({kept} kept of 4 allowed); answered" in x for x in evidence)
    assert any("searches are cut short for" in x for x in summary)


def test_a_failed_search_kept_nothing() -> None:
    for state in ("FAILED", "EMPTY"):
        with pytest.raises(ValueError):
            search(0, state, kept=1)


def test_a_lost_record_or_one_of_other_parts_is_never_left_unsaid(report_shape) -> None:
    for notice in (
        SearchShareNotice(),
        reader_notice(record(target("mcu_other", "ANSWERED", "ANSWERED")), {}, confirmed=True),
    ):
        summary, evidence = told(report_shape, notice)
        assert evidence == ["What became of the guaranteed searches cannot be worked out."]
        assert len(summary) == 1 and "Treat the search of every part as cut short" in summary[0]


class Broken:
    def load_phase7_context(self, *_args, **_kwargs):
        raise RuntimeError("no such context")


class Unshared:
    def load_phase7_context(self, *_args, **_kwargs):
        manifest = SimpleNamespace(
            research_plan=1, budget_limits=1, research_result=SimpleNamespace(equal_share=None)
        )
        return SimpleNamespace(manifest=manifest)


def test_a_file_alone_is_never_believed(tmp_path) -> None:
    path = tmp_path / RECORD_PATH
    path.parent.mkdir(parents=True)
    path.write_text(record(target("mcu_a", "ANSWERED", "ANSWERED")).model_dump_json())
    for store in (Broken(), Unshared()):
        found = search_share_notice(store, "asm", "ctx", setting=2, asm_dir=tmp_path)
        assert found == SearchShareNotice()


@pytest.mark.parametrize(
    "changes",
    [
        {"cut_short": True},
        {"nothing_found": True},
        {"guaranteed": ()},
        {"required": 3},
    ],
)
def test_a_record_that_contradicts_itself_is_refused(changes) -> None:
    good = target("mcu_a", "ANSWERED", "ANSWERED").model_dump()
    with pytest.raises(ValueError):
        ShareRecord.model_validate({**record().model_dump(), "targets": [{**good, **changes}]})
