"""ADR-060: the transport's critic contract defers to a stated issue cap (v4 only)."""

import json

import httpx
import pytest

from novelty_harness.ports.models import ContextBlock, LLMCallConfig
from novelty_harness.providers.deepseek import DeepSeekProvider
from novelty_harness.research.critique import CRITIC, CRITIC_V3, CRITIC_V4

CAP = "Where the task states an issue cap, the cap, the severity order"


async def system_message(prompt):
    seen = []

    def wire(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "c",
                "model": "deepseek-flash",
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        await DeepSeekProvider(client, api_key="recorded-key").generate_structured(
            task="criticize_search",
            schema={},
            context=[ContextBlock(label="system", text=prompt, trusted_instruction=True)],
            config=LLMCallConfig(),
        )
    return seen[0]["messages"][0]["content"]


@pytest.mark.asyncio
async def test_cap_addendum_only_for_v4():
    assert CAP in await system_message(CRITIC_V4)
    for earlier in (CRITIC, CRITIC_V3):
        text = await system_message(earlier)
        assert CAP not in text and "Retain every distinct MATERIAL" in text
