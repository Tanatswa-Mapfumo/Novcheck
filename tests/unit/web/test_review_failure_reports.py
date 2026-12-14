"""ADR-062 F1/F2: the web pipeline states a failed review in summary.md AND the full
report, and a run on this path never finishes without the statement."""

import json
from types import SimpleNamespace

import httpx
import pytest

from novelty_harness.research.models import SearchPlanIssue, SearchPlanReview
from novelty_harness.research.review_failure import REVIEW_FAILURE_PATH, record_review_failure
from novelty_harness.web import assessment
from novelty_harness.web.config import AlphaSettings
from tests.unit.reporting.test_ir import build_ir, compiled_shape
from tests.unit.reporting.test_ir import ir_case as _ir_case
from tests.unit.reporting.test_ir import report_case as _report_case

report_case = _report_case
ir_case = _ir_case
PERMISSION = "owner-run-11"
STATEMENT = "**The search plan failed its review.**"


@pytest.fixture(scope="module")
def report_shape(report_case, ir_case):
    return compiled_shape(build_ir(report_case, ir_case), ir_case)


async def _plan_and_failure():
    from tests.unit.research.test_strategist import build

    plan, _ = await build()
    issue = SearchPlanIssue(
        issue_id="i_terms",
        category="TERMINOLOGY_GAP",
        severity="MATERIAL",
        explanation="Historical synonyms are missing",
    )
    reviews = tuple(
        SearchPlanReview(
            review_id=f"r{i}",
            plan_hash=plan.content_hash(),
            status="BLOCKED" if i == 2 else "REVISE",
            issues=(issue,),
            critic_prompt_version="search-critic-v4",
        )
        for i in range(3)
    )
    failure = record_review_failure(plan, reviews, max_revisions=2, permission_id=PERMISSION)
    assert failure is not None
    return plan, failure


async def _run(tmp_path, monkeypatch, report, *, plan, failure, reader_fails=False):
    from tests.fixtures.phase1 import make_fixture
    from tests.unit.mcu.test_reference_understanding import ReferenceLLM

    class RecordedProvider(ReferenceLLM):
        observations = ()
        diagnostics = ()

    class AcceptedResult(SimpleNamespace):
        pass

    run_dir = tmp_path / "runs" / plan.assessment_id
    if failure is not None:
        (run_dir / "phase3").mkdir(parents=True)
        (run_dir / REVIEW_FAILURE_PATH).write_text(failure.model_dump_json())

    async def accepted(**kwargs):
        return AcceptedResult(
            run_dir=run_dir,
            record=SimpleNamespace(assessment_id=plan.assessment_id),
            report=report,
        )

    class Repository:
        def __init__(self, path):
            pass

        def load_compiled_report(self, assessment_id, *, report_id):
            return report

        def load_phase7_context(self, assessment_id, *, context_id):
            return SimpleNamespace(manifest=SimpleNamespace(research_plan=plan))

        def close(self):
            pass

    def broken_reader(*args, **kwargs):
        raise OSError("disk")

    monkeypatch.setattr(assessment, "DeepSeekProvider", lambda *a, **k: RecordedProvider())
    monkeypatch.setattr(assessment, "run_vertical_slice", accepted)
    monkeypatch.setattr(assessment, "Phase8VerticalSliceResult", AcceptedResult)
    monkeypatch.setattr(assessment, "SqlAlchemyEvidenceGraphRepository", Repository)
    if reader_fails:
        monkeypatch.setattr(assessment, "export_reader_report", broken_reader)
    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only-key",
            "password": "recorded-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
            "live_smoke_run": True,
            "max_model_calls": 33,
            "max_report_calls": 0,
            "search_review_failure_permission": PERMISSION if failure is not None else None,
        }
    )
    budget = assessment.WireBudget(tmp_path / "model-attempts.jsonl", limit=33, category="model")
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP dispatch")),
        event_hooks={"request": [budget.before_request]},
    ) as client:
        return await assessment._run_with_clients(
            make_fixture().request,
            settings=settings,
            data_dir=tmp_path,
            progress=lambda _: None,
            model_client=client,
            research_client=client,
            model_budget=budget,
        )


@pytest.mark.asyncio
async def test_summary_and_full_report_both_state_the_failed_review(
    tmp_path, monkeypatch, report_shape
):
    plan, failure = await _plan_and_failure()
    result = await _run(tmp_path, monkeypatch, report_shape, plan=plan, failure=failure)
    outputs = result.outputs
    assert {"summary.md", "md", "json", "yaml", "search-plan-review-failure.json"} <= set(outputs)
    summary = outputs["summary.md"].read_text()
    markdown = outputs["md"].read_text()
    assert summary.splitlines()[2].startswith(STATEMENT)
    assert markdown.startswith(STATEMENT)
    for text in (summary, markdown):
        assert "permission owner-run-11" in text
        assert "Historical synonyms are missing (TERMINOLOGY\\_GAP, i\\_terms)" in text
    exported = json.loads(outputs["json"].read_text())["search_plan_review_failure"]
    assert exported["plan_hash"] == failure.plan_hash
    assert [i["issue_id"] for i in exported["open_material_issues"]] == ["i_terms"]
    assert "search_plan_review_failure:" in outputs["yaml"].read_text()


@pytest.mark.asyncio
async def test_reader_failure_fails_the_job_when_a_review_failure_is_recorded(
    tmp_path, monkeypatch, report_shape
):
    plan, failure = await _plan_and_failure()
    with pytest.raises(RuntimeError, match="review failure statement"):
        await _run(
            tmp_path, monkeypatch, report_shape, plan=plan, failure=failure, reader_fails=True
        )


@pytest.mark.asyncio
async def test_without_a_record_the_full_report_has_no_statement(
    tmp_path, monkeypatch, report_shape
):
    plan, _ = await _plan_and_failure()
    result = await _run(tmp_path, monkeypatch, report_shape, plan=plan, failure=None)
    assert "search-plan-review-failure.json" not in result.outputs
    assert "failed its review" not in result.outputs["md"].read_text()
    assert "search_plan_review_failure" not in json.loads(result.outputs["json"].read_text())
    assert "failed its review" not in result.outputs["summary.md"].read_text()
