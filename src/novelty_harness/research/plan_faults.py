"""ADR-074: name the items a per-MCU research-plan check rejected.

The plan check (``planning.check_unit``) stays the only judge and raises one constant
message per rule. When it rejects a unit, ``unit_detail`` re-runs that one rule item by
item, with the validator's own predicates, and names each item at fault by its list
position (``intents[3]``, ``omissions[1]``), schema enum values (evidence and query
families) and a fixed reason phrase. It never copies model text: no query_id, query
text, term, rationale or combination ID. An item is named only if the same predicate
the validator uses rejects it, so a valid item is never blamed.
"""

from collections.abc import Sequence

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.domain.mcu import MCU
from novelty_harness.research.models import (
    EvidenceFamilyAssessment,
    FamilyApplicability,
    QueryOmission,
    SearchIntent,
)
from novelty_harness.research.provider_queries import ProviderQueryContract
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.query_validation import (
    _contains_phrase,  # pyright: ignore[reportPrivateUsage]
    distinct_query_texts,
    normalized_query_text,
    terms_add_perspective,
)

MAX_ITEMS = 12
RULE = (
    " Fix only these items; keep every other intent and omission unchanged unless a fix "
    "requires it."
)


def _families(values: set[QueryFamily]) -> str:
    return ", ".join(sorted(v.value for v in values))


def _relationship_reason(q: SearchIntent, mcu: MCU | None) -> str:
    terms = q.relationship_terms
    text = normalized_query_text(q.text)
    if not terms:
        return "relationship_terms is empty"
    if not all(normalized_query_text(t) in text for t in terms):
        return "a relationship term does not appear in the query text"
    concepts = {word for c in q.concepts for word in normalized_query_text(c).split()}
    legacy_new = any(set(normalized_query_text(t).split()) - concepts for t in terms)
    if mcu is None or not mcu.relationships:
        if not legacy_new:
            return "no relationship term adds a word that is not in the query's own concepts"
        return "it breaks the relationship rule"
    features = {f.feature_id: f.concept for f in mcu.features}
    if not all(_contains_phrase(text, t) for t in terms):
        return "a relationship term is not a complete phrase of the query text"
    anchors = {w for value in features.values() for w in normalized_query_text(value).split()}
    if not any(set(normalized_query_text(t).split()) - anchors for t in terms):
        return "no relationship term adds a word that is not in the MCU's feature concepts"
    if not any(
        r.subject in features
        and r.object in features
        and _contains_phrase(text, features[r.subject])
        and _contains_phrase(text, features[r.object])
        for r in mcu.relationships
    ):
        return (
            "the query text does not contain, as complete phrases, the subject and object "
            "feature concepts of any relationship the MCU declares"
        )
    return "it breaks the relationship rule"


def _historical_reason(q: SearchIntent) -> str:
    text = normalized_query_text(q.text)
    if not q.historical_terms:
        return "historical_terms is empty"
    if not all(normalized_query_text(t) in text for t in q.historical_terms):
        return "a historical term does not appear in the query text"
    return (
        "no historical term adds a word absent from the branch's DIRECT_CANONICAL query texts "
        "(or the query's own concepts when the branch has none)"
    )


def _label(q: SearchIntent | QueryOmission, kind: str, i: int) -> str:
    return f"{kind}[{i}] ({q.evidence_family.value} {q.query_family.value})"


def unit_faults(
    message: str,
    intents: Sequence[SearchIntent],
    omissions: Sequence[QueryOmission],
    *,
    idea: CanonicalIdeaRepresentation,
    index: int,
    mcu_id: str,
    mcu: MCU | None,
    combination_ids: Sequence[str],
    applicability: Sequence[EvidenceFamilyAssessment],
    keep_prefixed: bool,
    searchable_families: Sequence[EvidenceFamily] | None = None,
    query_contract: ProviderQueryContract | None = None,
) -> tuple[str, ...]:
    """Fixed-text descriptions of the items ``message``'s rule rejects (may be empty)."""
    from novelty_harness.research.planning import rekey_query

    found: list[str] = []
    rows = {(a.mcu_id, a.evidence_family): a for a in applicability}
    searchable = None if searchable_families is None else set(searchable_families)

    def open_row(mcu: str, family: EvidenceFamily) -> bool:
        row = rows.get((mcu, family))
        return row is not None and row.applicability != FamilyApplicability.NOT_APPLICABLE

    if message == "an MCU batch may plan only for its supplied MCU":
        found += [f"intents[{i}]" for i, q in enumerate(intents) if q.mcu_id != mcu_id]
        found += [f"omissions[{i}]" for i, o in enumerate(omissions) if o.mcu_id != mcu_id]
        return tuple(f"{item}: its mcu_id is not the planning_scope mcu_id" for item in found)
    if message in (
        "an MCU batch may reference only its supplied combinations",
        "unknown combination reference",
    ):
        return tuple(
            f"{_label(q, 'intents', i)}: its combination_id is not a supplied combination"
            for i, q in enumerate(intents)
            if q.combination_id is not None and q.combination_id not in combination_ids
        )
    if message == "duplicate query IDs":
        keys = [rekey_query(q, index, keep_prefixed=keep_prefixed).query_id for q in intents]
        return tuple(
            f"{_label(q, 'intents', i)}: its query_id repeats another intent's after prefixing"
            for i, q in enumerate(intents)
            if keys.count(keys[i]) > 1
        )
    if message == "duplicate normalized intent":
        ids = [
            (q.mcu_id, q.evidence_family, q.query_family, normalized_query_text(q.text))
            for q in intents
        ]
        return tuple(
            f"{_label(q, 'intents', i)}: the same text as another intent of its families"
            for i, q in enumerate(intents)
            if ids.count(ids[i]) > 1
        )
    if message == "intent targets unknown or excluded branch":
        return tuple(
            f"{_label(q, 'intents', i)}: no supplied applicability row that is not NOT_APPLICABLE"
            for i, q in enumerate(intents)
            if not open_row(q.mcu_id, q.evidence_family)
        )
    if message == "unknown omission branch":
        return tuple(
            f"{_label(o, 'omissions', i)}: no supplied applicability row"
            for i, o in enumerate(omissions)
            if (o.mcu_id, o.evidence_family) not in rows
        )
    if message == "intents and omissions may not target an unsearchable branch":
        if searchable is None:
            return ()
        found += [
            f"{_label(q, 'intents', i)}: its evidence family has no search provider"
            for i, q in enumerate(intents)
            if open_row(q.mcu_id, q.evidence_family) and q.evidence_family not in searchable
        ]
        found += [
            f"{_label(o, 'omissions', i)}: its evidence family has no search provider"
            for i, o in enumerate(omissions)
            if open_row(o.mcu_id, o.evidence_family) and o.evidence_family not in searchable
        ]
        return tuple(found)
    if message == "query text or filters break the provider query contract":
        if query_contract is None:
            return ()
        reasons = {
            "filters": "its filters object is not empty",
            "boolean_or_proximity": "its text has a Boolean or proximity operator",
        }
        return tuple(
            f"{_label(q, 'intents', i)}: "
            + reasons.get(str(query_contract.violation(q)), "it breaks the contract")
            for i, q in enumerate(intents)
            if query_contract.violation(q) is not None
        )
    if message in (
        "every plausible branch needs diverse queries and explicit omissions",
        "duplicate query-family omission",
    ):
        for row in applicability:
            if row.applicability == FamilyApplicability.NOT_APPLICABLE:
                continue
            if searchable is not None and row.evidence_family not in searchable:
                continue
            family = row.evidence_family
            queries = [q for q in intents if (q.mcu_id, q.evidence_family) == (row.mcu_id, family)]
            dropped = [
                o for o in omissions if (o.mcu_id, o.evidence_family) == (row.mcu_id, family)
            ]
            queried = {q.query_family for q in queries}
            omitted = {o.query_family for o in dropped}
            name = f"branch {family.value}"
            if message == "duplicate query-family omission":
                twice = {f for f in omitted if [o.query_family for o in dropped].count(f) > 1}
                if twice:
                    found.append(f"{name}: more than one omission for {_families(twice)}")
                continue
            if len(queried) < 2:
                found.append(f"{name}: intents in fewer than two query families")
            if len(distinct_query_texts(queries)) < 2:
                found.append(f"{name}: fewer than two distinct query texts")
            if queried & omitted:
                found.append(f"{name}: both queried and omitted: {_families(queried & omitted)}")
            missing = set(QueryFamily) - queried - omitted
            if missing:
                found.append(f"{name}: neither queried nor omitted: {_families(missing)}")
        return tuple(found)
    rekeyed = [rekey_query(q, index, keep_prefixed=keep_prefixed) for q in intents]
    for i, q in enumerate(rekeyed):
        canonical = [
            c
            for c in rekeyed
            if c.query_family == QueryFamily.DIRECT_CANONICAL
            and (c.mcu_id, c.evidence_family) == (q.mcu_id, q.evidence_family)
        ]
        label = _label(q, "intents", i)
        if (
            message == "relationship search must include the relation, not only nouns"
            and q.query_family == QueryFamily.RELATIONSHIP
            and not terms_add_perspective(q, canonical, mcu=mcu)
        ):
            found.append(f"{label}: {_relationship_reason(q, mcu)}")
        if (
            message == "historical queries require changed terminology"
            and q.query_family == QueryFamily.HISTORICAL_TERMINOLOGY
            and not terms_add_perspective(q, canonical)
        ):
            found.append(f"{label}: {_historical_reason(q)}")
        if (
            message == "combination queries require a separate combination reference"
            and q.query_family == QueryFamily.COMBINATION
            and q.combination_id is None
        ):
            found.append(f"{label}: combination_id is missing")
        if (
            message == "filters need explicit CIR constraints; cutoff belongs to compilation"
            and q.filters
            and not all(str(v) in idea.constraints for v in q.filters.values())
        ):
            found.append(f"{label}: a filter value is not one of the idea's constraints")
    return tuple(found)


def describe(items: Sequence[str], prefix: str = "") -> str:
    """The fixed sentence listing ``items`` (at most ``MAX_ITEMS``), or ''."""
    if not items:
        return ""
    shown = [prefix + item for item in items[:MAX_ITEMS]]
    more = len(items) - len(shown)
    tail = f"; and {more} more" if more else ""
    return " Items at fault: " + "; ".join(shown) + tail + "." + RULE
