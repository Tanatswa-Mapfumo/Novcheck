"""ADR-148 (research rule review-failed-parts-v1): each structural test lists the parts
it finds, named for what it lists, and "passed" is derived from that list; off, the
review is asked and read exactly as before."""

import pytest
from pydantic import ValidationError

from novelty_harness.mcu.alignment import align_decompositions
from novelty_harness.mcu.review_lists import (
    LIST_FIELDS,
    REFERENCE_REVIEW_LISTS_INSTRUCTION,
    REVIEW_FAILED_PARTS,
    REVIEW_LISTS_VERSION,
    ListedTestV1,
    StructuralReviewListedV1,
    listed_verdict_facts,
)
from novelty_harness.runtime.semantic.reask import FactsUnreadable
from tests.fixtures.reference_batch import reference_inputs
from tests.unit.mcu.test_reference_reask import (
    alpha,
    calls,
    instruction,
    reask,
    review_sequence,
    rows,
)
from tests.unit.mcu.test_reference_understanding import ReferenceLLM


def _entry(name, judged=True, listed=(), **extra):
    return {
        "test_name": name,
        "judged": judged,
        LIST_FIELDS[name]: list(listed),
        "severity": "MATERIAL",
        "explanation": "reason",
        "source_support": ["quote"],
        **extra,
    }


def to_lists(data):
    """The fixture's v3 review answer in the lists shape (passed -> judged + list)."""
    data["prompt_version"] = REVIEW_LISTS_VERSION
    tests = data.pop("structural_tests")
    data["test_lists"] = [
        {
            "test_name": t["test_name"],
            "judged": t["passed"] is not None,
            LIST_FIELDS[t["test_name"]]: t["mcu_ids"] if t["passed"] is not True else [],
            "severity": t["severity"],
            "explanation": t["explanation"],
            "source_support": t["source_support"],
        }
        for t in tests
    ]


def test_each_test_gives_exactly_its_own_list():
    assert set(LIST_FIELDS) == {
        "REMOVAL",
        "INDEPENDENCE",
        "RELATIONSHIP_PRESERVATION",
        "MERGE",
        "PARAPHRASE_STABILITY",
        "SPECIFICITY",
    }
    ListedTestV1.model_validate(_entry("REMOVAL"))
    with pytest.raises(ValidationError, match="exactly its own list"):
        ListedTestV1.model_validate({**_entry("REMOVAL"), "not_comparable_alone_mcu_ids": []})
    bare = _entry("MERGE")
    del bare[LIST_FIELDS["MERGE"]]
    with pytest.raises(ValidationError, match="exactly its own list"):
        ListedTestV1.model_validate(bare)
    with pytest.raises(ValidationError):  # no passed field in this shape
        ListedTestV1.model_validate({**_entry("REMOVAL"), "passed": False})


@pytest.mark.parametrize(
    ("judged", "listed", "passed"),
    [(True, (), True), (True, ("mcu_a",), False), (False, (), None), (False, ("mcu_a",), None)],
)
def test_passed_is_derived_from_the_list(judged, listed, passed):
    result = ListedTestV1.model_validate(_entry("REMOVAL", judged, listed)).as_result()
    assert result.passed is passed
    assert result.mcu_ids == listed
    # a failed test always names its parts: a "no" that lists nothing cannot occur
    assert result.passed is not False or result.mcu_ids


def test_verdict_facts_are_read_from_the_lists():
    data = {
        "test_lists": [
            _entry("REMOVAL", True, ()),
            _entry("MERGE", True, ("mcu_a",)),
            _entry("SPECIFICITY", False, ()),
        ]
    }
    assert listed_verdict_facts(data) == [
        ("REMOVAL", True, "MATERIAL"),
        ("MERGE", False, "MATERIAL"),
        ("SPECIFICITY", None, "MATERIAL"),
    ]
    assert listed_verdict_facts({"structural_tests": []}) is None
    for broken in (
        {**_entry("REMOVAL"), "judged": "yes"},
        {k: v for k, v in _entry("REMOVAL").items() if k != LIST_FIELDS["REMOVAL"]},
        {**_entry("REMOVAL"), "test_name": "OTHER"},
    ):
        with pytest.raises(FactsUnreadable):
            listed_verdict_facts({"test_lists": [broken]})
    with pytest.raises(FactsUnreadable):  # one test judged two ways
        listed_verdict_facts({"test_lists": [_entry("MERGE"), _entry("MERGE", True, ("mcu_a",))]})


def test_the_instruction_names_every_list_and_no_passed_field():
    for field in LIST_FIELDS.values():
        assert field in REFERENCE_REVIEW_LISTS_INSTRUCTION
    assert '"passed"' not in REFERENCE_REVIEW_LISTS_INSTRUCTION
    assert REFERENCE_REVIEW_LISTS_INSTRUCTION.startswith("Independently criticize")


async def _reconcile(provider, runner, **kwargs):
    from novelty_harness.mcu.reference_critic import reconcile_reference_decompositions

    idea, left, right = reference_inputs()
    alignment = await align_decompositions(left, right)
    names: dict[str, object] = {}
    result = await reconcile_reference_decompositions(
        idea,
        left,
        right,
        alignment,
        runner=runner,
        on_artifact=lambda name, value: names.__setitem__(name, value),
        **kwargs,
    )
    return result, names


@pytest.mark.asyncio
async def test_on_the_review_is_asked_for_lists_and_read_through_the_derived_view(tmp_path):
    provider = ReferenceLLM(review_change=to_lists)
    result, names = await _reconcile(provider, alpha(provider, tmp_path), review_lists=True)
    [review] = calls(provider, "review_mcu_structure")
    assert "removable_without_loss_mcu_ids" in instruction(review)
    assert result.prompt_version == REVIEW_LISTS_VERSION
    assert all(t.passed is True and not t.mcu_ids for t in result.structural_tests)
    saved = names["mcu_structural_review_v2.json"]
    assert isinstance(saved, StructuralReviewListedV1)
    assert len(saved.test_lists) == 6
    assert not [u for u in result.unresolved_disagreements if u.startswith("REMOVAL")]


@pytest.mark.asyncio
async def test_on_a_listed_part_fails_the_test_for_that_part_only(tmp_path):
    seen: list[str] = []

    def change(data):
        # the fixture's answer names every construction part on each test
        seen[:] = sorted(data["structural_tests"][0]["mcu_ids"])
        to_lists(data)
        first = data["test_lists"][0]
        assert first["test_name"] == "REMOVAL"
        first["removable_without_loss_mcu_ids"] = [seen[0]]

    provider = ReferenceLLM(review_change=change)
    result, _ = await _reconcile(provider, alpha(provider, tmp_path), review_lists=True)
    removal = next(t for t in result.structural_tests if t.test_name == "REMOVAL")
    assert len(seen) > 1
    assert removal.passed is False and removal.mcu_ids == (seen[0],)
    assert any(u.startswith("REMOVAL") for u in result.unresolved_disagreements)


def unsupported_judged(data):
    to_lists(data)
    for t in data["test_lists"]:
        t["source_support"] = []


def judged_but_changed(data):
    to_lists(data)
    data["test_lists"][0]["judged"] = False  # a derived verdict changes on the re-ask


@pytest.mark.asyncio
async def test_a_reask_may_not_change_a_derived_verdict(tmp_path):
    provider = ReferenceLLM(review_change=review_sequence(unsupported_judged, judged_but_changed))
    with pytest.raises(ValueError) as caught:
        await _reconcile(provider, alpha(provider, tmp_path), review_lists=True)
    assert str(caught.value) == reask().VERDICT_CHANGED
    assert len(calls(provider, "review_mcu_structure")) == 2
    assert [r["will_retry"] for r in rows(tmp_path)] == [True, False]


@pytest.mark.asyncio
async def test_off_the_review_request_is_unchanged(tmp_path):
    plain = ReferenceLLM()
    await _reconcile(plain, alpha(plain, tmp_path / "a"))
    named = ReferenceLLM()
    await _reconcile(named, alpha(named, tmp_path / "b"), review_lists=False)
    [a] = calls(plain, "review_mcu_structure")
    [b] = calls(named, "review_mcu_structure")
    assert a == b
    assert "removable_without_loss_mcu_ids" not in instruction(a)


def test_the_rule_is_a_known_verdict_rule_everywhere():
    from novelty_harness.adjudication.disagreement_scope import VERDICT_RULES, DisagreementScope
    from novelty_harness.intake.pipeline import UnderstandingComponents
    from scripts import live_smoke

    assert REVIEW_FAILED_PARTS in VERDICT_RULES
    assert live_smoke.VERDICT_RULES == VERDICT_RULES
    assert not live_smoke._rules_conflict([REVIEW_FAILED_PARTS])
    DisagreementScope(graph_digest="0" * 64, items=(), rules=(REVIEW_FAILED_PARTS,))
    with pytest.raises(ValueError, match="reference reconciliation profile"):
        UnderstandingComponents(None, review_lists=True)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_a_reask_may_not_move_a_failed_test_onto_other_parts(tmp_path):
    # Review finding 2: the list is pinned with the verdict.
    parts: list[str] = []

    def first(data):
        parts[:] = sorted(data["structural_tests"][0]["mcu_ids"])
        to_lists(data)
        data["test_lists"][0]["removable_without_loss_mcu_ids"] = [parts[0]]
        for t in data["test_lists"]:
            t["source_support"] = []

    def moved(data):
        to_lists(data)
        data["test_lists"][0]["removable_without_loss_mcu_ids"] = [parts[1]]

    provider = ReferenceLLM(review_change=review_sequence(first, moved))
    with pytest.raises(ValueError) as caught:
        await _reconcile(provider, alpha(provider, tmp_path), review_lists=True)
    assert str(caught.value) == reask().VERDICT_CHANGED
    assert len(calls(provider, "review_mcu_structure")) == 2


def test_the_pinned_facts_carry_the_list_and_the_notes_speak_the_lists_shape():
    from novelty_harness.mcu.reference_reask import REVIEW_NOTES
    from novelty_harness.mcu.review_lists import (
        REFERENCE_REVIEW_LISTS_INSTRUCTION,
        REVIEW_LISTS_NOTES,
    )

    assert set(REVIEW_LISTS_NOTES) == set(REVIEW_NOTES)
    assert all(REVIEW_LISTS_NOTES[m][0] == REVIEW_NOTES[m][0] for m in REVIEW_NOTES)
    assert not any("passed" in note or "mcu_ids" in note for _, note in REVIEW_LISTS_NOTES.values())
    assert "Unknown is null" not in REFERENCE_REVIEW_LISTS_INSTRUCTION


def test_the_pipeline_needs_the_structural_scope_for_the_listed_review():
    from novelty_harness.intake.pipeline import UnderstandingComponents

    with pytest.raises(ValueError, match="structural scope"):
        UnderstandingComponents(
            None,  # type: ignore[arg-type]
            reconciliation_profile="mcu-reference-plan-v1",
            review_lists=True,
        )


@pytest.mark.asyncio
async def test_a_reask_may_correct_an_id_that_is_no_part(tmp_path):
    # Confirmation finding: REVIEW_TEST_REFERENCE asks to correct an id; that passes.
    parts: list[str] = []

    def bad(data):
        parts[:] = sorted(data["structural_tests"][0]["mcu_ids"])
        to_lists(data)
        data["test_lists"][0]["removable_without_loss_mcu_ids"] = [parts[0], "mcu_zz_no_part"]

    def corrected(data):
        to_lists(data)
        data["test_lists"][0]["removable_without_loss_mcu_ids"] = [parts[0]]

    provider = ReferenceLLM(review_change=review_sequence(bad, corrected))
    result, _ = await _reconcile(provider, alpha(provider, tmp_path), review_lists=True)
    removal = next(t for t in result.structural_tests if t.test_name == "REMOVAL")
    assert removal.passed is False and removal.mcu_ids == (parts[0],)
    assert len(calls(provider, "review_mcu_structure")) == 2


@pytest.mark.asyncio
async def test_a_lone_wrong_id_may_be_replaced_but_not_dropped(tmp_path):
    parts: list[str] = []

    def bad(data):
        parts[:] = sorted(data["structural_tests"][0]["mcu_ids"])
        to_lists(data)
        data["test_lists"][0]["removable_without_loss_mcu_ids"] = ["mcu_zz_no_part"]

    def replaced(data):
        to_lists(data)
        data["test_lists"][0]["removable_without_loss_mcu_ids"] = [parts[1]]

    def emptied(data):
        to_lists(data)
        data["test_lists"][0]["removable_without_loss_mcu_ids"] = []

    provider = ReferenceLLM(review_change=review_sequence(bad, replaced))
    result, _ = await _reconcile(provider, alpha(provider, tmp_path / "a"), review_lists=True)
    removal = next(t for t in result.structural_tests if t.test_name == "REMOVAL")
    assert removal.passed is False and removal.mcu_ids == (parts[1],)
    provider = ReferenceLLM(review_change=review_sequence(bad, emptied))
    with pytest.raises(ValueError) as caught:  # failed to passed is a verdict change
        await _reconcile(provider, alpha(provider, tmp_path / "b"), review_lists=True)
    assert str(caught.value) == reask().VERDICT_CHANGED
