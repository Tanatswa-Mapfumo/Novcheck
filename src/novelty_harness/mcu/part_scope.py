"""ADR-114: a part is only what the idea is or does (selector ``part-scope-v1``).

Two native rules, each with one named re-ask through the existing loops:

1. Framing (decomposition): a candidate whose statement only restates the idea's
   framing (its problem, users or setting, significance, claimed advantages,
   constraints, unknowns or the user's own evidence, as the CIR holds them) is not a
   part. Those facts stay in the CIR, which every later step already carries.
   A statement counts as framing only when each of its sentences is a whole sentence
   (or the whole text) of a CIR framing field. A leading section heading such as
   ``Problem:`` is layout and is ignored, but only when it is short, starts a line of
   the original input and names none of the candidate's own feature concepts. A phrase
   that merely occurs inside a framing sentence is never enough.
2. Containment (reconciliation plan): a represented group whose statement contains
   another represented group's statement as one or more whole sentences would make a
   section summary stand beside its own contents. The contained group is folded into
   the containing one. Only a set of folds that is valid all at once under the
   unchanged material and combination checks is ever asked for.

Only additional refusals; nothing existing is loosened. Off unless selected.
"""

import re
from collections.abc import Callable, Iterable, Mapping, Sequence

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.models import MCUDecomposition

PART_SCOPE = "part-scope-v1"
FRAMING_MESSAGE = "candidate restates idea framing"
CONTAINED_MESSAGE = "represented group statement contains another group's statement"

_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
_HEADING = re.compile(r"^([^.:!?]{1,60}):\s+")
_HEADING_WORDS = 8
# Function words never count as a concept that a heading names.
_COMMON = frozenset(
    "about also does from have into only should that their them there they this "
    "what when where which with would could been were will".split()
)
_WORD = re.compile(r"\w+")


def _norm(text: str) -> str:
    return " ".join(text.split())


def framing_fields(idea: CanonicalIdeaRepresentation) -> tuple[tuple[str, str], ...]:
    """(CIR path, whitespace-normalized text) of every populated framing field."""
    items: list[tuple[str, str | None]] = [
        ("problem.statement", idea.problem.statement),
        ("problem.target_users_or_context", idea.problem.target_users_or_context),
        *(
            (f"problem.significance_claims[{i}]", v)
            for i, v in enumerate(idea.problem.significance_claims)
        ),
        ("context.application_setting", idea.context.application_setting),
        *(
            (f"claimed_advantages[{i}].statement", a.statement)
            for i, a in enumerate(idea.claimed_advantages)
        ),
        *((f"constraints[{i}]", v) for i, v in enumerate(idea.constraints)),
        *((f"unknowns[{i}]", v) for i, v in enumerate(idea.unknowns)),
        *((f"user_supplied_evidence[{i}]", v) for i, v in enumerate(idea.user_supplied_evidence)),
    ]
    return tuple((path, _norm(text)) for path, text in items if text and _norm(text))


def _aligned(sentence: str, field: str) -> bool:
    """True when ``sentence`` occurs in ``field`` on sentence boundaries at both ends."""
    start = field.find(sentence)
    while start != -1:
        end = start + len(sentence)
        left = start == 0 or (start >= 2 and field[start - 1] == " " and field[start - 2] in ".!?")
        right = end == len(field) or (sentence[-1] in ".!?" and field[end] == " ")
        if left and right:
            return True
        start = field.find(sentence, start + 1)
    return False


def _covering_path(body: str, fields: Iterable[tuple[str, str]]) -> str | None:
    sentences = [s for s in _SENTENCE_BREAK.split(body) if s]
    if not sentences:
        return None
    paths: list[str] = []
    for sentence in sentences:
        hit = next((path for path, text in fields if _aligned(sentence, text)), None)
        if hit is None:
            return None
        paths.append(hit)
    return paths[0]


def _is_heading(heading: str, original: str | None, concepts: Iterable[str]) -> bool:
    """A leading ``Label:`` is layout only when it is short, starts a line of the
    original input, and names none of the candidate's own feature concepts."""
    words = _WORD.findall(heading.casefold())
    if not words or len(words) > _HEADING_WORDS:
        return False
    if original is not None and not re.search(
        r"(?:^|\n)[ \t>*#\-]*" + re.escape(heading) + r"\s*:", original
    ):
        return False
    named = {
        w
        for concept in concepts
        for w in _WORD.findall(concept.casefold())
        if len(w) > 3 and w not in _COMMON
    }
    return not named & set(words)


def framing_path(
    statement: str,
    fields: tuple[tuple[str, str], ...],
    *,
    original: str | None = None,
    concepts: Iterable[str] = (),
) -> str | None:
    """The first CIR framing path a statement only restates, or None when it says more.

    Each sentence must be a whole sentence (or the whole text) of a framing field; the
    sentences may come from different fields. A leading heading is ignored only when
    ``_is_heading`` accepts it.
    """
    text = _norm(statement)
    found = _covering_path(text, fields)
    match = _HEADING.match(text)
    if found is None and match and _is_heading(match.group(1), original, concepts):
        found = _covering_path(text[match.end() :], fields)
    return found


def part_scope_faults(
    result: MCUDecomposition, idea: CanonicalIdeaRepresentation
) -> tuple[str, ...]:
    """Positions and CIR paths only (never model text), for the named re-ask."""
    fields = framing_fields(idea)
    found: list[str] = []
    for index, candidate in enumerate(result.candidates):
        path = framing_path(
            candidate.mcu.statement,
            fields,
            original=idea.original_input,
            concepts=tuple(f.concept for f in candidate.mcu.features),
        )
        if path is not None:
            found.append(
                f"candidates[{index}]: its statement only restates the idea's {path}; "
                "remove this candidate and every combination member or relationship that "
                "names it"
            )
    return tuple(found)


def validate_part_scope(result: MCUDecomposition, idea: CanonicalIdeaRepresentation) -> None:
    if part_scope_faults(result, idea):
        raise ValueError(FRAMING_MESSAGE)


Combination = tuple[tuple[frozenset[str], ...], tuple[tuple[frozenset[str], frozenset[str]], ...]]


def contained_pairs(
    statements: Mapping[str, str],
    fields: Mapping[str, Mapping[str, str | None]],
    combinations: Sequence[Combination] = (),
) -> tuple[tuple[str, str], ...]:
    """(containing group, contained group) pairs the containment rule refuses.

    ``statements`` maps each represented group to its bound statement; ``fields`` to
    every bound material field. Each combination is (the output groups of each member,
    the (subject groups, object groups) of each relationship).

    A pair qualifies when the contained statement is one or more whole sentences of the
    containing one (never a phrase inside a sentence). Pairs are then taken greedily in
    a fixed order (longest containing statement first) and kept only while folding ALL
    kept pairs together stays valid under the unchanged constructor rules: in each fold,
    for every material field one value contains every other; every combination keeps at
    least two distinct groups; no combination relationship joins a group to itself.
    So the refusal always names a set of folds that can be made at once.
    """
    norm = {group: _norm(text) for group, text in statements.items()}
    candidates = sorted(
        (
            (outer, inner)
            for outer, outer_text in norm.items()
            for inner, inner_text in norm.items()
            if outer != inner
            and _aligned(inner_text, outer_text)
            and not (inner_text == outer_text and inner < outer)  # an identical pair once
        ),
        key=lambda pair: (-len(norm[pair[0]]), pair[0], -len(norm[pair[1]]), pair[1]),
    )
    parent = {group: group for group in norm}

    def root(group: str, links: Mapping[str, str]) -> str:
        while links[group] != group:
            group = links[group]
        return group

    kept: list[tuple[str, str]] = []
    for outer, inner in candidates:
        if root(outer, parent) == root(inner, parent):
            continue
        trial = dict(parent)
        trial[root(inner, trial)] = root(outer, trial)
        if _fold_valid(trial, fields, combinations, root):
            parent = trial
            kept.append((outer, inner))
    return tuple(kept)


def _fold_valid(
    links: Mapping[str, str],
    fields: Mapping[str, Mapping[str, str | None]],
    combinations: Sequence[Combination],
    root: Callable[[str, Mapping[str, str]], str],
) -> bool:
    folds: dict[str, list[str]] = {}
    for group in links:
        folds.setdefault(root(group, links), []).append(group)
    for members in folds.values():
        names = {name for group in members for name in fields.get(group, {})}
        for name in names:
            values = {_norm(fields.get(g, {}).get(name) or "") for g in members} - {""}
            if values and not any(all(v in top for v in values) for top in values):
                return False
    for member_groups, relationships in combinations:
        mapped = {root(g, links) for groups in member_groups for g in groups if g in links}
        if len(mapped) < 2:
            return False
        for subjects, objects in relationships:
            if any(
                root(s, links) == root(o, links)
                for s in subjects
                for o in objects
                if s in links and o in links
            ):
                return False
    return True
