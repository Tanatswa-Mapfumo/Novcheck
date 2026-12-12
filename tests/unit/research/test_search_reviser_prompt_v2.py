"""Search reviser v2 states the rules revision.py and validate_strategy enforce.

revision.py replaces the plan's intents and omissions wholesale with the proposal,
so the reviser must return the complete plan; planning.validate_strategy requires
every filter value to equal an explicit CIR constraint string exactly.
"""

import pytest
from pydantic import ValidationError

from novelty_harness.research.models import ResearchPlan, SearchPlanReview
from novelty_harness.research.prompts import REVISER, REVISER_VERSION
from novelty_harness.research.revision import RevisionProposal, SearchPlanReviser
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import RecordedLLM
from tests.fixtures.phase3 import planning_response
from tests.unit.research.test_strategist import build


def test_reviser_version_is_v2_and_stale_proposals_are_rejected():
    assert REVISER_VERSION == "search-reviser-v2"
    with pytest.raises(ValidationError):
        RevisionProposal.model_validate(
            {"prompt_version": "search-reviser-v1", "intents": [], "omissions": []}
        )


def test_reviser_instruction_states_complete_plan_and_exact_filter_rules():
    assert "complete" in REVISER and "replace" in REVISER
    assert "unchanged" in REVISER
    assert "filters" in REVISER and "exactly" in REVISER and "constraints" in REVISER


async def test_reviser_sends_the_versioned_instruction():
    plan, _ = await build()
    assert isinstance(plan, ResearchPlan)
    review = SearchPlanReview(
        review_id="review_requires_correction",
        plan_hash=plan.content_hash(),
        status="REVISE",
        issues=(),
        critic_prompt_version="search-critic-v1",
    )
    provider = RecordedLLM(
        {"revise_search": {**planning_response(), "prompt_version": REVISER_VERSION}}
    )
    fixture = make_fixture()
    await SearchPlanReviser(SemanticRunner(provider)).revise(
        idea=fixture.idea, plan=plan, review=review, mcus=fixture.graph.mcus
    )
    task, _, context, config = provider.requests[0]
    assert task == "revise_search"
    assert config.metadata["prompt_version"] == REVISER_VERSION
    assert any(block.trusted_instruction and REVISER in block.text for block in context)
