"""ADR-074 (rank 6): name the mappings an alignment reference check rejected.

``check_alignment_references`` stays the only judge. Mappings are named by position
with a fixed reason; MCU IDs are model-authored, so they are never echoed.
"""

from novelty_harness.mcu.alignment import AlignmentProposal, MCUAlignmentPair

RULE = (
    " Remove or correct only these mappings: map only a (left_mcu_id, right_mcu_id) pair "
    "listed in the unresolved_pairs block, at most once; leave every other mapping unchanged."
)
MESSAGE = "invalid semantic alignment references"


def alignment_faults(
    message: str, proposal: AlignmentProposal, pairs: list[MCUAlignmentPair]
) -> tuple[str, ...]:
    if message != MESSAGE:
        return ()
    unresolved = {(p.left_mcu_id, p.right_mcu_id) for p in pairs if p.relation == "UNRESOLVED"}
    settled = {(p.left_mcu_id, p.right_mcu_id) for p in pairs} - unresolved
    keys = [(m.left_mcu_id, m.right_mcu_id) for m in proposal.mappings]
    found: list[str] = []
    for k, key in enumerate(keys):
        if key in settled:
            found.append(
                f"mappings[{k}]: its pair is already settled by the deterministic alignment "
                "and is not in unresolved_pairs"
            )
        elif key not in unresolved:
            found.append(f"mappings[{k}]: its pair is not in unresolved_pairs")
        elif keys.count(key) > 1:
            found.append(f"mappings[{k}]: repeats another mapping's pair")
    return tuple(found)
