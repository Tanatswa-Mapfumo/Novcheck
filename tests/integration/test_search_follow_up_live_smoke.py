"""ADR-150: the recorded reference workflow as a live smoke run with a follow-up round.
Mock transport only; no network, no credential."""

import asyncio
import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from novelty_harness.application.execution_budget import FinishCheck, calls_to_spare
from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.web.assessment import run_live_assessment
from novelty_harness.web.config import AlphaSettings
from tests.fixtures.reference_alpha_transport import ReferenceHTTPRecording

AS_OF = date(2026, 11, 29)
BASE = {
    "DEEPSEEK_API_KEY": "recorded-only-key",
    "password": "recorded-only-owner-password",
    "execution_profile": "private-alpha-reference-batch-v1",
}
RUN = {
    **BASE,
    "model": "deepseek-v4-pro",
    "max_model_calls": 75,
    "max_report_calls": 0,
    "max_output_tokens": 32768,
    "live_smoke_run": True,
    "stop_after_freeze": True,
    "max_targets": 8,
}


def respond(recording: ReferenceHTTPRecording, request: httpx.Request) -> httpx.Response:
    """The recorded services, and an answer to the follow-up question."""
    if request.url.host == "api.openalex.org" and "zebra" in str(request.url.params):
        response = recording(request)
        data = json.loads(response.content)
        data["results"][0] |= {"id": "https://openalex.org/W777", "doi": None}
        return httpx.Response(200, json=data)
    if request.url.host == "api.deepseek.com":
        payload = json.loads(request.content)
        if "Task: search_follow_up\n" in payload["messages"][0]["content"]:
            recording.tasks.append("search_follow_up")
            blocks = {
                b["label"]: json.loads(b["text"])
                for b in json.loads(payload["messages"][1]["content"])
            }
            answer = {
                "prompt_version": "search-follow-up-v1",
                "targets": [
                    {
                        "target_id": t["target_id"],
                        "uncovered_feature_ids": [],
                        "field_terms": [],
                        "queries": [f"zebra control number {i}"],
                    }
                    for i, t in enumerate(blocks["targets"])
                ],
            }
            return httpx.Response(
                200,
                json={
                    "id": "follow-up",
                    "model": "deepseek-v4-pro",
                    "choices": [
                        {"finish_reason": "stop", "message": {"content": json.dumps(answer)}}
                    ],
                },
            )
    return recording(request)


def execute(directory: Path, **extra):
    recording = ReferenceHTTPRecording()
    original = httpx.AsyncClient

    def transport(request: httpx.Request) -> httpx.Response:
        return respond(recording, request)

    directory.mkdir(parents=True)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            httpx,
            "AsyncClient",
            lambda **kwargs: original(transport=httpx.MockTransport(transport), **kwargs),
        )
        result = asyncio.run(
            run_live_assessment(
                AssessmentRequest(
                    idea_id="idea_reference_alpha", input_text=recording.input_text, as_of=AS_OF
                ),
                settings=AlphaSettings.model_validate({**RUN, **extra}),
                data_dir=directory,
                progress=lambda _stage: None,
            )
        )
    return result, recording


def test_a_run_with_the_round_reaches_the_freeze(tmp_path: Path) -> None:
    result, recording = execute(
        tmp_path / "job",
        search_follow_up_requests=16,
        copy_with_text=True,
        search_max_documents=36,
        search_page_floor=3,
    )
    assert set(result.outputs) == {"frozen"}
    assert recording.tasks.count("search_follow_up") == 1
    record = json.loads(next((tmp_path / "job").rglob("phase4/follow_up.json")).read_text())
    assert record["status"] == "RAN" and record["reason"] is None
    assert record["requests"] == len(record["queries"]) >= 2
    assert "W777" in " ".join(record["added_sources"])
    settings = json.loads((tmp_path / "job" / "run-settings.json").read_text())
    assert settings["copy_with_text"] is True
    assert settings["search_follow_up"] == "follow-up-v1"
    assert settings["search_follow_up_requests"] == 16


def test_without_the_setting_nothing_is_asked_or_written(tmp_path: Path) -> None:
    _, recording = execute(tmp_path / "job")
    assert "search_follow_up" not in recording.tasks
    assert not list((tmp_path / "job").rglob("phase4/follow_up.json"))
    recorded = (tmp_path / "job" / "run-settings.json").read_text()
    assert "follow_up" not in recorded and "copy_with_text" not in recorded


def test_the_calls_the_finish_needs_are_set_aside() -> None:
    check = FinishCheck(
        parts=3, targets=4, max_targets=8, known_calls=20, planning_revisions=1,
        phase6_calls=6, rebuttal_calls=2, judge_calls=8, finish_floor=37, remaining_calls=50,
        expected_phase7_input_tokens=1, assumed_input_tokens_per_call=None, refusals=(),
    )  # fmt: skip

    class Snapshot:
        remaining = 23

    # 6 for Phase 6, two first passes for each of 2 groups, 2 rebuttals, 8 judge calls,
    # and one more in five (4) for re-asks.
    left = calls_to_spare(check, groups=2, combinations=0, snapshot=Snapshot())  # type: ignore[arg-type]
    assert left == 23 - 20 - 4
    # Phase 6 also compares each combination with its sources: 2 calls each here.
    left = calls_to_spare(check, groups=2, combinations=2, snapshot=Snapshot())  # type: ignore[arg-type]
    assert left == 23 - 24 - 5


@pytest.mark.parametrize(
    "extra",
    [
        {"copy_with_text": True},
        {"search_follow_up_requests": 16, "live_smoke_run": True, "max_targets": 8},
        {"search_follow_up_requests": 16},
        {"search_follow_up_requests": 16, "live_smoke_run": True},
        {
            "search_follow_up_requests": 17,
            "live_smoke_run": True,
            "max_targets": 8,
            "copy_with_text": True,
        },
        {
            "search_follow_up_requests": 0,
            "live_smoke_run": True,
            "max_targets": 8,
            "copy_with_text": True,
        },
    ],
)
def test_settings_refuse_it_outside_a_marked_run_with_the_finish_check(extra) -> None:
    with pytest.raises(ValueError):
        AlphaSettings.model_validate({**BASE, **extra})


def test_settings_accept_it_with_the_finish_check_and_copy_with_text() -> None:
    marked = {**BASE, "live_smoke_run": True, "max_targets": 8, "copy_with_text": True}
    assert (
        AlphaSettings.model_validate(
            {**marked, "search_follow_up_requests": 16}
        ).search_follow_up_requests
        == 16
    )
