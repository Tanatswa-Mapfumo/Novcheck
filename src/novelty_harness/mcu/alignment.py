import json
from collections.abc import Sequence
from typing import Literal, cast

from pydantic import (
    ConfigDict,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    model_serializer,
)

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.domain.ids import MCUId
from novelty_harness.domain.mcu import MCU
from novelty_harness.mcu.models import MCUCandidate, MCUDecomposition
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.reask import StepVerdictChanged
from novelty_harness.runtime.semantic.structured import (
    SemanticOutputValidationError,
    SemanticRunner,
    SemanticTaskSpec,
)

ALIGNMENT_VERSION = "alignment-v2"
# ADR-118 (Proposed): how cross-reading pairs are judged. "exact-scope-v1" is the
# original rule; "mutual-best-v1" pairs each part only with its mutual best match.
AlignmentRule = Literal[
    "exact-scope-v1", "mutual-best-v1", "call-confirmed-v1", "call-confirmed-v2"
]
ALIGNMENT_RULES: tuple[AlignmentRule, ...] = (
    "exact-scope-v1",
    "mutual-best-v1",
    "call-confirmed-v1",
    "call-confirmed-v2",
)
CALL_CONFIRMED_RULES = ("call-confirmed-v1", "call-confirmed-v2")
SCOPE_FIELDS = ("mechanism", "purpose", "object_or_target", "intended_effect", "context")
MUTUAL_BEST_NOTE = "Paired as each other's only best match by excerpts and feature concepts"
WORDING_NOTE = "Worded differently ({field}): A: {left}; B: {right}"
# ADR-120 (call-confirmed-v1 only): the call also checks the pairs the deterministic
# rule judged SUBSUMES or OVERLAPPING, so it can confirm one-to-one which are one part.
ALIGNMENT_V3_VERSION = "alignment-v3"
V3_CHECKED = frozenset({"UNRESOLVED", "OVERLAPPING", "LEFT_SUBSUMES_RIGHT", "RIGHT_SUBSUMES_LEFT"})
ALIGNMENT_V3_INSTRUCTION = (
    "Map equivalent feature concepts for MCU pairs that may describe the same part. "
    "Return mappings only for pairs listed in pairs_to_check, at most one mapping per "
    "listed pair; never return a mapping for a pair that is not listed. Map a pair only "
    "when both MCUs describe the same part of the idea; map each MCU in at most one pair. "
    "Omit a listed pair when its concepts are not equivalent or the two MCUs are different "
    "parts that only share some text. Never infer equivalence from text similarity or "
    "topology alone; preserve directed predicates. prompt_version: " + ALIGNMENT_V3_VERSION
)
SEPARATE_RELATION = "SEPARATE_PARTS_SHARED_TEXT"
# ADR-149 (research rule align-contained-unmatched-v1, call-confirmed alignment only): a
# part of A and a part of B that no rule paired, whose quotes contain one another, are
# shown to ONE more alignment call. Code never pairs them itself; a pair the call does
# not settle is dropped again, so both parts stay unmatched exactly as without the rule.
CONTAINED_NOTE = (
    "Neither part matched any other part; their quotes contain one another, so a second "
    "alignment call checked them"
)
# The relations an added pair can end with once the call settled it (an UNRESOLVED
# pair reaches them only through the call): one part, as ADR-120 settles pairs.
CONTAINED_KEPT = frozenset(
    {"EQUIVALENT", "OVERLAPPING", "LEFT_SUBSUMES_RIGHT", "RIGHT_SUBSUMES_LEFT"}
)
CONFIRMED_NOTE = (
    "Paired by the alignment call one to one, among each part's best matches by "
    "excerpts and feature concepts"
)
SEPARATE_NOTE = "Both parts have another confirmed partner; this pair only shares text or concepts"
# ADR-120 amendment (call-confirmed-v2 only): a pair that is only tied-best settles only
# when the parts' own names corroborate the call; this note marks such a pair.
TIE_CORROBORATED_NOTE = (
    "Tied with another match by excerpts and feature concepts; the call's choice is "
    "corroborated by a name word the two parts share and no rival shares"
)
# Shown to the reader beside the pair's wordings (call-confirmed-v2 only).
TIE_WORD_NOTE = (
    "Settled by a tie-break: tied with another match; the name word(s) {words} are "
    "shared by these two parts and by no rival"
)
TIE_WORD_PREFIX = TIE_WORD_NOTE.split("{", 1)[0]
# ADR-129 (research rule link-differences-to-combination-v1 only): a call-confirmed pair
# that is strictly best for both parts and has no twin in either reading is one part
# even when its links differ. Links that differ by more than wording are moved to the
# combinations holding the part (reconciliation; with none, the pair keeps its item on
# its parts); both notes are shown to the reader beside the pair.
LINK_DIFFERENCE_PREFIX = "Linked differently (checked on the combinations holding this part): "
LINK_WORDING_PREFIX = "Links worded differently (same linked concepts, overlapping quotes): "
SIGNATURE_DIFFERS = "Directed relationship signatures differ"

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
        "SEPARATE_PARTS_SHARED_TEXT",
    ]
    structural_reasons: tuple[NonBlankText, ...]
    relationship_differences: tuple[NonBlankText, ...]


class DecompositionAlignment(ContractModel):
    model_config = ConfigDict(frozen=True)
    pairs: tuple[MCUAlignmentPair, ...]
    unmatched_left: tuple[MCUId, ...]
    unmatched_right: tuple[MCUId, ...]
    prompt_version: NonBlankText = ALIGNMENT_VERSION
    # ADR-123 (call-confirmed-v1 only): set when the alignment call's answer was still
    # refused after its re-ask, so the run went on with no mapping. Left out when unset,
    # so every other alignment record stays byte-identical.
    call_refused: NonBlankText | None = None
    # ADR-149 (the Mac's read A9-F1): set when the contained-quote call's answer was
    # refused, so none of its pairs was settled. Left out when unset, as above.
    contained_call_refused: NonBlankText | None = None

    @model_serializer(mode="wrap")
    def _omit_unset_refusal(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ) -> dict[str, object]:
        data = handler(self)
        if self.call_refused is None:
            data.pop("call_refused", None)
        if self.contained_call_refused is None:
            data.pop("contained_call_refused", None)
        return data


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
# ADR-120: the same messages, worded for the alignment-v3 request's block.
ALIGNMENT_V3_NOTES: dict[str, tuple[str, str]] = {
    message: (category, note.replace("unresolved_pairs", "pairs_to_check"))
    for message, (category, note) in ALIGNMENT_NOTES.items()
}
# Not re-asked; under ADR-123's call-confirmed-v1 a version mismatch settles nothing.
ALIGNMENT_TERMINAL = frozenset(
    {
        "alignment version mismatch",
        "unsupported alignment rule",
        # ADR-129: a settings error, raised before any call.
        "moving link differences needs call-confirmed alignment",
        # ADR-132: a settings error, raised before any call.
        "the settled-partner guard needs call-confirmed-v2 alignment",
        # ADR-149: a settings error, raised before any call.
        "the contained-quote check needs call-confirmed-v2 alignment",
    }
)
# ADR-123: under call-confirmed-v1 these refusals of the call's answer leave the pairs as
# the deterministic rule judged them (as a call that maps nothing does), never end the run.
CALL_REFUSALS = frozenset({"invalid semantic alignment references", "alignment version mismatch"})
CALL_REFUSED_NOTE = (
    "The alignment call's answer was refused ({reason}); no pair was settled by the call"
)
# The Mac's read L-F1: an answer of the contained-quote call that could not be read
# after the runner's tries adds no pair, as ADR-170 treats its re-ask.
CONTAINED_CALL_UNREADABLE = "the answer could not be read"
CONTAINED_CALL_REFUSED_NOTE = (
    "The contained-quote call's answer was refused ({reason}); none of its pairs was settled"
)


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
        return "DISTINCT", (SIGNATURE_DIFFERS,)
    if fb < fa and sb <= sa:
        return "LEFT_SUBSUMES_RIGHT", (
            "Left graph contains more structure; merge/split disagreement",
        )
    if fa < fb and sa <= sb:
        return "RIGHT_SUBSUMES_LEFT", (
            "Right graph contains more structure; merge/split disagreement",
        )
    return "OVERLAPPING", ("Partially overlapping features or relationships",)


def _link_text(link: tuple[str, str, str]) -> str:
    return f"{link[0]} {link[1]} {link[2]}"


def quotes_overlap(left: tuple[str, ...], right: tuple[str, ...]) -> bool:
    """Rule 5: two quotes overlap when they are the same or one holds the other as
    whole words; the shorter must have four words or more (review: a one-word quote is
    inside almost anything, and "tank" is not inside "tanker")."""

    def words(text: str) -> str:
        return (
            " "
            + " ".join("".join(c if c.isalnum() else " " for c in text.casefold()).split())
            + " "
        )

    return any(
        (wx in wy or wy in wx) and len(min(wx, wy, key=len).split()) >= 4
        for wx in map(words, left)
        for wy in map(words, right)
    )


def _quotes_overlap(left: MCUCandidate, right: MCUCandidate) -> bool:
    return quotes_overlap(left.source_support, right.source_support)


def _moved_links(left: MCUCandidate, right: MCUCandidate) -> tuple[str, ...]:
    """ADR-129 (link-differences-to-combination-v1): the note for a pair whose only
    difference is its links. ``right`` has the call's mapped concepts named as the
    left's. Rule 5 link matching: links agree when they join the same two concepts in
    the same direction and the parts' quotes overlap, whatever the relation's wording;
    then the note only shows the wording. Otherwise the links that differ are listed
    under LINK_DIFFERENCE_PREFIX, which reconciliation turns into an item on each
    combination holding the part."""
    sa, sb = signature(left.mcu), signature(right.mcu)
    # Review m2: the same linked concepts the same number of times.
    if sorted((x, y) for x, _, y in sa) == sorted((x, y) for x, _, y in sb) and _quotes_overlap(
        left, right
    ):
        return (
            LINK_WORDING_PREFIX
            + "A: "
            + "; ".join(sorted(map(_link_text, sa - sb)))
            + "; B: "
            + "; ".join(sorted(map(_link_text, sb - sa))),
        )
    return (
        LINK_DIFFERENCE_PREFIX
        + "A: "
        + ("; ".join(sorted(map(_link_text, sa - sb))) or "none")
        + "; B: "
        + ("; ".join(sorted(map(_link_text, sb - sa))) or "none"),
    )


def _twinned(candidate: MCUCandidate, reading: MCUDecomposition) -> bool:
    """ADR-129 twin guard: another part of the same reading has the same feature
    concepts, so only the links tell the two apart; the links must then stay decisive."""
    own = frozenset(normalized(f.concept) for f in candidate.mcu.features)
    return any(
        c.mcu.mcu_id != candidate.mcu.mcu_id
        and frozenset(normalized(f.concept) for f in c.mcu.features) == own
        for c in reading.candidates
    )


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


def _empty_containment(
    pair: MCUAlignmentPair,
    a_by_id: dict[str, MCUCandidate],
    b_by_id: dict[str, MCUCandidate],
) -> bool:
    """ADR-132: a SUBSUMES pair whose "contained" part has no features at all, so the
    containment says only that the two share a quoted sentence (review: a containment
    resting on real features is left as it is)."""
    if pair.relation == "RIGHT_SUBSUMES_LEFT":
        return not a_by_id[pair.left_mcu_id].mcu.features
    if pair.relation == "LEFT_SUBSUMES_RIGHT":
        return not b_by_id[pair.right_mcu_id].mcu.features
    return False


def apply_call_confirmed(
    pairs: list[MCUAlignmentPair],
    left: MCUDecomposition,
    right: MCUDecomposition,
    mappings: dict[tuple[str, str], SemanticMapping],
    *,
    corroborate: bool = False,
    links_to_combination: bool = False,
    separate_settled: bool = False,
) -> list[MCUAlignmentPair]:
    """ADR-120: the call decides which parts are one; the score only guards.

    With ``links_to_combination`` (ADR-129): see ``_moved_links``.

    With ``corroborate`` (call-confirmed-v2): a mapped pair that is best for both parts
    by a strict margin settles as below. A pair that is only tied-best settles only when
    ``_corroborated`` holds; otherwise it stays as the original rule judged it.

    - A pair is settled when the original rule judged it EQUIVALENT, or when the call
      mapped it one to one (neither part mapped in any other pair), neither part is in
      an original EQUIVALENT pair with another part, and it is best or tied-best by
      ``match_score`` among all original pairs of each of its parts. A call-settled
      pair's relation comes from features and links alone, and each field worded
      apart becomes a note keeping both wordings.
    - An UNRESOLVED pair the call did not map, whose two parts each have a settled
      partner other than each other, is SEPARATE_PARTS_SHARED_TEXT: shown to the
      reader, not counted as a disagreement.
    - With ``separate_settled`` (ADR-132): the same holds for a LEFT_ or
      RIGHT_SUBSUMES pair whose "contained" part has no features (an empty feature set
      is contained in any other), so a part with its own settled partner is never also
      contained in another part on a shared sentence alone.
    - Every other pair stays exactly as the original rule judged it; nothing is dropped.
      A call that maps nothing settles nothing."""
    a_by_id = {c.mcu.mcu_id: c for c in left.candidates}
    b_by_id = {c.mcu.mcu_id: c for c in right.candidates}

    def key(p: MCUAlignmentPair) -> tuple[str, str]:
        return (p.left_mcu_id, p.right_mcu_id)

    scores = {key(p): match_score(a_by_id[p.left_mcu_id], b_by_id[p.right_mcu_id]) for p in pairs}
    best_left: dict[str, int] = {}
    best_right: dict[str, int] = {}
    for (a, b), value in scores.items():
        best_left[a] = max(best_left.get(a, 0), value)
        best_right[b] = max(best_right.get(b, 0), value)
    called_left: dict[str, set[str]] = {}
    called_right: dict[str, set[str]] = {}
    for a, b in mappings:
        called_left.setdefault(a, set()).add(b)
        called_right.setdefault(b, set()).add(a)
    # Review M2: an EQUIVALENT pair that the later step marks ambiguous settles nothing.
    equivalent = [key(p) for p in pairs if p.relation == "EQUIVALENT"]
    exact = [
        (a, b)
        for a, b in equivalent
        if sum(x == a for x, _ in equivalent) == 1 and sum(y == b for _, y in equivalent) == 1
    ]
    exact_left = {a for a, _ in equivalent}
    exact_right = {b for _, b in equivalent}
    confirmed = {
        key(p)
        for p in pairs
        if key(p) in mappings
        and p.relation in V3_CHECKED
        and called_left[p.left_mcu_id] == {p.right_mcu_id}
        and called_right[p.right_mcu_id] == {p.left_mcu_id}
        and p.left_mcu_id not in exact_left
        and p.right_mcu_id not in exact_right
        and scores[key(p)] == best_left[p.left_mcu_id]
        and scores[key(p)] == best_right[p.right_mcu_id]
        and _names_features(mappings[key(p)], a_by_id[p.left_mcu_id], b_by_id[p.right_mcu_id])
    }
    tied: dict[tuple[str, str], frozenset[str]] = {}
    if corroborate:
        for a, b in sorted(confirmed):
            rivals_of_a = {
                y for (x, y), v in scores.items() if x == a and y != b and v == scores[(a, b)]
            }
            rivals_of_b = {
                x for (x, y), v in scores.items() if y == b and x != a and v == scores[(a, b)]
            }
            if rivals_of_a or rivals_of_b:
                tied[(a, b)] = _corroborated(
                    a_by_id[a].mcu,
                    b_by_id[b].mcu,
                    [b_by_id[y].mcu for y in sorted(rivals_of_a)],
                    [a_by_id[x].mcu for x in sorted(rivals_of_b)],
                )
                if not tied[(a, b)]:
                    confirmed.discard((a, b))
    settled = [*exact, *confirmed]
    strict = {
        (a, b)
        for a, b in confirmed
        if not any(v == scores[(a, b)] and ((x == a) != (y == b)) for (x, y), v in scores.items())
    }
    result: list[MCUAlignmentPair] = []
    for pair in pairs:
        a, b = key(pair)
        if (a, b) in confirmed:
            # Review M3: the call's feature pairs say which concepts are the same, so
            # the relation is judged with B's mapped concepts named as A's.
            renamed = _renamed(b_by_id[b], a_by_id[a], mappings[(a, b)])
            relation, differences = _relation_without_scope(a_by_id[a], renamed)
            if (
                links_to_combination
                and relation == "DISTINCT"
                and differences == (SIGNATURE_DIFFERS,)
                and (a, b) in strict
                and not _twinned(a_by_id[a], left)
                and not _twinned(b_by_id[b], right)
                # Review M1 (rounds 1 to 3): when either part also scores with some
                # other part (any pair the original rule formed, mapped or not), the
                # links may be what tells the right partner from a wrong one, so they
                # stay decisive.
                # Round 4: any formed pair counts, scored or not (two parts with the
                # same statement form a pair that scores 0).
                and not any((x == a) != (y == b) for x, y in scores)
            ):
                relation, differences = "EQUIVALENT", _moved_links(a_by_id[a], renamed)
            result.append(
                MCUAlignmentPair(
                    left_mcu_id=a,
                    right_mcu_id=b,
                    relation=relation,
                    structural_reasons=(
                        REBUILT_REASON,
                        CONFIRMED_NOTE,
                        *((TIE_CORROBORATED_NOTE,) if (a, b) in tied else ()),
                    ),
                    relationship_differences=(
                        *differences,
                        *_wording_notes(a_by_id[a].mcu, b_by_id[b].mcu),
                        *(
                            (TIE_WORD_NOTE.format(words=", ".join(sorted(tied[(a, b)]))),)
                            if (a, b) in tied
                            else ()
                        ),
                    ),
                )
            )
        elif (
            (
                pair.relation == "UNRESOLVED"
                or (separate_settled and _empty_containment(pair, a_by_id, b_by_id))
            )
            and (a, b) not in mappings
            and any(x == a and y != b for x, y in settled)
            and any(y == b and x != a for x, y in settled)
            # Review M1: only where the call settled a partner, so a silent call
            # changes nothing.
            and any((x == a and y != b) or (y == b and x != a) for x, y in confirmed)
        ):
            result.append(
                MCUAlignmentPair(
                    left_mcu_id=a,
                    right_mcu_id=b,
                    relation=SEPARATE_RELATION,
                    structural_reasons=(*pair.structural_reasons, SEPARATE_NOTE),
                    relationship_differences=pair.relationship_differences,
                )
            )
        else:
            result.append(pair)
    return result


# ADR-120 amendment: words that name no particular part, so they corroborate nothing,
# plus short function words. Here more matching would settle more pairs (the unsafe
# direction), so words are taken as written: no stem folds, no joined neighbours; only
# a plural "s" is dropped from words of five letters or more (review M2).
_NAME_STOP = frozenset(
    """about after also and are been before being between both but can could does
    each for from had has have how into its may more most not only other over same
    should some such than that the their them then there these they this those very
    was were what when where which while who why will with would you your
    part parts unit units device devices module modules system systems component
    components element elements assembly assemblies mechanism mechanisms apparatus
    means block blocks stage stages section sections subsystem subsystems arrangement
    item items piece pieces body main whole overall general control controller
    configuration structure feature features idea new novel circuit circuits board
    boards housing housings input inputs output outputs signal signals power interface
    interfaces connector connectors port ports frame frames case cases enclosure
    enclosures link links line lines path paths channel channels layer layers level
    levels side sides end ends first second third primary secondary""".split()
)


def plain_word(word: str) -> str:
    """A cased-folded word with only a plural "s" dropped, from five letters up."""
    if len(word) >= 5 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _plain_words(text: str) -> set[str]:
    flat = "".join(ch if ch.isalnum() else " " for ch in text.casefold())
    found: set[str] = set()
    for word in map(plain_word, flat.split()):
        if len(word) >= 3 and word not in _NAME_STOP and not word.isdigit():
            found.add(word)
    return found


def generic_word(word: str) -> bool:
    """True for a function word or generic noun that names no particular part."""
    return word in _NAME_STOP


def name_words(mcu: MCU) -> set[str]:
    """Public view of ``_name_words`` (ADR-129 uses it to find members in a sentence)."""
    return _name_words(mcu)


def _name_words(mcu: MCU) -> set[str]:
    """The part's own name words: its id less the generated ``mcu``/``ref`` prefix and
    any hash, and its label."""
    kept = [
        w
        for w in mcu.mcu_id.casefold().split("_")
        if w not in ("mcu", "ref")
        and not (len(w) >= 16 and all(c in "0123456789abcdef" for c in w))
    ]
    return _plain_words(" ".join(kept)) | _plain_words(mcu.label)


def _corroborated(
    left: MCU, right: MCU, rivals_of_left: list[MCU], rivals_of_right: list[MCU]
) -> frozenset[str]:
    """ADR-120 amendment: in a tie the score says nothing, so the call is never the only
    signal. The pair's own names (``_name_words``: words as written, less function
    words and a fixed list of generic nouns) must share a word that no tied rival of
    either part shares, and on each side no rival may have such a word of its own with
    the part it competes for. Returns the corroborating words (empty: not
    corroborated). Residual risk: a descriptive word missing from the list,
    or a synonym, can still point the wrong way; names alone can mislead."""

    def unique_shared(part: MCU, candidates: list[MCU]) -> list[set[str]]:
        own = _name_words(part)
        named = [_name_words(c) for c in candidates]
        return [
            (own & words) - set().union(*(o for j, o in enumerate(named) if j != i))
            for i, words in enumerate(named)
        ]

    for part, partner, rivals in ((left, right, rivals_of_left), (right, left, rivals_of_right)):
        found = unique_shared(part, [partner, *rivals])
        # Also no rival on the other side may share the corroborating words.
        if not found[0] or any(found[1:]):
            return frozenset()
    others = [_name_words(m) for m in (*rivals_of_left, *rivals_of_right)]
    return frozenset((_name_words(left) & _name_words(right)) - set().union(*others))


def _names_features(mapping: SemanticMapping, left: MCUCandidate, right: MCUCandidate) -> bool:
    """Review M3: a mapping confirms a pair only when its feature pairs name real
    features of both parts, at least one when both parts have features, and none
    when either has none."""
    left_ids = {f.feature_id for f in left.mcu.features}
    right_ids = {f.feature_id for f in right.mcu.features}
    named = [(f.left_feature_id, f.right_feature_id) for f in mapping.feature_pairs]
    if not left_ids or not right_ids:
        return not named
    one_to_one = len({x for x, _ in named}) == len(named) == len({y for _, y in named})
    if not (named and one_to_one and all(x in left_ids and y in right_ids for x, y in named)):
        return False
    # Third review: one to one by name too, so two A features with one concept name
    # can never fold two B features into one.
    concept = {f.feature_id: normalized(f.concept) for f in left.mcu.features}
    return len({concept[x] for x, _ in named}) == len(named)


def _renamed(right: MCUCandidate, left: MCUCandidate, mapping: SemanticMapping) -> MCUCandidate:
    """B's candidate with each feature the call mapped carrying A's concept, except where
    the names already settle it: a B concept that A also has is never renamed, and no
    B feature takes an A concept that B already has (second review N1), so a mapping
    can never cross-wire concepts both readings name."""
    concept = {f.feature_id: f.concept for f in left.mcu.features}
    a_names = {normalized(c) for c in concept.values()}
    b_names = {normalized(f.concept) for f in right.mcu.features}
    b_concept = {f.feature_id: f.concept for f in right.mcu.features}
    to_left = {
        p.right_feature_id: concept[p.left_feature_id]
        for p in mapping.feature_pairs
        if normalized(b_concept[p.right_feature_id]) not in a_names
        and normalized(concept[p.left_feature_id]) not in b_names
    }
    features = [
        f.model_copy(update={"concept": to_left.get(f.feature_id, f.concept)})
        for f in right.mcu.features
    ]
    return right.model_copy(
        update={"mcu": right.mcu.model_copy(update={"features": tuple(features)})}
    )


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


def contained_unmatched_pairs(
    left: MCUDecomposition, right: MCUDecomposition, pairs: list[MCUAlignmentPair]
) -> list[MCUAlignmentPair]:
    """ADR-149: every pair of a part of A and a part of B that are in no pair, whose
    quotes contain one another (Rule 5's whole-word test, four words or more)."""
    paired_left = {p.left_mcu_id for p in pairs}
    paired_right = {p.right_mcu_id for p in pairs}
    return [
        MCUAlignmentPair(
            left_mcu_id=a.mcu.mcu_id,
            right_mcu_id=b.mcu.mcu_id,
            relation="UNRESOLVED",
            structural_reasons=(CONTAINED_NOTE,),
            relationship_differences=(),
        )
        for a in left.candidates
        if a.mcu.mcu_id not in paired_left
        for b in right.candidates
        if b.mcu.mcu_id not in paired_right and _quotes_overlap(a, b)
    ]


def guard_pairs(
    left: MCUDecomposition, right: MCUDecomposition, listed: Sequence[tuple[str, str]]
) -> list[MCUAlignmentPair]:
    """ADR-149 (review finding 1): the pairs an alignment answer may map, for the runner's
    step guard and its fault details. ``candidate_pairs`` as before; only when the
    request listed exactly the contained-quote pairs (ADR-149's second call), those
    pairs. Those pairs hold only parts in no candidate pair, so the first call's list
    never equals them, and with the rule off nothing changes."""
    pairs = candidate_pairs(left, right)
    if listed:
        contained = contained_unmatched_pairs(left, right, pairs)
        if sorted(listed) == sorted((p.left_mcu_id, p.right_mcu_id) for p in contained):
            return contained
    return pairs


def listed_pairs(text: str | None) -> list[tuple[str, str]]:
    """The (left, right) ids of an application-written pairs_to_check block; [] when it
    is absent or not that shape."""
    if text is None:
        return []
    try:
        value: object = json.loads(text)
    except ValueError:
        return []
    found: list[tuple[str, str]] = []
    items: list[object] = cast(list[object], value) if isinstance(value, list) else []
    for item in items:
        if not isinstance(item, dict):
            return []
        entry = cast(dict[str, object], item)
        a, b = entry.get("left_mcu_id"), entry.get("right_mcu_id")
        if not isinstance(a, str) or not isinstance(b, str):
            return []
        found.append((a, b))
    return found


def _settled_added_only(
    pairs: list[MCUAlignmentPair], added: set[tuple[str, str]]
) -> list[MCUAlignmentPair]:
    """ADR-149: an added pair stays only when the call settled it as one part (as
    ADR-120 settles a pair: the original upgrade to EQUIVALENT, or confirmed one to one
    with a relation from features and links), marked with the note. A pair the call did
    not settle, or settled but whose links differ (DISTINCT), is dropped, so its parts
    stay unmatched exactly as without the rule."""
    kept: list[MCUAlignmentPair] = []
    for pair in pairs:
        if (pair.left_mcu_id, pair.right_mcu_id) not in added:
            kept.append(pair)
        elif pair.relation in CONTAINED_KEPT and (
            pair.relation == "EQUIVALENT" or CONFIRMED_NOTE in pair.structural_reasons
        ):
            reasons = pair.structural_reasons
            kept.append(
                pair.model_copy(
                    update={
                        "structural_reasons": reasons
                        if CONTAINED_NOTE in reasons
                        else (*reasons, CONTAINED_NOTE)
                    }
                )
            )
    return kept


def listed_relations(prompt_version: str) -> frozenset[str]:
    """The pair relations the call is shown: UNRESOLVED only, or ADR-120's set."""
    return V3_CHECKED if prompt_version == ALIGNMENT_V3_VERSION else frozenset({"UNRESOLVED"})


def check_alignment_references(
    proposal: AlignmentProposal, pairs: list[MCUAlignmentPair]
) -> dict[tuple[str, str], SemanticMapping]:
    """The unchanged reference check: at most one mapping per listed pair (UNRESOLVED
    pairs, or under ADR-120's alignment-v3 also SUBSUMES and OVERLAPPING pairs)."""
    listed = listed_relations(proposal.prompt_version)
    mappings = {(m.left_mcu_id, m.right_mcu_id): m for m in proposal.mappings}
    if len(mappings) != len(proposal.mappings) or not set(mappings) <= {
        (p.left_mcu_id, p.right_mcu_id) for p in pairs if p.relation in listed
    }:
        raise ValueError("invalid semantic alignment references")
    return mappings


async def _call(
    runner: SemanticRunner,
    left: MCUDecomposition,
    right: MCUDecomposition,
    pairs: list[MCUAlignmentPair],
    unresolved: list[tuple[str, str]],
    version: str,
    confirmed: bool,
) -> dict[tuple[str, str], SemanticMapping]:
    listed = [{"left_mcu_id": a, "right_mcu_id": b} for a, b in unresolved]
    proposal = await runner.run(
        SemanticTaskSpec("align_mcus", version, AlignmentProposal),
        ALIGNMENT_V3_INSTRUCTION if confirmed else ALIGNMENT_INSTRUCTION,
        [
            ContextBlock(
                label="pairs_to_check" if confirmed else "unresolved_pairs",
                text=json.dumps(listed),
            ),
            ContextBlock(label="left", text=left.model_dump_json()),
            ContextBlock(label="right", text=right.model_dump_json()),
        ],
    )
    if proposal.prompt_version != version:
        raise ValueError("alignment version mismatch")
    return check_alignment_references(proposal, pairs)


async def align_decompositions(
    left: MCUDecomposition,
    right: MCUDecomposition,
    *,
    runner: SemanticRunner | None = None,
    rule: AlignmentRule = "exact-scope-v1",
    links_to_combination: bool = False,
    separate_settled: bool = False,
    contained_unmatched: bool = False,
) -> DecompositionAlignment:
    if rule not in ALIGNMENT_RULES:
        raise ValueError("unsupported alignment rule")
    if links_to_combination and rule not in CALL_CONFIRMED_RULES:
        raise ValueError("moving link differences needs call-confirmed alignment")
    if separate_settled and rule != "call-confirmed-v2":
        raise ValueError("the settled-partner guard needs call-confirmed-v2 alignment")
    if contained_unmatched and rule != "call-confirmed-v2":
        raise ValueError("the contained-quote check needs call-confirmed-v2 alignment")
    pairs = candidate_pairs(left, right)
    added = contained_unmatched_pairs(left, right, pairs) if contained_unmatched else []
    mappings: dict[tuple[str, str], SemanticMapping] = {}
    a_by_id = {c.mcu.mcu_id: c for c in left.candidates}
    b_by_id = {c.mcu.mcu_id: c for c in right.candidates}
    confirmed = rule in CALL_CONFIRMED_RULES
    version = ALIGNMENT_V3_VERSION if confirmed else ALIGNMENT_VERSION
    unresolved = [
        (p.left_mcu_id, p.right_mcu_id) for p in pairs if p.relation in listed_relations(version)
    ]
    refused: str | None = None
    contained_refused: str | None = None
    if runner is not None and unresolved:
        try:
            mappings = await _call(runner, left, right, pairs, unresolved, version, confirmed)
        except StepVerdictChanged as error:
            if not confirmed:
                raise
            refused = str(error)
        except ValueError as error:
            if not confirmed or str(error) not in CALL_REFUSALS:
                raise
            refused = str(error)
    if runner is not None and added:
        # ADR-149: the second call sees only the added pairs; its answer may map only
        # them. A refused answer settles none of them (they are dropped below).
        try:
            mappings.update(
                await _call(
                    runner,
                    left,
                    right,
                    added,
                    [(p.left_mcu_id, p.right_mcu_id) for p in added],
                    version,
                    confirmed,
                )
            )
        except StepVerdictChanged as error:
            contained_refused = str(error)
        except SemanticOutputValidationError as error:
            if error.audit.validation_state != "INVALID":
                raise  # a provider failure still ends the step
            contained_refused = CONTAINED_CALL_UNREADABLE
        except ValueError as error:
            if str(error) not in CALL_REFUSALS:
                raise
            contained_refused = str(error)
        pairs = [*pairs, *added]
    if runner is not None and (unresolved or added):
        for index, pair in enumerate(pairs):
            mapping = mappings.get((pair.left_mcu_id, pair.right_mcu_id))
            if pair.relation != "UNRESOLVED":
                continue  # ADR-120: the original upgrade applies to UNRESOLVED pairs only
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
    if confirmed:
        pairs = apply_call_confirmed(
            pairs,
            left,
            right,
            mappings,
            corroborate=rule == "call-confirmed-v2",
            links_to_combination=links_to_combination,
            separate_settled=separate_settled,
        )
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
    if added:
        pairs = _settled_added_only(pairs, {(p.left_mcu_id, p.right_mcu_id) for p in added})
    return DecompositionAlignment(
        prompt_version=version,
        call_refused=None if refused is None else CALL_REFUSED_NOTE.format(reason=refused),
        contained_call_refused=(
            None
            if contained_refused is None
            else CONTAINED_CALL_REFUSED_NOTE.format(reason=contained_refused)
        ),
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
