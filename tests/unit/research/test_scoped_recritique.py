"""ADR-055 part B: after a slice revision, re-critique only the MCUs it changed.

Every MCU is critiqued at least once in full-plan context (round 0 is always a full
critique). Any MCU whose slice changed is critiqued again. Prior issues of unchanged
MCUs are carried forward unchanged, deterministic guards run on the whole plan, and the
re-critique sees every other MCU's queries, so cross-MCU problems stay detectable.
"""

import json

import pytest

from novelty_harness.research import critique
from novelty_harness.research.critique import (
    CRITIC_SCOPED,
    CRITIC_SCOPED_VERSION,
    CRITIC_VERSION,
    SearchPlanCritic,
)
from novelty_harness.research.models import SearchPlanIssue, SearchPlanIssueCategory
from novelty_harness.research.revision import (
    SearchPlanReviser,
    review_and_revise,
    scoped_recritique,
)
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import RecordedLLM
from tests.unit.research.test_per_mcu_planning import (
    SliceReviser,
    blocks,
    build_batched,
)


def finding(issue_id, severity="MATERIAL", **scope):
    return {
        "issue_id": issue_id,
        "category": "TERMINOLOGY_GAP",
        "severity": severity,
        "explanation": "Add a missing synonym",
        "required_correction": "Add a synonym query",
        **scope,
    }


class QueuedCritic(RecordedLLM):
    """Each call pops (status, issues); answers with the requested prompt version."""

    def __init__(self, *rounds):
        super().__init__({})
        self.rounds = list(rounds)

    async def generate_structured(self, *, task, schema, context, config):
        status, issues = self.rounds.pop(0)
        self.responses[task] = {
            "prompt_version": config.metadata["prompt_version"],
            "status": status,
            "issues": issues(context) if callable(issues) else issues,
            "checked_categories": [c.value for c in SearchPlanIssueCategory],
        }
        return await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )


class PartialReviser(SliceReviser):
    """Changes only the slices in ``change``; returns the others exactly as supplied."""

    def __init__(self, change):
        super().__init__()
        self.change = set(change)

    async def generate_structured(self, *, task, schema, context, config):
        piece = json.loads(blocks(context)["plan"])
        if piece["mcu_id"] in self.change:
            return await super().generate_structured(
                task=task, schema=schema, context=context, config=config
            )
        self.requests.append((task, schema, tuple(context), config))
        return self.result(
            {
                "prompt_version": "search-reviser-mcu-slice-v1",
                "intents": piece["intents"],
                "omissions": piece["omissions"],
            }
        )


async def loop(plan, critic_provider, reviser_provider, *, per_mcu=True, max_revisions=2):
    fixture = make_fixture()
    return await review_and_revise(
        plan=plan,
        idea=fixture.idea,
        mcus=fixture.graph.mcus,
        critic=SearchPlanCritic(SemanticRunner(critic_provider)),
        reviser=SearchPlanReviser(SemanticRunner(reviser_provider), per_mcu_batches=per_mcu),
        max_revisions=max_revisions,
        combinations=fixture.graph.combinations,
    )


def versions(provider):
    return [r[3].metadata["prompt_version"] for r in provider.requests]


async def test_only_the_changed_mcu_is_recritiqued_with_other_queries_as_context():
    plan, _ = await build_batched()
    critic = QueuedCritic(
        ("REVISE", [finding("i1", mcu_id="mcu_status")]),
        ("PASS", []),
    )
    reviser = SliceReviser()
    final, reviews = await loop(plan, critic, reviser)
    assert versions(critic) == [CRITIC_VERSION, CRITIC_SCOPED_VERSION]
    full, scoped = critic.requests
    assert json.loads(blocks(full[2])["plan"])["mcu_ids"] == ["mcu_control", "mcu_status"]
    data = blocks(scoped[2])
    assert any(b.trusted_instruction and CRITIC_SCOPED in b.text for b in scoped[2])
    assert json.loads(data["critique_scope"]) == {
        "changed_mcu_ids": ["mcu_status"],
        "mcu_count": 2,
    }
    piece = json.loads(data["plan"])
    assert piece["mcu_ids"] == ["mcu_status"]
    assert {q["mcu_id"] for q in piece["intents"]} == {"mcu_status"}
    assert {a["mcu_id"] for a in piece["family_assessments"]} == {"mcu_status"}
    assert [m["mcu_id"] for m in json.loads(data["mcus"])] == ["mcu_status"]
    assert {a["mcu_id"] for a in json.loads(data["applicability"])} == {"mcu_status"}
    others = json.loads(data["plan_context"])
    control = [q for q in final.intents if q.mcu_id == "mcu_control"]
    assert [q["query_id"] for q in others] == [q.query_id for q in control]
    assert set(others[0]) == {"query_id", "mcu_id", "evidence_family", "query_family", "text"}
    assert final.reviewed and reviews[-1].status == "PASS"
    assert reviews[-1].plan_hash == final.content_hash()
    assert reviews[-1].critic_prompt_version == CRITIC_SCOPED_VERSION


async def test_unchanged_mcu_issues_are_carried_and_keep_the_plan_in_revision():
    plan, _ = await build_batched()
    critic = QueuedCritic(
        ("REVISE", [finding("i1", mcu_id="mcu_status"), finding("i2", mcu_id="mcu_control")]),
        ("PASS", []),
    )
    # Both slices are asked; mcu_control comes back unchanged.
    reviser = PartialReviser({"mcu_status"})
    final, reviews = await loop(plan, critic, reviser, max_revisions=1)
    assert versions(critic) == [CRITIC_VERSION, CRITIC_SCOPED_VERSION]
    carried = [i for i in reviews[1].issues if i.issue_id == "carried_i2"]
    assert len(carried) == 1 and carried[0].severity == "MATERIAL"
    assert carried[0].mcu_id == "mcu_control"
    assert not any(i.issue_id in {"i1", "carried_i1"} for i in reviews[1].issues)
    # A model PASS cannot outvote a carried MATERIAL issue; the bounded loop blocks.
    assert reviews[-1].status == "BLOCKED" and not final.reviewed


async def test_cross_mcu_issue_may_cite_unchanged_queries_and_selects_that_slice():
    plan, _ = await build_batched()
    control_query = next(q.query_id for q in plan.intents if q.mcu_id == "mcu_control")
    status_query = next(q.query_id for q in plan.intents if q.mcu_id == "mcu_status")
    critic = QueuedCritic(
        ("REVISE", [finding("i1", mcu_id="mcu_status")]),
        ("REVISE", [finding("x1", query_ids=[control_query, status_query])]),
        ("PASS", []),
    )
    reviser = SliceReviser()
    await loop(plan, critic, reviser)
    revised_round_2 = [json.loads(blocks(r[2])["plan"])["mcu_id"] for r in reviser.requests[1:]]
    assert revised_round_2 == ["mcu_control", "mcu_status"]


async def test_scoped_issue_with_unknown_query_reference_is_rejected():
    plan, _ = await build_batched()
    critic = QueuedCritic(
        ("REVISE", [finding("i1", mcu_id="mcu_status")]),
        ("REVISE", [finding("x1", query_ids=["qry_m9_nope"])]),
    )
    with pytest.raises(ValueError, match="unknown references"):
        await loop(plan, critic, SliceReviser())


@pytest.mark.parametrize(
    ("first", "change"),
    [
        ([finding("i1")], {"mcu_status"}),  # plan-wide prior issue
        ([finding("i1", mcu_id="mcu_status")], set()),  # nothing changed
        ([finding("i1", mcu_id="mcu_status"), finding("i2", mcu_id="mcu_control")], None),
    ],
    ids=["plan_wide_issue", "nothing_changed", "every_mcu_changed"],
)
async def test_full_recritique_when_scoping_is_not_safe(first, change):
    plan, _ = await build_batched()
    critic = QueuedCritic(("REVISE", first), ("PASS", []))
    reviser = SliceReviser() if change is None else PartialReviser(change)
    await loop(plan, critic, reviser)
    assert versions(critic) == [CRITIC_VERSION, CRITIC_VERSION]


async def test_legacy_loop_always_recritiques_the_whole_plan():
    from novelty_harness.research.prompts import REVISER_VERSION
    from tests.fixtures.phase3 import planning_response
    from tests.unit.research.test_strategist import build

    plan, _ = await build()
    critic = QueuedCritic(("REVISE", [finding("i1", mcu_id="mcu_status")]), ("PASS", []))
    reviser = RecordedLLM(
        {"revise_search": {**planning_response(), "prompt_version": REVISER_VERSION}}
    )
    await loop(plan, critic, reviser, per_mcu=False)
    assert versions(critic) == [CRITIC_VERSION, CRITIC_VERSION]


async def test_guards_run_on_the_whole_plan_and_are_not_duplicated_by_carrying(monkeypatch):
    plan, _ = await build_batched()

    def guard(plan, idea, mcus, applicability):
        return [
            SearchPlanIssue(
                issue_id="guard_0",
                category="RELATIONSHIP_GAP",
                severity="WARNING",
                mcu_id="mcu_control",
                explanation="Search contribution-bearing relationships",
            )
        ]

    monkeypatch.setattr(critique, "deterministic_issues", guard)
    critic = QueuedCritic(("REVISE", [finding("i1", mcu_id="mcu_status")]), ("PASS", []))
    _, reviews = await loop(plan, critic, SliceReviser())
    assert [i.issue_id for i in reviews[1].issues] == ["guard_0"]
    assert reviews[1].status == "PASS"


def test_scoping_rule_is_a_pure_function_of_both_plans_and_the_review():
    import asyncio

    plan, _ = asyncio.run(build_batched())
    review = critique.SearchPlanReview(
        review_id="r",
        plan_hash=plan.content_hash(),
        status="REVISE",
        issues=(SearchPlanIssue.model_validate(finding("i1", mcu_id="mcu_status")),),
        critic_prompt_version=CRITIC_VERSION,
    )
    assert scoped_recritique(plan, review, plan) is None  # nothing changed
    status = [q for q in plan.intents if q.mcu_id == "mcu_status"]
    changed = plan.model_copy(
        update={
            "intents": tuple(
                q.model_copy(update={"text": q.text + " x"}) if q == status[0] else q
                for q in plan.intents
            )
        }
    )
    assert scoped_recritique(plan, review, changed) == ("mcu_status",)
