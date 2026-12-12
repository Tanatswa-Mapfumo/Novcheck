"""Recorded SSE transport remains one strict complete structured response."""

import json
from copy import deepcopy

import httpx
import pytest

from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.providers.deepseek import DeepSeekProvider
from tests.contract.provider_contracts import assert_llm_provider_contract


def chunk(delta, *, finish=None, usage=None):
    return {
        "id": "completion_recorded",
        "object": "chat.completion.chunk",
        "created": 1794873600,
        "model": "deepseek-v4-pro",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        "usage": usage,
    }


def events(content='{"answer":"recorded"}'):
    return [
        chunk({"role": "assistant", "reasoning_content": "PRIVATE PROVIDER REASONING"}),
        chunk({"content": content[:5]}),
        chunk({"content": content[5:]}),
        chunk({}, finish="stop", usage={"prompt_tokens": 25, "completion_tokens": 8}),
    ]


def encode(items, *, done=True):
    body = ": keep-alive\r\n\r\n" + "".join(
        "data: " + json.dumps(item, ensure_ascii=False) + "\r\n\r\n" for item in items
    )
    return (body + ("data: [DONE]\r\n\r\n" if done else "")).encode()


class ByteChunks(httpx.AsyncByteStream):
    def __init__(self, body):
        self.body = body

    async def __aiter__(self):
        for offset in range(0, len(self.body), 3):
            yield self.body[offset : offset + 3]


async def generate(body, *, secret="recorded-key"):
    sent = []

    def wire(request):
        sent.append(json.loads(request.content))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream; charset=utf-8"},
            stream=ByteChunks(body),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        provider = DeepSeekProvider(client, api_key=secret, max_output_tokens=32768, max_calls=1)
        result = await provider.generate_structured(
            task="test", schema={}, context=[], config=LLMCallConfig()
        )
        denied = await provider.generate_structured(
            task="test", schema={}, context=[], config=LLMCallConfig()
        )
    assert len(sent) == 1 and denied.call.failure_code == "DEEPSEEK_CALL_BUDGET"
    return result, provider, sent[0]


@pytest.mark.asyncio
async def test_stream_copies_fragmented_unicode_exactly_and_records_only_final_usage():
    answer = "café\u2028value"
    content = json.dumps({"answer": answer}, ensure_ascii=False)
    result, provider, request = await generate(encode(events(content)))
    assert request["stream"] is True
    assert request["stream_options"] == {"include_usage": True}
    assert request["max_tokens"] == 32768
    assert result.data == {"answer": answer}
    assert result.raw_text == content
    assert result.call.status.value == "SUCCESS"
    assert provider.observations[0].actual_model == "deepseek-v4-pro"
    assert provider.observations[0].input_tokens == 25
    assert provider.observations[0].output_tokens == 8
    assert "PRIVATE PROVIDER REASONING" not in result.model_dump_json()
    assert provider.diagnostics[0].finish_reason == "stop"


@pytest.mark.asyncio
async def test_stream_satisfies_the_shared_llm_provider_contract():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, headers={"content-type": "text/event-stream"}, content=encode(events())
            )
        )
    ) as client:
        await assert_llm_provider_contract(DeepSeekProvider(client, api_key="recorded-key"))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        "missing_done",
        "missing_finish",
        "length",
        "multiple_choices",
        "wrong_index",
        "changed_id",
        "changed_model",
        "tools",
        "refusal",
        "post_terminal",
        "post_done",
        "malformed_event",
        "duplicate_field",
        "bad_utf8",
        "usage_only",
        "invalid_final_json",
    ],
)
async def test_malformed_or_incomplete_stream_never_exposes_partial_output(failure):
    items = deepcopy(events())
    if failure == "missing_finish":
        items[-1] = chunk({})
    elif failure == "length":
        items[-1]["choices"][0]["finish_reason"] = "length"
    elif failure == "multiple_choices":
        items[1]["choices"].append(items[1]["choices"][0])
    elif failure == "wrong_index":
        items[1]["choices"][0]["index"] = 1
    elif failure == "changed_id":
        items[1]["id"] = "different_completion"
    elif failure == "changed_model":
        items[1]["model"] = "unexpected-substitute"
    elif failure == "tools":
        items[1]["choices"][0]["delta"]["tool_calls"] = [{"name": "unrequested"}]
    elif failure == "refusal":
        items[1]["choices"][0]["delta"]["refusal"] = "refused"
    elif failure == "post_terminal":
        items.append(chunk({"content": "extra"}))
    elif failure == "usage_only":
        items[-1]["choices"] = []
    elif failure == "invalid_final_json":
        items = events('{"answer":')
    body = encode(items, done=failure != "missing_done")
    if failure == "post_done":
        body += encode(events())
    elif failure == "malformed_event":
        body = b"data: not-json\n\ndata: [DONE]\n\n"
    elif failure == "duplicate_field":
        body = body.replace(b'"index": 0', b'"index": 0, "index": 0', 1)
    elif failure == "bad_utf8":
        body = b"data: \xff\n\ndata: [DONE]\n\n"
    result, _, _ = await generate(body)
    assert result.call.failure_code == "DEEPSEEK_INVALID_RESPONSE"
    assert result.data == {} and result.raw_text is None


@pytest.mark.asyncio
@pytest.mark.parametrize("reflection", ["split_content", "escaped_model"])
async def test_stream_rejects_split_or_escaped_credentials_before_metadata_adoption(reflection):
    secret = "private-api-key"
    if reflection == "split_content":
        items = events()
        items[1]["choices"][0]["delta"]["content"] = '{"answer":"private-'
        items[2]["choices"][0]["delta"]["content"] = 'api-key"}'
        body = encode(items)
    else:
        items = events()
        for item in items:
            item["model"] = secret
        encoded_secret = "".join(f"\\u{ord(char):04x}" for char in secret).encode()
        body = encode(items).replace(secret.encode(), encoded_secret)
    result, provider, _ = await generate(body, secret=secret)
    assert result.call.failure_code == "DEEPSEEK_CREDENTIAL_REFLECTION"
    assert secret not in result.model_dump_json()
    assert provider.observations[0].actual_model is None
    assert provider.observations[0].input_tokens is None
    assert provider.diagnostics[0].finish_reason is None


@pytest.mark.asyncio
async def test_length_limited_stream_retains_safe_actual_shape_diagnostics():
    items = events("")
    items[-1]["choices"][0]["finish_reason"] = "length"
    result, provider, _ = await generate(encode(items))
    assert result.call.failure_code == "DEEPSEEK_INVALID_RESPONSE"
    diagnostic = provider.diagnostics[0]
    assert diagnostic.finish_reason == "length"
    assert diagnostic.content_characters == diagnostic.nonwhitespace_characters == 0


@pytest.mark.asyncio
async def test_interrupted_stream_discards_partial_content_without_retry():
    class Interrupted(ByteChunks):
        async def __aiter__(self):
            yield self.body[:100]
            raise httpx.ReadError("private-transport-error-detail")

    sent = []

    def wire(request):
        sent.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=Interrupted(encode(events())),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        provider = DeepSeekProvider(client, api_key="recorded-key")
        result = await provider.generate_structured(
            task="test", schema={}, context=[], config=LLMCallConfig()
        )
    assert len(sent) == 1
    assert result.call.failure_code == "DEEPSEEK_TRANSPORT_FAILURE"
    assert result.data == {} and result.raw_text is None
    assert "private-transport-error-detail" not in result.model_dump_json()
    assert provider.observations[0].actual_model is None


@pytest.mark.asyncio
async def test_each_observation_is_published_when_the_call_finishes():
    seen = []

    def wire(request):
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream; charset=utf-8"},
            stream=ByteChunks(encode(events())),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        provider = DeepSeekProvider(
            client, api_key="recorded-key", model="deepseek-v4-pro", on_observation=seen.append
        )
        await provider.generate_structured(
            task="t", schema={"type": "object"}, context=[], config=LLMCallConfig()
        )
        assert len(seen) == 1
        await provider.generate_structured(
            task="t", schema={"type": "object"}, context=[], config=LLMCallConfig()
        )
    assert seen == list(provider.observations)
    assert (seen[0].input_tokens, seen[0].output_tokens) == (25, 8)
    assert "recorded-key" not in repr(seen)
