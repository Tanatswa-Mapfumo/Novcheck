"""Offline production composition checks; native semantics are never mocked in production."""

import httpx
import pytest

from novelty_harness.web import assessment
from novelty_harness.web.config import AlphaSettings
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import RecordedLLM, understanding_responses


@pytest.mark.asyncio
async def test_real_provider_shape_diagnostics_persist_after_native_preparation_failure(tmp_path):
    import json

    from novelty_harness.intake.normalization import GroundingError

    draft = understanding_responses()["normalize_idea"]
    draft["source_attributions"] = []
    body = {
        "model": "deepseek-v4-pro",
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(draft)}}],
    }
    settings = AlphaSettings.model_validate(
        {"DEEPSEEK_API_KEY": "private-recorded-key", "password": "test-password"}
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))
    ) as client:
        with pytest.raises(GroundingError):
            await assessment._run_with_clients(
                make_fixture().request,
                settings=settings,
                data_dir=tmp_path,
                progress=lambda _: None,
                model_client=client,
                research_client=client,
            )
    path = tmp_path / "model-diagnostics.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    results = [
        json.loads(line) for line in (tmp_path / "model-results.jsonl").read_text().splitlines()
    ]
    assert len(rows) == len(results) == 3
    assert [row["request_hash"] for row in rows] == [
        result["result"]["call"]["request_hash"] for result in results
    ]
    assert all(row["schema_version"] == 1 for row in rows)
    assert all(row["finish_reason"] == "stop" and row["outcome"] == "SUCCESS" for row in rows)
    assert all(
        row["content_characters"] > 0 and row["nonwhitespace_characters"] > 0 for row in rows
    )
    assert (path.stat().st_mode & 0o777) == 0o600
    assert "private-recorded-key" not in path.read_text()


@pytest.mark.asyncio
async def test_live_composition_supplies_real_exclusive_native_components(tmp_path, monkeypatch):
    assert hasattr(assessment, "_run_with_clients"), "live composition is missing"
    from novelty_harness.application.evidence_phase5 import Phase5EvidenceComponents
    from novelty_harness.application.evidence_phase6 import Phase6EvidenceComponents
    from novelty_harness.application.phase7_model_adapter import ProsecutionModelAdapter
    from novelty_harness.application.phase8_model_adapter import ReportModelAdapter
    from novelty_harness.application.research import Phase3ResearchComponents
    from novelty_harness.application.research_phase4 import Phase4ResearchComponents

    class RecordedDeepSeek(RecordedLLM):
        observations = ()
        diagnostics = ()

    provider = RecordedDeepSeek(understanding_responses())
    monkeypatch.setattr(assessment, "DeepSeekProvider", lambda *args, **kwargs: provider)
    request = make_fixture().request
    observed = []

    class Captured(Exception):
        pass

    async def capture(**kwargs):
        observed.append(kwargs)
        raise Captured

    monkeypatch.setattr(assessment, "run_vertical_slice", capture)
    settings = AlphaSettings.model_validate(
        {"DEEPSEEK_API_KEY": "recorded", "password": "private-test-password"}
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("network"))
    ) as client:
        with pytest.raises(Captured):
            await assessment._run_with_clients(
                request,
                settings=settings,
                data_dir=tmp_path,
                progress=lambda _: None,
                model_client=client,
                research_client=client,
            )
    (call,) = observed
    assert call["request"] == request
    assert isinstance(call["research"], Phase3ResearchComponents)
    assert isinstance(call["adaptive_research"], Phase4ResearchComponents)
    assert isinstance(call["evidence"], Phase5EvidenceComponents)
    assert isinstance(call["phase6"], Phase6EvidenceComponents)
    assert isinstance(call["phase8"].ports.writer, ReportModelAdapter)
    from novelty_harness.runtime.semantic.structured import SemanticRunner
    from novelty_harness.web.semantic import AlphaSemanticRunner

    # Adjudication/report adapters bind the original native invocation hash and
    # have their own repair policies. Extra transparent retries here break that
    # contract even if a later proposal passes its Pydantic schema.
    later_runners = [
        call["phase6"].runner,
        call["phase7"].judge._runner,
        call["phase8"].ports.writer._template,
        call["research"].strategist.runner,
        call["research"].critic.runner,
        call["research"].reviser.runner,
    ]
    later_runners.extend(role.prosecutor._runner for role in call["phase7"].target_roles.values())
    assert all(
        isinstance(runner, SemanticRunner) and not isinstance(runner, AlphaSemanticRunner)
        for runner in later_runners
    ), "alpha recovery escaped its understanding-only boundary"
    assert all(runner.config.temperature == 0 for runner in later_runners)
    assert call["research"].strategist.runner.config.metadata == {
        "deepseek_thinking": "enabled",
        "deepseek_reasoning_effort": "low",
    }
    assert all(
        runner.config.metadata.get("deepseek_thinking", "disabled") == "disabled"
        for runner in later_runners
        if runner is not call["research"].strategist.runner
    )
    assert (tmp_path / "model-diagnostics.jsonl").read_text() == ""
    components = call["components"]
    assert isinstance(components.normalizer, assessment.PreparedUnderstanding)
    assert (
        components.normalizer
        is components.sufficiency_analyzer
        is components.decomposer
        is components.reconciler
    )
    targets = {m.mcu_id for m in components.normalizer.graph.mcus} | {
        c.combination_id for c in components.normalizer.graph.combinations
    }
    roles = call["phase7"].target_roles
    assert set(roles) == targets
    assert all(isinstance(role.prosecutor, ProsecutionModelAdapter) for role in roles.values())
    assert len({id(role.prosecutor) for role in roles.values()}) == len(targets)
    with pytest.raises(TypeError):
        roles["foreign"] = next(iter(roles.values()))
    for name in (
        "fixture_continuation",
        "adaptive_fixture_continuation",
        "evidence_fixture_continuation",
        "phase6_fixture_adjudicator",
    ):
        assert call.get(name) is None
    for operation in (
        components.planner.plan,
        components.plan_reviewer.review,
        components.mapper.map,
        components.verifier.verify,
        components.adjudicator.adjudicate,
    ):
        with pytest.raises(RuntimeError, match="legacy"):
            await operation()


@pytest.mark.asyncio
async def test_wire_budget_reserves_before_dispatch_and_survives_restart(tmp_path):
    assert hasattr(assessment, "WireBudget"), "durable actual-attempt budget is missing"
    from novelty_harness.ports.retrieval_audit import BudgetExhausted

    budget = assessment.WireBudget(tmp_path / "attempts.jsonl", limit=1, category="model")
    await budget.before_request(httpx.Request("POST", "https://api.deepseek.com/chat/completions"))
    restored = assessment.WireBudget(tmp_path / "attempts.jsonl", limit=1, category="model")
    with pytest.raises(BudgetExhausted):
        await restored.before_request(
            httpx.Request("POST", "https://api.deepseek.com/chat/completions")
        )
    assert len((tmp_path / "attempts.jsonl").read_text().splitlines()) == 1


@pytest.mark.asyncio
async def test_metadata_resolver_never_fetches_or_promotes_abstract_to_full_text():
    assert hasattr(assessment, "MetadataOnlyResolver"), "limited content resolver is missing"
    from novelty_harness.ports.models import SourceRef

    ref = SourceRef(
        provider_name="openalex", provider_source_id="W123", canonical_url="http://127.0.0.1/secret"
    )
    content = await assessment.MetadataOnlyResolver().resolve(ref)
    assert content.source == ref and content.text is None
    with pytest.raises(ValueError):
        await assessment.MetadataOnlyResolver().resolve_passage(ref, "invented")


@pytest.mark.asyncio
async def test_model_budget_denial_cannot_publish_even_after_native_report_fallback(
    tmp_path, monkeypatch
):
    from novelty_harness.application.vertical_slice import Phase8VerticalSliceResult
    from novelty_harness.ports.retrieval_audit import BudgetExhausted
    from novelty_harness.providers.deepseek import DeepSeekObservation

    class RecordedDeepSeek(RecordedLLM):
        observations = ()
        diagnostics = ()

    provider = RecordedDeepSeek(understanding_responses())
    monkeypatch.setattr(assessment, "DeepSeekProvider", lambda *args, **kwargs: provider)

    async def native_fallback(**kwargs):
        # Fault injection: the report compiler is allowed deterministic prose
        # fallback. An operational global request denial must still block delivery.
        provider.observations = (
            DeepSeekObservation("recorded", None, None, None, "DEEPSEEK_CALL_BUDGET"),
        )
        return object.__new__(Phase8VerticalSliceResult)

    monkeypatch.setattr(assessment, "run_vertical_slice", native_fallback)
    monkeypatch.setattr(
        assessment,
        "export_compiled_report",
        lambda *args, **kwargs: pytest.fail("export after budget denial"),
    )
    settings = AlphaSettings.model_validate(
        {"DEEPSEEK_API_KEY": "recorded", "password": "private-test-password"}
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("network"))
    ) as client:
        with pytest.raises(BudgetExhausted):
            await assessment._run_with_clients(
                make_fixture().request,
                settings=settings,
                data_dir=tmp_path,
                progress=lambda _: None,
                model_client=client,
                research_client=client,
            )


@pytest.mark.asyncio
async def test_failed_native_grounding_preserves_response_and_safe_fault_site(
    tmp_path, monkeypatch
):
    import json

    from novelty_harness.intake.normalization import GroundingError

    class RecordedDeepSeek(RecordedLLM):
        observations = ()
        diagnostics = ()

    responses = understanding_responses()
    responses["normalize_idea"]["source_attributions"] = []
    provider = RecordedDeepSeek(responses)
    monkeypatch.setattr(assessment, "DeepSeekProvider", lambda *args, **kwargs: provider)
    settings = AlphaSettings.model_validate(
        {"DEEPSEEK_API_KEY": "recorded", "password": "private-test-password"}
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("network"))
    ) as client:
        with pytest.raises(GroundingError):
            await assessment._run_with_clients(
                make_fixture().request,
                settings=settings,
                data_dir=tmp_path,
                progress=lambda _: None,
                model_client=client,
                research_client=client,
            )
    rows = [
        json.loads(line) for line in (tmp_path / "model-results.jsonl").read_text().splitlines()
    ]
    assert len(rows) == 3
    assert rows[0]["task"] == "normalize_idea"
    assert rows[0]["result"]["data"] == responses["normalize_idea"]
    failure = json.loads((tmp_path / "preparation/preparation-failure.json").read_text())
    assert failure["stage"] == "normalize"
    assert failure["error_type"] == "GroundingError"
    assert failure["model_audits"] == 3
    assert any(frame["function"] == "validate_extractive_grounding" for frame in failure["frames"])
    assert "message" not in failure and "raw_exception" not in failure
    assert len(provider.requests) == 3


@pytest.mark.asyncio
async def test_zero_report_model_budget_uses_real_native_report_options_and_ports(
    tmp_path, monkeypatch
):
    from novelty_harness.application.phase8_model_adapter import ReportModelAdapter

    class RecordedDeepSeek(RecordedLLM):
        observations = ()
        diagnostics = ()

    provider = RecordedDeepSeek(understanding_responses())
    monkeypatch.setattr(assessment, "DeepSeekProvider", lambda *args, **kwargs: provider)
    calls = []

    class Captured(Exception):
        pass

    async def capture(**kwargs):
        calls.append(kwargs)
        raise Captured

    monkeypatch.setattr(assessment, "run_vertical_slice", capture)
    settings = AlphaSettings.model_validate(
        {"DEEPSEEK_API_KEY": "recorded", "password": "private-test-password", "max_report_calls": 0}
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("network"))
    ) as client:
        with pytest.raises(Captured):
            await assessment._run_with_clients(
                make_fixture().request,
                settings=settings,
                data_dir=tmp_path,
                progress=lambda _: None,
                model_client=client,
                research_client=client,
            )
    request = calls[0]["phase8"]
    assert request.options.limits.max_calls == 0
    assert isinstance(request.ports.writer, ReportModelAdapter)
    assert calls[0]["phase7"] is not None and calls[0]["phase6"] is not None
