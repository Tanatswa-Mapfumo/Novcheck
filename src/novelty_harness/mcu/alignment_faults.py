"""ADR-075 (rank 6): name the mappings an alignment reference check rejected.

``check_alignment_references`` stays the only judge. Mappings are named by position
with a fixed reason; MCU IDs are model-authored, so they are never echoed.
"""

from novelty_harness.mcu.alignment import (
    ALIGNMENT_V3_VERSION,
    AlignmentProposal,
    MCUAlignmentPair,
    listed_relations,
)

RULE = (
    " Remove only these mappings; leave every other mapping unchanged. A retry may not map "
    "a pair the rejected answer left out."
)
MESSAGE = "invalid semantic alignment references"


def alignment_faults(
    message: str, proposal: AlignmentProposal, pairs: list[MCUAlignmentPair]
) -> tuple[str, ...]:
    if message != MESSAGE:
        return ()
    listed = listed_relations(proposal.prompt_version)
    block = (
        "pairs_to_check"
        if proposal.prompt_version == ALIGNMENT_V3_VERSION
        else ("unresolved_pairs")
    )
    unresolved = {(p.left_mcu_id, p.right_mcu_id) for p in pairs if p.relation in listed}
    settled = {(p.left_mcu_id, p.right_mcu_id) for p in pairs} - unresolved
    keys = [(m.left_mcu_id, m.right_mcu_id) for m in proposal.mappings]
    shapes: dict[tuple[str, str], set[frozenset[tuple[str, str]]]] = {}
    for key, mapping in zip(keys, proposal.mappings, strict=True):
        shape = frozenset((f.left_feature_id, f.right_feature_id) for f in mapping.feature_pairs)
        shapes.setdefault(key, set()).add(shape)
    found: list[str] = []
    first: dict[tuple[str, str], int] = {}
    for k, key in enumerate(keys):
        if key in settled:
            found.append(
                f"mappings[{k}]: its pair is already settled by the deterministic alignment "
                f"and is not in {block}"
            )
        elif key not in unresolved:
            found.append(f"mappings[{k}]: its pair is not in {block}")
        elif keys.count(key) > 1 and len(shapes[key]) > 1:
            # The retry guard merges the copies' feature_pairs, so no single copy can be
            # kept: only dropping every copy passes it.
            found.append(
                f"mappings[{k}]: repeats a pair whose copies give different feature_pairs; "
                "remove every copy of it"
            )
        elif key in first:
            found.append(f"mappings[{k}]: repeats the pair of mappings[{first[key]}]")
        else:
            first[key] = k
    return tuple(found)
