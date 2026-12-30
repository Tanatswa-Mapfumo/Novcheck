from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Protocol

from novelty_harness.domain.assessment import AssessmentRecord
from novelty_harness.domain.base import utc_now
from novelty_harness.domain.evidence import SourcePassage, SourceRecord
from novelty_harness.domain.mcu import MCU, MCUGraph
from novelty_harness.providers.registry import ProviderRegistry
from novelty_harness.research.adaptive.pipeline import (
    ResearchResult,
    run_adaptive_research,
    write_research_artifacts,
)
from novelty_harness.research.adaptive.scheduling import InitialScheduling
from novelty_harness.research.adaptive.stopping import StoppingPolicy
from novelty_harness.research.coverage import CoveragePolicy
from novelty_harness.research.follow_up import FollowUpLoop, follow_up_limits
from novelty_harness.research.models import ResearchPlan
from novelty_harness.research.patent_step import PatentStep
from novelty_harness.research.review_failure import SearchPlanReviewFailure
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.budgets.controller import BudgetController
from novelty_harness.runtime.config.models import BudgetLimits
from novelty_harness.runtime.tracing.sinks import TraceSink


class Phase5FixtureContinuation(Protocol):
    async def materialize(
        self, research: ResearchResult, graph: MCUGraph
    ) -> tuple[tuple[SourceRecord, ...], tuple[SourcePassage, ...]]: ...


class Phase4ResearchComponents:
    def __init__(
        self,
        registry: ProviderRegistry,
        coverage_policy: CoveragePolicy,
        budget_limits: BudgetLimits,
        stopping_policy: StoppingPolicy,
        *,
        initial_scheduling: InitialScheduling | None = None,
        initial_page_floor: int | None = None,
        follow_up: FollowUpLoop | None = None,
        first_source: str | None = None,
        first_source_needs_text: bool = False,
        patents: PatentStep | None = None,
    ) -> None:
        self.registry, self.coverage_policy = registry, coverage_policy
        self.budget_limits, self.stopping_policy = budget_limits, stopping_policy
        # ADR-150: None (the default) is one round, byte-identical. After a follow-up
        # round, ``budget_limits`` (sealed for Phase 7) also holds what the round really
        # used; the first round still runs under the limits passed in.
        self.follow_up = follow_up
        self.first_round_limits = budget_limits
        # ADR-058: None keeps plan-order initial screening (legacy, byte-identical).
        self.initial_scheduling: InitialScheduling | None = initial_scheduling
        # ADR-068: set only with unit-round-robin-v2 (a marked reference live smoke run).
        self.initial_page_floor = initial_page_floor
        # ADR-155: None (the default) asks every source of a family, as before.
        self.first_source = first_source
        # ADR-155 with ADR-156: a part has a result only once a document of it has an abstract.
        self.first_source_needs_text = first_source_needs_text
        # ADR-152: None (the default) sends no patent search. A step that finds no patent
        # hands back the very result it was given.
        self.patents = patents

    async def execute(
        self,
        *,
        assessment: AssessmentRecord,
        mcus: Sequence[MCU],
        plan: ResearchPlan,
        trace_sink: TraceSink,
        writer: RunArtifactWriter,
        clock: Callable[[], datetime] = utc_now,
        budget_allowance: BudgetLimits | None = None,
        review_failure: SearchPlanReviewFailure | None = None,
    ) -> ResearchResult:
        # ADR-150: a Phase 7 research request (its own allowance) never gets a second round.
        looping = self.follow_up if budget_allowance is None else None
        result = await run_adaptive_research(
            assessment=assessment,
            mcus=mcus,
            reviewed_plan=plan,
            provider_registry=self.registry,
            coverage_policy=self.coverage_policy,
            budget_controller=BudgetController(),
            budget_limits=budget_allowance or self.first_round_limits,
            stopping_policy=self.stopping_policy,
            trace_sink=trace_sink,
            artifact_writer=writer,
            clock=clock,
            initial_scheduling=self.initial_scheduling,
            initial_page_floor=self.initial_page_floor,
            first_source=self.first_source,
            first_source_needs_text=self.first_source_needs_text,
            review_failure=review_failure,
        )
        searching = self.patents if budget_allowance is None else None  # ADR-152
        if looping is None and searching is None:
            return result
        found, first_usage = result, result.budget_usage
        if looping is not None:
            result = await looping.run(
                assessment_id=assessment.assessment_id,
                first=result,
                mcus=mcus,
                plan=plan,
                registry=self.registry,
                capacity=self.first_round_limits.max_retrieved_documents,
                writer=writer,
                clock=clock,
            )
        if searching is not None:
            result = await searching.run(
                assessment_id=assessment.assessment_id,
                first=result,
                mcus=mcus,
                plan=plan,
                more_queries=() if looping is None else looping.queries,
                writer=writer,
                clock=clock,
            )
        if result is found:  # no follow-up round, and no patent to add
            return result
        self.budget_limits = follow_up_limits(
            self.first_round_limits, first_usage, result.budget_usage
        )
        write_research_artifacts(writer, assessment, result)
        return result
