"""ADR-146, the build thread's rulings of 1 Jan 2027 that stand, each opt-in and
byte-identical when off: repair 3c (a combination endpoint given as a member's feature id
names that member) and the combination relation rule in the first request."""

import json

import pytest

from novelty_harness.mcu.decomposition_faults import COMBINATION_RELATION_RULE
from novelty_harness.mcu.reask_repairs import COMBINATION_ENDPOINT, repair_answer
from novelty_harness.mcu.typed_decomposition import TYPED_A_VERSION, TypedDecomposition
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec
from novelty_harness.web.semantic import CONTRACT_COMBINATION_RULE, AlphaSemanticRunner
from tests.unit.mcu.test_typed_decomposition import TEXT, answer, idea, typed
from tests.unit.web.test_semantic_recovery import SequentialProvider

RULE_3C = frozenset({COMBINATION_ENDPOINT})


async def run(tmp_path, answers, rules=frozenset()):
    provider = SequentialProvider(answers)
    runner = AlphaSemanticRunner(
        provider,
        recovery_dir=tmp_path,
        step_guards=True,
        answer_repairs=rules,
        reask_rules=rules,
    )
    result = await runner.run(
        SemanticTaskSpec("decompose_a", TYPED_A_VERSION, TypedDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
    )
    return result, provider.requests


def trusted(request) -> str:
    return "\n".join(b.text for b in request["context"] if b.trusted_instruction)


def _linked(subject="f_pump", obj="f_filter"):
    data = answer()
    data["combinations"][0]["combination"]["relationships"] = [
        {"subject": subject, "relation": "moves water through", "object": obj}
    ]
    return data


# ---- repair 3c -------------------------------------------------------------------


def test_3c_a_member_feature_id_names_its_member_and_is_recorded_by_path():
    repaired, done = repair_answer(typed(_linked()), TEXT, RULE_3C)
    relation = repaired.combinations[0].combination.relationships[0]
    assert (relation.subject, relation.object) == ("mcu_pump", "mcu_filter")
    assert [r.as_json() for r in done] == [
        {
            "rule": COMBINATION_ENDPOINT,
            "path": "combinations[0].combination.relationships[0].subject",
        },
        {
            "rule": COMBINATION_ENDPOINT,
            "path": "combinations[0].combination.relationships[0].object",
        },
    ]


def test_3c_a_member_id_is_left_and_only_the_feature_id_is_repaired():
    repaired, done = repair_answer(typed(_linked(subject="mcu_pump")), TEXT, RULE_3C)
    relation = repaired.combinations[0].combination.relationships[0]
    assert (relation.subject, relation.object) == ("mcu_pump", "mcu_filter")
    assert [r.path.rsplit(".", 1)[1] for r in done] == ["object"]


def test_3c_a_feature_of_a_part_that_is_not_a_member_is_left_as_it_is():
    data = _linked()
    data["combinations"][0]["combination"]["member_ids"].remove("mcu_filter")
    model = typed(data)
    repaired, done = repair_answer(model, TEXT, RULE_3C)
    assert repaired.combinations[0].combination.relationships[0].object == "f_filter"
    assert [r.path.rsplit(".", 1)[1] for r in done] == ["subject"]


def test_3c_a_feature_id_two_parts_declare_or_none_declares_is_left_as_it_is():
    data = _linked(obj="f_nothing")
    data["candidates"][1]["mcu"]["features"].append({"feature_id": "f_pump", "concept": "pump"})
    model = typed(data)
    assert repair_answer(model, TEXT, RULE_3C) == (model, ())


def test_3c_a_feature_id_a_member_and_a_non_member_both_declare_is_left():
    data = _linked(obj="f_shared")
    data["candidates"][1]["mcu"]["features"].append({"feature_id": "f_shared", "concept": "filter"})
    data["candidates"][2]["mcu"]["features"].append({"feature_id": "f_shared", "concept": "shell"})
    assert "mcu_carbon" not in data["combinations"][0]["combination"]["member_ids"]
    repaired, done = repair_answer(typed(data), TEXT, RULE_3C)
    assert repaired.combinations[0].combination.relationships[0].object == "f_shared"
    assert [r.path.rsplit(".", 1)[1] for r in done] == ["subject"]


def test_3c_never_repeats_a_relationship_the_combination_already_gives():
    data = _linked()
    data["combinations"][0]["combination"]["relationships"].insert(
        0, {"subject": "mcu_pump", "relation": "moves water through", "object": "mcu_filter"}
    )
    model = typed(data)
    assert repair_answer(model, TEXT, RULE_3C) == (model, ())


def test_3c_never_makes_a_link_from_a_member_to_itself():
    data = _linked(obj="f_pump2")
    data["candidates"][0]["mcu"]["features"].append({"feature_id": "f_pump2", "concept": "water"})
    model = typed(data)
    assert repair_answer(model, TEXT, RULE_3C) == (model, ())


def test_3c_off_or_nothing_to_repair_gives_the_same_answer():
    model = typed(_linked())
    assert repair_answer(model, TEXT, frozenset()) == (model, ())
    plain = typed(answer())
    assert repair_answer(plain, TEXT, RULE_3C) == (plain, ())


@pytest.mark.asyncio
async def test_3c_off_the_endpoint_is_refused_on_it_is_repaired_at_0_calls(tmp_path):
    _, off = await run(tmp_path / "off", [_linked(), answer()])
    assert len(off) == 2
    assert "GRAPH_ENDPOINT_NOT_DECLARED" in trusted(off[1])
    result, on = await run(tmp_path / "on", [_linked()], RULE_3C)
    assert len(on) == 1
    relation = result.combinations[0].combination.relationships[0]
    assert (relation.subject, relation.object) == ("mcu_pump", "mcu_filter")
    record = json.loads((tmp_path / "on" / "part-scope-v1.json").read_text())
    assert [r["rule"] for r in record["typed_repairs"]["decompose_a"]] == [COMBINATION_ENDPOINT] * 2


# ---- the combination relation rule in the first request -----------------------------


@pytest.mark.asyncio
async def test_the_fifth_piece_puts_the_rule_in_the_first_request_only_when_named(tmp_path):
    _, off = await run(tmp_path / "off", [answer()])
    _, on = await run(tmp_path / "on", [answer()], frozenset({CONTRACT_COMBINATION_RULE}))
    rule = COMBINATION_RELATION_RULE.strip()
    assert rule not in trusted(off[0])
    assert rule in trusted(on[0])
    head, tail = trusted(off[0]).split("\nRequired native protocol")
    assert trusted(on[0]) == head + " " + rule + "\nRequired native protocol" + tail


def test_3c_a_value_equal_to_any_part_id_is_left_even_when_a_member_declares_it():
    # The Mac's read W, F1: feature "mcu_carbon" on mcu_pump; the link mcu_carbon to
    # f_filter must not become mcu_pump to mcu_filter.
    data = _linked(subject="mcu_carbon")
    data["candidates"][0]["mcu"]["features"].append({"feature_id": "mcu_carbon", "concept": "c"})
    assert "mcu_carbon" not in data["combinations"][0]["combination"]["member_ids"]
    repaired, done = repair_answer(typed(data), TEXT, RULE_3C)
    relation = repaired.combinations[0].combination.relationships[0]
    assert (relation.subject, relation.object) == ("mcu_carbon", "mcu_filter")
    assert [r.path.rsplit(".", 1)[1] for r in done] == ["object"]


def test_3c_a_value_equal_to_a_part_id_in_another_case_is_left_too():
    # The Mac's read W2, F1: "MCU_CARBON" on mcu_pump while a part mcu_carbon exists.
    data = _linked(subject="MCU_CARBON")
    data["candidates"][0]["mcu"]["features"].append({"feature_id": "MCU_CARBON", "concept": "c"})
    data["candidates"][1]["mcu"]["mcu_id"] = "mcu_carbon"
    repaired, done = repair_answer(typed(data), TEXT, RULE_3C)
    relation = repaired.combinations[0].combination.relationships[0]
    assert relation.subject == "MCU_CARBON"
    assert "subject" not in [r.path.rsplit(".", 1)[1] for r in done]
