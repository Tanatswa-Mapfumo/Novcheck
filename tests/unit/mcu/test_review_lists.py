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
        ("REMOVAL", True, "MATERIAL listing []"),
        ("MERGE", False, 'MATERIAL listing ["mcu_a"]'),
        ("SPECIFICITY", None, "MATERIAL listing []"),
    ]
    # the Mac's read A8: with the construction's parts known, only parts are pinned,
    # and a lone id that is no part gets its own mark
    known = frozenset({"mcu_b"})
    assert [f[2] for f in listed_verdict_facts(data, known)] == [
        "MATERIAL listing []",
        "MATERIAL listing one id that is no part",
        "MATERIAL listing []",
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


# ---- the Mac's read A8 ---------------------------------------------------------------


def _guarded(provider, path):
    from novelty_harness.web.semantic import AlphaSemanticRunner

    return AlphaSemanticRunner(provider, recovery_dir=path, step_guards=True)


def _schema_fault(listed_of):
    """A lists answer with REMOVAL listing ``listed_of(parts)`` and a field the schema
    refuses (a readable schema fault)."""

    def change(data):
        parts = sorted(data["structural_tests"][0]["mcu_ids"])
        to_lists(data)
        data["test_lists"][0]["removable_without_loss_mcu_ids"] = listed_of(parts)
        data["not_a_field"] = True

    return change


def _answer(listed_of):
    def change(data):
        parts = sorted(data["structural_tests"][0]["mcu_ids"])
        to_lists(data)
        data["test_lists"][0]["removable_without_loss_mcu_ids"] = listed_of(parts)

    return change


@pytest.mark.asyncio
async def test_a_schema_reask_may_not_move_a_failed_test_onto_other_parts(tmp_path):
    # A8-F1 (the Mac's probe): a schema fault, then REMOVAL's part moved from A to B.
    provider = ReferenceLLM(
        review_change=review_sequence(_schema_fault(lambda p: [p[0]]), _answer(lambda p: [p[1]]))
    )
    with pytest.raises(ValueError):
        await _reconcile(provider, _guarded(provider, tmp_path), review_lists=True)
    assert len(calls(provider, "review_mcu_structure")) == 2
    # the same part kept is accepted
    provider = ReferenceLLM(
        review_change=review_sequence(_schema_fault(lambda p: [p[0]]), _answer(lambda p: [p[0]]))
    )
    result, _ = await _reconcile(provider, _guarded(provider, tmp_path / "kept"), review_lists=True)
    removal = next(t for t in result.structural_tests if t.test_name == "REMOVAL")
    assert removal.passed is False and len(removal.mcu_ids) == 1


@pytest.mark.asyncio
async def test_a_lone_wrong_id_is_replaced_by_one_part_only(tmp_path):
    # A8-F2: exactly one listed id may be replaced by exactly one part.
    one = _answer(lambda p: ["mcu_zz_no_part"])
    provider = ReferenceLLM(review_change=review_sequence(one, _answer(lambda p: p[:2])))
    with pytest.raises(ValueError) as caught:
        await _reconcile(provider, alpha(provider, tmp_path / "a"), review_lists=True)
    assert str(caught.value) == reask().VERDICT_CHANGED
    two = _answer(lambda p: ["mcu_zz_no_part", "mcu_zy_no_part"])
    provider = ReferenceLLM(review_change=review_sequence(two, _answer(lambda p: p[:2])))
    with pytest.raises(ValueError) as caught:  # the Mac's probe
        await _reconcile(provider, alpha(provider, tmp_path / "b"), review_lists=True)
    assert str(caught.value) == reask().VERDICT_CHANGED
    # across a schema re-ask too, one for one is accepted and two for two is not
    provider = ReferenceLLM(
        review_change=review_sequence(
            _schema_fault(lambda p: ["mcu_zz_no_part"]), _answer(lambda p: [p[1]])
        )
    )
    result, _ = await _reconcile(provider, _guarded(provider, tmp_path / "c"), review_lists=True)
    removal = next(t for t in result.structural_tests if t.test_name == "REMOVAL")
    assert removal.passed is False and len(removal.mcu_ids) == 1
    provider = ReferenceLLM(
        review_change=review_sequence(
            _schema_fault(lambda p: ["mcu_zz_no_part", "mcu_zy_no_part"]),
            _answer(lambda p: p[:2]),
        )
    )
    with pytest.raises(ValueError):
        await _reconcile(provider, _guarded(provider, tmp_path / "d"), review_lists=True)


def test_the_lone_mark_matches_exactly_one_part_and_a_replacing_part_is_pinned():
    from novelty_harness.mcu.review_lists import (
        LONE_WRONG_ID,
        listed_verdicts_kept,
        merge_listed_verdicts,
    )

    lone = ("REMOVAL", False, "MATERIAL" + LONE_WRONG_ID)
    one_a = ("REMOVAL", False, 'MATERIAL listing ["mcu_a"]')
    one_b = ("REMOVAL", False, 'MATERIAL listing ["mcu_b"]')
    two = ("REMOVAL", False, 'MATERIAL listing ["mcu_a", "mcu_b"]')
    warned = ("REMOVAL", False, 'WARNING listing ["mcu_a"]')
    assert listed_verdicts_kept([lone], [one_a])
    assert not listed_verdicts_kept([lone], [two])
    assert not listed_verdicts_kept([lone], [warned])
    assert not listed_verdicts_kept([lone], [("REMOVAL", False, "MATERIAL listing []")])
    pinned: dict = {}
    assert merge_listed_verdicts(pinned, [lone]) and merge_listed_verdicts(pinned, [one_a])
    assert not merge_listed_verdicts(pinned, [one_b])  # the replacing part is pinned
    # never the reverse (review of the A8 fix): a listed part may not become a wrong id
    assert not listed_verdicts_kept([one_a], [lone])
    assert not merge_listed_verdicts(pinned, [lone]) and pinned["REMOVAL"] == one_a[1:]


@pytest.mark.asyncio
async def test_an_answer_whose_lists_cannot_be_read_is_recorded_as_unpinned(tmp_path):
    def shapeless(data):
        to_lists(data)
        data["test_lists"] = "not a list"

    provider = ReferenceLLM(review_change=review_sequence(shapeless, to_lists))
    await _reconcile(provider, _guarded(provider, tmp_path), review_lists=True)
    [first] = rows(tmp_path)
    assert first["review_lists_unpinned"] is True
    # off, the row is as before
    plain = ReferenceLLM(review_change=review_sequence(lambda d: d.update(structural_tests=1)))
    await _reconcile(plain, _guarded(plain, tmp_path / "off"))
    assert all("review_lists_unpinned" not in r for r in rows(tmp_path / "off"))


@pytest.mark.asyncio
async def test_a_listed_part_may_not_be_swapped_for_a_wrong_id(tmp_path):
    # Review of the A8 fix (high): the one-for-one exception works forwards only.
    provider = ReferenceLLM(
        review_change=review_sequence(
            unsupported_one(),
            _answer(lambda p: ["mcu_zz_no_part"]),
        )
    )
    with pytest.raises(ValueError) as caught:
        await _reconcile(provider, alpha(provider, tmp_path / "a"), review_lists=True)
    assert str(caught.value) == reask().VERDICT_CHANGED
    provider = ReferenceLLM(
        review_change=review_sequence(
            _schema_fault(lambda p: [p[0]]), _answer(lambda p: ["mcu_zz_no_part"])
        )
    )
    with pytest.raises(ValueError):
        await _reconcile(provider, _guarded(provider, tmp_path / "b"), review_lists=True)


def unsupported_one():
    """REMOVAL lists one part and every support is removed (a validator re-ask)."""

    def change(data):
        parts = sorted(data["structural_tests"][0]["mcu_ids"])
        to_lists(data)
        data["test_lists"][0]["removable_without_loss_mcu_ids"] = [parts[0]]
        for t in data["test_lists"]:
            t["source_support"] = []

    return change
