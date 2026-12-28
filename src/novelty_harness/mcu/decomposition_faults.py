"""ADR-074: name the items a decomposition grounding or graph check rejected.

``validate_decomposition`` stays the only judge and raises one constant message per
rule. For a re-ask, ``decomposition_faults`` re-runs that rule item by item with the
validator's own predicates and names each item at fault by its schema path
(``candidates[2].mcu.mechanism``) and a fixed reason. It never copies model text: no
MCU, feature or combination ID, label, value or excerpt. An item is named only when
the validator's predicate rejects it.
"""

from novelty_harness.intake.excerpt_faults import EXCERPT_REASONS, excerpt_fault
from novelty_harness.mcu.decomposition import (
    _relationship_supported,  # pyright: ignore[reportPrivateUsage]
)
from novelty_harness.mcu.models import MCUDecomposition

MATERIAL_FIELDS = (
    "statement",
    "mechanism",
    "purpose",
    "object_or_target",
    "intended_effect",
    "context",
)
RULE = (
    " Fix only these items: a material field must be a character-for-character span of "
    "one of its candidate's source_support excerpts, and an excerpt must be one unbroken "
    "span of original_input. Keep every other candidate and combination unchanged unless "
    "a fix requires it."
)


# ADR-116: every rule ``validate_decomposition`` applies, in its own order, so one
# re-ask can name the items of every rule at once instead of only the first rule raised.
VALIDATOR_ORDER = (
    "candidate support absent from original",
    "unsupported material MCU field",
    "unsupported feature concept",
    "duplicate feature IDs",
    "dangling feature relationship",
    "duplicate relationship",
    "relationship predicate lacks input support",
    "unsupported combination",
    "duplicate MCU IDs",
    "duplicate or colliding combination IDs",
    "dangling combination member",
    "dangling combination relationship",
    "combination relationship predicate lacks input support",
)
COMBINATION_RELATION_RULE = (
    " A combination relationship's endpoints are its member candidates' feature concepts "
    "(a member's statement when it has none): one excerpt of the combination's "
    "source_support must contain a feature concept of each endpoint member and the "
    "relation words. When that excerpt names a part by a shorter name, add that name, "
    "exactly as the excerpt writes it, as a feature of the member (it must occur in the "
    "member's own source_support), or keep that step in the combination's statement and "
    "give it no relationship."
)


def _excerpts(path: str, support: tuple[str, ...], original: str) -> list[str]:
    found: list[str] = []
    for j, excerpt in enumerate(support):
        reason = excerpt_fault(excerpt, original)
        if reason is not None:
            found.append(f"{path}.source_support[{j}]: {EXCERPT_REASONS[reason]}")
    return found


def _has_both(support: tuple[str, ...], left: tuple[str, ...], right: tuple[str, ...]) -> bool:
    return any(
        any(s.casefold() in e.casefold() for s in left)
        and any(o.casefold() in e.casefold() for o in right)
        for e in support
    )


def _relation_reason(
    support: tuple[str, ...], left: tuple[str, ...], right: tuple[str, ...]
) -> str:
    if not _has_both(support, left, right):
        return "no source_support excerpt contains both of its endpoints"
    return (
        "its relation words do not appear, as written or with an -s, -ed or -ing ending, "
        "in an excerpt that contains both of its endpoints"
    )


def decomposition_faults(message: str, result: MCUDecomposition, original: str) -> tuple[str, ...]:
    """Fixed-text descriptions of the items ``message``'s rule rejects (may be empty)."""
    found: list[str] = []
    candidates = result.candidates
    for i, candidate in enumerate(candidates):
        path = f"candidates[{i}]"
        support = candidate.source_support
        mcu = candidate.mcu
        if message == "candidate support absent from original":
            found += _excerpts(path, support, original)
        elif message == "unsupported material MCU field":
            for field in MATERIAL_FIELDS:
                value = getattr(mcu, field)
                if value is not None and not any(value in e for e in support):
                    found.append(
                        f"{path}.mcu.{field}: not copied exactly inside any of the "
                        "candidate's source_support excerpts"
                    )
        elif message == "unsupported feature concept":
            for k, feature in enumerate(mcu.features):
                if not any(feature.concept.casefold() in e.casefold() for e in support):
                    found.append(
                        f"{path}.mcu.features[{k}].concept: does not occur in any of the "
                        "candidate's source_support excerpts"
                    )
        elif message == "relationship predicate lacks input support":
            concepts = {f.feature_id: (f.concept,) for f in mcu.features}
            for k, r in enumerate(mcu.relationships):
                if r.subject not in concepts or r.object not in concepts:
                    continue
                left, right = concepts[r.subject], concepts[r.object]
                if not _relationship_supported(r.relation, left, right, support):
                    found.append(
                        f"{path}.mcu.relationships[{k}]: {_relation_reason(support, left, right)}"
                    )
        elif message == "duplicate feature IDs":
            ids = [f.feature_id for f in mcu.features]
            found += [
                f"{path}.mcu.features[{k}].feature_id: repeats another feature's"
                for k, x in enumerate(ids)
                if ids.count(x) > 1
            ]
        elif message == "dangling feature relationship":
            ids = {f.feature_id for f in mcu.features}
            found += [
                f"{path}.mcu.relationships[{k}]: its subject or object is not a feature_id "
                "declared in the same MCU"
                for k, r in enumerate(mcu.relationships)
                if r.subject not in ids or r.object not in ids
            ]
        elif message == "duplicate relationship":
            rels = list(mcu.relationships)
            found += [
                f"{path}.mcu.relationships[{k}]: repeats another relationship"
                for k, r in enumerate(rels)
                if rels.count(r) > 1
            ]
    if message == "duplicate MCU IDs":
        ids = [c.mcu.mcu_id for c in candidates]
        found += [
            f"candidates[{i}].mcu.mcu_id: repeats another candidate's"
            for i, x in enumerate(ids)
            if ids.count(x) > 1
        ]
    mcu_ids = {c.mcu.mcu_id for c in candidates}
    by_id = {c.mcu.mcu_id: c.mcu for c in candidates}
    for i, item in enumerate(result.combinations):
        path = f"combinations[{i}]"
        combination = item.combination
        support = item.source_support
        if message == "unsupported combination":
            found += _excerpts(path, support, original)
            if not any(combination.statement in e for e in support):
                found.append(
                    f"{path}.combination.statement: not copied exactly inside any of its "
                    "source_support excerpts"
                )
        elif message == "duplicate or colliding combination IDs":
            ids = [c.combination.combination_id for c in result.combinations]
            if ids.count(combination.combination_id) > 1 or combination.combination_id in mcu_ids:
                found.append(
                    f"{path}.combination.combination_id: repeats another combination's or an "
                    "MCU's ID"
                )
        elif message == "dangling combination member":
            found += [
                f"{path}.combination.member_ids[{k}]: not a declared candidate mcu_id"
                for k, m in enumerate(combination.member_ids)
                if m not in mcu_ids
            ]
        elif message == "dangling combination relationship":
            members = set(combination.member_ids)
            found += [
                f"{path}.combination.relationships[{k}]: its subject or object is not one of "
                "its member_ids"
                for k, r in enumerate(combination.relationships)
                if r.subject not in members or r.object not in members
            ]
        elif message == "combination relationship predicate lacks input support":
            for k, r in enumerate(combination.relationships):
                if r.subject not in by_id or r.object not in by_id:
                    continue
                subject, obj = by_id[r.subject], by_id[r.object]
                left = tuple(f.concept for f in subject.features) or (subject.statement,)
                right = tuple(f.concept for f in obj.features) or (obj.statement,)
                if not _relationship_supported(r.relation, left, right, support):
                    found.append(
                        f"{path}.combination.relationships[{k}]: "
                        + _relation_reason(support, left, right)
                    )
    return tuple(found)


def all_decomposition_faults(
    result: MCUDecomposition, original: str
) -> tuple[tuple[str, ...], str]:
    """ADR-116: the items of every rule at fault, in the validator's rule order, and the
    fixed rule text for them (the combination-endpoint sentence only when a combination
    relationship is named for its endpoints or relation words). Each item text is named
    once; one relationship can be named under two rules."""
    found: list[str] = []
    for message in VALIDATOR_ORDER:
        for item in decomposition_faults(message, result, original):
            if item not in found:
                found.append(item)
    combination = any(
        ".combination.relationships[" in item and "endpoints" in item for item in found
    )
    return tuple(found), RULE + (COMBINATION_RELATION_RULE if combination else "")
