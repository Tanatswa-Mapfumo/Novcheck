"""ADR-102 (Proposed): two order-judges may give different gaps or needs one ID.

artifact_proposed_needs keeps such a clash between JUDGE_RUN answers as separate
entries with content-derived IDs, independent of artifact order. Equal entries join as
one. ADR-103 (Proposed): a clash involving a role case or a rebuttal is kept apart too.
"""

import json
from types import SimpleNamespace

import pytest

from novelty_harness.adjudication.needs import (
    JUDGE_ID_SUFFIX_LENGTH,
    artifact_proposed_needs,
)

SCOPE = {
    "assessment_id": "asm_00000000000000000000000000000000",
    "assessment_context_id": "p7ctx_x",
    "phase6_snapshot_id": "p6snap_x",
    "target_id": "mcu_t",
}


def gap(request_id="judge-mcu_t-gap-1", reason="Look for earlier timers"):
    return {
        **SCOPE,
        "request_id": request_id,
        "requesting_stage": "ADJUDICATION",
        "gap_type": "COVERAGE",
        "reason": reason,
        "research_hypothesis": "An earlier record may exist",
        "material_gate": "C",
        "stop_condition": "Stop after one search",
    }


def need(need_id="judge-mcu_t-need-1", reason="The sensor kind is not stated"):
    return {
        **SCOPE,
        "need_id": need_id,
        "reason": reason,
        "missing_input_fields": ["sensor_kind"],
        "resolution_requirement": "Name the sensor kind",
    }


def artifact(kind, gaps=(), needs=()):
    body = {"research_gaps": list(gaps), "input_needs": list(needs)}
    if kind == "JUDGE_RUN":
        body = {"finding": body}
    return SimpleNamespace(target_id="mcu_t", kind=kind, document_json=json.dumps(body))


def joined(*artifacts):
    return artifact_proposed_needs(tuple(artifacts), "mcu_t")  # type: ignore[arg-type]


def test_two_judges_clashing_on_a_gap_id_keep_both_gaps():
    a = artifact("JUDGE_RUN", gaps=[gap(reason="first judge")])
    b = artifact("JUDGE_RUN", gaps=[gap(reason="second judge")])
    _, gaps = joined(a, b)
    assert len(gaps) == 2
    assert {g.reason for g in gaps} == {"first judge", "second judge"}
    for g in gaps:
        base, _, suffix = g.request_id.rpartition("-")
        assert base == "judge-mcu_t-gap-1" and len(suffix) == JUDGE_ID_SUFFIX_LENGTH
    # The IDs and their order depend on content only, never on the judges' order.
    _, swapped = joined(b, a)
    assert [g.request_id for g in swapped] == [g.request_id for g in gaps]
    assert swapped == gaps


def test_two_judges_clashing_on_a_need_id_keep_both_needs():
    a = artifact("JUDGE_RUN", needs=[need(reason="first")])
    b = artifact("JUDGE_RUN", needs=[need(reason="second")])
    needs, _ = joined(a, b)
    assert len(needs) == 2 and len({n.need_id for n in needs}) == 2


def test_equal_entries_still_join_as_one_and_keep_their_id():
    a = artifact("JUDGE_RUN", gaps=[gap()], needs=[need()])
    b = artifact("JUDGE_RUN", gaps=[gap()], needs=[need()])
    needs, gaps = joined(a, b)
    assert [g.request_id for g in gaps] == ["judge-mcu_t-gap-1"]
    assert [n.need_id for n in needs] == ["judge-mcu_t-need-1"]


def test_no_clash_is_unchanged():
    a = artifact("JUDGE_RUN", gaps=[gap("judge-mcu_t-gap-1")])
    b = artifact("JUDGE_RUN", gaps=[gap("judge-mcu_t-gap-2", reason="other")])
    _, gaps = joined(a, b)
    assert [g.request_id for g in gaps] == ["judge-mcu_t-gap-1", "judge-mcu_t-gap-2"]


@pytest.mark.parametrize("other", ["PROSECUTION_CASE", "DEFENSE_CASE", "REBUTTAL"])
def test_a_clash_involving_a_role_or_rebuttal_is_kept_apart_too(other):
    # ADR-103: a role case or a rebuttal clashing with a judge keeps both entries.
    needs, gaps = joined(
        artifact(other, gaps=[gap(reason="x")], needs=[need(reason="x")]),
        artifact("JUDGE_RUN", gaps=[gap()], needs=[need()]),
    )
    assert len(gaps) == 2 and len({g.request_id for g in gaps}) == 2
    assert len(needs) == 2 and len({n.need_id for n in needs}) == 2
    assert {g.reason for g in gaps} == {"x", gap()["reason"]}


@pytest.mark.parametrize("role", ["PROSECUTION_CASE", "DEFENSE_CASE"])
@pytest.mark.parametrize("later", ["REBUTTAL", "JUDGE_RUN"])
def test_a_single_role_entry_keeps_the_id_the_earlier_join_gave_it(role, later):
    # The research loop before the judges joins the role cases alone, so a role's gap
    # may already be dispatched under its own ID; a later clash must not rename it.
    _, before = joined(artifact(role, gaps=[gap(reason="role")]))
    _, after = joined(
        artifact(role, gaps=[gap(reason="role")]), artifact(later, gaps=[gap(reason="later")])
    )
    by_reason = {g.reason: g.request_id for g in after}
    assert by_reason["role"] == before[0].request_id == "judge-mcu_t-gap-1"
    assert by_reason["later"].startswith("judge-mcu_t-gap-1-")


def test_two_clashing_roles_get_the_same_ids_before_and_after_a_rebuttal():
    roles = (
        artifact("PROSECUTION_CASE", gaps=[gap(reason="one")]),
        artifact("DEFENSE_CASE", gaps=[gap(reason="two")]),
    )
    _, before = joined(*roles)
    _, after = joined(*roles, artifact("REBUTTAL", gaps=[gap(reason="three")]))
    assert len(before) == 2
    assert all(g.request_id.startswith("judge-mcu_t-gap-1-") for g in before)
    assert set(before) <= set(after) and len(after) == 3


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("PROSECUTION_CASE", "DEFENSE_CASE"),
        ("PROSECUTION_CASE", "REBUTTAL"),
        ("DEFENSE_CASE", "REBUTTAL"),
    ],
)
def test_two_roles_or_a_role_and_a_rebuttal_clashing_keep_both(first, second):
    a = artifact(first, gaps=[gap(reason="one")])
    b = artifact(second, gaps=[gap(reason="two")])
    _, forward = joined(a, b)
    _, backward = joined(b, a)
    assert set(forward) == set(backward)
    assert len(forward) == 2 and len({g.request_id for g in forward}) == 2


def test_one_judge_repeating_an_id_with_two_contents_is_also_kept_apart():
    a = artifact("JUDGE_RUN", gaps=[gap(reason="one"), gap(reason="two")])
    _, gaps = joined(a)
    assert len({g.request_id for g in gaps}) == 2


def test_a_suffixed_id_that_collides_with_a_proposed_id_ends_the_join():
    first, second = gap(reason="first judge"), gap(reason="second judge")
    _, gaps = joined(artifact("JUDGE_RUN", gaps=[first]), artifact("JUDGE_RUN", gaps=[second]))
    taken = gaps[0].request_id
    third = gap(taken, reason="third")
    with pytest.raises(ValueError, match="Proposed research gap ID conflicts"):
        joined(
            artifact("JUDGE_RUN", gaps=[first]),
            artifact("JUDGE_RUN", gaps=[second]),
            artifact("JUDGE_RUN", gaps=[third]),
        )


def test_equal_judge_and_role_entries_join_as_one():
    _, gaps = joined(
        artifact("PROSECUTION_CASE", gaps=[gap()]), artifact("JUDGE_RUN", gaps=[gap()])
    )
    assert [g.request_id for g in gaps] == ["judge-mcu_t-gap-1"]


def test_a_judge_equal_to_a_role_entry_and_a_different_judge_keep_two_entries():
    _, gaps = joined(
        artifact("PROSECUTION_CASE", gaps=[gap()]),
        artifact("JUDGE_RUN", gaps=[gap()]),
        artifact("JUDGE_RUN", gaps=[gap(reason="second judge")]),
    )
    assert len(gaps) == 2
