"""ADR-161 (Proposed): when a product's name stands in a page, and when two names are one.

The first rule is that of ``scripts/web_product_check.py``, frozen before its searches, and
widened to names with digits and other scripts. Counting is always "at least", so wherever
two names may be one product they are counted as one.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Iterable
from typing import Final

from novelty_harness.research.web_pages import stem, words_of

_PART: Final = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|[^\W\d_]+")
# Chinese, Japanese and Korean text may touch a name, so its letters do not count here.
_LETTER: Final = "[^\\W_\u1100-\u11ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]"
# Words that name a kind of firm, not the firm.
_FIRM: Final = frozenset("the company co inc ltd limited llc plc gmbh ag sa corp group".split())
_MARKS: Final = re.compile("[\u2122\u00ae\u00a9*\\\\]")


def plain(text: str) -> str:
    """Without accents, trade marks, invisible or bold marks, codes for signs, wide gaps."""
    folded = unicodedata.normalize("NFKD", _MARKS.sub("", html.unescape(html.unescape(text))))
    kept = (c for c in folded if not unicodedata.combining(c) and unicodedata.category(c) != "Cf")
    return re.sub(r"\s+", " ", "".join(kept))


def name_stands_in(name: str, text: str) -> bool:
    """The name's letters in order, not inside a longer word, at most three signs between
    its parts. Capitals, accents and trade marks make no difference."""
    parts = _PART.findall(plain(name))
    if sum(map(len, parts)) < 2:
        return False
    either = "[^a-z0-9]{0,3}".join(re.escape(part.casefold()) for part in parts)
    return re.search(f"(?<!{_LETTER}){either}(?!{_LETTER})", plain(text).casefold()) is not None


def is_only(name: str, phrases: Iterable[str]) -> bool:
    """Whether the name is nothing but words of what was searched for: then it names a
    kind of product ("solar panel cleaning robot"), not a product."""
    asked = {stem(w) for phrase in phrases for w in words_of(phrase)}
    return all(stem(word) in asked for word in words_of(plain(name)))


def looks_like_a_name(name: str, text: str) -> bool:
    """False for a name that the page writes like any other words ("cordless pump", also
    where it begins a sentence). Names in lower case are lost to the count, not to the
    reader. Scripts without capitals always pass."""
    words = plain(name).split()
    if any(c.isdigit() or c.isupper() for word in words for c in word[1:]):
        return True
    if not any(c.isupper() or c.islower() for c in name):
        return True
    if any(word[:1].isupper() for word in words[1:]):
        return True
    inside = re.compile(rf"[^.!?:|\s]\s+{re.escape(plain(name))}(?!\w)")
    return words[:1] != [] and words[0][:1].isupper() and bool(inside.search(plain(text)))


def same_name(one: str, other: str, beside: Iterable[str] = ()) -> bool:
    """Whether two names may be one: all words of one stand in the other, or its letters
    do. Model numbers, words for a kind of firm, and the words searched for do not count."""
    first, second = (_core(name, beside) for name in (one, other))
    if set(first) <= set(second) or set(second) <= set(first):
        return True
    short, long = sorted(("".join(first), "".join(second)), key=len)
    return short in long


def _core(name: str, beside: Iterable[str]) -> list[str]:
    asked = {stem(w) for phrase in beside for w in words_of(phrase)}
    words = words_of(plain(name))
    words = [w for w in words if w not in _FIRM] or words
    words = [w for w in words if stem(w) not in asked] or words
    words = [w for w in words if not any(c.isdigit() for c in w)] or words
    return words


def fewest(names: Iterable[str], beside: Iterable[str] = ()) -> tuple[str, ...]:
    """One name for each group that may be one, so the number is the fewest they can be."""
    beside, kept = tuple(beside), list[str]()
    for name in sorted({n for n in names if words_of(n)}, key=lambda n: (len(_core(n, beside)), n)):
        if not any(same_name(name, other, beside) for other in kept):
            kept.append(name)
    return tuple(kept)
