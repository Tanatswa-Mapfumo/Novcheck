"""Recorded HTTP only; native dispatch/accounting and schema validation stay real."""

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx

from novelty_harness.adjudication.roles import DefenseCase, ProsecutionCase
from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.providers.deepseek import DeepSeekProvider
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.web.assessment import WireBudget
from tests.contract.test_deepseek_provider import completion
from tests.unit.adjudication.test_roles import scope


@asynccontextmanager
async def recorded_batch_transport(world, tmp_path, *, mutate=None, limit=40):
    _, _, packet = world
    budget = WireBudget(tmp_path / "actual-model-journal.jsonl", limit=limit, category="model")
    seen = []

    async def wire(request):
        body = json.loads(request.content)
        blocks = json.loads(body["messages"][1]["content"])
        targets = json.loads(next(b["text"] for b in blocks if b["label"] == "selected_target_ids"))
        role = (
            "PROSECUTION"
            if "phase7_batch_prosecution" in body["messages"][0]["content"]
            else "DEFENSE"
        )
        model = ProsecutionCase if role == "PROSECUTION" else DefenseCase
        value = {
            "items": [
                model(
                    **scope(packet, t),
                    case_id=role + "_" + t,
                    **({"challenges": ()} if role == "PROSECUTION" else {"points": ()}),
                ).model_dump(mode="json")
                for t in targets
            ]
        }
        seen.append(
            {
                "role": role,
                "targets": tuple(targets),
                "body": body,
                "blocks": blocks,
                "value": value,
            }
        )
        if mutate is not None:
            changed = mutate(value, seen[-1], len(seen))
            if hasattr(changed, "__await__"):
                changed = await changed
            if changed is not None:
                value = changed
        return httpx.Response(200, json=completion(json.dumps(value)))

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(wire), event_hooks={"request": [budget.before_request]}
    ) as client:
        provider = DeepSeekProvider(client, api_key="offline-fixture-key")
        yield SimpleNamespace(
            budget=budget,
            provider=provider,
            seen=seen,
            runner=SemanticRunner(provider, LLMCallConfig(model="recorded-model")),
        )
