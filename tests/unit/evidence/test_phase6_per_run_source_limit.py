"""ADR-059: a per-run Phase 6 source limit reaches candidate selection unchanged."""

import pytest

from novelty_harness.application import evidence_phase6
from novelty_harness.application.evidence_phase6 import Phase6EvidenceComponents
from novelty_harness.evidence.phase6_pipeline import select_candidate_sources
from tests.fixtures.phase5 import make_discovery_path, make_passage, make_source


def _routed(count):
    return tuple(
        make_source(f"src_{index}", discovery_paths=(make_discovery_path(mcu_id="mcu_A"),))
        for index in range(count)
    )


def test_default_component_limit_is_three():
    assert Phase6EvidenceComponents(runner=None).max_sources_per_mcu == 3  # type: ignore[arg-type]


@pytest.mark.parametrize(("limit", "selected"), [(1, 1), (3, 3)])
def test_selection_honours_the_limit_and_leaves_the_rest_unassessed(limit, selected):
    sources = _routed(4)
    selection = select_candidate_sources(
        target_id="mcu_A",
        member_ids=("mcu_A",),
        sources=sources,
        passages_by_source={s.source_id: (make_passage(s.source_id),) for s in sources},
        max_sources=limit,
    )
    assert len(selection.selected) == selected
    assert len(selection.unassessed_sources) == 4 - selected


@pytest.mark.asyncio
async def test_component_passes_the_per_run_limit_to_the_pipeline(tmp_path, monkeypatch):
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

    component = Phase6EvidenceComponents(
        runner=None,  # type: ignore[arg-type]
        max_sources_per_mcu=1,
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
    assert seen["max_sources_per_mcu"] == 1
