"""Controlled result ownership/wiring only; these files confer no native authority."""

from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from novelty_harness.application.phase8_exports import Phase8ReportingError
from novelty_harness.application.vertical_slice import Phase8VerticalSliceResult
from novelty_harness.domain.assessment import AssessmentRecord
from novelty_harness.reporting.ir import report_id
from novelty_harness.web import assessment
from novelty_harness.web.config import AlphaSettings
from tests.fixtures.phase1 import FIXED_TIME, make_fixture
from tests.unit.reporting.test_rendering_digest import shape_report


@dataclass(frozen=True, slots=True)
class ControlledResult(Phase8VerticalSliceResult):
    # A test-only subclass supplies the proposed field on the unchanged RED
    # source; the trusted producer itself remains the separate native proof.
    export_paths: tuple[Path, Path, Path] | None = field(default=None, compare=False, repr=False)


@pytest.fixture
def handoff(tmp_path, monkeypatch):
    fixture = make_fixture()
    report = shape_report()
    report = report.model_copy(
        update={"ir": report.ir.model_copy(update={"as_of": fixture.request.as_of})}
    )
    report = report.model_copy(update={"report_id": report_id(report)})
    scope = report.scope
    record = AssessmentRecord(
        assessment_id=scope.assessment_id,
        request=fixture.request,
        stage="REPORTED",
        status="COMPLETED",
        created_at=FIXED_TIME,
        updated_at=FIXED_TIME,
    )
    run = tmp_path / "runs" / scope.assessment_id
    directory = run / "reports" / report.report_id
    directory.mkdir(parents=True)
    paths = tuple(directory / name for name in ("report.json", "report.yaml", "report.md"))
    for path in paths:
        path.write_text("controlled wiring fixture; not an accepted report\n")
    adjudication = SimpleNamespace(
        assessment_id=scope.assessment_id,
        adjudication_id=scope.adjudication_id,
        assessment_context_id=scope.assessment_context_id,
        phase6_snapshot_id=scope.phase6_snapshot_id,
    )
    result = ControlledResult(record, run, adjudication, report, None, export_paths=paths)
    world = SimpleNamespace(
        directory=tmp_path,
        request=fixture.request,
        result=result,
        paths=paths,
        export_calls=[],
        repository_opens=0,
        repository_closes=0,
        fail_inner_export=False,
        producer_returned=False,
    )

    async def prepare(*_, **__):
        return SimpleNamespace(graph=fixture.graph)

    async def produce(**_):
        if world.fail_inner_export:
            raise Phase8ReportingError("controlled inner export failure")
        world.producer_returned = True
        return world.result

    class Repository:
        def __init__(self, *_):
            world.repository_opens += 1

        def close(self):
            world.repository_closes += 1

    def duplicate_export(*args, **kwargs):
        world.export_calls.append((args, kwargs))
        return tuple(Path(str(path)) for path in paths)

    monkeypatch.setattr(assessment.PreparedUnderstanding, "prepare", prepare)
    monkeypatch.setattr(assessment, "run_vertical_slice", produce)
    monkeypatch.setattr(assessment, "SqlAlchemyEvidenceGraphRepository", Repository)
    monkeypatch.setattr(assessment, "export_compiled_report", duplicate_export)

    async def invoke(profile="private-alpha-reference-batch-v1"):
        settings = AlphaSettings.model_validate(
            {
                "DEEPSEEK_API_KEY": "recorded-only",
                "password": "controlled-owner-password",
                "execution_profile": profile,
                "max_model_calls": 33,
                "max_report_calls": 0,
            }
        )
        budget = assessment.WireBudget(
            tmp_path / "model-attempts.jsonl", limit=33, category="model"
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP dispatch")),
            event_hooks={"request": [budget.before_request]},
        ) as client:
            return await assessment._run_with_clients(
                fixture.request,
                settings=settings,
                data_dir=tmp_path,
                progress=lambda _: None,
                model_client=client,
                research_client=client,
                model_budget=budget,
            )

    world.invoke = invoke
    return world


@pytest.mark.asyncio
async def test_new_profile_returns_the_actual_inner_exports_without_a_second_export(handoff):
    result = await handoff.invoke()
    assert result.assessment_id == handoff.result.record.assessment_id
    assert result.report_id == handoff.result.report.report_id
    assert tuple(result.outputs) == ("md", "json", "yaml")
    assert result.outputs["json"] is handoff.paths[0]
    assert result.outputs["yaml"] is handoff.paths[1]
    assert result.outputs["md"] is handoff.paths[2]
    assert handoff.producer_returned
    assert handoff.export_calls == []
    assert handoff.repository_opens == handoff.repository_closes == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("available", [False, True])
async def test_legacy_keeps_its_original_fresh_export_branch(handoff, available):
    if not available:
        handoff.result = replace(handoff.result, export_paths=None)
    result = await handoff.invoke("legacy-v1")
    assert result.outputs == dict(zip(("json", "yaml", "md"), handoff.paths, strict=True))
    assert len(handoff.export_calls) == 1
    assert handoff.repository_opens == handoff.repository_closes == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "corrupt",
    [
        "missing_handoff",
        "list_handoff",
        "mixed_formats",
        "duplicate_file",
        "missing_file",
        "empty_file",
        "directory",
        "file_symlink",
        "parent_symlink",
        "runs_symlink",
        "foreign_path",
        "summary_path",
        "relative_path",
        "traversal_path",
        "wrong_run",
        "wrong_assessment",
        "wrong_adjudication",
        "wrong_context",
        "wrong_snapshot",
        "wrong_ir_scope",
        "wrong_compilation",
        "wrong_request",
        "incomplete_record",
    ],
)
async def test_new_profile_refuses_unbound_or_nonregular_handoff_without_fallback(handoff, corrupt):
    result = handoff.result
    paths = list(handoff.paths)
    scope = result.report.scope
    if corrupt == "missing_handoff":
        result = replace(result, export_paths=None)
    elif corrupt == "list_handoff":
        result = replace(result, export_paths=paths)
    elif corrupt == "mixed_formats":
        result = replace(result, export_paths=(paths[1], paths[0], paths[2]))
    elif corrupt == "duplicate_file":
        result = replace(result, export_paths=(paths[0], paths[0], paths[2]))
    elif corrupt in {"missing_file", "empty_file", "directory", "file_symlink"}:
        paths[0].unlink()
        if corrupt == "empty_file":
            paths[0].touch()
        elif corrupt == "directory":
            paths[0].mkdir()
        elif corrupt == "file_symlink":
            paths[0].symlink_to(paths[1])
    elif corrupt == "parent_symlink":
        original = paths[0].parent
        retained = original.with_name("retained-original")
        original.rename(retained)
        original.symlink_to(retained, target_is_directory=True)
    elif corrupt == "runs_symlink":
        original = handoff.directory / "runs"
        retained = handoff.directory / "retained-runs"
        original.rename(retained)
        original.symlink_to(retained, target_is_directory=True)
    elif corrupt in {"foreign_path", "summary_path", "relative_path", "traversal_path"}:
        if corrupt == "foreign_path":
            paths[0] = handoff.directory / "foreign-report.json"
            paths[0].write_text("preserved foreign evidence")
        elif corrupt == "summary_path":
            paths[0] = result.run_dir / "report.md"
            paths[0].write_text("root frozen summary is not the full JSON report")
        elif corrupt == "relative_path":
            paths[0] = paths[0].relative_to(handoff.directory)
        else:
            paths[0] = paths[0].parent / ".." / paths[0].parent.name / paths[0].name
        result = replace(result, export_paths=tuple(paths))
    elif corrupt == "wrong_run":
        result = replace(result, run_dir=handoff.directory / "foreign-run")
    elif corrupt == "wrong_assessment":
        result = replace(
            result, record=result.record.model_copy(update={"assessment_id": "asm_other"})
        )
    elif corrupt in {"wrong_adjudication", "wrong_context", "wrong_snapshot"}:
        attribute = {
            "wrong_adjudication": "adjudication_id",
            "wrong_context": "assessment_context_id",
            "wrong_snapshot": "phase6_snapshot_id",
        }[corrupt]
        result = replace(
            result,
            adjudication=SimpleNamespace(**{**vars(result.adjudication), attribute: "foreign"}),
        )
    elif corrupt == "wrong_ir_scope":
        ir = result.report.ir.model_copy(
            update={"scope": scope.model_copy(update={"assessment_id": "asm_other"})}
        )
        result = replace(result, report=result.report.model_copy(update={"ir": ir}))
    elif corrupt == "wrong_compilation":
        ir = result.report.ir.model_copy(update={"compilation_id": "foreign-compilation"})
        result = replace(result, report=result.report.model_copy(update={"ir": ir}))
    elif corrupt == "wrong_request":
        request = result.record.request.model_copy(update={"input_text": "different proposal"})
        result = replace(result, record=result.record.model_copy(update={"request": request}))
    else:
        result = replace(result, record=result.record.model_copy(update={"status": "ACTIVE"}))
    handoff.result = result
    with pytest.raises(RuntimeError, match="report|export|handoff"):
        await handoff.invoke()
    assert handoff.export_calls == []
    assert handoff.repository_opens == 0


@pytest.mark.asyncio
async def test_inner_export_failure_cannot_return_outputs_or_trigger_a_second_export(handoff):
    handoff.fail_inner_export = True
    with pytest.raises(Phase8ReportingError, match="inner export failure"):
        await handoff.invoke()
    assert not handoff.producer_returned
    assert handoff.export_calls == []
    assert handoff.repository_opens == 0


def test_default_result_construction_and_logical_equality_keep_existing_contract(handoff):
    result = handoff.result
    legacy = Phase8VerticalSliceResult(
        result.record, result.run_dir, result.adjudication, result.report, result.summary
    )
    assert legacy.export_paths is None
    with_exports = replace(legacy, export_paths=handoff.paths)
    assert legacy == with_exports
