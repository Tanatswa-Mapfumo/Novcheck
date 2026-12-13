"""ADR-058 part 1: critic v3 design rules and the deterministic absence-claim check."""

import json

import pytest

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.research import critique as module
from novelty_harness.research.claim_check import CLAIM_INCOMPLETE, RESERVED_ID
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


async def test_false_family_omission_is_rejected_kept_as_warning_and_logged():
    false_claim = issue(mcu_id="mcu_control", evidence_family="PATENT")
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
    assert (row.claim_kind, row.claim_source) == ("BRANCH", "category_scope")
    assert row.checked_branches == ("mcu_control/PATENT",) and row.evidence_query_ids


@pytest.mark.parametrize(
    ("scope", "claim", "kind"),
    [
        ({"evidence_family": "PATENT"}, None, "EVIDENCE_FAMILY"),
        ({"mcu_id": "mcu_status"}, None, "UNIT"),
        ({"mcu_id": "mcu_status"}, {"kind": "QUERY_FAMILY", "query_family": "MECHANISM"}, None),
        (
            {"mcu_id": "mcu_control", "evidence_family": "SOFTWARE"},
            {"kind": "READING", "reading_terms": ["Temperature  SENSOR"]},
            None,
        ),
        ({"mcu_id": "mcu_control"}, {"kind": "READING", "reading_terms": ["relay"]}, None),
    ],
)
async def test_every_disproved_structural_claim_is_rejected(scope, claim, kind):
    category = "FAMILY_OMISSION" if claim is None else "CONCEPT_COVERAGE"
    review, critic, _ = await critique(
        response(issues=[issue(category=category, claim=claim, **scope)])
    )
    [row] = critic.claim_checks
    assert row.outcome == "REJECTED" and review.status == "PASS"
    assert row.claim_kind == (kind or claim["kind"])
    assert not row.unmet_branches


@pytest.mark.parametrize(
    ("scope", "claim", "unmet"),
    [
        # COMBINATION is accounted for by an omission only; the critic may dispute it.
        (
            {"mcu_id": "mcu_status"},
            {"kind": "QUERY_FAMILY", "query_family": "COMBINATION"},
            9,
        ),
        ({"mcu_id": "mcu_control"}, {"kind": "READING", "reading_terms": ["thermocouple"]}, 9),
        # Word order matters: the phrase "sensor temperature" occurs in no query.
        (
            {"mcu_id": "mcu_control", "evidence_family": "PATENT"},
            {"kind": "READING", "reading_terms": ["temperature sensor", "sensor temperature"]},
            1,
        ),
    ],
)
async def test_a_claim_the_plan_does_not_disprove_stands(scope, claim, unmet):
    review, critic, _ = await critique(
        response(issues=[issue(category="CONCEPT_COVERAGE", claim=claim, **scope)])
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
    review, critic, _ = await critique(response(issues=[issue(**scope)]), plan=plan)
    assert critic.claim_checks[0].outcome == "STANDS" and review.status == "REVISE"


@pytest.mark.parametrize(
    "found",
    [
        issue(category="TERMINOLOGY_GAP", mcu_id="mcu_control"),
        issue(category="FAMILY_OMISSION"),  # no scope: nothing to check
        issue(category="QUESTION_TRANSLATION", mcu_id="mcu_control", evidence_family="PATENT"),
    ],
)
async def test_material_issue_without_structural_claim_stands_and_is_logged(found):
    review, critic, _ = await critique(response(issues=[found]))
    [row] = critic.claim_checks
    assert (row.outcome, row.claim_kind, row.recorded_issue_id) == ("NOT_CHECKABLE", None, "i1")
    assert review.status == "REVISE"


async def test_warning_and_info_issues_are_never_checked():
    claim = {"kind": "BRANCH"}
    review, critic, _ = await critique(
        response(
            status="PASS",
            issues=[
                issue(
                    "w",
                    severity="WARNING",
                    claim=claim,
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


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (
            issue(category="CONCEPT_COVERAGE", claim={"kind": "BRANCH"}, mcu_id="mcu_control"),
            CLAIM_INCOMPLETE,
        ),
        (
            issue(
                category="CONCEPT_COVERAGE",
                claim={"kind": "UNIT"},
                mcu_id="mcu_control",
                evidence_family="PATENT",
            ),
            CLAIM_INCOMPLETE,
        ),
        (
            issue(
                category="CONCEPT_COVERAGE",
                claim={"kind": "READING", "reading_terms": [" - "]},
                mcu_id="mcu_control",
            ),
            CLAIM_INCOMPLETE,
        ),
        (
            issue(
                category="CONCEPT_COVERAGE", claim={"kind": "QUERY_FAMILY"}, mcu_id="mcu_control"
            ),
            CLAIM_INCOMPLETE,
        ),
        (issue("rejected_claim_x", category="CONCEPT_COVERAGE", mcu_id="mcu_control"), RESERVED_ID),
        (issue("guard_0", category="CONCEPT_COVERAGE", mcu_id="mcu_control"), RESERVED_ID),
    ],
)
async def test_incomplete_claims_and_reserved_ids_get_one_fixed_note(bad, message):
    good = {**bad, "issue_id": "i1"}
    if message == CLAIM_INCOMPLETE:
        good.pop("absence_claim")
    review, _, provider = await critique(response(issues=[bad]), response(issues=[good]))
    assert len(provider.requests) == 2 and review.status == "REVISE"
    category, note = module.CRITIC_NOTES[message]
    assert note in instruction(provider.requests[1]) and message not in instruction(
        provider.requests[1]
    )
    assert instruction(provider.requests[1]).startswith(CRITIC_V3)
    assert json.loads(blocks(provider.requests[1])[reask.STEP_REJECTED_LABEL])["issues"]


def short(data):
    data["checked_categories"] = data["checked_categories"][:-1]
    return data


@pytest.mark.parametrize(
    "retry_claim",
    [
        {"kind": "BRANCH"},  # added: would turn a standing MATERIAL issue into a rejection
        None,
    ],
)
async def test_a_retry_cannot_add_or_change_a_claim(retry_claim):
    scope = {"mcu_id": "mcu_control", "evidence_family": "PATENT"}
    first_claim = None if retry_claim else {"kind": "READING", "reading_terms": ["thermocouple"]}
    first = short(response(issues=[issue(category="CONCEPT_COVERAGE", claim=first_claim, **scope)]))
    retry = response(issues=[issue(category="CONCEPT_COVERAGE", claim=retry_claim, **scope)])
    with pytest.raises(ValueError, match=reask.STEP_VERDICT_CHANGED):
        await critique(first, retry)


async def test_a_retry_may_change_query_ids_and_text_with_the_same_outcome():
    scope = {"mcu_id": "mcu_control", "evidence_family": "PATENT"}
    first = short(response(issues=[issue(**scope)]))
    retry = response(
        issues=[{**issue("renamed", **scope), "explanation": "Patents are not searched"}]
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
                    issues=[issue("c2", mcu_id="mcu_control", evidence_family="PATENT")],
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
