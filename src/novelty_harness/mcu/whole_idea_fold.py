"""ADR-147 (Proposed, research rule whole-idea-fold-v1): the two readings' whole-idea
combinations become one target.

Under the typed decomposition (ADR-140) each reading gives exactly one whole-idea
combination. Both stand for the same idea, but their statements differ, so the
reference construction kept them as two combination targets (5 of 6 finished samples of
the typed batch of 1 January 2027). With the rule, when each reading has exactly one
whole-idea combination, the construction builds ONE combination from both: the first
reading's statement and label, every member and link of both (mapped to targets as
before), both readings' source quotes (the first reading's first), and the carried
features of both. Both source combinations lead to it in the combination lineage. The
native check that no meaningful combination is lost accepts it for either source
combination only when it holds that combination's members, links, features and quotes,
and its statement inside one of those quotes, so nothing of either reading is lost.

Option (b) (build thread ruling of 1 January, 23:18, narrowed by its review): the
two are folded only when their mapped member sets and mapped links are equal, so the
folded combination asks a source for exactly what each reading gave.

Without the rule, or when a reading has no whole-idea combination or more than one,
or when the two differ in mapped members or links, nothing changes (byte-identical).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from novelty_harness.mcu.models import CombinationCandidate, MCUDecomposition
from novelty_harness.mcu.typed_decomposition import TypedRow

WHOLE_IDEA_FOLD = "whole-idea-fold-v1"


@dataclass(frozen=True)
class WholeIdeaFold:
    """The whole-idea combination id of each reading that the fold joins."""

    left: str
    right: str

    def folds(self, strategy: str, combination_id: str) -> bool:
        if strategy == "INDEPENDENCE_FOCUSED":
            return combination_id == self.left
        if strategy == "RELATIONSHIP_FOCUSED":
            return combination_id == self.right
        return False


WholeIdeaIds = tuple[frozenset[str], frozenset[str]]


def whole_idea_ids(rows: Iterable[TypedRow]) -> frozenset[str]:
    """The ids of the whole-idea combinations that STAND in the folded reading (one in an
    accepted answer). Read from the typed fold's rows, not from the answer: when the typed
    fold joins the whole idea with an earlier combination on the same members, the one
    that stands keeps the earlier combination's id (separate review, finding 1)."""
    return frozenset(r.item_id for r in rows if r.kind == "WHOLE_IDEA" and r.depth == 1)


def whole_idea_fold(
    left: MCUDecomposition, right: MCUDecomposition, ids: WholeIdeaIds | None
) -> WholeIdeaFold | None:
    """The fold, when each reading has exactly one of its named whole-idea combinations
    among its combinations; otherwise None (nothing is folded)."""
    if ids is None:
        return None
    found = [
        ids[k] & {c.combination.combination_id for c in reading.combinations}
        for k, reading in enumerate((left, right))
    ]
    if any(len(one) != 1 for one in found):
        return None
    return WholeIdeaFold(next(iter(found[0])), next(iter(found[1])))


def holds(
    folded: CombinationCandidate,
    original: CombinationCandidate,
    members: Iterable[str],
    links: Iterable[tuple[str, str, str]],
) -> bool:
    """The folded combination keeps everything of ``original`` (members and links already
    mapped to targets): every member, link, carried feature and quote, and the
    original's statement inside one of its quotes."""
    combination = folded.combination
    return (
        set(members) == set(combination.member_ids)  # option (b): equal members only
        and set(links) <= {(r.subject, r.relation, r.object) for r in combination.relationships}
        and set(original.combination.features) <= set(combination.features)
        and set(original.source_support) <= set(folded.source_support)
        and any(original.combination.statement in q for q in folded.source_support)
    )
