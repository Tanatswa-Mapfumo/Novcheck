"""ADR-060: the prefix reader and the one retry of an unreadable answer."""

import json
from typing import Literal

import pytest

from novelty_harness.domain.base import ContractModel
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.reask import read_json_prefix
from novelty_harness.runtime.semantic.structured import (
    SemanticOutputValidationError,
    SemanticRunner,
    SemanticTaskSpec,
)
from tests.fixtures.step_reask import Cut, QueuedLLM, TruncatingLLM, instruction


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"status":"REV', {}),
        ('{"status":"REVISE"', {}),
        ('{"status":"REVISE",', {"status": "REVISE"}),
        ('{"status":true }', {"status": True}),
        ('  {"status": "REVISE", "issues": [', {"status": "REVISE", "issues": []}),
        ('{"status":"REVISE","issues":[{"a":1},{"b":', {"status": "REVISE", "issues": [{"a": 1}]}),
        # An element counts only once the separator after it is present.
        ('{"issues":[{"a":1},{"b":2}', {"issues": [{"a": 1}]}),
        ('{"issues":[{"a":1},{"b":2}]', {"issues": [{"a": 1}, {"b": 2}]}),
        ('{"n":12', {}),  # a number may still continue
        ('{"n":12,', {"n": 12}),
        ('{"s":"x","t', {"s": "x"}),
        ('{"s":"x","t":', {"s": "x"}),
        ('{"s":"x"}', {"s": "x"}),
        ('{"issues":[{"a":1,"a":2},{"b":2},', {"issues": []}),  # unreadable element stops
    ],
)
def test_prefix_reader_keeps_only_complete_members(text, expected):
    assert read_json_prefix(text) == expected


@pytest.mark.parametrize("text", ["", "[", '"x"', 'x{"a":1}', '{"a":1,"a":2'])
def test_prefix_reader_refuses_a_non_object_or_repeated_key(text):
    assert read_json_prefix(text) is None


class Answer(ContractModel):
    prompt_version: Literal["unit-v1"]
    verdict: Literal["GOOD", "BAD"]


SPEC = SemanticTaskSpec("unit_step", "unit-v1", Answer)
GOOD = {"prompt_version": "unit-v1", "verdict": "GOOD"}
BAD = {"prompt_version": "unit-v1", "verdict": "BAD"}


def verdict_guard() -> reask.StepGuard[str]:
    def facts(data):
        return data.get("verdict") if isinstance(data, dict) else None

    def keep(first, retry):
        if first != retry:
            raise reask.StepVerdictChanged()

    return reask.StepGuard(facts, keep, prefix=lambda data, cut: facts(data))


async def step(*queued, truncation=None, guard=None, log=None):
    provider = TruncatingLLM({"unit_step": GOOD}, {"unit_step": list(queued)})
    log = log if log is not None else reask.StepReask()
    result = await reask.run_step_reask(
        log,
        SemanticRunner(provider),
        SPEC,
        "Decide.",
        [],
        check=lambda proposal: proposal.verdict,
        notes={},
        judge="unit check",
        scope="unit",
        guard=guard,
        truncation=truncation,
    )
    return result, provider, log


async def test_the_provider_failure_carries_the_kept_answer():
    provider = TruncatingLLM({"unit_step": GOOD}, {"unit_step": [Cut('{"verdict":')]})
    with pytest.raises(SemanticOutputValidationError) as raised:
        await SemanticRunner(provider).run(SPEC, "Decide.", [])
    assert raised.value.audit.validation_state == "PROVIDER_FAILURE"
    assert raised.value.unreadable is not None
    assert raised.value.unreadable.text == '{"verdict":'
    assert not hasattr(QueuedLLM({"unit_step": GOOD}), "unreadable_answer")


async def test_a_step_without_truncation_stays_terminal():
    with pytest.raises(SemanticOutputValidationError, match="semantic provider call failed"):
        await step(Cut('{"verdict":"GO'))


async def test_plain_retry_is_one_journaled_retry_with_a_fixed_note():
    (proposal, checked), provider, log = await step(
        Cut('{"verdict":"GO'), truncation=reask.PLAIN_RETRY
    )
    assert checked == "GOOD" and len(provider.requests) == 2
    text = instruction(provider.requests[1])
    assert text.startswith("Decide.") and reask.UNREADABLE_NOTE in text
    assert '{"verdict"' not in json.dumps([b.text for b in provider.requests[1][2]])
    assert [(r.category, r.message, r.attempt, r.will_retry) for r in log.records] == [
        (reask.UNREADABLE_CATEGORY, reask.UNREADABLE_MESSAGE, 1, True)
    ]


async def test_a_second_unreadable_answer_ends_the_step():
    with pytest.raises(SemanticOutputValidationError, match="semantic provider call failed"):
        await step(Cut("{"), Cut("{"), truncation=reask.PLAIN_RETRY)


async def test_other_unreadable_answers_are_not_retried():
    with pytest.raises(SemanticOutputValidationError):
        await step(Cut('{"verdict":"GOOD"}', kind="OTHER"), truncation=reask.PLAIN_RETRY)


async def test_an_unparsable_answer_is_retried():
    (_, checked), provider, _ = await step(
        Cut('{"verdict":"GOOD"} trailing', kind="UNPARSABLE"), truncation=reask.PLAIN_RETRY
    )
    assert checked == "GOOD" and len(provider.requests) == 2


FAVOURABLE = reask.TruncationRetry(favourable=lambda verdict: verdict == "GOOD")


async def test_nothing_readable_refuses_the_favourable_outcome():
    log = reask.StepReask()
    with pytest.raises(reask.StepVerdictChanged):
        await step(Cut('{"verd'), truncation=FAVOURABLE, log=log)
    assert [(r.category, r.will_retry) for r in log.records] == [
        (reask.UNREADABLE_CATEGORY, True),
        (reask.STEP_VERDICT_CATEGORY, False),
    ]
    (_, checked), _, _ = await step(Cut('{"verd'), BAD, truncation=FAVOURABLE)
    assert checked == "BAD"


async def test_a_readable_prefix_verdict_is_pinned_by_the_guard():
    cut = Cut('{"prompt_version":"unit-v1","verdict":"BAD","extra":[')
    with pytest.raises(reask.StepVerdictChanged):
        await step(cut, GOOD, truncation=FAVOURABLE, guard=verdict_guard())
    (_, checked), _, _ = await step(cut, BAD, truncation=FAVOURABLE, guard=verdict_guard())
    assert checked == "BAD"


async def test_a_prefix_showing_the_favourable_verdict_allows_it():
    allowing = reask.TruncationRetry(
        favourable=lambda verdict: verdict == "GOOD",
        prefix_favourable=lambda facts: facts == "GOOD",
    )
    cut = Cut('{"prompt_version":"unit-v1","verdict":"GOOD","extra":[')
    (_, checked), _, _ = await step(cut, GOOD, truncation=allowing, guard=verdict_guard())
    assert checked == "GOOD"


@pytest.mark.parametrize(
    ("text", "cut"),
    [
        ('{"status":"PASS","issues":[{"a":1},{"b', "issues"),
        ('{"status":"PASS","issues":', "issues"),
        ('{"status":"PASS","issues"', "issues"),
        ('{"status":"PA', "status"),
        ('{"status":"PASS","iss', None),
        ('{"status":"PASS",', None),
    ],
)
def test_prefix_reader_names_the_cut_member(text, cut):
    assert reask.read_json_prefix_cut(text)[1] == cut
