"""ADR-159: what the reader is told about every target's guaranteed searches.

Report text only: worked out after the report is accepted from the research plan, result
and limits sealed in the run's Phase 7 context; no gate, finding or request reads it. The
run's own record file is never printed, only compared. None for every run made without the
setting, and then no report byte changes.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

from novelty_harness.adjudication.context import SealedAssessmentContext
from novelty_harness.domain.ids import AssessmentId
from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.evidence.mapping.dimensions import build_combination_comparison_profile
from novelty_harness.reporting.search_share_notice import (
    SearchShareNotice,
    ShareCounts,
    ShareRow,
    ShareSearch,
)
from novelty_harness.research.adaptive.guaranteed_share import (
    RECORD_PATH,
    ShareRecord,
    Tally,
    required,
    share_record,
)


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
            or (share := result.equal_share) is None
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
    except Exception:  # report text only: shown to the reader, never a failed job
        return SearchShareNotice()
    same = type(setting) is int and setting == required(record.rule, combination=False)
    return reader_notice(record, named, confirmed=same and _saved(asm_dir / RECORD_PATH) == record)


def reader_notice(
    record: ShareRecord, named: Mapping[str, str], *, confirmed: bool
) -> SearchShareNotice:
    """The record as plain report data, its targets under the report's own ids."""
    return SearchShareNotice(
        part_searches=required(record.rule, combination=False),
        combination_searches=required(record.rule, combination=True),
        fits=record.fits,
        rows=tuple(
            ShareRow(
                target_id=named.get(t.target_id, t.target_id),
                combination=t.target_kind == "COMBINATION",
                required=t.required,
                searches=tuple(
                    ShareSearch(s.state, s.not_sent_reason or "", s.results_asked, s.results_kept)
                    for s in t.guaranteed
                ),
                extras=_counts(t.extras),
                cut_short=t.cut_short,
                nothing_found=t.nothing_found,
            )
            for t in record.targets
        ),
        later_steps=_counts(record.later_steps),
        confirmed=confirmed,
    )


def _counts(tally: Tally) -> ShareCounts:
    return ShareCounts(tally.sent - tally.failed, tally.failed, tally.not_run)


def _saved(path: Path) -> ShareRecord | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return ShareRecord.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:
        return None
