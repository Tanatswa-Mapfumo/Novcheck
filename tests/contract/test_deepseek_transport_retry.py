"""ADR-085: one resend of the identical payload after a transport failure (opt-in)."""

import json

import httpx
import pytest

from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.providers import deepseek
from novelty_harness.providers.deepseek import TRANSPORT_RETRY_WAIT_SECONDS, DeepSeekProvider
from novelty_harness.web.assessment import WireBudget
from tests.contract.test_deepseek_streaming import ByteChunks, encode, events

OK = "ok"


def ok_response():
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream; charset=utf-8"},
        stream=ByteChunks(encode(events())),
    )


def scripted(*steps, hooks=None):
    """A client whose wire answers each POST with the next step: OK, a status code,
    or an httpx exception class."""
    sent: list[bytes] = []
    queue = list(steps)

    def wire(request):
        sent.append(request.content)
        step = queue.pop(0)
        if step == OK:
            return ok_response()
        if isinstance(step, int):
            return httpx.Response(step, json={"error": "x"})
        raise step("blip", request=request)

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(wire), event_hooks={"request": hooks or []}
    )
    return client, sent


async def run(*steps, wait=TRANSPORT_RETRY_WAIT_SECONDS, max_calls=5, hooks=None):
    waits: list[float] = []

    async def sleep(seconds):
        waits.append(seconds)

    client, sent = scripted(*steps, hooks=hooks)
    async with client:
        provider = DeepSeekProvider(
            client,
            api_key="recorded-key",
            max_calls=max_calls,
            transport_retry_wait_seconds=wait,
            sleep=sleep,
        )
        result = await provider.generate_structured(
            task="test", schema={}, context=[], config=LLMCallConfig()
        )
    return result, provider, sent, waits


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("blip", "code"),
    [
        (503, "DEEPSEEK_HTTP_503"),
        (500, "DEEPSEEK_HTTP_500"),
        (502, "DEEPSEEK_HTTP_502"),
        (504, "DEEPSEEK_HTTP_504"),
        (429, "DEEPSEEK_HTTP_429"),
        (httpx.ReadTimeout, "DEEPSEEK_TIMEOUT"),
        (httpx.ConnectError, "DEEPSEEK_TRANSPORT_FAILURE"),
    ],
)
async def test_one_transport_failure_is_resent_once_with_the_identical_payload(blip, code):
    result, provider, sent, waits = await run(blip, OK)
    assert result.call.failure_code is None and result.data == {"answer": "recorded"}
    assert len(sent) == 2 and sent[0] == sent[1]
    assert waits == [TRANSPORT_RETRY_WAIT_SECONDS]
    # Both dispatches are observed and journaled as any call is.
    assert [o.outcome for o in provider.observations] == [code, "SUCCESS"]
    assert len({o.request_hash for o in provider.observations}) == 1


@pytest.mark.asyncio
async def test_a_second_failure_is_final_and_there_is_no_third_send():
    result, provider, sent, waits = await run(503, httpx.ReadTimeout)
    assert result.call.failure_code == "DEEPSEEK_TIMEOUT"
    assert len(sent) == 2 and len(waits) == 1
    assert [o.outcome for o in provider.observations] == ["DEEPSEEK_HTTP_503", "DEEPSEEK_TIMEOUT"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 402, 404, 422, 600])
async def test_a_client_error_is_never_resent(status):
    result, _, sent, waits = await run(status, OK)
    assert result.call.failure_code == f"DEEPSEEK_HTTP_{status}"
    assert len(sent) == 1 and not waits


@pytest.mark.asyncio
async def test_a_200_is_never_resent_even_when_unreadable():
    def wire(request):
        return httpx.Response(200, json={"choices": []})

    sent = 0

    async def sleep(_):
        raise AssertionError("no wait")

    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        provider = DeepSeekProvider(
            client, api_key="k", transport_retry_wait_seconds=20.0, sleep=sleep
        )
        result = await provider.generate_structured(
            task="t", schema={}, context=[], config=LLMCallConfig()
        )
        sent = provider._calls  # pyright: ignore[reportPrivateUsage]
    assert result.call.failure_code == "DEEPSEEK_INVALID_RESPONSE" and sent == 1


@pytest.mark.asyncio
async def test_without_the_option_nothing_is_resent():
    result, _, sent, waits = await run(503, OK, wait=None)
    assert result.call.failure_code == "DEEPSEEK_HTTP_503"
    assert len(sent) == 1 and not waits


@pytest.mark.asyncio
async def test_a_call_bound_to_a_batch_dispatch_intent_is_never_resent(monkeypatch):
    monkeypatch.setattr(deepseek, "current_dispatch_intent", lambda: object())
    result, _, sent, waits = await run(503, OK)
    assert result.call.failure_code == "DEEPSEEK_HTTP_503"
    assert len(sent) == 1 and not waits


@pytest.mark.asyncio
async def test_the_resend_counts_against_the_call_budget():
    result, provider, sent, _ = await run(503, OK, max_calls=1)
    assert result.call.failure_code == "DEEPSEEK_CALL_BUDGET"
    assert len(sent) == 1
    assert [o.outcome for o in provider.observations] == [
        "DEEPSEEK_HTTP_503",
        "DEEPSEEK_CALL_BUDGET",
    ]


@pytest.mark.asyncio
async def test_each_dispatch_is_reserved_by_the_wire_journal(tmp_path):
    budget = WireBudget(tmp_path / "model-attempts.jsonl", limit=5, category="model")
    result, _, sent, _ = await run(503, OK, hooks=[budget.before_request])
    assert result.call.failure_code is None and len(sent) == 2
    rows = [
        json.loads(line) for line in (tmp_path / "model-attempts.jsonl").read_text().splitlines()
    ]
    assert [row["attempt"] for row in rows] == [1, 2]


@pytest.mark.asyncio
async def test_a_wire_budget_refusal_of_the_resend_is_not_swallowed(tmp_path):
    budget = WireBudget(tmp_path / "model-attempts.jsonl", limit=1, category="model")
    with pytest.raises(BudgetExhausted):
        await run(503, OK, hooks=[budget.before_request])


@pytest.mark.parametrize("wait", [0, -1, 121])
def test_the_wait_is_bounded(wait):
    with pytest.raises(ValueError, match="transport retry wait"):
        DeepSeekProvider(httpx.AsyncClient(), api_key="k", transport_retry_wait_seconds=wait)


class BrokenStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b": keep-alive\r\n\r\n"
        raise httpx.ReadTimeout("stalled")


@pytest.mark.asyncio
async def test_a_200_whose_stream_breaks_is_resent_once_and_everything_is_observed():
    sent: list[bytes] = []
    observed = []
    waits: list[float] = []

    def wire(request):
        sent.append(request.content)
        if len(sent) == 1:
            return httpx.Response(
                200, headers={"content-type": "text/event-stream"}, stream=BrokenStream()
            )
        return ok_response()

    async def sleep(seconds):
        waits.append(seconds)
        moments.append(deepseek.utc_now())

    moments = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        provider = DeepSeekProvider(
            client,
            api_key="recorded-key",
            transport_retry_wait_seconds=20.0,
            sleep=sleep,
            on_observation=observed.append,
        )
        result = await provider.generate_structured(
            task="t", schema={}, context=[], config=LLMCallConfig()
        )
    assert result.call.failure_code is None and len(sent) == 2 and waits == [20.0]
    assert [o.outcome for o in observed] == ["DEEPSEEK_TIMEOUT", "SUCCESS"]
    assert [d.outcome for d in provider.diagnostics] == ["DEEPSEEK_TIMEOUT", "SUCCESS"]
    assert result.call.started_at >= moments[0]  # the answer's own send, after the wait
