"""ADR-060: one retry of a cut-off critic, planner or reviser answer."""

import json
from typing import Literal

import pytest

from novelty_harness.domain.base import ContractModel
from novelty_harness.research.critique import CRITIC_V4, CRITIC_V4_VERSION, SearchPlanCritic
from novelty_harness.research.plan_reask import PlanRecovery, reask_unit
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import (
    SemanticOutputValidationError,
    SemanticRunner,
    SemanticTaskSpec,
)
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.step_reask import Cut, TruncatingLLM, blocks, instruction
from tests.unit.research.test_critic_set_aside import v2_plan
from tests.unit.research.test_critic_v4_bounds import issue, response, warnings


def cut(data, at):
    """The first ``at`` characters of the compact JSON of ``data`` (a cut-off answer)."""
    return json.dumps(data, separators=(",", ":"))[:at]


def cut_after(data, marker):
    text = json.dumps(data, separators=(",", ":"))
    return text[: text.index(marker) + len(marker)]


async def critique(*queued, reask_on=True, version="search-critic-v4"):
    plan = await v2_plan()
    fixture = make_fixture()
    provider = TruncatingLLM({"criticize_search": response()}, {"criticize_search": list(queued)})
    log = reask.StepReask() if reask_on else None
    critic = SearchPlanCritic(SemanticRunner(provider), reask=log, critic_version=version)
    review = await critic.review(
        idea=fixture.idea, mcus=fixture.graph.mcus, applicability=plan.family_assessments, plan=plan
    )
    return review, provider, log


FULL = response(issues=[issue("m1"), issue("m2"), *warnings(2)])
# Cut inside the second issue: status and the first MATERIAL issue are readable.
PARTIAL = cut_after(FULL, '"issue_id":"m2"')


async def test_cut_off_critic_answer_is_retried_once_and_journaled():
    review, provider, log = await critique(Cut(PARTIAL), FULL)
    assert len(provider.requests) == 2 and review.status == "REVISE"
    text = instruction(provider.requests[1])
    assert text.startswith(CRITIC_V4) and reask.UNREADABLE_NOTE in text
    assert reask.STEP_REJECTED_LABEL not in blocks(provider.requests[1])
    assert provider.requests[1][3].metadata["prompt_version"] == CRITIC_V4_VERSION
    assert [(r.task, r.category, r.message, r.will_retry) for r in log.records] == [
        ("criticize_search", reask.UNREADABLE_CATEGORY, reask.UNREADABLE_MESSAGE, True)
    ]


async def test_a_material_issue_complete_in_the_prefix_is_pinned():
    dropped = response(issues=[issue("m2"), *warnings(2)])
    # m1 and m2 are the same finding key; dropping one of two is a drop.
    with pytest.raises(reask.StepVerdictChanged):
        await critique(Cut(PARTIAL), response(issues=warnings(2)))
    review, _, _ = await critique(Cut(PARTIAL), dropped)  # one kept: m1's key matched
    assert review.status == "REVISE"
    # Moved into the unlisted MATERIAL count: allowed.
    review, _, _ = await critique(Cut(PARTIAL), response(issues=warnings(2), material=1))
    assert review.status == "REVISE" and review.unlisted_material_count == 1


@pytest.mark.parametrize(
    "first",
    [
        "",  # nothing at all
        '{"prompt_version":"search-critic-v4","status":"PA',  # status cut
        "[",  # not an object
    ],
)
async def test_nothing_readable_refuses_pass(first):
    log = reask.StepReask()
    plan = await v2_plan()
    fixture = make_fixture()
    provider = TruncatingLLM(
        {"criticize_search": response(status="PASS")}, {"criticize_search": [Cut(first)]}
    )
    critic = SearchPlanCritic(
        SemanticRunner(provider), reask=log, critic_version="search-critic-v4"
    )
    with pytest.raises(reask.StepVerdictChanged):
        await critic.review(
            idea=fixture.idea,
            mcus=fixture.graph.mcus,
            applicability=plan.family_assessments,
            plan=plan,
        )
    assert [r.category for r in log.records] == [
        reask.UNREADABLE_CATEGORY,
        reask.STEP_VERDICT_CATEGORY,
    ]
    review, _, _ = await critique(Cut(first), response(issues=[issue()]))
    assert review.status == "REVISE"


async def test_a_revise_prefix_refuses_a_retry_that_the_code_turns_into_pass():
    # Model REVISE with only WARNING issues: the status rule makes it PASS.
    with pytest.raises(reask.StepVerdictChanged):
        await critique(Cut(PARTIAL), response(status="REVISE", issues=warnings(1)))


async def test_a_revise_prefix_refuses_a_retry_passing_through_the_set_aside():
    unsearchable = issue(mcu_id="mcu_control", evidence_family="PATENT")
    first = response(issues=[unsearchable, *warnings(3)])
    with pytest.raises(reask.StepVerdictChanged):
        await critique(Cut(cut_after(first, '"issue_id":"w1"')), first)


async def test_a_pass_prefix_with_unread_counts_still_refuses_pass():
    first = response(status="PASS", issues=warnings(3))
    with pytest.raises(reask.StepVerdictChanged):
        await critique(Cut(cut_after(first, '"issue_id":"w1"')), first)


async def test_a_pass_prefix_with_counts_read_allows_pass():
    first = response(status="PASS", issues=warnings(3))
    text = cut_after(first, '"checked_categories":["QUESTION_TRANSLATION"')
    review, provider, _ = await critique(Cut(text), first)
    assert review.status == "PASS" and len(provider.requests) == 2


async def test_a_second_cut_off_answer_ends_the_run():
    with pytest.raises(SemanticOutputValidationError, match="semantic provider call failed"):
        await critique(Cut(PARTIAL), Cut(PARTIAL))


async def test_a_cut_off_answer_after_a_noted_rejection_is_terminal():
    with pytest.raises(SemanticOutputValidationError, match="semantic provider call failed"):
        await critique(response(issues=[issue()], checked=[]), Cut(PARTIAL))


async def test_without_the_step_reask_a_cut_off_answer_stays_terminal():
    with pytest.raises(SemanticOutputValidationError):
        await critique(Cut(PARTIAL), FULL, reask_on=False)


async def test_v3_critic_has_no_prefix_reader_and_refuses_pass():
    v3 = response(status="PASS") | {"prompt_version": "search-critic-v3"}
    for key in ("unlisted_material_count", "unlisted_warning_count"):
        del v3[key]
    with pytest.raises(reask.StepVerdictChanged):
        await critique(Cut(PARTIAL), v3, version="search-critic-v3")


# Non-verdict steps: a plain retry through the ADR-055 unit re-ask.


class Unit(ContractModel):
    prompt_version: Literal["unit-v1"]
    queries: tuple[str, ...]


@pytest.mark.parametrize("task", ["plan_research", "revise_search"])
async def test_planner_and_reviser_units_get_a_plain_retry(task):
    good = {"prompt_version": "unit-v1", "queries": ["a", "b"]}
    provider = TruncatingLLM({task: good}, {task: [Cut('{"prompt_version":"unit-v1","quer')]})
    recoveries: list[PlanRecovery] = []
    _, checked = await reask_unit(
        SemanticRunner(provider),
        SemanticTaskSpec(task, "unit-v1", Unit),
        "Plan.",
        [],
        check=lambda unit: unit.queries,
        mcu_id="mcu_control",
        recoveries=recoveries,
    )
    assert checked == ("a", "b") and len(provider.requests) == 2
    assert reask.UNREADABLE_NOTE in instruction(provider.requests[1])
    assert [(r.task, r.category, r.attempt, r.will_retry) for r in recoveries] == [
        (task, reask.UNREADABLE_CATEGORY, 1, True)
    ]
