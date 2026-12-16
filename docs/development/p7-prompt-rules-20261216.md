# Phase 7 role prompts against their enforced rules (ADR-072, offline audit, 16 Dec 2026)

Built on `claude/p7-prompt-rules` (from `cb26ec0`, unmerged).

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
  - prosecution request 248,435 bytes, sha256 `2f6989d2608c7d90ac14e37bea426f5159249c23516151f6b4d83c9a7bc42a1e`
    (probe-02 sent 246,579; +1,856 bytes, about +450 tokens)
  - defence request 247,528 bytes, sha256 `011888167e08af3cf39d76d67f2fccfc7ab76e1c47b97ba4c3d6976b7c805476`
    (probe-02 sent 245,808; +1,720 bytes)
  - Instruction length: prosecution 2,972 → 4,828 characters (defence 4,683, rebuttal 4,404, judge 5,555).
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

## 7. Answers to the build thread's review points

1. Governance: ADR-072 (Proposed) and a status.yaml entry (PROPOSED_NOT_ACCEPTED, owner
   card required) are on the branch. Note: status.yaml did not parse as YAML already at
   cb26ec0 (line 8, an unquoted ": " in the long source line); the new entry parses.
2. IDs: need_id and request_id are plain str, no length or pattern check anywhere, and
   SQLite does not enforce String(n). The retry guard compares need (target, gate) and gap
   (target, gap_type, stage), never IDs. Tested with 8d2b, a longest run 11 target_id.
   After review the prefix names stage and role (rebuttal-prosecutor, rebuttal-defender,
   judge plus the label and argument_id of the first entry in blinded_arguments, which
   differ between the two counterbalanced orders), because all answers of a target are
   joined (needs.py:603-636). Residual: two judge runs in the same order (alternate
   model) can share a prefix; they clash only if their content differs.
3. A gate C gap with no linked comparison on a comparisons=NONE target passes every check
   (tested). v5 still says gate B there (C means a comparison stays unresolved), unless
   the GATE D line lists a basis for that target.
4. Nothing ADR-065 asked of rebuttal or judge is lost: no-comparison-target now applies
   to all four roles (rebuttal cites nothing for such a target; judge puts none of its
   IDs in phase6_basis_ids and gives no counterfactual). The v4 rebuttal sentence "may
   only be UNRESOLVED" was never enforceable (no field) and is dropped.
5. A v5-compliant answer cannot reach clarify_unproved_gate_d's conversion: the GATE D
   line lists only bases that already pass validate_research_gap_request
   (needs.py:240-327), so a copied basis validates. The terminal store check can still be
   met across roles: one role's input need plus another role's valid Gate D gap on a
   target with a listed basis. Fixing that is a store decision.
6. Only batches name rules. Rebuttal and judge retries append the fixed recovery text,
   bound by adjudication/execution.py:149. Naming there needs a recorded-rule binding
   like ADR-056's batch amendment plus the 14 judge messages in PHASE7_MESSAGES: about one
   day, five source files, an ADR amendment.
7. Independent review: see section 8.

## 8. Independent review

- Review 1 (fresh agent, range cb26ec0..23fd47a): CHANGES REQUIRED, 2 major, 6 minor,
  3 nits. Major: the judge counterfactual rule allowed a null nearest comparison, which
  judge.py:328 always rejects; the role+target ID prefix made judge and rebuttal IDs
  collide deterministically. All fixed in 720b593.
- Review 2 (fresh agent, 23fd47a..720b593): CHANGES REQUIRED on one point, judge IDs
  still collided because the adapter keeps Argument A fixed and only changes listing
  order; plus two wording points on Gate C/D eligibility. Fixed in d1b9db7 (prefix by
  the first listed label and its ID; NOT_APPLICABLE_TO_DIRECT needs gate C
  DIRECT_ESTABLISHED or null; partial state needs no decisive comparison).
- Both reviews confirmed: no change to validators, reask_guard.py, phase7_store.py or
  phase7_batch_store.py; default set bytes unchanged; v4/batch-v3 still reverify;
  not-model-facing classification correct. The last fix was not re-reviewed a third time.
