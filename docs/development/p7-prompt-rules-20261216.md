# Phase 7 role prompts against their enforced rules (ADR-072, offline audit, 16 Dec 2026)

Branch `claude/p7-prompt-rules` from `cb26ec0`, unmerged, no validator or guard change.
No paid call, nothing pushed, nothing run on the Mac. Probe-02 evidence was read only
in the cloud container; no idea or case text is quoted here (IDs and rule texts only).

## 1. Why probe-02's prosecution failed

- Attempt 1 (`p7-batch-prosecution-v3`, items `p7-prosecutor-v4`): 6 schema errors, all
  `Gate D research needs a missing prior-art reference` (needs.py:93-94). Five gaps were
  D/COVERAGE, one D/ACCESS; four items also carried an input need.
- Named re-ask fell back to the generic "the response did not match the output schema":
  `native_value_error` unwraps only a single error (runtime/semantic/reask.py:245-256).
- Attempt 2: 5 errors of the same rule. It also changed one gap's gap_type COVERAGE→ACCESS,
  so the guard would have refused it anyway (VerdictDifference on the combination target).
- Root causes, all in the prompt, none in the validators:
  1. **Contradicted.** v4 invites Gate D twice: "research_gaps for material external
     evidence (Gates B/C or evidence-dependent D)" (prompts.py:27 at cb26ec0) and
     "A Gate D ACCESS basis may still name an unassessed source from the coverage
     exclusions" (prompts.py:109). The packet's display shows
     `GATE D EXTERNAL FACT BASES none`, so no valid Gate D gap existed.
  2. **Silent** on every Gate D requirement (list in section 2).
  3. Re-ask could not name the rule when several errors shared it.

## 2. Rule-by-rule audit (v4 prompt vs. enforced check)

Legend: S = stated, P = partly stated, X = silent, C = contradicted.

| Rule (output_rules id) | Enforced at | v4 | Notes |
|---|---|---|---|
| Scope on every record (scope) | roles.py `_validate_scope`; Challenge/Defense model validators; needs.py:115-125, :127-137, :171-184; counterfactual.py; gates.py | P | Stated for arguments, points, needs, gaps; silent for Gate D basis and counterfactual scope and for "target must be in the TARGET INDEX". |
| need/gap ID lists (need-gap-ids) | needs.py:540, :544, :376; across answers needs.py:627-634 (artifact_proposed_needs, used by the store) | P | Order and exactness stated; uniqueness silent; **silent: an ID that another role's answer uses for the same target with different content is rejected at the store** (probe-02's prosecution and defence used different ID styles, so it did not fire). v5 asks for IDs prefixed with role and full target_id. |
| Input need content (input-need) | needs.py:33-35 | P | "Gate A only" stated; "must name missing_input_fields or unresolved_structure" silent. |
| Gap links (gap-links) | needs.py:138-144, :561 | P | "Link only to displayed arguments and comparisons" stated; own-target and no-repeat silent. |
| **Gap gate (gap-gate)** | needs.py:93-94, :145-147, :155-166, :168-169, :170-192, :193-237; store phase7_store.py:977-980 | **C** | Invites D (above). Silent on: reference required (:93), basis only with D (:146-147), Gate A must be clean (:155-166), typed basis required (:168), profile digest/contribution (:185-187), basis must equal request refs (:188-192), fact-type/gap-type pairing and Phase 6 proof (:193-237), and the store's terminal "Gate D + input need on the same target" (phase7_store.py:977-980). |
| Citations (citations) | roles.py `_validate_citations` | P | comparison_ids = classification IDs stated; sources/versions/passages/relations must belong to a cited comparison, "no comparison cited ⇒ all empty", uniqueness: silent (except for comparisons=NONE targets). |
| comparisons=NONE target (no-comparison-target) | roles.py ADR-065 branch; citation, judge-basis and counterfactual checks | S | Stated by ADR-065 for all four roles. v5 keeps it for all four, with gate B for such targets (a gate C gap there passes every check, but C means a comparison stays unresolved). |
| One DIRECT = one comparison (direct-challenge) | roles.py | S | |
| Unique argument/defense IDs (case-ids) | roles.py model validators | X | |
| prompt_version (case-version) | roles.py `_method_version_ok` | S | |
| One case per selected target (case-targets) | batch_prompts.py; phase7_model_adapter.py:174 | S | Batch suffix. |
| Rebuttal links (rebuttal-links) | roles.py `validate_rebuttal_case` | X | Non-empty, unique, equal to the dispute's arguments: all silent. |
| Rebuttal "may only be UNRESOLVED" | none | stated, **not enforced** | RebuttalCase has no effect/disposition field; v5 drops the sentence. |
| Judge groups (judge-groups) | judge.py:280-, gates.py | S | |
| Judge basis IDs (judge-basis) | judge.py; gates.py | S | |
| Judge gate states (judge-gates) | gates.py | X | DIRECT_ESTABLISHED / SUBSTANTIALLY_REPRODUCED / NOT_APPLICABLE_TO_DIRECT need a Phase 6 chain. |
| Judge counterfactual (judge-counterfactual) | counterfactual.py | P | Only "nearest_comparison_id also in phase6_basis_ids" stated. |

## 3. What the branch adds

- `adjudication/output_rules.py`: 16 rules, each with its prompt sentence and the exact
  validator messages that enforce it; 35 PHASE7_MESSAGES listed as not model-facing.
- v5 prompts (`p7-prosecutor-v5`, `p7-defender-v5`, `p7-rebuttal-v5`,
  `p7-judge-rubric-v5`): role text + evidence conduct (without the Gate D invitation)
  + display legend + numbered rules for that role. New batch methods
  `p7-batch-prosecution-v4` / `p7-batch-defense-v4`. The compact set now points at
  them; same rule set `p7-validators-v2`; v4/batch-v3 stay registered for reverification.
  Default set (no projection) unchanged, byte for byte.
- Gate D rule as stated (prosecution, defense, rebuttal, judge): B for coverage/terminology
  /adjacent/patent/product/software, C when a comparison of the target stays unresolved
  (gate B only on comparisons=NONE targets); D only when the
  GATE D line lists a basis, copied exactly, reference = its source_version_id (else
  source_id), links = its comparison_ids, gap_type paired with the fact type; "none" ⇒ no D;
  B/C ⇒ external_fact_basis null; a target with an input need has no D.
- Re-ask: when every error is the same exact PHASE7 message, it is named
  (`shared_value_error`). For the new batch methods only, attempt 2 also says what to
  keep (target, effect/disposition and cited comparisons, need target and gate, gap target,
  gap_type, requesting_stage) and what may be repaired (gate, basis, reference, links, ID
  lists). Older batch methods keep exact attempt-2 bytes (stored attempts are hash-bound).
  The rule is persisted at creation, so changing how it is derived cannot break old records.
- Test `tests/unit/adjudication/test_output_rules.py` (13 tests): every PHASE7 message is
  in exactly one rule or the not-model-facing list; every `raise ValueError("…")` literal in
  the validator modules is classified; every stated message is still raised; each v5 prompt
  holds exactly its role's rules; v5 drops the Gate D invitation; v5 records keep the
  ADR-065 rules; only batch-v4 adds the keep sentence. A new validator message without a
  stated rule fails this test.

## 4. Probe-02 answer, minimally repaired

- Repair: material_gate D→B on all 6 gaps, nothing else. Passes the schema and
  `validate_role_batch_response` under its own method (batch-v3) and, restated as v5,
  under batch-v4. No Gate D remains, so the store's Gate D + input need check cannot fire.
- Retry guard: **accepts** the repair (it compares only gap target, gap_type and stage,
  never material_gate). It **rejects** the real attempt 2 (COVERAGE→ACCESS).
- New derivation names the rule for both saved attempts (6 and 5 identical errors).
- Defence answer: valid as saved.

## 5. Size, digests, re-probe

- Offline render on the branch (no credential, no network): packet digest unchanged
  `4b5e4a260165da1ed0f8973423248b416cd89657a145e7fb5e31d2155f6b9c01`.
  - prosecution request 248,060 bytes, sha256 `148f05100eea5e126094a13f6f5b8d407a124fd9dd071f2fd838397dac97e31d`
    (probe-02 sent 246,579; +1,481 bytes, about +350 tokens)
  - defence request 247,153 bytes, sha256 `15653f9020341468acb84165be9c173b77f0671065d4c4943d66976f88721e7f`
    (probe-02 sent 245,808; +1,345 bytes)
  - Instruction length: prosecution 2,972 → 4,590 characters (defence 4,445, rebuttal 4,164, judge 4,778).
  - Cost change per call well under 0.1 US cent; probe-02's 3 calls cost 0.2045 dollars.
- A re-probe needs: the branch merged on the Mac; a new owner card and approval record
  (new probe_permission; the record pins packet digest and method set, both unchanged,
  and prior_actual_calls, which has moved); same hard cap of 6 calls and 0.60 dollars.
  Expected calls: 2 first passes, plus 1 retry per rejected role.

## 6. Risks found but not changed (no validator or guard change allowed)

1. Store check "Gate A clarification prevents external Gate D research"
   (phase7_store.py:977-980) is terminal, not re-askable; v5 states the rule.
2. 14 judge-reachable messages (counterfactual.py, gates.py, "Input need ID conflicts",
   "Input need differs from gate target") are not in PHASE7_MESSAGES, so a judge re-ask
   cannot name them. v5 states them; adding them to PHASE7_MESSAGES is a separate change.
3. `clarify_unproved_gate_d` (needs.py:370-389) silently turns a D gap that has a reference
   but no proved basis into an input need, which can then meet risk 1 on the same target.
4. `NO_JUDGE_RUBRIC_LABELS[p7-validators-v2]` stays "p7-judge-rubric-v4" by design, so a
   no-judge run on the v5 set is labelled with the v4 rubric. Keying it by method set or a
   new rule-set id would be a registry change.
5. Rebuttal and judge rules are untested live; the probe covers first passes only.

## 7. Checks run on the branch

See SHA256SUMS and the build-thread message for the test results of this delivery.
