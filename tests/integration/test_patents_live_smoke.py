"""ADR-152: the recorded reference workflow as a live smoke run that also searches patents.
Mock transport only; no network, no credential. The recorded run stands for saved evidence:
its model answers are fixed, so any change in what the models are shown or in what the
native gates decide would show."""

import asyncio
import json
import os
import random
import re
import sqlite3
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import date
from multiprocessing import get_context
from pathlib import Path

import httpx
import pytest

from novelty_harness.application.execution_budget import AssessmentCannotFinish, FinishCheck
from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.reporting.patent_notice import load_patent_notice
from novelty_harness.web.assessment import run_live_assessment
from novelty_harness.web.config import AlphaSettings
from novelty_harness.web.patents import BadFile, patent_check, read_credentials
from tests.fixtures.reference_alpha_transport import ReferenceHTTPRecording
from tests.integration.test_patent_step import Office, page, patent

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
KEY = "made-up-epo-key-01"
SECRET = "made-up-epo-secret-02"


def execute(root: Path, office: Office | None, *, write_file=True, **extra):
    recording, seen = ReferenceHTTPRecording(), []
    original = httpx.AsyncClient
    directory = root / "data" / "job"
    directory.mkdir(parents=True)
    if write_file:
        file = root / "epo-ops.env"
        file.write_text(f'EPO_OPS_KEY="{KEY}"\nEPO_OPS_SECRET="{SECRET}"\n')
        file.chmod(0o600)

    def transport(request: httpx.Request) -> httpx.Response:
        if request.url.host == "ops.epo.org":
            assert office is not None
            return office(request)
        if request.url.host == "api.deepseek.com":
            seen.append(json.loads(request.content)["messages"])
        return recording(request)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            httpx,
            "AsyncClient",
            lambda **kwargs: original(transport=httpx.MockTransport(transport), **kwargs),
        )
        # The same "random" ids in every run, because lists are kept in the order of their ids.
        patch.setattr(os, "urandom", random.Random(1).randbytes)
        patch.setattr("novelty_harness.providers.epo_ops.SECONDS_BETWEEN", 0.0)
        patch.setattr("novelty_harness.web.assessment.EpoOpsProvider._read_throttle", _no_pause)
        try:
            asyncio.run(
                run_live_assessment(
                    AssessmentRequest(
                        idea_id="idea_reference_alpha",
                        input_text=recording.input_text,
                        as_of=AS_OF,
                    ),
                    settings=AlphaSettings.model_validate(
                        {**RUN, "data_dir": root / "data", **extra}
                    ),
                    data_dir=directory,
                    progress=lambda _stage: None,
                )
            )
        except AssessmentCannotFinish as error:
            return directory, seen, error
    return directory, seen, None


def _no_pause(self, result) -> None:
    self.runtime.hold(self.name, 0)


ON = {"patent_search_requests": 16}


def _office(kind: str) -> Office | None:
    if kind == "off":
        return None
    found = page(patent("EP9000001A1", 1, title="Relay controller", text="A relay controller."))
    return Office({"ta all": found} if kind == "some" else {})


SETTINGS = {"off": {}, "none": ON, "some": ON}


def _one(root: Path, kind: str):
    job, seen, error = execute(root / kind, _office(kind), **SETTINGS[kind])
    assert error is None
    return job, seen


@pytest.fixture(scope="module")
def monkeypatch_module():
    with pytest.MonkeyPatch.context() as patch:
        yield patch


@pytest.fixture(scope="module")
def runs(tmp_path_factory, monkeypatch_module):
    """The same recorded run without the patent search, with one that finds nothing, and
    with one that finds a patent. Each in a process of its own, side by side."""
    root = tmp_path_factory.mktemp("patents")
    monkeypatch_module.setenv("PYTHONHASHSEED", "1")
    kinds = tuple(SETTINGS)
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as pool:
        return dict(zip(kinds, pool.map(_one, [root] * len(kinds), kinds), strict=True))


def same_names(text: str) -> str:
    """Ids and times that differ between any two runs, each replaced by its order of
    appearance."""
    names: dict[str, str] = {}
    text = re.sub(r"\d{4}-\d\d-\d\dT[0-9:.]+(?:Z|\+00:00)", "TIME", text)
    return re.sub(
        r"(?<![0-9a-f])[0-9a-f]{20,64}(?![0-9a-f])",
        lambda m: names.setdefault(m[0], f"id{len(names)}"),
        text,
    )


def questions(asked: list) -> list[Counter]:
    """What each question holds, line by line. Two runs without patents differ too in the
    time the search took and in the order of the lines, which follows ids that hold times."""
    text = [re.sub(r'(elapsed_seconds\\*":)[0-9.]+', r"\1TIME", json.dumps(q)) for q in asked]
    text = [re.sub(r"\d{4}-\d\d-\d\dT[0-9:.]+(?:Z|\+00:00)", "TIME", q) for q in text]
    text = [re.sub(r"(?<![0-9a-f])[0-9a-f]{20,64}(?![0-9a-f])", "ID", q) for q in text]
    return [Counter(re.split(r"\\+n", q)) for q in text]


def differ(one: object, two: object) -> bool:
    """For long texts: a failed == would spend minutes on showing the difference."""
    return one != two


def saved(job: Path, name: str) -> str:
    return next(job.rglob(name)).read_text()


def test_finding_no_patent_changes_no_question_and_no_decision(runs) -> None:
    (off, asked_off), (none, asked_none) = runs["off"], runs["none"]
    record = json.loads(saved(none, "patents.json"))
    assert record["status"] == "RAN" and record["complete"] is True
    assert record["requests"] >= 3 and not any(p["families_found"] for p in record["parts"])
    # What the reader is told is built from these very files.
    assert load_patent_notice(off, next(off.rglob("phase4")).parent) is None
    told = load_patent_notice(none, next(none.rglob("phase4")).parent)
    assert told is not None and (told.status, told.with_patent) == ("RAN", 0)
    # Every gate, finding and forbidden or permitted claim; every question to the model; the
    # whole research result, so the coverage entries too; the whole evidence record.
    for name in ("phase7/frozen-export.json", "phase6/assessment_view.json"):
        assert not differ(same_names(saved(off, name)), same_names(saved(none, name))), name
    assert not differ(questions(asked_off), questions(asked_none))
    assert not differ(result_of(off), result_of(none))
    assert not differ(gates(off), gates(none)) and len(gates(off)) >= 12


def result_of(job: Path) -> str:
    """The research result, without the times it took and waited. The discoveries of one
    paper stand in the order of ids made from times, so they are sorted by their queries."""
    result = json.loads(saved(job, "research_result.json"))
    result["budget_usage"].pop("elapsed_seconds")
    for attempt in (a for event in result["request_events"] for a in event["attempts"]):
        attempt.pop("pacing_delay_seconds")
    for paper in (*result["fused_candidates"], *result["candidate_clusters"]):
        paper["discoveries"].sort(key=lambda d: (d["query_id"], d["strategy"]))
    return same_names(json.dumps(result))


def gates(job: Path) -> list[str]:
    """Every gate result the run stored, with its reasons."""
    database = sqlite3.connect(next(job.rglob("evidence_graph.sqlite3")))
    kinds = (
        "select kind, document_json from phase7_artifacts "
        "where kind like 'GATE%' or kind = 'JUDGE_RESOLUTION'"
    )
    rows = [same_names(f"{kind} {document}") for kind, document in database.execute(kinds)]
    database.close()
    return sorted(rows)


def test_a_patent_found_is_compared_beside_the_papers(runs) -> None:
    (off, _), (some, asked) = runs["off"], runs["some"]
    record = json.loads(saved(some, "patents.json"))
    assert {p["compared_patent"] for p in record["parts"]} == {"EP9000001A1"}

    def pairs(job):
        rows = [json.loads(row) for row in saved(job, "phase6/mappings.jsonl").splitlines()]
        return {(row["mcu_id"], row["source_id"]) for row in rows}

    before, after = pairs(off), pairs(some)
    assert before < after and len(after) == 2 * len(before)
    assert len({source for _, source in after - before}) == 1
    # The paper search and what it covered are as they were.
    one, two = (json.loads(saved(j, "research_result.json")) for j in (off, some))
    for name in ("coverage_matrix", "branch_states", "stop_assessments", "limitations"):
        assert same_names(json.dumps(one[name])) == same_names(json.dumps(two[name]))
    cells = [c["screening"] for c in two["coverage_matrix"]]
    states = {c["state"] for c in cells if c["evidence_family"] == "PATENT"}
    assert states <= {"BLOCKED_NO_PROVIDER"}
    # Settings, the check before the search, and the requests are on record; no secret is.
    settings = json.loads(saved(some, "run-settings.json"))
    assert settings["patent_search_requests"] == 16
    check = json.loads(saved(some, "finish-check-v1.json"))
    assert check["patents"]["extra_calls"] == 2 * check["targets"]
    combinations = 2 * 3 * (check["targets"] - check["parts"])  # three papers each here
    assert check["patents"]["combination_calls"] == combinations
    assert (
        check["patents"]["finish_floor"]
        == check["finish_floor"] + 2 * check["targets"] + combinations
    )
    journal = [json.loads(r) for r in saved(some, "patent-attempts.jsonl").splitlines()]
    assert len(journal) == record["requests"] <= 16
    assert {row["host"] for row in journal} == {"ops.epo.org"}
    for path in some.rglob("*"):
        if path.is_file():
            content = path.read_bytes()
            assert KEY.encode() not in content and SECRET.encode() not in content, path
    assert KEY not in json.dumps(asked)


def test_off_leaves_no_trace(runs) -> None:
    off, _ = runs["off"]
    assert not list(off.rglob("patent*.json")) and not list(off.rglob("patent-attempts.jsonl"))
    assert "patent" not in saved(off, "run-settings.json")
    assert "patents" not in json.loads(saved(off, "finish-check-v1.json"))


def test_without_the_key_file_nothing_is_sent(tmp_path) -> None:
    with pytest.raises(BadFile):
        execute(tmp_path, None, write_file=False, **ON)
    assert not list(tmp_path.rglob("*attempts.jsonl"))


def test_a_cap_that_cannot_cover_the_comparisons_stops_the_run_before_any_search(tmp_path) -> None:
    # Enough for the finish check itself, and one call too few with the patents.
    least = calls_needed(tmp_path / "plain")
    job, _, error = execute(tmp_path / "with", None, max_model_calls=least - 1, **ON)
    assert error is not None
    assert error.check.refusals == ("PATENT_COMPARISONS_ABOVE_CALLS_LEFT",)
    assert not list(job.rglob("research-attempts.jsonl"))
    assert not list(job.rglob("patent-attempts.jsonl"))


def calls_needed(root: Path) -> int:
    """The calls spent before the check, and those it then needs."""
    job, _, error = execute(root, None, max_model_calls=75, patent_search_requests=2)
    assert error is not None  # two requests cannot search two parts
    assert error.check.refusals == ("PATENT_REQUESTS_BELOW_ONE_A_PART",)
    check = json.loads(saved(job, "finish-check-v1.json"))["patents"]
    return 75 - check["remaining_calls"] + check["finish_floor"]


def test_the_check_counts_places_calls_and_packet_size() -> None:
    check = FinishCheck(
        parts=9, targets=10, max_targets=12, known_calls=20, planning_revisions=1,
        phase6_calls=18, rebuttal_calls=2, judge_calls=8, finish_floor=49, remaining_calls=71,
        expected_phase7_input_tokens=1, assumed_input_tokens_per_call=None, refusals=(),
    )  # fmt: skip
    found = patent_check(check, requests=10, sources_per_part=1, documents=12)
    # 49, eight comparisons with a patent, and the combination's own with one paper.
    assert (found.places, found.extra_calls, found.finish_floor) == (8, 16, 67)
    assert found.refusals == ()
    fewer = replace(check, remaining_calls=66, assumed_input_tokens_per_call=1000)
    assert patent_check(fewer, requests=9, sources_per_part=1, documents=12).refusals == (
        "PATENT_COMPARISONS_ABOVE_CALLS_LEFT",
        "PHASE7_REQUEST_WITH_PATENTS_ABOVE_ASSUMED_INPUT",
        "PATENT_REQUESTS_BELOW_ONE_A_PART",
    )


MARKED = {**BASE, "live_smoke_run": True, "max_targets": 8, **ON}


@pytest.mark.parametrize(
    "extra",
    [
        {"live_smoke_run": False},
        {"max_targets": None},
        {"stop_after_decomposition": True},
        {"patent_search_requests": 0},
        {"patent_search_requests": 17},
        {"source_guard": "source-guard-v1"},
        {"source_guard": "source-guard-v1", "excluded_sources": "W1,W2"},
        {"source_guard": "source-guard-v1", "excluded_sources": "patent-lookup:done,EP1234567A1"},
    ],
)
def test_settings_refuse_it(extra) -> None:
    with pytest.raises(ValueError):
        AlphaSettings.model_validate({**MARKED, **extra})


@pytest.mark.parametrize(
    "extra",
    [{}, {"source_guard": "source-guard-v1", "excluded_sources": "patent-lookup:done,family:12"}],
)
def test_settings_accept_it(extra) -> None:
    assert AlphaSettings.model_validate({**MARKED, **extra}).patent_search_requests == 16


def test_the_key_file_must_be_private_and_hold_exactly_two_names(tmp_path) -> None:
    file = tmp_path / "epo-ops.env"
    file.write_text("EPO_OPS_KEY=abc\nEPO_OPS_SECRET=def\n")
    file.chmod(0o644)
    with pytest.raises(BadFile):
        read_credentials(file)
    file.chmod(0o600)
    assert [v.resolve() for v in read_credentials(file)] == ["abc", "def"]
    assert "abc" not in repr(read_credentials(file))
    file.write_text("EPO_OPS_KEY=abc\nOTHER=secret-value\n")
    with pytest.raises(BadFile) as refused:
        read_credentials(file)
    assert "secret-value" not in str(refused.value)


def key_file(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "epo-ops.env"
    file.write_text("EPO_OPS_KEY=abc\nEPO_OPS_SECRET=def\n")
    file.chmod(0o600)
    return file


def test_a_link_on_the_way_to_the_key_file_is_refused(tmp_path) -> None:
    real = key_file(tmp_path / "real")
    (tmp_path / "real" / "inner").mkdir()
    (tmp_path / "safe").mkdir()
    (tmp_path / "folder").symlink_to(tmp_path / "real")
    (tmp_path / "safe" / "link").symlink_to(tmp_path / "real" / "inner")
    (tmp_path / "file.env").symlink_to(real)
    for way in ("folder/epo-ops.env", "safe/link/../epo-ops.env", "file.env"):
        assert (tmp_path / way).read_text()  # the system does find it
        with pytest.raises(BadFile):
            read_credentials(tmp_path / way)
    assert read_credentials(tmp_path / "safe" / ".." / "real" / "epo-ops.env")


def test_a_file_swapped_after_the_look_is_judged_by_what_was_opened(tmp_path, monkeypatch) -> None:
    file, other = key_file(tmp_path / "a"), key_file(tmp_path / "b")
    other.write_text("EPO_OPS_KEY=swapped\nEPO_OPS_SECRET=swapped\n")
    open_file = os.open

    def swap(path, *rest, **more):
        descriptor = open_file(path, *rest, **more)
        if path == file:
            os.replace(other, file)
        return descriptor

    monkeypatch.setattr(os, "open", swap)
    assert [v.resolve() for v in read_credentials(file)] == ["abc", "def"]


def test_a_pipe_or_a_long_file_is_refused_at_once(tmp_path) -> None:
    os.mkfifo(tmp_path / "pipe", 0o600)
    with pytest.raises(BadFile):
        read_credentials(tmp_path / "pipe")
    file = key_file(tmp_path / "long")
    file.write_text("#" * 5000 + file.read_text())
    with pytest.raises(BadFile, match="too long"):
        read_credentials(file)
