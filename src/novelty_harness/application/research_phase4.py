from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Protocol

from novelty_harness.domain.assessment import AssessmentRecord
from novelty_harness.domain.base import utc_now
from novelty_harness.domain.evidence import SourcePassage, SourceRecord
from novelty_harness.domain.mcu import MCU, MCUGraph
from novelty_harness.providers.registry import ProviderRegistry
from novelty_harness.research.adaptive.pipeline import ResearchResult, run_adaptive_research
from novelty_harness.research.adaptive.scheduling import InitialScheduling
from novelty_harness.research.adaptive.stopping import StoppingPolicy
from novelty_harness.research.coverage import CoveragePolicy
from novelty_harness.research.models import ResearchPlan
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
        first_source: str | None = None,
        first_source_needs_text: bool = False,
        guaranteed_searches: int | None = None,
    ) -> None:
        self.registry, self.coverage_policy = registry, coverage_policy
        self.budget_limits, self.stopping_policy = budget_limits, stopping_policy
        # ADR-058: None keeps plan-order initial screening (legacy, byte-identical).
        self.initial_scheduling: InitialScheduling | None = initial_scheduling
        # ADR-068: set only with unit-round-robin-v2 (a marked reference live smoke run).
        self.initial_page_floor = initial_page_floor
        # ADR-155: None (the default) asks every source of a family, as before.
        self.first_source = first_source
        # ADR-155 with ADR-156: a part has a result only once a document of it has an abstract.
        self.first_source_needs_text = first_source_needs_text
        # ADR-159: None (the default) gives no part or combination a guaranteed share.
        self.guaranteed_searches = guaranteed_searches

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
        return await run_adaptive_research(
            assessment=assessment,
            mcus=mcus,
            reviewed_plan=plan,
            provider_registry=self.registry,
            coverage_policy=self.coverage_policy,
            budget_controller=BudgetController(),
            budget_limits=budget_allowance or self.budget_limits,
            stopping_policy=self.stopping_policy,
            trace_sink=trace_sink,
            artifact_writer=writer,
            clock=clock,
            initial_scheduling=self.initial_scheduling,
            initial_page_floor=self.initial_page_floor,
            first_source=self.first_source,
            first_source_needs_text=self.first_source_needs_text,
            guaranteed_searches=self.guaranteed_searches,
            review_failure=review_failure,
        )
