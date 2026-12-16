"""ADR-074: name the fields a normalization grounding check rejected.

``validate_extractive_grounding`` stays the only judge. For a re-ask,
``normalization_faults`` names each material field path whose attribution is missing,
repeated, unexpected or unequal to its value, and each value that is not a literal
span of the input. Paths are schema field names with numeric indices, derived from the
draft's own structure; ``source_attributions`` entries are named by position. No value,
excerpt or other model text is copied.
"""

from typing import cast

from pydantic import JsonValue

from novelty_harness.intake.excerpt_faults import EXCERPT_REASONS, excerpt_fault
from novelty_harness.intake.models import NormalizationDraft

MATERIAL_KEYS = (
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
)
RULE = (
    " Fix only these items: exactly one source_attributions entry per populated material "
    "value, whose supporting_excerpt equals that value character for character and occurs "
    "verbatim in original_input. Keep every other field unchanged."
)
ATTRIBUTION_MESSAGE = "material field attributions must match exactly"
VALUE_PREFIX = "unsupported material field: "


def _material(draft: NormalizationDraft) -> dict[str, str]:
    values = cast(dict[str, JsonValue], draft.model_dump(mode="json"))
    material: dict[str, str] = {}
    for key in MATERIAL_KEYS:
        value = values[key]
        if isinstance(value, str):
            material[key] = value
        elif isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, str):
                    material[f"{key}.{index}"] = item
    return material


def normalization_faults(message: str, draft: NormalizationDraft, original: str) -> tuple[str, ...]:
    """Fixed-text descriptions of what ``message``'s rule rejects (may be empty)."""
    material = _material(draft)
    paths = [a.field_path for a in draft.source_attributions]
    found: list[str] = []
    if message == ATTRIBUTION_MESSAGE:
        for path in material:
            if path not in paths:
                found.append(f"{path}: has no source_attributions entry")
        for k, path in enumerate(paths):
            if path not in material:
                found.append(
                    f"source_attributions[{k}]: its field_path is not a populated material "
                    "value path"
                )
            elif paths.count(path) > 1:
                found.append(f"source_attributions[{k}]: repeats another entry's field_path")
        return tuple(found)
    if message.startswith(VALUE_PREFIX):
        attrs = dict(zip(paths, (a.supporting_excerpt for a in draft.source_attributions)))
        for path, value in material.items():
            if path not in attrs:
                continue
            if attrs[path] != value:
                found.append(f"{path}: its supporting_excerpt is not equal to the value")
            reason = excerpt_fault(value, original)
            if reason is not None:
                found.append(f"{path}: {EXCERPT_REASONS[reason]}")
    return tuple(found)
