"""ADR-146, the build thread's three rulings of 1 Jan 2027, each opt-in and byte-identical
when off: repair 3c (a combination endpoint given as a member's feature id names that
member), keeping a baseline quote through a longer quote of the same candidate inside
the same input sentences, and the combination relation rule in the first request."""

import json

import pytest

from novelty_harness.mcu.decomposition_faults import COMBINATION_RELATION_RULE
from novelty_harness.mcu.reask_repairs import COMBINATION_ENDPOINT, repair_answer
from novelty_harness.mcu.typed_decomposition import (
    KEPT_AS_LONGER,
    TYPED_A_VERSION,
    HeldAnswer,
    TypedDecomposition,
    longer_within_sentences,
    typed_kept_faults,
)
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec
from novelty_harness.web.semantic import (
    CONTRACT_COMBINATION_RULE,
    KEEP_LONGER_QUOTE,
    AlphaSemanticRunner,
)
from tests.unit.mcu.test_typed_decomposition import TEXT, answer, idea, typed, with_draw
from tests.unit.web.test_semantic_recovery import SequentialProvider

RULE_3C = frozenset({COMBINATION_ENDPOINT})
FILTER = "The filter holds a carbon layer."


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


# ---- keeping a quote through a longer quote ------------------------------------------


@pytest.mark.parametrize(
    ("quote", "longer", "kept"),
    [
        ("The filter holds a carbon layer", FILTER, True),  # inside its own sentence
        ("holds a carbon", "The filter holds a carbon layer", True),
        # reaches into the next sentence: lost as today
        ("The filter holds a carbon layer.", FILTER + " The carbon layer", False),
        ("The filter holds", FILTER + " The carbon layer is made of coconut shell.", False),
        # a quote over two sentences may grow inside those two only
        (
            "carbon layer. The carbon",
            "The filter holds a carbon layer. The carbon layer is made of coconut shell.",
            True,
        ),
        (FILTER, FILTER, False),  # the same quote is no longer quote
        ("coconut", FILTER, False),  # does not contain it
        ("", FILTER, False),
    ],
)
def test_a_longer_quote_keeps_a_quote_only_inside_its_sentences(quote, longer, kept):
    assert longer_within_sentences(quote, longer, TEXT) is kept


@pytest.mark.parametrize(
    ("quote", "longer", "text", "kept"),
    [
        # a closing quote mark or bracket after the mark still ends the sentence
        ("Then", 'said "stop." Then', 'He said "stop." Then he ran.', False),
        ("Then", "Then he ran.", 'He said "stop." Then he ran.', True),
        ("Filter", "runs.)  Filter", "Pump runs.)  Filter c.", False),
        ("Filter", "x\u2026 Filter", "Pump x\u2026 Filter c.", False),  # an ellipsis sign
        # every kind of line or paragraph break ends one
        ("c", "x\rFilter c", "Pump x\rFilter c y.", False),
        ("c", "x\u2028Filter c", "Pump x\u2028Filter c y.", False),
        ("c", "x\r\nFilter c", "Pump x\r\nFilter c y.", False),
        # a quote starting in the white space between sentences is never kept this way
        (" B c", " B c d.", "A.  B c d.", False),
        ("B c", "B c d.", "A.  B c d.", True),
        # a quote found in two sentences is kept where the longer span lies
        ("c", "B c d.", "A c. B c d.", True),
        ("c", "A c. B c", "A c. B c d.", False),
    ],
)
def test_the_sentence_bound_at_its_edges(quote, longer, text, kept):
    assert longer_within_sentences(quote, longer, text) is kept


def test_a_line_break_ends_a_sentence_too():
    text = "Heading line\nA pump moves water."
    assert not longer_within_sentences("A pump", "Heading line\nA pump", text)
    assert longer_within_sentences("A pump", "A pump moves water.", text)


def _short_filter(data):
    data["candidates"][1]["source_support"] = ["The filter holds a carbon layer"]
    data["candidates"][1]["mcu"]["statement"] = "The filter holds a carbon layer"
    data["candidates"][1]["mcu"]["mechanism"] = "The filter holds a carbon layer"
    return data


def _held(data):
    return [HeldAnswer(typed(data), "refused")]


def test_keeping_off_a_longer_quote_is_a_lost_quote_on_it_is_kept_as_longer():
    held = _held(_short_filter(answer()))
    now = typed(answer())
    assert ("QUOTE", "mcu_filter") in typed_kept_faults(held, now, TEXT)
    on = typed_kept_faults(held, now, TEXT, longer_quote=True)
    assert (KEPT_AS_LONGER, "mcu_filter") in on and ("QUOTE", "mcu_filter") not in on


def _lose(kind, data):
    """``data`` with the one kind of item of the held answer lost that ``kind`` names."""
    filter_ = data["candidates"][1]
    if kind == "ID":
        data["candidates"] = [c for c in data["candidates"] if c is not filter_]
        data["combinations"][0]["combination"]["member_ids"].remove("mcu_filter")
    elif kind == "SENTENCE":
        data["candidates"][3]["behaviours"] = []
    elif kind == "QUESTION":
        data["candidates"][-1]["unresolved_questions"] = []
    elif kind == "KIND":
        filter_["kind"] = "METHOD_STEP"
    elif kind == "TIE":
        filter_["carried_by"] = ["mcu_pump"]
    elif kind == "PARENT":
        filter_["parent_id"] = "mcu_pump"
    return data


@pytest.mark.parametrize("kind", ["ID", "SENTENCE", "QUESTION", "KIND", "TIE", "PARENT"])
def test_keeping_on_every_other_kind_of_loss_is_refused_as_before(kind):
    held = [HeldAnswer(typed(with_draw(_short_filter(answer()))), "refused")]
    now = typed(_lose(kind, with_draw(answer())))
    off = typed_kept_faults(held, now, TEXT)
    on = typed_kept_faults(held, now, TEXT, longer_quote=True)
    assert any(f[0] == kind for f in off) and any(f[0] == kind for f in on)
    # Only the filter's quote may change, and only while the filter stands.
    moved = ("QUOTE", "mcu_filter") if kind != "ID" else None
    assert [f for f in on if f[0] != KEPT_AS_LONGER] == [f for f in off if f != moved]
    assert ((KEPT_AS_LONGER, "mcu_filter") in on) is (kind != "ID")


def test_keeping_on_a_quote_that_reaches_the_next_sentence_is_lost_as_today():
    held = _held(_short_filter(answer()))
    data = answer()
    wide = FILTER + " The carbon layer is made of coconut shell."
    data["candidates"][1]["source_support"] = [wide]
    on = typed_kept_faults(held, typed(data), TEXT, longer_quote=True)
    assert ("QUOTE", "mcu_filter") in on


def test_keeping_on_a_longer_quote_of_another_candidate_keeps_nothing():
    held = _held(_short_filter(answer()))
    data = answer()
    data["candidates"][1]["source_support"] = ["The carbon layer is made of coconut shell."]
    data["candidates"][0]["source_support"].append(FILTER)
    on = typed_kept_faults(held, typed(data), TEXT, longer_quote=True)
    assert ("QUOTE", "mcu_filter") in on


@pytest.mark.asyncio
async def test_keeping_off_refuses_on_accepts_and_records_the_id(tmp_path):
    first = with_draw(answer(), carried_by=("mcu_ghost",))
    first["candidates"][1]["source_support"].append("holds a carbon")
    second = with_draw(answer(), carried_by=("mcu_pump",))
    third = with_draw(answer(), carried_by=("mcu_pump",))
    third["candidates"][1]["source_support"].append("holds a carbon")
    _, off = await run(tmp_path / "off", [first, second, third])
    assert len(off) == 3  # the longer quote alone was refused as a lost one
    assert "TYPED_SOMETHING_OF_AN_EARLIER_ANSWER_WAS_NOT_KEPT" in trusted(off[2])
    rules = frozenset({KEEP_LONGER_QUOTE})
    result, on = await run(tmp_path / "on", [first, second], rules)
    assert len(on) == 2 and isinstance(result, TypedDecomposition)
    record = json.loads((tmp_path / "on" / "part-scope-v1.json").read_text())
    assert record["typed_longer_quotes"] == {"decompose_a": ["mcu_filter"]}
    assert "typed_longer_quotes" not in (tmp_path / "off" / "part-scope-v1.json").read_text()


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
