# ADR-088: A passage no comparison cites is shown without its ID

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmJYgJyGRpmhffaKpMVWykfx answered 2026-12-19T01:01:06Z ("Done, adopt both and try again": a retry returns only the corrected list, and a passage that may not be cited is shown without an ID; then up to 24 calls, at most 2 dollars, normal price). Independent Mac review 19 Dec of 9c44c39: CONFORMING WITH FINDINGS (minor: production code does not assert the real ID is gone after aliasing, only the fidelity test does; alias numbers are per render). Run 11 renders byte-identically (4b5e4a26...9c01, 2f6989d2...2a1e, 011888167e...5476). Display version stays compact-role-display-v1; run 15's earlier digests are superseded. Merged into main (merges 016e726, 32dd69d, 393f077, 3f5ea42, 886a79d; ADR-085 and ADR-086 not merged). Earlier history: Needs the owner's card. Independent review 19 Dec: CONFORMING WITH FINDINGS (substring replace, test gaps, ADR wording; all fixed). Branch `claude/p7-uncited-passage-alias` on 376b1e7 (ADR-080, ADR-081 and the continuation tool).
- Date: 19 December 2026
- Follows: ADR-076, ADR-079 and ADR-081.

## Context

Run 15 stopped in Phase 7 on 17 Dec, and the continuation stopped at the same place on 18 Dec 23:35 UTC. In both, prosecution and defence cited passage pass_8c8843bc… under comparison cls_5aa1a7af…. That comparison's verifier cited no passage (the ADR-076 shape), so `roles.py:322-323` allows no passage under it.

The display already said so twice. ADR-079 marks the passage NOT CITABLE in PASSAGES, and ADR-081 adds `"cited_passage_ids":[]` to the comparison row. The model cited it anyway, in 3 of 3 live whole-answer attempts. The row still showed the ID five times (the edge's, the mapping's and three matching dimensions' `passage_ids`), plus once in the relation row and once in the passage row. A statement next to a citable-looking ID did not stop the citation.

## Decision

`compact_display.py` replaces every occurrence of the ID of a passage that no comparison cites with a fixed alias, `NOT-CITABLE-PASSAGE-<n>`, numbered in the order the passages are shown. The passage's text, locator and NOT CITABLE mark stay; only its ID is gone. A role that never sees the ID cannot copy it.

- Which passages: exactly those ADR-079 marks NOT CITABLE: shown passages (mapper bundle passages and passage copies) absent from every comparison's `cited_passages`.
- Only whole IDs are replaced (a longer token containing the ID is kept), in the order PASSAGES shows them; a passage copy carries its passage's alias.
- The alias is not a packet ID. If a model cites it, `roles.py` refuses it as an unknown ID, and ADR-080's note names it by position ("entries … that are not packet passage IDs"). ADR-087 (patch-style re-ask, its own Proposed branch, not on this base) would accept an empty list there.
- No step may cite a mapper-only passage. Roles, rebuttals and judges (`judge.py:308-316`, `reask_guard.judge_basis_ids`, `gates.py`) all allow only cited passages, so no permitted citation is lost. Reports and gates read the packet, not the display.

There is no change to any prompt, rule text, validator, guard, limit or stored identity. Existing stored request bodies are not rewritten; new renders must be made on the merged tip.

## Version and digests

The display keeps `compact-role-display-v1`, on the ADR-079 and ADR-081 argument.
- Run 11 packet: every passage is cited, so nothing is aliased. Display digest stays 2c85266c… (`test_adr079_run11_display_is_unchanged`), and the probe-03 digests stay unchanged.
- Run 15 packet (cabdb2ba…685f): display digest goes from 966c0fe7… (221,063 characters) to ad03297a…e198 (220,727 characters). The only difference is pass_8c8843bc… → NOT-CITABLE-PASSAGE-1, 7 times (checked by replacing the ID in the old text, which gives the new text byte for byte).
- The continuation render's first-pass pins change: on this branch, prosecution d3ce3ef3…35c3 and defence 6e51c7b5…221a (were eb0c3bbd…fc67 and 079e7fac…cd37). Both first passes are still ACCEPTED and the render still stops at the 2 rebuttal requests. A request body rendered before this change no longer matches, so the render must be re-run on the merged tip before a paid step.

## Other structural cues considered

- Drop the mapper passage from the comparison row's edge and mapping lists. That removes 5 of 7 occurrences, but the PASSAGES row still carries a citable-looking ID.
- Move uncited passages to their own section. That changes the section order, and so run 11's bytes if any packet has one.
- A per-target "citable passages" whitelist in the target index. That changes run 11's bytes and every probe digest.
- One line in the v5 citations rule. That changes every digest and needs a new probe.

The alias is the smallest change that takes the ID away, and run 11 is unchanged. It can be combined later with the rule line.

## Limits

- A model can still put an ID-like string in the list (the alias or an invented ID). The role rule rejects it and the re-ask names it.
- A passage text that happens to contain the alias string, or the whole uncited ID, is shown with it aliased too. No stored passage does.
- A passage ID that appears only in an edge or relation row and never as a shown passage is neither marked (ADR-079) nor aliased. No such ID appears in run 15's display (all 5 passage IDs shown have a PASSAGES row).
- If a model cites the real ID (only possible from a body rendered before this change), ADR-080's note prints it back, because the packet holds it. Treating uncited packet IDs as unknown there would change ADR-080's items and needs its own decision.
- The fidelity tests check every value after mapping the aliases back (`render_view`), and the alias itself is checked in `test_compact_display.py`.

## Review fixes (19 Dec, Mac)

- The fail-closed check after rendering (`_check_uncited_ids_hidden`, follow-up d7150a0d) computed its uncited set from the typed packet's bundle passages, while the renderer aliases the IDs in its own `_passages_seen` minus its cited set. The check now reads both: the typed-packet set and the set the renderer actually aliased (`_render_aliased` returns it to `render_compact_display`). An ID either side counts as uncited is refused if it still appears as a whole token. `test_adr088_renderer_aliases_exactly_the_packet_uncited_set` pins that the two sets are equal on run 11 (empty) and on a typed packet with one uncited passage; two further tests check that the renderer's set reaches the check and is enforced. Since the renderer replaces every ID it aliased, adding its set refuses nothing a run accepted before; the display bytes and digests are unchanged.
- The unused `_render` wrapper is removed (production now calls `_render_aliased`).
