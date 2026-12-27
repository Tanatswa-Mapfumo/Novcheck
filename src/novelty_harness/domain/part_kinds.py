"""ADR-071 (Proposed): unknowns that say the kind of a named part is not stated.

The unknown is ordinary CIR text in one fixed sentence form, so no schema changes.
It is recognised only in a CIR produced under the normalization prompt that asks for
it; under any other prompt the same sentence is a plain unknown, as before.
"""

import re

from novelty_harness.domain.idea import CanonicalIdeaRepresentation

PART_KIND_NORMALIZATION_VERSION = "normalization-v2"
PART_KIND_SUFFICIENCY_VERSION = "sufficiency-v2"
PART_KIND_LIMITATION = "unstated_part_kind"
MAX_PART_WORDS = 4

_SENTENCE = re.compile(r"The kind of (?P<part>[^\s.](?:[^.\n]*[^\s.])?) is not stated\.")


def part_kind_name(unknown: str) -> str | None:
    """The user's word for the part, when ``unknown`` has the sentence form.

    Runs of whitespace and a lower-case leading "the" are tolerated; nothing else is.
    """
    flat = " ".join(unknown.split())
    if flat.startswith("the kind of "):
        flat = "T" + flat[1:]
    match = _SENTENCE.fullmatch(flat)
    if match is None:
        return None
    part = match.group("part")
    if len(part.split()) > MAX_PART_WORDS:
        return None
    return part


def part_named_in(part: str, text: str) -> bool:
    """Whole-word, case-insensitive occurrence of the part's words in ``text``."""
    pattern = r"(?<!\w)" + r"\s+".join(re.escape(w) for w in part.split()) + r"(?!\w)"
    return re.search(pattern, text, re.IGNORECASE) is not None


def part_kind_rule_applies(cir: CanonicalIdeaRepresentation) -> bool:
    """True only for a CIR whose recorded normalization prompt carries the rule."""
    return (
        cir.provenance.component == "FaithfulIdeaNormalizer"
        and f"prompt {PART_KIND_NORMALIZATION_VERSION};" in cir.provenance.detail
    )


def grounded_part_kind(unknown: str, original: str) -> bool:
    """A recognised sentence whose part is named, as whole words, in the user's input."""
    part = part_kind_name(unknown)
    return part is not None and part_named_in(part, original)


def part_kind_unknowns(cir: CanonicalIdeaRepresentation) -> tuple[str, ...]:
    """The CIR's grounded part-kind unknowns, verbatim; empty unless the rule applies.

    The v2 normalizer already drops ungrounded sentences (a plural, a paraphrase, a
    chosen kind); this check keeps any that reach a CIR from part-kind handling.
    """
    if not part_kind_rule_applies(cir):
        return ()
    return tuple(u for u in cir.unknowns if grounded_part_kind(u, cir.original_input))
