"""ADR-060: search-critic-v4 bounds the critic's answer (reference profile only)."""

import json

import pytest

from novelty_harness.research import critique as module
from novelty_harness.research.critique import (
    CRITIC,
    CRITIC_NOTES,
    CRITIC_NOTES_V4,
    CRITIC_SCOPED,
    CRITIC_SCOPED_V3,
    CRITIC_SCOPED_V4,
    CRITIC_SCOPED_V4_VERSION,
    CRITIC_TERMINAL,
    CRITIC_V3,
    CRITIC_V4,
    CRITIC_V4_VERSION,
    ISSUE_TEXT_TOO_LONG,
    MAX_ISSUE_TEXT,
    MAX_ISSUES,
    SEVERITY_ORDER,
    TOO_MANY_ISSUES,
    CriticProposalV4,
    SearchPlanCritic,
)
from novelty_harness.research.models import SearchPlanIssueCategory, SearchPlanReview
from novelty_harness.research.revision import (
    SearchPlanReviser,
    affected_mcus,
    plausible_mcus,
    review_and_revise,
    scoped_recritique,
)
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.step_reask import SRC, QueuedLLM, blocks, instruction, raised_messages
from tests.unit.research.test_critic_set_aside import v2_plan


def response(status="REVISE", issues=(), material=0, warning=0, checked=None, **extra):
    return {
        "prompt_version": CRITIC_V4_VERSION,
        "status": status,
        "issues": list(issues),
        "unlisted_material_count": material,
        "unlisted_warning_count": warning,
        "checked_categories": checked
        if checked is not None
        else [c.value for c in SearchPlanIssueCategory],
        **extra,
    }


def issue(issue_id="i1", severity="MATERIAL", category="TERMINOLOGY_GAP", **extra):
    return {
        "issue_id": issue_id,
        "category": category,
        "severity": severity,
        "explanation": "Synonyms are missing",
        "required_correction": "Add synonyms",
        **extra,
    }


def warnings(count, start=0):
    return [issue(f"w{n}", "WARNING") for n in range(start, start + count)]


async def critique(*queued, plan=None, reask_on=True):
    plan = plan or await v2_plan()
    fixture = make_fixture()
    provider = QueuedLLM({"criticize_search": response()}, {"criticize_search": list(queued)})
    log = reask.StepReask() if reask_on else None
    critic = SearchPlanCritic(
        SemanticRunner(provider), reask=log, critic_version="search-critic-v4"
    )
    review = await critic.review(
        idea=fixture.idea, mcus=fixture.graph.mcus, applicability=plan.family_assessments, plan=plan
    )
    return review, provider, log


def model_issues(review):
    return [i for i in review.issues if not i.issue_id.startswith("guard_")]


# Prompt and schema


def test_v4_prompts_state_every_bound_and_keep_earlier_versions():
    assert CRITIC_V4.startswith(CRITIC_V3) and CRITIC_V3.startswith(CRITIC)
    assert CRITIC_SCOPED_V4 == CRITIC_V4 + CRITIC_SCOPED.removeprefix(CRITIC)
    assert CRITIC_SCOPED_V3 == CRITIC_V3 + CRITIC_SCOPED.removeprefix(CRITIC)
    flat = " ".join(CRITIC_V4.removeprefix(CRITIC_V3).split())
    assert f"List at most {MAX_ISSUES} issues." in flat
    assert "List every MATERIAL issue before any WARNING issue" in flat
    assert f"at most {MAX_ISSUE_TEXT} characters" in flat
    assert "unlisted_material_count is the number of MATERIAL problems found but not listed" in (
        flat
    )
    assert "unlisted_warning_count the number of WARNING problems found but not listed" in flat
    assert "The status must reflect every problem found, listed or not" in flat
    assert "so the status cannot be PASS" in flat
    assert (MAX_ISSUES, MAX_ISSUE_TEXT) == (12, 600)


def test_v4_schema_states_the_bounds_and_requires_both_counts():
    schema = CriticProposalV4.model_json_schema()
    assert schema["properties"]["issues"]["maxItems"] == MAX_ISSUES
    item = schema["$defs"]["SearchPlanIssueV4"]["properties"]
    assert item["explanation"]["maxLength"] == MAX_ISSUE_TEXT
    assert {"unlisted_material_count", "unlisted_warning_count"} <= set(schema["required"])
    for key in ("unlisted_material_count", "unlisted_warning_count"):
        assert schema["properties"][key]["minimum"] == 0


async def test_v4_request_uses_the_v4_prompt_and_version():
    review, provider, _ = await critique(response(status="PASS"))
    assert instruction(provider.requests[0]) == CRITIC_V4
    assert provider.requests[0][3].metadata["prompt_version"] == CRITIC_V4_VERSION
    assert review.critic_prompt_version == CRITIC_V4_VERSION
    assert (review.unlisted_material_count, review.unlisted_warning_count) == (0, 0)


# Status rule with unlisted problems


async def test_unlisted_material_with_only_warnings_listed_is_not_pass():
    """The required case: listed issues all WARNING, unlisted_material_count >= 1."""
    data = response(status="PASS", issues=warnings(MAX_ISSUES), material=1)
    review, provider, log = await critique(data)
    assert len(provider.requests) == 1 and log.records == []
    assert review.status == "REVISE"
    assert all(i.severity == "WARNING" for i in model_issues(review))
    assert review.unlisted_material_count == 1


async def test_unlisted_material_takes_the_blocked_path_like_a_listed_one():
    plan = await v2_plan()
    fixture = make_fixture()
    outcomes = []
    for data in (
        response(status="PASS", issues=warnings(2), material=1),
        response(status="REVISE", issues=[issue()]),
    ):
        provider = QueuedLLM({"criticize_search": data})
        critic = SearchPlanCritic(
            SemanticRunner(provider),
            reask=reask.StepReask(),
            critic_version="search-critic-v4",
        )
        final, reviews = await review_and_revise(
            plan=plan,
            idea=fixture.idea,
            mcus=fixture.graph.mcus,
            critic=critic,
            reviser=SearchPlanReviser(SemanticRunner(provider), per_mcu_batches=True),
            max_revisions=0,
        )
        assert not final.reviewed
        outcomes.append([r.status for r in reviews])
    assert outcomes == [["BLOCKED"], ["BLOCKED"]]


async def test_counted_warnings_alone_do_not_block_pass():
    review, _, _ = await critique(response(status="REVISE", issues=warnings(3), warning=4))
    assert review.status == "PASS" and review.unlisted_warning_count == 4


async def test_unlisted_material_is_never_set_aside():
    patent = issue(mcu_id="mcu_control", evidence_family="PATENT")  # wholly unsearchable
    review, _, _ = await critique(response(status="PASS", issues=[patent]))
    assert review.status == "PASS"  # ADR-058 set-aside, unchanged
    review, _, _ = await critique(response(status="PASS", issues=[patent], material=1))
    assert review.status == "REVISE"
    assert [i.issue_id for i in model_issues(review)] == ["unsearchable_i1"]


def test_review_contract_rejects_pass_with_unlisted_material():
    base = {
        "review_id": "review_x",
        "plan_hash": "h",
        "status": "PASS",
        "issues": [],
        "critic_prompt_version": CRITIC_V4_VERSION,
    }
    with pytest.raises(ValueError, match="unlisted material problems prohibit PASS"):
        SearchPlanReview.model_validate(
            {**base, "unlisted_material_count": 1, "unlisted_warning_count": 0}
        )
    with pytest.raises(ValueError, match="unlisted counts are recorded together"):
        SearchPlanReview.model_validate({**base, "unlisted_material_count": 0})
    legacy = SearchPlanReview.model_validate(base)
    assert "unlisted_material_count" not in legacy.model_dump(mode="json")
    assert "unlisted_material_count" not in json.loads(legacy.model_dump_json())


# Answer bounds: one noted re-ask


async def test_too_many_issues_is_reasked_and_a_moved_warning_is_counted():
    first = response(issues=[issue(), *warnings(MAX_ISSUES)])
    retry = response(issues=[issue(), *warnings(MAX_ISSUES - 1)], warning=1)
    review, provider, log = await critique(first, retry)
    category, note = CRITIC_NOTES_V4[TOO_MANY_ISSUES]
    assert category == "CRITIC_ISSUE_CAP"
    text = instruction(provider.requests[1])
    assert text.startswith(CRITIC_V4) and note in text and TOO_MANY_ISSUES not in text
    assert [(r.category, r.message, r.will_retry) for r in log.records] == [
        (category, TOO_MANY_ISSUES, True)
    ]
    assert review.status == "REVISE" and review.unlisted_warning_count == 1
    rejected = json.loads(blocks(provider.requests[1])[reask.STEP_REJECTED_LABEL])
    assert len(rejected["issues"]) == MAX_ISSUES + 1


async def test_a_listed_material_issue_may_move_into_the_unlisted_count():
    first = response(issues=[issue(f"m{n}") for n in range(MAX_ISSUES + 1)])
    retry = response(issues=[issue(f"m{n}") for n in range(MAX_ISSUES)], material=1)
    review, _, _ = await critique(first, retry)
    assert review.status == "REVISE" and review.unlisted_material_count == 1


@pytest.mark.parametrize(
    "retry",
    [
        # A WARNING dropped without being counted.
        response(issues=[issue(), *warnings(MAX_ISSUES - 1)]),
        # A MATERIAL issue dropped, counted only as a WARNING.
        response(issues=warnings(MAX_ISSUES), warning=1),
        # Status toward PASS.
        response(status="PASS", issues=[issue(), *warnings(MAX_ISSUES - 1)], warning=1),
    ],
)
async def test_the_cap_retry_may_not_drop_or_soften_findings(retry):
    first = response(issues=[issue(), *warnings(MAX_ISSUES)])
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, retry)


async def test_long_text_is_reasked_and_only_the_text_may_change():
    long = issue(explanation="x" * (MAX_ISSUE_TEXT + 1))
    review, provider, log = await critique(response(issues=[long]), response(issues=[issue()]))
    assert [r.category for r in log.records] == ["CRITIC_ISSUE_TEXT"]
    assert CRITIC_NOTES_V4[ISSUE_TEXT_TOO_LONG][1] in instruction(provider.requests[1])
    assert review.status == "REVISE"
    correction = issue(required_correction="y" * (MAX_ISSUE_TEXT + 1))
    _, _, log = await critique(response(issues=[correction]), response(issues=[issue()]))
    assert [r.category for r in log.records] == ["CRITIC_ISSUE_TEXT"]


async def test_text_at_the_limit_is_accepted():
    exact = issue(explanation="x" * MAX_ISSUE_TEXT, required_correction="y" * MAX_ISSUE_TEXT)
    review, provider, _ = await critique(response(issues=[exact]))
    assert len(provider.requests) == 1 and review.status == "REVISE"


async def test_severity_order_is_reasked():
    first = response(issues=[issue("w", "WARNING"), issue("m")])
    review, _, log = await critique(first, response(issues=[issue("m"), issue("w", "WARNING")]))
    assert [r.category for r in log.records] == ["CRITIC_SEVERITY_ORDER"]
    assert [i.issue_id for i in model_issues(review)] == ["m", "w"]
    first = response(issues=[issue("m"), issue("i", "INFO"), issue("w", "WARNING")])
    _, _, log = await critique(first, first | {"issues": [issue("m"), issue("w", "WARNING")]})
    assert [r.category for r in log.records] == ["CRITIC_SEVERITY_ORDER"]


@pytest.mark.parametrize(
    ("first", "retry"),
    [
        # An unlisted MATERIAL count may not fall.
        (
            response(issues=[issue()], material=2, checked=[]),
            response(issues=[issue()], material=1),
        ),
        # An unlisted WARNING count may not fall.
        (
            response(issues=[issue()], warning=2, checked=[]),
            response(issues=[issue()], warning=1),
        ),
        # A first REVISE with only unlisted MATERIAL may not become PASS.
        (response(material=1, checked=[]), response(status="PASS")),
    ],
)
async def test_retry_guard_pins_the_unlisted_counts(first, retry):
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, retry)


async def test_retry_guard_allows_raising_a_count_or_listing_a_new_problem():
    first = response(issues=[issue()], material=1, checked=[])
    review, _, _ = await critique(first, response(issues=[issue()], material=2, warning=1))
    assert review.unlisted_material_count == 2
    # A first REVISE whose issues are WARNING only and counts are 0 counts as PASS.
    first = response(status="REVISE", issues=warnings(1), checked=[])
    review, _, _ = await critique(first, response(status="PASS", issues=warnings(1)))
    assert review.status == "PASS"


async def test_unreadable_first_counts_forbid_a_pass_retry():
    first = response(issues=warnings(1), checked=[])
    del first["unlisted_material_count"]  # schema rejection; counts unknown
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, response(status="PASS", issues=warnings(1)))


def test_every_v4_message_has_a_fixed_note_and_earlier_notes_are_unchanged():
    messages = raised_messages(SRC / "research" / "critique.py", "_check_proposal")
    assert {TOO_MANY_ISSUES, ISSUE_TEXT_TOO_LONG, SEVERITY_ORDER, module.RESERVED_ID} <= messages
    assert messages <= set(CRITIC_NOTES_V4)
    validators = raised_messages(SRC / "research" / "models.py", "SearchPlanReview")
    assert validators - {"duplicate review issue IDs"} <= CRITIC_TERMINAL
    assert set(CRITIC_NOTES_V4) == set(CRITIC_NOTES) | {
        TOO_MANY_ISSUES,
        ISSUE_TEXT_TOO_LONG,
        SEVERITY_ORDER,
    }
    # v2/v3 notes keep their exact text; every v4 note pins the counts.
    for message, (category, note) in CRITIC_NOTES.items():
        assert CRITIC_NOTES_V4[message][0] == category
        assert CRITIC_NOTES_V4[message][1] != note
    for _, note in CRITIC_NOTES_V4.values():
        assert "Never lower unlisted_material_count or unlisted_warning_count" in note


# Routing of unlisted problems in the review loop


async def test_unlisted_problems_are_plan_wide_for_revision_and_recritique():
    plan = await v2_plan()
    scoped = issue(mcu_id="mcu_control", evidence_family="SCHOLARLY", severity="WARNING")
    for counts in ({"material": 1}, {"warning": 1}):
        review, _, _ = await critique(response(issues=[scoped], **counts))
        assert review.has_unlisted
        assert affected_mcus(plan, review) == plausible_mcus(plan)
        # Any changed slice: still a full critique.
        assert scoped_recritique(plan, review, plan) is None
    review, _, _ = await critique(response(status="REVISE", issues=[issue(mcu_id="mcu_control")]))
    assert not review.has_unlisted
    assert affected_mcus(plan, review) == ("mcu_control",)


async def test_scoped_recritique_refuses_a_prior_review_with_unlisted_problems():
    plan = await v2_plan()
    fixture = make_fixture()
    review, _, _ = await critique(response(issues=[issue()], material=1))
    critic = SearchPlanCritic(
        SemanticRunner(QueuedLLM({"criticize_search": response()})),
        reask=reask.StepReask(),
        critic_version="search-critic-v4",
    )
    with pytest.raises(ValueError, match="cannot carry unlisted problems"):
        await critic.review_changed(
            idea=fixture.idea,
            mcus=fixture.graph.mcus,
            applicability=plan.family_assessments,
            plan=plan,
            changed=["mcu_control"],
            prior_plan=plan,
            prior_review=review,
        )


async def test_scoped_v4_recritique_records_counts():
    plan = await v2_plan()
    fixture = make_fixture()
    prior, _, _ = await critique(response(issues=[issue(mcu_id="mcu_control")]))
    scoped = response(issues=warnings(1), warning=2) | {"prompt_version": CRITIC_SCOPED_V4_VERSION}
    provider = QueuedLLM({"criticize_search": scoped})
    critic = SearchPlanCritic(
        SemanticRunner(provider), reask=reask.StepReask(), critic_version="search-critic-v4"
    )
    review = await critic.review_changed(
        idea=fixture.idea,
        mcus=fixture.graph.mcus,
        applicability=plan.family_assessments,
        plan=plan,
        changed=["mcu_control"],
        prior_plan=plan,
        prior_review=prior,
    )
    assert instruction(provider.requests[0]) == CRITIC_SCOPED_V4
    assert review.critic_prompt_version == CRITIC_SCOPED_V4_VERSION
    assert (review.unlisted_material_count, review.unlisted_warning_count) == (0, 2)
