"""ADR-056: a plain-runner schema rejection of a per-MCU planning call shares ADR-055's
two calls (it was terminal before); AlphaSemanticRunner keeps its own schema loop."""

import pytest

from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticOutputValidationError
from tests.fixtures.step_reask import instruction
from tests.unit.research.test_plan_reask import BreakingPlanner, plan_with


def bogus_family(data):
    data["intents"][0]["query_family"] = "NOT_A_FAMILY"


async def test_schema_rejection_is_reasked_once_with_sanitized_paths():
    provider = BreakingPlanner("mcu_status", bogus_family, None)
    _, strategist = await plan_with(provider)
    assert len(provider.requests) == 3
    text = instruction(provider.requests[2])
    assert reask.SCHEMA_NOTE in text and "NOT_A_FAMILY" not in text
    assert '"query_family"' in text
    assert [(r.mcu_id, r.category, r.will_retry) for r in strategist.recoveries] == [
        ("mcu_status", reask.SCHEMA_CATEGORY, True)
    ]


async def test_second_schema_rejection_is_terminal():
    provider = BreakingPlanner("mcu_control", bogus_family, bogus_family)
    with pytest.raises(SemanticOutputValidationError):
        await plan_with(provider)
    assert len(provider.requests) == 2


async def test_alpha_runner_schema_recovery_is_not_nested(tmp_path):
    from novelty_harness.web.semantic import AlphaSemanticRunner

    provider = BreakingPlanner("mcu_control", bogus_family, bogus_family, bogus_family)
    with pytest.raises(SemanticOutputValidationError):
        await plan_with(provider, AlphaSemanticRunner(provider, recovery_dir=tmp_path))
    assert len(provider.requests) == 3  # the runner's own three attempts, no outer re-ask
