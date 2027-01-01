"""ADR-159: the recorded reference workflow as a live smoke run with a guaranteed share,
up to the Phase 7 freeze the report is written from. Mock transport only; no network."""

import asyncio
import json
from datetime import date

import httpx
import pytest

from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.reporting.search_share_notice import SearchShareNotice, search_share_notice
from novelty_harness.web.assessment import GRAPH_REF, run_live_assessment
from novelty_harness.web.config import AlphaSettings
from tests.fixtures.reference_alpha_transport import ReferenceHTTPRecording

RUN = {
    "DEEPSEEK_API_KEY": "recorded-only-key",
    "password": "recorded-only-owner-password",
    "execution_profile": "private-alpha-reference-batch-v1",
    "model": "deepseek-v4-pro",
    "max_model_calls": 75,
    "max_report_calls": 0,
    "max_output_tokens": 32768,
    "live_smoke_run": True,
    "stop_after_freeze": True,
    "openalex_first": True,
    "guaranteed_searches": 2,
}


@pytest.fixture(scope="module")
def job(tmp_path_factory):
    root = tmp_path_factory.mktemp("share")
    recording, original = ReferenceHTTPRecording(), httpx.AsyncClient
    directory = root / "data" / "job"
    directory.mkdir(parents=True)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            httpx,
            "AsyncClient",
            lambda **kwargs: original(transport=httpx.MockTransport(recording), **kwargs),
        )
        asyncio.run(
            run_live_assessment(
                AssessmentRequest(
                    idea_id="idea_reference_alpha",
                    input_text=recording.input_text,
                    as_of=date(2026, 11, 29),
                ),
                settings=AlphaSettings.model_validate({**RUN, "data_dir": root / "data"}),
                data_dir=directory,
                progress=lambda _stage: None,
            )
        )
    return directory


def notice(job):
    folder = next(job.glob("runs/asm_*"))
    frozen = json.loads((folder / "phase7" / "frozen-export.json").read_text())["frozen"]
    repository = SqlAlchemyEvidenceGraphRepository(folder / GRAPH_REF)
    try:
        return folder, search_share_notice(
            repository,
            folder.name,
            frozen["assessment_context_id"],
            setting=2,
            asm_dir=folder,
        )
    finally:
        repository.close()


def test_the_counts_come_from_the_sealed_result_and_the_file_agrees(job) -> None:
    settings = json.loads((job / "run-settings.json").read_text())
    assert settings["guaranteed_searches"] == 2
    assert "ADR-159" in settings["guaranteed_searches_source"]
    folder, found = notice(job)
    assert found is not None and found.confirmed and found.record is not None
    kinds = [(t.target_kind, [s.state for s in t.guaranteed]) for t in found.record.targets]
    # The ids are the report's own, also a combination's.
    frozen = json.loads((folder / "phase7" / "frozen-export.json").read_text())["frozen"]
    assert {t.target_id for t in found.record.targets} == {
        f["target_id"] for f in frozen["target_findings"]
    }
    assert kinds == [
        ("PART", ["ANSWERED", "ANSWERED"]),
        ("PART", ["ANSWERED", "ANSWERED"]),
        ("COMBINATION", ["ANSWERED"]),
    ]
    assert found.record.fits and found.record.later_steps.not_run


def test_a_changed_or_missing_file_is_told_and_never_printed(job) -> None:
    folder, true = notice(job)
    file = folder / "phase4" / "guaranteed_share.json"
    saved = file.read_text()
    changed = json.loads(saved)
    assert changed["fits"] is True
    changed["fits"] = False
    try:
        for text in (json.dumps(changed), "{"):
            file.write_text(text)
            _, found = notice(job)
            assert found == SearchShareNotice(true.record, confirmed=False)
        file.unlink()
        assert notice(job)[1] == SearchShareNotice(true.record, confirmed=False)
    finally:
        file.write_text(saved)
