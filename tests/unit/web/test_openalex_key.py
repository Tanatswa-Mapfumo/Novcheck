"""ADR-157 (Proposed): the optional OpenAlex key of a live run. Offline."""

import asyncio
import json
import os
from datetime import date

import httpx
import pytest

from novelty_harness.providers.crossref_pagination import CrossrefRetrievalProvider
from novelty_harness.providers.errors import ProviderError
from novelty_harness.providers.http import HTTPRuntime
from novelty_harness.providers.openalex_semantic import OpenAlexRetrievalProvider
from novelty_harness.web import assessment
from novelty_harness.web.config import AlphaSettings
from novelty_harness.web.openalex_key import BadKeyFile, read_openalex_key
from scripts import live_smoke
from tests.unit.providers.test_openalex import no_sleep, query, response
from tests.unit.research.test_strategist import build
from tests.unit.web.test_reference_composition import _phase6_composition

SECRET = "not-a-real-key-0123456789"


def key_file(path, text=f"OPENALEX_API_KEY={SECRET}\n", mode=0o600):
    path.write_bytes(text.encode() if isinstance(text, str) else text)
    path.chmod(mode)
    return path


def test_no_file_is_no_key_and_a_key_never_shows(tmp_path) -> None:
    assert read_openalex_key(tmp_path / "openalex.env") is None
    for text in (f"OPENALEX_API_KEY={SECRET}", f"# mine\n\nOPENALEX_API_KEY = '{SECRET}'\n"):
        key = read_openalex_key(key_file(tmp_path / "openalex.env", text))
        assert key is not None and key.resolve() == SECRET
        assert SECRET not in f"{key} {key!r} {vars(key)}"


@pytest.mark.parametrize(
    ("text", "mode"),
    [
        (f"OPENALEX_API_KEY={SECRET}\n", 0o644),
        (f"OPENALEX_API_KEY={SECRET}\n", 0o640),
        (f"OPENALEX_API_KEY={SECRET}\nDEEPSEEK_API_KEY={SECRET}\n", 0o600),
        (f"DEEPSEEK_API_KEY={SECRET}\n", 0o600),
        (SECRET, 0o600),
        ("OPENALEX_API_KEY=\n", 0o600),
        ("OPENALEX_API_KEY=the\n", 0o600),
        (f"OPENALEX_API_KEY={SECRET} {SECRET}\n", 0o600),
        (f"OPENALEX_API_KEY={SECRET}".encode() + b"\xff", 0o600),
        ("", 0o600),
        ("OPENALEX_API_KEY=123456789012\n", 0o600),
        ("OPENALEX_API_KEY=Made0upKey+abc/XYZ=42\n", 0o600),
        (f"OPENALEX_API_KEY={SECRET}\n#{'x' * 5000}\nDEEPSEEK_API_KEY={SECRET}\n", 0o600),
    ],
)
def test_any_other_file_is_refused_without_quoting_it(tmp_path, text, mode) -> None:
    path = key_file(tmp_path / "openalex.env", text, mode)
    with pytest.raises(BadKeyFile) as error:
        read_openalex_key(path)
    assert SECRET not in str(error.value) and error.value.__cause__ is None


def test_a_link_a_folder_and_a_pipe_are_refused(tmp_path) -> None:
    real = key_file(tmp_path / "real.env")
    (tmp_path / "link").symlink_to(real)
    (tmp_path / "gone").symlink_to(tmp_path / "nothing")
    (tmp_path / "folder").mkdir()
    os.mkfifo(tmp_path / "pipe", 0o600)
    (tmp_path / "way").symlink_to(tmp_path)
    for name in ("link", "gone", "folder", "pipe", "way/real.env"):
        with pytest.raises(BadKeyFile):
            read_openalex_key(tmp_path / name)


def test_a_link_that_two_dots_hide_is_refused_by_the_run_and_the_kit(tmp_path) -> None:
    (tmp_path / "real" / "inner").mkdir(parents=True)
    (tmp_path / "safe").mkdir()
    key_file(tmp_path / "real" / "openalex.env")
    (tmp_path / "safe" / "link").symlink_to(tmp_path / "real" / "inner")
    for way in ("safe/link/..", "safe/link/../../real"):
        folder = tmp_path / way
        assert (folder / "openalex.env").read_text()  # the system does find it
        with pytest.raises(BadKeyFile):
            read_openalex_key(folder / "openalex.env")
        check = live_smoke.openalex_key_presence(folder / "alpha.env")
        assert check is not None and not check.ok
    plain = tmp_path / "safe" / ".." / "real"  # two dots without a link are no fault
    assert read_openalex_key(plain / "openalex.env") is not None


async def test_the_key_goes_to_openalex_alone_and_into_no_record(tmp_path) -> None:
    sent = []

    def respond(request):
        sent.append(request)
        if request.url.host != "api.openalex.org":
            return httpx.Response(200, json={"status": "ok", "message": {"items": []}})
        if len(sent) == 1:
            data = response()
            data["results"][0]["title"] = f"An answer that repeats {SECRET}"
            return httpx.Response(200, json=data)
        return httpx.Response(500, json={"error": "a fault", "api_key": SECRET})

    intent = (await build())[0].intents[0]
    key = read_openalex_key(key_file(tmp_path / "openalex.env"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        runtime = HTTPRuntime(client, sleeper=no_sleep)
        openalex = OpenAlexRetrievalProvider(runtime, credential=key)
        ask = {"intent": intent, "as_of": date(2026, 9, 26)}
        batch = await openalex.retrieve(strategy="SEMANTIC", **ask)
        with pytest.raises(ProviderError) as error:
            await openalex.retrieve(strategy="LEXICAL", **ask)
        other = await CrossrefRetrievalProvider(runtime).retrieve(strategy="LEXICAL", **ask)
    assert [r.headers.get("authorization") for r in sent] == [
        *[f"Bearer {SECRET}"] * (len(sent) - 1),
        None,
    ]
    assert all(SECRET not in str(r.url) for r in sent)
    kept = batch.model_dump_json() + other.model_dump_json() + str(error.value)
    kept += repr(error.value.failure) + repr(runtime.attempts) + repr(openalex._request_events)
    assert "[REDACTED]" in kept and SECRET not in kept


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("screening", [True, False])
@pytest.mark.parametrize("limit", ["0", "later"])  # one that can be read and one that cannot
async def test_a_refused_key_is_dropped_and_the_search_goes_on(
    tmp_path, status, screening, limit
) -> None:
    sent = []

    def respond(request):
        sent.append(request.headers.get("authorization"))
        if sent[-1]:
            body = {"error": "key_not_activated", "api_key": SECRET}
            return httpx.Response(status, json=body, headers={"retry-after": limit})
        return httpx.Response(200, json=response() | {"echo": SECRET})

    intent = (await build())[0].intents[0]
    key = read_openalex_key(key_file(tmp_path / "openalex.env"))
    assert key is not None
    told = []

    def note(refused: int, category: str) -> None:
        told.append((refused, category))
        raise OSError("no room")

    key.on_refused = note
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        openalex = OpenAlexRetrievalProvider(HTTPRuntime(client, sleeper=no_sleep), credential=key)
        if screening:
            await openalex.search(query())
            await openalex.search(query())
            notes = ""
        else:
            ask = {"intent": intent, "as_of": date(2026, 9, 26), "strategy": "LEXICAL"}
            first = await openalex.retrieve(**ask)
            second = await openalex.retrieve(**ask)
            assert first.had_failed_attempts and not second.had_failed_attempts
            assert first.candidates and first.compiled_queries == second.compiled_queries
            events = openalex.retrieval_request_events()
            assert [[a["status_code"] for a in e.attempts] for e in events] == [
                [status, 200],
                [200],
            ]
            assert all(e.failure_code is None for e in events)
            notes = repr(events) + first.model_dump_json()
    assert sent == [f"Bearer {SECRET}", None, None]
    kind = "AUTHENTICATION_FAILURE" if status == 401 else "AUTHORIZATION_FAILURE"
    assert told == [(status, kind if limit == "0" else "PARSE_FAILURE")]
    assert SECRET not in notes


async def test_tries_of_another_provider_are_not_taken_for_its_own(tmp_path) -> None:
    async def respond(request):
        await asyncio.sleep(0.01)  # so that both are under way at once
        if request.url.host != "api.openalex.org":
            return httpx.Response(200, json={"status": "ok", "message": {"items": []}})
        refused = "authorization" in request.headers
        return httpx.Response(403) if refused else httpx.Response(200, json=response())

    intent = (await build())[0].intents[0]
    ask = {"intent": intent, "as_of": date(2026, 9, 26), "strategy": "LEXICAL"}
    key = read_openalex_key(key_file(tmp_path / "openalex.env"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        runtime = HTTPRuntime(client, sleeper=no_sleep)
        openalex = OpenAlexRetrievalProvider(runtime, credential=key)
        seen = []
        send = openalex.send

        async def watched(**request):
            seen.append(await send(**request))
            return seen[-1]

        openalex.send = watched
        await asyncio.gather(
            CrossrefRetrievalProvider(runtime).retrieve(**ask), openalex.retrieve(**ask)
        )
    (result,) = seen
    assert [(a.provider_name, a.status_code) for a in result.attempts] == [
        ("openalex", 403),
        ("openalex", 200),
    ]


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refusal_without_a_key_is_an_error_as_before(status) -> None:
    sent = []

    def respond(request):
        sent.append(request)
        return httpx.Response(status)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ProviderError):
            await OpenAlexRetrievalProvider(HTTPRuntime(client, sleeper=no_sleep)).search(query())
    assert len(sent) == 1


def settings(tmp_path, **changes) -> AlphaSettings:
    return AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only",
            "password": "recorded-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
            "max_model_calls": 33,
            "max_report_calls": 0,
            "live_smoke_run": True,
            "data_dir": tmp_path / "private" / "data",
        }
        | changes
    )


@pytest.mark.parametrize("marked", [True, False])
@pytest.mark.parametrize("present", [True, False])
async def test_only_a_marked_run_with_the_file_sends_a_key(
    tmp_path, monkeypatch, marked, present
) -> None:
    (tmp_path / "private").mkdir()
    job = tmp_path / "job"
    job.mkdir()
    if present:
        key_file(tmp_path / "private" / "openalex.env")
    made = []

    class Seen(OpenAlexRetrievalProvider):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            made.append(self)

    monkeypatch.setattr(assessment, "OpenAlexRetrievalProvider", Seen)
    await _phase6_composition(job, monkeypatch, settings(tmp_path, live_smoke_run=marked))
    used = marked and present
    (provider,) = made
    assert provider.headers().get("Authorization") == (f"Bearer {SECRET}" if used else None)
    record = job / "run-settings.json"
    assert record.exists() is used
    if used:
        assert json.loads(record.read_text()) == {"openalex_key": "present"}
        provider.credential.refuse(403, "AUTHORIZATION_FAILURE")
        assert json.loads((job / "openalex-key-refused.json").read_text()) == {
            "status": 403,
            "failure": "AUTHORIZATION_FAILURE",
            "then": "the key was not sent again",
        }
        assert "Authorization" not in provider.headers()
    assert all(SECRET not in p.read_text() for p in job.rglob("*") if p.is_file())


async def test_a_bad_file_stops_the_run_before_any_call(tmp_path, monkeypatch) -> None:
    (tmp_path / "private").mkdir()
    job = tmp_path / "job"
    job.mkdir()
    key_file(tmp_path / "private" / "openalex.env", mode=0o644)
    made = []
    monkeypatch.setattr(assessment, "DeepSeekProvider", lambda *a, **k: made.append(1))
    budget = assessment.WireBudget(job / "model-attempts.jsonl", limit=33, category="model")
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("a call was sent")),
        event_hooks={"request": [budget.before_request]},
    ) as client:
        with pytest.raises(BadKeyFile):
            await assessment._run_with_clients(
                None,
                settings=settings(tmp_path),
                data_dir=job,
                progress=lambda _: None,
                model_client=client,
                research_client=client,
                model_budget=budget,
            )
    assert made == [] and not (job / "run-settings.json").exists()
