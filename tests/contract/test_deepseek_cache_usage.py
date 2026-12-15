"""DeepSeek's context-cache split is recorded as information only (15 Dec 2026).

The split of prompt_tokens into prompt_cache_hit_tokens and prompt_cache_miss_tokens
is kept per call when the provider reports it; rows without it keep their exact
bytes; spend is still priced on every input token at the full price."""

import json

import pytest

from novelty_harness.providers.deepseek import DeepSeekObservation, observation_record
from novelty_harness.web.assessment import LiveUsageJournal
from scripts import live_smoke
from tests.contract.test_deepseek_streaming import chunk, encode, generate


def _events(usage):
    return [
        chunk({"role": "assistant", "content": ""}),
        chunk({"content": '{"answer":"recorded"}'}),
        chunk({}, finish="stop", usage=usage),
    ]


@pytest.mark.asyncio
async def test_the_cache_split_is_recorded_when_reported():
    usage = {
        "prompt_tokens": 100,
        "completion_tokens": 8,
        "prompt_cache_hit_tokens": 64,
        "prompt_cache_miss_tokens": 36,
    }
    _, provider, _ = await generate(encode(_events(usage)))
    observation = provider.observations[0]
    assert (observation.input_tokens, observation.output_tokens) == (100, 8)
    assert (observation.cache_hit_input_tokens, observation.cache_miss_input_tokens) == (64, 36)


@pytest.mark.asyncio
async def test_without_a_reported_split_the_row_keeps_its_exact_bytes():
    _, provider, _ = await generate(encode(_events({"prompt_tokens": 25, "completion_tokens": 8})))
    observation = provider.observations[0]
    assert observation.cache_hit_input_tokens is None
    assert list(observation_record(observation)) == [
        "request_hash",
        "actual_model",
        "input_tokens",
        "output_tokens",
        "outcome",
    ]


def test_journal_rows_and_the_kit_summary_carry_the_split_but_spend_ignores_it(tmp_path):
    job = tmp_path / ("a" * 32)
    job.mkdir()
    journal = LiveUsageJournal(job / "model-usage-live.jsonl")
    journal(DeepSeekObservation("h1", "deepseek-v4-pro", 1_000_000, 0, "SUCCESS", 900_000, 100_000))
    journal(DeepSeekObservation("h2", "deepseek-v4-pro", 1_000_000, 0, "SUCCESS"))
    rows = [json.loads(line) for line in (job / "model-usage-live.jsonl").read_text().splitlines()]
    assert rows[0]["cache_hit_input_tokens"] == 900_000 and "cache_hit_input_tokens" not in rows[1]
    (job / "model-attempts.jsonl").write_text('{"a":1}\n{"a":2}\n')
    spend = live_smoke.running_spend(job, price_in=0.66, price_out=1.98, worst_call=0.2)
    assert spend["measured_cost"] == 1.32  # both calls at the full input price
    (job / "model-observations.jsonl").write_text((job / "model-usage-live.jsonl").read_text())
    (job / "status.json").write_text('{"state": "succeeded"}')
    summary = live_smoke.summarize_job(job)
    assert summary["observed_cache_hit_input_tokens"] == 900_000
    assert summary["observed_cache_miss_input_tokens"] == 100_000
    assert summary["calls_reporting_cache_split"] == 1
    assert summary["observed_input_tokens"] == 2_000_000
