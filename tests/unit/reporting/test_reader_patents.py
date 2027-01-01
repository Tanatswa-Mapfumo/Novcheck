"""ADR-152: what the reader is told about the separate patent step."""

import json
import re
from pathlib import Path

import pytest

from novelty_harness.reporting import patent_notice, reader
from novelty_harness.reporting.patent_notice import RULE, PatentNotice, load_patent_notice
from novelty_harness.research import patent_step
from novelty_harness.research.patent_step import PatentPart, PatentQuery, PatentRecord
from novelty_harness.web import patents
from tests.unit.reporting.test_ir import build_ir, compiled_shape
from tests.unit.reporting.test_ir import ir_case as _ir_case
from tests.unit.reporting.test_ir import report_case as _report_case

report_case = _report_case
ir_case = _ir_case
SOURCE = Path(__file__).parents[3] / "src" / "novelty_harness"


@pytest.fixture(scope="module")
def report_shape(report_case, ir_case):
    return compiled_shape(build_ir(report_case, ir_case), ir_case)


def query(part, outcome="ANSWERED"):
    return PatentQuery(
        part=part, query_id="q", from_query_id="p", text="relay", words="all", outcome=outcome
    )


def part(name, searched=True, patent=None):
    return PatentPart(part=name, searched=searched, families_found=0, compared_patent=patent)


def saved(root, record, *, settings=None):
    (root / "asm" / "phase4").mkdir(parents=True)
    if settings is None:
        settings = {"patent_search": RULE, "patent_search_requests": 9}
    (root / "run-settings.json").write_text(json.dumps(settings))
    if record is not None:
        text = record if isinstance(record, str) else record.model_dump_json()
        (root / "asm" / "phase4" / "patents.json").write_text(text)
    return load_patent_notice(root, root / "asm")


def record(**changes):
    values = {
        "status": "RAN",
        "max_requests": 9,
        "queries": (query("a"), query("b", "FAILED"), query("a"), query("d", "STOPPED")),
        "parts": (part("a", patent="EP1A1"), part("b", False), part("c", False), part("d", False)),
        "reason": "TIME_LIMIT",
    }
    return PatentRecord(**(values | changes))


def test_without_the_step_no_byte_changes(tmp_path, report_shape) -> None:
    assert saved(tmp_path, None, settings={"max_model_calls": 30}) is None
    assert load_patent_notice(tmp_path / "none", tmp_path / "none") is None
    plain = reader.render_reader_report(report_shape, sources_per_unit=1)
    assert plain == reader.render_reader_report(report_shape, sources_per_unit=1, patents=None)
    assert "atent" not in plain.summary.replace("patents", "")


def test_the_record_is_read_as_the_step_writes_it(tmp_path) -> None:
    assert patent_step.RULE == RULE and patent_step.RECORD_PATH == "phase4/patents.json"
    assert saved(tmp_path, record()) == PatentNotice(
        status="RAN",
        tried=4,
        answered=2,
        parts=("a", "b", "c", "d"),
        failed=("b",),
        unfinished=("c", "d"),
        with_patent=1,
        ended="EARLY",
    )


@pytest.mark.parametrize("status", ["SKIPPED", "FAILED"])
def test_a_step_that_did_not_run_is_told(tmp_path, status) -> None:
    found = saved(tmp_path, PatentRecord(status=status, max_requests=9))
    assert found == PatentNotice(status=status)


@pytest.mark.parametrize(
    ("text", "settings"),
    [
        (None, None),
        ("{", None),
        ("[]", None),
        (record(max_requests=8), None),
        (record(), {}),
        (record(parts=()), None),
        (record(parts=(part("a"), part("a"))), None),
        (record(parts=(part("a"),)), None),
        (record(parts=(part("a", False), part("b"), part("d"))), None),
        (record().model_dump_json().replace('"RAN"', '"DONE"'), None),
        (record().model_dump_json().replace('"STOPPED"', '"LOST"'), None),
    ],
)
def test_a_record_that_does_not_agree_is_unreadable(tmp_path, text, settings) -> None:
    assert saved(tmp_path, text, settings=settings) == PatentNotice(status="UNREADABLE")


def section(report, **options):
    found = reader.render_reader_report(report, **options)
    reader.validate_reader_renditions(report, found, **options)
    text = found.summary.split("What was not checked", 1)[1]
    return [line for line in text.splitlines() if line.startswith("- ")], found


def test_the_exact_sentences_of_a_step_that_ran(report_shape) -> None:
    parts = [f.target_id for f in report_shape.ir.target_findings]
    six = (parts * 6)[:6]
    notice = PatentNotice(status="RAN", tried=9, answered=8, parts=tuple(six), with_patent=2)
    lines, found = section(report_shape, patents=notice, sources_per_unit=1)
    assert lines[:3] == [
        "- At most 1 paper and at most one patent per unit were compared (a per-run limit on "
        "papers; the default is 3). [U]",
        "- Patents were searched in a separate, small step at the European Patent Office: 9 "
        "searches tried, 8 answered, for 6 of 6 parts. Titles and English abstracts only, no "
        "claims and no full text. [C]",
        "- A patent search here is never complete. A patent to compare was found for 2 of 6 "
        "parts; others may exist. [C]",
    ]
    assert "One source per unit" not in found.summary
    assert "a few searches are not coverage" in found.evidence
    lines, _ = section(
        report_shape,
        patents=PatentNotice(
            status="RAN",
            tried=2,
            answered=1,
            parts=(parts[0], parts[0], parts[-1]),
            failed=(parts[0],),
            unfinished=(parts[-1],),
            ended="EARLY",
        ),
    )
    assert lines[0] == "- At most 3 papers and at most one patent per unit were compared. [U]"
    assert "for 1 of 3 parts." in lines[1]
    assert lines[2] == (
        "- A patent search here is never complete. No patent to compare was found, which does "
        "not mean that none exists. [C]"
    )
    assert lines[3].startswith("- The patent provider failed for: ")
    assert lines[4].startswith("- No patent search was finished for: ")
    assert parts[0] not in lines[3] and parts[-1] not in lines[4]  # named in words
    assert lines[5] == "- The patent step was cut short; planned searches may be missing. [C]"


def test_the_request_limit_and_the_eight_places_are_told(report_shape, monkeypatch) -> None:
    assert patent_notice.MAX_PATENT_PLACES == patents.MAX_PLACES
    part = report_shape.ir.target_findings[0].target_id
    notice = PatentNotice(
        status="RAN", tried=1, answered=1, parts=(part,), with_patent=1, ended="REQUEST_LIMIT"
    )
    lines, _ = section(report_shape, patents=notice)
    assert lines[3] == (
        "- The patent step used all its allowed requests; planned searches may be missing. [C]"
    )
    monkeypatch.setattr(reader, "MAX_PATENT_PLACES", 0)
    lines, _ = section(report_shape, patents=notice)
    assert lines[3] == "- At most 0 units were compared with a patent. [U]"


@pytest.mark.parametrize("name", ["mcu_of_another_run", "\ud800"])
def test_a_record_of_other_parts_is_not_believed(report_shape, name) -> None:
    notice = PatentNotice(status="RAN", tried=1, answered=1, parts=(name,), with_patent=1)
    lines, found = section(report_shape, patents=notice, sources_per_unit=1)
    assert "Treat patents as not searched." in lines[0]
    assert lines[1].startswith("- One source per unit was compared")
    assert name not in found.summary and name not in found.evidence


@pytest.mark.parametrize(
    ("status", "words"),
    [
        ("SKIPPED", "Patents were not searched: too little of the run's time was left."),
        ("FAILED", "The patent search broke off with an error, and nothing from it was used."),
        ("UNREADABLE", "Treat patents as not searched."),
    ],
)
def test_a_step_without_a_result_keeps_the_source_limit(report_shape, status, words) -> None:
    lines, _ = section(report_shape, patents=PatentNotice(status=status), sources_per_unit=1)
    assert words in lines[0]
    assert lines[1].startswith("- One source per unit was compared")


def test_patents_are_no_longer_listed_as_without_a_provider(report_shape) -> None:
    plain, _ = section(report_shape)
    told, _ = section(report_shape, patents=PatentNotice(status="SKIPPED"))
    before = [line for line in plain if "No search provider" in line]
    after = [line for line in told if "No search provider" in line]
    for line in before:
        assert re.search(r"\bpatents\b", line)
    assert not any(re.search(r"\bpatents\b", line) for line in after)


def test_nothing_that_judges_reads_the_note() -> None:
    readers = {
        path.relative_to(SOURCE).as_posix()
        for path in SOURCE.rglob("*.py")
        if "patent_notice" in path.read_text(encoding="utf-8")
    }
    assert readers == {
        "application/phase8_exports.py",
        "reporting/patent_notice.py",
        "reporting/reader.py",
        "web/assessment.py",
    }
