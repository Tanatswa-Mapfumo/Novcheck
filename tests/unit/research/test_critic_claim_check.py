"""ADR-058 part 1: critic v3 design rules and the deterministic absence-claim check."""

import json

import pytest

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.research import critique as module
from novelty_harness.research.claim_check import RESERVED_ID
from novelty_harness.research.critique import (
    CRITIC,
    CRITIC_SCOPED,
    CRITIC_SCOPED_V3,
    CRITIC_SCOPED_V3_VERSION,
    CRITIC_SCOPED_VERSION,
    CRITIC_V3,
    CRITIC_V3_VERSION,
    CRITIC_VERSION,
    SearchPlanCritic,
)
from novelty_harness.research.models import FamilyApplicability, SearchPlanIssueCategory
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.step_reask import QueuedLLM, blocks, instruction
from tests.unit.research.test_strategist import build


def response(status="REVISE", issues=(), version=CRITIC_V3_VERSION, checked=None):
    return {
        "prompt_version": version,
        "status": status,
        "issues": list(issues),
        "checked_categories": checked
        if checked is not None
        else [c.value for c in SearchPlanIssueCategory],
    }


def issue(issue_id="i1", category="FAMILY_OMISSION", severity="MATERIAL", claim=None, **scope):
    data = {
        "issue_id": issue_id,
        "category": category,
        "severity": severity,
        "explanation": "Something is missing",
        "required_correction": "Add it",
        **scope,
    }
    if claim is not None:
        data["absence_claim"] = claim
    return data


async def critique(*queued, version="search-critic-v3", reask_on=True, plan=None):
    if plan is None:
        plan, _ = await build()
    fixture = make_fixture()
    provider = QueuedLLM({"criticize_search": response()}, {"criticize_search": list(queued)})
    critic = SearchPlanCritic(
        SemanticRunner(provider),
        reask=reask.StepReask() if reask_on else None,
        critic_version=version,
    )
    review = await critic.review(
        idea=fixture.idea, mcus=fixture.graph.mcus, applicability=plan.family_assessments, plan=plan
    )
    return review, critic, provider


def test_v3_prompts_add_both_design_rules_and_keep_v2():
    assert (CRITIC_VERSION, CRITIC_SCOPED_VERSION) == (
        "search-critic-v2",
        "search-critic-changed-mcus-v2",
    )
    assert (CRITIC_V3_VERSION, CRITIC_SCOPED_V3_VERSION) == (
        "search-critic-v3",
        "search-critic-changed-mcus-v3",
    )
    assert CRITIC_V3.startswith(CRITIC) and CRITIC_SCOPED.startswith(CRITIC)
    assert CRITIC_SCOPED_V3 == CRITIC_V3 + CRITIC_SCOPED.removeprefix(CRITIC)
    flat = " ".join(CRITIC_V3.split())
    assert "DIRECT_CANONICAL queries keep the user's own wording by design" in flat
    assert "Do not raise a MATERIAL issue because a DIRECT_CANONICAL query uses" in flat
    assert "that is an input limitation, not a plan defect" in flat
    assert "if every stated reading is searched, do not raise a MATERIAL issue" in flat


async def test_v2_default_is_unchanged_and_checks_nothing():
    false_claim = issue(mcu_id="mcu_control", evidence_family="PATENT")
    review, critic, provider = await critique(
        response(issues=[false_claim], version=CRITIC_VERSION), version="search-critic-v2"
    )
    assert instruction(provider.requests[0]) == CRITIC
    assert provider.requests[0][3].metadata["prompt_version"] == CRITIC_VERSION
    assert review.status == "REVISE" and review.critic_prompt_version == CRITIC_VERSION
    assert [i.issue_id for i in review.issues if i.severity == "MATERIAL"] == ["i1"]
    assert critic.claim_checks == []


BRANCH = {"kind": "BRANCH"}


def partial_reading_plan(plan):
    """mcu_control's PATENT branch no longer holds the phrase "temperature sensor"."""
    return plan.model_copy(
        update={
            "intents": tuple(
                q.model_copy(update={"text": q.text.replace("temperature sensor", "probe")})
                if (q.mcu_id, q.evidence_family) == ("mcu_control", EvidenceFamily.PATENT)
                else q
                for q in plan.intents
            )
        }
    )


async def test_false_family_omission_is_rejected_kept_as_warning_and_logged():
    false_claim = issue(claim=BRANCH, mcu_id="mcu_control", evidence_family="PATENT")
    review, critic, provider = await critique(response(issues=[false_claim]))
    assert instruction(provider.requests[0]) == CRITIC_V3
    assert provider.requests[0][3].metadata["prompt_version"] == CRITIC_V3_VERSION
    [recorded] = [i for i in review.issues if not i.issue_id.startswith("guard_")]
    assert (recorded.issue_id, recorded.severity) == ("rejected_claim_i1", "WARNING")
    assert recorded.explanation == "Something is missing"  # faithful text
    assert review.status == "PASS" and review.critic_prompt_version == CRITIC_V3_VERSION
    [row] = critic.claim_checks
    assert (row.issue_id, row.recorded_issue_id, row.outcome) == (
        "i1",
        "rejected_claim_i1",
        "REJECTED",
    )
    assert (row.claim_kind, row.claim_source) == ("BRANCH", "absence_claim")
    assert row.absence_claim is not None and row.absence_claim.kind == "BRANCH"
    assert row.checked_branches == ("mcu_control/PATENT",) and row.evidence_query_ids
    assert row.review_id == review.review_id


async def test_the_review_id_binds_the_claim_check_rows():
    scope = {"mcu_id": "mcu_control", "evidence_family": "PATENT"}
    with_claim, _, _ = await critique(response(issues=[issue(claim=BRANCH, **scope)]))
    stated = {"kind": "BRANCH", "query_family": None, "reading_terms": []}
    again, _, _ = await critique(response(issues=[issue(claim=stated, **scope)]))
    assert again.review_id == with_claim.review_id  # same claim, same ID
    other = {"kind": "QUERY_FAMILY", "query_family": "MECHANISM"}
    a, _, _ = await critique(
        response(issues=[issue(category="QUERY_FAMILY_GAP", claim=other, **scope)])
    )
    b, _, _ = await critique(
        response(
            issues=[
                issue(
                    category="QUERY_FAMILY_GAP",
                    claim={**other, "query_family": "FUNCTIONAL"},
                    **scope,
                )
            ]
        )
    )
    assert [i.model_dump() for i in a.issues] == [i.model_dump() for i in b.issues]
    assert a.review_id != b.review_id  # only the stated claim differs


@pytest.mark.parametrize(
    ("category", "scope", "claim"),
    [
        ("FAMILY_OMISSION", {"evidence_family": "PATENT"}, {"kind": "EVIDENCE_FAMILY"}),
        ("FAMILY_OMISSION", {"mcu_id": "mcu_status"}, {"kind": "UNIT"}),
        (
            "QUERY_FAMILY_GAP",
            {"mcu_id": "mcu_status"},
            {"kind": "QUERY_FAMILY", "query_family": "MECHANISM"},
        ),
        (
            "RELATIONSHIP_GAP",
            {"mcu_id": "mcu_control"},
            {"kind": "READING", "reading_terms": ["Temperature  SENSOR", "relay control"]},
        ),
    ],
)
async def test_every_disproved_structural_claim_is_rejected(category, scope, claim):
    review, critic, _ = await critique(
        response(issues=[issue(category=category, claim=claim, **scope)])
    )
    [row] = critic.claim_checks
    assert row.outcome == "REJECTED" and review.status == "PASS"
    assert row.claim_kind == claim["kind"]
    assert not row.unmet_branches


async def test_a_reading_is_judged_over_every_branch_of_the_unit():
    plan, _ = await build()
    claim = {"kind": "READING", "reading_terms": ["temperature sensor"]}
    review, critic, _ = await critique(
        response(issues=[issue(category="RELATIONSHIP_GAP", claim=claim, mcu_id="mcu_control")]),
        plan=partial_reading_plan(plan),
    )
    [row] = critic.claim_checks
    assert row.outcome == "STANDS" and row.unmet_branches == ("mcu_control/PATENT",)
    assert len(row.checked_branches) == 9 and review.status == "REVISE"


@pytest.mark.parametrize(
    ("scope", "claim", "unmet"),
    [
        # COMBINATION is accounted for by an omission only; the critic may dispute it.
        (
            {"mcu_id": "mcu_status"},
            {"kind": "QUERY_FAMILY", "query_family": "COMBINATION"},
            9,
        ),
        (
            {"mcu_id": "mcu_control"},
            {"kind": "READING", "reading_terms": ["thermocouple probe"]},
            9,
        ),
        # Word order matters: the phrase "sensor temperature" occurs in no query.
        (
            {"mcu_id": "mcu_control"},
            {"kind": "READING", "reading_terms": ["temperature sensor", "sensor temperature"]},
            9,
        ),
    ],
)
async def test_a_claim_the_plan_does_not_disprove_stands(scope, claim, unmet):
    category = "QUERY_FAMILY_GAP" if claim["kind"] == "QUERY_FAMILY" else "RELATIONSHIP_GAP"
    review, critic, _ = await critique(
        response(issues=[issue(category=category, claim=claim, **scope)])
    )
    [row] = critic.claim_checks
    assert row.outcome == "STANDS" and len(row.unmet_branches) == unmet
    assert review.status == "REVISE"
    assert [i.issue_id for i in review.issues if i.severity == "MATERIAL"] == ["i1"]


async def test_a_claim_on_an_excluded_branch_stands():
    plan, _ = await build()
    excluded = plan.family_assessments[1].model_copy(
        update={
            "applicability": FamilyApplicability.NOT_APPLICABLE,
            "exclusion_reason": "Not this ecosystem",
        }
    )
    assessments = list(plan.family_assessments)
    assessments[1] = excluded
    plan = plan.model_validate(
        {
            **plan.model_dump(),
            "family_assessments": assessments,
            "intents": [
                q
                for q in plan.intents
                if (q.mcu_id, q.evidence_family) != (excluded.mcu_id, excluded.evidence_family)
            ],
            "omissions": [
                o
                for o in plan.omissions
                if (o.mcu_id, o.evidence_family) != (excluded.mcu_id, excluded.evidence_family)
            ],
        }
    )
    scope = {"mcu_id": excluded.mcu_id, "evidence_family": excluded.evidence_family.value}
    review, critic, _ = await critique(response(issues=[issue(claim=BRANCH, **scope)]), plan=plan)
    assert critic.claim_checks[0].outcome == "STANDS" and review.status == "REVISE"


@pytest.mark.parametrize(
    "found",
    [
        issue(category="TERMINOLOGY_GAP", mcu_id="mcu_control"),
        issue(category="FAMILY_OMISSION"),
        # Review finding 2: no fallback from the category to a claim.
        issue(category="FAMILY_OMISSION", mcu_id="mcu_control"),
        issue(category="FAMILY_OMISSION", mcu_id="mcu_control", evidence_family="PATENT"),
        issue(category="FAMILY_OMISSION", evidence_family="PATENT"),
        issue(category="QUESTION_TRANSLATION", mcu_id="mcu_control", evidence_family="PATENT"),
    ],
)
async def test_material_issue_without_a_claim_stands_and_is_logged(found):
    review, critic, _ = await critique(response(issues=[found]))
    [row] = critic.claim_checks
    assert (row.outcome, row.claim_kind, row.recorded_issue_id) == ("NOT_CHECKABLE", None, "i1")
    assert row.reason == "no absence claim" and review.status == "REVISE"


@pytest.mark.parametrize(
    "bad",
    [
        # Review finding 1: the kind does not fit the issue's category.
        issue(
            category="RELATIONSHIP_GAP",
            claim=BRANCH,
            mcu_id="mcu_control",
            evidence_family="PATENT",
        ),
        issue(
            category="CONCEPT_COVERAGE",
            claim=BRANCH,
            mcu_id="mcu_control",
            evidence_family="PATENT",
        ),
        issue(
            category="FAMILY_OMISSION",
            claim={"kind": "QUERY_FAMILY", "query_family": "MECHANISM"},
            mcu_id="mcu_control",
        ),
        issue(
            category="CONCEPT_COVERAGE",
            claim={"kind": "READING", "reading_terms": ["temperature sensor"]},
            mcu_id="mcu_control",
        ),
        issue(category="QUERY_FAMILY_GAP", claim={"kind": "UNIT"}, mcu_id="mcu_control"),
        # A generic one-word term, an empty term, and a branch-scoped reading.
        issue(
            category="RELATIONSHIP_GAP",
            claim={"kind": "READING", "reading_terms": ["temperature"]},
            mcu_id="mcu_control",
        ),
        issue(
            category="RELATIONSHIP_GAP",
            claim={"kind": "READING", "reading_terms": [" - "]},
            mcu_id="mcu_control",
        ),
        issue(
            category="RELATIONSHIP_GAP",
            claim={"kind": "READING", "reading_terms": ["temperature sensor"]},
            mcu_id="mcu_control",
            evidence_family="PATENT",
        ),
        # Scope does not fit the kind.
        issue(claim=BRANCH, mcu_id="mcu_control"),
        issue(claim={"kind": "UNIT"}, mcu_id="mcu_control", evidence_family="PATENT"),
        issue(category="QUERY_FAMILY_GAP", claim={"kind": "QUERY_FAMILY"}, mcu_id="mcu_control"),
    ],
)
async def test_a_claim_that_does_not_fit_is_not_checked_and_stands(bad):
    review, critic, provider = await critique(response(issues=[bad]))
    assert len(provider.requests) == 1  # no retry: nothing to correct
    [row] = critic.claim_checks
    assert (row.outcome, row.claim_kind) == ("NOT_CHECKABLE", None)
    assert row.absence_claim is not None and "does not fit" in row.reason
    assert review.status == "REVISE"
    assert [i.issue_id for i in review.issues if i.severity == "MATERIAL"][:1] == ["i1"]


async def test_warning_and_info_issues_are_never_checked():
    review, critic, _ = await critique(
        response(
            status="PASS",
            issues=[
                issue(
                    "w",
                    severity="WARNING",
                    claim=BRANCH,
                    mcu_id="mcu_control",
                    evidence_family="PATENT",
                ),
                issue("n", severity="INFO", mcu_id="mcu_control", evidence_family="PATENT"),
            ],
        )
    )
    assert critic.claim_checks == [] and review.status == "PASS"
    assert {i.issue_id for i in review.issues} == {"w", "n"}


async def test_guard_and_carried_issues_are_never_touched():
    plan, _ = await build()
    plan = plan.model_validate(
        {
            **plan.model_dump(),
            "intents": [q for q in plan.intents if q.evidence_family != EvidenceFamily.PATENT],
        }
    )
    review, critic, _ = await critique(response(status="REVISE"), plan=plan)
    guards = [i for i in review.issues if i.issue_id.startswith("guard_")]
    assert guards and all(i.severity == "MATERIAL" for i in guards)
    assert critic.claim_checks == [] and review.status == "REVISE"


@pytest.mark.parametrize("bad_id", ["rejected_claim_x", "guard_0", "carried_y"])
async def test_reserved_ids_get_one_fixed_note(bad_id):
    bad = issue(bad_id, category="CONCEPT_COVERAGE", mcu_id="mcu_control")
    good = {**bad, "issue_id": "i1"}
    review, _, provider = await critique(response(issues=[bad]), response(issues=[good]))
    assert len(provider.requests) == 2 and review.status == "REVISE"
    category, note = module.CRITIC_NOTES[RESERVED_ID]
    assert category == "CRITIC_RESERVED_ID"
    assert note in instruction(provider.requests[1]) and RESERVED_ID not in instruction(
        provider.requests[1]
    )
    assert instruction(provider.requests[1]).startswith(CRITIC_V3)
    assert json.loads(blocks(provider.requests[1])[reask.STEP_REJECTED_LABEL])["issues"]


def short(data):
    data["checked_categories"] = data["checked_categories"][:-1]
    return data


SCOPE = {"mcu_id": "mcu_control", "evidence_family": "PATENT"}


@pytest.mark.parametrize(
    ("first", "retry"),
    [
        # Added: would turn a standing MATERIAL issue into a rejection.
        (issue(**SCOPE), issue(claim=BRANCH, **SCOPE)),
        # A claim that does not fit reads as none, so it cannot be completed on retry.
        (
            issue(claim=BRANCH, mcu_id="mcu_control"),
            issue(claim={"kind": "UNIT"}, mcu_id="mcu_control"),
        ),
        # Changed.
        (
            issue(
                category="QUERY_FAMILY_GAP",
                claim={"kind": "QUERY_FAMILY", "query_family": "COMBINATION"},
                **SCOPE,
            ),
            issue(
                category="QUERY_FAMILY_GAP",
                claim={"kind": "QUERY_FAMILY", "query_family": "MECHANISM"},
                **SCOPE,
            ),
        ),
        # Dropped: would let a rejected claim's issue stand differently.
        (issue(claim=BRANCH, **SCOPE), issue(**SCOPE)),
    ],
)
async def test_a_retry_cannot_add_complete_change_or_drop_a_claim(first, retry):
    with pytest.raises(ValueError, match=reask.STEP_VERDICT_CHANGED):
        await critique(short(response(issues=[first])), response(issues=[retry]))


async def test_a_retry_may_drop_a_claim_that_does_not_fit():
    unfit = issue(claim=BRANCH, mcu_id="mcu_control")
    review, critic, _ = await critique(
        short(response(issues=[unfit])), response(issues=[issue(mcu_id="mcu_control")])
    )
    assert critic.claim_checks[0].outcome == "NOT_CHECKABLE" and review.status == "REVISE"


async def test_a_retry_may_change_query_ids_and_text_with_the_same_outcome():
    first = short(response(issues=[issue(claim=BRANCH, **SCOPE)]))
    retry = response(
        issues=[
            {**issue("renamed", claim=BRANCH, **SCOPE), "explanation": "Patents are not searched"}
        ]
    )
    review, critic, provider = await critique(first, retry)
    assert len(provider.requests) == 2
    [row] = critic.claim_checks  # only the accepted answer is logged
    assert (row.issue_id, row.outcome) == ("renamed", "REJECTED") and review.status == "PASS"


async def test_scoped_recritique_uses_v3_and_checks_claims():
    plan, _ = await build()
    fixture = make_fixture()
    provider = QueuedLLM(
        {"criticize_search": response()},
        {
            "criticize_search": [
                response(issues=[issue("c1", category="TERMINOLOGY_GAP", mcu_id="mcu_status")]),
                response(
                    issues=[
                        issue("c2", claim=BRANCH, mcu_id="mcu_control", evidence_family="PATENT")
                    ],
                    version=CRITIC_SCOPED_V3_VERSION,
                ),
            ]
        },
    )
    critic = SearchPlanCritic(
        SemanticRunner(provider), reask=reask.StepReask(), critic_version="search-critic-v3"
    )
    common = {"idea": fixture.idea, "mcus": fixture.graph.mcus}
    first = await critic.review(**common, applicability=plan.family_assessments, plan=plan)
    second = await critic.review_changed(
        **common,
        applicability=plan.family_assessments,
        plan=plan,
        changed=["mcu_control"],
        prior_plan=plan,
        prior_review=first,
    )
    assert instruction(provider.requests[1]) == CRITIC_SCOPED_V3
    assert second.critic_prompt_version == CRITIC_SCOPED_V3_VERSION
    ids = {i.issue_id: i.severity for i in second.issues if not i.issue_id.startswith("guard_")}
    assert ids == {"rejected_claim_c2": "WARNING", "carried_c1": "MATERIAL"}
    assert [(r.review_round, r.issue_id, r.outcome) for r in critic.claim_checks] == [
        (0, "c1", "NOT_CHECKABLE"),
        (1, "c2", "REJECTED"),
    ]
    assert second.status == "REVISE"  # the carried MATERIAL issue is untouched


async def test_prepare_logs_claim_checks_when_the_review_blocks(tmp_path):
    from novelty_harness.application.research import Phase3ResearchComponents
    from novelty_harness.providers.registry import ProviderRegistry
    from novelty_harness.research.coverage import CoveragePolicy
    from novelty_harness.research.planning import SearchStrategist
    from novelty_harness.research.revision import SearchPlanReviser
    from novelty_harness.research.screening import ScreeningExecutor
    from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
    from tests.fixtures.phase2 import RecordedLLM
    from tests.fixtures.phase3 import planning_response
    from tests.unit.research.test_per_mcu_planning import applicability

    class Assessor:
        async def assess(self, *, idea, mcus):
            return applicability()

    fixture = make_fixture()
    critic_llm = QueuedLLM(
        {"criticize_search": response(issues=[issue(category="TERMINOLOGY_GAP")])}
    )
    research = Phase3ResearchComponents(
        Assessor(),
        SearchStrategist(SemanticRunner(RecordedLLM({"plan_research": planning_response()}))),
        SearchPlanCritic(
            SemanticRunner(critic_llm), reask=reask.StepReask(), critic_version="search-critic-v3"
        ),
        SearchPlanReviser(SemanticRunner(RecordedLLM({}))),
        ScreeningExecutor(ProviderRegistry(), CoveragePolicy.standard()),
        max_revisions=0,
    )
    with pytest.raises(ValueError, match="review blocked"):
        await research.prepare(
            assessment_id="asm_research",
            idea=fixture.idea,
            graph=fixture.graph,
            writer=RunArtifactWriter(tmp_path),
        )
    [path] = tmp_path.rglob("critic_claim_checks.jsonl")
    [row] = [json.loads(line) for line in path.read_text().splitlines()]
    assert row["policy"] == "critic-claim-check-v1" and row["outcome"] == "NOT_CHECKABLE"
    assert row["critic_prompt_version"] == CRITIC_V3_VERSION
