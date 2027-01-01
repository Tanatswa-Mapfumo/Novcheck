"""ADR-147 (research rule whole-idea-fold-v1): the two readings' whole-idea combinations
become one combination target, with everything of both kept; off, byte-identical."""

from typing import Any

import pytest

from novelty_harness.adjudication.disagreement_scope import (
    TYPED_DECOMPOSITION,
    WHOLE_IDEA_FOLD,
    DisagreementScope,
)
from novelty_harness.mcu.critic import validate_criticism
from novelty_harness.mcu.reference_models import ReconciliationPlanV1
from novelty_harness.mcu.reference_reconciliation import construct_reconciliation
from novelty_harness.mcu.source_inventory import build_source_inventory
from novelty_harness.mcu.typed_decomposition import fold
from novelty_harness.mcu.whole_idea_fold import (
    WholeIdeaFold,
    whole_idea_fold,
    whole_idea_ids,
)
from scripts import live_smoke
from tests.fixtures.reference_batch import identity_reference_plan
from tests.unit.mcu.test_typed_decomposition import WRAP_TEXT, _shape, combo, idea, typed

A_WHOLE = "The purifier cleans water at home."
B_WHOLE = "The purifier never runs dry."


def _readings(
    b_statement: str = B_WHOLE,
    extra: list[dict[str, Any]] | None = None,
    before: list[dict[str, Any]] | None = None,
):
    a = _shape("AS_ANSWERED", "INDEPENDENCE_FOCUSED")
    b = _shape("AS_ANSWERED", "RELATIONSHIP_FOCUSED")
    b["combinations"] = [
        *(before or []),
        combo("comb_whole_b", ["mcu_pump", "mcu_filter"], [b_statement], whole=True),
        *(extra or []),
    ]
    return typed(a), typed(b)


def _with_pair(reading):
    """Reading B with one more, ordinary combination (after the typed fold)."""
    (whole,) = reading.combinations
    pair = whole.model_copy(
        update={
            "combination": whole.combination.model_copy(
                update={"combination_id": "comb_pair", "statement": B_WHOLE, "features": ()}
            ),
            "source_support": (B_WHOLE,),
        }
    )
    return reading.model_copy(update={"combinations": (*reading.combinations, pair)})


def _built(a, b, rule: bool, pair: bool = False):
    readings = [fold(m)[0] for m in (a, b)]
    if pair:
        readings[1] = _with_pair(readings[1])
    cir = idea(WRAP_TEXT)
    inventory = build_source_inventory(cir, *readings)
    plan = identity_reference_plan(inventory)
    strategy = {r.ref_id: (r.strategy, r.owner_id) for r in inventory.references}
    group_of = {
        strategy[r["source_ref_id"]][1]: r["output_group_ids"]
        for r in plan["resolutions"]
        if strategy[r["source_ref_id"]][0] == "INDEPENDENCE_FOCUSED"
    }
    used = set()
    for r in plan["resolutions"]:
        kind, owner = strategy[r["source_ref_id"]]
        if kind == "RELATIONSHIP_FOCUSED":
            r["output_group_ids"] = group_of[owner]
        used.update(r["output_group_ids"])
    plan["groups"] = [g for g in plan["groups"] if g["group_id"] in used]
    ids = (whole_idea_ids(fold(a)[1]), whole_idea_ids(fold(b)[1])) if rule else None
    built = construct_reconciliation(
        cir, inventory, ReconciliationPlanV1.model_validate(plan), whole_idea=ids
    )
    return built, readings, ids


def test_off_two_whole_idea_combinations_with_different_statements_are_two_targets():
    built, _, _ = _built(*_readings(), rule=False)
    assert len(built.combinations) == 2


def test_on_they_are_one_combination_holding_everything_of_both():
    built, _, _ = _built(*_readings(), rule=True)
    (joined,) = built.combinations
    assert joined.combination.statement == A_WHOLE  # the first reading's statement
    assert joined.source_support == (A_WHOLE, B_WHOLE)  # both readings' quotes, A first
    assert len(joined.combination.member_ids) == 2
    # both source combinations lead to it
    assert {line.combination_id for line in built.combination_lineage} == {
        joined.combination.combination_id
    }
    assert len(built.combination_lineage) == 2


def test_off_is_byte_identical_to_no_rule_and_to_a_rule_with_nothing_to_fold():
    plain, _, _ = _built(*_readings(), rule=False)
    again, _, _ = _built(*_readings(), rule=False)
    assert plain.model_dump_json() == again.model_dump_json()
    a, b = _readings()
    readings = [fold(m)[0] for m in (a, b)]
    # a reading with no named whole-idea combination: nothing folds
    assert whole_idea_fold(*readings, (frozenset(), whole_idea_ids(fold(b)[1]))) is None
    assert whole_idea_fold(*readings, None) is None


def test_two_named_whole_idea_combinations_in_one_reading_fold_nothing():
    a, b = _readings()
    readings = [fold(m)[0] for m in (a, b)]
    # an id the reading does not hold is not counted
    loose = (whole_idea_ids(fold(a)[1]), frozenset({"comb_whole_b", "comb_absent"}))
    assert whole_idea_fold(*readings, loose) == WholeIdeaFold("comb_whole", "comb_whole_b")
    readings[1] = _with_pair(readings[1])
    two = (whole_idea_ids(fold(a)[1]), frozenset({"comb_whole_b", "comb_pair"}))
    assert whole_idea_fold(*readings, two) is None


def test_another_combination_is_never_folded():
    built, _, _ = _built(*_readings(), rule=True, pair=True)
    statements = sorted(c.combination.statement for c in built.combinations)
    assert statements == [A_WHOLE, B_WHOLE]  # the joined whole idea and the other one
    joined = next(c for c in built.combinations if c.combination.statement == A_WHOLE)
    assert joined.source_support == (A_WHOLE, B_WHOLE)


def test_the_native_check_refuses_a_fold_that_drops_a_quote_of_either_reading():
    built, readings, ids = _built(*_readings(), rule=True)
    fold_ = whole_idea_fold(*readings, ids)
    from novelty_harness.mcu.critic import (
        STRUCTURAL_TESTS,
        ReconciliationProposal,
        StructuralTestResult,
    )
    from novelty_harness.mcu.prompts import CRITIC_VERSION

    (joined,) = built.combinations
    lost = joined.model_copy(update={"source_support": (A_WHOLE,)})
    proposal = ReconciliationProposal(
        prompt_version=CRITIC_VERSION,
        candidates=built.candidates,
        combinations=(lost,),
        resolutions=built.resolutions,
        structural_tests=tuple(
            StructuralTestResult.model_validate(
                {
                    "test_name": name,
                    "mcu_ids": [],
                    "passed": None,
                    "severity": "MATERIAL",
                    "explanation": "pending",
                }
            )
            for name in STRUCTURAL_TESTS
        ),
        unresolved_disagreements=(),
    )
    with pytest.raises(ValueError, match="meaningful combination"):
        validate_criticism(proposal, idea(WRAP_TEXT), *readings, whole_idea=fold_)
    kept = proposal.model_copy(update={"combinations": (joined,)})
    validate_criticism(kept, idea(WRAP_TEXT), *readings, whole_idea=fold_)
    # without the fold the same joined combination loses reading B's whole idea
    with pytest.raises(ValueError, match="meaningful combination"):
        validate_criticism(kept, idea(WRAP_TEXT), *readings)


def test_the_rule_needs_the_typed_decomposition_everywhere_it_is_named():
    with pytest.raises(ValueError, match="needs typed-decomposition-v1"):
        DisagreementScope(graph_digest="0" * 64, items=(), rules=(WHOLE_IDEA_FOLD,))
    assert live_smoke._rules_conflict([WHOLE_IDEA_FOLD])
    assert not live_smoke._rules_conflict(sorted((TYPED_DECOMPOSITION, WHOLE_IDEA_FOLD)))
    from novelty_harness.intake.pipeline import UnderstandingComponents

    with pytest.raises(ValueError, match="needs the typed decomposition"):
        UnderstandingComponents(None, whole_idea_fold=True)  # type: ignore[arg-type]


def test_the_ids_are_those_that_stand_after_the_typed_fold():
    """Separate review, finding 1: an ordinary combination on the same members listed
    before the whole idea gives the standing combination its id; the fold still joins."""
    pair = combo("comb_pair_b", ["mcu_pump", "mcu_filter"], [B_WHOLE])
    a, b = _readings(before=[pair])
    assert whole_idea_ids(fold(b)[1]) == frozenset({"comb_pair_b"})
    built, _, _ = _built(a, b, rule=True)
    (joined,) = built.combinations
    assert joined.source_support == (A_WHOLE, B_WHOLE)
