"""ADR-095: Gate A's answer is kept for identical inputs; every distinct input is still
validated, and a refusal is never kept."""

import pytest

from novelty_harness.adjudication import gates
from novelty_harness.adjudication.gates import evaluate_gate_a
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from tests.unit.adjudication.test_gates import (
    packet,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)


def test_identical_inputs_give_the_same_answer_from_one_validation(
    packet: AdjudicationCasePacket,  # noqa: F811
) -> None:
    gates._evaluate_gate_a_json.cache_clear()  # pyright: ignore[reportPrivateUsage]
    profile = packet.target_profiles[0]
    target = TargetRef(kind=profile.target_kind, id=profile.target_id)
    first = evaluate_gate_a(packet, target)
    copy = AdjudicationCasePacket.model_validate_json(packet.model_dump_json())
    again = evaluate_gate_a(copy, TargetRef(kind=profile.target_kind, id=profile.target_id))
    assert again == first
    info = gates._evaluate_gate_a_json.cache_info()  # pyright: ignore[reportPrivateUsage]
    assert (info.misses, info.hits) == (1, 1)


def test_a_refusal_is_raised_every_time_and_never_kept(
    packet: AdjudicationCasePacket,  # noqa: F811
) -> None:
    gates._evaluate_gate_a_json.cache_clear()  # pyright: ignore[reportPrivateUsage]
    absent = TargetRef(kind="MCU", id="mcu_absent_from_packet")
    for _ in range(2):
        with pytest.raises(ValueError, match="Gate A target is absent from the sealed packet"):
            evaluate_gate_a(packet, absent)
    info = gates._evaluate_gate_a_json.cache_info()  # pyright: ignore[reportPrivateUsage]
    assert (info.misses, info.hits, info.currsize) == (2, 0, 0)


def test_each_distinct_target_is_validated_on_its_own(
    packet: AdjudicationCasePacket,  # noqa: F811
) -> None:
    gates._evaluate_gate_a_json.cache_clear()  # pyright: ignore[reportPrivateUsage]
    targets = [TargetRef(kind=p.target_kind, id=p.target_id) for p in packet.target_profiles]
    assert len(targets) > 1
    answers = [evaluate_gate_a(packet, target) for target in targets]
    assert [finding.target_id for finding, _ in answers] == [t.id for t in targets]
    info = gates._evaluate_gate_a_json.cache_info()  # pyright: ignore[reportPrivateUsage]
    assert (info.misses, info.hits) == (len(targets), 0)


def test_kept_answers_are_shared_so_they_must_stay_immutable() -> None:
    """Review 19 Dec: repeated calls return the very same objects. Every model in the
    answer must stay frozen with only immutable field types, or one caller's change
    would reach every other caller."""
    import typing

    from novelty_harness.adjudication.gates import GateAFinding
    from novelty_harness.adjudication.needs import InputClarificationNeed

    immutable = (str, int, float, bool, type(None))
    for model in (GateAFinding, InputClarificationNeed, TargetRef):
        assert model.model_config.get("frozen") is True, model.__name__
        for name, field in model.model_fields.items():
            pending = [field.annotation]
            while pending:
                kind = pending.pop()
                origin = typing.get_origin(kind)
                if origin is typing.Literal:
                    continue
                if origin is None:
                    assert kind in immutable or (
                        isinstance(kind, type)
                        and hasattr(kind, "model_config")
                        and kind.model_config.get("frozen") is True
                    ), f"{model.__name__}.{name}: {kind!r}"
                    continue
                assert origin not in (list, dict, set), f"{model.__name__}.{name}: {kind!r}"
                pending.extend(a for a in typing.get_args(kind) if a is not Ellipsis)
