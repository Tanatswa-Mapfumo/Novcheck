"""ADR-080: a named-rule-v1 attempt 2 of the stated-rules batch methods names each
finding the role passage rule refused, by position and app-generated IDs only."""

from typing import Any

import pytest

from novelty_harness.adjudication import batch_prompts as bp
from novelty_harness.adjudication.batch_models import (
    RecoveryCitationItemV1,
    RoleBatchConfigurationV1,
)
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from tests.unit.adjudication.test_compact_display_fidelity import RUN11_TARGET_IDS, run11_packet
from tests.unit.adjudication.test_phase7_adr065_rules import COMPACT

T_0279 = "mcu_ref_0279bc48f0f83840d4526e2a6b8b5cd3"
T_1053 = "mcu_ref_105304564eab37d08da1e83fa412bbbb"


@pytest.fixture(scope="module")
def packet() -> AdjudicationCasePacket:
    return run11_packet()


def _config(role: str = "PROSECUTION", version: str = "p7-batch-prosecution-v4"):
    return RoleBatchConfigurationV1.model_construct(
        role=role, prompt_version=version, configuration=COMPACT, target_ids=RUN11_TARGET_IDS
    )


def _ids(packet: AdjudicationCasePacket) -> tuple[str, str, str, str]:
    by = bp.comparison_passages(packet)
    ((c0279, allowed0279),) = by[T_0279].items()
    ((c1053, allowed1053),) = by[T_1053].items()
    return c0279, next(iter(allowed0279)), c1053, next(iter(allowed1053))


def _response(field: str, findings: list[dict[str, Any]], target: str = T_0279) -> dict[str, Any]:
    return {"items": [{"target_id": T_1053, field: []}, {"target_id": target, field: findings}]}


def test_names_a_held_but_refused_passage_and_an_unknown_position(packet) -> None:
    c0279, own, _, other = _ids(packet)
    response = _response(
        "challenges",
        [
            {"comparison_ids": [c0279], "passage_ids": [own]},  # allowed: not named
            {"comparison_ids": [c0279], "passage_ids": [own, other, "MODEL TEXT pass_x"]},
        ],
    )
    (item,) = bp.rejected_citation_items(_config(), packet, response)
    assert (item.item_index, item.finding_field, item.finding_index) == (1, "challenges", 1)
    assert item.passage_ids == (other,) and item.unknown_positions == (2,)
    assert item.allowed_passage_ids == (own,) and item.comparison_ids == (c0279,)
    text = bp.batch_instruction(_config(), packet, 2, bp.PASSAGE_RULE, (item,))
    note = text[len(bp.batch_instruction(_config(), packet, 2, bp.PASSAGE_RULE)) :]
    assert note == (
        "\nRejected findings (fix exactly these lists):\n"
        f"- items[1].challenges[1].passage_ids names {other} and has entries at positions 2 "
        f"that are not packet passage IDs; it cites comparison {c0279}, which allows only "
        f"these passage IDs: {own}.\n"
        "Change only each passage_ids list named above: remove every passage ID it does not "
        "allow, or use only allowed passage IDs; an empty list is valid. Return every other "
        "field of every item exactly as before: every input_need, every research_gap, and "
        "each finding's effect and comparison_ids."
    )
    assert "MODEL TEXT" not in text


def test_an_empty_allowed_set_is_named_as_none(packet) -> None:
    c0279, own, _, other = _ids(packet)
    item = RecoveryCitationItemV1(
        item_index=0,
        finding_field="points",
        finding_index=0,
        comparison_ids=(c0279,),
        passage_ids=(other,),
        allowed_passage_ids=(own,),
    )
    text = bp.citation_items_note("DEFENSE", (item,))
    assert "which allows only these passage IDs: " + own in text
    assert "disposition and comparison_ids" in text
    empty = item.model_copy(update={"allowed_passage_ids": ()})
    assert "which allows only these passage IDs: none." in bp.citation_items_note(
        "DEFENSE", (empty,)
    )


def test_findings_an_earlier_rule_owns_are_not_named(packet) -> None:
    c0279, _, c1053, other = _ids(packet)
    for finding, target in (
        ({"comparison_ids": [c1053], "passage_ids": [other]}, T_0279),  # other target's
        ({"comparison_ids": ["cls_model"], "passage_ids": [other]}, T_0279),
        ({"comparison_ids": [], "passage_ids": [other]}, T_0279),
        ({"comparison_ids": [c0279], "passage_ids": [other]}, "mcu_not_selected"),
    ):
        assert (
            bp.rejected_citation_items(
                _config(), packet, _response("challenges", [finding], target)
            )
            == ()
        )
    assert bp.rejected_citation_items(_config(), packet, "not an object") == ()


def test_defense_reads_points(packet) -> None:
    c0279, _, _, other = _ids(packet)
    response = _response("points", [{"comparison_ids": [c0279], "passage_ids": [other]}])
    (item,) = bp.rejected_citation_items(
        _config("DEFENSE", "p7-batch-defense-v4"), packet, response
    )
    assert item.finding_field == "points"
    assert bp.rejected_citation_items(_config(), packet, response) == ()


def test_items_are_checked_against_the_packet(packet) -> None:
    c0279, own, _, other = _ids(packet)
    good = RecoveryCitationItemV1(
        item_index=1,
        finding_field="challenges",
        finding_index=0,
        comparison_ids=(c0279,),
        passage_ids=(other,),
        allowed_passage_ids=(own,),
    )
    bp.check_citation_items(_config(), packet, bp.PASSAGE_RULE, (good,))
    for config, rule, items in (
        (_config(version="p7-batch-prosecution-v3"), bp.PASSAGE_RULE, (good,)),
        (_config(), "Role source ID is absent from its packet comparison", (good,)),
        (_config(), bp.PASSAGE_RULE, ()),
        (_config(), bp.PASSAGE_RULE, (good.model_copy(update={"allowed_passage_ids": ()}),)),
        (_config(), bp.PASSAGE_RULE, (good.model_copy(update={"passage_ids": ("pass_forged",)}),)),
        (
            _config(),
            bp.PASSAGE_RULE,
            (good.model_copy(update={"comparison_ids": ("cls_forged",)}),),
        ),
        (_config(), bp.PASSAGE_RULE, (good.model_copy(update={"finding_field": "points"}),)),
        (_config(), bp.PASSAGE_RULE, (good, good)),
    ):
        with pytest.raises(ValueError):
            bp.check_citation_items(config, packet, rule, items)
        with pytest.raises(ValueError):
            bp.batch_instruction(config, packet, 2, rule, items)


def test_item_model_refuses_empty_unsorted_or_overlapping_lists() -> None:
    base: dict[str, Any] = {
        "item_index": 0,
        "finding_field": "challenges",
        "finding_index": 0,
        "comparison_ids": ("cls_a",),
        "passage_ids": ("pass_b",),
    }
    RecoveryCitationItemV1(**base)
    for change in (
        {"passage_ids": ()},
        {"comparison_ids": ()},
        {"passage_ids": ("pass_c", "pass_b")},
        {"allowed_passage_ids": ("pass_b",)},
        {"unknown_positions": (2, 1)},
    ):
        with pytest.raises(ValueError):
            RecoveryCitationItemV1(**(base | change))


def test_without_items_attempt_two_keeps_its_bytes(packet) -> None:
    text = bp.batch_instruction(_config(), packet, 2, bp.PASSAGE_RULE)
    assert text.endswith(bp.NAMED_RULE_KEEP) and "Rejected findings" not in text
    assert bp.role_batch_request(_config(), packet, 2, bp.PASSAGE_RULE) == bp.role_batch_request(
        _config(), packet, 2, bp.PASSAGE_RULE, None
    )


def test_forged_cross_target_or_out_of_range_items_are_refused(packet) -> None:
    """Review R1/R2: an item's comparisons come from one target; its index is bounded."""
    c0279, own, c1053, other = _ids(packet)
    mixed = RecoveryCitationItemV1(
        item_index=0,
        finding_field="challenges",
        finding_index=0,
        comparison_ids=tuple(sorted((c0279, c1053))),
        unknown_positions=(0,),
        allowed_passage_ids=tuple(sorted((own, other))),
    )
    far = RecoveryCitationItemV1(
        item_index=len(RUN11_TARGET_IDS),
        finding_field="challenges",
        finding_index=0,
        comparison_ids=(c0279,),
        passage_ids=(other,),
        allowed_passage_ids=(own,),
    )
    for item in (mixed, far):
        with pytest.raises(ValueError):
            bp.check_citation_items(_config(), packet, bp.PASSAGE_RULE, (item,))


def test_a_finding_with_duplicate_comparisons_is_left_to_the_uniqueness_rule(packet) -> None:
    c0279, _, _, other = _ids(packet)
    response = _response("challenges", [{"comparison_ids": [c0279, c0279], "passage_ids": [other]}])
    assert bp.rejected_citation_items(_config(), packet, response) == ()


def test_plural_comparisons_read_allow() -> None:
    item = RecoveryCitationItemV1(
        item_index=0,
        finding_field="challenges",
        finding_index=2,
        comparison_ids=("cls_a", "cls_b"),
        passage_ids=("pass_c",),
        allowed_passage_ids=(),
    )
    text = bp.citation_items_note("PROSECUTION", (item,))
    assert "it cites comparisons cls_a, cls_b, which allow only these passage IDs: none." in text


def test_named_findings_are_exactly_those_the_validator_refuses_by_this_rule(packet) -> None:
    """Finding by finding, against roles._validate_citations on mixed answers."""
    from novelty_harness.adjudication.roles import (
        _validate_citations,  # pyright: ignore[reportPrivateUsage]
    )

    c0279, own, c1053, other = _ids(packet)
    findings = [
        {"comparison_ids": [c0279], "passage_ids": [own]},
        {"comparison_ids": [c0279], "passage_ids": [other]},
        {"comparison_ids": [c0279], "passage_ids": [own, own]},
        {"comparison_ids": [c0279, c0279], "passage_ids": [other]},
        {"comparison_ids": [c1053], "passage_ids": [other]},
        {"comparison_ids": [], "passage_ids": [other]},
        {"comparison_ids": [c0279], "passage_ids": []},
        {"comparison_ids": [c0279], "passage_ids": ["pass_not_in_packet"]},
    ]
    named = {
        i.finding_index
        for i in bp.rejected_citation_items(_config(), packet, _response("challenges", findings))
    }
    refused = set()
    for j, f in enumerate(findings):
        try:
            _validate_citations(
                packet,
                T_0279,
                comparison_ids=tuple(f["comparison_ids"]),
                passage_ids=tuple(f["passage_ids"]),
            )
        except ValueError as error:
            if str(error) == bp.PASSAGE_RULE:
                refused.add(j)
    assert named == refused == {1, 7}
