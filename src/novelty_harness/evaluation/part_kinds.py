"""ADR-071 over-reach scoring: offline, deterministic, no model calls.

Scores the part-kind unknowns one normalization answer recorded for one idea against
the idea's expected parts. A paid check (owner approval required) would feed real
answers through this; tests feed stub answers.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from novelty_harness.domain.part_kinds import part_kind_name


@dataclass(frozen=True, slots=True)
class PartKindScore:
    idea_id: str
    found: tuple[str, ...]
    missed: tuple[str, ...]
    over_reach: tuple[str, ...]

    @property
    def clean(self) -> bool:
        return not self.missed and not self.over_reach


def score_part_kind_answer(
    idea_id: str, expected_parts: Iterable[str], unknowns: Iterable[str]
) -> PartKindScore:
    """Compare recorded part words with the expected ones, case-insensitively."""
    expected = {p.casefold(): p for p in expected_parts}
    recorded: dict[str, str] = {}
    for unknown in unknowns:
        part = part_kind_name(unknown)
        if part is not None:
            recorded.setdefault(part.casefold(), part)
    return PartKindScore(
        idea_id=idea_id,
        found=tuple(sorted(recorded[k] for k in recorded.keys() & expected.keys())),
        missed=tuple(sorted(expected[k] for k in expected.keys() - recorded.keys())),
        over_reach=tuple(sorted(recorded[k] for k in recorded.keys() - expected.keys())),
    )
