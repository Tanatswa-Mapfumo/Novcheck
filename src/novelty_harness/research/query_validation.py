import re
from collections.abc import Sequence

from novelty_harness.domain.mcu import MCU
from novelty_harness.mcu.decomposition import validate_graph
from novelty_harness.research.models import ResearchPlan, SearchIntent
from novelty_harness.research.query_taxonomy import QueryFamily


def normalized_query_text(text: str) -> str:
    return " ".join(text.casefold().split())


def distinct_query_texts(queries: Sequence[SearchIntent]) -> set[str]:
    return {normalized_query_text(q.text) for q in queries}


def validate_mcu_context(plan: ResearchPlan, mcus: Sequence[MCU]) -> dict[str, MCU]:
    by_id = {str(m.mcu_id): m for m in mcus}
    if len(by_id) != len(mcus) or set(by_id) != set(plan.mcu_ids):
        raise ValueError("MCU validation context must match the plan exactly")
    validate_graph(tuple(mcus), ())
    return by_id


def _contains_phrase(text: str, phrase: str) -> bool:
    return (
        re.search(r"(?<!\w)" + re.escape(normalized_query_text(phrase)) + r"(?!\w)", text)
        is not None
    )


def terms_add_perspective(
    query: SearchIntent, canonical_queries: Sequence[SearchIntent], *, mcu: MCU | None = None
) -> bool:
    # This lexical guard rejects relabelled nouns; semantic faithfulness remains the critic's job.
    terms = (
        query.relationship_terms
        if query.query_family == QueryFamily.RELATIONSHIP
        else query.historical_terms
    )
    text = normalized_query_text(query.text)
    if not terms or not all(normalized_query_text(t) in text for t in terms):
        return False
    concepts = {word for c in query.concepts for word in normalized_query_text(c).split()}
    if query.query_family == QueryFamily.HISTORICAL_TERMINOLOGY:
        canonical = [
            q
            for q in canonical_queries
            if q.query_family == QueryFamily.DIRECT_CANONICAL
            and (q.mcu_id, q.evidence_family) == (query.mcu_id, query.evidence_family)
        ]
        baseline = (
            {word for q in canonical for word in re.findall(r"\w+", normalized_query_text(q.text))}
            if canonical
            else {
                word
                for c in query.concepts
                for word in re.findall(r"\w+", normalized_query_text(c))
            }
        )
        return any(set(re.findall(r"\w+", normalized_query_text(t))) - baseline for t in terms)
    legacy = any(set(normalized_query_text(t).split()) - concepts for t in terms)
    if mcu is None:
        return legacy
    features = {f.feature_id: f.concept for f in mcu.features}
    if (
        mcu.mcu_id != query.mcu_id
        or len(features) != len(mcu.features)
        or any(r.subject not in features or r.object not in features for r in mcu.relationships)
    ):
        return False
    if not mcu.relationships:
        return legacy
    # Native feature anchors are independent of the query's expanded metadata.
    # Passing this lexical check does not establish relation meaning/direction.
    anchors = {word for value in features.values() for word in normalized_query_text(value).split()}
    return (
        all(_contains_phrase(text, term) for term in terms)
        and any(set(normalized_query_text(term).split()) - anchors for term in terms)
        and any(
            _contains_phrase(text, features[r.subject])
            and _contains_phrase(text, features[r.object])
            for r in mcu.relationships
        )
    )
