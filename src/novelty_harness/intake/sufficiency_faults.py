"""ADR-075 rank 9: name the attributions a sufficiency check rejected.

``apply_sufficiency_ceiling`` stays the only judge. On its duplicate-attribution
rejection this module names each repeated ``source_attributions`` entry by position
and the position of the entry it repeats. It never copies a field_path or excerpt.
"""

from novelty_harness.intake.sufficiency import SufficiencyReasoning

DUPLICATE = "duplicate sufficiency attribution"
RULE = (
    " Keep one attribution per field_path: remove or rename only these entries and keep "
    "every signal and the proposed_state unchanged."
)


def sufficiency_faults(message: str, reasoning: SufficiencyReasoning) -> tuple[str, ...]:
    if message != DUPLICATE:
        return ()
    first: dict[str, int] = {}
    found: list[str] = []
    for k, attribution in enumerate(reasoning.source_attributions):
        if attribution.field_path in first:
            found.append(
                f"source_attributions[{k}]: repeats the field_path of "
                f"source_attributions[{first[attribution.field_path]}]"
            )
        else:
            first[attribution.field_path] = k
    return tuple(found)
