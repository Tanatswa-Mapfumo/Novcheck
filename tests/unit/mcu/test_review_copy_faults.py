"""ADR-075 rank 10: the copy-from-context review re-asks name the items at fault."""

from types import SimpleNamespace

import pytest

from novelty_harness.mcu import reference_critic as rc
from novelty_harness.mcu import reference_reask as rr
from novelty_harness.runtime.semantic.fault_text import describe
from tests.unit.mcu.test_reference_reask import (
    alpha,
    calls,
    instruction,
    live_04,
    reconcile,
    review_sequence,
    with_tests,
)
from tests.unit.mcu.test_reference_understanding import ReferenceLLM

SECRET = "zzsecretzz"


def test_every_named_message_is_a_noted_review_message():
    for message in (
        rc.DIGEST_MESSAGE,
        rc.BINDING_MESSAGE,
        rc.TEST_INVENTORY_MESSAGE,
        rc.TEST_REFERENCE_MESSAGE,
    ):
        assert message in rr.REVIEW_NOTES


def test_digests_tests_and_references_are_named_without_model_text():
    *_, construction, saved = live_04()
    assert rc.review_faults(rc.DIGEST_MESSAGE, saved, construction) == ()
    bad = saved.model_copy(update={"plan_digest": SECRET})
    assert rc.review_faults(rc.DIGEST_MESSAGE, bad, construction) == (
        "plan_digest: not copied exactly from the context",
    )
    tests = saved.structural_tests
    dropped = saved.model_copy(update={"structural_tests": (*tests[1:], tests[2])})
    assert rc.review_faults(rc.TEST_INVENTORY_MESSAGE, dropped, construction) == (
        f"{tests[0].test_name}: missing",
        f"{tests[2].test_name}: listed 2 times",
    )
    foreign = with_tests(
        saved,
        lambda i, t: (
            t.model_copy(update={"mcu_ids": (*t.mcu_ids, "mcu_" + SECRET)}) if i == 1 else t
        ),
    )
    n = len(tests[1].mcu_ids)
    assert rc.review_faults(rc.TEST_REFERENCE_MESSAGE, foreign, construction) == (
        f"structural_tests[1].mcu_ids[{n}]: not an MCU ID of the construction",
    )
    assert tests[1].mcu_ids, "live_04's second test names at least one MCU"
    if True:
        repeated = with_tests(
            saved,
            lambda i, t: (
                t.model_copy(update={"mcu_ids": (*t.mcu_ids, t.mcu_ids[0])}) if i == 1 else t
            ),
        )
        assert rc.review_faults(rc.TEST_REFERENCE_MESSAGE, repeated, construction) == (
            f"structural_tests[1].mcu_ids[{n}]: repeated",
        )
    for message in (rc.TEST_INVENTORY_MESSAGE, rc.TEST_REFERENCE_MESSAGE, rc.BINDING_MESSAGE):
        assert rc.review_faults(message, saved, construction) == ()
    assert rc.review_faults("other", bad, construction) == ()


def test_binding_entries_are_named_by_position():
    *_, _, saved = live_04()
    bindings = SimpleNamespace(
        context_bindings=(SimpleNamespace(binding_id="b1"), SimpleNamespace(binding_id="b2"))
    )

    def judgment(identity):
        return rc.ContextScopeJudgmentV1(
            binding_id=identity,
            disposition="VALID",
            scope="GLOBAL",
            target_ids=(),
            explanation=SECRET,
        )

    reviews = (judgment("b1"), judgment("b1"), judgment("ctx_" + SECRET))
    bad = saved.model_copy(update={"context_binding_reviews": reviews})
    assert rc.review_faults(rc.BINDING_MESSAGE, bad, bindings) == (  # type: ignore[arg-type]
        "context_binding_reviews[1]: repeats context_binding_reviews[0]",
        "context_binding_reviews[2]: its binding_id is not in the construction",
        "context_bindings[1] of the construction: no review entry",
    )
    good = saved.model_copy(update={"context_binding_reviews": (judgment("b1"), judgment("b2"))})
    assert rc.review_faults(rc.BINDING_MESSAGE, good, bindings) == ()  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_the_digest_reask_names_the_field(tmp_path):
    def bad_digest(data):
        data["construction_digest"] = SECRET

    provider = ReferenceLLM(review_change=review_sequence(bad_digest, None))
    await reconcile(provider, alpha(provider, tmp_path))
    first, second = calls(provider, "review_mcu_structure")
    expected = describe(
        ("construction_digest: not copied exactly from the context",), rc.REVIEW_FAULT_RULE
    )
    assert expected in instruction(second)
    assert "Items at fault" not in instruction(first)
    assert SECRET not in instruction(second).split("Native rejection category")[1]


@pytest.mark.asyncio
async def test_a_raising_review_locator_keeps_the_fixed_note(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("locator failed")

    def bad_digest(data):
        data["construction_digest"] = SECRET

    monkeypatch.setattr(rc, "review_faults", boom)
    provider = ReferenceLLM(review_change=review_sequence(bad_digest, None))
    await reconcile(provider, alpha(provider, tmp_path))
    _, second = calls(provider, "review_mcu_structure")
    text = instruction(second)
    assert rr.REVIEW_NOTES[rc.DIGEST_MESSAGE][1] in text and "Items at fault" not in text
