"""ADR-152: a patent note that cannot be looked up costs no run its reader report."""

from types import SimpleNamespace

import httpx
import pytest

from novelty_harness.reporting.patent_notice import PatentNotice
from novelty_harness.web import assessment
from novelty_harness.web.config import AlphaSettings
from novelty_harness.web.patents import PatentAccess, PrivateValue
from tests.fixtures.phase1 import make_fixture
from tests.unit.mcu.test_reference_understanding import ReferenceLLM


class RecordedProvider(ReferenceLLM):
    observations = ()
    diagnostics = ()


class AcceptedResult(SimpleNamespace):
    pass


@pytest.mark.asyncio
@pytest.mark.parametrize("step", [False, True])
@pytest.mark.parametrize("good_id", [False, True])
async def test_the_reader_report_is_written_without_the_note(
    tmp_path, monkeypatch, step, good_id
) -> None:
    async def accepted(**kwargs):
        # "assessment-1" is an id that no job folder can have: the folder's lookup refuses it.
        # With a good id the settings are lost, and the step's own record never was there.
        if good_id:
            (tmp_path / "run-settings.json").unlink(missing_ok=True)
        return AcceptedResult(
            run_dir=tmp_path,
            record=SimpleNamespace(assessment_id="asm_" + "1" * 32 if good_id else "assessment-1"),
            report=SimpleNamespace(
                report_id="report-1", scope=SimpleNamespace(adjudication_id="p7frozen_x")
            ),
        )

    told = []

    def reader(*args, patents, **kwargs):
        told.append(patents)
        return tmp_path / "summary.md", tmp_path / "evidence.md"

    for name, stand_in in {
        "DeepSeekProvider": lambda *a, **k: RecordedProvider(),
        "run_vertical_slice": accepted,
        "Phase8VerticalSliceResult": AcceptedResult,
        "SqlAlchemyEvidenceGraphRepository": lambda path: SimpleNamespace(close=lambda: None),
        "export_compiled_report": lambda *a, **k: (tmp_path / "j", tmp_path / "y", tmp_path / "m"),
        "export_reader_report": reader,
        "direct_match_notice": lambda *a: None,
        # Without the step not even a note that is there reaches the reader.
        **({} if step else {"load_patent_notice": lambda *a: PatentNotice(status="RAN")}),
    }.items():
        monkeypatch.setattr(assessment, name, stand_in)
    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only-key",
            "password": "recorded-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
            "max_model_calls": 33,
            "max_report_calls": 0,
            **(
                {"live_smoke_run": True, "max_targets": 8, "patent_search_requests": 4}
                if step
                else {}
            ),
        }
    )
    budget = assessment.WireBudget(tmp_path / "model-attempts.jsonl", limit=33, category="model")
    access = PatentAccess(key=PrivateValue("k"), secret=PrivateValue("s"), budget=budget)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP dispatch")),
        event_hooks={"request": [budget.before_request]},
    ) as client:
        result = await assessment._run_with_clients(
            make_fixture().request,
            settings=settings,
            data_dir=tmp_path,
            progress=lambda _: None,
            model_client=client,
            research_client=client,
            model_budget=budget,
            **({"patents": (access, client)} if step else {}),
        )
    assert {"summary.md", "evidence.md"} <= set(result.outputs)
    assert told == [PatentNotice(status="UNREADABLE") if step else None]
