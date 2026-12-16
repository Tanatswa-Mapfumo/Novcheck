"""ADR-073: the structural-support re-ask names the tests at fault and a fixed reason.

Run 12 (16 Dec 2026) lost the review step because one excerpt skipped a sentence of
the input; the fixed note named no test and the model repeated its answer byte for
byte. These tests use the public reference fixtures only.
"""

import json
import re

import pytest

from novelty_harness.mcu import reference_critic as rc
from novelty_harness.mcu import reference_reask as rr
from tests.unit.mcu.test_reference_reask import (
    QueuedRunner,
    alpha,
    calls,
    instruction,
    live_04,
    reconcile,
    review_sequence,
    rows,
    with_tests,
)
from tests.unit.mcu.test_reference_understanding import ReferenceLLM

SUPPORT = rc.SUPPORT_MESSAGE
TEXT = "Sensor controls relay. Timer controls lamp. Sensor enables Timer. Only indoors."
SPLICE = "Sensor enables Timer. The relay controller uses less energy than a fixed timer."
SHORT_SPLICE = "Timer controls lamp. Only indoors."


def test_support_message_is_the_noted_validator_message():
    assert SUPPORT in rr.REVIEW_NOTES
    assert rr.REVIEW_NOTES[SUPPORT][0] == "REVIEW_STRUCTURAL_SUPPORT"


@pytest.mark.parametrize(
    ("excerpt", "reason"),
    [
        ("Timer controls lamp.", None),
        (TEXT, None),
        ("Sensor controls relay ... Only indoors.", "ELLIPSIS"),
        ("Sensor controls relay…", "ELLIPSIS"),
        (SHORT_SPLICE, "JOINED"),
        ("Sensor controls relay. Sensor enables Timer.", "JOINED"),
        ("timer controls lamp.", "CASE"),
        ("Timer  controls lamp.", "SPACING"),
        ("Timer controls the lamp.", "NOT_COPIED"),
        ("A sensor switches the relay.", "NOT_COPIED"),
    ],
)
def test_excerpt_fault_reasons(excerpt, reason):
    assert rc._excerpt_fault(excerpt, TEXT) == reason


@pytest.mark.parametrize(
    ("excerpt", "original", "reason"),
    [
        # Review finding 1: an unbroken span that differs only by a line break.
        (
            "Sensor controls relay. Timer controls lamp.",
            "Sensor controls relay.\nTimer controls lamp.",
            "SPACING",
        ),
        # Review finding 2: an ellipsis copied from the input is not the fault.
        ("Only indoors... Really.", "Only indoors...  Really.", "SPACING"),
        # Review finding 3: a dropped space between sentences.
        ("Sensor controls relay.Timer controls lamp.", TEXT, "SPACING"),
        ("SENSOR CONTROLS RELAY.  Timer controls lamp.", TEXT, "CASE"),
        ("Sensor controls relay.\nOnly indoors.", TEXT, "JOINED"),
    ],
)
def test_spacing_and_case_win_over_joined_and_ellipsis(excerpt, original, reason):
    assert rc._excerpt_fault(excerpt, original) == reason


def test_a_test_is_named_when_any_of_its_excerpts_fails():
    idea, *_, saved = live_04()
    original = idea.original_input
    review = with_tests(
        saved,
        lambda i, t: t.model_copy(
            update={"source_support": (original, SHORT_SPLICE) if i == 1 else (original,)}
        ),
    )
    assert rc.structural_support_faults(review, original) == (
        (review.structural_tests[1].test_name, "JOINED"),
    )


@pytest.mark.asyncio
async def test_a_failing_detail_leaves_the_fixed_note_and_the_retry():
    idea, left, right, construction, saved = live_04()
    original = idea.original_input
    first = with_tests(saved, lambda i, t: t.model_copy(update={"source_support": (original,)}))
    first = with_tests(first, spliced(2, SPLICE))
    repaired = with_tests(first, spliced(2, original))

    def broken(_review, _message):
        raise RuntimeError("detail failed")

    runner = QueuedRunner(first, repaired)
    review, _ = await rr.run_with_reask(
        runner,
        rc._REVIEW_SPEC,
        "review",
        (),
        check=lambda p: rc._validate_review(idea, left, right, construction, p),
        notes=rr.REVIEW_NOTES,
        judge="validator",
        guard=rc.preserve_structural_verdicts,
        detail=broken,
    )
    assert review is repaired
    assert rr.REVIEW_NOTES[SUPPORT][1] in runner.requests[1][0]
    assert "Tests at fault" not in runner.requests[1][0]


def test_every_reason_has_a_fixed_phrase_without_quotes_or_braces():
    assert set(rc.SUPPORT_REASONS) == {
        "NO_EXCERPT",
        "ELLIPSIS",
        "JOINED",
        "CASE",
        "SPACING",
        "NOT_COPIED",
    }
    for phrase in (*rc.SUPPORT_REASONS.values(), rc.SUPPORT_RULE):
        assert not re.search(r"[\"'{}]", phrase)


def spliced(index, excerpt):
    def change(i, t):
        return t.model_copy(update={"source_support": (excerpt,)}) if i == index else t

    return change


def test_saved_live_04_faults_name_each_definite_test_in_order():
    idea, *_, saved = live_04()
    original = idea.original_input
    review = with_tests(
        saved,
        lambda i, t: t.model_copy(
            update={
                "source_support": {
                    0: (),
                    2: (original[:22], SPLICE),
                    4: ("sensor controls relay.",),
                }.get(i, (original,))
            }
        ),
    )
    names = [t.test_name for t in review.structural_tests]
    assert rc.structural_support_faults(review, original) == (
        (names[0], "NO_EXCERPT"),
        (names[2], "JOINED"),
        (names[4], "CASE"),
    )


def test_null_verdicts_are_never_named():
    idea, *_, saved = live_04()
    review = with_tests(
        saved,
        lambda i, t: t.model_copy(update={"passed": None, "source_support": ()}),
    )
    assert rc.structural_support_faults(review, idea.original_input) == ()
    assert rc.structural_support_detail(idea.original_input)(review, SUPPORT) == ""


def test_detail_is_empty_for_any_other_message():
    idea, *_, saved = live_04()
    review = with_tests(saved, spliced(2, SPLICE))
    detail = rc.structural_support_detail(idea.original_input)
    assert detail(review, SUPPORT)
    for message in (m for m in rr.REVIEW_NOTES if m != SUPPORT):
        assert detail(review, message) == ""


def test_detail_holds_only_enum_names_and_fixed_phrases():
    idea, *_, saved = live_04()
    original = idea.original_input
    review = with_tests(
        saved, lambda i, t: t.model_copy(update={"source_support": (SPLICE + " X" * i,)})
    )
    text = rc.structural_support_detail(original)(review, SUPPORT)
    allowed = (
        {t.test_name for t in review.structural_tests}
        | set(rc.SUPPORT_REASONS.values())
        | {rc.SUPPORT_RULE.strip()}
    )
    rest = text.removeprefix(" Tests at fault: ").removesuffix(rc.SUPPORT_RULE)
    for item in rest.removesuffix(".").split("; "):
        name, reason = item.split(": ", 1)
        assert name in allowed and reason in allowed
    for i in range(len(original) - 11):  # no input text (and so no excerpt) leaks
        assert original[i : i + 12] not in text
    assert "X" not in text and "relay controller" not in text


@pytest.mark.asyncio
async def test_saved_live_04_spliced_excerpt_reask_names_the_test_and_keeps_verdicts():
    idea, left, right, construction, saved = live_04()
    original = idea.original_input
    first = with_tests(saved, lambda i, t: t.model_copy(update={"source_support": (original,)}))
    first = with_tests(first, spliced(2, SPLICE))
    name = first.structural_tests[2].test_name
    with pytest.raises(ValueError, match=SUPPORT):
        rc._validate_review(idea, left, right, construction, first)
    repaired = with_tests(first, spliced(2, original))
    runner = QueuedRunner(first, repaired)
    review, _ = await rr.run_with_reask(
        runner,
        rc._REVIEW_SPEC,
        "review",
        (),
        check=lambda p: rc._validate_review(idea, left, right, construction, p),
        notes=rr.REVIEW_NOTES,
        judge="validator",
        guard=rc.preserve_structural_verdicts,
        guard_categories=frozenset(c for c, _ in rr.REVIEW_NOTES.values()),
        detail=rc.structural_support_detail(original),
    )
    assert review is repaired and len(runner.requests) == 2
    retry_text = runner.requests[1][0]
    assert f"Tests at fault: {name}: {rc.SUPPORT_REASONS['JOINED']}." in retry_text
    assert rc.SUPPORT_RULE in retry_text
    assert retry_text.count(name) == 1 and "relay controller" not in retry_text
    # The guard still makes a verdict change after this re-ask terminal.
    flipped = with_tests(
        repaired,
        lambda i, t: t.model_copy(update={"passed": None}) if i == 2 else t,
    )
    with pytest.raises(ValueError, match=rr.VERDICT_CHANGED):
        await rr.run_with_reask(
            QueuedRunner(first, flipped),
            rc._REVIEW_SPEC,
            "review",
            (),
            check=lambda p: rc._validate_review(idea, left, right, construction, p),
            notes=rr.REVIEW_NOTES,
            judge="validator",
            guard=rc.preserve_structural_verdicts,
            guard_categories=frozenset(c for c, _ in rr.REVIEW_NOTES.values()),
            detail=rc.structural_support_detail(original),
        )


def splice_relationship(data):
    for test in data["structural_tests"]:
        test["source_support"] = [TEXT]
        if test["test_name"] == "RELATIONSHIP_PRESERVATION":
            test["source_support"] = [SHORT_SPLICE]


def whole_input(data):
    for test in data["structural_tests"]:
        test["source_support"] = [TEXT]


@pytest.mark.asyncio
async def test_reconcile_names_the_spliced_test_and_accepts_the_span_repair(tmp_path):
    provider = ReferenceLLM(review_change=review_sequence(splice_relationship, whole_input))
    result = await reconcile(provider, alpha(provider, tmp_path))
    first, second = calls(provider, "review_mcu_structure")
    assert "Tests at fault" not in instruction(first)
    text = instruction(second)
    assert (
        "Tests at fault: RELATIONSHIP_PRESERVATION: "
        + rc.SUPPORT_REASONS["JOINED"]
        + "."
        + rc.SUPPORT_RULE
    ) in text
    assert SHORT_SPLICE not in text.split("Native rejection category")[1]
    [row] = rows(tmp_path)
    assert row["native_category"] == "REVIEW_STRUCTURAL_SUPPORT" and row["will_retry"]
    assert "Tests at fault" not in json.dumps(row)
    assert result.review_digest


@pytest.mark.asyncio
async def test_other_review_reasks_carry_no_detail(tmp_path):
    def bad_digest(data):
        data["construction_digest"] = "not-the-digest"

    provider = ReferenceLLM(review_change=review_sequence(bad_digest, None))
    await reconcile(provider, alpha(provider, tmp_path))
    _, second = calls(provider, "review_mcu_structure")
    assert "Tests at fault" not in instruction(second)
