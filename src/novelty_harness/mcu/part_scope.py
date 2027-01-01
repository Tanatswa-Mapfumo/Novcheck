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
   statement, relationships for its steps). The contained candidates always stay. A
   candidate wholly inside ONE other candidate is a real part and is never named.
3. Feature retention: once an answer has been re-asked under rule 1 or 2, no feature
   of ANY of its candidates may be lost by a later answer: each must be held by a
   candidate of the later answer (same concept, or a whole phrase with a word of its
   own), or be a whole phrase of the framing sentences a named candidate matched.
   Held by features and text, never by id. Otherwise it is re-asked again (same attempt
   limit).

Every named candidate and what became of it is recorded by position, id, rule, CIR
path and counts only (``scope_outcomes``), never model text.

Only additional refusals; nothing existing is loosened. Off unless selected.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.domain.mcu import MCU
from novelty_harness.mcu.models import MCUDecomposition

PART_SCOPE = "part-scope-v1"
# ADR-118: part-scope-v2 keeps every part-scope rule and adds alignment by mutual best match.
PART_SCOPES = ("part-scope-v1", "part-scope-v2", "part-scope-v3")
FRAMING_MESSAGE = "candidate restates idea framing"
SUMMARY_MESSAGE = "candidate only repeats other candidates"
RETENTION_MESSAGE = "set-aside candidate feature not retained"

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


def sentence_paths(
    statement: str,
    fields: tuple[tuple[str, str], ...],
    *,
    original: str | None = None,
    concepts: Iterable[str] = (),
) -> tuple[str | None, ...]:
    """The framing path each sentence of a statement restates (None where none does),
    a leading heading set aside as ``framing_path`` sets it aside. Used by ADR-130."""
    body = _body(statement, original, tuple(concepts))
    return tuple(
        _covering_path(sentence, fields) for sentence in _SENTENCE_BREAK.split(body) if sentence
    )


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
    candidate (headings set aside on both sides), the sentences must be spread over at
    least two others, each of them shorter than the summary, and no single other
    candidate (an identical copy included) may hold them all: a part inside one larger
    candidate is a real part and is never named. A sentence of its own (beyond a
    heading) means it is not a summary. All matching candidates are named, so the result
    does not depend on candidate order.
    """
    norm = {k: _norm(v) for k, v in statements.items()}
    # Each candidate's own sentences, its heading set aside, so a container that has a
    # heading still covers its contents (Mac review of v3, MAT-1).
    split = {
        k: [
            s
            for s in _SENTENCE_BREAK.split(_body(text, original, (concepts or {}).get(k, ())))
            if s
        ]
        for k, text in norm.items()
    }
    bodies = {k: " ".join(v) for k, v in split.items()}
    found: dict[int, tuple[int, ...]] = {}
    for k, sentences in split.items():
        if len(sentences) < 2:
            continue
        # Every candidate each sentence is a whole sentence of, so the answer never
        # depends on candidate order. An identical candidate counts as a cover.
        matches = [
            {j for j in norm if j != k and (_aligned(s, bodies[j]) or _aligned(s, norm[j]))}
            for s in sentences
        ]
        if not all(matches) or matches[0].intersection(*matches[1:]):
            continue  # a sentence of its own, or wholly inside ONE other: a real part
        inner = tuple(sorted(set[int]().union(*matches)))
        # Only a candidate larger than each one it repeats summarizes them; overlapping
        # windows and cycles of equal size are never named.
        if len(inner) >= 2 and all(len(split[j]) < len(sentences) for j in inner):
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
        if not result.candidates[k].mcu.mechanism  # it states how the idea works
    )


def validate_part_scope(result: MCUDecomposition, idea: CanonicalIdeaRepresentation) -> None:
    if framing_faults(result, idea):
        raise ValueError(FRAMING_MESSAGE)
    if summary_faults(result, idea):
        raise ValueError(SUMMARY_MESSAGE)


@dataclass(frozen=True, slots=True)
class ScopeFlag:
    """One candidate of an answer that a part-scope re-ask rejected (positions and ids
    only are ever shown or recorded). ``rule`` is "framing" or "summary" for a named
    candidate and "unnamed" for every other candidate of that answer."""

    mcu_id: str
    rule: str
    position: int
    matched: tuple[str, ...]  # CIR paths (framing) or mcu_ids it repeats (summary)
    framing: tuple[str, ...]  # casefolded framing sentences it matched (framing only)
    features: tuple[str, ...]  # casefolded feature concepts
    statement: str = ""  # casefolded statement, to see a renamed candidate (never recorded)
    answer: int = 1  # which named proposal (1-based) the position refers to
    sentences: tuple[str, ...] = ()  # its own statement sentences, heading aside
    relations: tuple[tuple[str, str, str], ...] = ()  # (subject, relation, object) concepts
    fields: tuple[tuple[str, str], ...] = ()  # (material field, casefolded value) if set


@dataclass(frozen=True, slots=True)
class ScopeCombination:
    """One combination of an answer a part-scope re-ask rejected (never recorded)."""

    position: int
    answer: int
    sentences: tuple[str, ...]  # its statement sentences
    members: tuple[tuple[str, ...], ...]  # each member's statement sentences
    relations: tuple[tuple[int, str, int], ...] = ()  # (member index, relation, member index)


# Words too common to show that a feature is held by a phrase match (minor 4).
_FILLER = _COMMON | frozenset("the and for are was not but its can has had any all one".split())


def _fold(text: str) -> str:
    return _norm(text).casefold()


def _phrase_in(phrase: str, text: str) -> bool:
    """``phrase`` occurs in ``text`` on word boundaries at both ends (no regex search)."""
    if not phrase:
        return False
    start = text.find(phrase)
    while start != -1:
        end = start + len(phrase)
        left = start == 0 or not text[start - 1].isalnum()
        right = end == len(text) or not text[end].isalnum()
        if left and right:
            return True
        start = text.find(phrase, start + 1)
    return False


def _substantive(feature: str) -> bool:
    """A phrase match counts only for a feature with a word of its own (minor 4)."""
    return any(len(w) >= 3 and w not in _FILLER for w in _WORD.findall(feature))


def scope_flags(
    result: MCUDecomposition, idea: CanonicalIdeaRepresentation
) -> tuple[ScopeFlag, ...]:
    """Every candidate rule 1 or 2 names in ``result``, with what it matched."""
    fields = framing_fields(idea)
    flags: list[ScopeFlag] = []
    for index, candidate in enumerate(result.candidates):
        mcu = candidate.mcu
        if mcu.mechanism:
            continue
        concepts = tuple(f.concept for f in mcu.features)
        path = framing_path(mcu.statement, fields, original=idea.original_input, concepts=concepts)
        if path is None:
            continue
        body = _body(mcu.statement, idea.original_input, concepts)
        sentences = [s for s in _SENTENCE_BREAK.split(body) if s]
        hits = [p for p, t in fields if any(_aligned(s, t) for s in sentences)] or [path]
        flags.append(
            ScopeFlag(
                mcu_id=mcu.mcu_id,
                rule="framing",
                position=index,
                matched=tuple(hits),
                framing=tuple(s.casefold() for s in sentences),  # the matched sentences
                features=tuple(_fold(c) for c in concepts),
                statement=_fold(mcu.statement),
            )
        )
    found = summarized(
        {k: c.mcu.statement for k, c in enumerate(result.candidates)},
        original=idea.original_input,
        concepts={
            k: tuple(f.concept for f in c.mcu.features) for k, c in enumerate(result.candidates)
        },
    )
    for index, inner in sorted(found.items()):
        mcu = result.candidates[index].mcu
        if mcu.mechanism:
            continue
        flags.append(
            ScopeFlag(
                mcu_id=mcu.mcu_id,
                rule="summary",
                position=index,
                matched=tuple(result.candidates[j].mcu.mcu_id for j in inner),
                framing=(),
                features=tuple(_fold(f.concept) for f in mcu.features),
                statement=_fold(mcu.statement),
            )
        )
    return tuple(flags)


def _sentences(
    statement: str, original: str | None, concepts: Iterable[str] = ()
) -> tuple[str, ...]:
    return tuple(s for s in _SENTENCE_BREAK.split(_body(statement, original, concepts)) if s)


_MATERIAL = ("mechanism", "purpose", "object_or_target", "intended_effect", "context")


def _fields(mcu: MCU) -> tuple[tuple[str, str], ...]:
    found: list[tuple[str, str]] = []
    for name in _MATERIAL:
        value = getattr(mcu, name)
        if isinstance(value, str) and _fold(value):
            found.append((name, _fold(value)))
    return tuple(found)


def _as_it_was(flag: ScopeFlag, mcu: MCU) -> list[str]:
    """What ``mcu`` (stating exactly ``flag``'s sentences) lacks of it: material fields
    (kept or contained), its own features and its own relationships (sixth round)."""
    missing = [name for name, value in flag.fields if value not in _fold(getattr(mcu, name) or "")]
    # Its own features stay in its own feature list (seventh round), not only as words.
    own_features = {_fold(f.concept) for f in mcu.features}
    missing += [f"features[{i}]" for i, f in enumerate(flag.features) if f not in own_features]
    own = set(_relations(mcu))
    missing += [f"relationships[{i}]" for i, r in enumerate(flag.relations) if r not in own]
    return missing


def _relations(mcu: MCU) -> tuple[tuple[str, str, str], ...]:
    concepts = {f.feature_id: _fold(f.concept) for f in mcu.features}
    return tuple(
        (concepts.get(r.subject, ""), _fold(r.relation), concepts.get(r.object, ""))
        for r in mcu.relationships
    )


def answer_snapshot(
    result: MCUDecomposition, idea: CanonicalIdeaRepresentation, *, answer: int = 1
) -> tuple[ScopeFlag, ...]:
    """Every candidate of an answer a part-scope re-ask rejected: the named ones as
    ``scope_flags`` gives them, every other one as "unnamed" (Mac review of v3, MAT-2),
    each with its own sentences and relationships."""
    named = {flag.position: flag for flag in scope_flags(result, idea)}
    flags: list[ScopeFlag] = []
    for k, c in enumerate(result.candidates):
        mcu = c.mcu
        concepts = tuple(f.concept for f in mcu.features)
        sentences = _sentences(mcu.statement, idea.original_input, concepts)
        relations = _relations(mcu)
        fields = _fields(mcu)
        if k in named:
            flags.append(
                replace(
                    named[k],
                    answer=answer,
                    sentences=sentences,
                    relations=relations,
                    fields=fields,
                )
            )
        else:
            flags.append(
                ScopeFlag(
                    mcu_id=mcu.mcu_id,
                    rule="unnamed",
                    position=k,
                    matched=(),
                    framing=(),
                    features=tuple(_fold(c) for c in concepts),
                    statement=_fold(mcu.statement),
                    answer=answer,
                    sentences=sentences,
                    relations=relations,
                    fields=fields,
                )
            )
    return tuple(flags)


def combination_snapshot(
    result: MCUDecomposition, idea: CanonicalIdeaRepresentation, *, answer: int = 1
) -> tuple[ScopeCombination, ...]:
    by_id = {c.mcu.mcu_id: c.mcu for c in result.candidates}
    return tuple(
        ScopeCombination(
            position=k,
            answer=answer,
            sentences=_sentences(c.combination.statement, idea.original_input),
            members=tuple(
                _sentences(
                    by_id[m].statement, idea.original_input, (f.concept for f in by_id[m].features)
                )
                if m in by_id
                else ()
                for m in c.combination.member_ids
            ),
            relations=tuple(
                (
                    c.combination.member_ids.index(r.subject),
                    _fold(r.relation),
                    c.combination.member_ids.index(r.object),
                )
                for r in c.combination.relationships
                if r.subject in c.combination.member_ids and r.object in c.combination.member_ids
            ),
        )
        for k, c in enumerate(result.combinations)
    )


def _shapes(statement: str) -> set[frozenset[str]]:
    """The sentence sets a statement can stand for: with and without a leading heading."""
    whole = tuple(s for s in _SENTENCE_BREAK.split(_norm(statement)) if s)
    return {frozenset(whole), frozenset(_sentences(statement, None))}


def _texts(result: MCUDecomposition) -> list[str]:
    """Every statement (and heading-free body) and combination statement of an answer."""
    texts: list[str] = []
    for c in result.candidates:
        texts.append(_norm(c.mcu.statement))
        texts.append(" ".join(_sentences(c.mcu.statement, None)))
        match = _HEADING.match(_norm(c.mcu.statement))
        if match:
            texts.append(_norm(c.mcu.statement)[match.end() :])
    for c in result.combinations:
        texts.append(_norm(c.combination.statement))
        texts.append(" ".join(_sentences(c.combination.statement, None)))
    return texts


@dataclass(frozen=True, slots=True)
class _Group:
    statements: tuple[str, ...]  # its statement, with and without a leading heading
    members: tuple[frozenset[str], ...]
    links: frozenset[tuple[frozenset[str], str, frozenset[str]]]


def _groups(result: MCUDecomposition) -> list[_Group]:
    """Each combination of an answer, its members and links as sentence sets (both
    shapes of each member, with and without a heading)."""
    by_id = {c.mcu.mcu_id: c.mcu for c in result.candidates}
    groups: list[_Group] = []
    for item in result.combinations:
        c = item.combination
        shapes = {m: _shapes(by_id[m].statement) for m in c.member_ids if m in by_id}
        groups.append(
            _Group(
                statements=(_norm(c.statement), " ".join(_sentences(c.statement, None))),
                members=tuple(shape for m in c.member_ids for shape in shapes.get(m, ())),
                links=frozenset(
                    (a, _fold(r.relation), b)
                    for r in c.relationships
                    for a in shapes.get(r.subject, ())
                    for b in shapes.get(r.object, ())
                ),
            )
        )
    return groups


def _in_one(sentences: tuple[str, ...], texts: Iterable[str]) -> bool:
    return bool(sentences) and any(all(_aligned(s, t) for s in sentences) for t in texts)


def _holds(feature: str, mcus: Iterable[MCU]) -> bool:
    for mcu in mcus:
        if feature in {_fold(f.concept) for f in mcu.features}:
            return True
        text = _fold(" ".join(filter(None, (mcu.statement, mcu.mechanism))))
        if _substantive(feature) and _phrase_in(feature, text):
            return True
    return False


def _held(flag: ScopeFlag, result: MCUDecomposition) -> tuple[tuple[bool, bool], ...]:
    """Per feature: (held by a candidate of ``result``, occurs anywhere in the framing
    sentences it matched, case aside, as grounding reads support)."""
    kept = [c.mcu for c in result.candidates]
    return tuple(
        (
            _holds(feature, kept),
            # As grounding reads support (seventh round): anywhere in the matched framing
            # sentences, case aside, so a stem such as "indoor" in "indoors" counts.
            _substantive(feature) and any(feature in t for t in flag.framing),
        )
        for feature in flag.features
    )


def _kept(flag: ScopeFlag, result: MCUDecomposition) -> MCU | None:
    """The candidate that keeps ``flag``: its id or (renamed) its statement, AND its
    exact sentences and every one of its features (an id alone is never enough)."""
    shape = frozenset(flag.sentences)
    by_id = [c.mcu for c in result.candidates if c.mcu.mcu_id == flag.mcu_id]
    by_text = [
        c.mcu
        for c in result.candidates
        if flag.statement and _fold(c.mcu.statement) == flag.statement
    ]
    for mcu in (*by_id, *by_text):
        if (not shape or shape in _shapes(mcu.statement)) and all(
            _holds(f, (mcu,)) for f in flag.features
        ):
            return mcu
    return None


def _stated(flag: ScopeFlag, result: MCUDecomposition) -> MCU | None:
    """A candidate that still states a framing flag's exact sentences, whatever became
    of its framing features: it is searched as a part, so it is never recorded as set
    aside (ADR-115 review: a framing feature may go, the part stays)."""
    shape = frozenset(flag.sentences)
    if not shape:
        return None
    return next(
        (
            c.mcu
            for c in result.candidates
            if (c.mcu.mcu_id == flag.mcu_id or _fold(c.mcu.statement) == flag.statement)
            and shape in _shapes(c.mcu.statement)
        ),
        None,
    )


def retention_faults(
    flags: Iterable[ScopeFlag],
    result: MCUDecomposition,
    combinations: Iterable[ScopeCombination] = (),
) -> tuple[str, ...]:
    """Rule 3: nothing of any candidate of an answer a part-scope re-ask rejected may be
    lost, except a named framing candidate set aside as background. Held by features,
    sentences, relationships and combinations, never by id:

    - each feature is held by some candidate (same concept, or a whole phrase with a word
      of its own), or is a whole phrase of the framing sentences a named candidate matched;
    - each statement sentence of a candidate not named as framing is a whole sentence of
      some candidate or combination statement of the new answer;
    - each relationship (subject concept, relation, object concept) of a candidate not
      named is a relationship of some candidate of the new answer;
    - each combination whose members all still stand (each member's sentences inside one
      candidate) is still stated by one combination.
    """
    found: list[str] = []
    seen: set[str] = set()
    texts = _texts(result)
    relations = {r for c in result.candidates for r in _relations(c.mcu)}
    shapes = {shape for c in result.candidates for shape in _shapes(c.mcu.statement)}
    groups = _groups(result)
    combined = [t for g in groups for t in g.statements]
    by_id = {c.mcu.mcu_id: c.mcu for c in result.candidates}
    # Combination relationships as (subject concept, relation, object concept), through
    # the features of the members they join.
    linked = {
        (_fold(a.concept), _fold(r.relation), _fold(b.concept))
        for item in result.combinations
        for r in item.combination.relationships
        if r.subject in by_id and r.object in by_id
        for a in by_id[r.subject].features
        for b in by_id[r.object].features
    }

    def add(item: str) -> None:
        if item not in seen:
            seen.add(item)
            found.append(item)

    flags = tuple(flags)
    # A statement named a summary in any re-asked answer is held as a summary in every
    # one, so an earlier "unnamed, as it was" never contradicts its re-ask (sixth round).
    summaries = {f.statement for f in flags if f.rule == "summary"}
    for flag in flags:
        rule = "summary" if flag.rule == "unnamed" and flag.statement in summaries else flag.rule
        where = f"candidates[{flag.position}] of named proposal {flag.answer}"
        lost = [i for i, (kept, framing) in enumerate(_held(flag, result)) if not (kept or framing)]
        if rule == "summary" and _in_one(flag.sentences, combined):
            lost = []  # stated as a combination, as its re-ask asks: its own words go
        if rule == "summary":
            # Its own relationships stay, whatever the answer does with it: stated as a
            # combination, or left out (Mac review of v4, MAT-A).
            # Exact match only: a lookalike ("sensor housing controls lamp holder") may
            # not stand in for it, so a miss costs a re-ask, never a part (Mac review of
            # v5, MAT-B).
            moved = [i for i, r in enumerate(flag.relations) if r not in relations | linked]
            if moved:
                add(
                    f"{where}: its "
                    + ", ".join(f"relationships[{i}]" for i in moved)
                    + " is held by no candidate or combination relationship of this answer; "
                    "move it to the combination that states it"
                )
        if lost:
            add(
                f"{where}: its "
                + ", ".join(f"features[{i}]" for i in lost)
                + " is held by no candidate of this answer"
                + (" and is not in the framing it matched" if flag.rule == "framing" else "")
                + "; keep that candidate"
                + (
                    " and set its mechanism from the input's own words"
                    if flag.rule == "framing"
                    else ""
                )
            )
        if flag.rule == "framing":
            continue  # it may be set aside as background
        if rule == "unnamed":
            # It stays a part of its own, as it was: some candidate states exactly its
            # sentences and keeps its material fields, features and relationships (fifth
            # and sixth rounds: never dropped, folded, emptied or stripped to a shell).
            if not flag.sentences:
                continue
            shape = frozenset(flag.sentences)
            same = [c.mcu for c in result.candidates if shape in _shapes(c.mcu.statement)]
            if not same:
                add(
                    f"{where}: no candidate of this answer states exactly its statement; "
                    "keep that candidate as it was"
                )
                continue
            gaps = [_as_it_was(flag, mcu) for mcu in same]
            if all(gaps):
                best = next(
                    (g for mcu, g in zip(same, gaps, strict=True) if mcu.mcu_id == flag.mcu_id),
                    gaps[0],
                )
                add(
                    f"{where}: the candidate stating exactly its statement lacks its "
                    + ", ".join(best)
                    + "; keep that candidate as it was"
                )
            continue
        gone = [
            i
            for i, sentence in enumerate(flag.sentences)
            if not any(_aligned(sentence, t) for t in texts)
        ]
        if gone:
            add(
                f"{where}: its statement sentence "
                + ", ".join(str(i + 1) for i in gone)
                + " is held by no candidate or combination of this answer; keep that candidate"
            )
    for combination in combinations:
        # Its members that still stand as parts (a member set aside as background does
        # not), and the relationships between them, must be one combination still.
        standing = [
            i
            for i, member in enumerate(combination.members)
            if member and frozenset(member) in shapes
        ]
        if len(standing) < 2:
            continue
        needed = {frozenset(combination.members[i]) for i in standing}
        links = {
            (frozenset(combination.members[a]), relation, frozenset(combination.members[b]))
            for a, relation, b in combination.relations
            if a in standing and b in standing
        }
        whole = len(standing) == len(combination.members)
        if not any(
            needed <= set(group.members)
            and links <= group.links
            and (not whole or _in_one(combination.sentences, group.statements))
            for group in groups
        ):
            add(
                f"combinations[{combination.position}] of named proposal "
                f"{combination.answer}: its kept members and the relationships between them "
                "are stated by no one combination of this answer; keep that combination "
                "(without any member set aside as background)"
            )
    return tuple(found)


def validate_retention(
    flags: Iterable[ScopeFlag],
    result: MCUDecomposition,
    combinations: Iterable[ScopeCombination] = (),
) -> None:
    if retention_faults(flags, result, combinations):
        raise ValueError(RETENTION_MESSAGE)


def scope_outcomes(flags: Iterable[ScopeFlag], result: MCUDecomposition) -> list[dict[str, object]]:
    """Per named candidate (first naming of each rule and statement): rule, ids, CIR
    paths, outcome and feature counts only.

    Keyed by content, never by id (Mac review of ADR-115, M1): a later answer that
    reuses an id for another named statement gets its own row."""
    combined = [set(c.combination.member_ids) for c in result.combinations]
    rows: list[dict[str, object]] = []
    recorded: set[tuple[str, str]] = set()
    for flag in flags:
        if flag.rule == "unnamed" or (flag.rule, flag.statement) in recorded:
            continue
        recorded.add((flag.rule, flag.statement))
        mcu = _kept(flag, result) or (_stated(flag, result) if flag.rule == "framing" else None)
        if mcu is not None:
            outcome = "kept_with_mechanism" if mcu.mechanism else "kept"
        elif flag.rule == "summary":
            members = set(flag.matched)
            outcome = (
                "stated_as_combination"
                if any(members <= group for group in combined)
                else "left_out"
            )
        else:
            outcome = "set_aside_as_background"
        held = _held(flag, result)
        rows.append(
            {
                "mcu_id": flag.mcu_id,
                "rule": flag.rule,
                "first_position": flag.position,
                "named_proposal": flag.answer,
                "matched": list(flag.matched),
                "outcome": outcome,
                "features": len(flag.features),
                "features_carried_by_kept_candidates": sum(1 for k, _ in held if k),
                "features_in_matched_framing": sum(1 for _, f in held if f),
            }
        )
    return rows
