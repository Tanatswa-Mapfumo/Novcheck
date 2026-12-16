"""Independent structural review and opt-in real understanding handoffs."""

import json
from copy import deepcopy
from importlib.util import find_spec

import pytest

from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.intake.pipeline import UnderstandingComponents
from novelty_harness.mcu.alignment import align_decompositions
from novelty_harness.mcu.reference_models import MCUSourceInventoryV1, ReconciliationConstructionV1
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.fixtures.phase1 import FIXED_TIME, make_fixture
from tests.fixtures.phase2 import RecordedLLM, understanding_responses
from tests.fixtures.reference_batch import identity_reference_plan, reference_inputs


def reference_api():
    assert find_spec("novelty_harness.mcu.reference_critic"), (
        "Independent reference review is missing"
    )
    from novelty_harness.mcu.reference_critic import reconcile_reference_decompositions

    return reconcile_reference_decompositions


def merged_fixture_plan(inventory):
    plan = identity_reference_plan(inventory)
    by_owner = {}
    for resolution in plan["resolutions"]:
        source = next(r for r in inventory.references if r.ref_id == resolution["source_ref_id"])
        group = by_owner.setdefault(source.owner_id, resolution["output_group_ids"][0])
        resolution["output_group_ids"] = [group]
    plan["groups"] = [g for g in plan["groups"] if g["group_id"] in by_owner.values()]
    return plan


def review_response(construction, *, failure=None):
    data = {
        "prompt_version": "mcu-structural-review-v3",
        "inventory_digest": construction.inventory_digest,
        "plan_digest": construction.plan_digest,
        "construction_digest": canonical_hash(construction),
        "structural_tests": [
            {
                "test_name": name,
                "mcu_ids": [c.mcu.mcu_id for c in construction.candidates],
                "passed": True,
                "severity": "INFO",
                "explanation": "Supported separate control relationships.",
                "source_support": [construction.inventory.idea.original_input],
            }
            for name in [
                "REMOVAL",
                "INDEPENDENCE",
                "RELATIONSHIP_PRESERVATION",
                "MERGE",
                "PARAPHRASE_STABILITY",
                "SPECIFICITY",
            ]
        ],
        "context_binding_reviews": [
            {
                "binding_id": b.binding_id,
                "disposition": "VALID",
                "scope": b.scope,
                "target_ids": list(b.target_ids),
                "explanation": "Literal retained scope limitation.",
                "source_support": [b.source_value],
            }
            for b in construction.context_bindings
        ],
        "unresolved_disagreements": [],
    }
    if failure is not None:
        data["structural_tests"][0].update(passed=failure, severity="MATERIAL")
    return data


class ReferenceLLM(RecordedLLM):
    def __init__(
        self, *, plan_factory=merged_fixture_plan, review_change=None, intake_prompts="intake-v2"
    ):
        super().__init__(understanding_responses())
        # ADR-071: the reference profile sends intake-v2; pass "intake-v1" for the product.
        self.intake_prompts = intake_prompts
        self.plan_factory = plan_factory
        self.review_change = review_change

    async def generate_structured(self, *, task, schema, context, config):
        blocks = {b.label: b.text for b in context}
        if task == "plan_mcu_reconciliation":
            inventory = MCUSourceInventoryV1.model_validate_json(blocks["source_inventory"])
            self.responses[task] = self.plan_factory(inventory)
        elif task == "review_mcu_structure":
            construction = ReconciliationConstructionV1.model_validate_json(blocks["construction"])
            data = review_response(construction)
            if self.review_change:
                self.review_change(data)
            self.responses[task] = data
        elif task in {"decompose_a", "decompose_b"}:
            self.responses[task]["prompt_version"] = config.metadata["prompt_version"]
        elif task in {"normalize_idea", "assess_sufficiency"}:
            # ADR-071: answer only the version this profile must instruct (same
            # contents, no part-kind unknown in this fixture); any other fails loudly.
            from tests.fixtures.reference_alpha_transport import expected_intake_version

            self.responses[task]["prompt_version"] = expected_intake_version(
                self.intake_prompts, task, config.metadata["prompt_version"]
            )
        return await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )


async def run_reference(*, provider=None, inputs=None):
    run = reference_api()
    idea, left, right = inputs or reference_inputs()
    alignment = await align_decompositions(left, right)
    provider = provider or ReferenceLLM()
    result = await run(idea, left, right, alignment, runner=SemanticRunner(provider))
    return result, provider


async def test_independent_contributions_not_merged_for_budget():
    result, provider = await run_reference()
    assert {m.statement for m in result.mcus} == {"Sensor controls relay.", "Timer controls lamp."}
    assert result.contract_kind == "mcu-reconciliation-result-v2"
    assert result.assessment_ceiling.value == "HIGH_RESOLUTION"
    assert len(result.combinations) == 1
    assert [r[0] for r in provider.requests] == ["plan_mcu_reconciliation", "review_mcu_structure"]
    assert provider.requests[-1][0] != "criticize_mcus"
    assert {b.label for b in provider.requests[-1][2]} >= {
        "reference_plan",
        "construction",
        "decomposition_a",
        "decomposition_b",
    }


async def test_relationship_bearing_configuration_is_retained():
    result, _ = await run_reference()
    sensor = next(m for m in result.mcus if m.statement == "Sensor controls relay.")
    concepts = {f.feature_id: f.concept for f in sensor.features}
    edge = sensor.relationships[0]
    assert (concepts[edge.subject], edge.relation, concepts[edge.object]) == (
        "Sensor",
        "CONTROLS",
        "relay",
    )
    assert result.combinations[0].relationships[0].relation == "ENABLES"


@pytest.mark.parametrize("passed", [False, None])
async def test_material_failure_or_unknown_caps_findings(passed):
    def change(data):
        data["structural_tests"][0].update(passed=passed, severity="MATERIAL")

    result, _ = await run_reference(provider=ReferenceLLM(review_change=change))
    assert result.assessment_ceiling.value == "EXPLORATORY"
    assert result.decomposition_stability == "MATERIAL_DISAGREEMENT"
    assert set(result.affected_mcu_ids) == {m.mcu_id for m in result.mcus}
    assert result.unresolved_disagreements


@pytest.mark.parametrize(
    "change",
    [
        "replacement",
        "missing_test",
        "duplicate_test",
        "unsupported",
        "inventory",
        "plan",
        "construction",
    ],
)
async def test_model_cannot_replace_graph_or_omit_native_review_requirements(change):
    def alter(data):
        if change == "replacement":
            data["candidates"] = []
        elif change == "missing_test":
            data["structural_tests"].pop()
        elif change == "duplicate_test":
            data["structural_tests"][-1] = data["structural_tests"][0]
        elif change == "unsupported":
            data["structural_tests"][0]["source_support"] = ["invented support"]
        else:
            data[change + "_digest"] = "foreign"

    with pytest.raises(ValueError):
        await run_reference(provider=ReferenceLLM(review_change=alter))


@pytest.mark.parametrize(
    "change",
    ["missing", "duplicate", "foreign", "unknown", "invalid", "scope", "targets", "unsupported"],
)
async def test_context_scope_review_is_exhaustive(change):
    reference_api()
    from tests.unit.mcu.test_reference_reconciliation import context_sample

    idea, inventory, plan = context_sample()

    def alter(data):
        reviews = data["context_binding_reviews"]
        if change == "missing":
            reviews.clear()
        elif change == "duplicate":
            reviews.append(deepcopy(reviews[0]))
        elif change == "foreign":
            reviews[0]["binding_id"] = "foreign"
        elif change in {"unknown", "invalid"}:
            reviews[0]["disposition"] = change.upper()
        elif change == "scope":
            reviews[0]["scope"] = "TARGET"
        elif change == "targets":
            reviews[0]["target_ids"] = ["mcu_foreign"]
        else:
            reviews[0]["source_support"] = []

    with pytest.raises(ValueError):
        await run_reference(
            inputs=(idea, inventory.left, inventory.right),
            provider=ReferenceLLM(plan_factory=lambda _: plan, review_change=alter),
        )


async def test_reconciliation_version_dispatch_preserves_old_canonical_bytes():
    reference_api()
    from novelty_harness.mcu.reference_critic import parse_reconciliation_result
    from tests.unit.mcu.test_reconciliation import run

    legacy = await run()
    assert canonical_hash(parse_reconciliation_result(legacy.model_dump_json())) == canonical_hash(
        legacy
    )
    assert "contract_kind" not in legacy.model_dump()
    result, _ = await run_reference()
    assert parse_reconciliation_result(result.model_dump_json()) == result
    bad = result.model_dump(mode="json")
    bad["contract_kind"] = "mcu-reconciliation-result-v99"
    with pytest.raises(ValueError):
        parse_reconciliation_result(json.dumps(bad))


async def test_scope_and_validation_limitations_remain_qualifiers():
    reference_api()
    provider = ReferenceLLM()
    request = make_fixture().request
    qualifier = "Only indoors."
    request = AssessmentRequest.model_validate(
        {**request.model_dump(), "input_text": request.input_text + " " + qualifier}
    )
    provider.responses["normalize_idea"]["constraints"] = [qualifier]
    provider.responses["normalize_idea"]["source_attributions"].append(
        {"field_path": "constraints.0", "supporting_excerpt": qualifier}
    )
    components = UnderstandingComponents(
        SemanticRunner(provider),
        clock=lambda: FIXED_TIME,
        reconciliation_profile="mcu-reference-plan-v1",
        intake_prompts="intake-v2",
    )
    idea = await components.normalize(request)
    await components.analyze(idea)
    candidates = await components.decompose(idea)
    graph = await components.reconcile(idea, candidates)
    result = components.result
    assert result is not None
    assert result.cir.constraints == (qualifier,)
    assert all(m.statement != qualifier for m in graph.mcus)
    assert graph.mcus == result.active_mcu_version.mcus
    assert result.active_mcu_version.source_reconciliation_hash == canonical_hash(
        result.reconciliation
    )
    assert result.reconciliation.prompt_version == "mcu-structural-review-v3"
    decompositions = [r for r in provider.requests if r[0] in {"decompose_a", "decompose_b"}]
    for _, _, blocks, _ in decompositions:
        assert {b.label for b in blocks} == {"system_instruction", "canonical_idea"}
        assert "Only indoors." in next(b.text for b in blocks if b.label == "canonical_idea")
    update = components.drain_understanding_update()
    assert {name for name, _ in update.artifacts} >= {
        "mcu_source_inventory_v1.json",
        "mcu_reconciliation_plan_v1.json",
        "mcu_reconciliation_construction_v1.json",
        "mcu_structural_review_v2.json",
    }
    assert update.finalized_idea == result.cir


async def test_failed_plan_preserves_actual_partial_artifacts_without_version_publication():
    reference_api()

    def bad_plan(inventory):
        plan = merged_fixture_plan(inventory)
        plan["inventory_id"] = "foreign"
        return plan

    components = UnderstandingComponents(
        SemanticRunner(ReferenceLLM(plan_factory=bad_plan)),
        reconciliation_profile="mcu-reference-plan-v1",
        intake_prompts="intake-v2",
    )
    idea = await components.normalize(make_fixture().request)
    await components.analyze(idea)
    candidates = await components.decompose(idea)
    with pytest.raises(ValueError):
        await components.reconcile(idea, candidates)
    update = components.drain_understanding_update()
    assert components.result is None
    assert update.finalized_idea is None
    names = {name for name, _ in update.artifacts}
    assert {"mcu_source_inventory_v1.json", "mcu_reconciliation_plan_v1.json"} <= names
    assert "mcu_version.json" not in names


async def test_finalized_graph_is_checked_after_version_creation(monkeypatch):
    reference_api()
    from novelty_harness.intake import pipeline

    original = pipeline.create_mcu_version

    def corrupt_after_native_creation(**kwargs):
        version = original(**kwargs)
        first = version.mcus[0].model_copy(update={"features": version.mcus[0].features[1:]})
        return version.model_copy(update={"mcus": (first, *version.mcus[1:])})

    monkeypatch.setattr(pipeline, "create_mcu_version", corrupt_after_native_creation)
    components = UnderstandingComponents(
        SemanticRunner(ReferenceLLM()),
        reconciliation_profile="mcu-reference-plan-v1",
        intake_prompts="intake-v2",
    )
    idea = await components.normalize(make_fixture().request)
    await components.analyze(idea)
    candidates = await components.decompose(idea)
    with pytest.raises(ValueError, match="realized graph"):
        await components.reconcile(idea, candidates)
    assert components.result is None


async def test_alpha_recovery_uses_opt_in_v2_decomposition_identity(tmp_path):
    reference_api()
    import re

    from novelty_harness.web.semantic import AlphaSemanticRunner

    class IdentityLLM(ReferenceLLM):
        def __init__(self):
            super().__init__()
            self.a_attempts = 0

        async def generate_structured(self, *, task, schema, context, config):
            if task not in {"decompose_a", "decompose_b"}:
                return await super().generate_structured(
                    task=task, schema=schema, context=context, config=config
                )
            self.requests.append((task, schema, tuple(context), config))
            instruction = context[0].text
            version = re.search(r"prompt_version=([^; .]+)", instruction).group(1)
            data = deepcopy(self.responses[task])
            data["prompt_version"] = version
            if task == "decompose_a":
                self.a_attempts += 1
                if self.a_attempts == 1:
                    data["candidates"][0]["mcu"]["mechanism"] = "unsupported invented mechanism"
            return self.result(data)

    provider = IdentityLLM()
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path)
    components = UnderstandingComponents(
        runner, reconciliation_profile="mcu-reference-plan-v1", intake_prompts="intake-v2"
    )
    idea = await components.normalize(make_fixture().request)
    await components.analyze(idea)
    await components.decompose(idea)
    assert components.decomposition_a.prompt_version == "decomposition-a-v2"
    assert components.decomposition_b.prompt_version == "decomposition-b-v2"
    assert provider.a_attempts == 2
    rows = [
        json.loads(line) for line in (tmp_path / "recovery-attempts.jsonl").read_text().splitlines()
    ]
    assert len(rows) == 1 and rows[0]["task"] == "decompose_a"
    assert rows[0]["will_retry"] is True


async def test_valid_context_scope_review_retains_real_fact_and_feature():
    reference_api()
    from tests.unit.mcu.test_reference_reconciliation import context_sample

    idea, inventory, plan = context_sample()
    result, _ = await run_reference(
        inputs=(idea, inventory.left, inventory.right),
        provider=ReferenceLLM(plan_factory=lambda _: plan),
    )
    assert result.context_bindings[0].source_value == "Only indoors."
    assert any(f.concept == "indoors" for m in result.mcus for f in m.features)
    assert len(result.source_audits) == 2


async def test_context_review_support_must_quote_the_retained_fact():
    reference_api()
    from tests.unit.mcu.test_reference_reconciliation import context_sample

    idea, inventory, plan = context_sample()

    def unrelated_literal(data):
        data["context_binding_reviews"][0]["source_support"] = ["Sensor controls relay."]

    with pytest.raises(ValueError, match="context|support"):
        await run_reference(
            inputs=(idea, inventory.left, inventory.right),
            provider=ReferenceLLM(plan_factory=lambda _: plan, review_change=unrelated_literal),
        )
