"""ADR-139: an answer whose only fault is a repeated identical top-level key (opt-in)."""

import json

import httpx
import pytest

from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.providers.deepseek import DeepSeekProvider, parse_answer_object
from tests.contract.test_deepseek_unreadable import completion

DECOMPOSITION_REPEAT = (
    '{"strategy":"INDEPENDENCE_FOCUSED","prompt_version":"decomposition-a-v4",'
    '"candidates":[],"combinations":[],"global_unknowns":[],'
    '"prompt_version":"decomposition-a-v4","schema_version":1,'
    '"strategy":"INDEPENDENCE_FOCUSED"}'
)


async def call(content: str, *, task: str, opted_in: bool, seen: list | None = None):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=completion(content)))
    ) as client:
        provider = DeepSeekProvider(
            client,
            api_key="recorded-key",
            identical_top_level_repeats=opted_in,
            on_repeated_keys=(lambda h, keys: seen.append((h, keys))) if seen is not None else None,
        )
        return await provider.generate_structured(
            task=task, schema={}, context=[], config=LLMCallConfig()
        )


@pytest.mark.asyncio
async def test_sample_3_shape_is_read_once_when_opted_in_and_journalled_by_keys():
    seen: list = []
    result = await call(DECOMPOSITION_REPEAT, task="decompose_a", opted_in=True, seen=seen)
    assert result.call.failure_code is None
    assert result.data["strategy"] == "INDEPENDENCE_FOCUSED"
    assert result.data["prompt_version"] == "decomposition-a-v4"
    assert list(result.data) == [
        "strategy",
        "prompt_version",
        "candidates",
        "combinations",
        "global_unknowns",
        "schema_version",
    ]
    assert seen == [(result.call.request_hash, ("prompt_version", "strategy"))]


@pytest.mark.asyncio
async def test_without_the_rule_the_same_answer_stays_unparsable():
    result = await call(DECOMPOSITION_REPEAT, task="decompose_a", opted_in=False)
    assert result.call.failure_code == "DEEPSEEK_INVALID_RESPONSE"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "task,content",
    [
        (
            "decompose_a",
            DECOMPOSITION_REPEAT.replace(
                '"strategy":"INDEPENDENCE_FOCUSED"}', '"strategy":"RELATIONSHIP_FOCUSED"}'
            ),
        ),
        (
            "judge_mcu",
            '{"verdict":"NOVEL","rationale":"r","verdict":"NOT_NOVEL"}',
        ),
        ("judge_mcu", '{"verdict":"NOVEL","rationale":"r","rationale":"r "}'),
        ("judge_mcu", '{"verdict":"NOVEL","detail":{"a":1,"a":1}}'),  # nested: refused
        ("judge_mcu", '{"items":[{"a":1,"a":1}],"items":[{"a":1,"a":1}]}'),
    ],
)
async def test_a_differing_or_nested_repeat_still_fails_for_any_answer(task, content):
    seen: list = []
    result = await call(content, task=task, opted_in=True, seen=seen)
    assert result.call.failure_code == "DEEPSEEK_INVALID_RESPONSE"
    assert seen == []


def test_parse_compares_copies_canonically():
    parsed, repeated = parse_answer_object(
        '{"a":{"x":1,"y":[1,2]},"a":{"y":[1,2],"x":1}}', identical_top_level_repeats=True
    )
    assert parsed == {"a": {"x": 1, "y": [1, 2]}} and repeated == ("a",)
    with pytest.raises(ValueError):
        parse_answer_object('{"a":[1,2],"a":[2,1]}', identical_top_level_repeats=True)
    with pytest.raises(ValueError):
        parse_answer_object('{"a":1,"a":1}')  # default: every repeat refused
    assert parse_answer_object('{"a":1}') == ({"a": 1}, ())
    assert json.loads('{"a":1}') == {"a": 1}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content", ['{"a":1e400,"a":2e400}', '{"a":NaN,"a":NaN}', '{"a":1,"b":Infinity}']
)
async def test_non_finite_values_stay_unparsable_and_are_never_journalled(content):
    """Cloud review m1: read-once never lets a non-finite answer through or past A."""
    kept: list = []
    seen: list = []
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=completion(content)))
    ) as client:
        provider = DeepSeekProvider(
            client,
            api_key="recorded-key",
            on_unreadable=kept.append,
            identical_top_level_repeats=True,
            on_repeated_keys=lambda h, keys: seen.append(keys),
        )
        result = await provider.generate_structured(
            task="decompose_a", schema={}, context=[], config=LLMCallConfig()
        )
    assert result.call.failure_code == "DEEPSEEK_INVALID_RESPONSE"
    assert seen == [] and [k.kind for k in kept] == ["UNPARSABLE"]


@pytest.mark.asyncio
async def test_a_failing_journal_does_not_fail_the_call():
    def broken(_hash: str, _keys: tuple[str, ...]) -> None:
        raise OSError("disk full")

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json=completion(DECOMPOSITION_REPEAT))
        )
    ) as client:
        provider = DeepSeekProvider(
            client,
            api_key="recorded-key",
            identical_top_level_repeats=True,
            on_repeated_keys=broken,
        )
        result = await provider.generate_structured(
            task="decompose_a", schema={}, context=[], config=LLMCallConfig()
        )
    assert result.call.failure_code is None
