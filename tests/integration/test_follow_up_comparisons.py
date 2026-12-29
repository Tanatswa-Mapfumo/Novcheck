"""ADR-150 and ADR-154, through real Phase 5 and Phase 6 source selection: which works each
part compares before and after a follow-up round."""

import random
from types import SimpleNamespace

import pytest

from novelty_harness.application.evidence_phase5 import Phase5EvidenceComponents
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.evidence.phase6_pipeline import UNIT_RRF_V1, select_candidate_sources
from novelty_harness.research.follow_up import _fuse, merge_round
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from novelty_harness.web.assessment import MetadataOnlyResolver
from tests.fixtures.phase4 import assessment
from tests.unit.research.test_follow_up_merge import batch, number

A, B = "mcu_a", "mcu_b"


async def compared(tmp_path, batches, units, *, copy_with_text=True) -> dict[str, set[int]]:
    """Per part the works Phase 6 would compare that a search found for that part."""
    clusters = [c for u in units for c in _fuse(batches, (u, EvidenceFamily.SCHOLARLY))[1]]
    evidence = await Phase5EvidenceComponents(copy_with_text=copy_with_text).execute(
        assessment=assessment(),
        research=SimpleNamespace(candidate_clusters=tuple(clusters)),  # type: ignore[arg-type]
        resolver=MetadataOnlyResolver(),
        writer=RunArtifactWriter(tmp_path),
        trace_sink=InMemoryTraceSink(),
    )
    passages = {p.source_id: (p,) for p in evidence.passages}
    return {
        unit: {
            number(SimpleNamespace(source=path))
            for source in select_candidate_sources(
                target_id=unit,
                member_ids=(unit,),
                sources=evidence.sources,
                passages_by_source=passages,
                max_sources=3,
                rule=UNIT_RRF_V1,
            ).selected
            for path in source.discovery_paths
            if path.mcu_id == unit
        }
        for unit in units
    }


@pytest.mark.parametrize("capacity", [1, 12])
async def test_a_work_found_again_with_text_is_compared(tmp_path, capacity) -> None:
    merged, _ = merge_round(
        [batch("crossref", A, "qry_1", [-1])],
        [batch("openalex", A, "qry_2", [1])],
        capacity=capacity,
    )
    assert await compared(tmp_path, merged, [A]) == {A: {1}}


async def test_a_record_that_leads_a_part_to_another_parts_text_stays(tmp_path) -> None:
    first = [batch("openalex", A, "qry_1", [1, 2, 3]), batch("crossref", B, "qry_2", [-1])]
    assert (await compared(tmp_path / "before", first, [A, B]))[B] == {1}
    merged, _ = merge_round(first, [batch("openalex", A, "qry_f", [21])], capacity=4)
    assert (await compared(tmp_path / "after", merged, [A, B]))[B] == {1}


async def test_a_record_stays_when_its_text_arrives_for_another_part(tmp_path) -> None:
    first = [batch("crossref", B, "qry_1", [-1, -2]), batch("openalex", A, "qry_2", [3])]
    merged, _ = merge_round(first, [batch("openalex", A, "qry_f", [1])], capacity=3)
    assert (await compared(tmp_path, merged, [A, B])) == {A: {1, 3}, B: {1}}


@pytest.mark.parametrize("block", range(3))
async def test_no_compared_work_is_ever_set_aside(tmp_path, block) -> None:
    for seed in range(block * 8, block * 8 + 8):
        rng = random.Random(seed)
        units = [f"mcu_{i}" for i in range(rng.randint(2, 4))]
        span = rng.choice([10, 30])

        def some(provider, rng=rng, span=span):
            picked = rng.sample(range(1, span), rng.randint(1, 5))
            return [-n if provider == "crossref" else n for n in picked]

        first = [
            batch(p, u, f"qry_{u}_{i}_{p}", some(p))
            for u in units
            for i in range(rng.randint(1, 2))
            for p in ("openalex", "crossref")
        ]
        second = [
            batch("openalex", rng.choice(units), f"qry_f{i}", [100 + 10 * i + n for n in range(5)])
            for i in range(6)
        ]
        merged, counts = merge_round(first, second, capacity=sum(len(b.candidates) for b in first))
        before = await compared(tmp_path / f"{seed}", first, units)
        left = {
            unit: {number(c) for b in merged for c in b.candidates if c.mcu_id == unit}
            for unit in units
        }
        for unit in units:
            assert before[unit] <= left[unit], (seed, unit, counts["set_aside_sources"])


def without_doi(found, *, url: str | None = None, paper: dict | None = None):
    """The same batch as a provider that gives no DOI would send it."""
    rows = tuple(
        c.model_copy(
            update={
                "source": c.source.model_copy(update={"canonical_url": url}),
                "raw_metadata": {k: v for k, v in c.raw_metadata.items() if k != "doi"}
                | (paper or {}),
            }
        )
        for c in found.candidates
    )
    return found.model_copy(update={"candidates": rows})


@pytest.mark.parametrize("joined_by", ["address", "bibliography"])
async def test_text_that_arrives_by_a_join_without_a_doi_counts(tmp_path, joined_by) -> None:
    # Part A holds the text only through a copy with no DOI; part B holds the bare record.
    paper = {"authors": ["A. Author"], "publication_date": "2020-01-01"}
    bare = batch("crossref", A, "qry_1", [-1])
    if joined_by == "address":
        text = without_doi(batch("openalex", A, "qry_2", [1]), url="https://doi.org/10.5555/x1")
    else:
        text = without_doi(batch("openalex", A, "qry_2", [1]), paper=paper)
        row = bare.candidates[0]
        row = row.model_copy(update={"raw_metadata": row.raw_metadata | paper})
        bare = bare.model_copy(update={"candidates": (row,)})
    # Record 9 has no text anywhere, but is placed above record 1 in part B.
    first = [bare, text, batch("crossref", B, "qry_3", [-9, -1])]
    before = await compared(tmp_path / "before", first, [A, B])
    assert before == {A: {1}, B: {1}}
    merged, counts = merge_round(first, [batch("openalex", A, "qry_f", [21])], capacity=4)
    assert counts["set_aside_sources"] == ("10.5555/x9",)
    assert (await compared(tmp_path / "after", merged, [A, B]))[B] == {1}
