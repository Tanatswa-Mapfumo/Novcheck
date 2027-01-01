"""ADR-161 (Proposed): when a product's name stands in a page, and when two names are one.

The first rule is that of ``scripts/web_product_check.py``, frozen before its searches, and
widened to names with digits and other scripts. Counting is always "at least", so wherever
two names may be one product they are counted as one.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Final

from novelty_harness.research.web_pages import LETTER, plain, stem, words_of

_PART: Final = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|[^\W\d_]+")
# Words that name a kind of firm, not the firm.
_FIRM: Final = frozenset("the company co inc ltd limited llc plc gmbh ag sa corp group".split())


def name_stands_in(name: str, text: str) -> bool:
    """The name's letters in order, not inside a longer word, at most three signs between
    its parts. Capitals, accents and trade marks make no difference."""
    parts = _PART.findall(plain(name))
    if sum(map(len, parts)) < 2:
        return False
    either = "[^a-z0-9]{0,3}".join(re.escape(part.casefold()) for part in parts)
    return re.search(f"(?<!{LETTER}){either}(?!{LETTER})", plain(text).casefold()) is not None


def is_only(name: str, phrases: Iterable[str]) -> bool:
    """Whether the name is nothing but words of what was searched for: then it names a
    kind of product ("solar panel cleaning robot"), not a product."""
    asked = {stem(w) for phrase in phrases for w in words_of(phrase)}
    return all(stem(word) in asked for word in words_of(plain(name)))


def looks_like_a_name(name: str, text: str) -> bool:
    """False for common words, as the page writes them: in lower case anywhere, or several
    words of which only the first has a capital, and only where it begins a sentence
    ("Cordless pump"). Brands written
    in lower case are lost to the count, not to the reader. Scripts without capitals pass."""
    parts = [re.escape(word) for word in plain(name).split()]
    page = plain(text)
    found = list(re.finditer(rf"(?<!{LETTER}){' '.join(parts)}(?!{LETTER})", page, re.IGNORECASE))
    beginnings = 0
    for match in found:
        words = match[0].split()
        if match[0] == match[0].casefold() and match[0] != match[0].upper():
            return False
        if len(words) > 1 and not any(c.isupper() or c.isdigit() for w in words[1:] for c in w):
            begins = re.search(r"(?:^|[.!?:|]\s+)$", page[: match.start()]) is not None
            beginnings += begins and words[0][1:] == words[0][1:].casefold()
    return not found or beginnings < len(found)


def same_name(one: str, other: str, beside: Iterable[str] = ()) -> bool:
    """Whether two names may be one: all words of one stand in the other, or its letters
    do. That is asked of the whole names, and again without model numbers, words for a kind
    of firm and the words searched for."""
    whole = (words_of(one), words_of(other))
    return _within(*whole) or _within(_core(one, beside), _core(other, beside))


def _within(first: list[str], second: list[str]) -> bool:
    if set(first) <= set(second) or set(second) <= set(first):
        return True
    short, long = sorted(("".join(first), "".join(second)), key=len)
    return short in long


def _core(name: str, beside: Iterable[str]) -> list[str]:
    asked = {stem(w) for phrase in beside for w in words_of(phrase)}
    words = words_of(name)
    words = [w for w in words if w not in _FIRM and (len(w) > 1 or not w.isascii())] or words
    words = [w for w in words if stem(w) not in asked] or words
    return [w for w in words if not any(c.isdigit() for c in w)] or words


def fewest(names: Iterable[str], beside: Iterable[str] = (), *, makers: bool = False) -> int:
    """How many groups the names fall into when all that may be one are joined, also by way
    of a third. Two makers whose names begin with the same word are joined as well."""
    beside, groups = tuple(beside), list[list[str]]()

    def one(name: str, other: str) -> bool:
        first = makers and _core(name, ())[0] == _core(other, ())[0]
        return first or same_name(name, other, beside)

    for name in sorted({n for n in names if words_of(n)}):
        joined = [g for g in groups if any(one(name, other) for other in g)]
        groups = [g for g in groups if g not in joined] + [[name, *(n for g in joined for n in g)]]
    return len(groups)
