# ADR-072: State every enforced Phase 7 output rule in the role prompts

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmSWwnX4cQt6Uv7d6S1wfFuw answered 2026-12-16T14:17:00Z: "Done, and yes to the test calls" (the Mac reviews the fix; if it passes, the new instructions are adopted and up to 6 test calls, at most 60 cents, run, then run 12 if both answers are accepted). Independent review on the Mac: CONFORMING. Render on the Mac: packet digest 4b5e4a26...9c01 unchanged; prosecution request 248,435 bytes sha256 2f6989d2..., defence 247,528 bytes sha256 011888167e.... Merged into main as f02afb7.
- Method set name: compact-role-display-v1 names the display projection, which is unchanged. Its current methods advanced on 16 Dec 2026 from p7-*-v4 and p7-batch-*-v3 to p7-*-v5 and p7-batch-*-v4. Probe-01 and probe-02 evidence under this set name used v4.
- Follow-ups after run 12 (review findings 2-5): rule naming for rebuttal and judge re-asks; the two store checks the prompts do not state (phase7_store.py:960, :977-980); the NO_JUDGE_RUBRIC_LABELS v2 label.
- Date: 16 December 2026
- Development note: [p7-prompt-rules-20261216](../../development/p7-prompt-rules-20261216.md)
- Amends: the ADR-065 method set `compact-role-display-v1` (its current methods move from v4 / batch-v3 to v5 / batch-v4) and the ADR-056 named batch re-ask (`named-rule-v1`).
- Scope: Phase 7 role instructions, response-model defaults, the method registry, the named batch re-ask text. No validator, retry guard or store change.

## Context

The paid probe of 16 December (probe-02, run 11's packet, `p7-batch-prosecution-v3`) lost the prosecution first pass twice to `Gate D research needs a missing prior-art reference` (`adjudication/needs.py:93-94`). Every one of the six items asked for Gate D research with no reference. The v4 prompt invited exactly that: "research_gaps for material external evidence (Gates B/C or evidence-dependent D)" and "A Gate D ACCESS basis may still name an unassessed source from the coverage exclusions" (`adjudication/prompts.py:27`, `:109` at `cb26ec0`), while the packet's display read `GATE D EXTERNAL FACT BASES none`. The prompt stated none of the eleven Gate D checks (`needs.py:93-237`, `evidence/graph/phase7_store.py:977-980`). The named re-ask then said only "the response did not match the output schema", because it names a rule only when the validation error holds a single error (`runtime/semantic/reask.py:245-256`).

An audit of every check a role answer meets (schemas, `needs.py`, `roles.py` citations, ADR-065, the judge, counterfactual and gate checks, the store) found the prompts stated some rules, were silent on many and contradicted one. The table is in the development note.

## Decision

1. **One list of output rules.** `adjudication/output_rules.py` holds 16 rules. Each pairs one instruction sentence with the exact validator messages that enforce it and names the roles it applies to. Messages no role answer can trigger are listed as not model-facing.
2. **New role versions** `p7-prosecutor-v5`, `p7-defender-v5`, `p7-rebuttal-v5`, `p7-judge-rubric-v5` and batch methods `p7-batch-prosecution-v4`, `p7-batch-defense-v4`. Each instruction is: the role text, the evidence conduct of v4 without the Gate D invitation, the compact display legend, and the numbered rules of that role. They become current in `compact-role-display-v1` only, on the same rule set `p7-validators-v2`. v4 and batch-v3 stay registered, so frozen records reverify. The default method set and its request bytes do not change.
3. **Gate D, stated.** Gate B for evidence that may exist but was not found or searched; C when a comparison of the target stays unresolved; D only when the GATE D EXTERNAL FACT BASES line lists a basis for the target, copied exactly, with reference, links and gap type derived from it; "none" means no D; B and C carry no basis; a target with an input need has no D. On a comparisons=NONE target, gaps are gate B unless that line lists a basis for it. (Copying the basis exactly is stricter than the check, which also accepts the mechanism or a feature as contribution; stricter is safe.)
4. **IDs unique across answers.** Need and gap IDs are joined across every committed prosecution, defense, rebuttal and judge answer of a target (`needs.py:603-636`); a reused ID with different content is rejected after commit. v5 asks for IDs that begin with the answer's stage and role (prosecution, defense, rebuttal-prosecutor, rebuttal-defender, or judge plus the label and argument_id of the first entry in `blinded_arguments`, which differ between the two counterbalanced orders because the adapter lists the same A and B in the run's order, `phase7_model_adapter.py:463-466`) and then the full target_id. That separates the first passes, the two rebuttals and the two counterbalanced judge orders. Two judge runs in the same order (an alternate-model comparison) can still produce the same prefix; their IDs then clash only if their content differs. IDs have no length or pattern limit, and the retry guard never compares them.
5. **Named re-ask.** For batch-v4 only, when every error of a schema rejection is the same exact `PHASE7_MESSAGES` constant, that constant is named (`shared_value_error`); older batch methods keep their previous derivation, for new attempts too. The rule is persisted on attempt 2 and never re-derived, so this changes no stored record. For batch-v4, attempt 2 also says what must stay (case target, finding effect or disposition and cited comparisons, need target and gate, gap target, gap_type and requesting_stage, which are the facts `reask_guard.batch_guard` compares) and what may be repaired (gate, basis, reference, links, ID lists). Older batch methods keep their attempt-2 bytes, which stored attempts bind by request hash.
6. **A test keeps the list in step.** `tests/unit/adjudication/test_output_rules.py` fails when a `PHASE7_MESSAGES` constant or a `raise ValueError("...")` literal of the validator modules is neither stated nor listed as not model-facing, when a stated message is no longer raised (validators, or the Phase 7 store for its one stated check), or when a v5 prompt does not hold exactly the rules of its role. Which roles can reach a message is assigned by reading the code; the test does not prove reachability. ADR-065's key rejections are tested under both v4 and v5.

**Judge rules corrected after review.** A judge counterfactual with a null nearest_comparison_id is always rejected (`judge.py:328`), so v5 says a target with no comparison gets no counterfactual. The Gate C and Gate D states that need a Phase 6 chain are stated with the actual eligibility of `gates.evaluate_gate_c` (decisive, SUPPORTED, COMPLETE context, PREDATES_CUTOFF, cited passages, authorized relation).

## Not decided here (left as they are)

- Rebuttal and judge retries use the fixed recovery text, bound by `adjudication/execution.py:149`. They do not name rules. Naming them needs a recorded-rule binding like ADR-056's batch amendment and the 14 judge messages added to `PHASE7_MESSAGES` (about one day, five source files).
- The store refuses a Gate D gap on a target where any committed answer has an input need (`phase7_store.py:977-980`), and the refusal is terminal. v5 prevents it within one answer. Two independent roles can still meet it when the display lists a basis for that target and the other role asks for clarification. Changing that is a store decision.
- `NO_JUDGE_RUBRIC_LABELS["p7-validators-v2"]` stays `p7-judge-rubric-v4` by design, so a run with no judge call on the v5 set carries the v4 label.

## Consequences

- Each role request grows by about 1,700 to 1,900 bytes (about 450 tokens); cost per call rises by well under 0.1 US cent.
- A model that follows the rules can no longer be sent toward a Gate D gap that the packet cannot support.
- Run 11's packet digest is unchanged; the probe's request digests change, so a re-probe needs a new owner approval record.
- If rejected: point the compact set back at v4 / batch-v3 and remove the v5 entries, `output_rules.py`, `shared_value_error` and the keep sentence. No stored record depends on them.

## Amendment (18 Dec 2026, Proposed, ADR-087)

A third value of the batch recovery selector, `patch-v1`, behaves as `named-rule-v1` except for attempt 2 under the role passage rule, which becomes a patch attempt (ADR-087). `named-rule-v1` stays the reference profile's value.
