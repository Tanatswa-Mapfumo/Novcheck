"""ADR-117 (Proposed): which targets each reconciliation disagreement blocks at Gate A.

Off by default. Without a scope, Gate A blocks every target on any unresolved
disagreement, as before. With the ``scoped-v1`` selector:

- V1: an item whose text is one of the idea's own stated unknowns (the CIR's
  ``unknowns``) is not a disagreement between the two readings. It blocks nothing at
  the disagreement check; the CIR keeps it, and Gate A's text checks still read it.
- V2: an item tied to parts blocks only those parts and every combination with one of
  them as a member: an alignment pair judged DISTINCT or UNRESOLVED (the outputs of
  both inputs), a failed structural test that names parts, a combination-links
  disagreement (its members).
- Everything else (plan and review items, candidate questions, unknowns the CIR does
  not state, a failed test naming no part, any text that cannot be traced) blocks every
  target, as before. Where an item matches more than one source, the widest scope wins.
- ADR-124 (live runs only, given the run's own construction and review): a candidate's
  own unresolved question that has no other source reaches only the graph part that
  candidate became, when every candidate carrying that text became exactly one graph
  part. Anything else about it (no single part, a set-aside or context-only candidate,
  the same text as a plan or review item or a reading's unknown, a binding that does
  not hold) blocks every target, as before.

The scope is derived only from the run's own reconciliation result, bound to the case
packet's graph through the MCU version's ``source_reconciliation_hash``. The packet
itself is unchanged, so every Phase 7 request stays byte-identical.
"""

from collections.abc import Iterable
from typing import Literal

from pydantic import (
    ConfigDict,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.domain.mcu import MCUCombination, MCUGraph
from novelty_harness.mcu.alignment import LINK_DIFFERENCE_PREFIX
from novelty_harness.mcu.overrides import MCUVersion
from novelty_harness.mcu.ranked_core import RankedCut
from novelty_harness.mcu.reconciliation import (
    COMBINATION_DISAGREEMENT,
    ReconciliationResult,
    links_differ_text,
)
from novelty_harness.mcu.reference_critic import ReconciliationResultV2, StructuralReviewV2
from novelty_harness.mcu.reference_models import ReconciliationConstructionV1
from novelty_harness.runtime.tracing.hashing import canonical_hash

SCOPED_V1 = "scoped-v1"
# Global items (no part named): g0 blocks every target (as without a scope); g1 keeps
# them from every "new" verdict but never from an "already exists" verdict; g2 blocks
# nothing. g1 and g2 always show the item to the reader. Evidence for the owner's card
# only: the ADR recommends nothing beyond V1 + V2.
GlobalMode = Literal["g0", "g1", "g2"]
G1_LIMIT = "unresolved_global_item_new_verdict_withheld"
G2_LIMIT = "unresolved_global_item_shown"
DISAGREEMENT_SCOPES = ("every-target", SCOPED_V1)
DEFAULT_DISAGREEMENT_SCOPE = "every-target"

# ADR-125 onward (Proposed): research verdict rules, each named by the run's record
# (verdict_rules) and sealed with the scope. None is on by default; with none named the
# scope serializes exactly as before, so every gate id and manifest stays byte-identical.
# - existence-only-mechanism-v1 (ADR-125, research Rule 7): a part with no mechanism is
#   LIMITED, not INSUFFICIENT; "already exists" stays possible where a source directly
#   shows the part as described, never "potentially novel".
# - general-note-new-only-v1 (ADR-126, research Rule 6): an item that would reach every
#   target is first matched against the parts' names, feature concepts and statements;
#   if it shares a word or a five-word run with any, it reaches exactly those parts.
#   An item that overlaps no part is a general note: it withholds every new verdict
#   (G1_LIMIT), never an "already exists" one.
# - stated-unknown-limits-v1 (ADR-127, research Rule 4): a stated unknown is read at
#   Gate A only for the parts it overlaps (``parts_overlapped``; every target when it
#   overlaps none), where it withholds every new verdict, never "already exists".
EXISTENCE_ONLY_MECHANISM = "existence-only-mechanism-v1"
GENERAL_NOTE_NEW_ONLY = "general-note-new-only-v1"
# - general-note-new-only-v2 (ADR-126 amendment): as v1, but a single word matches only
#   a part's id (less its generated prefix and hash), label or feature concepts; the
#   part's statement, and a combination's label and statement, match only by a phrase
#   of two consecutive content words. v1 stays selectable for comparison.
GENERAL_NOTE_NEW_ONLY_V2 = "general-note-new-only-v2"
GENERAL_NOTE_RULES = (GENERAL_NOTE_NEW_ONLY, GENERAL_NOTE_NEW_ONLY_V2)
STATED_UNKNOWN_LIMITS = "stated-unknown-limits-v1"
# - stated-unknown-limits-v2 (ADR-127 amendment): as v1, but an unknown that matches no
#   part withholds nothing; the report lists it as tied to no part.
STATED_UNKNOWN_LIMITS_V2 = "stated-unknown-limits-v2"
STATED_UNKNOWN_RULES = (STATED_UNKNOWN_LIMITS, STATED_UNKNOWN_LIMITS_V2)
# - set-aside-features-v1 (ADR-128): a candidate the structural scope sets aside has its
#   features carried onto the combination holding its text, so the comparison checks
#   them; applied when the readings are reconciled, sealed here like the others.
SET_ASIDE_FEATURES = "set-aside-features-v1"
# - call-confirmed-v2 (ADR-120 amendment): the alignment call settles a tied pair only
#   when the parts' names corroborate it; applied at alignment, sealed here.
CALL_CONFIRMED_V2 = "call-confirmed-v2"
# - structural-scope-v2 (ADR-119 amendment): S1 never sets aside, in both readings, a
#   candidate both readings list as a step for the same text; applied before alignment.
STRUCTURAL_SCOPE_V2 = "structural-scope-v2"
# - combination-statement-v1 (ADR-129, research Rule 5): a combination with no agreed
#   link is assessable when one sentence of the idea relates two of its members;
#   otherwise it may only be found to exist. Links are compared by linked members and
#   overlapping quotes. Applied at reconciliation and at Gate A.
COMBINATION_STATEMENT = "combination-statement-v1"
# - link-differences-to-combination-v1 (ADR-129): a strictly best call-confirmed pair
#   whose links differ is one part; the difference is an item on its combinations.
#   Needs combination-statement-v1. Applied at alignment and reconciliation.
LINKS_TO_COMBINATION = "link-differences-to-combination-v1"
# - typed-parts-v1 (ADR-130): a candidate that only restates a constraint, claimed
#   benefit or context of the idea is an attribute of the parts it names, never judged
#   alone; a constraint is carried onto the combinations. Applied before alignment.
TYPED_PARTS = "typed-parts-v1"
# - direct-match-thin-description-v1 (ADR-131): when the only thing Gate A misses is the
#   idea-wide sufficiency check (A1), a part that one verified source shows with every
#   stated feature (Gate C DIRECT_ESTABLISHED) may be found to exist already at the
#   level stated; never new. Needs typed-parts-v1; a part that only restates the
#   idea's framing, a part a disagreement reaches, and a part a role's or judge's
#   request for input names (A7) never get it.
DIRECT_MATCH_THIN = "direct-match-thin-description-v1"
# - settled-partner-separate-v1 (ADR-132): a pair the feature rule calls "contained"
#   (SUBSUMES), which the call did not map, whose two parts each already have a settled
#   partner, is two separate parts sharing text: shown, never merged or counted. Needs
#   call-confirmed-v2. Applied at alignment.
SETTLED_SEPARATE = "settled-partner-separate-v1"
# - ranked-core-v1 (ADR-134): when the count would pass the run's maximum of targets,
#   at most that many stay core in a fixed order (combinations; settled pairs; unpaired
#   combination members; parts written as a sequence; the rest); every other part is an
#   element, its features carried onto the combination that held it. Applied after the
#   alignment call.
RANKED_CORE = "ranked-core-v1"
DIRECT_MATCH_THIN_LIMIT = "phase2_insufficient_direct_match_only"
VERDICT_RULES = (
    CALL_CONFIRMED_V2,
    COMBINATION_STATEMENT,
    DIRECT_MATCH_THIN,
    EXISTENCE_ONLY_MECHANISM,
    GENERAL_NOTE_NEW_ONLY,
    GENERAL_NOTE_NEW_ONLY_V2,
    LINKS_TO_COMBINATION,
    RANKED_CORE,
    SET_ASIDE_FEATURES,
    SETTLED_SEPARATE,
    STATED_UNKNOWN_LIMITS,
    STATED_UNKNOWN_LIMITS_V2,
    STRUCTURAL_SCOPE_V2,
    TYPED_PARTS,
)
VerdictRule = Literal[
    "call-confirmed-v2",
    "combination-statement-v1",
    "direct-match-thin-description-v1",
    "existence-only-mechanism-v1",
    "general-note-new-only-v1",
    "general-note-new-only-v2",
    "link-differences-to-combination-v1",
    "ranked-core-v1",
    "set-aside-features-v1",
    "settled-partner-separate-v1",
    "stated-unknown-limits-v1",
    "stated-unknown-limits-v2",
    "structural-scope-v2",
    "typed-parts-v1",
]
STATED_UNKNOWN_LIMIT = "stated_unknown_new_verdict_withheld"
# ADR-134 step 2: an open pair the ranking cap cut (a core part against an element)
# withholds every new verdict on that core part, as a stated unknown does.
CUT_OPEN_PAIR_LIMIT = "cut_open_pair_new_verdict_withheld"
EXISTENCE_ONLY_LIMIT = "mechanism_unstated_existence_only"
# ADR-129: a combination with no agreed link and no sentence relating its members.
COMBINATION_EXISTENCE_ONLY_LIMIT = "combination_links_unstated_existence_only"
# ADR-129: a combination with no agreed link, assessed from a sentence of the idea.
COMBINATION_STATED_LIMIT = "combination_links_from_statement"

# ADR-126: words too common to tie a note to a part. Matching more words only ever
# scopes a note to more parts (each blocked outright), never fewer.
_COMMON_WORDS = frozenset(
    """about after also and are been before being between both but can could does
    each for from had has have how into its may more most not only other over same
    should some such than that the their them then there these they this those very
    was were what when where which while who why will with would you your""".split()
)


def _words(text: str) -> list[str]:
    flat = "".join(ch if ch.isalnum() else " " for ch in text.casefold())
    return flat.split()


def _keys(text: str) -> set[str]:
    """Words of three letters or more, less a short common list, each with its plural
    folds ("-s", "-es", "-ies" to "-y"). More folds only ever match more parts."""
    keys: set[str] = set()
    for word in _words(text):
        if len(word) >= 3 and word not in _COMMON_WORDS:
            keys.update({word, word.removesuffix("s"), word.removesuffix("es")})
            if word.endswith("ies"):
                keys.add(word[:-3] + "y")
    return keys


def _id_keys(mcu_id: str) -> set[str]:
    """v2: an id's own words, without the generated ``mcu``/``ref`` prefix or a hash."""
    words = [
        w
        for w in mcu_id.casefold().split("_")
        if w not in ("mcu", "ref")
        and not (len(w) >= 16 and all(c in "0123456789abcdef" for c in w))
    ]
    return _keys_v2(" ".join(words))


def _stems(word: str) -> set[str]:
    """v2: a content word with its light folds (plurals, -ing, -ed, -er, -or), each kept
    only if three letters or more remain. Folding only ever adds matches."""
    forms = {word, word.removesuffix("s"), word.removesuffix("es")}
    if word.endswith("ies"):
        forms.add(word[:-3] + "y")
    for suffix in ("ing", "ed", "er", "or"):
        if word.endswith(suffix):
            forms.add(word[: -len(suffix)])
    return {form for form in forms if len(form) >= 3}


def _content(text: str) -> list[str]:
    return [w for w in _words(text) if len(w) >= 3 and w not in _COMMON_WORDS]


def _keys_v2(text: str) -> set[str]:
    """v2 single words: each content word's folds, plus each pair of neighbouring words
    joined ("on time" also as "ontime"), so a hyphen or a space never hides a word."""
    keys: set[str] = set()
    for word in _content(text):
        keys |= _stems(word)
    words = _words(text)
    for a, b in zip(words, words[1:], strict=False):
        keys |= _stems(a + b)
    return keys


def _phrases(text: str) -> set[frozenset[str]]:
    """v2: each pair of content words that follow one another once function and short
    words are left out, in either order, every fold of each word."""
    content = _content(text)
    return {
        frozenset((x, y))
        for a, b in zip(content, content[1:], strict=False)
        for x in _stems(a)
        for y in _stems(b)
        if x != y
    }


def parts_overlapped_v2(text: str, graph: MCUGraph) -> tuple[str, ...]:
    """ADR-126 v2: a shared word with a part's id, label or feature concepts, or a
    shared two-word phrase with its statement; a combination's label or statement
    shared as a phrase reaches its members."""
    keys, phrases = _keys_v2(text), _phrases(text)
    found: set[str] = set()
    for mcu in graph.mcus:
        named = _id_keys(mcu.mcu_id) | _keys_v2(mcu.label)
        for feature in mcu.features:
            named |= _keys_v2(feature.concept)
        if keys & named or phrases & _phrases(mcu.statement):
            found.add(mcu.mcu_id)
    for combination in getattr(graph, "combinations", ()):
        if keys & _keys_v2(combination.label) or phrases & _phrases(combination.statement):
            found.update(combination.member_ids)
    return tuple(sorted(found))


def note_parts(text: str, graph: MCUGraph, rules: Iterable[str]) -> tuple[str, ...]:
    """The parts a note reaches under the general-note rule named in ``rules``."""
    if GENERAL_NOTE_NEW_ONLY_V2 in rules:
        return parts_overlapped_v2(text, graph)
    return parts_overlapped(text, graph)


def parts_overlapped(text: str, graph: MCUGraph) -> tuple[str, ...]:
    """ADR-126: the graph parts an item's text overlaps: a shared word (see ``_keys``)
    with the part's id, label, statement or feature concepts, or with the label or
    statement of a combination holding the part. Over-matching only blocks more."""
    keys = _keys(text)
    found: set[str] = set()
    for mcu in graph.mcus:
        named = _keys(" ".join((mcu.mcu_id.replace("_", " "), mcu.label, mcu.statement)))
        for feature in mcu.features:
            named |= _keys(feature.concept)
        if keys & named:
            found.add(mcu.mcu_id)
    for combination in getattr(graph, "combinations", ()):
        if keys & _keys(" ".join((combination.label, combination.statement))):
            found.update(combination.member_ids)
    return tuple(sorted(found))


# COMBINATION (correction of 28 Dec 2026): a combination-links disagreement reaches only
# the graph combination(s) whose members it names, never those members as parts.
Reach = Literal["STATED_UNKNOWN", "COMBINATION", "PARTS", "EVERY_TARGET", "GENERAL_NOTE"]


class ScopedDisagreement(ContractModel):
    model_config = ConfigDict(frozen=True)
    text: str
    reach: Reach
    part_ids: tuple[str, ...] = ()
    combination_ids: tuple[str, ...] = ()
    # ADR-126 (its rule only): a note (no pair, test or combination source). Every
    # note withholds every new verdict on every target, wherever else it reaches.
    # Left out when false, so every other scope serializes as before.
    note: bool = False

    @model_serializer(mode="wrap")
    def _omit_not_a_note(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ) -> dict[str, object]:
        data = handler(self)
        if not self.note:
            data.pop("note", None)
        return data


class DisagreementScope(ContractModel):
    model_config = ConfigDict(frozen=True)
    selector: Literal["scoped-v1"] = SCOPED_V1
    global_mode: GlobalMode = "g0"
    graph_digest: str
    items: tuple[ScopedDisagreement, ...]
    rules: tuple[VerdictRule, ...] = ()
    # ADR-134 step 2 (ranked-core-v1 only): the graph parts a cut open pair reaches,
    # sorted. Left out when empty, so every other scope serializes as before.
    cut_open_parts: tuple[str, ...] = ()

    @field_validator("rules")
    @classmethod
    def _sorted_rules(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if list(value) != sorted(set(value)):
            raise ValueError("verdict rules must be named once each, in sorted order")
        if set(GENERAL_NOTE_RULES) <= set(value):
            raise ValueError("verdict rules name both versions of the general-note rule")
        if set(STATED_UNKNOWN_RULES) <= set(value):
            raise ValueError("verdict rules name both versions of the stated-unknown rule")
        if LINKS_TO_COMBINATION in value and COMBINATION_STATEMENT not in value:
            raise ValueError("link-differences-to-combination-v1 needs combination-statement-v1")
        if DIRECT_MATCH_THIN in value and TYPED_PARTS not in value:
            raise ValueError("direct-match-thin-description-v1 needs typed-parts-v1")
        if SETTLED_SEPARATE in value and CALL_CONFIRMED_V2 not in value:
            raise ValueError("settled-partner-separate-v1 needs call-confirmed-v2")
        return value

    @model_validator(mode="after")
    def _cut_parts_need_rule(self) -> "DisagreementScope":
        if self.cut_open_parts and (
            RANKED_CORE not in self.rules
            or list(self.cut_open_parts) != sorted(set(self.cut_open_parts))
        ):
            raise ValueError("cut open parts need ranked-core-v1 and are named once, sorted")
        return self

    @model_serializer(mode="wrap")
    def _omit_no_rules(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ) -> dict[str, object]:
        data = handler(self)
        if not self.rules:
            data.pop("rules", None)  # ADR-125: unchanged bytes without a research rule
        if not self.cut_open_parts:
            data.pop("cut_open_parts", None)  # ADR-134 step 2: only when a pair was cut
        return data

    def reaching(
        self, target_id: str, members: tuple[str, ...], combination_id: str | None = None
    ) -> tuple[bool, bool]:
        """(an item tied to this target's parts, a global item) for a part, or a
        combination with these members; ``combination_id`` is the graph id of a
        combination target (its target id is derived from it)."""
        touched = {target_id, *members}
        parts = any(
            (i.reach == "PARTS" and touched & set(i.part_ids))
            or (
                i.reach == "COMBINATION"
                and combination_id is not None
                and combination_id in i.combination_ids
            )
            for i in self.items
        )
        return parts, any(i.reach == "EVERY_TARGET" for i in self.items)


def check_scope_binding(
    scope: "DisagreementScope", graph: MCUGraph, unknowns: tuple[str, ...]
) -> None:
    """Refuse a scope that is not exactly this graph's: its digest, its items in order,
    every stated-unknown item one of the idea's own unknowns, ids only where the reach
    takes them, and combination ids exactly those the item's own text names. Gate A and
    the sealed Phase 7 manifest (ADR-121) both check this."""
    if scope.graph_digest != canonical_hash(graph) or [item.text for item in scope.items] != list(
        dict.fromkeys(graph.unresolved_disagreements)
    ):
        raise ValueError("Disagreement scope is not bound to this packet's graph")
    if any(item.reach == "STATED_UNKNOWN" and item.text not in unknowns for item in scope.items):
        raise ValueError("Disagreement scope names an unknown the sealed idea does not state")
    if any(
        (item.reach != "PARTS" and item.part_ids)
        or (item.reach != "COMBINATION" and item.combination_ids)
        for item in scope.items
    ):
        raise ValueError("Disagreement scope gives ids to an item whose reach takes none")
    parts = {m.mcu_id for m in graph.mcus}
    if not set(scope.cut_open_parts) <= parts:
        raise ValueError("Disagreement scope names cut parts the graph does not have")
    if any(
        item.reach == "PARTS" and (not item.part_ids or not set(item.part_ids) <= parts)
        for item in scope.items
    ):
        raise ValueError("Disagreement scope names parts the graph does not have")
    if any(
        item.reach == "COMBINATION"
        and (
            not item.combination_ids
            or item.combination_ids != combinations_named(item.text, graph.combinations)
        )
        for item in scope.items
    ):
        raise ValueError("Disagreement scope names a combination the item's text does not")
    if any(
        (item.note or item.reach == "GENERAL_NOTE")
        and (
            not set(GENERAL_NOTE_RULES) & set(scope.rules)
            or item.reach not in ("PARTS", "GENERAL_NOTE")
            or not item.note
            or item.text.startswith(COMBINATION_DISAGREEMENT)
            or tuple(item.part_ids) != note_parts(item.text, graph, scope.rules)
        )
        for item in scope.items
    ):
        # ADR-126: notes only under its rule, each reaching exactly the parts it
        # overlaps (none for a general note).
        raise ValueError("Disagreement scope has a general note it may not have")


def combinations_named(text: str, combinations: Iterable[MCUCombination]) -> tuple[str, ...]:
    """The graph ids of the combinations whose sorted members are exactly the members
    a combination-links text names (as reconciliation writes it), else ()."""
    if not text.startswith(COMBINATION_DISAGREEMENT):
        return ()
    members = tuple(text.removeprefix(COMBINATION_DISAGREEMENT).split(", "))
    return tuple(
        sorted(c.combination_id for c in combinations if tuple(sorted(c.member_ids)) == members)
    )


def _widest(found: list[tuple[Reach, tuple[str, ...]]]) -> tuple[Reach, tuple[str, ...]]:
    """The widest reach among an item's sources: EVERY_TARGET, then PARTS (which also
    reaches every combination holding those parts), then COMBINATION, then
    STATED_UNKNOWN. The ids are part ids for PARTS and combination ids for
    COMBINATION."""
    if not found or any(reach == "EVERY_TARGET" for reach, _ in found):
        return "EVERY_TARGET", ()
    parts = sorted({p for reach, ids in found if reach == "PARTS" for p in ids})
    if parts:
        return "PARTS", tuple(parts)
    combinations = sorted({c for reach, ids in found if reach == "COMBINATION" for c in ids})
    if combinations:
        return "COMBINATION", tuple(combinations)
    return "STATED_UNKNOWN", ()


def derive_disagreement_scope(
    graph: MCUGraph,
    idea: CanonicalIdeaRepresentation,
    reconciliation: ReconciliationResult,
    version: MCUVersion,
    *,
    global_mode: GlobalMode = "g0",
    construction: ReconciliationConstructionV1 | None = None,
    review: StructuralReviewV2 | None = None,
    rules: tuple[str, ...] = (),
    cut: RankedCut | None = None,
) -> DisagreementScope:
    """Trace every unresolved item of ``graph`` to its source in ``reconciliation``.

    Refuses unless the reconciliation is the one the graph was built from.
    ``construction`` and ``review`` (ADR-124, the live run's own) let a candidate's
    question be traced to its part; without them, or unbound, it blocks every target.
    ADR-126 (``general-note-new-only-v1``): a note that would reach every target
    reaches the parts it overlaps instead, or none (a general note); either way it
    withholds every new verdict on every target.
    ADR-134 step 2 (``ranked-core-v1``, which needs ``cut``): each open pair the cap
    cut reaches the graph parts its core part was resolved to; a core part that cannot
    be traced reaches every part, so nothing is freed by a lost trace."""
    if (RANKED_CORE in rules) != (cut is not None):
        raise ValueError("ranked-core-v1 needs the run's cut record, and only it takes one")
    if canonical_hash(reconciliation) != version.source_reconciliation_hash:
        raise ValueError("reconciliation is not the MCU version's source")
    if version.mcus != graph.mcus or version.combinations != graph.combinations:
        raise ValueError("MCU version differs from the case graph")
    if tuple(graph.unresolved_disagreements) != tuple(reconciliation.unresolved_disagreements):
        raise ValueError("graph disagreements differ from the reconciliation's")
    if version.overrides:
        # An override can split a part and keep its id; its trace would be wrong.
        raise ValueError("MCU version has overrides; disagreements cannot be traced")
    outputs = {m.mcu_id for m in graph.mcus}
    resolved: dict[tuple[str, str], tuple[str, ...]] = {
        (r.strategy, r.input_mcu_id): tuple(r.output_mcu_ids) for r in reconciliation.resolutions
    }
    sources: dict[str, list[tuple[Reach, tuple[str, ...]]]] = {}

    def add(text: str, reach: Reach, ids: tuple[str, ...] = ()) -> None:
        sources.setdefault(text, []).append((reach, ids))

    for pair in reconciliation.alignment.pairs:
        moved = [n for n in pair.relationship_differences if n.startswith(LINK_DIFFERENCE_PREFIX)]
        if moved and pair.relation == "EQUIVALENT":
            # ADR-129: the item of a settled pair whose links no combination holds
            # reaches the pair's parts, as the DISTINCT pair it replaces did.
            text = links_differ_text(pair.left_mcu_id, pair.right_mcu_id, moved)
        elif pair.relation not in ("DISTINCT", "UNRESOLVED"):
            continue
        else:
            text = f"{pair.left_mcu_id}/{pair.right_mcu_id}: {pair.relation}; " + "; ".join(
                pair.relationship_differences
            )
        left = resolved.get(("INDEPENDENCE_FOCUSED", pair.left_mcu_id))
        right = resolved.get(("RELATIONSHIP_FOCUSED", pair.right_mcu_id))
        ids = (*(left or ()), *(right or ()))
        if left is None or right is None or not ids or not set(ids) <= outputs:
            add(text, "EVERY_TARGET")
        else:
            add(text, "PARTS", ids)
    for test in reconciliation.structural_tests:
        if test.passed is True:
            continue
        text = f"{test.test_name}: {test.explanation}"
        ids = tuple(test.mcu_ids or ())
        if ids and set(ids) <= outputs:
            add(text, "PARTS", ids)
        else:
            add(text, "EVERY_TARGET")
    stated = set(idea.unknowns)
    questions = _question_parts(reconciliation, construction, review, outputs)
    items: list[ScopedDisagreement] = []
    for text in dict.fromkeys(graph.unresolved_disagreements):
        found = list(sources.get(text, []))
        if text in questions and text not in stated:
            # ADR-124: a candidate's question always counts as a source of its own
            # (its parts, or every target when it cannot be traced); widest wins.
            found.append(questions[text])
        if text in stated:
            found.append(("STATED_UNKNOWN", ()))
        if text.startswith(COMBINATION_DISAGREEMENT):
            # Reconciliation names the members (resolved part ids, sorted, ", ").
            # Only a text that names exactly a graph combination's members, as
            # reconciliation writes it, is narrowed; any other text with this
            # opening (a model-written note) blocks every target.
            # It reaches only those combinations, never their members as parts.
            known = combinations_named(text, graph.combinations)
            found.append(("COMBINATION", known) if known else ("EVERY_TARGET", ()))
        reach, ids = _widest(found)
        if (
            reach == "EVERY_TARGET"
            and set(GENERAL_NOTE_RULES) & set(rules)
            and text not in sources  # never an untraced pair or failed test
            and text not in questions  # a candidate's own question is about its part
            and not text.startswith(COMBINATION_DISAGREEMENT)
        ):
            # ADR-126: a note (plan or review item, unstated unknown, or a question
            # when no bound construction lets it be traced) is scoped to the parts it
            # overlaps, else it is a general note; it is marked as a note either way.
            overlapped = note_parts(text, graph, rules)
            reach, ids = ("PARTS", overlapped) if overlapped else ("GENERAL_NOTE", ())
            note = True
        else:
            note = False
        items.append(
            ScopedDisagreement(
                text=text,
                reach=reach,
                part_ids=ids if reach == "PARTS" else (),
                combination_ids=ids if reach == "COMBINATION" else (),
                note=note,
            )
        )
    cut_parts: set[str] = set()
    for open_pair in cut.open_pairs if cut is not None else ():
        ids = resolved.get((open_pair.strategy, open_pair.mcu_id))
        cut_parts.update(ids if ids and set(ids) <= outputs else outputs)
    return DisagreementScope.model_validate(
        {
            "global_mode": global_mode,
            "graph_digest": canonical_hash(graph),
            "items": tuple(items),
            "rules": tuple(sorted(set(rules))),
            "cut_open_parts": tuple(sorted(cut_parts)),
        }
    )


def _question_parts(
    reconciliation: ReconciliationResult,
    construction: ReconciliationConstructionV1 | None,
    review: StructuralReviewV2 | None,
    outputs: set[str],
) -> dict[str, tuple[Reach, tuple[str, ...]]]:
    """ADR-124: the source each candidate question text adds, when the run's own
    construction and review are given and bound (otherwise none, as before).

    A text reaches PARTS only if it is no plan or review item and no reading's unknown,
    and every candidate carrying it, and every candidate the alignment did not judge
    DISTINCT from one of those, was resolved to exactly one graph part; it then reaches
    all those parts. Otherwise it reaches every target."""
    if (
        construction is None
        or review is None
        or not isinstance(reconciliation, ReconciliationResultV2)
        or canonical_hash(construction) != reconciliation.construction_digest
        or canonical_hash(review) != reconciliation.review_digest
        or canonical_hash(construction.inventory) != reconciliation.inventory_digest
        or review.construction_digest != reconciliation.construction_digest
        or construction.resolutions != reconciliation.resolutions
    ):
        return {}
    left, right = construction.inventory.left, construction.inventory.right
    untraceable = {
        *construction.plan.unresolved_disagreements,
        *review.unresolved_disagreements,
        *left.global_unknowns,
        *right.global_unknowns,
    }
    resolved = {(r.strategy, r.input_mcu_id): r.output_mcu_ids for r in reconciliation.resolutions}
    partners: dict[tuple[str, str], set[tuple[str, str]]] = {}
    for pair in reconciliation.alignment.pairs:
        if pair.relation == "DISTINCT":
            continue
        a, b = (left.strategy, pair.left_mcu_id), (right.strategy, pair.right_mcu_id)
        partners.setdefault(a, set()).add(b)
        partners.setdefault(b, set()).add(a)
    parts: dict[str, set[str]] = {}
    for decomposition in (left, right):
        for candidate in decomposition.candidates:
            key = (decomposition.strategy, candidate.mcu.mcu_id)
            reached: set[str] = set()
            single = True
            for source in (key, *sorted(partners.get(key, ()))):
                ids = resolved.get(source, ())
                single = single and len(ids) == 1 and ids[0] in outputs
                reached.update(ids)
            for question in candidate.unresolved_questions:
                if not single:
                    untraceable.add(question)
                parts.setdefault(question, set()).update(reached)
    return {
        text: ("EVERY_TARGET", ()) if text in untraceable else ("PARTS", tuple(sorted(ids)))
        for text, ids in parts.items()
    }
