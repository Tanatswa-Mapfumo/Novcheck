"""ADR-151: the optional form body of ``HTTPRuntime.request``."""

import base64

import httpx

from novelty_harness.providers.http import HTTPRuntime
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.unit.providers.test_openalex import no_sleep

URL = "https://api.example.org/works"


async def send(**extra):
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        runtime = HTTPRuntime(client, sleeper=no_sleep)
        result = await runtime.request(
            provider="example", query_id="qry_1", method=extra.pop("method", "GET"),
            endpoint=URL, params={"q": "relay"}, **extra,
        )  # fmt: skip
    return runtime, result, seen[0]


async def test_without_a_form_the_request_and_its_hash_are_unchanged() -> None:
    _, result, request = await send()
    assert request.content == b"" and "content-type" not in request.headers
    assert "content-length" not in request.headers
    assert result.call.request_hash == canonical_hash(
        {"method": "GET", "endpoint": URL, "params": {"q": "relay"}, "query_id": "qry_1"}
    )


async def test_a_form_is_sent_and_only_its_field_names_are_hashed() -> None:
    _, one, request = await send(method="POST", form={"grant": "first"})
    _, two, _ = await send(method="POST", form={"grant": "second"})
    _, other, _ = await send(method="POST", form={"kind": "first"})
    assert request.content == b"grant=first"
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert one.call.request_hash == two.call.request_hash != other.call.request_hash


async def test_both_halves_of_a_basic_credential_are_redacted() -> None:
    pair = base64.b64encode(b"made-up-user:made-up-pass").decode()
    runtime, _, _ = await send(headers={"Authorization": "Basic " + pair})
    assert runtime.redact(f"{pair} made-up-user made-up-pass") == " ".join(["[REDACTED]"] * 3)


async def test_a_key_with_a_colon_and_a_sensitive_form_field_are_redacted() -> None:
    pair = base64.b64encode(b"made-up:user:made-up-pass").decode()
    runtime, _, _ = await send(headers={"Authorization": "Basic " + pair})
    assert "user" not in str(runtime.redact("made-up:user")) + str(
        runtime.redact("user:made-up-pass")
    )
    runtime, _, _ = await send(method="POST", form={"password": "made-up-pass"})
    assert runtime.redact("made-up-pass") == "[REDACTED]"
