"""ADR-159: what became of every target's guaranteed searches, told to the reader.

Report text only: worked out after the report is accepted from the research plan, result
and limits sealed in the run's Phase 7 context; no gate, finding or request reads it. The
run's own record file is never printed, only compared. None for every run made without the
setting, and then no report byte changes.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from novelty_harness.adjudication.context import SealedAssessmentContext
from novelty_harness.domain.ids import AssessmentId
from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.evidence.mapping.dimensions import build_combination_comparison_profile
from novelty_harness.research.adaptive.guaranteed_share import (
    RECORD_PATH,
    ShareRecord,
    required,
    share_record,
)


@dataclass(frozen=True)
class SearchShareNotice:
    record: ShareRecord | None = None  # None: it cannot be worked out
    # Whether the run's settings and its own record file say the same.
    confirmed: bool = False


class _Store(Protocol):
    def load_phase7_context(
        self, assessment_id: AssessmentId, *, context_id: str
    ) -> SealedAssessmentContext: ...


def search_share_notice(
    repository: _Store,
    assessment_id: AssessmentId,
    context_id: str,
    *,
    setting: object,
    asm_dir: Path,
) -> SearchShareNotice | None:
    """The notice for a run whose settings name ``setting`` guaranteed searches, or None
    when they name none. Never raises: what cannot be worked out is said to be lost."""
    if setting is None:
        return None
    try:
        manifest = repository.load_phase7_context(assessment_id, context_id=context_id).manifest
        plan, result, limits = (
            manifest.research_plan,
            manifest.research_result,
            manifest.budget_limits,
        )
        if (
            plan is None
            or result is None
            or limits is None
            or (share := result.guaranteed_share) is None
        ):
            raise ValueError("the sealed result names no guaranteed share")
        record = share_record(
            share=share,
            plan=plan,
            batches=result.batches,
            request_events=result.request_events,
            usage=result.budget_usage,
            limits=limits,
        )
        graph = manifest.mcu_graph
        if not isinstance(graph, MCUGraph):
            raise ValueError("the sealed context has no graph of its own")
        # The report knows a combination by the id of its comparison, the plan by its own.
        named = {
            c.combination_id: build_combination_comparison_profile(c, graph.mcus).target_id
            for c in graph.combinations
        }
        told = record.model_copy(
            update={
                "targets": tuple(
                    t.model_copy(update={"target_id": named.get(t.target_id, t.target_id)})
                    for t in record.targets
                )
            }
        )
    except Exception:  # report text only: shown to the reader, never a failed job
        return SearchShareNotice()
    same = type(setting) is int and setting == required(record.rule, combination=False)
    return SearchShareNotice(told, confirmed=same and _saved(asm_dir / RECORD_PATH) == record)


def _saved(path: Path) -> ShareRecord | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return ShareRecord.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:
        return None
