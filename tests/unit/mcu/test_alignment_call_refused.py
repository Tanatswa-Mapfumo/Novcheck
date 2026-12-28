"""ADR-123 (Proposed): under call-confirmed-v1 a refused alignment answer leaves the
pairs as the deterministic rule judged them; it never ends the run."""

import json

import pytest

from novelty_harness.mcu.alignment import (
    CALL_REFUSED_NOTE,
    align_decompositions,
)
from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.fixtures.step_reask import QueuedLLM
from tests.unit.mcu.test_alignment_call_confirmed import LEFT, RIGHT, call, readings

GOOD = call(("mcu_g", "mcu_bg"), ("mcu_w", "mcu_bw"))
UNKNOWN_ID = call(("mcu_g", "mcu_nope"))
MANY_TO_ONE = call(("mcu_g", "mcu_bg"), ("mcu_w", "mcu_bg"))
COPIES_DIFFER = call(("mcu_g", "mcu_bg"), ("mcu_g", "mcu_bg", (("F1", "F2"),)))
WRONG_VERSION = {**GOOD, "prompt_version": "alignment-v2"}


async def align(*answers, rule="call-confirmed-v1", tmp_path, deny_after=None):
    llm = QueuedLLM(
        {"align_mcus": answers[-1]}, {"align_mcus": list(answers)}, deny_after=deny_after
    )
    runner = AlphaSemanticRunner(llm, recovery_dir=tmp_path, step_guards=True)
    left, right = readings(LEFT, RIGHT)
    found = await align_decompositions(left, right, runner=runner, rule=rule)
    return found, llm


def relations(found):
    return {(p.left_mcu_id, p.right_mcu_id): p.relation for p in found.pairs}


@pytest.mark.parametrize(
    ("answers", "reason"),
    [
        ((UNKNOWN_ID, UNKNOWN_ID), "invalid semantic alignment references"),  # refused twice
        # The retry maps a pair the first answer left out: the step guard refuses it.
        ((UNKNOWN_ID, GOOD), "step re-ask changed a verdict or finding"),
        ((MANY_TO_ONE, MANY_TO_ONE), "invalid semantic alignment references"),
        ((COPIES_DIFFER, GOOD), "step re-ask changed a verdict or finding"),
        ((WRONG_VERSION,), "alignment version mismatch"),  # never re-asked
    ],
)
async def test_a_refused_answer_settles_nothing_and_the_run_goes_on(
    answers, reason, tmp_path
) -> None:
    found, llm = await align(*answers, tmp_path=tmp_path)
    silent, _ = await align(call(), tmp_path=tmp_path / "silent")
    # Exactly as a call that maps nothing, apart from the record.
    assert found.model_copy(update={"call_refused": None}) == silent
    assert relations(found) == {k: "UNRESOLVED" for k in relations(silent)}
    assert found.call_refused == CALL_REFUSED_NOTE.format(reason=reason)
    assert len(llm.requests) <= 2  # one re-ask at most, as before
    assert "call_refused" in json.loads(found.model_dump_json())


async def test_an_accepted_answer_records_no_refusal(tmp_path) -> None:
    found, _ = await align(GOOD, tmp_path=tmp_path)
    assert found.call_refused is None
    assert "call_refused" not in json.loads(found.model_dump_json())
    assert relations(found)[("mcu_g", "mcu_bg")] == "EQUIVALENT"


@pytest.mark.parametrize("rule", ["exact-scope-v1", "mutual-best-v1"])
async def test_other_rules_still_end_on_a_refused_answer(rule, tmp_path) -> None:
    v2 = {**UNKNOWN_ID, "prompt_version": "alignment-v2"}
    with pytest.raises(ValueError, match="invalid semantic alignment references|step re-ask"):
        await align(v2, v2, rule=rule, tmp_path=tmp_path)
    with pytest.raises(ValueError, match="alignment version mismatch"):
        await align({**v2, "prompt_version": "alignment-v9"}, rule=rule, tmp_path=tmp_path / "v")


async def test_a_provider_failure_still_ends_the_run(tmp_path) -> None:
    class Failing(QueuedLLM):
        async def generate_structured(self, **kwargs):
            raise RuntimeError("provider down")

    runner = AlphaSemanticRunner(Failing({}), recovery_dir=tmp_path, step_guards=True)
    left, right = readings(LEFT, RIGHT)
    with pytest.raises(RuntimeError):
        await align_decompositions(left, right, runner=runner, rule="call-confirmed-v1")


async def test_a_budget_denial_still_ends_the_run(tmp_path) -> None:
    with pytest.raises(BudgetExhausted):
        await align(GOOD, tmp_path=tmp_path, deny_after=0)
