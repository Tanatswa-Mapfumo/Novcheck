import logging
from typing import cast

from pydantic import JsonValue

from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.domain.idea import (
    ArtifactProvenance,
    CanonicalIdeaRepresentation,
    ClaimedAdvantage,
    IdeaContext,
    ProblemDescription,
)
from novelty_harness.domain.part_kinds import grounded_part_kind, part_kind_name
from novelty_harness.intake.models import NormalizationDraft, NormalizationResult
from novelty_harness.intake.prompts import INTAKE_PROMPTS, IntakePrompts
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticRunner, SemanticTaskSpec

PART_KIND_UNGROUNDED = "PART_KIND_UNGROUNDED"


class GroundingError(ValueError):
    """A material extracted field lacks exact supplied-input support."""


def validate_extractive_grounding(draft: NormalizationDraft, original: str) -> None:
    values = cast(dict[str, JsonValue], draft.model_dump(mode="json"))
    material: dict[str, str] = {}
    for key in (
        "problem",
        "target_users_or_context",
        "domains",
        "application_setting",
        "mechanism",
        "relationship_statements",
        "extracted_claims",
        "advantage_statements",
        "constraints",
        "user_supplied_evidence",
    ):
        value = values[key]
        if isinstance(value, str):
            material[key] = value
        elif isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, str):
                    material[f"{key}.{index}"] = item
    attrs = {a.field_path: a.supporting_excerpt for a in draft.source_attributions}
    if len(attrs) != len(draft.source_attributions) or set(attrs) != set(material):
        raise GroundingError("material field attributions must match exactly")
    for path, value in material.items():
        if attrs[path] != value or value not in original:
            raise GroundingError(f"unsupported material field: {path}")


def ungrounded_part_kind_unknowns(draft: NormalizationDraft, original: str) -> tuple[str, ...]:
    """ADR-071: part-kind sentences whose part is not in the user's own words."""
    return tuple(
        u
        for u in draft.explicit_unknowns
        if part_kind_name(u) is not None and not grounded_part_kind(u, original)
    )


class FaithfulIdeaNormalizer:
    def __init__(
        self, runner: SemanticRunner, *, intake_prompts: IntakePrompts = "intake-v1"
    ) -> None:
        if intake_prompts not in INTAKE_PROMPTS:
            raise ValueError("unsupported intake prompts")
        self.runner = runner
        self.intake_prompts: IntakePrompts = intake_prompts
        self.diagnostics: tuple[str, ...] = ()

    async def normalize_result(self, request: AssessmentRequest) -> NormalizationResult:
        version, instruction, _, _ = INTAKE_PROMPTS[self.intake_prompts]
        snapshot = request.model_copy(deep=True)
        draft = await self.runner.run(
            SemanticTaskSpec("normalize_idea", version, NormalizationDraft),
            instruction + f"\nprompt_version: {version}",
            [ContextBlock(label="original_input", text=snapshot.input_text)],
        )
        if draft.prompt_version != version:
            raise GroundingError("normalization prompt version mismatch")
        validate_extractive_grounding(draft, snapshot.input_text)
        if self.intake_prompts == "intake-v2":
            # Never aborts the run. An ungrounded sentence (a chosen kind, a plural, a
            # paraphrase) is removed, so no invented kind enters the record (FR-IN-006),
            # and is only logged here until a schema change persists the diagnostic.
            ungrounded = ungrounded_part_kind_unknowns(draft, snapshot.input_text)
            self.diagnostics = tuple(f"{PART_KIND_UNGROUNDED}: {u}" for u in ungrounded)
            for diagnostic in self.diagnostics:
                logging.getLogger(__name__).warning(diagnostic)
            if ungrounded:
                draft = draft.model_copy(
                    update={
                        "explicit_unknowns": tuple(
                            u for u in draft.explicit_unknowns if u not in ungrounded
                        )
                    }
                )
        unknowns = (*draft.explicit_unknowns, *draft.ambiguities)
        if draft.problem is None:
            unknowns += ("Problem unspecified in supplied input.",)
        cir = CanonicalIdeaRepresentation(
            idea_id=snapshot.idea_id,
            original_input=snapshot.input_text,
            original_input_ref="request.json#/input_text",
            title=snapshot.title,
            problem=ProblemDescription(
                statement=draft.problem or "Problem unspecified in supplied input.",
                target_users_or_context=draft.target_users_or_context,
            ),
            context=IdeaContext(
                temporal_cutoff=snapshot.as_of,
                domains=draft.domains,
                application_setting=draft.application_setting,
            ),
            claimed_advantages=tuple(
                ClaimedAdvantage(dimension="user_claim", statement=s)
                for s in draft.advantage_statements
            ),
            user_supplied_evidence=draft.user_supplied_evidence,
            constraints=draft.constraints,
            unknowns=tuple(dict.fromkeys(unknowns)),
            provenance=ArtifactProvenance(
                kind="implemented",
                component="FaithfulIdeaNormalizer",
                detail=f"Extractive grounding; prompt {version}; model-assisted.",
            ),
        )
        return NormalizationResult(**draft.model_dump(), cir=cir)

    async def normalize(self, request: AssessmentRequest) -> CanonicalIdeaRepresentation:
        return (await self.normalize_result(request)).cir
