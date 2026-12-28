"""ADR-120 (Proposed): the alignment call confirms which parts are one; the score guards."""

from novelty_harness.mcu.alignment import (
    ALIGNMENT_V3_VERSION,
    CONFIRMED_NOTE,
    SEPARATE_RELATION,
    align_decompositions,
)
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase2 import RecordedLLM, candidate, decomposition

X, W, Z, V = "Sentence X here.", "Sentence W here.", "Sentence Z here.", "Sentence V here."


def part(mcu_id, excerpts, concepts, mechanism=None):
    c = candidate(mcu_id, statement=excerpts[0])
    c["source_support"] = list(excerpts)
    c["mcu"]["mechanism"] = mechanism
    c["mcu"]["features"] = [
        {"feature_id": f"F{i}", "concept": x} for i, x in enumerate(concepts, 1)
    ]
    c["mcu"]["relationships"] = []
    return c


def readings(left, right):
    return (
        MCUDecomposition.model_validate(decomposition("INDEPENDENCE_FOCUSED", left)),
        MCUDecomposition.model_validate(decomposition("RELATIONSHIP_FOCUSED", right)),
    )


F1 = (("F1", "F1"),)


def call(*pairs):
    """Each pair is (left, right) mapping F1 to F1, or (left, right, feature pairs)."""
    return {
        "prompt_version": ALIGNMENT_V3_VERSION,
        "mappings": [
            {
                "left_mcu_id": p[0],
                "right_mcu_id": p[1],
                "feature_pairs": [
                    {"left_feature_id": x, "right_feature_id": y}
                    for x, y in (p[2] if len(p) > 2 else F1)
                ],
                "explanation": "e",
            }
            for p in pairs
        ],
    }


async def align(left, right, *pairs, rule="call-confirmed-v1"):
    llm = RecordedLLM({"align_mcus": call(*pairs)})
    found = await align_decompositions(left, right, runner=SemanticRunner(llm), rule=rule)
    return {(p.left_mcu_id, p.right_mcu_id): p for p in found.pairs}, llm


def relations(found):
    return {k: p.relation for k, p in found.items()}


# Two true parts, each worded apart, plus a cross pair through a shared excerpt.
LEFT = [part("mcu_g", [X], ["gear"]), part("mcu_w", [W], ["widget"])]
RIGHT = [part("mcu_bg", [X], ["gear"], "m"), part("mcu_bw", [W, X], ["widget"], "n")]


async def test_a_call_that_maps_nothing_changes_nothing() -> None:
    left, right = readings(LEFT, RIGHT)
    original = await align_decompositions(left, right)
    found, _ = await align(left, right)
    assert relations(found) == {(p.left_mcu_id, p.right_mcu_id): p.relation for p in original.pairs}


async def test_mapped_best_pairs_settle_and_the_cross_pair_is_shown_not_counted() -> None:
    left, right = readings(LEFT, RIGHT)
    found, llm = await align(left, right, ("mcu_g", "mcu_bg"), ("mcu_w", "mcu_bw"))
    assert found[("mcu_g", "mcu_bw")].relation == SEPARATE_RELATION
    assert len(found) == 3
    for key in (("mcu_g", "mcu_bg"), ("mcu_w", "mcu_bw")):
        assert found[key].relation not in ("UNRESOLVED", SEPARATE_RELATION)
        assert CONFIRMED_NOTE in found[key].structural_reasons
        assert any(n.startswith("Worded differently") for n in found[key].relationship_differences)
    # The request names its new block and version; the original rule's is unchanged.
    (request,) = llm.requests
    assert "pairs_to_check" in str(request) and ALIGNMENT_V3_VERSION in str(request)


async def test_the_original_rule_request_is_unchanged() -> None:
    left, right = readings(LEFT, RIGHT)
    llm = RecordedLLM({"align_mcus": {"prompt_version": "alignment-v2", "mappings": []}})
    await align_decompositions(left, right, runner=SemanticRunner(llm))
    assert "unresolved_pairs" in str(llm.requests[0]) and "pairs_to_check" not in str(
        llm.requests[0]
    )


async def test_many_to_one_or_swapped_mappings_settle_nothing() -> None:
    left, right = readings(LEFT, RIGHT)
    found, _ = await align(left, right, ("mcu_g", "mcu_bw"), ("mcu_w", "mcu_bw"))
    assert all(p.relation == "UNRESOLVED" for p in found.values())
    found, _ = await align(left, right, ("mcu_g", "mcu_bg"), ("mcu_g", "mcu_bw"))
    assert all(p.relation == "UNRESOLVED" for p in found.values())


async def test_a_mapped_pair_that_is_not_best_stays_as_judged() -> None:
    # g-bg shares an excerpt and a concept (3); g-bw shares only the excerpt (2).
    left, right = readings(LEFT, RIGHT)
    found, _ = await align(left, right, ("mcu_g", "mcu_bw"))
    assert found[("mcu_g", "mcu_bw")].relation == "UNRESOLVED"
    assert CONFIRMED_NOTE not in found[("mcu_g", "mcu_bw")].structural_reasons


async def test_a_tie_is_broken_only_by_the_call() -> None:
    left, right = readings(
        [part("mcu_s", [Z], [])],
        [part("mcu_bs", [Z], ["switch"], "m"), part("mcu_bt", [Z, V], ["timer"], "n")],
    )
    found, _ = await align(left, right)
    assert relations(found) == {
        ("mcu_s", "mcu_bs"): "UNRESOLVED",
        ("mcu_s", "mcu_bt"): "UNRESOLVED",
    }
    found, _ = await align(left, right, ("mcu_s", "mcu_bs", ()))
    assert found[("mcu_s", "mcu_bs")].relation != "UNRESOLVED"
    assert found[("mcu_s", "mcu_bt")].relation == "UNRESOLVED"  # bt has no other partner


async def test_a_mapping_of_an_unlisted_pair_is_refused() -> None:
    left, right = readings(LEFT, RIGHT)
    # ADR-123: refused, so the call settles nothing (the run is not ended).
    found, _ = await align(left, right, ("mcu_w", "mcu_bg"))  # no shared text or concept
    assert set(relations(found).values()) == {"UNRESOLVED"}


async def test_an_original_equivalent_pair_is_never_re_paired() -> None:
    left, right = readings(
        [part("mcu_g", [X], ["gear"], "m")],
        [part("mcu_bg", [X], ["gear"], "m"), part("mcu_bw", [X, W], ["gear", "w"], "n")],
    )
    original = await align_decompositions(left, right)
    assert {p.relation for p in original.pairs} >= {"EQUIVALENT"}
    found, _ = await align(left, right, ("mcu_g", "mcu_bw"))
    assert found[("mcu_g", "mcu_bg")].relation == "EQUIVALENT"
    assert CONFIRMED_NOTE not in found[("mcu_g", "mcu_bw")].structural_reasons


def test_the_fault_names_use_the_v3_block() -> None:
    from novelty_harness.mcu.alignment import AlignmentProposal, candidate_pairs
    from novelty_harness.mcu.alignment_faults import alignment_faults

    left, right = readings(LEFT, RIGHT)
    proposal = AlignmentProposal.model_validate(call(("mcu_w", "mcu_bg")))
    (fault,) = alignment_faults(
        "invalid semantic alignment references", proposal, candidate_pairs(left, right)
    )
    assert fault == "mappings[0]: its pair is not in pairs_to_check"


def test_separate_pairs_are_shown_and_never_counted() -> None:
    from novelty_harness.reporting.background_notice import BackgroundNotice
    from novelty_harness.reporting.reader import _wording_lines

    lines = _wording_lines(
        BackgroundNotice(items=(), wording=(("mcu_g", "mcu_bw", SEPARATE_RELATION, ()),))
    )
    assert any("kept as two different parts" in line for line in lines)
    assert lines[-1] == "- Reading A's part mcu\\_g and reading B's part mcu\\_bw."


L2 = [
    part("mcu_a1", [X, Z], ["lever", "lid"], "m"),
    part("mcu_a2", [Y := "Sentence Y."], ["hinge", "lid"], "n"),
]


async def test_a_silent_call_never_makes_a_pair_separate() -> None:
    # Review M1: two original EQUIVALENT pairs and two cross pairs.
    left, right = readings(
        L2,
        [part("mcu_b1", [X], ["lever", "lid"], "m"), part("mcu_b2", [Y, Z], ["hinge", "lid"], "n")],
    )
    original = await align_decompositions(left, right)
    for runner in (None, SemanticRunner(RecordedLLM({"align_mcus": call()}))):
        found = await align_decompositions(left, right, runner=runner, rule="call-confirmed-v1")
        assert [p.relation for p in found.pairs] == [p.relation for p in original.pairs]


async def test_an_ambiguous_equivalent_pair_settles_nothing() -> None:
    # Review M2.
    left, right = readings(
        [part("mcu_a1", [X], ["lever", "lid"], "m"), part("mcu_a2", [Y, X], ["hinge", "lid"], "n")],
        [
            part("mcu_b1", [X], ["lever", "lid"], "m"),
            part("mcu_b1x", [X], ["lever", "lid"], "m"),
            part("mcu_b2", [Y], ["hinge", "lid"], "n"),
        ],
    )
    original = await align_decompositions(left, right)
    found = await align_decompositions(left, right, rule="call-confirmed-v1")
    assert [p.relation for p in found.pairs] == [p.relation for p in original.pairs]


async def test_a_mapping_must_name_real_features_and_judges_with_them() -> None:
    # Review M3: disjoint concepts on a shared excerpt.
    left, right = readings(
        [part("mcu_a", [Z], ["panel", "bracket"], "glued")],
        [part("mcu_b", [Z], ["fan", "motor"], "bolted")],
    )
    for feature_pairs in ((), (("F9", "F7"),)):
        found, _ = await align(left, right, ("mcu_a", "mcu_b", feature_pairs))
        assert found[("mcu_a", "mcu_b")].relation == "UNRESOLVED"
    found, _ = await align(left, right, ("mcu_a", "mcu_b", (("F1", "F1"),)))
    assert found[("mcu_a", "mcu_b")].relation == "OVERLAPPING"  # one concept named the same
    found, _ = await align(left, right, ("mcu_a", "mcu_b", (("F1", "F1"), ("F2", "F2"))))
    assert found[("mcu_a", "mcu_b")].relation == "EQUIVALENT"


def linked(mcu_id, excerpts, concepts, links, mechanism=None):
    c = part(mcu_id, excerpts, concepts, mechanism)
    c["mcu"]["relationships"] = [{"subject": s, "relation": "LIFTS", "object": o} for s, o in links]
    return c


async def test_a_many_to_one_feature_mapping_confirms_nothing() -> None:
    # Second review N1 (i): A's spring mapped to both B's spring and B's device.
    left, right = readings(
        [part("mcu_aw", [W], ["widget", "spring"])],
        [part("mcu_bdev", [W, Z], ["widget", "spring", "device"])],
    )
    original = await align_decompositions(left, right)
    found, _ = await align(
        left, right, ("mcu_aw", "mcu_bdev", (("F1", "F1"), ("F2", "F2"), ("F2", "F3")))
    )
    assert [p.relation for p in found.values()] == [p.relation for p in original.pairs]


async def test_a_cross_wired_mapping_never_hides_a_reversed_link() -> None:
    # Second review N1 (ii): cog lifts lid against lid lifts cog, worded apart.
    left, right = readings(
        [linked("mcu_a", [Z], ["cog", "lid"], [("F1", "F2")])],
        [linked("mcu_b", [Z], ["cog", "lid"], [("F2", "F1")], "m")],
    )
    found, _ = await align(left, right, ("mcu_a", "mcu_b", (("F1", "F2"), ("F2", "F1"))))
    assert found[("mcu_a", "mcu_b")].relation == "DISTINCT"


async def test_a_mapping_many_to_one_by_name_confirms_nothing() -> None:
    # Third review: "spring" and "Spring" are one name.
    left, right = readings(
        [part("mcu_aw", [W], ["widget", "spring", "Spring"])],
        [part("mcu_bdev", [W, Z], ["widget", "coil", "device"])],
    )
    original = await align_decompositions(left, right)
    found, _ = await align(left, right, ("mcu_aw", "mcu_bdev", (("F2", "F2"), ("F3", "F3"))))
    assert [p.relation for p in found.values()] == [p.relation for p in original.pairs]
