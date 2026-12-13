"""ADR-057 part A: a slice revision that leaves an open MATERIAL issue untouched.

After a per-MCU revision call, an MCU that has an open MATERIAL issue in the review
being answered (model, guard_ or carried_) and whose revised slice is identical to
the slice under review (the comparison scoped_recritique uses) is re-asked once,
inside the same ADR-055 two-call budget, with a fixed note naming the unresolved
issue categories. If it is still unchanged, it is kept (the critic carries the
issue). If the re-ask's answer is rejected (plan check or schema), the valid first
slice is kept instead, as ADR-055 would have accepted it; the rejected answer is never
used. The legacy whole-plan path is untouched.
"""

import json

import pytest

from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.research import plan_reask
from novelty_harness.research.critique import SearchPlanCritic
from novelty_harness.research.models import SearchPlanIssue
from novelty_harness.research.prompts import REVISER, REVISER_SLICE, REVISER_VERSION
from novelty_harness.research.revision import (
    SearchPlanReviser,
    changed_mcus,
    review_and_revise,
)
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import RecordedLLM
from tests.fixtures.phase3 import planning_response
from tests.unit.research.test_per_mcu_planning import (
    SliceReviser,
    applicability,
    blocks,
    build_batched,
    review_for,
)
from tests.unit.research.test_plan_reask import drop_relation, instruction
from tests.unit.research.test_scoped_recritique import QueuedCritic, finding

UNADDRESSED = "RESEARCH_MATERIAL_UNADDRESSED"
KEPT = "RESEARCH_MATERIAL_UNADDRESSED_KEPT"
SECRET = "UNTRUSTED-ISSUE-TEXT-7f3a"


def issue(issue_id, severity="MATERIAL", category="TERMINOLOGY_GAP", **scope):
    return SearchPlanIssue(
        issue_id=issue_id,
        category=category,
        severity=severity,
        explanation=SECRET + " explanation",
        required_correction=SECRET + " correction",
        **scope,
    )


class ScriptedReviser(SliceReviser):
    """Per call, pops 'same' (return the slice as supplied), 'change' or a defect."""

    def __init__(self, *script):
        super().__init__()
        self.script = list(script)

    async def generate_structured(self, *, task, schema, context, config):
        step = self.script.pop(0) if self.script else "change"
        if step == "change":
            return await super().generate_structured(
                task=task, schema=schema, context=context, config=config
            )
        piece = json.loads(blocks(context)["plan"])
        data = {
            "prompt_version": "search-reviser-mcu-slice-v1",
            "intents": piece["intents"],
            "omissions": piece["omissions"],
        }
        if callable(step):
            step(data)
        self.requests.append((task, schema, tuple(context), config))
        return self.result(data)


def scope_of(request):
    return json.loads(blocks(request[2])["planning_scope"])["mcu_id"]


async def revise(plan, review, provider, runner=None):
    fixture = make_fixture()
    reviser = SearchPlanReviser(runner or SemanticRunner(provider), per_mcu_batches=True)
    revised = await reviser.revise(
        idea=fixture.idea, plan=plan, review=review, mcus=fixture.graph.mcus
    )
    return revised, reviser


def log(reviser):
    return [(r.task, r.mcu_id, r.attempt, r.category, r.will_retry) for r in reviser.recoveries]


def reasons(reviser):
    return [getattr(r, "reason", None) for r in reviser.recoveries]


async def test_unchanged_slice_with_open_material_issue_is_reasked_once():
    plan, _ = await build_batched()
    review = review_for(
        plan,
        [
            issue("i1", mcu_id="mcu_status", category="CONCEPT_COVERAGE"),
            issue("i2", mcu_id="mcu_status", category="QUESTION_TRANSLATION"),
            issue("w1", severity="WARNING", category="HISTORICAL_GAP", mcu_id="mcu_status"),
        ],
    )
    provider = ScriptedReviser("same", "change")
    revised, reviser = await revise(plan, review, provider)
    assert [scope_of(r) for r in provider.requests] == ["mcu_status", "mcu_status"]
    first, retry = provider.requests
    assert instruction(first) == REVISER_SLICE  # the first call is unchanged
    text = instruction(retry)
    assert text.startswith(REVISER_SLICE)
    assert plan_reask.POLICY in text and UNADDRESSED in text
    # Categories are named by fixed text; the issue's own text is never trusted.
    for category in ("CONCEPT_COVERAGE", "QUESTION_TRANSLATION"):
        assert plan_reask.UNADDRESSED_CATEGORY_NOTES[category] in text
    assert plan_reask.UNADDRESSED_CATEGORY_NOTES["HISTORICAL_GAP"] not in text
    assert SECRET not in text and "i1" not in text
    assert plan_reask.UNADDRESSED_MESSAGE not in text
    retry_blocks = blocks(retry[2])
    assert plan_reask.REJECTED_LABEL in retry_blocks
    assert SECRET in retry_blocks["review"]  # untrusted context only
    assert log(reviser) == [("revise_search", "mcu_status", 1, UNADDRESSED, True)]
    assert changed_mcus(plan, revised) == ("mcu_status",)


async def test_still_unchanged_after_the_reask_is_kept_without_failure():
    plan, _ = await build_batched()
    review = review_for(plan, [issue("i1", mcu_id="mcu_status")])
    provider = ScriptedReviser("same", "same")
    revised, reviser = await revise(plan, review, provider)
    assert len(provider.requests) == 2  # +1 call, never more
    assert changed_mcus(plan, revised) == ()
    assert log(reviser) == [
        ("revise_search", "mcu_status", 1, UNADDRESSED, True),
        ("revise_search", "mcu_status", 2, KEPT, False),
    ]
    assert reasons(reviser) == [None, "unchanged_after_reask"]


@pytest.mark.parametrize(
    "issues",
    [
        [issue("w1", severity="WARNING", mcu_id="mcu_status")],
        [issue("n1", severity="INFO", mcu_id="mcu_status")],
        [issue("p1")],  # plan-wide: another slice may resolve it
    ],
    ids=["warning_only", "info_only", "plan_wide_material"],
)
async def test_no_reask_without_an_open_material_issue_scoped_to_the_mcu(issues):
    plan, _ = await build_batched()
    provider = ScriptedReviser("same", "same", "same")
    _, reviser = await revise(plan, review_for(plan, issues), provider)
    assert len(provider.requests) == len({scope_of(r) for r in provider.requests})
    assert reviser.recoveries == []


async def test_changed_slice_is_not_reasked():
    plan, _ = await build_batched()
    provider = ScriptedReviser("change")
    _, reviser = await revise(plan, review_for(plan, [issue("i1", mcu_id="mcu_status")]), provider)
    assert len(provider.requests) == 1 and reviser.recoveries == []


@pytest.mark.parametrize("issue_id", ["guard_0", "carried_crit_002"])
async def test_guard_and_carried_material_issues_count(issue_id):
    plan, _ = await build_batched()
    provider = ScriptedReviser("same", "change")
    _, reviser = await revise(
        plan, review_for(plan, [issue(issue_id, mcu_id="mcu_status")]), provider
    )
    assert len(provider.requests) == 2
    assert [r.category for r in reviser.recoveries] == [UNADDRESSED]


async def test_issue_scoped_by_query_ids_only_counts():
    plan, _ = await build_batched()
    query = next(q.query_id for q in plan.intents if q.mcu_id == "mcu_status")
    provider = ScriptedReviser("same", "change")
    _, reviser = await revise(plan, review_for(plan, [issue("i1", query_ids=(query,))]), provider)
    assert [scope_of(r) for r in provider.requests] == ["mcu_status", "mcu_status"]
    assert [r.mcu_id for r in reviser.recoveries] == ["mcu_status"]


async def test_only_the_stuck_mcu_is_reasked_when_several_are_revised():
    plan, _ = await build_batched()
    review = review_for(
        plan,
        [issue("c1", mcu_id="mcu_control"), issue("s1", mcu_id="mcu_status")],
    )
    provider = ScriptedReviser("change", "same", "change")
    _, reviser = await revise(plan, review, provider)
    assert [scope_of(r) for r in provider.requests] == ["mcu_control", "mcu_status", "mcu_status"]
    assert [r.mcu_id for r in reviser.recoveries] == ["mcu_status"]


async def test_plan_check_reask_and_must_act_share_the_two_call_budget():
    plan, _ = await build_batched()
    # Attempt 1 breaks the plan check (ADR-055 re-ask); attempt 2 is unchanged: kept.
    provider = ScriptedReviser(drop_relation, "same", "change")
    revised, reviser = await revise(
        plan, review_for(plan, [issue("i1", mcu_id="mcu_status")]), provider
    )
    assert len(provider.requests) == 2
    assert changed_mcus(plan, revised) == ()
    assert [(r.attempt, r.category, r.will_retry) for r in reviser.recoveries] == [
        (1, "RESEARCH_RELATIONSHIP_TERMS", True),
        (2, KEPT, False),
    ]
    # The must-act note was never sent: the KEPT row says so.
    assert reasons(reviser) == [None, "note_not_sent"]


def break_schema(data):
    data["intents"] = "not a list"


@pytest.mark.parametrize(
    ("defect", "rejection"),
    [(drop_relation, "RESEARCH_RELATIONSHIP_TERMS"), (break_schema, "STEP_SCHEMA_REJECTED")],
    ids=["plan_check", "schema"],
)
async def test_rejected_must_act_reask_keeps_the_valid_first_slice(defect, rejection):
    plan, _ = await build_batched()
    provider = ScriptedReviser("same", defect)
    revised, reviser = await revise(
        plan, review_for(plan, [issue("i1", mcu_id="mcu_status")]), provider
    )
    assert len(provider.requests) == 2  # still budgeted: +1 call, never more
    # The attempt-1 slice (valid, unchanged) is kept; the rejected answer is never used.
    assert changed_mcus(plan, revised) == ()
    assert revised.intents == plan.intents and revised.omissions == plan.omissions
    assert [(r.attempt, r.category, r.will_retry) for r in reviser.recoveries] == [
        (1, UNADDRESSED, True),
        (2, rejection, False),
        (2, KEPT, False),
    ]
    assert reasons(reviser) == [None, None, "reask_rejected"]


async def test_foreign_mcu_on_the_must_act_reask_keeps_the_first_slice():
    def foreign(data):
        data["intents"][0]["mcu_id"] = "mcu_control"

    plan, _ = await build_batched()
    provider = ScriptedReviser("same", foreign)
    revised, reviser = await revise(
        plan, review_for(plan, [issue("i1", mcu_id="mcu_status")]), provider
    )
    assert changed_mcus(plan, revised) == ()
    assert reviser.recoveries[-1].category == KEPT
    assert reasons(reviser)[-1] == "reask_rejected"


async def test_plan_check_failure_without_the_must_act_note_stays_terminal():
    # ADR-055 unchanged: no open MATERIAL issue, attempt 1 and 2 both fail the check.
    plan, _ = await build_batched()
    provider = ScriptedReviser(drop_relation, drop_relation)
    with pytest.raises(ValueError, match="relationship search"):
        await revise(
            plan, review_for(plan, [issue("w1", "WARNING", mcu_id="mcu_status")]), provider
        )
    assert len(provider.requests) == 2


async def test_budget_denial_on_the_must_act_reask_is_terminal_and_counted():
    class Denied(ScriptedReviser):
        async def generate_structured(self, *, task, schema, context, config):
            if len(self.requests) == 1:
                self.requests.append((task, schema, tuple(context), config))
                raise BudgetExhausted()
            return await super().generate_structured(
                task=task, schema=schema, context=context, config=config
            )

    plan, _ = await build_batched()
    provider = Denied("same")
    runner = SemanticRunner(provider)
    with pytest.raises(BudgetExhausted):
        await revise(plan, review_for(plan, [issue("i1", mcu_id="mcu_status")]), provider, runner)
    assert len(provider.requests) == 2  # the re-ask went to the provider (wire budget)
    assert len(runner.audits) == 1


async def test_legacy_whole_plan_revision_never_reasks_an_unchanged_plan():
    plan, _ = await build_batched()
    data = {**planning_response(), "prompt_version": REVISER_VERSION}
    data["intents"] = [q.model_dump(mode="json") for q in plan.intents]
    data["omissions"] = [o.model_dump(mode="json") for o in plan.omissions]
    provider = RecordedLLM({"revise_search": data})
    fixture = make_fixture()
    reviser = SearchPlanReviser(SemanticRunner(provider))
    revised = await reviser.revise(
        idea=fixture.idea,
        plan=plan,
        review=review_for(plan, [issue("i1", mcu_id="mcu_status")]),
        mcus=fixture.graph.mcus,
    )
    assert changed_mcus(plan, revised) == ()
    assert len(provider.requests) == 1 and reviser.recoveries == []
    assert instruction(provider.requests[0]) == REVISER
    assert [b.label for b in provider.requests[0][2]] == [
        "system_instruction",
        "idea",
        "plan",
        "review",
        "mcus",
    ]


async def test_loop_reasks_a_stuck_mcu_and_prepare_logs_it(tmp_path):
    from novelty_harness.application.research import Phase3ResearchComponents
    from novelty_harness.research.planning import SearchStrategist
    from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
    from tests.unit.research.test_per_mcu_planning import PerMCUPlanner

    class Assessor:
        async def assess(self, *, idea, mcus):
            return applicability()

    class Routed(RecordedLLM):
        def __init__(self, *parts):
            super().__init__({})
            self.parts = parts

        async def generate_structured(self, *, task, schema, context, config):
            part = {"plan_research": 0, "criticize_search": 1, "revise_search": 2}[task]
            result = await self.parts[part].generate_structured(
                task=task, schema=schema, context=context, config=config
            )
            self.requests.append(task)
            return result

    fixture = make_fixture()

    class StopCritic(QueuedCritic):
        async def generate_structured(self, *, task, schema, context, config):
            if not self.rounds:
                raise RuntimeError("stop after the first revision")
            return await super().generate_structured(
                task=task, schema=schema, context=context, config=config
            )

    critic = StopCritic(("REVISE", [finding("i1", mcu_id="mcu_status")]))
    reviser = ScriptedReviser("same", "same")
    provider = Routed(PerMCUPlanner(), critic, reviser)
    runner = SemanticRunner(provider)
    research = Phase3ResearchComponents(
        Assessor(),
        SearchStrategist(runner, per_mcu_batches=True),
        SearchPlanCritic(runner),
        SearchPlanReviser(runner, per_mcu_batches=True),
        None,
    )
    with pytest.raises(RuntimeError, match="stop after"):
        await research.prepare(
            assessment_id="asm_research",
            idea=fixture.idea,
            graph=fixture.graph,
            writer=RunArtifactWriter(tmp_path),
        )
    assert provider.requests.count("revise_search") == 2
    [path] = tmp_path.rglob("plan_recoveries.jsonl")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [(r["task"], r["mcu_id"], r["attempt"], r["category"]) for r in rows] == [
        ("revise_search", "mcu_status", 1, UNADDRESSED),
        ("revise_search", "mcu_status", 2, KEPT),
    ]
    assert "reason" not in rows[0]  # ADR-055 rows are unchanged
    assert rows[1]["reason"] == "unchanged_after_reask"


async def test_review_and_revise_without_stuck_mcus_makes_no_extra_call():
    plan, _ = await build_batched()
    fixture = make_fixture()
    critic = QueuedCritic(("REVISE", [finding("i1", mcu_id="mcu_status")]), ("PASS", []))
    reviser = ScriptedReviser("change")
    final, reviews = await review_and_revise(
        plan=plan,
        idea=fixture.idea,
        mcus=fixture.graph.mcus,
        critic=SearchPlanCritic(SemanticRunner(critic)),
        reviser=SearchPlanReviser(SemanticRunner(reviser), per_mcu_batches=True),
    )
    assert final.reviewed and len(reviser.requests) == 1


def test_every_issue_category_has_one_fixed_note():
    from novelty_harness.research.models import SearchPlanIssueCategory

    notes = plan_reask.UNADDRESSED_CATEGORY_NOTES
    assert list(notes) == [c.value for c in SearchPlanIssueCategory]
    for category, note in notes.items():
        assert note.startswith(category + ": ")
    assert plan_reask.UNADDRESSED_MESSAGE not in plan_reask.PLAN_CHECK_NOTES
