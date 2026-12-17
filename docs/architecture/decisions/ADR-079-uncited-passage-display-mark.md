# ADR-079: The compact display marks a passage no verifier cited NOT CITABLE

- Status: **Proposed**. Branch `claude/display-uncited-mark`. Not merged. Needs the owner's card, with ADR-076.
- Date: 17 December 2026
- Follows: ADR-076 (an uncited verification no longer ends Phase 6).

## Context

Since ADR-076, a comparison whose verifier cited nothing reaches Phase 7. Its bundle passage, which only the mapper examined, still appears verbatim in the compact display (PASSAGES). Nothing tells the role that it must not be cited. A role that cites it is rejected by `roles.py:322`, "Role passage ID is absent from its packet comparison". The v5 citations rule lists that message. The named batch re-ask then fires and costs one call. If the model repeats the citation, the run ends. The cloud sweep of 16 Dec showed the re-ask firing and recovering.

## Decision

`compact_display.py` shows a passage that no comparison cites with `"citable":"NOT CITABLE"` first on its metadata line. That is the mark the ledger rows already carry, and the v5 citations rule already says "Rows marked NOT CITABLE are never cited". There is no change to the legend, any prompt, any validator, the guard, limits or stored identities.

## Version

The display keeps the name `compact-role-display-v1`. AGENTS.md requires versioning when a change would reinterpret persisted data. ADR-008 asks for a separate versioned decision for incompatible artifact shapes. Neither applies, for these reasons:

- The mark appears only on a passage no comparison cites.
- No stored packet holds one. Before ADR-076, an uncited verification ended the run in Phase 6, and Phase 5 stores one passage per source.
- Run 11's packet renders byte-identically. On 17 Dec, the display digest stayed 2c85266c…; prosecution request 2f6989d2…2a1e and defence request 01188816…5476 reproduced through `scripts/final_stage_probe.py --render`.
- So every display that any stored run or recorded request was made from is unchanged, and probe-03's evidence still stands.

This ADR records the rule for the newly reachable case. If the owner prefers a new name, it would be `compact-role-display-v2`. That would mean a new method-set entry and a new paid probe.

## Consequences

- A rule-following role no longer cites the passage. If one does, the existing rule rejects it and the named re-ask says so.
- Tests:
  - `tests/unit/adjudication/test_compact_display.py::test_adr079_*` pins run 11's digest and checks the mark on an uncited comparison. It also checks that every unmarked passage is one the role validator allows. The mark test fails without the change.
  - Reference end-to-end sweeps with uncited verifications: see the bundle REPORT.
