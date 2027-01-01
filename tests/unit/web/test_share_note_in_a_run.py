"""ADR-159: a share that cannot be worked out costs no run its reader report."""

from types import SimpleNamespace

import httpx
import pytest

from novelty_harness.reporting.search_share_notice import SearchShareNotice
from novelty_harness.web import assessment
from novelty_harness.web.config import AlphaSettings
from tests.fixtures.phase1 import make_fixture
from tests.unit.mcu.test_reference_understanding import ReferenceLLM


class RecordedProvider(ReferenceLLM):
    observations = ()
    diagnostics = ()


class AcceptedResult(SimpleNamespace):
    pass


@pytest.mark.asyncio
@pytest.mark.parametrize("step", [False, True])
async def test_the_reader_report_is_written_without_it(tmp_path, monkeypatch, step) -> None:
    async def accepted(**kwargs):
        return AcceptedResult(
            run_dir=tmp_path,
            record=SimpleNamespace(assessment_id="asm_" + "1" * 32),
            report=SimpleNamespace(
                report_id="report-1",
                scope=SimpleNamespace(
                    adjudication_id="p7frozen_x",
                    # Without the setting there is no lookup, so nothing may ask for it.
                    **({"assessment_context_id": "p7ctx_x"} if step else {}),
                ),
            ),
        )

    told = []

    def reader(*args, search_share, **kwargs):
        told.append(search_share)
        return tmp_path / "summary.md", tmp_path / "evidence.md"

    for name, stand_in in {
        "DeepSeekProvider": lambda *a, **k: RecordedProvider(),
        "run_vertical_slice": accepted,
        "Phase8VerticalSliceResult": AcceptedResult,
        "SqlAlchemyEvidenceGraphRepository": lambda path: SimpleNamespace(close=lambda: None),
        "export_compiled_report": lambda *a, **k: (tmp_path / "j", tmp_path / "y", tmp_path / "m"),
        "export_reader_report": reader,
        "direct_match_notice": lambda *a: None,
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
                {"live_smoke_run": True, "openalex_first": True, "guaranteed_searches": 2}
                if step
                else {}
            ),
        }
    )
    budget = assessment.WireBudget(tmp_path / "model-attempts.jsonl", limit=33, category="model")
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
        )
    assert {"summary.md", "evidence.md"} <= set(result.outputs)
    assert told == [SearchShareNotice() if step else None]
