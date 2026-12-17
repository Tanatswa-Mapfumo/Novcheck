"""ADR-075 rank 8: name the rows a family-applicability check rejected.

``applicability._check`` stays the only judge. When it rejects the matrix, this
module re-runs the same comparison row by row and names each fault by its position
(``assessments[4]``, ``mcus[1]`` in the supplied block), the EvidenceFamily enum
value and a fixed reason phrase. It never copies model text or an ID.

The exclusion-reason rule is a schema validator: in the reference profile the native
recovery re-asks it first with the rejected schema paths (row positions), so it
needs no locator here.
"""

from collections.abc import Sequence

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.mcu import MCU
from novelty_harness.research.models import EvidenceFamilyAssessment

MATRIX = "applicability must assess all families exactly once per known MCU"
RULE = " Add or remove only these rows; keep the applicability of every row you already assessed."


def matrix_faults(
    message: str, rows: Sequence[EvidenceFamilyAssessment], mcus: Sequence[MCU]
) -> tuple[str, ...]:
    """Items at fault for the matrix rule; empty for any other message."""
    if message != MATRIX:
        return ()
    position = {m.mcu_id: i for i, m in enumerate(mcus)}
    found: list[str] = []
    seen: dict[tuple[str, EvidenceFamily], int] = {}
    for k, row in enumerate(rows):
        key = (row.mcu_id, row.evidence_family)
        if row.mcu_id not in position:
            found.append(f"assessments[{k}]: its mcu_id is not a supplied MCU ID")
        elif key in seen:
            found.append(f"assessments[{k}]: repeats the row of assessments[{seen[key]}]")
        else:
            seen[key] = k
    for mcu in mcus:
        for family in EvidenceFamily:
            if (mcu.mcu_id, family) not in seen:
                found.append(f"mcus[{position[mcu.mcu_id]}]: no row for {family.value}")
    return tuple(found)
