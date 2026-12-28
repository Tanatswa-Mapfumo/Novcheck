import json
from typing import Literal

from pydantic import ConfigDict

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.domain.ids import MCUId
from novelty_harness.domain.mcu import MCU
from novelty_harness.mcu.models import MCUCandidate, MCUDecomposition
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticRunner, SemanticTaskSpec

ALIGNMENT_VERSION = "alignment-v2"
# ADR-118 (Proposed): how cross-reading pairs are judged. "exact-scope-v1" is the
# original rule; "mutual-best-v1" pairs each part only with its mutual best match.
AlignmentRule = Literal["exact-scope-v1", "mutual-best-v1"]
ALIGNMENT_RULES: tuple[AlignmentRule, ...] = ("exact-scope-v1", "mutual-best-v1")
SCOPE_FIELDS = ("mechanism", "purpose", "object_or_target", "intended_effect", "context")
MUTUAL_BEST_NOTE = "Paired as each other's only best match by excerpts and feature concepts"
WORDING_NOTE = "Worded differently ({field}): A: {left}; B: {right}"
ALIGNMENT_INSTRUCTION = (
    "Map equivalent feature concepts for unresolved MCU pairs. "
    "Return mappings only for pairs listed in unresolved_pairs, "
    "at most one mapping per listed pair; never return a mapping for a pair "
    "that is not listed. Omit a listed pair when its concepts are not equivalent. "
    "Never infer equivalence from text similarity or topology alone; "
    "preserve directed predicates and material scope. prompt_version: " + ALIGNMENT_VERSION
)


class MCUAlignmentPair(ContractModel):
    model_config = ConfigDict(frozen=True)
    left_mcu_id: MCUId
    right_mcu_id: MCUId
    relation: Literal[
        "EQUIVALENT",
        "OVERLAPPING",
        "LEFT_SUBSUMES_RIGHT",
        "RIGHT_SUBSUMES_LEFT",
        "DISTINCT",
        "UNRESOLVED",
    ]
    structural_reasons: tuple[NonBlankText, ...]
    relationship_differences: tuple[NonBlankText, ...]


class DecompositionAlignment(ContractModel):
    model_config = ConfigDict(frozen=True)
    pairs: tuple[MCUAlignmentPair, ...]
    unmatched_left: tuple[MCUId, ...]
    unmatched_right: tuple[MCUId, ...]
    prompt_version: NonBlankText = ALIGNMENT_VERSION


class FeaturePair(ContractModel):
    model_config = ConfigDict(frozen=True)
    left_feature_id: NonBlankText
    right_feature_id: NonBlankText


class SemanticMapping(ContractModel):
    model_config = ConfigDict(frozen=True)
    left_mcu_id: MCUId
    right_mcu_id: MCUId
    feature_pairs: tuple[FeaturePair, ...]
    explanation: NonBlankText


# ADR-056: exact native message -> fixed (category, note), used by AlphaSemanticRunner.
ALIGNMENT_NOTES: dict[str, tuple[str, str]] = {
    "invalid semantic alignment references": (
        "ALIGNMENT_REFERENCES",
        "Give at most one mapping per (left_mcu_id, right_mcu_id) pair, and map only pairs "
        "listed in the unresolved_pairs block; never use another MCU ID or pair.",
    ),
}
ALIGNMENT_TERMINAL = frozenset({"alignment version mismatch", "unsupported alignment rule"})


class AlignmentProposal(ContractModel):
    model_config = ConfigDict(frozen=True)
    prompt_version: NonBlankText
    mappings: tuple[SemanticMapping, ...]


def normalized(text: str | None) -> str:
    return " ".join((text or "").casefold().split())


def signature(mcu: MCU) -> frozenset[tuple[str, str, str]]:
    concepts = {f.feature_id: normalized(f.concept) for f in mcu.features}
    return frozenset(
        (concepts[r.subject], normalized(r.relation), concepts[r.object]) for r in mcu.relationships
    )


def _scope(mcu: MCU) -> tuple[str, ...]:
    return tuple(
        normalized(v)
        for v in (
            mcu.mechanism,
            mcu.purpose,
            mcu.object_or_target,
            mcu.intended_effect,
            mcu.context,
        )
    )


def _compare(left: MCUCandidate, right: MCUCandidate) -> MCUAlignmentPair | None:
    a, b = left.mcu, right.mcu
    fa = frozenset(normalized(f.concept) for f in a.features)
    fb = frozenset(normalized(f.concept) for f in b.features)
    sa, sb = signature(a), signature(b)
    support_overlap = bool(set(left.source_support) & set(right.source_support))
    if not support_overlap and not fa & fb and normalized(a.statement) != normalized(b.statement):
        return None
    relation: Literal[
        "EQUIVALENT",
        "OVERLAPPING",
        "LEFT_SUBSUMES_RIGHT",
        "RIGHT_SUBSUMES_LEFT",
        "DISTINCT",
        "UNRESOLVED",
    ] = "UNRESOLVED"
    differences: tuple[str, ...] = ()
    if _scope(a) != _scope(b):
        differences = ("Material mechanism/purpose/effect/context differs",)
    elif fa == fb and sa == sb and (bool(sa) or normalized(a.statement) == normalized(b.statement)):
        relation = "EQUIVALENT"
    elif fa == fb and sa != sb:
        relation = "DISTINCT"
        differences = ("Directed relationship signatures differ",)
    elif fb < fa and sb <= sa:
        relation = "LEFT_SUBSUMES_RIGHT"
        differences = ("Left graph contains more structure; merge/split disagreement",)
    elif fa < fb and sa <= sb:
        relation = "RIGHT_SUBSUMES_LEFT"
        differences = ("Right graph contains more structure; merge/split disagreement",)
    elif fa & fb:
        relation = "OVERLAPPING"
        differences = ("Partially overlapping features or relationships",)
    else:
        differences = ("Concept correspondence unresolved; topology alone is insufficient",)
    return MCUAlignmentPair(
        left_mcu_id=a.mcu_id,
        right_mcu_id=b.mcu_id,
        relation=relation,
        structural_reasons=("Compared exact support, feature concepts, directed links and scope",),
        relationship_differences=differences,
    )


def _relation_without_scope(
    left: MCUCandidate, right: MCUCandidate
) -> tuple[
    Literal["EQUIVALENT", "OVERLAPPING", "LEFT_SUBSUMES_RIGHT", "RIGHT_SUBSUMES_LEFT", "DISTINCT"],
    tuple[str, ...],
]:
    """The original relation rules with the free-text scope comparison left out."""
    a, b = left.mcu, right.mcu
    fa = frozenset(normalized(f.concept) for f in a.features)
    fb = frozenset(normalized(f.concept) for f in b.features)
    sa, sb = signature(a), signature(b)
    if fa == fb and sa == sb and (bool(sa) or normalized(a.statement) == normalized(b.statement)):
        return "EQUIVALENT", ()
    if fa == fb and sa != sb:
        return "DISTINCT", ("Directed relationship signatures differ",)
    if fb < fa and sb <= sa:
        return "LEFT_SUBSUMES_RIGHT", (
            "Left graph contains more structure; merge/split disagreement",
        )
    if fa < fb and sa <= sb:
        return "RIGHT_SUBSUMES_LEFT", (
            "Right graph contains more structure; merge/split disagreement",
        )
    return "OVERLAPPING", ("Partially overlapping features or relationships",)


def match_score(left: MCUCandidate, right: MCUCandidate) -> int:
    """Symmetric: 2 per excerpt both parts quote exactly, 1 per pair of different
    excerpts where one holds the other, 1 per shared feature concept. Labels never count."""
    same = set(left.source_support) & set(right.source_support)
    held = sum(
        1
        for x in set(left.source_support)
        for y in set(right.source_support)
        if x != y and (x in y or y in x)
    )
    return 2 * len(same) + held + len(_shared_concepts(left, right))


def _shared_concepts(left: MCUCandidate, right: MCUCandidate) -> set[str]:
    return {normalized(f.concept) for f in left.mcu.features} & {
        normalized(f.concept) for f in right.mcu.features
    }


def _only_best(scores: dict[str, int]) -> str | None:
    top = max(scores.values(), default=0)
    best = [key for key, value in scores.items() if value == top]
    return best[0] if top > 0 and len(best) == 1 else None


SCOPE_DIFFERS = "Material mechanism/purpose/effect/context differs"
FIELD_WORDS = {
    "mechanism": "how it works",
    "purpose": "purpose",
    "object_or_target": "what it acts on",
    "intended_effect": "intended effect",
    "context": "setting",
}
SETTLING = frozenset({"EQUIVALENT", "DISTINCT"})
REBUILT_REASON = (
    "Compared exact support, feature concepts and directed links; "
    "free-text scope compared as wording only"
)


def _wording_notes(left: MCU, right: MCU) -> tuple[str, ...]:
    return tuple(
        WORDING_NOTE.format(
            field=FIELD_WORDS[field],
            left=getattr(left, field) or "(none)",
            right=getattr(right, field) or "(none)",
        )
        for field in SCOPE_FIELDS
        if normalized(getattr(left, field)) != normalized(getattr(right, field))
    )


def apply_mutual_best(
    pairs: list[MCUAlignmentPair],
    left: MCUDecomposition,
    right: MCUDecomposition,
    mappings: dict[tuple[str, str], SemanticMapping],
) -> list[MCUAlignmentPair]:
    """ADR-118: re-judge only what the free-text scope rule left unresolved.

    - No pair the original rule judged other than UNRESOLVED is ever changed or
      dropped. A part in an original EQUIVALENT or DISTINCT pair (all fields equal) is
      settled and never re-paired. An OVERLAPPING or SUBSUMES pair settles nothing: it
      needs only one shared excerpt or concept, as a whole-architecture part has.
    - Among pairs the original rule formed and left UNRESOLVED only because the free
      text differed, a pair is accepted when both parts are unsettled, each is the
      other's single best match among ALL its original pairs (a tie pairs nothing), and
      the call mapped neither part to any other part. Its relation comes from features
      and links alone; each field worded apart becomes a note keeping both wordings.
    - An UNRESOLVED pair is dropped only when the call did not map it and each of its
      parts has a partner (settled, accepted, or an original OVERLAPPING or SUBSUMES
      pair that is the mutual single best match) that beats it on the score AND on
      shared feature concepts. It only shared an excerpt or a lesser concept. Every other pair
      stays exactly as the original rule judged it."""
    a_by_id = {c.mcu.mcu_id: c for c in left.candidates}
    b_by_id = {c.mcu.mcu_id: c for c in right.candidates}
    settled_left = {p.left_mcu_id for p in pairs if p.relation in SETTLING}
    settled_right = {p.right_mcu_id for p in pairs if p.relation in SETTLING}
    open_pairs = [
        p
        for p in pairs
        if p.relation == "UNRESOLVED"
        and p.relationship_differences == (SCOPE_DIFFERS,)
        and p.left_mcu_id not in settled_left
        and p.right_mcu_id not in settled_right
    ]
    called_left: dict[str, set[str]] = {}
    called_right: dict[str, set[str]] = {}
    for a, b in mappings:
        called_left.setdefault(a, set()).add(b)
        called_right.setdefault(b, set()).add(a)
    scores = {
        (p.left_mcu_id, p.right_mcu_id): match_score(
            a_by_id[p.left_mcu_id], b_by_id[p.right_mcu_id]
        )
        for p in pairs
    }

    def best(of: str, side: int) -> str | None:
        return _only_best({key[1 - side]: v for key, v in scores.items() if key[side] == of})

    accepted = {
        p.left_mcu_id: p.right_mcu_id
        for p in open_pairs
        if best(p.left_mcu_id, 0) == p.right_mcu_id
        and best(p.right_mcu_id, 1) == p.left_mcu_id
        and called_left.get(p.left_mcu_id, {p.right_mcu_id}) == {p.right_mcu_id}
        and called_right.get(p.right_mcu_id, {p.left_mcu_id}) == {p.left_mcu_id}
    }
    # An original OVERLAPPING or SUBSUMES pair partners its parts only when the two are
    # each other's single best match, never because one excerpt or concept is shared.
    confirmed = [
        p
        for p in pairs
        if p.relation not in ("UNRESOLVED", *SETTLING)
        and best(p.left_mcu_id, 0) == p.right_mcu_id
        and best(p.right_mcu_id, 1) == p.left_mcu_id
    ]
    partners = [
        *((p.left_mcu_id, p.right_mcu_id) for p in pairs if p.relation in SETTLING),
        *accepted.items(),
        *((p.left_mcu_id, p.right_mcu_id) for p in confirmed),
    ]

    def concepts(key: tuple[str, str]) -> int:
        return len(_shared_concepts(a_by_id[key[0]], b_by_id[key[1]]))

    def outmatched(key: tuple[str, str], side: int) -> bool:
        """Some partner of this side's part beats the pair on the score AND on shared
        feature concepts, so the pair only shared an excerpt or a lesser concept."""
        return any(
            other[side] == key[side]
            and other != key
            and scores[other] > scores[key]
            and concepts(other) > concepts(key)
            for other in partners
        )

    result: list[MCUAlignmentPair] = []
    for pair in pairs:
        if accepted.get(pair.left_mcu_id) == pair.right_mcu_id:
            relation, differences = _relation_without_scope(
                a_by_id[pair.left_mcu_id], b_by_id[pair.right_mcu_id]
            )
            result.append(
                MCUAlignmentPair(
                    left_mcu_id=pair.left_mcu_id,
                    right_mcu_id=pair.right_mcu_id,
                    relation=relation,
                    structural_reasons=(REBUILT_REASON, MUTUAL_BEST_NOTE),
                    relationship_differences=(
                        *differences,
                        *_wording_notes(
                            a_by_id[pair.left_mcu_id].mcu, b_by_id[pair.right_mcu_id].mcu
                        ),
                    ),
                )
            )
        elif (
            pair.relation == "UNRESOLVED"
            and (pair.left_mcu_id, pair.right_mcu_id) not in mappings
            and outmatched((pair.left_mcu_id, pair.right_mcu_id), 0)
            and outmatched((pair.left_mcu_id, pair.right_mcu_id), 1)
        ):
            continue
        else:
            result.append(pair)
    return result


def _consistent_mapping(mapping: SemanticMapping, left: MCU, right: MCU) -> bool:
    ids = {p.left_feature_id: p.right_feature_id for p in mapping.feature_pairs}
    if len(ids) != len(mapping.feature_pairs) or len(set(ids.values())) != len(ids):
        return False
    if (
        set(ids) != {f.feature_id for f in left.features}
        or set(ids.values()) != {f.feature_id for f in right.features}
        or not ids
        or _scope(left) != _scope(right)
    ):
        return False
    mapped = {(ids[r.subject], normalized(r.relation), ids[r.object]) for r in left.relationships}
    expected = {(r.subject, normalized(r.relation), r.object) for r in right.relationships}
    return bool(mapped) and mapped == expected


def candidate_pairs(left: MCUDecomposition, right: MCUDecomposition) -> list[MCUAlignmentPair]:
    """The deterministic cross-decomposition pairs (ADR-056: shared with the runner check)."""
    pairs = [
        pair
        for a in left.candidates
        for b in right.candidates
        if (pair := _compare(a, b)) is not None
    ]
    a_by_id = {c.mcu.mcu_id: c for c in left.candidates}
    b_by_id = {c.mcu.mcu_id: c for c in right.candidates}
    exact_matches = tuple(p for p in pairs if p.relation == "EQUIVALENT")

    def unrelated_cross_pair(pair: MCUAlignmentPair) -> bool:
        a, b = a_by_id[pair.left_mcu_id].mcu, b_by_id[pair.right_mcu_id].mcu
        return (
            pair.relation == "UNRESOLVED"
            and not {normalized(f.concept) for f in a.features}
            & {normalized(f.concept) for f in b.features}
            and sum(p.left_mcu_id == pair.left_mcu_id for p in exact_matches) == 1
            and sum(p.right_mcu_id == pair.right_mcu_id for p in exact_matches) == 1
        )

    # Shared citations are not competing meanings when both units have clear counterparts.
    pairs = [p for p in pairs if not unrelated_cross_pair(p)]
    return pairs


def check_alignment_references(
    proposal: AlignmentProposal, pairs: list[MCUAlignmentPair]
) -> dict[tuple[str, str], SemanticMapping]:
    """The unchanged reference check: at most one mapping per UNRESOLVED pair."""
    mappings = {(m.left_mcu_id, m.right_mcu_id): m for m in proposal.mappings}
    if len(mappings) != len(proposal.mappings) or not set(mappings) <= {
        (p.left_mcu_id, p.right_mcu_id) for p in pairs if p.relation == "UNRESOLVED"
    }:
        raise ValueError("invalid semantic alignment references")
    return mappings


async def align_decompositions(
    left: MCUDecomposition,
    right: MCUDecomposition,
    *,
    runner: SemanticRunner | None = None,
    rule: AlignmentRule = "exact-scope-v1",
) -> DecompositionAlignment:
    if rule not in ALIGNMENT_RULES:
        raise ValueError("unsupported alignment rule")
    pairs = candidate_pairs(left, right)
    mappings: dict[tuple[str, str], SemanticMapping] = {}
    a_by_id = {c.mcu.mcu_id: c for c in left.candidates}
    b_by_id = {c.mcu.mcu_id: c for c in right.candidates}
    unresolved = [(p.left_mcu_id, p.right_mcu_id) for p in pairs if p.relation == "UNRESOLVED"]
    if runner is not None and unresolved:
        listed = [{"left_mcu_id": a, "right_mcu_id": b} for a, b in unresolved]
        proposal = await runner.run(
            SemanticTaskSpec("align_mcus", ALIGNMENT_VERSION, AlignmentProposal),
            ALIGNMENT_INSTRUCTION,
            [
                ContextBlock(label="unresolved_pairs", text=json.dumps(listed)),
                ContextBlock(label="left", text=left.model_dump_json()),
                ContextBlock(label="right", text=right.model_dump_json()),
            ],
        )
        if proposal.prompt_version != ALIGNMENT_VERSION:
            raise ValueError("alignment version mismatch")
        mappings = check_alignment_references(proposal, pairs)
        for index, pair in enumerate(pairs):
            mapping = mappings.get((pair.left_mcu_id, pair.right_mcu_id))
            if mapping is not None and _consistent_mapping(
                mapping, a_by_id[pair.left_mcu_id].mcu, b_by_id[pair.right_mcu_id].mcu
            ):
                pairs[index] = MCUAlignmentPair.model_validate(
                    {
                        **pair.model_dump(),
                        "relation": "EQUIVALENT",
                        "relationship_differences": (),
                        "structural_reasons": (*pair.structural_reasons, mapping.explanation),
                    }
                )
    if rule == "mutual-best-v1":
        pairs = apply_mutual_best(pairs, left, right, mappings)
    equivalent_pairs = tuple(p for p in pairs if p.relation == "EQUIVALENT")
    for index, pair in enumerate(pairs):
        if pair.relation == "EQUIVALENT" and (
            sum(p.left_mcu_id == pair.left_mcu_id for p in equivalent_pairs) > 1
            or sum(p.right_mcu_id == pair.right_mcu_id for p in equivalent_pairs) > 1
        ):
            pairs[index] = MCUAlignmentPair.model_validate(
                {
                    **pair.model_dump(),
                    "relation": "UNRESOLVED",
                    "relationship_differences": ("Ambiguous multiple matches",),
                }
            )
    return DecompositionAlignment(
        pairs=tuple(pairs),
        unmatched_left=tuple(
            c.mcu.mcu_id
            for c in left.candidates
            if not any(p.left_mcu_id == c.mcu.mcu_id for p in pairs)
        ),
        unmatched_right=tuple(
            c.mcu.mcu_id
            for c in right.candidates
            if not any(p.right_mcu_id == c.mcu.mcu_id for p in pairs)
        ),
    )
