"""ADR-087 (option P): the patch selector, the mechanical merge and the patch note."""

import copy

import pytest

from novelty_harness.adjudication import batch_prompts as bp
from novelty_harness.adjudication.batch_models import (
    BatchCitationPatchV1,
    RecoveryCitationItemV1,
    RoleBatchConfigurationV1,
)
from tests.unit.adjudication.test_phase7_adr065_rules import COMPACT

ITEM = RecoveryCitationItemV1(
    item_index=1,
    finding_field="challenges",
    finding_index=0,
    comparison_ids=("cls_a",),
    passage_ids=("pass_b",),
    allowed_passage_ids=(),
)
ANSWER = {
    "items": [
        {"target_id": "t0", "challenges": [], "input_needs": [{"need_id": "n0"}]},
        {
            "target_id": "t1",
            "challenges": [
                {"comparison_ids": ["cls_a"], "passage_ids": ["pass_b"], "effect": "X"},
                {"comparison_ids": ["cls_a"], "passage_ids": [], "effect": "Y"},
            ],
            "input_needs": [{"need_id": "n1"}],
        },
    ]
}


def _config(note: str, version: str = "p7-batch-prosecution-v4"):
    metadata = {**COMPACT["config"]["metadata"], "batch_recovery_note": note}  # type: ignore[index]
    configuration = {**COMPACT, "config": {**COMPACT["config"], "metadata": metadata}}  # type: ignore[dict-item]
    return RoleBatchConfigurationV1.model_construct(
        role="PROSECUTION", prompt_version=version, configuration=configuration
    )


def _patch(*entries):
    return BatchCitationPatchV1.model_validate(
        {
            "patches": [
                {"item_index": i, "finding_index": j, "passage_ids": list(p)} for i, j, p in entries
            ]
        }
    )


def test_only_a_patch_v1_passage_rule_attempt_two_with_items_is_a_patch() -> None:
    patch, named = _config("patch-v1"), _config("named-rule-v1")
    assert bp.is_patch_attempt(patch, 2, bp.PASSAGE_RULE, (ITEM,))
    assert not bp.is_patch_attempt(named, 2, bp.PASSAGE_RULE, (ITEM,))
    assert not bp.is_patch_attempt(patch, 1, bp.PASSAGE_RULE, (ITEM,))
    assert not bp.is_patch_attempt(patch, 2, "Challenge IDs must be unique", (ITEM,))
    assert not bp.is_patch_attempt(patch, 2, bp.PASSAGE_RULE, None)
    assert not bp.is_patch_attempt(patch, 2, bp.PASSAGE_RULE, ())
    old = _config("patch-v1", "p7-batch-prosecution-v3")
    assert not bp.is_patch_attempt(old, 2, bp.PASSAGE_RULE, (ITEM,))
    assert bp.names_rule(patch.configuration) and bp.names_rule(named.configuration)
    assert not bp.names_rule(_config("generic-v1").configuration)
    with pytest.raises(ValueError):
        bp.recovery_note(_config("patch-v2").configuration)


def test_merge_replaces_only_the_named_lists_and_copies() -> None:
    before = copy.deepcopy(ANSWER)
    merged = bp.apply_citation_patch((ITEM,), ANSWER, _patch((1, 0, ())))
    assert ANSWER == before  # the stored answer is never mutated
    expected = copy.deepcopy(ANSWER)
    expected["items"][1]["challenges"][0]["passage_ids"] = []
    assert merged == expected


@pytest.mark.parametrize(
    "entries",
    [
        ((1, 1, ()),),  # another finding
        ((1, 0, ()), (1, 1, ())),  # an extra finding
        ((0, 0, ()),),  # another item
    ],
)
def test_merge_refuses_entries_that_are_not_the_named_findings(entries) -> None:
    with pytest.raises(bp.CitationPatchMismatch):
        bp.apply_citation_patch((ITEM,), ANSWER, _patch(*entries))


def test_merge_refuses_a_stored_answer_without_the_named_finding() -> None:
    missing = ITEM.model_copy(update={"finding_index": 5})
    with pytest.raises(bp.CitationPatchMismatch):
        bp.apply_citation_patch((missing,), ANSWER, _patch((1, 5, ())))
    with pytest.raises(bp.CitationPatchMismatch):
        bp.rejected_findings_block((missing,), ANSWER)


def test_patch_model_refuses_an_empty_patch_or_extra_fields() -> None:
    with pytest.raises(ValueError):
        BatchCitationPatchV1.model_validate({"patches": []})
    with pytest.raises(ValueError):
        BatchCitationPatchV1.model_validate(
            {"patches": [{"item_index": 0, "finding_index": 0, "passage_ids": [], "x": 1}]}
        )
    with pytest.raises(ValueError):
        BatchCitationPatchV1.model_validate({"patches": [], "items": []})


def test_rejected_findings_block_shows_only_the_named_findings() -> None:
    block = bp.rejected_findings_block((ITEM,), ANSWER)
    assert block.label == "rejected_findings"
    assert '"effect":"X"' in block.text and '"effect":"Y"' not in block.text
    assert "n1" not in block.text  # other fields of the item are not shown
