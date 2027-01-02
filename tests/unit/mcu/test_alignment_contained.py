"""ADR-149 (research rule align-contained-unmatched-v1): a part of A and a part of B that
no rule paired, whose quotes contain one another, are shown to one more alignment call.
Code never pairs them itself; a pair the call does not settle is dropped again. Without
the rule nothing changes."""

import pytest

from novelty_harness.adjudication.disagreement_scope import (
    ALIGN_CONTAINED,
    DisagreementScope,
)
from novelty_harness.domain.enums import TraceStatus
from novelty_harness.mcu.alignment import (
    CONTAINED_CALL_REFUSED_NOTE,
    CONTAINED_KEPT,
    CONTAINED_NOTE,
    align_decompositions,
)
from novelty_harness.runtime.semantic.structured import SemanticRunner
from scripts import live_smoke
from tests.fixtures.phase2 import RecordedLLM
from tests.unit.mcu.test_alignment_call_confirmed import call, part, readings

SHORT = "A brass hinge lets the gate swing."
LONG = "A brass hinge lets the gate swing open."
OTHER = "A brass hinge lets the gate swing open when the latch lifts."
FRAME = "The frame holds a row of oak slats."


class Answers(RecordedLLM):
    """One recorded alignment answer per call, in order (the last one repeats)."""

    def __init__(self, *answers):
        super().__init__({"align_mcus": answers[0] if answers else call()})
        self.answers = list(answers)

    async def generate_structured(self, *, task, schema, context, config):
        if task == "align_mcus" and self.answers:
            self.responses[task] = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )


def _readings(*, twin=False, overlapping=False):
    left = [part("mcu_hinge", [SHORT], ["hinge"])]
    right = [part("mcu_brass", [LONG], ["brass hinge"])]
    if twin:  # a second B part whose quote also holds A's
        right.append(part("mcu_other", [OTHER], ["latch"]))
    if overlapping:  # a pair the first call is shown (shared concept, different parts)
        left.append(part("mcu_frame", [FRAME], ["frame", "slats"]))
        right.append(part("mcu_bframe", [FRAME], ["frame", "row"]))
    return readings(left, right)


PAIR = ("mcu_hinge", "mcu_brass")


async def _align(left, right, llm, *, on):
    return await align_decompositions(
        left,
        right,
        runner=SemanticRunner(llm),
        rule="call-confirmed-v2",
        **({"contained_unmatched": True} if on else {}),
    )


def _calls(llm):
    return [r for r in llm.requests if r[0] == "align_mcus"]


def _listed(request):
    return next(b.text for b in request[2] if b.label in ("pairs_to_check", "unresolved_pairs"))


async def test_off_the_contained_parts_stay_unmatched_and_no_call_is_made():
    llm = Answers()
    found = await _align(*_readings(), llm, on=False)
    assert found.pairs == () and found.unmatched_left == ("mcu_hinge",)
    assert not _calls(llm)


async def test_on_a_pair_the_call_maps_is_settled_with_its_note():
    llm = Answers(call(PAIR))
    found = await _align(*_readings(), llm, on=True)
    [pair] = found.pairs
    assert (pair.left_mcu_id, pair.right_mcu_id) == PAIR
    assert pair.relation in CONTAINED_KEPT and CONTAINED_NOTE in pair.structural_reasons
    assert found.unmatched_left == () and found.unmatched_right == ()
    [request] = _calls(llm)
    assert "mcu_hinge" in _listed(request)  # shown in pairs_to_check


async def test_on_a_pair_the_call_does_not_map_is_dropped_again():
    left, right = _readings()
    off = await _align(left, right, Answers(), on=False)
    on = await _align(left, right, Answers(call()), on=True)
    assert on == off


async def test_a_part_mapped_to_two_parts_settles_neither():
    left, right = _readings(twin=True)
    llm = Answers(call(PAIR, ("mcu_hinge", "mcu_other")))
    found = await _align(left, right, llm, on=True)
    assert found == await _align(left, right, Answers(), on=False)


async def test_a_refused_answer_settles_nothing():
    left, right = _readings()
    llm = Answers(call(("mcu_hinge", "mcu_nowhere")))
    found = await _align(left, right, llm, on=True)
    # the Mac's read A9-F1: the record says the second call was refused, and why
    assert found.contained_call_refused == CONTAINED_CALL_REFUSED_NOTE.format(
        reason="invalid semantic alignment references"
    )
    assert found.call_refused is None and "contained_call_refused" in found.model_dump_json()
    off = await _align(left, right, Answers(), on=False)
    assert found.model_copy(update={"contained_call_refused": None}) == off
    assert "contained_call_refused" not in off.model_dump_json()


async def test_the_first_call_is_unchanged_and_the_added_pairs_get_their_own():
    left, right = _readings(overlapping=True)
    off_llm = Answers(call())
    off = await _align(left, right, off_llm, on=False)
    on_llm = Answers(call(), call(PAIR))
    on = await _align(left, right, on_llm, on=True)
    first_off, first_on, second = *_calls(off_llm), *_calls(on_llm)
    assert first_on == first_off
    assert "mcu_frame" not in _listed(second) and "mcu_hinge" in _listed(second)
    assert [p for p in on.pairs if CONTAINED_NOTE not in p.structural_reasons] == list(off.pairs)


async def test_the_rule_needs_call_confirmed_alignment_everywhere():
    left, right = _readings()
    with pytest.raises(ValueError, match="call-confirmed"):
        await align_decompositions(left, right, rule="exact-scope-v1", contained_unmatched=True)
    with pytest.raises(ValueError, match="needs call-confirmed-v2 alignment"):
        await align_decompositions(left, right, rule="call-confirmed-v1", contained_unmatched=True)
    with pytest.raises(ValueError, match="needs call-confirmed-v2"):
        DisagreementScope(graph_digest="0" * 64, items=(), rules=(ALIGN_CONTAINED,))
    assert live_smoke._rules_conflict([ALIGN_CONTAINED])
    assert not live_smoke._rules_conflict([ALIGN_CONTAINED, "call-confirmed-v2"])
    from novelty_harness.intake.pipeline import UnderstandingComponents

    with pytest.raises(ValueError, match="needs call-confirmed-v2 alignment"):
        UnderstandingComponents(None, contained_unmatched=True)  # type: ignore[arg-type]


async def test_the_guarded_web_runner_lets_the_second_call_map_its_listed_pairs(tmp_path):
    # Review finding 1: the runner's step guard checks against the pairs listed.
    from novelty_harness.web.semantic import AlphaSemanticRunner

    llm = Answers(call(PAIR))
    found = await align_decompositions(
        *_readings(),
        runner=AlphaSemanticRunner(llm, recovery_dir=tmp_path, step_guards=True),
        rule="call-confirmed-v2",
        contained_unmatched=True,
    )
    [pair] = found.pairs
    assert (pair.left_mcu_id, pair.right_mcu_id) == PAIR
    assert len(_calls(llm)) == 1  # no re-ask


async def test_the_guarded_runner_still_refuses_a_pair_outside_the_list(tmp_path):
    from novelty_harness.web.semantic import AlphaSemanticRunner

    left, right = _readings()
    llm = Answers(call(("mcu_hinge", "mcu_nowhere")))
    found = await align_decompositions(
        left,
        right,
        runner=AlphaSemanticRunner(llm, recovery_dir=tmp_path, step_guards=True),
        rule="call-confirmed-v2",
        contained_unmatched=True,
    )
    assert found.contained_call_refused is not None
    off = await _align(left, right, Answers(), on=False)
    assert found.model_copy(update={"contained_call_refused": None}) == off


def test_guard_pairs_are_candidate_pairs_unless_the_contained_pairs_are_listed():
    from novelty_harness.mcu.alignment import candidate_pairs, guard_pairs, listed_pairs

    left, right = _readings(overlapping=True)
    assert guard_pairs(left, right, []) == candidate_pairs(left, right)
    first = [(p.left_mcu_id, p.right_mcu_id) for p in candidate_pairs(left, right)]
    assert guard_pairs(left, right, first) == candidate_pairs(left, right)
    [only] = guard_pairs(left, right, [PAIR])
    assert (only.left_mcu_id, only.right_mcu_id) == PAIR
    assert listed_pairs('[{"left_mcu_id": "a", "right_mcu_id": "b"}]') == [("a", "b")]
    assert listed_pairs("not json") == [] and listed_pairs("[1]") == [] and listed_pairs(None) == []


class SecondFails(Answers):
    """The first call answers; the contained-quote call's answer cannot be read, or the
    provider fails on it."""

    def __init__(self, first, mode):
        super().__init__(first)
        self.mode = mode

    async def generate_structured(self, *, task, schema, context, config):
        listed = "".join(b.text for b in context if b.label == "pairs_to_check")
        if task == "align_mcus" and "mcu_hinge" in listed:  # the contained-quote call
            self.requests.append((task, schema, tuple(context), config))
            result = self.result({"not": "an alignment"})
            if self.mode == "failure":
                failed = result.call.model_copy(update={"status": TraceStatus.FAILURE})
                result = result.model_copy(update={"call": failed})
            return result
        return await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )


async def test_an_unreadable_second_answer_adds_no_pair_and_is_recorded():
    # The Mac's read L-F1: the first call's alignment stands, as ADR-170 does.
    from novelty_harness.mcu.alignment import CONTAINED_CALL_UNREADABLE

    left, right = _readings()
    found = await _align(left, right, SecondFails(call(), "unreadable"), on=True)
    assert found.contained_call_refused == CONTAINED_CALL_REFUSED_NOTE.format(
        reason=CONTAINED_CALL_UNREADABLE
    )
    off = await _align(left, right, Answers(), on=False)
    assert found.model_copy(update={"contained_call_refused": None}) == off


async def test_a_provider_failure_on_the_second_call_still_ends_the_step():
    from novelty_harness.runtime.semantic.structured import SemanticOutputValidationError

    left, right = _readings()
    with pytest.raises(SemanticOutputValidationError) as caught:
        await _align(left, right, SecondFails(call(), "failure"), on=True)
    assert caught.value.audit.validation_state == "PROVIDER_FAILURE"
