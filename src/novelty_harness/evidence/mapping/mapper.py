"""Source-to-MCU candidate mapper.

The mapper turns an MCU proposition and a source's exact passages into a
strict, passage-grounded *proposal*. Deterministic gates then verify that every
cited passage exists, belongs to the source/version, and that relationship
dimensions carry directed structure. A mapping never asserts support.
"""

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, Literal, cast

from pydantic import ConfigDict

from novelty_harness.domain.base import ContractModel, utc_now
from novelty_harness.domain.idea import ArtifactProvenance, NonBlankText
from novelty_harness.domain.ids import MappingId
from novelty_harness.evidence.mapping.models import (
    RELATIONSHIP_DIMENSIONS,
    ComparisonDimension,
    DimensionMapping,
    EvidenceProposition,
    MappedStatement,
    SourceMCUMapping,
)
from novelty_harness.evidence.mapping.prompts import (
    MAPPER_INSTRUCTION,
    MAPPER_PROMPT_VERSION,
    MAPPER_REFERENCE_INSTRUCTION,
    MAPPER_REFERENCE_PROMPT_VERSION,
    MAPPER_RUBRIC_VERSION,
    MapperDimensionResult,
    MapperProposal,
    MapperProposalV2,
    MapperStatement,
)
from novelty_harness.evidence.normalization.models import SourceRecord, SourceVersionRecord
from novelty_harness.evidence.passages.models import PassageRecord
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.reask import (
    FactsUnreadable,
    StepGuard,
    StepReask,
    StepVerdictChanged,
    json_rows,
    json_text,
    run_step_reask,
)
from novelty_harness.runtime.semantic.structured import SemanticRunner, SemanticTaskSpec
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json

MAPPER_TASK = "map_evidence"


class MappingValidationError(ValueError):
    """The mapper proposal violated passage integrity or structure rules.

    The message is a constant (ADR-056 selects fixed notes by it); runtime detail
    such as identifiers is kept on ``detail`` and never reaches a prompt.
    """

    def __init__(self, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.detail = detail


# The same text as before, one constant per relationship dimension.
DIRECTED_MESSAGES: Mapping[ComparisonDimension, str] = {
    dimension: f"{dimension.value} mappings require directed relationships"
    for dimension in sorted(RELATIONSHIP_DIMENSIONS)
}
_KEEP = (
    " Keep every dimension and its number of matching, missing and conflicting "
    "statements exactly as in the rejected proposal."
)
MAP_NOTES: Mapping[str, tuple[str, str]] = {
    **{
        message: (
            "MAP_DIRECTED_RELATIONSHIP",
            "Every matching and conflicting statement of the RELATIONSHIPS and CONTROL_FLOW "
            "dimensions carries a relationship with subject, relation and object." + _KEEP,
        )
        for message in DIRECTED_MESSAGES.values()
    },
    "Mapper cited passages that do not belong to the source/version": (
        "MAP_PASSAGE_REFERENCE",
        "Cite only passage_id values present in the passages block." + _KEEP,
    ),
    "A mapping must address at least one dimension": (
        "MAP_NO_DIMENSION",
        "Address at least one comparison dimension the passages let you judge, stating a "
        "match, a gap or a conflict for it.",
    ),
    "A proposed dimension must state a match, gap or conflict": (
        "MAP_EMPTY_DIMENSION",
        "Every listed dimension states at least one matching, missing or conflicting entry; "
        "omit a dimension you cannot judge." + _KEEP,
    ),
    "A proposal may state each dimension at most once": (
        "MAP_DUPLICATE_DIMENSION",
        "List each comparison dimension at most once; put all its statements in that one entry.",
    ),
}
# Application-supplied passages, never a model slip.
MAP_TERMINAL = frozenset(
    {"Passage does not belong to the mapped source", "Passage belongs to another source version"}
)


Shape = dict[str, tuple[int, int, int]]


def _mapper_shape(data: Any) -> Shape | None:
    rows = json_rows(data, "dimensions")
    if rows is None:
        return None
    shape: Shape = {}
    for row in rows:
        dimension = json_text(row, "dimension") or ""
        if dimension not in {item.value for item in ComparisonDimension}:
            raise FactsUnreadable()
        counts: list[int] = []
        for key in ("matching", "missing", "conflicting"):
            items = row.get(key, [])
            if not isinstance(items, list):
                raise FactsUnreadable()
            counts.append(len(cast(list[Any], items)))
        if not any(counts):  # states nothing: no finding to keep
            continue
        if shape.setdefault(dimension, (counts[0], counts[1], counts[2])) != tuple(counts):
            raise FactsUnreadable()  # the same dimension stated two different ways
    return shape


def _keep_shape(first: Shape, retry: Shape) -> None:
    """ADR-056 guard: same dimension set and, per dimension, the same number of
    matching, missing and conflicting statements; only passage IDs and relationships
    may change. A first proposal with no dimension has nothing to drop. Facts are
    read from plain JSON, so validator-rejected answers (a duplicated or empty
    dimension) are guarded too; an empty dimension carries no finding."""
    if first and first != retry:
        raise StepVerdictChanged()


_keep_dimensions: StepGuard[Shape] = StepGuard(_mapper_shape, _keep_shape)


class MapperInput(ContractModel):
    """What the mapper stage is allowed to see (no quality, rank or verdict)."""

    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["mapper-input-v1"] = "mapper-input-v1"

    source_id: NonBlankText
    source_version_id: NonBlankText | None
    proposition: EvidenceProposition
    passages: tuple[PassageRecord, ...]


def _passage_index(
    source_id: str,
    source_version_id: str | None,
    passages: Sequence[PassageRecord],
) -> dict[str, PassageRecord]:
    index: dict[str, PassageRecord] = {}
    for passage in passages:
        if passage.source_id != source_id:
            raise MappingValidationError("Passage does not belong to the mapped source")
        if source_version_id is not None and passage.source_version_id not in {
            None,
            source_version_id,
        }:
            raise MappingValidationError("Passage belongs to another source version")
        index[passage.passage_id] = passage
    return index


def _mapped_statement(
    statement: MapperStatement,
    dimension: ComparisonDimension,
    index: dict[str, PassageRecord],
) -> MappedStatement:
    unknown = [identity for identity in statement.passage_ids if identity not in index]
    if unknown:
        raise MappingValidationError(
            "Mapper cited passages that do not belong to the source/version", detail=str(unknown)
        )
    return MappedStatement(
        dimension=dimension,
        statement=statement.statement,
        passage_ids=statement.passage_ids,
        relationship=statement.relationship,
    )


def build_mapping(
    *,
    source: SourceRecord,
    version: SourceVersionRecord | None,
    proposition: EvidenceProposition,
    passages: Sequence[PassageRecord],
    proposal: MapperProposal,
    observed_at: datetime,
    prompt_version: str = MAPPER_PROMPT_VERSION,
) -> SourceMCUMapping:
    """Deterministically validate an untrusted proposal into a mapping."""

    index = _passage_index(source.source_id, version.version_id if version else None, passages)
    dimensions: list[DimensionMapping] = []
    for result in proposal.dimensions:
        if result.dimension in RELATIONSHIP_DIMENSIONS:
            if any(item.relationship is None for item in (*result.matching, *result.conflicting)):
                message = DIRECTED_MESSAGES[result.dimension]
                raise MappingValidationError(message)
        dimensions.append(
            DimensionMapping(
                dimension=result.dimension,
                matching=tuple(
                    _mapped_statement(item, result.dimension, index) for item in result.matching
                ),
                missing=result.missing,
                conflicting=tuple(
                    _mapped_statement(item, result.dimension, index) for item in result.conflicting
                ),
            )
        )
    if not dimensions:
        raise MappingValidationError("A mapping must address at least one dimension")
    identity = canonical_hash(
        {
            "source_id": source.source_id,
            "source_version_id": version.version_id if version else None,
            "mcu_id": proposition.mcu_id,
            "proposition_id": proposition.proposition_id,
            "dimensions": [item.model_dump(mode="json") for item in dimensions],
            "unresolved": list(proposal.unresolved),
            "mapper_prompt_version": prompt_version,
        }
    )
    mapping_id: MappingId = "map_" + identity
    return SourceMCUMapping(
        mapping_id=mapping_id,
        source_id=source.source_id,
        source_version_id=version.version_id if version else None,
        mcu_id=proposition.mcu_id,
        proposition_id=proposition.proposition_id,
        dimensions=tuple(dimensions),
        unresolved=proposal.unresolved,
        mapper_prompt_version=prompt_version,
        mapper_rubric_version=MAPPER_RUBRIC_VERSION,
        observed_at=observed_at,
        provenance=_mapper_provenance(),
    )


def _mapper_provenance() -> ArtifactProvenance:
    return ArtifactProvenance(
        kind="implemented",
        component="evidence_mapper",
        detail="Passage-grounded mapping proposal; support verification is a separate stage.",
    )


class EvidenceMapperV2:
    """LLM-assisted proposal stage; never a verification or classification stage."""

    def __init__(
        self,
        runner: SemanticRunner,
        *,
        reask: StepReask | None = None,
        prompt_version: str = MAPPER_PROMPT_VERSION,
    ) -> None:
        # ADR-056: ``reask`` and the v2 prompt are set only by the reference profile;
        # the defaults keep every request byte-identical.
        if prompt_version not in (MAPPER_PROMPT_VERSION, MAPPER_REFERENCE_PROMPT_VERSION):
            raise ValueError("unsupported mapper prompt version")
        self.runner = runner
        self.reask = reask
        self.prompt_version = prompt_version

    async def map_source_to_mcu(
        self,
        *,
        proposition: EvidenceProposition,
        source: SourceRecord,
        version: SourceVersionRecord | None,
        passages: Sequence[PassageRecord],
        clock: Callable[[], datetime] = utc_now,
    ) -> SourceMCUMapping:
        inputs = MapperInput(
            source_id=source.source_id,
            source_version_id=version.version_id if version else None,
            proposition=proposition,
            passages=tuple(passages),
        )
        reference = self.prompt_version == MAPPER_REFERENCE_PROMPT_VERSION
        spec: SemanticTaskSpec[MapperProposal] = SemanticTaskSpec(
            MAPPER_TASK,
            self.prompt_version,
            MapperProposalV2 if reference else MapperProposal,
        )
        instruction = MAPPER_REFERENCE_INSTRUCTION if reference else MAPPER_INSTRUCTION
        context = [
            ContextBlock(
                label="proposition",
                text=canonical_json(inputs.proposition.model_dump(mode="json")),
            ),
            ContextBlock(
                label="source_identity",
                text=canonical_json(
                    {
                        "source_id": inputs.source_id,
                        "source_version_id": inputs.source_version_id,
                    }
                ),
            ),
            ContextBlock(
                label="passages",
                text=canonical_json(
                    [
                        {
                            "passage_id": passage.passage_id,
                            "locator": passage.locator.kind.value,
                            "text": passage.text,
                        }
                        for passage in inputs.passages
                    ]
                ),
            ),
        ]

        def check(proposal: MapperProposal) -> SourceMCUMapping:
            return build_mapping(
                source=source,
                version=version,
                proposition=proposition,
                passages=passages,
                proposal=proposal,
                observed_at=clock(),
                prompt_version=self.prompt_version,
            )

        if self.reask is None:
            return check(await self.runner.run(spec, instruction, context))
        _, mapping = await run_step_reask(
            self.reask,
            self.runner,
            spec,
            instruction,
            context,
            check=check,
            notes=MAP_NOTES,
            judge="evidence mapping check",
            scope=f"{source.source_id}->{proposition.mcu_id}",
            guard=_keep_dimensions,
            error_types=(ValueError, MappingValidationError),
        )
        return mapping


def propose_dimension(
    dimension: ComparisonDimension,
    *,
    matching: Sequence[MapperStatement] = (),
    missing: Sequence[str] = (),
    conflicting: Sequence[MapperStatement] = (),
) -> MapperDimensionResult:
    """Small helper for deterministic fixtures and tests."""

    return MapperDimensionResult(
        dimension=dimension,
        matching=tuple(matching),
        missing=tuple(missing),
        conflicting=tuple(conflicting),
    )
