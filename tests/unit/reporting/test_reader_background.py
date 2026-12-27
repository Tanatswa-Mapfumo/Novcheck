"""ADR-115: the reader's "Treated as background, not searched" list."""

import json
from pathlib import Path

import pytest

from novelty_harness.reporting import reader
from novelty_harness.reporting.background_notice import (
    BackgroundItem,
    BackgroundNotice,
    build_background_notice,
    load_background_notice,
)
from tests.unit.reporting.test_ir import build_ir, compiled_shape
from tests.unit.reporting.test_ir import ir_case as _ir_case
from tests.unit.reporting.test_ir import report_case as _report_case

report_case = _report_case
ir_case = _ir_case

HEADING = "## Treated as background, not searched"

IDEA = {
    "problem": {
        "statement": "Lamps waste power.",
        "target_users_or_context": None,
        "significance_claims": ["It costs *money*."],
    },
    "context": {"application_setting": "Homes."},
    "claimed_advantages": [{"statement": "Saves energy."}],
    "constraints": ["Only small rooms."],
    "user_supplied_evidence": [],
    "unknowns": ["Which bulb."],
}


def _row(position, matched, outcome="set_aside_as_background", rule="framing"):
    return {
        "mcu_id": f"mcu_{position}",
        "rule": rule,
        "first_position": position,
        "named_proposal": 1,
        "matched": matched,
        "outcome": outcome,
        "features": 1,
        "features_carried_by_kept_candidates": 0,
        "features_in_matched_framing": 1,
    }


def _record(a=(), b=()):
    return {
        "contract_kind": "part-scope-v1",
        "decompositions": {"decompose_a": list(a), "decompose_b": list(b)},
        "stopped": [],
    }


def test_only_set_aside_candidates_are_listed_in_reading_and_position_order():
    record = _record(
        a=[
            _row(4, ["constraints[0]"]),
            _row(0, ["problem.statement", "problem.significance_claims[0]"]),
            _row(2, ["context.application_setting"], outcome="kept_with_mechanism"),
            _row(3, [], outcome="left_out", rule="summary"),
        ],
        b=[_row(1, ["claimed_advantages[0].statement"])],
    )
    notice = build_background_notice(record, IDEA)
    assert not notice.unreadable
    assert notice.items == (
        BackgroundItem(
            "A",
            1,
            ("the problem", "a claim about why it matters"),
            ("Lamps waste power.", "It costs *money*."),
        ),
        BackgroundItem("A", 5, ("a limit",), ("Only small rooms.",)),
        BackgroundItem("B", 2, ("a claimed advantage",), ("Saves energy.",)),
    )


def test_unresolvable_path_keeps_the_line_without_text():
    notice = build_background_notice(_record(a=[_row(0, ["unknowns[7]"])]), IDEA)
    assert notice.items == (BackgroundItem("A", 1, ("an open question you stated",), ()),)


@pytest.mark.parametrize(
    "record",
    [
        {"contract_kind": "other"},
        [],
        {"contract_kind": "part-scope-v1", "decompositions": {"decompose_c": []}},
        _record(a=[_row(-1, ["constraints[0]"])]),
        _record(a=[_row(True, ["constraints[0]"])]),
        _record(a=[_row(0, "constraints[0]")]),
        _record(a=[_row(0, [])]),
        _record(a=[_row(0, [3])]),
        _record(a=["row"]),
        _record(a=[_row(0, ["constraints[0]"], outcome="set_aside")]),
        _record(a=[{k: v for k, v in _row(0, ["constraints[0]"]).items() if k != "outcome"}]),
    ],
)
def test_a_malformed_record_is_shown_as_unreadable_never_omitted(record):
    assert build_background_notice(record, IDEA) == BackgroundNotice(items=(), unreadable=True)


def _job(tmp_path: Path, *, finish=None, record=None, idea=True) -> tuple[Path, Path]:
    asm = tmp_path / "runs" / "asm_x"
    asm.mkdir(parents=True)
    if idea:
        (asm / "canonical_idea.json").write_text(json.dumps(IDEA))
    if finish is not None:
        (tmp_path / "finish-check-v1.json").write_text(json.dumps(finish))
    if record is not None:
        (tmp_path / "part-scope-v1.json").write_text(
            record if isinstance(record, str) else json.dumps(record)
        )
    return tmp_path, asm


def test_older_runs_and_original_scope_get_no_notice(tmp_path):
    assert load_background_notice(*_job(tmp_path / "a")) is None
    assert load_background_notice(*_job(tmp_path / "b", finish={"targets": 3})) is None
    assert load_background_notice(*_job(tmp_path / "c", finish="not an object")) is None


def test_scoped_run_with_nothing_named_gets_an_empty_list(tmp_path):
    job = _job(tmp_path, finish={"part_scope": {}})
    assert load_background_notice(*job) == BackgroundNotice(items=())


def test_scoped_run_record_is_read_with_the_runs_idea_record(tmp_path):
    job = _job(tmp_path, record=_record(a=[_row(0, ["constraints[0]"])]))
    notice = load_background_notice(*job)
    assert notice == BackgroundNotice(
        items=(BackgroundItem("A", 1, ("a limit",), ("Only small rooms.",)),)
    )


def test_unreadable_files_are_reported(tmp_path):
    bad = _job(tmp_path / "a", record="{not json")
    no_idea = _job(tmp_path / "b", record=_record(), idea=False)
    for job in (bad, no_idea):
        assert load_background_notice(*job) == BackgroundNotice(items=(), unreadable=True)


@pytest.fixture(scope="module")
def report_shape(report_case, ir_case):
    return compiled_shape(build_ir(report_case, ir_case), ir_case)


def test_absent_notice_changes_no_byte(report_shape):
    plain = reader.render_reader_report(report_shape)
    assert plain == reader.render_reader_report(report_shape, background=None)
    assert HEADING not in plain.summary


def test_listed_candidates_render_one_inert_line_each(report_shape):
    notice = build_background_notice(
        _record(
            a=[_row(0, ["problem.statement", "problem.significance_claims[0]"])],
            b=[_row(2, ["unknowns[9]"])],
        ),
        IDEA,
    )
    renditions = reader.render_reader_report(report_shape, background=notice)
    reader.validate_reader_renditions(report_shape, renditions, background=notice)
    summary = renditions.summary
    assert HEADING in summary
    assert "kept as context and not searched" in summary
    assert "describe what it does and how, as a working step" in summary
    assert (
        "- Reading A, candidate 1: restates the problem, a claim about why it matters: "
        '"Lamps waste power"; "It costs \\*money\\*".'
    ) in summary
    assert "- Reading B, candidate 3: restates an open question you stated." in summary
    both = BackgroundNotice(
        items=(
            BackgroundItem("A", 2, ("a limit",), ("Only small rooms.",)),
            BackgroundItem("B", 1, ("a limit",), ("Only small rooms.",)),
            BackgroundItem("B", 4, ("a limit",), ()),
            BackgroundItem("B", 5, ("a limit",), ()),
        )
    )
    merged = reader.render_reader_report(report_shape, background=both).summary
    assert (
        '- Reading A, candidate 2 and reading B, candidate 1: restates a limit: "Only small rooms".'
        in merged
    )
    assert (
        "- Reading B, candidate 4: restates a limit.\n- Reading B, candidate 5: restates a limit."
        in merged
    )
    # The list sits after the parts and before the questions; the evidence file is unchanged.
    assert summary.index("## Your idea, part by part") < summary.index(HEADING)
    assert renditions.evidence == reader.render_reader_report(report_shape).evidence
    # The re-render check refuses renditions made without the same notice.
    with pytest.raises(Exception, match="re-render"):
        reader.validate_reader_renditions(report_shape, renditions)


def test_empty_and_unreadable_lists_are_stated(report_shape):
    empty = reader.render_reader_report(report_shape, background=BackgroundNotice(items=()))
    assert f"{HEADING}\n" in empty.summary
    assert "\n- none\n" in empty.summary
    unreadable = reader.render_reader_report(
        report_shape, background=BackgroundNotice(items=(), unreadable=True)
    )
    assert "- The record of these candidates could not be read." in unreadable.summary


def test_a_record_that_disagrees_with_the_finish_check_is_unreadable(tmp_path):
    """Review of ADR-115, minor 1: counted set-asides with no record, or a different
    number of them, are never shown as "none" or as a shorter list."""
    counted = {"part_scope": {"decompose_a": {"named": 1, "set_aside_as_background": 1}}}
    missing = _job(tmp_path / "a", finish=counted)
    fewer = _job(tmp_path / "b", finish=counted, record=_record())
    more = _job(
        tmp_path / "c",
        finish={"part_scope": {"decompose_a": {"named": 1, "kept": 1}}},
        record=_record(a=[_row(0, ["constraints[0]"])]),
    )
    for job in (missing, fewer, more):
        assert load_background_notice(*job) == BackgroundNotice(items=(), unreadable=True)
    agreeing = _job(tmp_path / "d", finish=counted, record=_record(a=[_row(0, ["constraints[0]"])]))
    assert len(load_background_notice(*agreeing).items) == 1


def test_a_linked_file_or_any_failure_is_unreadable_never_raised(tmp_path, monkeypatch):
    """Review of ADR-115, minors 3 and 4."""
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(_record()))
    job, asm = _job(tmp_path / "a")
    (job / "part-scope-v1.json").symlink_to(outside)
    assert load_background_notice(job, asm) == BackgroundNotice(items=(), unreadable=True)
    job, asm = _job(tmp_path / "b", record=_record())

    def boom(*_args, **_kwargs):
        raise RecursionError

    monkeypatch.setattr(json, "loads", boom)
    assert load_background_notice(job, asm) == BackgroundNotice(items=(), unreadable=True)
