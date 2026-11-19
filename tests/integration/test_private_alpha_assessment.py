"""Offline production composition checks; native semantics are never mocked in production."""

import httpx
import pytest

from novelty_harness.web import assessment
from novelty_harness.web.config import AlphaSettings
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import RecordedLLM, understanding_responses


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "research_only", [True, False], ids=["research-preflight", "full-native-report"]
)
async def test_recorded_production_workflow_freezes_accepts_reloads_and_exports(
    tmp_path, monkeypatch, research_only
):
    import json
    import re
    from datetime import date
    from pathlib import Path

    import yaml

    from novelty_harness.application.evidence_phase5 import GRAPH_REF
    from novelty_harness.domain.assessment import AssessmentRequest
    from novelty_harness.evidence.graph.sqlalchemy_repository import (
        SqlAlchemyEvidenceGraphRepository,
    )
    from tests.unit.research.test_search_critique import critic_response

    recorded = json.loads(
        (Path(__file__).parents[1] / "fixtures/alpha_magnet_recording.json").read_text()
    )
    tasks, urls = [], []

    def wire(request):
        urls.append(str(request.url))
        if request.url.host == "api.openalex.org":
            return httpx.Response(
                200, json={"meta": {"count": 0, "next_cursor": None}, "results": []}
            )
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"status": "ok", "message": {"items": []}})
        assert str(request.url) == "https://api.deepseek.com/chat/completions"
        payload = json.loads(request.content)
        task = re.search(r"Task: ([^\n]+)\nJSON schema:", payload["messages"][0]["content"]).group(
            1
        )
        tasks.append(task)
        if task in recorded["responses"]:
            response = recorded["responses"][task]
        elif task == "criticize_search":
            response = critic_response()
        elif task in {"phase7_prosecutor", "phase7_defender", "phase7_judge"}:
            blocks = {
                b["label"]: json.loads(b["text"])
                for b in json.loads(payload["messages"][1]["content"])
            }
            packet = blocks["case_packet"]
            target_id = blocks.get("selected_target", packet["phase6_view"]["targets"][0])[
                "target_id"
            ]
            scope = {
                k: packet[k]
                for k in ("assessment_id", "assessment_context_id", "phase6_snapshot_id")
            }
            scope["target_id"] = target_id
            if task == "phase7_prosecutor":
                response = {**scope, "case_id": "p7pro_recorded_" + target_id, "challenges": []}
            elif task == "phase7_defender":
                response = {**scope, "case_id": "p7def_recorded_" + target_id, "points": []}
            else:
                response = {
                    **scope,
                    "finding_id": "p7judge_recorded_" + target_id,
                    "uncertain_challenge_ids": [
                        x["argument"]["argument_id"] for x in blocks["blinded_arguments"]
                    ],
                    "proposed_gate_c": "UNASSESSABLE",
                    "proposed_gate_d": "UNRESOLVED",
                    "reason": "Recorded empty evidence supports no stronger conclusion.",
                }
        else:
            pytest.fail("Unexpected production model task: " + task)
        return httpx.Response(
            200,
            json={
                "id": "recorded-workflow-" + str(len(tasks)),
                "model": "deepseek-v4-pro",
                "choices": [
                    {"finish_reason": "stop", "message": {"content": json.dumps(response)}}
                ],
            },
        )

    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only-key",
            "password": "recorded-test-password",
            "model": "deepseek-v4-pro",
            "max_report_calls": 0,
            "max_model_calls": 43,
            "max_output_tokens": 32768,
        }
    )
    request = AssessmentRequest(
        idea_id="idea_workflow_recorded",
        input_text=recorded["input"],
        as_of=date.fromisoformat(recorded["as_of"]),
    )
    stages = []
    research_results = []

    class ResearchPreflightComplete(Exception):
        pass

    if research_only:
        from novelty_harness.domain.assessment import AssessmentRecord
        from novelty_harness.domain.base import utc_now
        from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
        from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink

        async def preflight(**kwargs):
            actual_request = kwargs["request"]
            prepared = kwargs["components"].normalizer
            idea = await prepared.normalize(actual_request)
            prepared.drain_understanding_update()
            await prepared.analyze(idea)
            prepared.drain_understanding_update()
            candidates = await prepared.decompose(idea)
            prepared.drain_understanding_update()
            graph = await prepared.reconcile(idea, candidates)
            final_update = prepared.drain_understanding_update()
            idea = final_update.finalized_idea or idea
            assert kwargs.get("fixture_continuation") is None
            writer = RunArtifactWriter(tmp_path / "research-preflight")
            sink = InMemoryTraceSink()
            record = AssessmentRecord(
                assessment_id="asm_research_preflight",
                request=actual_request,
                created_at=utc_now(),
                updated_at=utc_now(),
            )
            prepared_research = await kwargs["research"].prepare(
                assessment_id=record.assessment_id, idea=idea, graph=graph, writer=writer
            )
            result = await kwargs["adaptive_research"].execute(
                assessment=record,
                mcus=graph.mcus,
                plan=prepared_research.plan,
                trace_sink=sink,
                writer=writer,
            )
            research_results.append(result)
            raise ResearchPreflightComplete

        monkeypatch.setattr(assessment, "run_vertical_slice", preflight)
    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        if research_only:
            with pytest.raises(ResearchPreflightComplete):
                await assessment._run_with_clients(
                    request,
                    settings=settings,
                    data_dir=tmp_path,
                    progress=stages.append,
                    model_client=client,
                    research_client=client,
                )
        else:
            result = await assessment._run_with_clients(
                request,
                settings=settings,
                data_dir=tmp_path,
                progress=stages.append,
                model_client=client,
                research_client=client,
            )
    if research_only:
        assert any("api.openalex.org" in url for url in urls)
        (researched,) = research_results
        assert 0 < researched.budget_usage.provider_calls <= 24
        assert researched.budget_usage.retrieved_documents == 0
        assert researched.budget_usage.full_text_fetches == 0
        assert researched.budget_usage.deep_search_rounds <= 1
        assert (
            len([url for url in urls if "api.deepseek.com" not in url])
            == researched.budget_usage.provider_calls
        )
        return  # Deliberately research-only; the separate case proves native reporting.
    assert set(result.outputs) == {"md", "json", "yaml"}
    exported = json.loads(result.outputs["json"].read_text())
    assert yaml.safe_load(result.outputs["yaml"].read_text()) == exported
    assert [s["question_id"] for s in exported["ir"]["sections"]] == list(range(1, 10))
    assert exported["ir"]["overall_finding"]["verdict"] == "UNASSESSABLE"
    assert exported["ir"]["report_limitations"]
    markdown = result.outputs["md"].read_text()
    assert all(s["question_label"] in markdown for s in exported["ir"]["sections"])
    run_dir = tmp_path / "runs" / result.assessment_id
    assert json.loads((run_dir / "request.json").read_text())["input_text"] == recorded["input"]
    repo = SqlAlchemyEvidenceGraphRepository(run_dir / GRAPH_REF)
    try:
        accepted = repo.load_compiled_report(result.assessment_id, report_id=result.report_id)
        assert accepted.report_id == result.report_id
        frozen = repo.load_frozen_adjudication(
            result.assessment_id, adjudication_id=accepted.scope.adjudication_id
        )
        assert frozen.overall_finding.verdict.value == "UNASSESSABLE"
    finally:
        repo.close()
    assert "phase7_prosecutor" in tasks and "phase7_defender" in tasks
    assert any("api.openalex.org" in url for url in urls)
    assert all(not task.startswith("phase8-") for task in tasks)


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
