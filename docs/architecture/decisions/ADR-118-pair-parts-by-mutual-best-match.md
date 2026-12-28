# ADR-118: Pair the two readings' parts by mutual best match (selector part-scope-v2)

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmFMspJyVJpyJDXxQcamXjo5, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmFhMALWK5RTVS9V2jJeQEgX at 2026-12-28T23:00:15Z, option "Yes, adopt the rules, then run"; merged squashed on main. Earlier: Built at 0 paid calls on the build thread's request after run 17 stopped. NOT approved: selecting `part-scope-v2` in a run, and merging, need the owner's own card.
- Branch: `claude/v10-alignment-mutual-best`, one commit on main 2784c68.
- Amends: ADR-114 (a new selector value only; every part-scope rule is unchanged). ADR-115 (the report adds one list for this selector).
- Date: 28 December 2026.
- Superseded in part: under `part-scope-v3`, ADR-120 (call-confirmed pairing) replaces this ADR's acceptance, drop and veto rules. The wording notes and report lines stay. `part-scope-v2` is unchanged.

## Context

Run 17 (job dc732bba…, 28 Dec 2026) stopped at the finish check: 15 targets against 8. Its alignment had 12 UNRESOLVED pairs, and every one came from the deterministic `mcu/alignment.py` (0-call replay on the saved answers; the original rule reproduces the saved alignment exactly):

- `_compare` makes a pair UNRESOLVED whenever the two readings' five free-text fields differ after case and space folding: mechanism, purpose, object, effect and context. Two independent readings almost never word them alike. In run 17 one reading left two mechanisms empty, and another was worded differently.
- Any two candidates that share an excerpt or a feature concept form a pair, so cross pairs appear (a relay with a timer, every part with a whole-architecture candidate). The filter that drops them needs one EQUIVALENT match on each side, and there were none.
- The alignment call mapped exactly the true pairs, but `_consistent_mapping` refuses any mapping unless the five fields are equal.

The reference plan then kept a part split in two, and the review failed five tests on it.

## Decision

1. **Selector.** `decomposition_scope` gains `part-scope-v2`: every `part-scope-v1` rule plus the alignment rule `mutual-best-v1`. `part-scope-v1` and `original` are unchanged byte for byte. The kit's default stays `part-scope-v1`, so an approval record must name `part-scope-v2`. `UnderstandingComponents` refuses `mutual-best-v1` without part scope.
2. **Mutual best match** (`apply_mutual_best`, after the unchanged alignment call and its unchanged checks). It re-judges only what the free-text rule left unresolved:
   - **Original judgements are untouched.** No pair the original rule judged other than UNRESOLVED is ever changed or dropped.
   - **Settled parts.** A part in an original EQUIVALENT or DISTINCT pair (all five fields equal) is settled and never re-paired. An OVERLAPPING or SUBSUMES pair settles nothing, because one shared excerpt or concept is enough for it, as a whole-architecture part has with every part (second review, M1).
   - **Only pairs the original rule formed.** A candidate is a pair that the original rule formed and judged UNRESOLVED only because the free text differed, between two unsettled parts. No new pair is ever created.
   - **Score.** It is symmetric: 2 per excerpt both parts quote exactly, 1 per pair of different excerpts where one holds the other, and 1 per shared feature concept. Labels never count.
   - **Accepted pair.** Each part must be the other's single best match among all its original pairs, of any relation; any tie pairs nothing. The call must also have mapped neither part to any other part (partners are compared as sets, so the order of mappings never matters).
   - **Relation of an accepted pair.** It comes from features and links alone, by the original rules without the free-text comparison. Each field worded apart becomes a fixed note keeping both wordings: "Worded differently (how it works): A: …; B: …".
   - **Dropped pairs.** An UNRESOLVED pair is dropped only when the call did not map it and each of its two parts has a partner that beats it on the score AND on shared feature concepts. A partner is a settled pair, an accepted pair, or an original OVERLAPPING or SUBSUMES pair that is the mutual single best match of its two parts. A pair that shares as many concepts as a part's partner is kept as a disagreement, because excerpts alone must never decide which pairing is real (third review, M1). Every other pair stays exactly as the original rule judged it.
3. **Shown to the reader.** For `part-scope-v2` runs the report adds "Parts the two readings described differently", read from the run's `mcu_alignment.json` beside the ADR-115 background list.
   - Each accepted pair with wording notes is listed with what was done in plain words: the same part (EQUIVALENT); related but not the same part (SUBSUMES, OVERLAPPING); or an open disagreement (DISTINCT).
   - "none" when there is no such pair. "Could not be read" when the alignment record is unreadable, and that never touches the background list.
   - If the ADR-115 records themselves cannot be read, the report says the background list could not be read and leaves this section out, because the run's scope is then unknown.
   - Other runs get no new bytes.

## Consequences

0-call replays on saved answers, original rule against `mutual-best-v1` (the original rule reproduces each saved alignment exactly):
- **Run 17:** 12 UNRESOLVED became 10. The timer and lamp were paired, each with a mechanism wording note. No cross pair is dropped: none is beaten on both the score and shared concepts by each part's partner. Left unresolved:
  - 4 pairs with B's whole-architecture candidate (S2, on its own ref, addresses it);
  - 4 cross pairs that share as many feature concepts as a part's own partner;
  - the switch and its pair with B's timer, which quotes the switch sentence too (a tie).
- **Runs 15 and 16:** unchanged. Run 15 has no UNRESOLVED pair; none of run 16's 4 UNRESOLVED pairs is accepted, and none is dropped.
- **This morning's test:** no reading B, so no alignment.

No call, prompt, validator, store or limit change. The alignment call's request is unchanged, because it still lists the original rule's UNRESOLVED pairs.

**Residual risk.**
- (a) A mutual best match can still pair two different parts that the original rule paired (a shared excerpt or concept) and that are each other's only best match. The plan step decides whether to merge them, and the wording notes show the reader both descriptions.
- (b) Strict ties leave some true pairs UNRESOLVED (the run 17 switch). Breaking a tie by the call's mapping is a possible later change, not made here.
- (c) The plan is a model call, so the target count after this change is a projection until a paid run.
- (d) An UNRESOLVED pair is dropped when each of its parts has a partner that shares more feature concepts, even if the two readings only named the same part's features differently. The original rule judged each partner's containment, but the dropped disagreement no longer reaches reconciliation.
- (e) Shared concepts are counted absolutely, so a part with many features can outweigh a tersely described one.
