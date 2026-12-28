"""ADR-129 (research Rule 5, rule combination-statement-v1 only): whether the idea's own
text states how two members of a combination work together.

A combination with no agreed link is assessable only when one sentence of the idea
says how two of its members work together. More matching here makes more combinations
assessable (the unsafe direction), so matching is strict, and was tightened over six
review rounds (see ADR-129):
- a member is named only by its head noun (the last non-generic label word), plural
  folded, and only when no other part has that word in its id or label;
- the first member is followed at once (after at most two linking words) by a verb
  from a fixed list, and the second member is that verb's object, at most two words
  later, with no punctuation, conjunction, copula or preposition between;
- questions, negated, hedged and background sentences are skipped.
"A sensor, a relay and a lamp" relates nothing; "the sensor switches the relay" does.

Residual risk (stated in ADR-129): two clauses in one sentence ("the pump starts and
the valve closes") pass although they may not state an interaction, a background
sentence without a marker word passes, and a member named only by a synonym or a
pronoun, or a verb missing from the list, is not found (that direction only keeps a
combination at "already exists" only)."""

from __future__ import annotations

import re
from collections.abc import Iterable

from novelty_harness.domain.mcu import MCU
from novelty_harness.mcu.alignment import generic_word, name_words, plain_word

# Review M2 (rounds 1 and 2): any word between two members, then any listed verb
# between them, counted as a relation, so plain lists ("a pump, a power supply and a
# tank"), negations and background sentences passed. Now the first member must be
# followed at once (after at most two linking words such as "that", "then", "also")
# by a verb of working together from this list. A verb that is also a common noun or
# adjective counts only in an -s, -es, -ed or -ing form. A closed list: a verb missing
# from it only leaves a combination at "already exists" only (the safe direction).
RELATING_VERBS = frozenset(
    """activate actuate close connect control cut disable disconnect drive enable energize
    feed fill interrupt isolate move open operate pass power regulate release remove
    reset restart send signal start stop supply switch trigger turn""".split()
)
NOUN_LIKE = frozenset(
    """close control cut drive feed fill move open pass power release reset restart
    send signal start stop supply switch trigger turn""".split()
)
LINKING = frozenset("that which then also only directly automatically always already".split())
# Round 6: a member after one of these is compared or excluded, not the subject.
CONTRAST = frozenset("unlike like besides than as except instead".split())
DETERMINERS = frozenset("the a an its their this these those each every".split())
# Round 8: a comma or colon does not start a clause here, so "Probably, the pump ..."
# or "Hypothesis: the pump ..." keeps its hedge in front of the subject. Only ";" and
# ", and" open a clause (stated_relation).
# Words that may not stand between the verb and its object: conjunctions, copulas
# and every common preposition (only "on"/"off" after "switch"/"turn" may stand there)
# (round 5: "starts after the valve", "stops near the valve" state order or place).
BREAKS = frozenset(
    """and or but are is was were be been of with while whereas then than like unlike
    as after before near beside besides toward towards past around behind above below
    under over from by at in for against along across through until within without
    inside outside beyond between among upon via per onto to into""".split()
)
NEGATORS = frozenset(
    """not never no without nor cannot neither none fail fails failed failing unable
    lack lacks instead rather if unless whether could would might may should perhaps
    maybe possibly suppose supposing hypothetically prevent prevents prevented
    preventing avoid avoids avoided avoiding""".split()
)
BACKGROUND = frozenset(
    """known existing conventional usual usually typical typically today currently prior
    traditional traditionally standard earlier common commonly previously historically
    conventionally past formerly""".split()
)


def _verb(word: str) -> bool:
    """True when ``word`` is a form of a relating verb (a noun-like one inflected)."""
    if word in RELATING_VERBS:
        return word not in NOUN_LIKE
    if word.endswith(("ies", "ied")) and word[:-3] + "y" in RELATING_VERBS:
        return True
    for suffix in ("ing", "es", "ed", "s", "d"):
        if word.endswith(suffix):
            stem = word[: -len(suffix)]
            if stem in RELATING_VERBS or stem + "e" in RELATING_VERBS:
                return True
            if len(stem) > 2 and stem[-1] == stem[-2] and stem[:-1] in RELATING_VERBS:
                return True  # "stopped", "stopping"
    return False


def _sentences(text: str) -> list[str]:
    """Sentences, each with its closing mark; a question is left out."""
    # A mark ends a sentence only before a space or the end ("1.5 bar" stays whole).
    found = [s for s in re.split(r"(?<=[.!?;])(?=\s|$)|\n", text) if s and s.strip()]
    return [s for s in found if not s.rstrip().endswith("?")]


def _head(mcu: MCU) -> str:
    """The label's last word that is not generic, short or a number ("relay" in "Relay
    control unit"), plural folded; "" if none."""
    flat = "".join(ch if ch.isalnum() else " " for ch in mcu.label.casefold()).split()
    for word in reversed([plain_word(w) for w in flat]):
        if len(word) >= 3 and not word.isdigit() and not generic_word(word):
            return word
    return ""


def stated_relation(text: str, members: Iterable[MCU], parts: Iterable[MCU]) -> str | None:
    """The first sentence of ``text`` that relates two of ``members``, else None.
    ``parts`` is every part of the graph (members included)."""
    members, parts = list(members), list(parts)
    words = {m.mcu_id: name_words(m) for m in parts}
    for m in members:
        words.setdefault(m.mcu_id, name_words(m))
    own = {
        m.mcu_id: {_head(m)} - set().union(*(w for k, w in words.items() if k != m.mcu_id))
        for m in members
    }
    own = {k: v - {""} for k, v in own.items()}
    for sentence in _sentences(text):
        # Round 4: punctuation is kept as a token, so a comma, colon or hyphen between
        # a member and the verb, or the verb and the other member, breaks the relation.
        raw = re.findall(r"[a-z0-9]+|[^\sa-z0-9]", sentence.casefold())
        folded = sentence.casefold().replace("\u2019", "'")
        plain = {t for t in raw if t.isalnum()}
        if NEGATORS & plain or BACKGROUND & plain or "n't" in folded:
            continue
        tokens = [plain_word(w) for w in raw]
        mentions = [
            (index, mcu_id)
            for index, token in enumerate(tokens)
            for mcu_id, named in own.items()
            if token in named
        ]
        for (i, first), (j, second) in zip(mentions, mentions[1:], strict=False):
            if first == second:
                continue
            k = i + 1
            while k < j and k - i <= 2 and raw[k] in LINKING:
                k += 1
            # Rounds 3 and 4: the verb must take the second member as its object: at
            # most two words (an article, an adjective, "on") and no punctuation or
            # "and", "is", "of" ... between them, so a plural or gerund noun ("pump
            # switches and the valve", "pump supplies, valve spares") is not a verb.
            # Round 7: the first member must open its clause as the subject: only
            # an article or its own name words ("the water pump") may come before
            # it since the sentence start, ";" or "and". Word lists of
            # hedges and negations leak ("probably", "nothing suggests", "unlike a
            # bigger pump"); a subject opening the clause does not need them.
            # Round 9: "and" opens a clause only as ", and" (so "the tank and the
            # pump" is one subject, not a fresh clause).
            start = max(
                (
                    t
                    for t in range(i)
                    if raw[t] == ";" or (raw[t] == "and" and t > 0 and raw[t - 1] == ",")
                ),
                default=-1,
            )
            before = raw[start + 1 : i]
            between = set(raw[k + 1 : j])
            if (
                k < j
                and len(before) <= 3
                and all(
                    t in DETERMINERS or t == "same" or plain_word(t) in words[first] for t in before
                )
                and _verb(raw[k])
                # "on"/"off" only as the particle of "switch"/"turn" ("switches on").
                and (not {"on", "off"} & between or raw[k].startswith(("switch", "turn")))
                and j - k <= 3
                and not BREAKS & set(raw[k + 1 : j])
                and all(t.isalnum() for t in raw[k + 1 : j])
                # Round 9: nothing set off after the relation ("..., which is false",
                # "..., the rival says", "..., supposedly"): no comma, colon or bracket
                # in the rest of the sentence.
                and not {",", ":", "(", ")", "-"} & set(raw[j + 1 :])
            ):
                return sentence.strip()
    return None
