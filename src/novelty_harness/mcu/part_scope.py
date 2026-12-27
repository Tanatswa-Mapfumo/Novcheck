"""ADR-114: a part is only what the idea is or does (selector ``part-scope-v1``).

Two native rules on each decomposition, each with a named re-ask through the existing
loop. Neither ever asks for a component, mechanism or step to be deleted.

1. Framing: a candidate with no mechanism whose statement only restates the idea's
   grounded framing (problem, users or setting, significance, claimed advantages,
   constraints, the user's own evidence, unknowns, as the CIR holds them) is refused. The
   re-ask says: if it states what the idea is or does, keep it and give its mechanism
   in the input's own words; otherwise leave it to the CIR, which already carries it
   as context. An unknown counts only when its text is quoted from the input.
   A statement counts as framing only when each of its sentences is a whole sentence
   (or the whole text) of a framing field. A leading section heading such as
   ``Problem:`` is layout and is ignored, but only when it is short, starts a line of
   the original input and names none of the candidate's own feature concepts. A phrase
   that merely occurs inside a framing sentence is never enough.
2. Summary: a candidate whose every sentence is a whole sentence of other candidates
   of the same decomposition (at least two of them) adds nothing of its own. It is
   refused and the re-ask asks for it as a combination of those candidates (same
   statement, relationships for its steps). The contained candidates always stay.

Only additional refusals; nothing existing is loosened. Off unless selected.
"""

import re
from collections.abc import Iterable

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.models import MCUDecomposition

PART_SCOPE = "part-scope-v1"
FRAMING_MESSAGE = "candidate restates idea framing"
SUMMARY_MESSAGE = "candidate only repeats other candidates"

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
    """(CIR path, whitespace-normalized text) of every populated grounded framing field.

    An unknown is used only when its text is quoted from the input; others may be model
    text."""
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
        *((f"user_supplied_evidence[{i}]", v) for i, v in enumerate(idea.user_supplied_evidence)),
    ]
    original = _norm(idea.original_input)
    items.extend(  # only unknowns quoted from the input; others may be model text
        (f"unknowns[{i}]", v) for i, v in enumerate(idea.unknowns) if _norm(v) in original
    )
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
    if original is not None and not any(
        _norm(line).lstrip(">*#- ").startswith(heading + ":") for line in original.splitlines()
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


def _body(statement: str, original: str | None, concepts: Iterable[str]) -> str:
    text = _norm(statement)
    match = _HEADING.match(text)
    if match and _is_heading(match.group(1), original, concepts):
        return text[match.end() :]
    return text


def summarized(
    statements: dict[int, str],
    *,
    original: str | None = None,
    concepts: dict[int, tuple[str, ...]] | None = None,
) -> dict[int, tuple[int, ...]]:
    """Candidate position -> the other positions it only repeats (two or more).

    Every sentence of the summary (two or more) must be a whole sentence of another
    candidate, and the sentences together must come from at least two others; a sentence
    of its own (beyond a heading) means it is not a summary. All matching candidates are
    named, so the result does not depend on candidate order.
    """
    norm = {k: _norm(v) for k, v in statements.items()}
    found: dict[int, tuple[int, ...]] = {}
    for k, text in norm.items():
        body = _body(text, original, (concepts or {}).get(k, ()))
        sentences = [s for s in _SENTENCE_BREAK.split(body) if s]
        if not sentences:
            continue
        # Every candidate each sentence is a whole sentence of, so the answer never
        # depends on candidate order.
        matches = [
            {j for j, other in norm.items() if j != k and other != text and _aligned(s, other)}
            for s in sentences
        ]
        inner = tuple(sorted(set[int]().union(*matches)))
        if len(sentences) >= 2 and all(matches) and len(inner) >= 2:
            found[k] = inner
    return found


def part_scope_faults(
    result: MCUDecomposition, idea: CanonicalIdeaRepresentation
) -> tuple[str, ...]:
    """Positions and CIR paths only (never model text), for the named re-asks."""
    return framing_faults(result, idea) + summary_faults(result, idea)


def framing_faults(result: MCUDecomposition, idea: CanonicalIdeaRepresentation) -> tuple[str, ...]:
    fields = framing_fields(idea)
    found: list[str] = []
    for index, candidate in enumerate(result.candidates):
        if candidate.mcu.mechanism:
            continue  # it states how the idea works: never refused as framing
        path = framing_path(
            candidate.mcu.statement,
            fields,
            original=idea.original_input,
            concepts=tuple(f.concept for f in candidate.mcu.features),
        )
        if path is not None:
            found.append(
                f"candidates[{index}]: its statement only restates the idea's {path} and it "
                "has no mechanism"
            )
    return tuple(found)


def summary_faults(result: MCUDecomposition, idea: CanonicalIdeaRepresentation) -> tuple[str, ...]:
    found = summarized(
        {k: c.mcu.statement for k, c in enumerate(result.candidates)},
        original=idea.original_input,
        concepts={
            k: tuple(f.concept for f in c.mcu.features) for k, c in enumerate(result.candidates)
        },
    )
    return tuple(
        f"candidates[{k}]: every sentence of its statement is a sentence of "
        + ", ".join(f"candidates[{j}]" for j in inner)
        + f"; state candidates[{k}] as a combination of them instead"
        for k, inner in sorted(found.items())
    )


def validate_part_scope(result: MCUDecomposition, idea: CanonicalIdeaRepresentation) -> None:
    if framing_faults(result, idea):
        raise ValueError(FRAMING_MESSAGE)
    if summary_faults(result, idea):
        raise ValueError(SUMMARY_MESSAGE)
