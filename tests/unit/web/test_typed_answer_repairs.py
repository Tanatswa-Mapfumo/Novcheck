"""ADR-146 pieces 3a and 3b: two 0-call repairs of a typed answer, each opt-in. A quote
that matches exactly one span of the input once white space, quote marks, dashes and
letter case are uniform carries that exact span; a relationship endpoint that equals
the concept of exactly one feature of its part names that feature. Nothing else."""

import json

import pytest

from novelty_harness.mcu.reask_repairs import (
    ENDPOINT_CONCEPT,
    UNIFORM_SPAN,
    repair_answer,
    uniform_span,
)
from novelty_harness.mcu.typed_decomposition import TYPED_A_VERSION, TypedDecomposition
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.unit.mcu.test_typed_decomposition import TEXT, answer, idea, typed, with_draw
from tests.unit.web.test_semantic_recovery import SequentialProvider

BOTH = frozenset({UNIFORM_SPAN, ENDPOINT_CONCEPT})


@pytest.mark.parametrize(
    ("quote", "span"),
    [
        ("a pump moves water through a filter.", "A pump moves water through a filter."),
        ("A pump  moves\nwater through a filter.", "A pump moves water through a filter."),
        ("  The filter holds a carbon layer.  ", "The filter holds a carbon layer."),
        ("Step 1 \u2013 the pump", None),  # a dash for a colon is a change of wording
        ("A pump moves water", None),  # already exact: nothing to repair
        ("A pump pushes water", None),  # other words are never forgiven
        ("the tank", None),  # several matching spans: left as it is
    ],
)
def test_the_uniform_span_is_the_one_exact_span_or_none(quote, span):
    assert uniform_span(quote, TEXT) == span


def test_quote_marks_and_dashes_are_made_uniform_and_the_input_span_is_kept():
    original = 'It is a "fast\u2014cheap" pump. It rests.'
    assert uniform_span("it is a \u201cfast-cheap\u201d pump.", original) == (
        'It is a "fast\u2014cheap" pump.'
    )


def test_a_quote_of_white_space_only_is_never_repaired():
    assert uniform_span("   ", TEXT) is None


def _curly(data):
    data["candidates"][0]["source_support"] = ["a pump moves water  through a filter."]
    data["candidates"][3]["behaviours"] = ["the valve never opens while the pump runs."]
    return data


def test_each_repaired_quote_is_listed_by_rule_and_path_only():
    repaired, done = repair_answer(typed(_curly(answer())), TEXT, frozenset({UNIFORM_SPAN}))
    assert repaired.candidates[0].source_support == ("A pump moves water through a filter.",)
    assert repaired.candidates[3].behaviours == ("The valve never opens while the pump runs.",)
    assert [r.as_json() for r in done] == [
        {"rule": UNIFORM_SPAN, "path": "candidates[0].source_support[0]"},
        {"rule": UNIFORM_SPAN, "path": "candidates[3].behaviours[0]"},
    ]


def test_an_operation_quote_is_repaired_too():
    data = answer()
    data["combinations"][0]["operation"][0]["quote"] = "STEP 1: the pump draws water from the tank."
    repaired, done = repair_answer(typed(data), TEXT, frozenset({UNIFORM_SPAN}))
    assert repaired.combinations[0].operation[0].quote.startswith("Step 1:")
    assert [r.path for r in done] == ["combinations[0].operation[0].quote"]


def _endpoint(data, subject="draws water", obj="f_tank"):
    data["candidates"][-1]["mcu"]["relationships"] = [
        {"subject": subject, "relation": "from", "object": obj}
    ]
    return data


def test_an_endpoint_named_by_its_feature_concept_names_the_feature():
    data = _endpoint(with_draw(answer(), carried_by=("mcu_pump",)), subject="Draws Water")
    repaired, done = repair_answer(typed(data), TEXT, frozenset({ENDPOINT_CONCEPT}))
    relation = repaired.candidates[-1].mcu.relationships[0]
    assert (relation.subject, relation.object) == ("f_draw", "f_tank")
    assert [r.as_json() for r in done] == [
        {"rule": ENDPOINT_CONCEPT, "path": "candidates[9].mcu.relationships[0].subject"}
    ]


def test_an_endpoint_that_two_features_share_or_none_has_is_left_as_it_is():
    data = _endpoint(with_draw(answer(), carried_by=("mcu_pump",)), subject="pump")
    data["candidates"][-1]["mcu"]["features"].append({"feature_id": "f_x", "concept": "tank"})
    data = _endpoint(data, subject="tank")
    model = typed(data)
    assert repair_answer(model, TEXT, frozenset({ENDPOINT_CONCEPT})) == (model, ())
    model = typed(_endpoint(with_draw(answer(), carried_by=("mcu_pump",)), subject="pump"))
    assert repair_answer(model, TEXT, frozenset({ENDPOINT_CONCEPT})) == (model, ())


def test_no_rule_named_means_the_same_answer_and_no_repair():
    model = typed(_curly(answer()))
    assert repair_answer(model, TEXT, frozenset()) == (model, ())
    assert repair_answer(model, TEXT, frozenset({ENDPOINT_CONCEPT})) == (model, ())


async def run(tmp_path, answers, repairs=frozenset()):
    provider = SequentialProvider(answers)
    runner = AlphaSemanticRunner(
        provider, recovery_dir=tmp_path, step_guards=True, answer_repairs=repairs
    )
    result = await runner.run(
        SemanticTaskSpec("decompose_a", TYPED_A_VERSION, TypedDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
    )
    return result, provider.requests


def _support_only():
    # The quote alone differs (the statement stays the exact sentence it supports).
    data = answer()
    data["candidates"][0]["source_support"] = [
        "a pump moves water through a filter.",
        "A pump moves water through a filter.",
    ]
    return data


@pytest.mark.asyncio
async def test_off_the_quote_is_refused_and_re_asked_as_before(tmp_path):
    result, requests = await run(tmp_path, [_support_only(), answer()])
    assert len(requests) == 2 and isinstance(result, TypedDecomposition)
    record = json.loads((tmp_path / "part-scope-v1.json").read_text())
    assert "typed_repairs" not in record


@pytest.mark.asyncio
async def test_on_the_quote_is_repaired_at_0_calls_and_recorded(tmp_path):
    result, requests = await run(tmp_path, [_support_only()], BOTH)
    assert len(requests) == 1
    assert result.candidates[0].source_support[0] == "A pump moves water through a filter."
    record = json.loads((tmp_path / "part-scope-v1.json").read_text())
    assert record["typed_repairs"] == {
        "decompose_a": [
            {"attempt": 1, "rule": UNIFORM_SPAN, "path": "candidates[0].source_support[0]"}
        ]
    }


@pytest.mark.asyncio
async def test_on_an_endpoint_by_concept_is_repaired_at_0_calls(tmp_path):
    data = _endpoint(with_draw(answer(), carried_by=("mcu_pump",)), subject="draws water")
    off, off_requests = await run(
        tmp_path / "off", [data, with_draw(answer(), carried_by=("mcu_pump",))]
    )
    assert len(off_requests) == 2
    result, requests = await run(tmp_path / "on", [data], BOTH)
    assert len(requests) == 1
    assert result.candidates[-1].mcu.relationships[0].subject == "f_draw"


@pytest.mark.asyncio
async def test_on_with_nothing_to_repair_the_request_bytes_equal_off(tmp_path):
    _, off = await run(tmp_path / "off", [answer()])
    _, on = await run(tmp_path / "on", [answer()], BOTH)
    assert json.dumps(off, default=str, sort_keys=True) == json.dumps(
        on, default=str, sort_keys=True
    )
    assert "typed_repairs" not in (tmp_path / "on" / "part-scope-v1.json").read_text()


def test_an_endpoint_that_is_an_id_in_another_case_is_never_read_as_a_concept():
    # Review finding 1: features {pump: "water", f_water: "pump"}; "Pump" is the id
    # pump in another case, so it is not repointed to f_water (which would link
    # f_water to itself).
    data = with_draw(answer(), carried_by=("mcu_pump",))
    data["candidates"][-1]["mcu"]["features"] = [
        {"feature_id": "pump", "concept": "water"},
        {"feature_id": "f_water", "concept": "pump"},
    ]
    model = typed(_endpoint(data, subject="Pump", obj="f_water"))
    assert repair_answer(model, TEXT, frozenset({ENDPOINT_CONCEPT})) == (model, ())


def test_a_repair_never_makes_a_link_from_a_feature_to_itself():
    data = with_draw(answer(), carried_by=("mcu_pump",))
    model = typed(_endpoint(data, subject="draws water", obj="f_draw"))
    assert repair_answer(model, TEXT, frozenset({ENDPOINT_CONCEPT})) == (model, ())


@pytest.mark.parametrize(
    ("quote", "original"),
    [
        ("It is 5' long.", "It is 5\u2032 long."),  # a prime is not a quote mark
        ("A 5 k part.", "A 5 \u212a part."),  # the Kelvin sign is not a capital k
        ("A 5 \u03c9 part.", "A 5 \u2126 part."),  # nor the Ohm sign a capital omega
    ],
)
def test_only_quote_marks_dashes_white_space_and_letter_case_are_made_uniform(quote, original):
    assert uniform_span(quote, original) is None


def test_the_fold_refusal_is_still_chained_to_its_cause(monkeypatch):
    # Review finding 2: FOLD_REFUSED keeps the fold's own refusal as its cause.
    from novelty_harness.mcu import decomposition
    from novelty_harness.mcu.typed_decomposition import FOLD_REFUSED, typed_faults, validate_typed

    def refuse(result, original):
        raise ValueError("the fold's own refusal")

    monkeypatch.setattr(decomposition, "validate_decomposition", refuse)
    model = typed(answer())
    assert [m for m, _ in typed_faults(model, TEXT)] == [FOLD_REFUSED]
    with pytest.raises(ValueError, match=FOLD_REFUSED) as caught:
        validate_typed(model, TEXT)
    assert str(caught.value.__cause__) == "the fold's own refusal"


def test_a_repair_toward_an_id_given_in_another_case_is_not_made_either():
    # Confirmation minor: pump -> F_DRAW would become f_draw -> F_DRAW, a self-link.
    data = with_draw(answer(), carried_by=("mcu_pump",))
    model = typed(_endpoint(data, subject="draws water", obj="F_DRAW"))
    assert repair_answer(model, TEXT, frozenset({ENDPOINT_CONCEPT})) == (model, ())


def test_an_endpoint_equal_to_a_part_id_is_never_read_as_a_concept():
    # The Mac's read W, F1 (same bound in 3b): a feature whose concept is a part's id.
    data = with_draw(answer(), carried_by=("mcu_pump",))
    data["candidates"][-1]["mcu"]["features"].append(
        {"feature_id": "f_named", "concept": "MCU_Carbon"}
    )
    model = typed(_endpoint(data, subject="mcu_carbon"))
    assert repair_answer(model, TEXT, frozenset({ENDPOINT_CONCEPT})) == (model, ())


@pytest.mark.asyncio
async def test_each_repair_is_also_a_journal_event_and_refusals_stay_apart(tmp_path):
    # The Mac's read W, F3.
    from novelty_harness.web.semantic import REPAIR_JOURNAL, REPAIR_POLICY

    await run(tmp_path, [_support_only()], BOTH)
    rows = [json.loads(x) for x in (tmp_path / REPAIR_JOURNAL).read_text().splitlines()]
    assert rows == [
        {
            "policy": REPAIR_POLICY,
            "task": "decompose_a",
            "attempt": 1,
            "rule": UNIFORM_SPAN,
            "path": "candidates[0].source_support[0]",
        }
    ]
    assert not (tmp_path / "recovery-attempts.jsonl").exists()
    await run(tmp_path / "none", [answer()], BOTH)
    assert not (tmp_path / "none" / REPAIR_JOURNAL).exists()


@pytest.mark.parametrize(
    ("quote", "original", "span"),
    [
        ("CAT", "Concatenate the logs.", None),  # inside a word: left
        ("concat", "Concatenate the logs.", None),  # ends inside a word: left
        ("ATE the", "Concatenate the logs.", None),  # begins inside a word: left
        ("CAT", "A Cat and concatenate.", "Cat"),  # the in-word lookalike is no match
        ("CAFE", "Try cafe\u0301 now.", None),  # a decomposed accent is part of the word
        ("CONCATENATE the", "Concatenate the logs.", "Concatenate the"),
        ('"hello"', "She said \u201cHello\u201d twice.", "\u201cHello\u201d"),
        ("the LOGS.", "Concatenate the logs.", "the logs."),
    ],
)
def test_a_repaired_span_begins_and_ends_at_a_word_boundary(quote, original, span):
    # The Mac's read W, F6.
    assert uniform_span(quote, original) == span
