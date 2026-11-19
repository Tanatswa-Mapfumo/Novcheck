"""Metadata overlap is not missing perspective; actual native context stays bound."""

import json
from datetime import date
from pathlib import Path

import pytest

from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.domain.mcu import MCU
from novelty_harness.intake.pipeline import UnderstandingComponents
from novelty_harness.research.applicability import EvidenceFamilyApplicabilityAssessor
from novelty_harness.research.critique import SearchPlanCritic, bind_review
from novelty_harness.research.models import SearchIntent, SearchPlanReview
from novelty_harness.research.planning import PlanProposal, SearchStrategist, validate_strategy
from novelty_harness.research.query_validation import terms_add_perspective
from novelty_harness.research.revision import SearchPlanReviser
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.web.assessment import PreparedUnderstanding
from tests.fixtures.phase2 import RecordedLLM
from tests.unit.research.test_search_critique import critic_response


def recording():
    return json.loads(
        (Path(__file__).parents[2] / "fixtures/alpha_magnet_recording.json").read_text()
    )


def mcu():
    return MCU.model_validate(recording()["responses"]["criticize_mcus"]["candidates"][0]["mcu"])


def relation_query(**changes):
    return SearchIntent.model_validate(
        {
            "query_id": "qry_overlap",
            "mcu_id": mcu().mcu_id,
            "evidence_family": "SCHOLARLY",
            "query_family": "RELATIONSHIP",
            "text": "permanent magnet attracts iron magnetic force",
            "rationale": "Search the declared relationship.",
            "concepts": ["permanent magnet", "iron", "attracts", "magnetic force"],
            "relationship_terms": ["attracts", "magnetic force"],
            **changes,
        }
    )


def test_real_relation_overlap_uses_own_mcu_without_mutating_metadata():
    query, native = relation_query(), mcu()
    before = query.model_dump_json(), native.model_dump_json()
    assert terms_add_perspective(query, [], mcu=native)
    assert not terms_add_perspective(query, [])  # legacy calls stay conservative
    assert (query.model_dump_json(), native.model_dump_json()) == before


@pytest.mark.parametrize(
    "defect",
    [
        "foreign",
        "endpoint",
        "substring",
        "unresolved",
        "duplicate_feature",
        "missing_term",
    ],
)
def test_context_cannot_authorize_wrong_or_incomplete_relationship(defect):
    native, query = mcu(), relation_query()
    if defect == "foreign":
        native = native.model_copy(update={"mcu_id": "mcu_foreign"})
    elif defect == "endpoint":
        query = relation_query(text="permanent magnet attracts material magnetic force")
    elif defect == "substring":
        query = relation_query(text="permanent magnet attracts ironically magnetic force")
    elif defect == "unresolved":
        edge = native.relationships[0].model_copy(update={"subject": "missing_feature"})
        native = native.model_copy(update={"relationships": (edge,)})
    elif defect == "duplicate_feature":
        native = native.model_copy(update={"features": (*native.features, native.features[0])})
    else:
        query = relation_query(text="permanent magnet iron magnetic force")
    assert not terms_add_perspective(query, [], mcu=native)


@pytest.mark.parametrize("term", ["attracts", "attraction", "attract", "repels", "software"])
def test_usable_native_anchors_are_invariant_to_redundant_query_metadata(term):
    query = relation_query(
        text="permanent magnet iron " + term,
        concepts=["permanent magnet", "iron"],
        relationship_terms=[term],
    )
    expanded = query.model_copy(update={"concepts": (*query.concepts, term)})
    # This is lexical consistency only; contrary/extraneous terms still need
    # independent semantic criticism, not automatic semantic acceptance.
    assert terms_add_perspective(query, [], mcu=mcu())
    assert terms_add_perspective(expanded, [], mcu=mcu())


def test_all_original_recorded_relationship_rows_pass_native_anchor_consistency():
    queries = [
        SearchIntent.model_validate(q)
        for q in recording()["responses"]["plan_research"]["intents"]
        if q["query_family"] == "RELATIONSHIP"
    ]
    assert len(queries) == 9
    assert all(terms_add_perspective(q, [], mcu=mcu()) for q in queries)


@pytest.mark.parametrize("expanded", [False, True])
def test_valid_no_edge_context_retains_exact_legacy_result(expanded):
    native = mcu().model_copy(update={"features": (), "relationships": ()})
    query = relation_query(
        concepts=["permanent magnet", "iron"]
        if not expanded
        else ["permanent magnet", "iron", "attracts", "magnetic force"]
    )
    assert terms_add_perspective(query, [], mcu=native) == terms_add_perspective(query, [])
    assert terms_add_perspective(query, []) is (not expanded)


def test_historical_overlap_is_compared_to_same_branch_canonical_words():
    canonical = relation_query(
        query_family="DIRECT_CANONICAL",
        text="permanent magnet attracts iron",
        relationship_terms=[],
    )
    historical = relation_query(
        query_family="HISTORICAL_TERMINOLOGY",
        text="lodestone attracts iron",
        concepts=["lodestone", "iron"],
        historical_terms=["lodestone"],
        relationship_terms=[],
    )
    assert terms_add_perspective(historical, [canonical])
    assert not terms_add_perspective(historical, [])
    unchanged = historical.model_copy(
        update={"text": "iron attracts material", "historical_terms": ("iron",)}
    )
    assert not terms_add_perspective(unchanged, [canonical])
    foreign = canonical.model_copy(update={"mcu_id": "mcu_foreign"})
    other_family = canonical.model_copy(update={"evidence_family": "SOFTWARE"})
    assert not terms_add_perspective(historical, [foreign, other_family])


@pytest.mark.parametrize(
    "canonical_text",
    [
        '"permanent magnet" attracts "iron"',
        "permanent magnet attracts (iron)",
        "PERMANENT magnet attracts iron.",
    ],
)
@pytest.mark.parametrize("term,expected", [("iron", False), ("lodestone", True)])
def test_historical_token_punctuation_is_not_a_new_perspective(canonical_text, term, expected):
    canonical = relation_query(
        query_family="DIRECT_CANONICAL", text=canonical_text, relationship_terms=[]
    )
    historical = relation_query(
        query_family="HISTORICAL_TERMINOLOGY",
        text=term,
        concepts=[term],
        historical_terms=[term],
        relationship_terms=[],
    )
    assert terms_add_perspective(historical, [canonical]) is expected


def test_historical_no_canonical_baseline_also_normalizes_word_boundaries():
    historical = relation_query(
        query_family="HISTORICAL_TERMINOLOGY",
        text="iron",
        concepts=['"iron"'],
        historical_terms=["iron"],
        relationship_terms=[],
    )
    assert not terms_add_perspective(historical, [])


@pytest.mark.asyncio
async def test_native_planner_and_critic_reject_quoted_unchanged_historical_terms():
    from novelty_harness.research.models import ResearchPlan
    from tests.fixtures.phase1 import make_fixture
    from tests.fixtures.phase3 import applicability_response, planning_response
    from tests.unit.research.test_search_critique import critique
    from tests.unit.research.test_strategist import build

    data = planning_response()
    historical = next(q for q in data["intents"] if q["query_family"] == "HISTORICAL_TERMINOLOGY")
    for q in data["intents"]:
        if q["query_family"] == "DIRECT_CANONICAL" and (q["mcu_id"], q["evidence_family"]) == (
            historical["mcu_id"],
            historical["evidence_family"],
        ):
            q["text"] = q["text"].replace("temperature", '"temperature"')
    historical.update(
        text="temperature", concepts=["temperature"], historical_terms=["temperature"]
    )
    with pytest.raises(ValueError, match="historical queries require changed terminology"):
        await build(data)
    fixture = make_fixture()
    from novelty_harness.research.models import EvidenceFamilyAssessment

    plan = ResearchPlan(
        assessment_id="asm_quote_guard",
        as_of=fixture.idea.context.temporal_cutoff,
        mcu_ids=tuple(m.mcu_id for m in fixture.graph.mcus),
        combination_ids=tuple(c.combination_id for c in fixture.graph.combinations),
        family_assessments=tuple(
            EvidenceFamilyAssessment.model_validate(
                {k: v for k, v in row.items() if k not in {"exclusion_basis", "exclusion_support"}}
            )
            for row in applicability_response()["assessments"]
        ),
        intents=tuple(SearchIntent.model_validate(q) for q in data["intents"]),
        omissions=PlanProposal.model_validate(data).omissions,
    )
    review, _ = await critique(plan)
    assert review.status == "REVISE"
    assert any(
        i.category.value == "HISTORICAL_GAP" and i.severity == "MATERIAL" for i in review.issues
    )


async def native_case(tmp_path):
    data = recording()
    request = AssessmentRequest(
        idea_id="idea_magnet_recorded",
        input_text=data["input"],
        as_of=date.fromisoformat(data["as_of"]),
    )
    provider = RecordedLLM(data["responses"])
    prepared = await PreparedUnderstanding.prepare(
        request, components=UnderstandingComponents(SemanticRunner(provider)), failure_dir=tmp_path
    )
    idea = await prepared.normalize(request)
    applicability = await EvidenceFamilyApplicabilityAssessor(SemanticRunner(provider)).assess(
        idea=idea, mcus=prepared.graph.mcus
    )
    proposal = PlanProposal.model_validate(data["responses"]["plan_research"])
    # Construct the same rich plan header through the real native strategist.
    return prepared, idea, applicability, proposal, provider


@pytest.mark.asyncio
async def test_native_planner_reviser_critic_accept_real_recorded_overlap(tmp_path):
    prepared, idea, applicability, _, provider = await native_case(tmp_path)
    graph = prepared.graph
    plan = await SearchStrategist(SemanticRunner(provider)).build_plan(
        assessment_id="asm_recorded_overlap",
        as_of=idea.context.temporal_cutoff,
        idea=idea,
        mcus=graph.mcus,
        combinations=graph.combinations,
        applicability=applicability,
    )
    assert not plan.reviewed
    revision_data = {
        **recording()["responses"]["plan_research"],
        "prompt_version": "search-reviser-v1",
    }
    revise_review = SearchPlanReview(
        review_id="review_requires_correction",
        plan_hash=plan.content_hash(),
        status="REVISE",
        issues=(),
        critic_prompt_version="search-critic-v1",
    )
    revised = await SearchPlanReviser(
        SemanticRunner(RecordedLLM({"revise_search": revision_data}))
    ).revise(idea=idea, plan=plan, review=revise_review, mcus=graph.mcus)
    assert revised.intents == plan.intents and not revised.reviewed
    review = await SearchPlanCritic(
        SemanticRunner(RecordedLLM({"criticize_search": critic_response()}))
    ).review(idea=idea, mcus=graph.mcus, applicability=applicability, plan=revised)
    assert review.status == "PASS"
    assert bind_review(revised, review).reviewed


@pytest.mark.asyncio
@pytest.mark.parametrize("term", ["repels", "software"])
async def test_real_critic_retains_material_semantic_objections_after_lexical_pass(tmp_path, term):
    prepared, idea, applicability, _, provider = await native_case(tmp_path)
    graph = prepared.graph
    plan = await SearchStrategist(SemanticRunner(provider)).build_plan(
        assessment_id="asm_critic_semantics",
        as_of=idea.context.temporal_cutoff,
        idea=idea,
        mcus=graph.mcus,
        combinations=graph.combinations,
        applicability=applicability,
    )
    query = next(q for q in plan.intents if q.query_family.value == "RELATIONSHIP")
    changed = query.model_copy(
        update={
            "text": "permanent magnet iron " + term,
            "concepts": ("permanent magnet", "iron", term),
            "relationship_terms": (term,),
        }
    )
    plan = plan.model_copy(
        update={
            "intents": tuple(changed if q.query_id == query.query_id else q for q in plan.intents)
        }
    )
    assert terms_add_perspective(changed, [], mcu=graph.mcus[0])
    response = critic_response()
    response["issues"] = [
        {
            "issue_id": "issue_semantic",
            "category": "RELATIONSHIP_GAP",
            "severity": "MATERIAL",
            "mcu_id": query.mcu_id,
            "query_ids": [query.query_id],
            "explanation": "The supplied wording does not faithfully search the relationship.",
            "required_correction": "Use a faithful relationship query.",
        }
    ]
    review = await SearchPlanCritic(
        SemanticRunner(RecordedLLM({"criticize_search": response}))
    ).review(idea=idea, mcus=graph.mcus, applicability=applicability, plan=plan)
    assert review.status == "REVISE" and review.issues[0].severity == "MATERIAL"
    with pytest.raises(ValueError, match="only PASS"):
        bind_review(plan, review)


@pytest.mark.asyncio
@pytest.mark.parametrize("defect", ["missing", "extra", "duplicate", "unresolved"])
async def test_actual_strategy_rejects_unbound_mcu_context(tmp_path, defect):
    from novelty_harness.research.models import ResearchPlan

    prepared, idea, applicability, proposal, _ = await native_case(tmp_path)
    graph = prepared.graph
    plan = ResearchPlan(
        assessment_id="asm_context_guard",
        as_of=idea.context.temporal_cutoff,
        mcu_ids=tuple(m.mcu_id for m in graph.mcus),
        combination_ids=(),
        family_assessments=tuple(applicability),
        intents=proposal.intents,
        omissions=proposal.omissions,
    )
    contexts = list(graph.mcus)
    if defect == "missing":
        contexts = []
    elif defect == "extra":
        contexts.append(contexts[0].model_copy(update={"mcu_id": "mcu_foreign"}))
    elif defect == "duplicate":
        contexts.append(contexts[0])
    else:
        edge = contexts[0].relationships[0].model_copy(update={"object": "missing_feature"})
        contexts[0] = contexts[0].model_copy(update={"relationships": (edge,)})
    with pytest.raises(ValueError):
        validate_strategy(plan, idea, mcus=contexts)
