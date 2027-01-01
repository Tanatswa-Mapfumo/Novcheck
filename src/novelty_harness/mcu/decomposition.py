import re
from collections.abc import Sequence

from novelty_harness.domain.idea import ArtifactProvenance, CanonicalIdeaRepresentation
from novelty_harness.domain.mcu import MCU, MCUCombination
from novelty_harness.intake.normalization import GroundingError
from novelty_harness.mcu.models import CombinationCandidate, MCUCandidate, MCUDecomposition
from novelty_harness.mcu.part_scope import validate_part_scope
from novelty_harness.mcu.prompts import (
    DECOMPOSITION_A_INSTRUCTION,
    DECOMPOSITION_A_VERSION,
    DECOMPOSITION_B_INSTRUCTION,
    DECOMPOSITION_B_VERSION,
)
from novelty_harness.mcu.reference_prompts import (
    PART_SCOPE_A_INSTRUCTION,
    PART_SCOPE_A_VERSION,
    PART_SCOPE_B_INSTRUCTION,
    PART_SCOPE_B_VERSION,
    REFERENCE_A_INSTRUCTION,
    REFERENCE_A_VERSION,
    REFERENCE_B_INSTRUCTION,
    REFERENCE_B_VERSION,
)
from novelty_harness.mcu.typed_decomposition import (
    TYPED_A_INSTRUCTION,
    TYPED_A_VERSION,
    TYPED_B_INSTRUCTION,
    TYPED_B_VERSION,
    TypedDecomposition,
    TypedRow,
    fold,
    plain,
    validate_typed,
)
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticRunner, SemanticTaskSpec

ANSWERED_COMBINATION_FEATURES = "combination features are not part of an answer"


def refuse_answered_combination_features(combinations: Sequence[CombinationCandidate]) -> None:
    """ADR-128: a combination's features are carried only by the structural scope, never
    taken from a model's answer (the answer schemas do not offer them)."""
    if any(item.combination.features for item in combinations):
        raise ValueError(ANSWERED_COMBINATION_FEATURES)


def validate_graph(mcus: tuple[MCU, ...], combinations: tuple[MCUCombination, ...]) -> None:
    ids = {m.mcu_id for m in mcus}
    if len(ids) != len(mcus):
        raise ValueError("duplicate MCU IDs")
    combination_ids = {c.combination_id for c in combinations}
    if len(combination_ids) != len(combinations) or ids & combination_ids:
        raise ValueError("duplicate or colliding combination IDs")
    for mcu in mcus:
        features = {f.feature_id for f in mcu.features}
        if len(features) != len(mcu.features):
            raise ValueError("duplicate feature IDs")
        if any(r.subject not in features or r.object not in features for r in mcu.relationships):
            raise ValueError("dangling feature relationship")
        if len(set(mcu.relationships)) != len(mcu.relationships):
            raise ValueError("duplicate relationship")
    for combination in combinations:
        members = set(combination.member_ids)
        if not members <= ids:
            raise ValueError("dangling combination member")
        if any(
            r.subject not in members or r.object not in members for r in combination.relationships
        ):
            raise ValueError("dangling combination relationship")


def validate_candidate(candidate: MCUCandidate, original: str) -> None:
    support = candidate.source_support
    if any(excerpt not in original for excerpt in support):
        raise GroundingError("candidate support absent from original")
    mcu = candidate.mcu
    for value in (
        mcu.statement,
        mcu.mechanism,
        mcu.purpose,
        mcu.object_or_target,
        mcu.intended_effect,
        mcu.context,
    ):
        if value is not None and not any(value in excerpt for excerpt in support):
            raise GroundingError("unsupported material MCU field")
    for feature in mcu.features:
        if not any(feature.concept.casefold() in excerpt.casefold() for excerpt in support):
            raise GroundingError("unsupported feature concept")
    validate_graph((mcu,), ())
    concepts = {f.feature_id: (f.concept,) for f in mcu.features}
    for relationship in mcu.relationships:
        if not _relationship_supported(
            relationship.relation,
            concepts[relationship.subject],
            concepts[relationship.object],
            support,
        ):
            raise GroundingError("relationship predicate lacks input support")


def _relationship_supported(
    predicate: str,
    subjects: tuple[str, ...],
    objects: tuple[str, ...],
    support: tuple[str, ...],
) -> bool:
    words = re.findall(r"\w+", predicate.casefold())
    if not words:
        return False
    # Surface inflections permit active/passive wording, never inferred synonym predicates.
    last = words[-1]
    base = last[:-1] if len(last) > 1 and last.endswith("s") and not last.endswith("ss") else last
    forms = {last, base, base + "s", base + "ed", base + "ing"}
    forms.update((base + base[-1] + "ed", base + base[-1] + "ing"))
    if base.endswith("e"):
        forms.update((base + "d", base[:-1] + "ing"))
    predicates = {tuple((*words[:-1], form)) for form in forms}
    for excerpt in support:
        lowered = excerpt.casefold()
        if not any(s.casefold() in lowered for s in subjects) or not any(
            o.casefold() in lowered for o in objects
        ):
            continue
        tokens = re.findall(r"\w+", lowered)
        if any(
            tuple(tokens[i : i + len(words)]) in predicates
            for i in range(len(tokens) - len(words) + 1)
        ):
            return True
    return False


def supporting_excerpt(
    predicate: str,
    subjects: tuple[str, ...],
    objects: tuple[str, ...],
    support: tuple[str, ...],
) -> str | None:
    """ADR-140: the first excerpt that grounds a link by the test above, or None."""
    for excerpt in support:
        if _relationship_supported(predicate, subjects, objects, (excerpt,)):
            return excerpt
    return None


def validate_decomposition(result: MCUDecomposition, original: str) -> None:
    for candidate in result.candidates:
        validate_candidate(candidate, original)
    for item in result.combinations:
        if any(excerpt not in original for excerpt in item.source_support) or not any(
            item.combination.statement in excerpt for excerpt in item.source_support
        ):
            raise GroundingError("unsupported combination")
    validate_graph(
        tuple(c.mcu for c in result.candidates), tuple(c.combination for c in result.combinations)
    )
    by_id = {c.mcu.mcu_id: c.mcu for c in result.candidates}
    for item in result.combinations:
        for relationship in item.combination.relationships:
            subject = by_id[relationship.subject]
            obj = by_id[relationship.object]
            if not _relationship_supported(
                relationship.relation,
                tuple(f.concept for f in subject.features) or (subject.statement,),
                tuple(f.concept for f in obj.features) or (obj.statement,),
                item.source_support,
            ):
                raise GroundingError("combination relationship predicate lacks input support")


class IndependenceFocusedDecomposer:
    def __init__(self, runner: SemanticRunner) -> None:
        self.runner = runner

    async def decompose_result(self, idea: CanonicalIdeaRepresentation) -> MCUDecomposition:
        return await _decompose(self.runner, idea, "a")

    async def decompose(self, idea: CanonicalIdeaRepresentation) -> tuple[MCU, ...]:
        return tuple(c.mcu for c in (await self.decompose_result(idea)).candidates)


class RelationshipFocusedDecomposer:
    def __init__(self, runner: SemanticRunner) -> None:
        self.runner = runner

    async def decompose_result(self, idea: CanonicalIdeaRepresentation) -> MCUDecomposition:
        return await _decompose(self.runner, idea, "b")

    async def decompose(self, idea: CanonicalIdeaRepresentation) -> tuple[MCU, ...]:
        return tuple(c.mcu for c in (await self.decompose_result(idea)).candidates)


class ReferenceIndependenceFocusedDecomposer(IndependenceFocusedDecomposer):
    def __init__(
        self, runner: SemanticRunner, *, part_scope: bool = False, typed: bool = False
    ) -> None:
        super().__init__(runner)
        self.part_scope = part_scope  # ADR-114
        self.typed = typed  # ADR-140
        self.typed_answer: TypedDecomposition | None = None
        self.typed_rows: list[TypedRow] = []

    async def decompose_result(self, idea: CanonicalIdeaRepresentation) -> MCUDecomposition:
        if self.typed:
            folded, self.typed_answer, self.typed_rows = await _decompose_typed(
                self.runner, idea, "a"
            )
            return folded
        return await _decompose(self.runner, idea, "a", reference=True, part_scope=self.part_scope)


class ReferenceRelationshipFocusedDecomposer(RelationshipFocusedDecomposer):
    def __init__(
        self, runner: SemanticRunner, *, part_scope: bool = False, typed: bool = False
    ) -> None:
        super().__init__(runner)
        self.part_scope = part_scope  # ADR-114
        self.typed = typed  # ADR-140
        self.typed_answer: TypedDecomposition | None = None
        self.typed_rows: list[TypedRow] = []

    async def decompose_result(self, idea: CanonicalIdeaRepresentation) -> MCUDecomposition:
        if self.typed:
            folded, self.typed_answer, self.typed_rows = await _decompose_typed(
                self.runner, idea, "b"
            )
            return folded
        return await _decompose(self.runner, idea, "b", reference=True, part_scope=self.part_scope)


async def _decompose_typed(
    runner: SemanticRunner, idea: CanonicalIdeaRepresentation, strategy: str
) -> tuple[MCUDecomposition, TypedDecomposition, list[TypedRow]]:
    """ADR-140: ask for the typed answer, check it at 0 calls, fold it into v4's form."""
    version = TYPED_A_VERSION if strategy == "a" else TYPED_B_VERSION
    instruction = TYPED_A_INSTRUCTION if strategy == "a" else TYPED_B_INSTRUCTION
    answer = await runner.run(
        SemanticTaskSpec("decompose_" + strategy, version, TypedDecomposition),
        instruction + f"\nprompt_version: {version}",
        [ContextBlock(label="canonical_idea", text=idea.model_dump_json())],
    )
    expected = "INDEPENDENCE_FOCUSED" if strategy == "a" else "RELATIONSHIP_FOCUSED"
    if answer.strategy != expected or answer.prompt_version != version:
        raise ValueError("decomposition strategy or prompt mismatch")
    flat = plain(answer)
    refuse_answered_combination_features(flat.combinations)
    validate_decomposition(flat, idea.original_input)
    validate_part_scope(flat, idea)
    validate_typed(answer, idea.original_input)
    folded, rows = fold(answer)
    validate_decomposition(folded, idea.original_input)  # the fold adds nothing ungrounded
    return _with_provenance(folded, strategy, version), answer, rows


def _with_provenance(result: MCUDecomposition, strategy: str, version: str) -> MCUDecomposition:
    """Provenance is application-authored, never trusted from model output."""
    candidates = tuple(
        MCUCandidate.model_validate(
            {
                **c.model_dump(),
                "mcu": {
                    **c.mcu.model_dump(),
                    "provenance": ArtifactProvenance(
                        kind="implemented",
                        component="decompose_" + strategy,
                        detail=f"Grounded model-assisted decomposition; prompt {version}.",
                    ),
                },
            }
        )
        for c in result.candidates
    )
    return MCUDecomposition.model_validate({**result.model_dump(), "candidates": candidates})


async def _decompose(
    runner: SemanticRunner,
    idea: CanonicalIdeaRepresentation,
    strategy: str,
    *,
    reference: bool = False,
    part_scope: bool = False,
) -> MCUDecomposition:
    if part_scope and not reference:
        raise ValueError("part scope applies to the reference decompositions only")
    version = DECOMPOSITION_A_VERSION if strategy == "a" else DECOMPOSITION_B_VERSION
    instruction = DECOMPOSITION_A_INSTRUCTION if strategy == "a" else DECOMPOSITION_B_INSTRUCTION
    if reference:
        version = REFERENCE_A_VERSION if strategy == "a" else REFERENCE_B_VERSION
        instruction = REFERENCE_A_INSTRUCTION if strategy == "a" else REFERENCE_B_INSTRUCTION
    if part_scope:  # ADR-114
        version = PART_SCOPE_A_VERSION if strategy == "a" else PART_SCOPE_B_VERSION
        instruction = PART_SCOPE_A_INSTRUCTION if strategy == "a" else PART_SCOPE_B_INSTRUCTION
    result = await runner.run(
        SemanticTaskSpec("decompose_" + strategy, version, MCUDecomposition),
        instruction + f"\nprompt_version: {version}",
        [ContextBlock(label="canonical_idea", text=idea.model_dump_json())],
    )
    expected = "INDEPENDENCE_FOCUSED" if strategy == "a" else "RELATIONSHIP_FOCUSED"
    if result.strategy != expected or result.prompt_version != version:
        raise ValueError("decomposition strategy or prompt mismatch")
    refuse_answered_combination_features(result.combinations)
    validate_decomposition(result, idea.original_input)
    if part_scope:
        validate_part_scope(result, idea)
    # Provenance is application-authored, never trusted from model output.
    candidates = tuple(
        MCUCandidate.model_validate(
            {
                **c.model_dump(),
                "mcu": {
                    **c.mcu.model_dump(),
                    "provenance": ArtifactProvenance(
                        kind="implemented",
                        component="decompose_" + strategy,
                        detail=f"Grounded model-assisted decomposition; prompt {version}.",
                    ),
                },
            }
        )
        for c in result.candidates
    )
    return MCUDecomposition.model_validate({**result.model_dump(), "candidates": candidates})
