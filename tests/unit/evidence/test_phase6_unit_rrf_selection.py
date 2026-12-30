"""ADR-067: unit-rrf-v1 picks each target's best-ranked sources; the default is unchanged."""

from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from novelty_harness.application import evidence_phase6
from novelty_harness.application.evidence_phase6 import Phase6EvidenceComponents
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.evidence.graph.assessment_ledger import (
    Phase6AssessmentSnapshotRecord,
    Phase6CoverageLedger,
    phase6_assessment_snapshot_id,
)
from novelty_harness.evidence.phase6_pipeline import (
    DISCOVERY_HASH_V1,
    UNIT_RRF_V1,
    EvidenceVerificationPipeline,
    select_candidate_sources,
    target_rrf,
)
from novelty_harness.ports.models import SourceRef
from novelty_harness.research.fusion.rrf import RRF_K, reciprocal_rank_fusion
from novelty_harness.research.retrieval.models import RetrievalCandidate, RetrievalStrategy
from tests.fixtures.phase5 import make_discovery_path, make_passage, make_source

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def _path(mcu="mcu_A", rank=1, **overrides):
    return make_discovery_path(mcu_id=mcu, local_rank=rank, **overrides)


def _select(sources, *, target="mcu_A", members=("mcu_A",), limit=1, rule=UNIT_RRF_V1):
    return select_candidate_sources(
        target_id=target,
        member_ids=members,
        sources=sources,
        passages_by_source={s.source_id: (make_passage(s.source_id),) for s in sources},
        max_sources=limit,
        rule=rule,
    )


def _ids(selection):
    return [s.source_id for s in selection.selected], list(selection.unassessed_sources)


def test_default_rule_keeps_the_source_id_order_whatever_the_rank():
    sources = (
        make_source("src_a", discovery_paths=(_path(rank=9),)),
        make_source("src_b", discovery_paths=(_path(rank=1),)),
    )
    assert _ids(_select(sources, rule=DISCOVERY_HASH_V1)) == (["src_a"], ["src_b"])
    # The default argument is the legacy rule.
    assert _ids(
        select_candidate_sources(
            target_id="mcu_A",
            member_ids=("mcu_A",),
            sources=sources,
            passages_by_source={s.source_id: (make_passage(s.source_id),) for s in sources},
            max_sources=1,
        )
    ) == (["src_a"], ["src_b"])


def test_unit_rrf_picks_the_best_ranked_source():
    sources = (
        make_source("src_a", discovery_paths=(_path(rank=9),)),
        make_source("src_b", discovery_paths=(_path(rank=1),)),
    )
    assert _ids(_select(sources)) == (["src_b"], ["src_a"])


def test_exact_ties_fall_back_to_source_id():
    sources = tuple(
        make_source(name, discovery_paths=(_path(rank=2),)) for name in ("src_c", "src_a", "src_b")
    )
    assert _ids(_select(sources, limit=2)) == (["src_a", "src_b"], ["src_c"])


def test_the_fused_score_comes_before_the_best_single_rank():
    # Two rank-3 streams (2/63) beat one rank-1 stream (1/61): score first, rank second.
    tied = make_source(
        "src_a",
        discovery_paths=(_path(rank=3, query_id="qry_1"), _path(rank=3, query_id="qry_2")),
    )
    best = make_source("src_b", discovery_paths=(_path(rank=1, query_id="qry_1"),))
    score_tied, best_tied = target_rrf(tied, frozenset({"mcu_A"}))
    score_best, best_best = target_rrf(best, frozenset({"mcu_A"}))
    assert score_tied > score_best and best_best < best_tied
    assert _ids(_select((best, tied))) == (["src_a"], ["src_b"])


def test_a_source_found_by_several_streams_outranks_a_single_top_hit():
    merged = make_source(
        "src_z",
        discovery_paths=(
            _path(rank=2, strategy=RetrievalStrategy.LEXICAL, query_id="qry_1"),
            _path(rank=2, strategy=RetrievalStrategy.SEMANTIC, query_id="qry_2"),
        ),
    )
    single = make_source("src_a", discovery_paths=(_path(rank=1),))
    assert _ids(_select((single, merged))) == (["src_z"], ["src_a"])


def test_one_stream_counts_once_at_its_best_rank():
    repeated = make_source(
        "src_r",
        discovery_paths=(_path(rank=4), _path(rank=2, provider_source_id="W-other")),
    )
    score, best = target_rrf(repeated, frozenset({"mcu_A"}))
    assert score == pytest.approx(1 / (RRF_K + 2))
    assert best == 2


def test_sources_not_found_for_the_target_come_after_routed_ones():
    elsewhere = make_source("src_a", discovery_paths=(_path(mcu="mcu_B", rank=1),))
    routed = make_source("src_z", discovery_paths=(_path(rank=40),))
    assert _ids(_select((elsewhere, routed))) == (["src_z"], ["src_a"])


def test_unranked_paths_contribute_nothing_but_keep_the_source_routed():
    unranked = make_source("src_a", discovery_paths=(_path(rank=None),))
    ranked = make_source("src_z", discovery_paths=(_path(rank=50),))
    elsewhere = make_source("src_0", discovery_paths=(_path(mcu="mcu_B", rank=1),))
    assert target_rrf(unranked, frozenset({"mcu_A"}))[0] == 0
    assert _ids(_select((elsewhere, unranked, ranked), limit=3))[0] == [
        "src_z",
        "src_a",
        "src_0",
    ]


def test_a_combination_sums_the_streams_of_its_members():
    both = make_source(
        "src_z", discovery_paths=(_path(mcu="mcu_A", rank=3), _path(mcu="mcu_B", rank=3))
    )
    one = make_source("src_a", discovery_paths=(_path(mcu="mcu_A", rank=1),))
    selection = _select((one, both), target="cmb_AB", members=("mcu_A", "mcu_B"))
    assert _ids(selection) == (["src_z"], ["src_a"])
    score, _ = target_rrf(both, frozenset({"cmb_AB", "mcu_A", "mcu_B"}))
    assert score == pytest.approx(2 / (RRF_K + 3))


def test_score_equals_phase4_fusion_for_one_unit():
    lists = {}
    paths = []
    for name, strategy, query, rank in (
        ("lex", RetrievalStrategy.LEXICAL, "qry_1", 3),
        ("sem", RetrievalStrategy.SEMANTIC, "qry_2", 7),
    ):
        lists[name] = [
            RetrievalCandidate(
                candidate_key="doi:10.1/x",
                source=SourceRef(provider_name="openalex", provider_source_id="W1"),
                mcu_id="mcu_A",
                evidence_family=EvidenceFamily.SCHOLARLY,
                provider_name="openalex",
                strategy=strategy,
                query_id=query,
                local_rank=rank,
                discovered_at=NOW,
            )
        ]
        paths.append(_path(rank=rank, strategy=strategy, query_id=query))
    (fused,) = reciprocal_rank_fusion(lists)
    score, best = target_rrf(
        make_source("src_x", discovery_paths=tuple(paths)), frozenset({"mcu_A"})
    )
    assert score == pytest.approx(fused.rrf_score)
    assert best == fused.best_local_rank


def test_an_unknown_rule_is_refused():
    with pytest.raises(ValueError, match="source-selection rule"):
        _select((make_source("src_a"),), rule="newest-first")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="source-selection rule"):
        EvidenceVerificationPipeline(None, source_selection_rule="x")  # type: ignore[arg-type]


def _snapshot(**overrides):
    values = {
        "snapshot_id": "p6snap_pending",
        "assessment_id": "asm_rule",
        "as_of": date(2026, 12, 15),
        "method_version": "phase6-v1",
        "max_sources_per_mcu": 1,
        "max_versions_per_source": 3,
        "max_expansions": 2,
        "window_chars": 600,
        "target_record_ids": (),
        "candidate_record_ids": (),
        "derived_record_ids": (),
        "lineage_cluster_ids": (),
        "commit_ids": (),
        "coverage": Phase6CoverageLedger(),
        "audit_refs": (),
        "completed_at": NOW,
    }
    values.update(overrides)
    return Phase6AssessmentSnapshotRecord.model_validate(values)


def test_a_v1_snapshot_keeps_its_bytes_and_identity():
    snapshot = _snapshot()
    dumped = snapshot.model_dump(mode="json")
    assert dumped["contract_kind"] == "phase6-assessment-snapshot-v1"
    assert "source_selection_rule" not in dumped
    assert Phase6AssessmentSnapshotRecord.model_validate(dumped) == snapshot
    # Pinned on 9c4e151, before ADR-067: identity and JSON bytes are unchanged.
    assert phase6_assessment_snapshot_id(snapshot, targets=(), candidates=(), derived=()) == (
        "p6snap_f7308b4af9e128fddd67cb5d49293f8941afe13fe61193fd58f6e8529cdf80be"
    )
    assert "source_selection_rule" not in snapshot.model_dump_json()
    assert snapshot.model_dump_json().startswith(
        '{"schema_version":"0.1","contract_kind":"phase6-assessment-snapshot-v1",'
        '"snapshot_id":"p6snap_pending","assessment_id":"asm_rule","as_of":"2026-12-15",'
        '"method_version":"phase6-v1","max_sources_per_mcu":1,'
    )


def test_the_same_ranks_score_the_same_in_any_stream_order():
    ranks = (1, 2, 3, 7)
    a = make_source(
        "src_a",
        discovery_paths=tuple(_path(rank=r, query_id=f"qry_{i}") for i, r in enumerate(ranks)),
    )
    b = make_source(
        "src_b",
        discovery_paths=tuple(
            _path(rank=r, query_id=f"qry_{i}") for i, r in enumerate(reversed(ranks))
        ),
    )
    wanted = frozenset({"mcu_A"})
    assert target_rrf(a, wanted) == target_rrf(b, wanted)
    # An exact tie falls through to best rank (equal) and then source_id.
    assert _ids(_select((b, a))) == (["src_a"], ["src_b"])


def test_a_v2_snapshot_names_its_rule_and_changes_identity():
    v1 = _snapshot()
    v2 = _snapshot(
        contract_kind="phase6-assessment-snapshot-v2", source_selection_rule="unit-rrf-v1"
    )
    assert v2.model_dump(mode="json")["source_selection_rule"] == "unit-rrf-v1"
    ids = {
        phase6_assessment_snapshot_id(s, targets=(), candidates=(), derived=()) for s in (v1, v2)
    }
    assert len(ids) == 2


@pytest.mark.parametrize(
    "overrides",
    [
        {"contract_kind": "phase6-assessment-snapshot-v2"},
        {"source_selection_rule": "unit-rrf-v1"},
        {"source_selection_rule": "discovery-hash-v1"},
    ],
)
def test_snapshot_kind_and_rule_must_agree(overrides):
    with pytest.raises(ValidationError):
        _snapshot(**overrides)


@pytest.mark.asyncio
async def test_component_passes_the_rule_to_the_pipeline(tmp_path, monkeypatch):
    seen = {}

    async def capture(**kwargs):
        seen.update(kwargs)
        return "result"

    monkeypatch.setattr(evidence_phase6, "verify_evidence_against_mcus", capture)

    class Writer:
        def assessment_dir(self, _):
            return tmp_path

    class Repository:
        def close(self):
            pass

    assert Phase6EvidenceComponents(runner=None).source_selection_rule == DISCOVERY_HASH_V1  # type: ignore[arg-type]
    component = Phase6EvidenceComponents(
        runner=None,  # type: ignore[arg-type]
        source_selection_rule=UNIT_RRF_V1,
        repository_factory=lambda _: Repository(),  # type: ignore[arg-type,return-value]
    )
    from types import SimpleNamespace

    await component.execute(
        assessment=SimpleNamespace(assessment_id="asm_1"),  # type: ignore[arg-type]
        evidence=None,  # type: ignore[arg-type]
        mcus=(),
        as_of=None,  # type: ignore[arg-type]
        writer=Writer(),  # type: ignore[arg-type]
        trace_sink=None,  # type: ignore[arg-type]
    )
    assert seen["source_selection_rule"] == UNIT_RRF_V1


# ADR-152: one extra place for a target's best patent.


def _patent(name, *paths):
    return make_source(name, discovery_paths=paths, evidence_families=(EvidenceFamily.PATENT,))


def _with_place(sources, *, target="mcu_A", members=("mcu_A",), limit=1):
    return select_candidate_sources(
        target_id=target,
        member_ids=members,
        sources=sources,
        passages_by_source={s.source_id: (make_passage(s.source_id),) for s in sources},
        max_sources=limit,
        rule=UNIT_RRF_V1,
        patent_place=True,
    )


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_a_patent_takes_no_papers_place(limit):
    papers = tuple(make_source(f"src_{i}", discovery_paths=(_path(rank=i),)) for i in range(2, 7))
    other = make_source("src_9", discovery_paths=(_path(mcu="mcu_B", rank=1),))
    patents = (_patent("src_p1", _path(rank=1)), _patent("src_p2", _path(rank=2)))
    without = _select((*papers, other), limit=limit)
    both = _with_place((*patents, *papers, other), limit=limit)
    assert both.selected == (*without.selected, patents[0])
    assert both.unassessed_sources == (*without.unassessed_sources, "src_p2")
    assert both.patent == patents[0]
    assert _with_place((*papers, other), limit=limit) == without


def test_a_patent_found_for_another_target_is_not_there_at_all():
    paper = make_source("src_a", discovery_paths=(_path(rank=1),))
    elsewhere = _patent("src_p", _path(mcu="mcu_B", rank=1))
    assert _with_place((paper, elsewhere), limit=3) == _select((paper,), limit=3)


def test_a_combination_compares_the_patent_most_of_its_members_found():
    one = _patent("src_a", _path(mcu="mcu_A", rank=1))
    both = _patent("src_z", _path(mcu="mcu_A", rank=2), _path(mcu="mcu_B", rank=2))
    found = _with_place((one, both), target="cmb_AB", members=("mcu_A", "mcu_B"))
    assert found.patent == both


def test_a_v3_snapshot_names_its_patents_and_no_other_does():
    kind = "phase6-assessment-snapshot-v3"
    v3 = _snapshot(contract_kind=kind, source_selection_rule="unit-rrf-v1", patents_compared=2)
    assert v3.model_dump(mode="json")["patents_compared"] == 2
    assert "patents_compared" not in _snapshot().model_dump_json()
    fewer = v3.model_copy(update={"patents_compared": 1})
    ids = {
        phase6_assessment_snapshot_id(s, targets=(), candidates=(), derived=()) for s in (v3, fewer)
    }
    assert len(ids) == 2
    for wrong in ({"contract_kind": kind}, {"patents_compared": 2}):
        with pytest.raises(ValidationError):
            _snapshot(**wrong)
