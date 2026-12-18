# ADR-081: A comparison row states its cited passages where they differ from its edge's

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmQf8mFcJBnub99MTNMHpGQ5 answered 2026-12-18T21:44:55Z ("Done, finish run 15 (up to 24 calls)": the Mac reviews the fix, then carries run 15 on from its saved evidence to a report) and the owner's message "do it now" (2026-12-18T21:45:05Z). Independent Mac review 18 Dec: CONFORMING WITH FINDINGS (minor: only the edge's list is compared). Run 11's packet renders byte-identically (4b5e4a26...9c01, 2f6989d2...2a1e, 011888167e...5476). Display version stays compact-role-display-v1; run 15's earlier packet digest is superseded by the render with this field (continuation packet cabdb2ba...685f). Merged into main as 1dc0c75 (ADR-082 excluded). Earlier history: Independent review 18 Dec: CONFORMING WITH FINDINGS (missing edge list, wording, test gaps; all fixed; re-review CONFORMING WITH FINDINGS, two low nits fixed; advisory: if this alone does not stop the citation, add one rule-text line, which changes probe digests). Branch `claude/p7-cited-passage-row` on main 23ce483.
- Date: 18 December 2026
- Follows: ADR-076 and ADR-079.

## Context

Run 15 (job 02cbe196) stopped in Phase 7. Both roles cited passage pass_8c8843bc… under comparison cls_5aa1a7af…. That comparison's verifier cited no passage (the ADR-076 shape), so `roles.py:322-323` allows no passage under it. ADR-079 did mark pass_8c88 NOT CITABLE in PASSAGES. But the comparison row in COMPARISONS showed that ID three times: `edge.passage_ids`, `claim.passage_ids` and the mapping's matching `passage_ids`. Nothing in the row said that the comparison allows none, because the display drops empty lists (`_clean`), so the comparison's own empty `passage_ids` vanished. The row invited the citation.

Probe-03 passed on run 11's packet because every run 11 comparison cites exactly its edge's passages.

## Decision

`compact_display.py` adds `"cited_passage_ids": [...]` to a comparison row, second after `classification`. It lists the passage IDs of the comparison's `cited_passages`: what this comparison contributes to a role record's allowed passage_ids (the validator allows the union over every comparison the record cites). The field is shown, even when empty (`[]`), only when that set differs from the edge's `passage_ids`. The name follows the v5 citations rule's wording ("the cited passages … of a comparison the same record cites").

There is no change to any prompt, rule text, validator, guard, limit or stored identity.

## Version and digests

The display keeps `compact-role-display-v1`, on the ADR-079 argument. A row whose cited and edge passages agree keeps its bytes, and no live Phase 7 packet besides run 11's and run 15's exists.
- Run 11 packet (4b5e4a26…9c01): display digest stays 2c85266c… (checked by `render_compact_display` and `test_adr079_run11_display_is_unchanged`). The probe-03 request digests (prosecution 2f6989d2…2a1e, defence 01188816…5476) are derived from that display, so they are unchanged.
- Run 15 packet (cabdb2ba…685f): display digest goes from 6a426490… to 966c0fe7… (221,040 to 221,063 characters). The only difference is `"cited_passage_ids":[]` in the cls_5aa1 row.

The owner may prefer `compact-role-display-v2`. That would mean a new method-set entry and a new probe.

## Limits

- The field is a statement, not a guard. A model can still cite the passage, and the role rule still rejects it. ADR-080 then names the finding.
- If run 15's shape fails again with this field, the next step is one line in the v5 citations rule (for example "A comparison row's cited_passage_ids, where shown, lists all its cited passages"). That changes every probe digest, run 11's included, and needs a new probe.
- Rows that agree carry no field, so a model must infer from the absence that the edge's passages are the cited ones. That is the run 11 state, which probe-03 passed.
