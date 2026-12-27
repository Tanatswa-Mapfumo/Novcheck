"""Immutable budget recording and actual HTTP-counter composition boundaries."""

import json

import httpx
import pytest

from novelty_harness.application.execution_budget import (
    initial_pending_work,
    partition_targets,
    plan_execution_budget,
)
from novelty_harness.ports.execution_budget import WireCallSnapshotV1
from novelty_harness.runtime.semantic.reask import NativeRejectionJournal
from novelty_harness.web import assessment
from novelty_harness.web.config import AlphaSettings
from tests.fixtures.reference_batch import reference_inputs


def fixture_plan():
    from novelty_harness.domain.mcu import MCUGraph

    idea, left, _ = reference_inputs()
    graph = MCUGraph(
        idea_id=idea.idea_id, mcus=(left.candidates[0].mcu,), provenance=idea.provenance
    )
    partition = partition_targets(tuple(m.mcu_id for m in graph.mcus))
    return plan_execution_budget(
        graph=graph,
        partition=partition,
        pending=initial_pending_work(graph, partition),
        snapshot=WireCallSnapshotV1(
            journal_id="recorded",
            prefix_digest="a" * 64,
            last_ordinal=0,
            limit=33,
            reserved_count=0,
            remaining=33,
        ),
    )


def test_execution_budget_plan_recording_is_append_only_and_idempotent(tmp_path):
    recorder = assessment.ExecutionBudgetPlanRecorder(tmp_path)
    plan = fixture_plan()
    recorder.record(plan)
    path = tmp_path / "execution-budget-plans" / (plan.plan_id + ".json")
    original = path.read_bytes()
    identity = (path.stat().st_ino, path.stat().st_mtime_ns)
    assert json.loads(original) == plan.model_dump(mode="json")
    recorder.record(plan)
    assert path.read_bytes() == original
    assert (path.stat().st_ino, path.stat().st_mtime_ns) == identity
    path.write_bytes(b"preserved-corrupt-plan")
    with pytest.raises(ValueError):
        recorder.record(plan)
    assert path.read_bytes() == b"preserved-corrupt-plan"


def test_execution_budget_recorder_preserves_symbolic_link_output(tmp_path):
    recorder = assessment.ExecutionBudgetPlanRecorder(tmp_path)
    plan = fixture_plan()
    directory = tmp_path / "execution-budget-plans"
    directory.mkdir()
    original = tmp_path / "original-plan.json"
    original.write_bytes(b"previous evidence")
    (directory / (plan.plan_id + ".json")).symlink_to(original)
    with pytest.raises(ValueError):
        recorder.record(plan)
    assert original.read_bytes() == b"previous evidence"
    assert (directory / (plan.plan_id + ".json")).is_symlink()


@pytest.mark.asyncio
async def test_reference_profile_requires_the_identified_actual_wire_hook_before_any_model_work(
    tmp_path,
):
    from tests.fixtures.phase1 import make_fixture

    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only",
            "password": "recorded-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
        }
    )
    seen = []

    def wire(request):
        seen.append(request)
        pytest.fail("unhooked reference composition dispatched model work")

    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        with pytest.raises(ValueError, match="identified.*wire|wire.*hook"):
            await assessment._run_with_clients(
                make_fixture().request,
                settings=settings,
                data_dir=tmp_path,
                progress=lambda _: None,
                model_client=client,
                research_client=client,
            )
    assert seen == []
    assert not (tmp_path / "model-attempts.jsonl").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", ["legacy-v1", "private-alpha-reference-batch-v1"])
async def test_live_entry_supplies_its_actual_shared_counter_and_hook(
    tmp_path, monkeypatch, profile
):
    from tests.fixtures.phase1 import make_fixture

    class CompositionObserved(Exception):
        pass

    original_client = httpx.AsyncClient
    wire_calls = []

    def wire(request):
        wire_calls.append(request)
        return httpx.Response(200, json={"recorded_transport_only": True})

    def client_factory(**kwargs):
        # Keep real timeout/redirect/event-hook configuration from the entry.
        return original_client(transport=httpx.MockTransport(wire), **kwargs)

    async def observe(request, *, model_budget, model_client, research_client, **kwargs):
        hooks = model_client.event_hooks["request"]
        assert len(hooks) == 1
        assert hooks[0].__self__ is model_budget
        assert hooks[0].__func__ is assessment.WireBudget.before_request
        assert model_budget.path == tmp_path / "model-attempts.jsonl"
        assert model_budget.limit == 33 and model_budget.category == "model"
        assert model_budget.snapshot().reserved_count == 0
        assert research_client.event_hooks["request"][0].__self__ is not model_budget
        await model_client.post("https://api.deepseek.com/chat/completions", json={"fixture": True})
        assert model_budget.snapshot().reserved_count == 1
        raise CompositionObserved

    monkeypatch.setattr(assessment.httpx, "AsyncClient", client_factory)
    monkeypatch.setattr(assessment, "_run_with_clients", observe)
    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only",
            "password": "recorded-owner-password",
            "execution_profile": profile,
            "max_model_calls": 33,
        }
    )
    with pytest.raises(CompositionObserved):
        await assessment.run_live_assessment(
            make_fixture().request,
            settings=settings,
            data_dir=tmp_path,
            progress=lambda _: None,
        )
    assert len(wire_calls) == 1
    assert len((tmp_path / "model-attempts.jsonl").read_text().splitlines()) == 1
    assert not (tmp_path / "runs").exists()


def test_budget_plan_recorder_preserves_a_linked_plan_directory(tmp_path):
    other = tmp_path / "retained-other-directory"
    other.mkdir()
    (tmp_path / "execution-budget-plans").symlink_to(other, target_is_directory=True)
    recorder = assessment.ExecutionBudgetPlanRecorder(tmp_path)
    with pytest.raises(ValueError):
        recorder.record(fixture_plan())
    assert list(other.iterdir()) == []
    assert (tmp_path / "execution-budget-plans").is_symlink()


@pytest.mark.parametrize("identity", ["../retained-evidence", "execbudget_" + "0" * 64])
def test_budget_plan_recorder_rejects_a_noncanonical_identity(tmp_path, identity):
    recorder = assessment.ExecutionBudgetPlanRecorder(tmp_path)
    original = tmp_path / "retained-evidence.json"
    original.write_bytes(b"previous evidence")
    changed = fixture_plan().model_copy(update={"plan_id": identity})
    with pytest.raises(ValueError):
        recorder.record(changed)
    directory = tmp_path / "execution-budget-plans"
    assert not directory.exists() or list(directory.iterdir()) == []
    assert original.read_bytes() == b"previous evidence"


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", ["legacy-v1", "private-alpha-reference-batch-v1"])
@pytest.mark.parametrize("boundary", ["understanding", "batch", "report", "budget"])
async def test_explicit_profile_composes_native_inputs_without_claiming_a_report(
    tmp_path,
    monkeypatch,
    profile,
    boundary,
):
    from tests.fixtures.phase1 import make_fixture
    from tests.unit.mcu.test_reference_understanding import ReferenceLLM

    class RecordedProvider(ReferenceLLM):
        observations = ()
        diagnostics = ()

    provider = RecordedProvider(
        intake_prompts="intake-v2" if profile == "private-alpha-reference-batch-v1" else "intake-v1"
    )
    monkeypatch.setattr(assessment, "DeepSeekProvider", lambda *args, **kwargs: provider)
    original_understanding = assessment.UnderstandingComponents
    understanding = []

    def construct(*args, **kwargs):
        actual = original_understanding(*args, **kwargs)
        understanding.append(actual)
        return actual

    monkeypatch.setattr(assessment, "UnderstandingComponents", construct)
    observed = []

    class CompositionObserved(Exception):
        pass

    async def capture(**kwargs):
        observed.append(kwargs)
        raise CompositionObserved

    # Stop at the composition boundary; this creates no adjudication/report and
    # cannot count as the separately required real HTTP/native workflow proof.
    monkeypatch.setattr(assessment, "run_vertical_slice", capture)
    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only",
            "password": "recorded-owner-password",
            "execution_profile": profile,
            "max_model_calls": 33,
            "max_report_calls": 0,
        }
    )
    budget = assessment.WireBudget(tmp_path / "model-attempts.jsonl", limit=33, category="model")
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP dispatch")),
        event_hooks={"request": [budget.before_request]},
    ) as client:
        with pytest.raises(CompositionObserved):
            await assessment._run_with_clients(
                make_fixture().request,
                settings=settings,
                data_dir=tmp_path,
                progress=lambda _: None,
                model_client=client,
                research_client=client,
                model_budget=budget,
            )
    (call,) = observed
    reference = profile == "private-alpha-reference-batch-v1"
    # ADR-056: one shared step re-ask journal on the reference profile only.
    step = call["research"].assessor.reask
    assert (step is not None) == reference
    assert call["research"].critic.reask is step
    # ADR-063: the critic is told the provider query contract on the reference profile.
    # ADR-066: and the idea-context rule (critic v6) on the reference profile only.
    assert call["research"].critic.critic_version == (
        "search-critic-v6" if reference else "search-critic-v2"
    )
    # ADR-063 fix 3: plan-wide issues are revised in one call on the reference profile.
    assert call["research"].reviser.plan_wide == reference
    # ADR-066: planner batch v4 and reviser slice v4 / plan-wide v2 on the reference
    # profile only; the product path keeps its prompts.
    assert call["research"].strategist.context_rule == reference
    assert call["research"].reviser.context_rule == reference
    assert call["phase6"].reask is step
    assert call["phase6"].verifier_prompt_version == (
        "support-verifier-v2" if reference else "support-verifier-v1"
    )
    assert call["phase6"].mapper_prompt_version == (
        "evidence-mapper-v2" if reference else "evidence-mapper-v1"
    )
    # ADR-067: only the reference profile ranks each unit's sources by fused rank.
    assert call["phase6"].source_selection_rule == (
        "unit-rrf-v1" if reference else "discovery-hash-v1"
    )
    for port in ("prosecutor_rebuttal", "defender_rebuttal", "judge"):
        assert getattr(call["phase7"], port).reask is step
    if reference:
        assert call["phase7"].batch_roles_factory.reask is step
    if reference:
        assert step.path == tmp_path / "step-recoveries.jsonl"
    # ADR-058 known property 7: the critic, the applicability assessor and Phase 6
    # (map_evidence, verify_support) take ADR-056's guarded plain schema path only
    # because their runners are not native rejection journals. Giving them one would
    # route schema rejections into an unguarded native loop.
    for port in (call["research"].critic, call["research"].assessor, call["phase6"]):
        assert not isinstance(port.runner, NativeRejectionJournal)
    # ADR-058: unit-round-robin-v1 initial screening on the reference profile only.
    assert call["adaptive_research"].initial_scheduling == (
        "unit-round-robin-v1" if reference else None
    )
    assert call["adaptive_research"].budget_limits.max_retrieved_documents == 12
    assert call["adaptive_research"].budget_limits.max_provider_calls == 24
    if boundary == "understanding":
        # Positive control: the understanding runner is the native journal.
        assert isinstance(understanding[0].runner, NativeRejectionJournal)
        assert understanding[0].runner.step_guards == reference
        assert understanding[0].reconciliation_profile == (
            "mcu-reference-plan-v1" if reference else "legacy-v1"
        )
        # ADR-071: intake-v2 on the reference profile only; the product stays on v1.
        assert understanding[0].intake_prompts == ("intake-v2" if reference else "intake-v1")
    elif boundary == "batch":
        ports = call["phase7"]
        if reference:
            assert ports.target_roles == {} and ports.batch_roles is None
            assert ports.batch_roles_factory is not None
            # The batch retry names attempt 1's rule (reference profile only).
            batch_metadata = ports.batch_roles_factory.runner().config.metadata
            assert batch_metadata["batch_recovery_note"] == "patch-v1"
            # ADR-065: the compact display selects the p7-batch-*-v3 methods, and the
            # rebuttal and judge runners select the compact display and v4 methods.
            assert batch_metadata["batch_packet_projection"] == "compact-role-display-v1"
            for port in ("prosecutor_rebuttal", "defender_rebuttal", "judge"):
                adapter = getattr(ports, port)
                assert adapter.method_set == "compact-role-display-v1"
                # ADR-083/084: their attempt 2 names attempt 1's rule and entries.
                assert (
                    adapter._runner.config.metadata["phase7_step_recovery_note"]
                    == "patch-fields-v1"
                )
                # ADR-110 (proposed): every compact runner carries drop-v1; only the
                # judge step acts on it.
                assert adapter._runner.config.metadata["phase7_judge_set_aside"] == "drop-v1"
            assert "phase7_step_recovery_note" not in batch_metadata
            assert "phase7_judge_set_aside" not in batch_metadata
            # ADR-056 review M3: first-pass roles run only through the guarded batch
            # adapters; the single-role ports fail closed if anything calls them.
            for port in (ports.prosecutor, ports.defender):
                assert isinstance(port, assessment._BatchOnlyRolePort)
                with pytest.raises(RuntimeError, match="batch path"):
                    await port.propose(None)
            assert isinstance(ports.execution_budget, assessment.ExecutionBudgetPlanRecorder)
        else:
            assert isinstance(ports.prosecutor, assessment.ProsecutionModelAdapter)
            # Without the reference profile every Phase 7 call keeps today's methods.
            for port in ("prosecutor", "defender", "prosecutor_rebuttal", "judge"):
                assert getattr(ports, port).method_set == "default"
                assert "role_packet_projection" not in getattr(ports, port)._runner.config.metadata
                assert (
                    "phase7_step_recovery_note" not in getattr(ports, port)._runner.config.metadata
                )
                assert "phase7_judge_set_aside" not in getattr(ports, port)._runner.config.metadata
            assert ports.target_roles and ports.batch_roles_factory is None
            assert ports.execution_budget is None
    elif boundary == "report":
        request = call["phase8"]
        assert request.bundle_version == ("p8-bundle-v3" if reference else "p8-bundle-v2")
        assert request.fallback_version == ("p8-fallback-v2" if reference else "p8-fallback-v1")
        assert request.options.limits.max_calls == 0
        if reference:
            assert request.ports is not None
            assert all(
                getattr(request.ports, field) is None
                for field in ["planner", "writer", "extractor", "verifier"]
            )
    else:
        plan = json.loads((tmp_path / "execution-budget-plan-v1.json").read_text())
        assert plan["partition"]["profile"] == (
            "phase7-role-batch-v1" if reference else "legacy-v1"
        )
        assert plan["partition"]["target_ids"] == list(
            assessment.graph_target_ids(call["components"].normalizer.graph)
        )
        if reference:
            stored = tmp_path / "execution-budget-plans" / (plan["plan_id"] + ".json")
            assert json.loads(stored.read_text()) == plan
            assert plan["first_pass_calls"] == 2 * len(plan["partition"]["groups"])
    assert not (tmp_path / "runs").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [OSError, ValueError, RuntimeError])
async def test_reader_export_failure_leaves_the_accepted_job_with_complete_exports(
    tmp_path, monkeypatch, caplog, failure
):
    """ADR-051: the reader report is a derived view; its failure is non-fatal."""
    from types import SimpleNamespace

    from tests.fixtures.phase1 import make_fixture
    from tests.unit.mcu.test_reference_understanding import ReferenceLLM

    class RecordedProvider(ReferenceLLM):
        observations = ()
        diagnostics = ()

    class AcceptedResult(SimpleNamespace):
        pass

    secret_marker = "IDEA-TEXT-MUST-NOT-BE-LOGGED"
    request = make_fixture().request
    request = request.model_copy(update={"input_text": request.input_text + " " + secret_marker})
    complete = {kind: tmp_path / f"report.{kind}" for kind in ("json", "yaml", "md")}
    closed = []

    async def accepted(**kwargs):
        return AcceptedResult(
            run_dir=tmp_path,
            record=SimpleNamespace(assessment_id="assessment-1"),
            report=SimpleNamespace(
                report_id="report-1", scope=SimpleNamespace(adjudication_id="p7frozen_x")
            ),
        )

    def fail_reader(*args, idea_text, **kwargs):
        raise failure(f"reader failed on {idea_text}")

    monkeypatch.setattr(assessment, "DeepSeekProvider", lambda *a, **k: RecordedProvider())
    monkeypatch.setattr(assessment, "run_vertical_slice", accepted)
    monkeypatch.setattr(assessment, "Phase8VerticalSliceResult", AcceptedResult)
    monkeypatch.setattr(
        assessment,
        "SqlAlchemyEvidenceGraphRepository",
        lambda path: SimpleNamespace(close=lambda: closed.append(path)),
    )
    monkeypatch.setattr(
        assessment,
        "export_compiled_report",
        lambda *a, **k: (complete["json"], complete["yaml"], complete["md"]),
    )
    monkeypatch.setattr(assessment, "export_reader_report", fail_reader)
    monkeypatch.setattr(assessment, "direct_match_notice", lambda *a: None)
    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only-key",
            "password": "recorded-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
            "max_model_calls": 33,
            "max_report_calls": 0,
        }
    )
    budget = assessment.WireBudget(tmp_path / "model-attempts.jsonl", limit=33, category="model")
    progress: list[str] = []
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP dispatch")),
        event_hooks={"request": [budget.before_request]},
    ) as client:
        with caplog.at_level("DEBUG", logger=assessment.__name__):
            result = await assessment._run_with_clients(
                request,
                settings=settings,
                data_dir=tmp_path,
                progress=progress.append,
                model_client=client,
                research_client=client,
                model_budget=budget,
            )
    assert result.outputs == {
        "md": complete["md"],
        "json": complete["json"],
        "yaml": complete["yaml"],
    }
    assert progress[-1] == "Short report unavailable; the full report is ready"
    assert closed == [tmp_path / assessment.GRAPH_REF]
    (record,) = [r for r in caplog.records if r.name == assessment.__name__]
    assert record.exc_info is None and record.exc_text is None
    assert failure.__name__ in record.getMessage()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [OSError, ValueError, RuntimeError])
async def test_direct_match_note_failure_still_writes_the_reader_report(
    tmp_path, monkeypatch, caplog, failure
):
    """The direct-match note is optional: if it cannot be built the reader report is
    written without it, and only the error type is logged."""
    from types import SimpleNamespace

    from tests.fixtures.phase1 import make_fixture
    from tests.unit.mcu.test_reference_understanding import ReferenceLLM

    class RecordedProvider(ReferenceLLM):
        observations = ()
        diagnostics = ()

    class AcceptedResult(SimpleNamespace):
        pass

    secret_marker = "IDEA-TEXT-MUST-NOT-BE-LOGGED"
    request = make_fixture().request
    request = request.model_copy(update={"input_text": request.input_text + " " + secret_marker})
    complete = {kind: tmp_path / f"report.{kind}" for kind in ("json", "yaml", "md")}
    closed = []

    async def accepted(**kwargs):
        return AcceptedResult(
            run_dir=tmp_path,
            record=SimpleNamespace(assessment_id="assessment-1"),
            report=SimpleNamespace(
                report_id="report-1", scope=SimpleNamespace(adjudication_id="p7frozen_x")
            ),
        )

    seen: list[object] = []

    def good_reader(*args, idea_text, direct_matches, **kwargs):
        seen.append(direct_matches)
        return tmp_path / "summary.md", tmp_path / "evidence.md"

    def fail_note(*args):
        raise failure(f"note failed on {secret_marker}")

    monkeypatch.setattr(assessment, "DeepSeekProvider", lambda *a, **k: RecordedProvider())
    monkeypatch.setattr(assessment, "run_vertical_slice", accepted)
    monkeypatch.setattr(assessment, "Phase8VerticalSliceResult", AcceptedResult)
    monkeypatch.setattr(
        assessment,
        "SqlAlchemyEvidenceGraphRepository",
        lambda path: SimpleNamespace(close=lambda: closed.append(path)),
    )
    monkeypatch.setattr(
        assessment,
        "export_compiled_report",
        lambda *a, **k: (complete["json"], complete["yaml"], complete["md"]),
    )
    monkeypatch.setattr(assessment, "export_reader_report", good_reader)
    monkeypatch.setattr(assessment, "direct_match_notice", fail_note)
    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only-key",
            "password": "recorded-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
            "max_model_calls": 33,
            "max_report_calls": 0,
        }
    )
    budget = assessment.WireBudget(tmp_path / "model-attempts.jsonl", limit=33, category="model")
    progress: list[str] = []
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP dispatch")),
        event_hooks={"request": [budget.before_request]},
    ) as client:
        with caplog.at_level("DEBUG", logger=assessment.__name__):
            result = await assessment._run_with_clients(
                request,
                settings=settings,
                data_dir=tmp_path,
                progress=progress.append,
                model_client=client,
                research_client=client,
                model_budget=budget,
            )
    assert result.outputs == {
        "md": complete["md"],
        "json": complete["json"],
        "yaml": complete["yaml"],
        "summary.md": tmp_path / "summary.md",
        "evidence.md": tmp_path / "evidence.md",
    }
    assert seen == [None]
    assert "Short report unavailable; the full report is ready" not in progress
    assert closed == [tmp_path / assessment.GRAPH_REF]
    (record,) = [r for r in caplog.records if r.name == assessment.__name__]
    assert record.exc_info is None and record.exc_text is None
    assert failure.__name__ in record.getMessage()
    assert secret_marker not in record.getMessage()
    logged = record.getMessage() + repr(vars(record))
    for forbidden in (secret_marker, "recorded-only-key", "recorded-owner-password"):
        assert forbidden not in logged


async def _phase6_composition(tmp_path, monkeypatch, settings):
    from tests.fixtures.phase1 import make_fixture
    from tests.unit.mcu.test_reference_understanding import ReferenceLLM

    class RecordedProvider(ReferenceLLM):
        observations = ()
        diagnostics = ()

    monkeypatch.setattr(
        assessment,
        "DeepSeekProvider",
        lambda *a, **k: RecordedProvider(
            intake_prompts="intake-v2"
            if settings.execution_profile == "private-alpha-reference-batch-v1"
            else "intake-v1"
        ),
    )
    observed = []

    class CompositionObserved(Exception):
        pass

    async def capture(**kwargs):
        observed.append(kwargs)
        raise CompositionObserved

    monkeypatch.setattr(assessment, "run_vertical_slice", capture)
    budget = assessment.WireBudget(
        tmp_path / "model-attempts.jsonl", limit=settings.max_model_calls, category="model"
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP dispatch")),
        event_hooks={"request": [budget.before_request]},
    ) as client:
        with pytest.raises(CompositionObserved):
            await assessment._run_with_clients(
                make_fixture().request,
                settings=settings,
                data_dir=tmp_path,
                progress=lambda _: None,
                model_client=client,
                research_client=client,
                model_budget=budget,
            )
    (call,) = observed
    return call


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", ["legacy-v1", "private-alpha-reference-batch-v1"])
async def test_phase6_source_limit_default_is_three_and_writes_no_run_settings(
    tmp_path, monkeypatch, profile
):
    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only",
            "password": "recorded-owner-password",
            "execution_profile": profile,
            "max_model_calls": 33,
            "max_report_calls": 0,
        }
    )
    call = await _phase6_composition(tmp_path, monkeypatch, settings)
    assert call["phase6"].max_sources_per_mcu == 3
    assert not (tmp_path / "run-settings.json").exists()


@pytest.mark.asyncio
async def test_per_run_phase6_source_limit_reaches_the_pipeline_and_the_job_record(
    tmp_path, monkeypatch
):
    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only",
            "password": "recorded-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
            "live_smoke_run": True,
            "max_model_calls": 33,
            "max_report_calls": 0,
            "phase6_max_sources_per_mcu": 1,
        }
    )
    call = await _phase6_composition(tmp_path, monkeypatch, settings)
    assert call["phase6"].max_sources_per_mcu == 1
    assert json.loads((tmp_path / "run-settings.json").read_text()) == {
        "phase6_max_sources_per_mcu": 1,
        "phase6_default_max_sources_per_mcu": 3,
        "source": "live-smoke per-run setting (ADR-059, tightening only)",
    }
    # Every other safety limit is unchanged.
    assert call["adaptive_research"].budget_limits.max_retrieved_documents == 12
    assert call["adaptive_research"].budget_limits.max_provider_calls == 24


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "profile,kept", [("legacy-v1", False), ("private-alpha-reference-batch-v1", True)]
)
async def test_unreadable_answers_are_journaled_on_the_reference_profile_only(
    tmp_path, monkeypatch, profile, kept
):
    """ADR-060: only the reference profile keeps an unreadable answer's text."""
    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only",
            "password": "recorded-owner-password",
            "execution_profile": profile,
            "max_model_calls": 33,
            "max_report_calls": 0,
        }
    )
    constructed = []
    from tests.unit.mcu.test_reference_understanding import ReferenceLLM

    class RecordedProvider(ReferenceLLM):
        observations = ()
        diagnostics = ()

    def capture_kwargs(*args, **kwargs):
        constructed.append(kwargs)
        return RecordedProvider(
            intake_prompts="intake-v2"
            if profile == "private-alpha-reference-batch-v1"
            else "intake-v1"
        )

    observed = []

    class CompositionObserved(Exception):
        pass

    async def capture(**kwargs):
        observed.append(kwargs)
        raise CompositionObserved

    monkeypatch.setattr(assessment, "DeepSeekProvider", capture_kwargs)
    monkeypatch.setattr(assessment, "run_vertical_slice", capture)
    budget = assessment.WireBudget(
        tmp_path / "model-attempts.jsonl", limit=settings.max_model_calls, category="model"
    )
    from tests.fixtures.phase1 import make_fixture

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP dispatch")),
        event_hooks={"request": [budget.before_request]},
    ) as client:
        with pytest.raises(CompositionObserved):
            await assessment._run_with_clients(
                make_fixture().request,
                settings=settings,
                data_dir=tmp_path,
                progress=lambda _: None,
                model_client=client,
                research_client=client,
                model_budget=budget,
            )
    (kwargs,) = constructed
    journal = kwargs["on_unreadable"]
    if kept:
        assert isinstance(journal, assessment.UnreadableAnswerJournal)
        assert journal.path == tmp_path / "model-unreadable.jsonl"
    else:
        assert journal is None
    assert not (tmp_path / "model-unreadable.jsonl").exists()
    # ADR-085: the one transport resend is on the reference profile only.
    assert kwargs["transport_retry_wait_seconds"] == (20.0 if kept else None)
