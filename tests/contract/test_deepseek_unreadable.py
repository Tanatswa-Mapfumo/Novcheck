"""ADR-060: the text of an unreadable DeepSeek answer is kept only when opted in."""

import json
import os
import stat
from pathlib import Path

import httpx
import pytest

from novelty_harness.ports.llm import UnreadableAnswer, UnreadableAnswerSource
from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.providers.deepseek import DeepSeekProvider
from novelty_harness.web.assessment import UnreadableAnswerJournal

CUT = '{"status":"REVISE","issues":[{"issue_id":"i1","category":"TERMI'


def completion(content, reason="stop"):
    return {
        "id": "recorded-completion",
        "model": "deepseek-flash",
        "choices": [{"finish_reason": reason, "message": {"content": content}}],
        "usage": {"prompt_tokens": 25, "completion_tokens": 8},
    }


async def call(body, *, kept=None, key="recorded-key"):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))
    ) as client:
        provider = DeepSeekProvider(
            client, api_key=key, on_unreadable=kept.append if kept is not None else None
        )
        result = await provider.generate_structured(
            task="criticize_search", schema={}, context=[], config=LLMCallConfig()
        )
    return provider, result


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content,reason,kind",
    [
        (CUT, "length", "OUTPUT_LIMIT"),
        ("not json", "stop", "UNPARSABLE"),
        ('{"a":1,"a":2}', "stop", "UNPARSABLE"),
        ("[]", "stop", "UNPARSABLE"),
        ("  ", "stop", "UNPARSABLE"),
        ('{"a":1}', "content_filter", "OTHER"),
    ],
)
async def test_unreadable_answer_text_is_kept_exactly_when_opted_in(content, reason, kind):
    kept: list[UnreadableAnswer] = []
    provider, result = await call(completion(content, reason), kept=kept)
    assert result.call.failure_code == "DEEPSEEK_INVALID_RESPONSE"
    assert result.raw_text is None and result.data == {}  # the result itself is unchanged
    assert kept == [UnreadableAnswer(result.call.request_hash, reason, kind, content)]
    assert isinstance(provider, UnreadableAnswerSource)
    assert provider.unreadable_answer(result.call.request_hash) == kept[0]
    # Review F3: consumed by the failing call's reader; a later identical payload
    # (for example a timeout) never finds it.
    assert provider.unreadable_answer(result.call.request_hash) is None


@pytest.mark.asyncio
async def test_without_the_observer_nothing_is_kept():
    provider, result = await call(completion(CUT, "length"))
    assert result.call.failure_code == "DEEPSEEK_INVALID_RESPONSE"
    assert provider.unreadable_answer(result.call.request_hash) is None


@pytest.mark.asyncio
async def test_a_readable_answer_is_never_kept():
    kept: list[UnreadableAnswer] = []
    provider, result = await call(completion('{"a":1}'), kept=kept)
    assert result.call.failure_code is None and kept == []
    assert provider.unreadable_answer(result.call.request_hash) is None


@pytest.mark.asyncio
async def test_text_reflecting_the_credential_is_never_kept():
    kept: list[UnreadableAnswer] = []
    secret = "fake-private-credential"
    _, result = await call(completion('{"a":"' + secret, "length"), kept=kept, key=secret)
    assert result.call.failure_code == "DEEPSEEK_CREDENTIAL_REFLECTION"
    assert kept == []


def test_journal_appends_private_lines(tmp_path: Path):
    path = tmp_path / "model-unreadable.jsonl"
    journal = UnreadableAnswerJournal(path)
    journal(UnreadableAnswer("h1", "length", "OUTPUT_LIMIT", CUT))
    journal(UnreadableAnswer("h1", "stop", "UNPARSABLE", "x"))
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert rows[0] == {
        "schema_version": 1,
        "request_hash": "h1",
        "finish_reason": "length",
        "kind": "OUTPUT_LIMIT",
        "characters": len(CUT),
        "text": CUT,
    }
    assert rows[1]["kind"] == "UNPARSABLE"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
