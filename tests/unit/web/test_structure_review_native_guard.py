"""ADR-056 amendment: on the reference profile (``step_guards=True``) the native schema
loop of AlphaSemanticRunner keeps the structural verdicts of a schema-rejected first
``review_mcu_structure`` answer. Legacy runners are byte-identical."""

import json
from copy import deepcopy

import pytest

from novelty_harness.mcu import reference_critic
from novelty_harness.mcu.reference_reask import (
    REVIEW_NOTES,
    VERDICT_CHANGED,
    run_with_reask,
)
from novelty_harness.runtime.semantic.reask import STEP_VERDICT_CATEGORY, StepVerdictChanged
from novelty_harness.runtime.semantic.structured import SemanticOutputValidationError
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.unit.mcu.test_reference_reask import SUPPORT, live_04
from tests.unit.web.test_semantic_recovery import SequentialProvider

CONTEXT = ()
INSTRUCTION = "review"


def saved() -> dict:
    return live_04()[4].model_dump(mode="json")  # REMOVAL is FAIL (passed False, MATERIAL)


def schema_broken(data: dict) -> dict:
    return {**deepcopy(data), "untrusted_extra": "not in the schema"}


def flipped(data: dict) -> dict:
    data = deepcopy(data)
    data["structural_tests"][0].update(passed=True, severity="INFO")
    return data


def rows(tmp_path):
    path = tmp_path / "recovery-attempts.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


async def review(provider, tmp_path, *, step_guards=True):
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=step_guards)
    return await runner.run(reference_critic._REVIEW_SPEC, INSTRUCTION, CONTEXT)


async def test_fail_flipped_to_pass_after_a_schema_rejection_is_refused(tmp_path):
    provider = SequentialProvider([schema_broken(saved()), flipped(saved())])
    with pytest.raises(StepVerdictChanged):
        await review(provider, tmp_path)
    assert len(provider.requests) == 2
    assert [(r["native_category"], r["will_retry"]) for r in rows(tmp_path)] == [
        ("NATIVE_SCHEMA_REJECTED", True),
        (STEP_VERDICT_CATEGORY, False),
    ]
    assert rows(tmp_path)[-1]["error_type"] == "StepVerdictChanged"


@pytest.mark.parametrize(
    "change",
    [
        lambda t: t[0].update(passed=None),  # FAIL to unknown
        lambda t: t[1].update(severity="WARNING"),  # severity changed
        lambda t: t.pop(),  # a verdict dropped
        lambda t: t.append(deepcopy(t[0]) | {"passed": True}),  # a second, conflicting verdict
    ],
)
async def test_any_changed_or_dropped_verdict_is_refused(tmp_path, change):
    retry = saved()
    change(retry["structural_tests"])
    provider = SequentialProvider([schema_broken(saved()), schema_broken(saved()), retry])
    with pytest.raises(StepVerdictChanged):
        await review(provider, tmp_path)
    assert [r["native_category"] for r in rows(tmp_path)] == [
        "NATIVE_SCHEMA_REJECTED",
        "NATIVE_SCHEMA_REJECTED",
        STEP_VERDICT_CATEGORY,
    ]


async def test_a_retry_that_keeps_the_verdicts_is_accepted(tmp_path):
    retry = saved()
    retry["structural_tests"][0]["explanation"] = "Reworded, same verdict"
    provider = SequentialProvider([schema_broken(saved()), retry])
    result = await review(provider, tmp_path)
    assert result.structural_tests[0].explanation == "Reworded, same verdict"
    assert [r["native_category"] for r in rows(tmp_path)] == ["NATIVE_SCHEMA_REJECTED"]


async def test_a_rejected_answer_that_flips_a_pinned_verdict_stops_the_step(tmp_path):
    # Review F1: a later schema-rejected answer is checked too, and the step stops there.
    provider = SequentialProvider(
        [schema_broken(saved()), schema_broken(flipped(saved())), saved()]
    )
    with pytest.raises(StepVerdictChanged):
        await review(provider, tmp_path)
    assert len(provider.requests) == 2
    assert [(r["native_category"], r["will_retry"]) for r in rows(tmp_path)] == [
        ("NATIVE_SCHEMA_REJECTED", True),
        ("NATIVE_SCHEMA_REJECTED", False),
        (STEP_VERDICT_CATEGORY, False),
    ]


def only(data: dict, keep: slice) -> dict:
    data = deepcopy(data)
    data["structural_tests"] = data["structural_tests"][keep]
    return data


@pytest.mark.parametrize(
    "first",
    [
        schema_broken(only(saved(), slice(0, 0))),  # [] pins nothing
        schema_broken(only(saved(), slice(1, 2))),  # only INDEPENDENCE
        {k: v for k, v in schema_broken(saved()).items() if k != "structural_tests"},
    ],
)
async def test_verdicts_of_every_readable_rejected_answer_are_merged(tmp_path, first):
    # Review F1: [] / a partial set / no list, then all six (FAIL on REMOVAL), then PASS.
    provider = SequentialProvider([first, schema_broken(saved()), flipped(saved())])
    with pytest.raises(StepVerdictChanged):
        await review(provider, tmp_path)
    assert len(provider.requests) == 3
    assert rows(tmp_path)[-1]["native_category"] == STEP_VERDICT_CATEGORY


async def test_merged_partial_answers_that_agree_are_accepted(tmp_path):
    provider = SequentialProvider(
        [
            schema_broken(only(saved(), slice(0, 1))),
            schema_broken(only(saved(), slice(1, 6))),
            saved(),
        ]
    )
    result = await review(provider, tmp_path)
    assert result.structural_tests[0].passed is False


async def test_a_partial_answer_contradicting_an_earlier_one_stops_the_step(tmp_path):
    provider = SequentialProvider(
        [
            schema_broken(only(saved(), slice(0, 2))),
            schema_broken(only(flipped(saved()), slice(0, 1))),
            saved(),
        ]
    )
    with pytest.raises(StepVerdictChanged):
        await review(provider, tmp_path)
    assert len(provider.requests) == 2


async def test_an_unreadable_later_rejected_answer_is_terminal(tmp_path):
    later = schema_broken(saved())
    later["structural_tests"][0]["passed"] = "false"
    provider = SequentialProvider([schema_broken(saved()), later, saved()])
    with pytest.raises(SemanticOutputValidationError):
        await review(provider, tmp_path)
    assert len(provider.requests) == 2
    assert [r["will_retry"] for r in rows(tmp_path)] == [True, False]


@pytest.mark.parametrize(
    "unreadable",
    [
        lambda t: t[0].update(passed="false"),
        lambda t: t[0].pop("passed"),
        lambda t: t[0].update(severity="HIGH"),
        lambda t: t[0].update(test_name="removal"),
        lambda t: t.append(deepcopy(t[0]) | {"passed": True}),  # one test judged two ways
        lambda t: t.append("not an object"),
    ],
)
async def test_unreadable_first_facts_are_terminal_after_attempt_one(tmp_path, unreadable):
    first = saved()
    unreadable(first["structural_tests"])
    provider = SequentialProvider([schema_broken(first), saved()])
    with pytest.raises(SemanticOutputValidationError):
        await review(provider, tmp_path)
    assert len(provider.requests) == 1
    assert [(r["native_category"], r["will_retry"]) for r in rows(tmp_path)] == [
        ("NATIVE_SCHEMA_REJECTED", False)
    ]


@pytest.mark.parametrize("shape", [{"structural_tests": "x"}, {"other": 1}])
async def test_a_wrong_shape_first_answer_continues_and_a_later_answer_is_guarded(tmp_path, shape):
    accepted = await review(SequentialProvider([shape, flipped(saved())]), tmp_path / "a")
    assert accepted.structural_tests[0].passed is True
    # Stricter than ADR-056's single read: the first answer that has verdicts is kept.
    provider = SequentialProvider([shape, schema_broken(saved()), flipped(saved())])
    with pytest.raises(StepVerdictChanged):
        await review(provider, tmp_path / "b")


async def test_legacy_runner_is_unguarded_and_requests_are_byte_identical(tmp_path):
    answers = [schema_broken(saved()), flipped(saved())]
    legacy = SequentialProvider(deepcopy(answers))
    result = await review(legacy, tmp_path / "legacy", step_guards=False)
    assert result.structural_tests[0].passed is True
    kept = [schema_broken(saved()), saved()]
    reference = SequentialProvider(deepcopy(kept))
    await review(reference, tmp_path / "reference")
    old = SequentialProvider(deepcopy(kept))
    await review(old, tmp_path / "old", step_guards=False)
    assert len(reference.requests) == len(old.requests) == 2
    for new, before in zip(reference.requests, old.requests, strict=True):
        assert new["context"] == before["context"] and new["config"] == before["config"]
    assert rows(tmp_path / "reference") == rows(tmp_path / "old")


async def test_other_tasks_are_not_guarded(tmp_path):
    # Only review_mcu_structure is read: the same answers under another task name pass.
    from novelty_harness.runtime.semantic.structured import SemanticTaskSpec

    spec = SemanticTaskSpec(
        "other_task",
        reference_critic._REVIEW_SPEC.prompt_version,
        reference_critic.StructuralReviewV2,
    )
    runner = AlphaSemanticRunner(
        SequentialProvider([schema_broken(saved()), flipped(saved())]),
        recovery_dir=tmp_path,
        step_guards=True,
    )
    assert (await runner.run(spec, INSTRUCTION, CONTEXT)).structural_tests[0].passed is True


# --- the chain with ADR-053's own re-ask (each re-ask is a fresh native loop) ---


async def chain(tmp_path, *answers):
    idea, left, right, construction, _ = live_04()
    runner = AlphaSemanticRunner(
        SequentialProvider(list(answers)), recovery_dir=tmp_path, step_guards=True
    )
    return await run_with_reask(
        runner,
        reference_critic._REVIEW_SPEC,
        INSTRUCTION,
        CONTEXT,
        check=lambda p: reference_critic._validate_review(idea, left, right, construction, p),
        notes=REVIEW_NOTES,
        judge="validator",
        guard=reference_critic.preserve_structural_verdicts,
        guard_categories=frozenset({REVIEW_NOTES[SUPPORT][0]}),
    )


def quoted(data: dict) -> dict:
    data = deepcopy(data)
    text = live_04()[0].original_input
    for i, test in enumerate(data["structural_tests"]):
        test["source_support"] = [text[: 20 + i]]
    return data


async def test_chain_accepts_kept_verdicts_and_refuses_a_flip_after_the_step_reask(tmp_path):
    # Native: schema-rejected, then the saved (unsupported) answer is accepted; ADR-053
    # re-asks for quotes. A quoted answer keeping the verdicts is accepted.
    review_, _ = await chain(tmp_path / "ok", schema_broken(saved()), saved(), quoted(saved()))
    assert review_.structural_tests[0].passed is False
    # The ADR-053 retry flips REMOVAL to PASS: refused (native first facts == accepted).
    with pytest.raises(ValueError, match=VERDICT_CHANGED):
        await chain(tmp_path / "flip", schema_broken(saved()), saved(), quoted(flipped(saved())))
