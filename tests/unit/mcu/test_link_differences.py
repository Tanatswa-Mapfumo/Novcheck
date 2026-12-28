"""ADR-129 (research rule link-differences-to-combination-v1): a call-confirmed pair that
is strictly best for both parts and has no twin in either reading (nor a swappable
confirmed pair) is one part even when its links differ; the difference is moved to the
combinations holding it. Every other pair is judged exactly as before."""

import pytest

from novelty_harness.mcu.alignment import (
    LINK_DIFFERENCE_PREFIX,
    LINK_WORDING_PREFIX,
    align_decompositions,
)
from novelty_harness.mcu.critic import ReconciliationProposal
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.reconciliation import (
    COMBINATION_DISAGREEMENT,
    derive_reconciliation_result,
)
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase2 import RecordedLLM, candidate, decomposition, reconciliation_proposal
from tests.unit.mcu.test_alignment_call_confirmed import call

# Rule 5 quotes overlap only from four words up (review m1).
X, W, Z = "The first quoted sentence here.", "The second quoted sentence here.", "Another one."

PROV = {"kind": "implemented", "component": "decomposition", "detail": "d"}
BOTH = (("F1", "F1"), ("F2", "F2"))


def linked(mcu_id, excerpts, concepts, links, label="Thing"):
    """Right parts are worded apart (mechanism), so the original rule leaves the pair
    UNRESOLVED and the call is asked, as in run 16."""
    c = candidate(mcu_id, statement=excerpts[0])
    if mcu_id.startswith("mcu_q") or mcu_id == "mcu_s":
        c["mcu"]["mechanism"] = "Worded another way."
    c["source_support"] = list(excerpts)
    c["mcu"]["label"] = label
    c["mcu"]["features"] = [
        {"feature_id": f"F{i}", "concept": x} for i, x in enumerate(concepts, 1)
    ]
    c["mcu"]["relationships"] = [{"subject": s, "relation": r, "object": o} for s, r, o in links]
    return c


def combo(cid, members, quote):
    return {
        "combination": {
            "combination_id": cid,
            "label": "Together",
            "statement": quote,
            "member_ids": list(members),
            "relationships": [],
            "provenance": PROV,
        },
        "source_support": [quote],
    }


def readings(left, right, *, combos=True):
    lc = [combo("comb_l", [c["mcu"]["mcu_id"] for c in left], X)] if combos else []
    rc = [combo("comb_r", [c["mcu"]["mcu_id"] for c in right], X)] if combos else []
    return (
        MCUDecomposition.model_validate(
            decomposition("INDEPENDENCE_FOCUSED", left, combinations=lc)
        ),
        MCUDecomposition.model_validate(
            decomposition("RELATIONSHIP_FOCUSED", right, combinations=rc)
        ),
    )


async def align(left, right, *pairs, moved=True, rule="call-confirmed-v1"):
    llm = RecordedLLM({"align_mcus": call(*pairs)})
    found = await align_decompositions(
        left, right, runner=SemanticRunner(llm), rule=rule, links_to_combination=moved
    )
    return found, {(p.left_mcu_id, p.right_mcu_id): p for p in found.pairs}


# One true part each side, linked in opposite directions, plus a second part each side.
P = linked("mcu_p", [X], ["alpha", "beta"], [("F1", "DRIVES", "F2")])
Q = linked("mcu_q", [X], ["alpha", "beta"], [("F2", "DRIVES", "F1")])
R = linked("mcu_r", [W], ["gamma"], [])
S = linked("mcu_s", [W], ["gamma"], [])
PAIRS = (("mcu_p", "mcu_q", BOTH), ("mcu_r", "mcu_s"))


async def test_without_the_rule_the_pair_stays_distinct() -> None:
    left, right = readings([P, R], [Q, S])
    _, found = await align(left, right, *PAIRS, moved=False)
    assert found[("mcu_p", "mcu_q")].relation == "DISTINCT"


async def test_a_strictly_best_pair_with_different_links_is_one_part_with_a_note() -> None:
    left, right = readings([P, R], [Q, S])
    _, found = await align(left, right, *PAIRS)
    pair = found[("mcu_p", "mcu_q")]
    assert pair.relation == "EQUIVALENT"
    (note,) = [n for n in pair.relationship_differences if n.startswith(LINK_DIFFERENCE_PREFIX)]
    assert "alpha drives beta" in note and "beta drives alpha" in note


async def test_links_worded_apart_on_the_same_concepts_only_note_the_wording() -> None:
    q = linked("mcu_q", [X], ["alpha", "beta"], [("F1", "POWERS", "F2")])
    left, right = readings([P, R], [q, S])
    _, found = await align(left, right, *PAIRS)
    pair = found[("mcu_p", "mcu_q")]
    assert pair.relation == "EQUIVALENT"
    assert any(n.startswith(LINK_WORDING_PREFIX) for n in pair.relationship_differences)
    assert not any(n.startswith(LINK_DIFFERENCE_PREFIX) for n in pair.relationship_differences)


async def test_the_same_concepts_with_quotes_that_do_not_overlap_are_a_difference() -> None:
    q = linked("mcu_q", [Z], ["alpha", "beta"], [("F1", "POWERS", "F2")])
    left, right = readings([P, R], [q, S])
    _, found = await align(left, right, *PAIRS)
    pair = found[("mcu_p", "mcu_q")]
    assert pair.relation == "EQUIVALENT"
    assert any(n.startswith(LINK_DIFFERENCE_PREFIX) for n in pair.relationship_differences)


async def test_a_tied_pair_stays_distinct() -> None:
    # A second right part equal by score to q: the pair is only tied-best.
    q2 = linked("mcu_q2", [X], ["alpha", "beta"], [("F1", "DRIVES", "F2")])
    left, right = readings([P, R], [Q, q2, S])
    _, found = await align(left, right, *PAIRS)
    assert found[("mcu_p", "mcu_q")].relation != "EQUIVALENT"


async def test_twin_components_keep_their_links_decisive() -> None:
    """The attack: two parts of one reading with the same features, told apart only by
    their links. The call maps them crosswise; quotes make the wrong pairs strictly
    best. The guard keeps both wrong pairs DISTINCT."""
    p1 = linked("mcu_p1", [X], ["alpha", "beta"], [("F1", "DRIVES", "F2")])
    p2 = linked("mcu_p2", [W], ["alpha", "beta"], [("F2", "DRIVES", "F1")])
    q1 = linked("mcu_q1", [W], ["alpha", "beta"], [("F1", "DRIVES", "F2")])
    q2 = linked("mcu_q2", [X], ["alpha", "beta"], [("F2", "DRIVES", "F1")])
    left, right = readings([p1, p2], [q1, q2])
    wrong = (("mcu_p1", "mcu_q2", BOTH), ("mcu_p2", "mcu_q1", BOTH))
    _, found = await align(left, right, *wrong)
    for key in (("mcu_p1", "mcu_q2"), ("mcu_p2", "mcu_q1")):
        assert found[key].relation == "DISTINCT"


async def test_near_twins_the_call_maps_crosswise_stay_distinct() -> None:
    """Review M1: one concept renamed, so the parts are not exact twins; the swap guard
    keeps both crosswise pairs DISTINCT."""
    p1 = linked("mcu_p1", [X], ["alpha", "beta"], [("F1", "DRIVES", "F2")])
    p2 = linked("mcu_p2", [W], ["alpha", "beta stem"], [("F2", "DRIVES", "F1")])
    q1 = linked("mcu_q1", [W], ["alpha", "beta"], [("F1", "DRIVES", "F2")])
    q2 = linked("mcu_q2", [X], ["alpha", "beta stem"], [("F2", "DRIVES", "F1")])
    left, right = readings([p1, p2], [q1, q2])
    wrong = (("mcu_p1", "mcu_q2", BOTH), ("mcu_p2", "mcu_q1", BOTH))
    _, found = await align(left, right, *wrong)
    for key in (("mcu_p1", "mcu_q2"), ("mcu_p2", "mcu_q1")):
        assert found[key].relation == "DISTINCT"


@pytest.mark.parametrize("variant", ["one_wrong_mapped", "cycle"])
async def test_review_round_2_wrong_merges_stay_distinct(variant) -> None:
    """Review round 2: the swap guard looks at every scored pair, not only confirmed
    ones; a single wrong mapping and a three-part cycle both keep their links."""
    if variant == "one_wrong_mapped":
        p1 = linked("mcu_p1", [X], ["alpha", "beta"], [("F1", "DRIVES", "F2")])
        p2 = linked("mcu_p2", [W], ["alpha", "beta stem"], [("F2", "DRIVES", "F1")])
        q1 = linked("mcu_q1", [W], ["alpha", "beta"], [("F1", "DRIVES", "F2")])
        q2 = linked("mcu_q2", [X], ["alpha", "beta stem"], [("F2", "DRIVES", "F1")])
        left, right = readings([p1, p2], [q1, q2])
        wrong = (("mcu_p1", "mcu_q2", BOTH),)
        keys = [("mcu_p1", "mcu_q2")]
    else:
        quotes = [X, W, "The third quoted sentence here."]
        ps = [
            linked(f"mcu_p{i}", [quotes[i]], [f"a{i}", f"b{i}"], [("F1", "DRIVES", "F2")])
            for i in range(3)
        ]
        qs = [
            linked(f"mcu_q{i}", [quotes[i - 1]], [f"a{i}", f"c{i}"], [("F2", "DRIVES", "F1")])
            for i in range(3)
        ]
        left, right = readings(ps, qs)
        wrong = tuple((f"mcu_p{i}", f"mcu_q{(i + 1) % 3}", BOTH) for i in range(3))
        keys = [(f"mcu_p{i}", f"mcu_q{(i + 1) % 3}") for i in range(3)]
    _, found = await align(left, right, *wrong)
    for key in keys:
        if key in found:
            assert found[key].relation != "EQUIVALENT"


async def test_review_round_3_a_one_sided_rival_keeps_the_links() -> None:
    """A second left part scores with q too (it shares q's quote); only the links tell
    which left part q is, so the pair stays DISTINCT."""
    p2 = linked("mcu_p2", [X], ["alpha", "beta stem"], [("F2", "DRIVES", "F1")])
    left, right = readings([P, p2, R], [Q, S])
    _, found = await align(left, right, *PAIRS)
    assert found[("mcu_p", "mcu_q")].relation == "DISTINCT"


async def test_review_round_4_a_rival_formed_by_statement_alone_keeps_the_links() -> None:
    """A second left part shares only q's statement (score 0, but a formed pair)."""
    p2 = linked("mcu_p2", ["The fourth quoted sentence here."], ["delta", "epsilon"], [])
    q = linked("mcu_q", [X], ["alpha", "beta"], [("F2", "DRIVES", "F1")])
    p2["mcu"]["statement"] = q["mcu"]["statement"] = "The same statement for both."
    left, right = readings([P, p2, R], [q, S])
    _, found = await align(left, right, *PAIRS)
    assert ("mcu_p2", "mcu_q") in found  # the statement alone formed the pair
    assert found[("mcu_p", "mcu_q")].relation == "DISTINCT"


async def test_a_part_in_no_reading_combination_is_still_judged_at_reconciliation() -> None:
    # Whether a combination holds the part is known only once the readings are
    # reconciled; with none, the pair keeps an item on its parts (below).
    left, right = readings([P, R], [Q, S], combos=False)
    _, found = await align(left, right, *PAIRS)
    assert found[("mcu_p", "mcu_q")].relation == "EQUIVALENT"


async def test_the_rule_needs_call_confirmed_alignment() -> None:
    left, right = readings([P, R], [Q, S])
    with pytest.raises(ValueError, match="call-confirmed"):
        await align_decompositions(left, right, rule="mutual-best-v1", links_to_combination=True)


def _proposal(combinations):
    data = reconciliation_proposal(
        [P, R], left_ids=("mcu_p", "mcu_r"), right_ids=("mcu_q", "mcu_s")
    )
    for item in data["resolutions"]:
        item["output_mcu_ids"] = {"mcu_q": ["mcu_p"], "mcu_s": ["mcu_r"]}.get(
            item["input_mcu_id"], [item["input_mcu_id"]]
        )
    data["combinations"] = combinations
    return ReconciliationProposal.model_validate(data)


async def test_reconciliation_puts_the_difference_on_each_holding_combination() -> None:
    left, right = readings([P, R], [Q, S])
    aligned, _ = await align(left, right, *PAIRS)
    held = derive_reconciliation_result(
        left, right, aligned, _proposal([combo("comb_x", ["mcu_p", "mcu_r"], X)])
    )
    assert held.unresolved_disagreements == (COMBINATION_DISAGREEMENT + "mcu_p, mcu_r",)
    assert not any(t.startswith("mcu_p/") for t in held.unresolved_disagreements)
    # No holding combination: it stays an item on the pair, traced to its parts as
    # the DISTINCT pair was (see test_disagreement_scope_links below).
    alone = derive_reconciliation_result(left, right, aligned, _proposal([]))
    (text,) = alone.unresolved_disagreements
    assert text.startswith("mcu_p/mcu_q: links differ; " + LINK_DIFFERENCE_PREFIX)


async def test_rule5_links_agree_on_linked_members_and_overlapping_quotes() -> None:
    def rc(cid, links, quote):
        c = combo(cid, ["mcu_p", "mcu_r"] if cid.endswith("l") else ["mcu_q", "mcu_s"], quote)
        c["combination"]["relationships"] = [
            {"subject": s, "relation": r, "object": o} for s, r, o in links
        ]
        return c

    # Exercised through derive_reconciliation_result with both readings' combinations.
    lp = [("mcu_p", "SWITCHES", "mcu_r")]
    worded = [("mcu_q", "TURNS ON", "mcu_s")]
    reverse = [("mcu_s", "SWITCHES", "mcu_q")]
    for right_links, right_quote, rule5, agrees in (
        (worded, X, True, True),
        (worded, X, False, False),
        (worded, Z, True, False),
        (reverse, X, True, False),
        ([], X, True, True),
    ):
        left = MCUDecomposition.model_validate(
            decomposition("INDEPENDENCE_FOCUSED", [P, R], combinations=[rc("c_l", lp, X)])
        )
        right = MCUDecomposition.model_validate(
            decomposition(
                "RELATIONSHIP_FOCUSED", [Q, S], combinations=[rc("c_r", right_links, right_quote)]
            )
        )
        aligned, _ = await align(left, right, *PAIRS, moved=False)
        result = derive_reconciliation_result(
            left, right, aligned, _proposal([]), combination_links_rule5=rule5
        )
        linked_items = [
            t for t in result.unresolved_disagreements if t.startswith(COMBINATION_DISAGREEMENT)
        ]
        assert (not linked_items) == agrees, (right_links, right_quote, rule5)


def test_disagreement_scope_links_traces_the_kept_item_to_the_pair_parts() -> None:
    from novelty_harness.adjudication.disagreement_scope import derive_disagreement_scope
    from novelty_harness.mcu.overrides import create_mcu_version
    from novelty_harness.mcu.reconciliation import links_differ_text
    from novelty_harness.runtime.tracing.hashing import canonical_hash
    from tests.fixtures.phase1 import FIXED_TIME
    from tests.unit.adjudication.test_disagreement_scope import _reconciled

    graph, idea, reconciliation, _, texts = _reconciled()
    note = LINK_DIFFERENCE_PREFIX + "A: a drives b; B: b drives a"
    first, *rest = reconciliation.alignment.pairs
    settled = first.model_copy(
        update={"relation": "EQUIVALENT", "relationship_differences": (note,)}
    )
    text = links_differ_text(first.left_mcu_id, first.right_mcu_id, [note])
    unresolved = tuple(text if t == texts["pair"] else t for t in graph.unresolved_disagreements)
    graph = graph.model_copy(update={"unresolved_disagreements": unresolved})
    reconciliation = reconciliation.model_copy(
        update={
            "alignment": reconciliation.alignment.model_copy(update={"pairs": (settled, *rest)}),
            "unresolved_disagreements": unresolved,
        }
    )
    version = create_mcu_version(
        mcus=graph.mcus,
        combinations=graph.combinations,
        source_reconciliation_hash=canonical_hash(reconciliation),
        created_at=FIXED_TIME,
        created_by="test",
    )
    scope = derive_disagreement_scope(graph, idea, reconciliation, version)
    (item,) = [i for i in scope.items if i.text == text]
    assert (item.reach, item.part_ids) == ("PARTS", ("mcu_control",))
