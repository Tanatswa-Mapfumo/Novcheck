"""ADR-113: the recorded reference workflow as a live smoke run with the finish check.
It is refused, or ends as the owner's probe asks, right after decomposition: no search,
no planning call, nothing after Phase 2. Mock transport only; no network, no credential."""

import asyncio
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from novelty_harness.application.execution_budget import (
    AssessmentCannotFinish,
    AssessmentStoppedAfterDecomposition,
)
from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.web.assessment import run_live_assessment
from novelty_harness.web.config import AlphaSettings
from tests.fixtures.reference_alpha_transport import ReferenceHTTPRecording

AS_OF = date(2026, 11, 29)
AFTER_DECOMPOSITION = {"assess_families", "plan_research", "criticize_search", "map_evidence"}


def _run(directory: Path, **finish: Any) -> tuple[BaseException | None, list[str]]:
    recording = ReferenceHTTPRecording()
    tasks: list[str] = []
    original = httpx.AsyncClient

    def transport(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.deepseek.com":
            text = json.loads(request.content)["messages"][0]["content"]
            found = re.search(r"Task: ([^\n]+)\nJSON schema:", text)
            tasks.append(found.group(1) if found else "unknown")
        else:
            tasks.append("search")
        return recording(request)

    def clients(**kwargs: Any) -> httpx.AsyncClient:
        return original(transport=httpx.MockTransport(transport), **kwargs)

    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only-key",
            "password": "recorded-only-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
            "model": "deepseek-v4-pro",
            "max_model_calls": 75,
            "max_report_calls": 0,
            "max_output_tokens": 32768,
            "live_smoke_run": True,
            "stop_after_freeze": True,
            **finish,
        }
    )
    request = AssessmentRequest(
        idea_id="idea_reference_alpha", input_text=recording.input_text, as_of=AS_OF
    )
    directory.mkdir(parents=True)
    raised: BaseException | None = None
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "AsyncClient", clients)
        try:
            asyncio.run(
                run_live_assessment(
                    request, settings=settings, data_dir=directory, progress=lambda _s: None
                )
            )
        except BaseException as error:  # noqa: BLE001 - the test inspects what ended it
            raised = error
    return raised, tasks


def test_a_run_above_its_maximum_of_targets_is_refused_after_decomposition(
    tmp_path: Path,
) -> None:
    raised, tasks = _run(tmp_path / "job", max_targets=1)
    assert isinstance(raised, AssessmentCannotFinish), raised
    assert "TARGETS_ABOVE_MAXIMUM" in raised.check.refusals
    assert not AFTER_DECOMPOSITION & set(tasks) and "search" not in tasks
    record = json.loads((tmp_path / "job" / "finish-check-v1.json").read_text())
    assert record["refusals"] == list(raised.check.refusals)
    assert record["targets"] > 1
    assert "part_scope" not in record  # decomposition scope "original" in this record


def test_the_probe_ends_after_decomposition(tmp_path: Path) -> None:
    raised, tasks = _run(
        tmp_path / "job",
        max_targets=8,
        assumed_input_tokens_per_call=270_000,
        stop_after_decomposition=True,
        probe_full_run_calls=75,
    )
    assert isinstance(raised, AssessmentStoppedAfterDecomposition), raised
    assert raised.check.refusals == ()
    assert raised.code == "ASSESSMENT_STOPPED_AFTER_DECOMPOSITION"
    assert not AFTER_DECOMPOSITION & set(tasks) and "search" not in tasks
    assert tasks and tasks[0] == "normalize_idea"


def test_a_probe_with_a_small_cap_is_judged_against_its_full_run_cap(tmp_path: Path) -> None:
    probe = {
        "max_targets": 8,
        "assumed_input_tokens_per_call": 270_000,
        "stop_after_decomposition": True,
        "max_model_calls": 15,
    }
    raised, tasks = _run(tmp_path / "probe", **probe, probe_full_run_calls=75)
    assert isinstance(raised, AssessmentStoppedAfterDecomposition), raised
    used = len([t for t in tasks if t != "search"])
    assert raised.check.remaining_calls == 75 - used
    assert not AFTER_DECOMPOSITION & set(tasks)
    # The same probe judged against a full run too small to finish is refused.
    raised, _ = _run(tmp_path / "small", **probe, probe_full_run_calls=used + 1)
    assert isinstance(raised, AssessmentCannotFinish), raised
    assert raised.check.refusals == ("FINISH_FLOOR_ABOVE_CALLS_LEFT",)


def test_settings_bind_the_finish_check_to_a_marked_live_smoke_run() -> None:
    base = {
        "DEEPSEEK_API_KEY": "recorded-only-key",
        "password": "recorded-only-owner-password",
        "execution_profile": "private-alpha-reference-batch-v1",
    }
    with pytest.raises(ValueError, match="finish check requires"):
        AlphaSettings.model_validate({**base, "max_targets": 8})
    with pytest.raises(ValueError, match="needs the finish check's maximum"):
        AlphaSettings.model_validate(
            {**base, "live_smoke_run": True, "stop_after_decomposition": True}
        )
    with pytest.raises(ValueError, match="go together"):
        AlphaSettings.model_validate(
            {**base, "live_smoke_run": True, "max_targets": 8, "stop_after_decomposition": True}
        )
