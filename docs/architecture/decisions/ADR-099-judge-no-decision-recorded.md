# ADR-099: A judge answer still refused after its one retry is recorded as "no judge decision"

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1Fhm3hhXkipNFeZCGySnheMq96 answered 2026-12-26T18:57:05Z ("Done, try a fourth time, all changes": judges only, up to 16 calls, at most 1.50 dollars; a retry fixes only the faulty field, differences are picked by number, and a judge answer still refused is recorded while the run goes on). Merged into main at 35bc9a6 (claude/v5-card 70da2b4e). Independent Mac review 26 Dec of 7b788117..05d2213c with ade584b4 and 6a9b59d8: CONFORMING WITH FINDINGS. Material, recorded (coordinator decision 26 Dec 19:46Z, not a stop): an unreadable first answer that was never retried is also recorded as no decision, and in that case the record (phase7_model_adapter.py:516/552) and the reader (reporting/reader.py no_decision_reason) wrongly say a retry was refused. Minor: when the retry fails on the same rule the sentence does not say a retry was made; no test for a refused field patch under record-v1 (rule=str(rule) would give "None"); no tests for an alternate judge, a target with one decided and one undecided dispute, the dispatched-budget count, the selector switches or the AppleDouble filter. 38 passed.
- Date: 19 December 2026
- Found by: the live run of 19 Dec. The first judge (target `mcu_comb_ab00fd9e`) gave a schema-invalid value; its one whole-answer retry was refused by the retry guard (`StepVerdictChanged`), and the whole run ended at the newest step with no verdict.
- Follows: ADR-078 (an unusable judge Gate D proposal is `judge_contribution_unresolved`), ADR-082 (an unproved Gate C claim is recorded, not used, and stated), ADR-086 (a verifier answer refused after its re-ask is recorded instead of ending the run), ADR-090 (how an unusable judge contribution reads in the order check).
- Rules table: [judge-rules-table.md](../judge-rules-table.md) lists every judge (and rebuttal) validator, schema and guard rule, its retry under each `phase7_step_recovery_note` value, and what follows a failed retry today and under this ADR.

## Context

A judge step makes at most two model calls (`Phase7ModelAdapter._run`). If the second answer is refused, or the first cannot be read, the adapter raises `Phase7ModelOutputError`, `run_neutral_judging` moves the run to FAILED, and no report is written. On the reference profile the retry guard pins the judge's verdict facts, so a retry that also repairs a slip near a verdict fact is refused even when the slip is in another field. One slip by one judge in one order ends a run that has already paid for every earlier step.

ADR-078 and ADR-082 already show the safe treatment of an unusable judge contribution: nothing is taken from it, the gates keep their Phase 6 baseline, the result can only be weaker, and the report says so. ADR-086 did the same for a verifier answer at Phase 6. This ADR does it for the whole judge answer.

## Decision

**Selector.** A new metadata value of the judge's model configuration, `phase7_judge_no_decision = record-v1` (`adjudication/judge_no_decision.py`). Absent, nothing changes: the adapter's requests, errors, execution records and audits are byte for byte as before under every `phase7_step_recovery_note` value (checked against the parent commit for generic-v1, named-rule-v1, named-items-v1 and patch-items-v1 on an accepted retry, the live shape and a twice-refused answer), and no stored run changes. Any other value is refused. The selector is read for the judge task only; the reference profile does not set it yet (owner decision).

**What is recorded.** Under record-v1 the adapter attaches a `JudgeRefusal` to its terminal error only when a model-output check refused the answer:
- `SCHEMA`: attempt 2 broke the output schema;
- `VALIDATOR`: the judge validator refused attempt 2 (only a `ValueError` raised while the validator reads the answer, never one from the provider or the configuration);
- `GUARD`: the retry guard refused attempt 2 (`StepVerdictChanged` or unreadable retry facts);
- `UNREADABLE`: attempt 1's verdict facts could not be read, so no retry was made;
- `PATCH`: under patch-items-v1, the list patch could not be read or applied.

It stores the first refusal rule and the final one (each an exact `PHASE7_MESSAGES` constant or a fixed phrase, never model text) and the request and response hashes of the refused attempts, as their call audits recorded them.

**What still ends the run.** Provider and transport failures (including ADR-060's unreadable provider answer, as in ADR-086), budget, spend and deadline stops, authority and integrity errors (configuration changed, audit missing, stored first answer differs from its audit, store refusals), and every rebuttal or first-pass refusal. A refusal that cannot be built exactly (an unexpected number of attempts, a rule that is not a fixed constant) is left off, so the run ends as before.

**The record.** `run_neutral_judging` writes a `JUDGE_NO_DECISION` artifact (`JudgeNoDecision`) for that dispute, order and configuration, then asks the next order as scheduled. It holds the `p7judge_` ID the judge run would have had (binding dispute, packet, arguments, order, configuration and rubric), the configuration artifact ID and the refusal. The store (`phase7_store.py`) checks it when written, at freeze and on every load: the bound ID, packet digest and arguments; a committed judge configuration of that target, model and rubric that selects record-v1; the fixed rules and attempt count; one run or one record per judge call, never both.

**What it can do: nothing.** A dispute holding a record gets no counterbalance comparison and no resolution. Its target is treated like a judge pair whose orders disagree (`MATERIAL_ORDER_INSTABILITY`):
- no judge witness reaches Gate C or Gate D, so both keep exactly what they would be with no judge at all;
- the verdict policy gives UNASSESSABLE with ABSTENTION only, whatever any other dispute of that target said;
- a judge run of the other order, if it was accepted, is kept (it was paid for) but not used. Its needs and gaps are still read, as for any judge (ADR-082's reasoning: dropping them could unblock a verdict).

This is the conservative reading of "missing judge in one order" asked for in ADR-090's discussion: never stronger than an uncertain judge (tested), and never order-stable.

**The freeze accepts it.** The freeze check accepts a dispute whose every judge configuration covers both orders with exactly one run or one record each, requires no comparison or resolution for it, and re-derives the target finding with the record's code. Every record must be used.

**The report states it.** The target finding carries one limiting factor per distinct refusal, `judge_no_decision: <first rule>` plus ` | retry: <final rule>` when they differ. The reader report gives it in plain words, as the part's main reason in the summary table and in the appendix: "The judge's answer for this part could not be used: the answer did not match the required answer format, and its one retry was refused because the retry changed the decision the first answer had given, which a retry may not do. No judge decision was used for this part, so it is left unassessed." Other rules are quoted as they are.

## Consequences

- One refused judge answer no longer ends the run under record-v1. That part is reported as unassessed, with the reason; the other parts get their verdicts.
- It can only weaken a part. Example (tested): on a target with a Phase 6 direct chain, an uncertain judge leaves NOT_NOVEL_AT_CLAIMED_LEVEL standing, while a no-decision gives UNASSESSABLE with the same Gate C and D states.
- One more paid call is made: the other order is still asked after a no-decision. Its answer cannot change the part.
- Stored runs: none changes. Existing kinds, IDs and bytes are untouched; the new kind exists only in runs whose judge configuration selects record-v1.
- Rebuttal refusals still end the run (the rules table lists them); extending this to rebuttals is a separate decision.
- The judge-gates refusal in the final gate pass (gates.py:768) still ends the run; that is ADR-078's case, not merged on this branch.

## Rejected alternatives

- **Treat a no-decision as "no judge" (Phase 6 baseline, stable).** It would keep a NOT_NOVEL verdict on a direct-chain target although a judge was asked and failed. Possible as an owner option; it is stronger than this ADR's reading.
- **Skip the other order after a no-decision.** Saves one call, but leaves the record of the run less complete and changes the dispatch schedule the budget check already counted. Possible as an owner option.
- **Release the guard, or allow a third call.** A guard or retry-budget change, with more cost, and the model may repeat the slip.
- **Record transport failures too.** A provider that is down is not a judge answer; ADR-086 drew the same line.

## Tests

- `tests/unit/adjudication/test_judge_no_decision.py` (12): the live shape carries a GUARD refusal with both attempts' hashes; the default selector attaches nothing and sends the same blocks; an accepted answer is unchanged; validator, schema and unreadable refusals are recordable; a transport failure, a provider `ValueError` and a prosecution refusal are not; selector values; fixed rules and code round trip; a part with a record must already be unassessable.
- `tests/integration/test_phase7_judge_no_decision.py` (4, slow list): the live shape freezes, the record holds the refused attempts' hashes, the frozen run reloads (store verifies on load), forged records are refused, and the reader report states the sentence in summary and appendix; no-decision is never stronger than an uncertain judge (same Gate C and D states, UNASSESSABLE, ABSTENTION only); a transport failure and the live shape without the selector still end the run with no record.

## Card sentences for the owner

- **If you choose this:** when a judge's answer for one part is still refused after its one retry, the run carries on and the report says plainly that the judge's answer for that part could not be used and why, and that part is left unassessed instead of the whole run ending with no report.
- **If you do not:** a single refused judge answer keeps ending the whole run, as it did on 19 December, and nothing about the other parts is reported.
