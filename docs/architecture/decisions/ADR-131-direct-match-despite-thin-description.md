# ADR-131: A full direct match can stand when only the idea-wide sufficiency check fails

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1Fhm2Wy28mZQykR2W52n1eMEw1, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmQ4fjy4uaNPzBGkZwf969qU: Tanatswa, 31 Dec 2026 20:55 UTC, option "Yes, merge and run the test"; merged on main by fast-forward to d5250839. Earlier: Built at 0 paid calls on the owner's answer to the research review (29 Dec 2026, 13:09 UTC), relayed by the build thread. The review's C4 accepted the asymmetric gate with three conditions: it comes with typed parts; every stated feature is shown in one source with the citation check passed; and the yardstick measures wrong "already exists". NOT approved for use or merge: it touches verdicts, so it needs the cloud's adversarial review, the Mac's review and the owner's card.
- Branch: `claude/v11-typed-parts`, one commit after ADR-130.
- Amends: Gate D and the verdict policy. Uses ADR-125's `verdict_rules`; rule name `direct-match-thin-description-v1`, refused without `typed-parts-v1`.
- Date: 29 December 2026.

## Context

When the Phase 2 check judges the whole description insufficient (Gate A's A1, missing field `phase2_sufficiency`), every target stays Undecided, even one that a verified source shows exactly as stated. On frozen run 15, two parts had a direct match (Gate C DIRECT_ESTABLISHED):

- One is a component relation whose match passed the citation check.
- The other is a two-word constraint matched to an unrelated paper.

The research asks for an asymmetric gate: thin detail may block "new", but should not block "already exists at the level stated". ADR-130 removes the second case, because a constraint is no longer a part.

## Decision

Rule `direct-match-thin-description-v1`, named in `verdict_rules` together with `typed-parts-v1`.

1. Gate D, under the rule, treats a target as a direct match (state NOT_APPLICABLE_TO_DIRECT, the chosen comparisons as nearest, limit `phase2_insufficient_direct_match_only`) when all of these hold:
   - Gate A's only missing field is `phase2_sufficiency`, and Gate A's own input need is the only need, so no part-level field is missing.
   - No graph disagreement reaches the target. Under the rule, Gate A keeps the mark `unresolved_graph_decomposition` on a part even beside a missing field (without the rule it is dropped there, as before).
   - The part's statement does not only restate the idea's framing (ADR-114's reading: constraint, benefit, context, evidence, unknown). ADR-130 keeps such a part in a few cases (a link names it, a combination needs it, nothing carries it); it never gets this verdict.
   - No role or judge proposed an input need for the target (A7 unchanged). `evaluate_gate_d` takes the target's proposed needs: the live Phase 7 finish and the store's freeze check pass them, so Gate D never reads "not applicable" beside an Undecided part.
   - Gate C is DIRECT_ESTABLISHED: one source, decisive, verification SUPPORTED, before the cut-off, every stated commitment supported.
   - Checked again here, not assumed: each chosen comparison names no missing element, relationship or configuration gap.
2. The policy opens only the "already exists at the claimed level" branch for such a target. It needs Gate D's limit, Gate A missing exactly `phase2_sufficiency`, the negative permission from Gate B, stable judges and the direct-negative chain.
   - The policy checks again, never trusting Gate D's mark: the framing test and that every chosen comparison shows every feature.
   - It never opens "potentially novel" or "strong evidence": those still need Gate A ready.
   - A forged limit on a target without a direct match gives nothing.
3. Refused (scope validator, settings, Phase 7 ports, kit): the rule without `typed-parts-v1`.

Without the rule every byte is unchanged.

## Effect (frozen run 15, 0 calls; full research rules plus both new rules, g0)

- mcu_ref_e1abbb43 goes from Undecided to "already exists at the claimed level".
- The other five stay Undecided:
  - mcu_ref_36a188ec is still held by its prosecution input need, and now keeps Gate D UNRESOLVED. On a fresh split, ADR-130 would make it an attribute.
  - The rest have no direct match.
- Nothing becomes "potentially novel".

## Review

Two adversarial rounds (cloud, 29 Dec); round 1's material findings fixed before the first commit, each with a test:

- beside the missing sufficiency field, Gate A dropped the mark of a disagreement reaching a part, so a disputed part could have stood;
- the premise "typed parts removes every bare constraint" does not hold (ADR-130 keeps some), so the framing test was added.

Minor findings left, stated here:

- The frozen re-adjudication path accepts both rules over a run whose parts were never typed. Its output is a separate marked record.
- The impact check's baseline Gate D (which disputes count as high impact) is built without the roles' needs, so under the rule it can show the thin mark where the final Gate D does not. Final verdicts are unaffected.
- Combination targets can take the rule too (the framing test applies to parts only); a combination needs every member's link or Rule 5's sentence and all its features shown, as before.
- The policy trusts that only Gate D under the rule writes the thin mark; it re-checks the framing test and the features but not the rule name, since a frozen re-adjudication passes its scope beside the packet.
- The framing test reads whole sentences only, so a reworded constraint passes it (on frozen run 15 the reconciled indoor part does; its role's input need still holds it).

The Mac's independent review (29 Dec) found ADR-131 conforming with one minor: the policy never saw a role's or judge's request, so the A7 refusal rested on Gate D alone (a request naming only the sufficiency field leaves Gate A's missing fields unchanged, and Gate D is evaluated without the requests where facts are gathered). Fixed as defence in depth: the policy now refuses the thin mark whenever Gate A carries `role_or_judge_input_clarification_required`, whatever Gate D was shown, with a test.

## Risks

- **It raises the rate of "already exists" verdicts.** The yardstick must measure wrong "already exists" (the review's third condition). The owner has set no acceptable rate yet.
- **The level stated may be too thin to be useful.** "Already exists" at a vague level is literally true and weak. The report keeps the Phase 2 limit and names the rule.
- **It rests on Gate C's precedent classification.** A wrong DIRECT_PRECEDENT classification becomes a wrong "already exists" where before it was hidden behind Undecided.

## Tests

`tests/unit/adjudication/test_direct_match_thin.py`:

- No change without the rule.
- A full direct match stands under it.
- A role need still blocks, and Gate D stays UNRESOLVED.
- Another missing field still blocks.
- A disagreement reaching the part still blocks.
- A part that only restates a constraint never gets it.
- A forged limit never opens a new verdict.
- Unstable judges block.
- Refused without typed parts (scope, kit, settings).
- A sufficient idea is unchanged.
