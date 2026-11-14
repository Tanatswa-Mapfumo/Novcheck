"""Prepared native understanding preserves stage/audit identity without model replay."""

import importlib.util
import json

import pytest

from novelty_harness.application.understanding import UnderstandingUpdate
from novelty_harness.intake.pipeline import UnderstandingComponents
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import FIXED_TIME, make_fixture
from tests.fixtures.phase2 import RecordedLLM, understanding_responses


def prepared_type():
    assert importlib.util.find_spec("novelty_harness.web.assessment") is not None, (
        "The approved live assessment composition is not implemented"
    )
    from novelty_harness.web.assessment import PreparedUnderstanding

    return PreparedUnderstanding


def actual_components(responses=None):
    provider = RecordedLLM(responses if responses is not None else understanding_responses())
    return provider, UnderstandingComponents(SemanticRunner(provider), clock=lambda: FIXED_TIME)


async def collect_original(request):
    _, native = actual_components()
    idea = await native.normalize(request)
    first = native.drain_understanding_update()
    sufficiency = await native.analyze(idea)
    second = native.drain_understanding_update()
    candidates = await native.decompose(idea)
    third = native.drain_understanding_update()
    graph = await native.reconcile(idea, candidates)
    fourth = native.drain_understanding_update()
    return (idea, sufficiency, candidates, graph), (first, second, third, fourth)


@pytest.mark.asyncio
async def test_preparation_preserves_every_native_stage_update_and_never_repeats_calls(tmp_path):
    implementation = prepared_type()
    request = make_fixture().request
    originals, updates = await collect_original(request)
    provider, native = actual_components()
    prepared = await implementation.prepare(request, components=native, failure_dir=tmp_path)
    requests = list(provider.requests)
    assert prepared.graph == originals[3]
    idea = await prepared.normalize(request)
    assert idea == originals[0] and prepared.drain_understanding_update() == updates[0]
    assert await prepared.analyze(idea) == originals[1]
    assert prepared.drain_understanding_update() == updates[1]
    candidates = await prepared.decompose(idea)
    assert candidates == originals[2] and prepared.drain_understanding_update() == updates[2]
    assert await prepared.reconcile(idea, candidates) == originals[3]
    assert prepared.drain_understanding_update() == updates[3]
    assert updates[3].finalized_idea is not None
    assert updates[3].assessment_ceiling is not None
    assert sum(len(update.calls) for update in updates) == len(native.runner.audits)
    assert prepared.drain_understanding_update() == UnderstandingUpdate()
    assert provider.requests == requests
    with pytest.raises(ValueError):
        await prepared.normalize(request)


@pytest.mark.asyncio
@pytest.mark.parametrize("substitution", ["request", "idea", "candidates", "order", "undrained"])
async def test_prepared_values_cannot_be_substituted_or_used_out_of_sequence(
    tmp_path, substitution
):
    implementation = prepared_type()
    request = make_fixture().request
    _, native = actual_components()
    prepared = await implementation.prepare(request, components=native, failure_dir=tmp_path)
    with pytest.raises(ValueError):
        if substitution == "request":
            await prepared.normalize(request.model_copy(update={"input_text": "another idea"}))
        elif substitution == "order":
            await prepared.reconcile(prepared.graph, ())
        else:
            idea = await prepared.normalize(request)
            if substitution == "undrained":
                await prepared.analyze(idea)
                return
            prepared.drain_understanding_update()
            if substitution == "idea":
                await prepared.analyze(idea.model_copy(update={"original_input": "different"}))
            else:
                await prepared.analyze(idea)
                prepared.drain_understanding_update()
                candidates = await prepared.decompose(idea)
                prepared.drain_understanding_update()
                await prepared.reconcile(idea, tuple(reversed(candidates)))


@pytest.mark.asyncio
async def test_preparation_failure_preserves_actual_call_audit_without_success(tmp_path):
    implementation = prepared_type()
    request = make_fixture().request
    provider, native = actual_components({"normalize_idea": {}})
    with pytest.raises(ValueError):
        await implementation.prepare(request, components=native, failure_dir=tmp_path)
    rows = [
        json.loads(line) for line in (tmp_path / "semantic_calls.jsonl").read_text().splitlines()
    ]
    assert rows == [audit.model_dump(mode="json") for audit in native.runner.audits]
    assert len(rows) == len(provider.requests) == 1
    assert rows[0]["validation_state"] == "INVALID"
    assert json.loads((tmp_path / "request.json").read_text()) == request.model_dump(mode="json")
    assert not (tmp_path / "prepared-success.json").exists()
