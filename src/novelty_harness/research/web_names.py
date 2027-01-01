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

from novelty_harness.research.web_pages import words_of

_PART: Final = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|[^\W\d_]+")
_LETTER: Final = "[a-z0-9\u00df-\u024f]"  # Latin ones only: Chinese text may touch a name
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
    asked = {_stem(w) for phrase in phrases for w in words_of(phrase)}
    return all(_stem(word) in asked for word in words_of(plain(name)))


def _stem(word: str) -> str:
    for ending in ("ing", "ers", "er", "es", "ed", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


def key_of(name: str) -> str:
    """Letters only. Model numbers are left out, so two sizes of one product are one."""
    words = words_of(plain(name))
    return "".join([w for w in words if not any(c.isdigit() for c in w)] or words)


def distinct(keys: Iterable[str]) -> tuple[str, ...]:
    """The fewest the names can stand for: a key that begins with another one is the same
    product ("Fitbit" and "Fitbit Charge")."""
    kept: list[str] = []
    for key in sorted({k for k in keys if k}, key=lambda k: (len(k), k)):
        if not any(key.startswith(short) for short in kept):
            kept.append(key)
    return tuple(sorted(kept))
