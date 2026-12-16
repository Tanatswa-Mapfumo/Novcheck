"""ADR-073/074: the fixed reason an excerpt is not a literal span of the input.

Used by named re-asks to tell the model why a quote failed without copying it: the
reason is one enum key with a fixed phrase, never the excerpt itself.
"""

import re

# ADR-073: the fixed reasons a structural test's support can fail, in check order.
# The re-ask names each failing test by its schema enum name with one of these
# phrases; no excerpt or other model text ever enters the instruction.
EXCERPT_REASONS: dict[str, str] = {
    "NO_EXCERPT": "it has no excerpt",
    "ELLIPSIS": "an excerpt uses an ellipsis",
    "JOINED": "an excerpt joins separate parts of the input or skips text between them",
    "CASE": "an excerpt changes letter case",
    "SPACING": "an excerpt changes spacing or line breaks",
    "NOT_COPIED": "an excerpt is not copied exactly from the input",
}
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def excerpt_fault(excerpt: str, original: str) -> str | None:
    """The fixed reason an excerpt fails the support check, or ``None`` if it passes
    (critic.py:83-87: every excerpt must be a substring of the original input).

    Spacing and case are tested first, so a span that is unbroken apart from its
    whitespace or letter case is never called joined or elided."""
    if excerpt in original:
        return None
    spaced = " ".join(excerpt.split())
    whole = " ".join(original.split())
    if spaced in whole or "".join(excerpt.split()) in "".join(original.split()):
        return "SPACING"
    if spaced.casefold() in whole.casefold():
        return "CASE"
    if any(mark in excerpt and mark not in original for mark in ("...", "\u2026")):
        return "ELLIPSIS"
    parts = [part for part in SENTENCE_END.split(spaced) if part]
    if len(parts) > 1 and all(part in whole for part in parts):
        return "JOINED"
    return "NOT_COPIED"
