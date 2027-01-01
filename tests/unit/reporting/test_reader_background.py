"""ADR-115: the reader's "Treated as background, not searched" list."""

import hashlib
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

# A neutral garden idea (Mac review of ADR-115, m8).
IDEA = {
    "idea_id": "idea_garden",
    "original_input": "Seeds dry out. It costs *time*. Gardens. Saves water. Only clay soil. "
    "Which seed.",
    "problem": {
        "statement": "Seeds dry out.",
        "target_users_or_context": None,
        "significance_claims": ["It costs *time*."],
    },
    "context": {"application_setting": "Gardens."},
    "claimed_advantages": [{"statement": "Saves water."}],
    "constraints": ["Only clay soil."],
    "user_supplied_evidence": [],
    "unknowns": ["Which seed.", "Not in the input."],
}
BOUND = {
    "idea_id": "idea_garden",
    "original_input_sha256": hashlib.sha256(str(IDEA["original_input"]).encode()).hexdigest(),
}


def _row(position, matched, outcome="set_aside_as_background", rule="framing", answer=1):
    return {
        "mcu_id": f"mcu_{position}",
        "rule": rule,
        "first_position": position,
        "named_proposal": answer,
        "matched": matched,
        "outcome": outcome,
        "features": 1,
        "features_carried_by_kept_candidates": 0,
        "features_in_matched_framing": 1,
    }


def _record(a=(), b=(), **changes):
    record = {
        "contract_kind": "part-scope-v1",
        "decompositions": {"decompose_a": list(a), "decompose_b": list(b)},
        "ideas": {"decompose_a": BOUND, "decompose_b": BOUND},
        "stopped": [],
    }
    return record | changes


def _counts(record):
    return {
        task: {
            "named": len(rows),
            "set_aside_as_background": sum(
                1 for r in rows if r["outcome"] == "set_aside_as_background"
            ),
        }
        for task, rows in record["decompositions"].items()
    }


def test_only_set_aside_candidates_are_listed_in_reading_answer_and_position_order():
    record = _record(
        a=[
            _row(4, ["constraints[0]"], answer=2),
            _row(0, ["problem.statement", "problem.significance_claims[0]"]),
            _row(2, ["context.application_setting"], outcome="kept_with_mechanism"),
            _row(3, [], outcome="left_out", rule="summary"),
            _row(9, ["constraints[0]"]),
        ],
        b=[_row(1, ["claimed_advantages[0].statement"])],
    )
    notice = build_background_notice(record, IDEA)
    assert not notice.unreadable
    assert notice.items == (
        BackgroundItem(
            "A",
            1,
            1,
            ("the problem", "a claim about why it matters"),
            ("Seeds dry out.", "It costs *time*."),
        ),
        BackgroundItem("A", 1, 10, ("a limit",), ("Only clay soil.",)),
        BackgroundItem("A", 2, 5, ("a limit",), ("Only clay soil.",)),
        BackgroundItem("B", 1, 2, ("a claimed advantage",), ("Saves water.",)),
    )


def test_unresolvable_path_keeps_the_line_without_text():
    notice = build_background_notice(_record(a=[_row(0, ["constraints[7]"])]), IDEA)
    assert notice.items == (BackgroundItem("A", 1, 1, ("a limit",), ()),)


@pytest.mark.parametrize(
    "record",
    [
        {"contract_kind": "other"},
        [],
        _record(decompositions={"decompose_c": []}),
        _record(a=[_row(-1, ["constraints[0]"])]),
        _record(a=[_row(True, ["constraints[0]"])]),
        _record(a=[_row(0, ["constraints[0]"], answer=0)]),
        _record(a=[_row(0, ["constraints[0]"], answer=True)]),
        _record(a=[_row(0, "constraints[0]")]),
        _record(a=[_row(0, [])]),
        _record(a=[_row(0, [3])]),
        _record(a=["row"]),
        _record(a=[_row(0, ["constraints[0]"], outcome="set_aside")]),
        _record(a=[{k: v for k, v in _row(0, ["constraints[0]"]).items() if k != "outcome"}]),
        _record(a=[_row(0, ["constraints[0]"], rule="summary")]),
        # m4: only framing paths, and an unknown only when the input quotes it.
        _record(a=[_row(0, ["original_input"])]),
        _record(a=[_row(0, ["claimed_advantages[0].dimension"])]),
        _record(a=[_row(0, ["unknowns[1]"])]),
        # m6: a stopped task never reaches a report.
        _record(stopped=["decompose_a"]),
        # m2: bound to another idea, or not bound at all.
        _record(ideas={"decompose_a": BOUND, "decompose_b": {**BOUND, "idea_id": "other"}}),
        _record(ideas={"decompose_a": BOUND}),
        {k: v for k, v in _record().items() if k != "ideas"},
    ],
)
def test_a_malformed_or_foreign_record_is_shown_as_unreadable_never_omitted(record):
    assert build_background_notice(record, IDEA) == BackgroundNotice(items=(), unreadable=True)


def _job(tmp_path: Path, *, record=None, finish=None, settings=None, idea=True):
    asm = tmp_path / "runs" / "asm_x"
    asm.mkdir(parents=True)
    if idea:
        (asm / "canonical_idea.json").write_text(json.dumps(IDEA))
    for name, value in (
        ("part-scope-v1.json", record),
        ("finish-check-v1.json", finish),
        ("run-settings.json", settings),
    ):
        if value is not None:
            (tmp_path / name).write_text(value if isinstance(value, str) else json.dumps(value))
    return tmp_path, asm


SCOPED = {"decomposition_scope": "part-scope-v1"}


def _scoped_job(tmp_path: Path, record, **kwargs):
    if "finish" not in kwargs:
        kwargs["finish"] = {"part_scope": _counts(record)}
    kwargs.setdefault("settings", SCOPED)
    return _job(tmp_path, record=record, **kwargs)


UNREADABLE = BackgroundNotice(items=(), unreadable=True)


def test_older_runs_and_original_scope_get_no_notice(tmp_path):
    assert load_background_notice(*_job(tmp_path / "a")) is None
    assert load_background_notice(*_job(tmp_path / "b", finish={"targets": 3})) is None
    assert load_background_notice(*_job(tmp_path / "c", settings={"max_targets": 8})) is None
    # Follow-up review m-c: "original" named explicitly is still a run without the check.
    original = {"decomposition_scope": "original"}
    assert load_background_notice(*_job(tmp_path / "d", settings=original)) is None


def test_scoped_run_record_is_read_with_the_runs_idea_record(tmp_path):
    record = _record(a=[_row(0, ["constraints[0]"])])
    assert load_background_notice(*_scoped_job(tmp_path / "a", record)) == BackgroundNotice(
        items=(BackgroundItem("A", 1, 1, ("a limit",), ("Only clay soil.",)),)
    )
    assert load_background_notice(*_scoped_job(tmp_path / "b", _record())) == BackgroundNotice(
        items=()
    )


def test_every_piece_of_a_scoped_run_must_be_there_and_agree(tmp_path):
    """Mac review of ADR-115: minor 1 of the first review, and m1, m2, m3, m6."""
    record = _record(a=[_row(0, ["constraints[0]"])])
    counted = {"part_scope": _counts(record)}
    jobs = [
        _job(tmp_path / "a", finish=counted, settings=SCOPED),  # m3: no record
        _job(tmp_path / "b", settings=SCOPED),  # m2: record and counts deleted together
        _scoped_job(tmp_path / "c", _record(), finish=counted),  # fewer than counted
        _scoped_job(tmp_path / "d", record, finish=counted | {"part_scope": _counts(_record())}),
        _scoped_job(tmp_path / "e", record, settings={}),  # m2: scope not named
        _scoped_job(tmp_path / "f", record, settings={"decomposition_scope": "original"}),
        _scoped_job(tmp_path / "g", record, finish={"targets": 3}),  # no counts
        _scoped_job(tmp_path / "h", record, finish="{not json"),  # m1
        _scoped_job(tmp_path / "i", record, finish=["a list"]),  # m1
        _scoped_job(
            tmp_path / "j",
            record,
            finish={"part_scope": {"decompose_a": {"set_aside_as_background": True}}},
        ),  # m6: a True count is not 1
        _scoped_job(tmp_path / "k", record, idea=False),
        _scoped_job(tmp_path / "l", "{not json", finish=counted),
        _job(tmp_path / "m", record=record, finish=counted),  # no run settings
        # Follow-up review m-a: both readings, each bound and counted.
        _scoped_job(tmp_path / "n", _record(decompositions={}), finish={"part_scope": {}}),
        _scoped_job(
            tmp_path / "o",
            only_a := _record(
                decompositions={"decompose_a": [_row(0, ["constraints[0]"])]},
                ideas={"decompose_a": BOUND},
            ),
            finish={"part_scope": _counts(only_a)},
        ),
        _scoped_job(
            tmp_path / "p",
            record,
            finish={"part_scope": {"decompose_a": _counts(record)["decompose_a"]}},
        ),
    ]
    for job in jobs:
        assert load_background_notice(*job) == UNREADABLE, job


def test_a_linked_file_or_any_failure_is_unreadable_never_raised(tmp_path, monkeypatch):
    """First review of ADR-115, minors 3 and 4."""
    record = _record(a=[_row(0, ["constraints[0]"])])
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"part_scope": _counts(record)}))
    job, asm = _scoped_job(tmp_path / "a", record)
    (job / "finish-check-v1.json").unlink()
    (job / "finish-check-v1.json").symlink_to(outside)
    assert load_background_notice(job, asm) == UNREADABLE
    job, asm = _scoped_job(tmp_path / "b", record)

    def boom(*_args, **_kwargs):
        raise RecursionError

    monkeypatch.setattr(json, "loads", boom)
    assert load_background_notice(job, asm) == UNREADABLE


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
            b=[_row(2, ["unknowns[9]"], answer=2)],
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
        "- Reading A, answer 1, candidate 1: restates the problem, a claim about why it "
        'matters: "Seeds dry out"; "It costs \\*time\\*".'
    ) in summary
    assert "- Reading B, answer 2, candidate 3: restates an open question you stated." in summary
    both = BackgroundNotice(
        items=(
            BackgroundItem("A", 1, 2, ("a limit",), ("Only clay soil.",)),
            BackgroundItem("B", 1, 1, ("a limit",), ("Only clay soil.",)),
            BackgroundItem("B", 1, 4, ("a limit",), ()),
            BackgroundItem("B", 1, 5, ("a limit",), ()),
        )
    )
    merged = reader.render_reader_report(report_shape, background=both).summary
    assert (
        "- Reading A, answer 1, candidate 2 and reading B, answer 1, candidate 1: restates a "
        'limit: "Only clay soil".' in merged
    )
    assert (
        "- Reading B, answer 1, candidate 4: restates a limit.\n"
        "- Reading B, answer 1, candidate 5: restates a limit." in merged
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


# ADR-119 (part-scope-v3): steps and the whole configuration, set aside before alignment.
STRUCTURAL_ROW = {
    "reading": "A",
    "rule": "step",
    "kind": "candidate",
    "item_id": "mcu_s1",
    "label": "First step",
    "held_by_reading": "B",
    "held_by_combination": "comb_b",
}


def _v3_job(tmp_path: Path, rows, alignment=None):
    record = _record() if rows is None else _record(structural_set_asides=rows)
    job, asm = _scoped_job(tmp_path, record, settings={"decomposition_scope": "part-scope-v3"})
    (asm / "mcu_alignment.json").write_text(json.dumps(alignment or {"pairs": []}))
    return job, asm


def test_a_v3_run_lists_its_structural_set_asides_beside_the_background(tmp_path):
    notice = load_background_notice(*_v3_job(tmp_path / "a", [STRUCTURAL_ROW]))
    assert notice is not None and notice.items == () and notice.wording == ()
    assert notice.structural == (("A", "step", "candidate", "mcu_s1", "First step", "B", "comb_b"),)
    lines = reader._structural_lines(notice)
    assert lines[1] == "## Steps and the whole arrangement, not counted as parts"
    assert "kept as a step of reading B's combination comb\\_b" in lines[-1]
    empty = load_background_notice(*_v3_job(tmp_path / "b", []))
    assert empty is not None and reader._structural_lines(empty)[-1] == "- none"


def test_a_missing_or_malformed_structural_list_is_unreadable_and_hides_nothing(tmp_path):
    for name, rows in (("a", None), ("b", [STRUCTURAL_ROW | {"rule": "framing"}])):
        notice = load_background_notice(*_v3_job(tmp_path / name, rows))
        assert notice is not None and notice.structural_unreadable and not notice.unreadable
        assert reader._structural_lines(notice)[-1] == (
            "- The record of these items could not be read."
        )


def test_other_runs_get_no_structural_section(tmp_path):
    notice = load_background_notice(*_scoped_job(tmp_path, _record()))
    assert notice is not None and notice.structural is None
    assert reader._structural_lines(notice) == []


def test_an_unreadable_background_record_never_hides_the_structural_list(tmp_path):
    # ADR-119 review M1.
    record = _record(stopped=["decompose_a"], structural_set_asides=[STRUCTURAL_ROW])
    job, asm = _job(
        tmp_path,
        record=record,
        finish={"part_scope": {}},
        settings={"decomposition_scope": "part-scope-v3"},
    )
    (asm / "mcu_alignment.json").write_text(json.dumps({"pairs": []}))
    notice = load_background_notice(job, asm)
    assert notice is not None and notice.unreadable
    assert notice.structural == (("A", "step", "candidate", "mcu_s1", "First step", "B", "comb_b"),)


# ADR-146 (the Mac's read W, F3): each 0-call repair of a typed answer is listed.
REPAIRS = {
    "decompose_b": [
        {
            "attempt": 2,
            "rule": "repair-combination-endpoint-v1",
            "path": "combinations[0].combination.relationships[1].object",
        },
    ],
    "decompose_a": [
        {"attempt": 1, "rule": "repair-uniform-span-v1", "path": "candidates[3].source_support[0]"},
        {
            "attempt": 1,
            "rule": "repair-endpoint-concept-v1",
            "path": "candidates[2].mcu.relationships[0].subject",
        },
    ],
}
REPAIR_HEADING = "## Answers repaired before they were checked"


def test_recorded_repairs_are_listed_by_reading_answer_part_or_link_and_rule(
    tmp_path, report_shape
):
    record = _record(a=[_row(0, ["constraints[0]"])], typed_repairs=REPAIRS)
    notice = load_background_notice(*_scoped_job(tmp_path / "a", record))
    assert notice is not None and not notice.unreadable and len(notice.items) == 1
    assert notice.repairs == (
        ("A", 1, "repair-uniform-span-v1", "candidates[3].source_support[0]"),
        ("A", 1, "repair-endpoint-concept-v1", "candidates[2].mcu.relationships[0].subject"),
        (
            "B",
            2,
            "repair-combination-endpoint-v1",
            "combinations[0].combination.relationships[1].object",
        ),
    )
    summary = reader.render_reader_report(report_shape, background=notice).summary
    assert REPAIR_HEADING in summary
    assert (
        "- Reading A, answer 1: a quote of part candidates\\[3\\] "
        "(candidates\\[3\\].source\\_support\\[0\\]):" in summary
    )
    assert "- Reading A, answer 1: a link of part candidates\\[2\\]" in summary
    assert "- Reading B, answer 2: a link of combination combinations\\[0\\]" in summary
    assert "(repair-combination-endpoint-v1)." in summary


def test_no_repair_record_no_section_and_a_malformed_one_is_unreadable(tmp_path, report_shape):
    plain = load_background_notice(*_scoped_job(tmp_path / "a", _record()))
    assert plain is not None and plain.repairs is None
    assert REPAIR_HEADING not in reader.render_reader_report(report_shape, background=plain).summary
    for n, bad in enumerate(
        (
            {"decompose_a": [{"attempt": 1, "rule": "repair-x", "path": "candidates[0]"}]},
            {
                "decompose_a": [
                    {
                        "attempt": 1,
                        "rule": "repair-uniform-span-v1",
                        "path": "candidates[0].statement",
                    }
                ]
            },
            {"decompose_c": [REPAIRS["decompose_a"][0]]},
            [],
        )
    ):
        notice = load_background_notice(
            *_scoped_job(tmp_path / f"b{n}", _record(typed_repairs=bad))
        )
        assert notice is not None and notice.repairs == () and notice.repairs_unreadable
        summary = reader.render_reader_report(report_shape, background=notice).summary
        assert "- The record of these repairs could not be read." in summary


def test_repairs_are_listed_even_when_another_piece_is_unreadable(tmp_path):
    record = _record(typed_repairs=REPAIRS)
    job, asm = _scoped_job(tmp_path, record, settings={"decomposition_scope": "nonsense"})
    notice = load_background_notice(job, asm)
    assert notice is not None and notice.unreadable and notice.repairs and len(notice.repairs) == 3
    bad = {"decompose_a": [dict(REPAIRS["decompose_a"][0], attempt=True)]}
    notice = load_background_notice(*_scoped_job(tmp_path / "t", _record(typed_repairs=bad)))
    assert notice is not None and notice.repairs_unreadable
