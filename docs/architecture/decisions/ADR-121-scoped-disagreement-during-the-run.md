# ADR-121: The scoped disagreement rule during the run (selectable, off by default)

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmFMspJyVJpyJDXxQcamXjo5, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmFhMALWK5RTVS9V2jJeQEgX at 2026-12-28T23:00:15Z, option "Yes, adopt the rules, then run"; merged squashed on main. Earlier: Built at 0 paid calls on the build thread's request; NOT approved. Selecting it in any run needs the owner's own card.
- Branch: the stack ref `claude/v10-run18-stack-v3`, one commit after main 2784c68 + ADR-118 + ADR-119 + ADR-120 + ADR-117 + the ADR-117 correction.
- Amends: ADR-117 (which applied the scoped rule only to a frozen run, after the freeze), ADR-113 (finish floor, stricter only, under this rule).
- Date: 28 December 2026.

## Context

ADR-117 made Gate A's unresolved-decomposition check selectable: under `scoped-v1` a disagreement blocks only the targets it concerns. It was applied only after the freeze, by a marked re-adjudication of a frozen run. That route has two faults for a run meant to give verdicts:

1. The run's own report is always made under the default rule, so with any open item (for example the idea's own stated unknowns) every target is Undecided.
2. Where both roles agree on a target, a neutral review dispute opens only if Gate A is not INSUFFICIENT. A target the scoped rule frees therefore needs a neutral review the run never asked for, and the re-adjudication refuses as a whole.

## Decision

1. **A run setting, off by default.** `disagreement_scope` is `every-target` (default) or `scoped-v1`. Settings (`web/config.py`) allow `scoped-v1` only with `decomposition_scope` `part-scope-v3` and the finish check's maximum. The live-smoke kit takes `--disagreement-scope`; the approval record must name `disagreement_scope: "scoped-v1"` to select it (absent means every-target). `run-settings.json` names it with `disagreement_global_mode: "g0"`.
2. **The scope is sealed in the Phase 7 manifest.** `Phase7InputManifest` gains an optional `disagreement_scope`. The real slice (`application/vertical_slice.py`, `_live_disagreement_scope`) derives it with ADR-117's `derive_disagreement_scope` from the reconciliation and MCU version this run's reconciler just produced, the run's graph and its canonical idea, at `g0`, and writes it as `disagreement_scope.json`. It refuses if either source is missing or not bound to the graph.
3. **Unset means byte-identical.** The manifest leaves the key out of its serialization when unset, so every-target manifests, digests, packets and requests are unchanged (test).
4. **One place decides.** Gate A uses the packet's sealed scope when no scope is passed. Roles (`role_input_needs`), needs, `neutral_review_issues`, Gate D, the judges' facts and every store check call Gate A with the sealed packet, so the whole run, the freeze and every reload of the frozen run use the same rule. Neutral reviews therefore open during the run where the scoped rule frees a target. A re-adjudication scope passed over a sealed one is refused.
5. **Bound to the graph.** `check_scope_binding` (shared by the manifest validator and Gate A) refuses a scope that is not this graph's: digest, items in order, stated unknowns only from the sealed idea's own unknowns, ids only where the reach takes them, part ids non-empty and of the graph, combination ids exactly those the item's text names. It cannot tell a part item from a global one by itself (the reconciliation is not sealed): the live path derives the scope in the same process from the reconciliation that made the graph, so it is trusted there, and nowhere else is a scope sealed. A research escalation may not drop, add or change it (store check). A live scope must be `g0`; `g1` and `g2` cannot be sealed.
6. **The frozen record names the rule.** The sealed manifest holds the scope; every Gate A id of the run includes its digest (ADR-117); run-settings.json and the job summary name it.
7. **The report names the rule before any finding** (a scoped run whose reader report cannot be written fails rather than finish without it; an unreadable list still names the rule) ("How open questions were counted: ... rule scoped-v1, ADR-121, not every part as in the default rule") and lists every open item with what it held back: not counted (a stated unknown), only these parts and the combinations with them, only this combination, or every part (names no part). The list is read from `disagreement_scope.json` and checked against the run's graph and idea; if it cannot be read the rule is still named and the list says so.
8. **Stricter finish floor.** Under this rule ADR-113's floor counts the judges' two calls for every target, not two in three (a freed agreed target can open a neutral review). Stricter only.

## Consequences

- Default runs: no byte changes (manifest test; the rule is off unless named in settings, overlay and record).
- A run under this rule can give a verdict on a target that no part-tied or global item reaches, if every other blocker clears (mechanism, combination links, role or judge input needs, judge stability).
- The neutral review path has (almost certainly) never run live: every live Gate A so far was blocked. It is covered by fixture tests, and a scoped full Phase 7 run freezes in the integration test, but its first live use is new ground.
- Cost: each neutral review dispute is two judge calls. At 8 targets all judged the floor is 50 (was 46), about 61 calls with the 11 before the check.
- The roles' and judges' prompts show the sealed scope among the other manifest fields (its items and reaches; a few hundred characters per item), so scoped requests differ from every-target ones by that block as well as by the gate results.
- The full report (report.md, report.json) and evidence.md do not name the rule; summary.md, the sealed manifest, the gate ids and run-settings.json do.
- Residual risks: (a) ADR-117's: exact-text tracing; a model-written note worded exactly like a pair, test or combination text is merged with it by reconciliation. (b) The report's list is read from the job folder file, checked against the job's graph and idea, not from the frozen store; the frozen packet holds the binding copy. (c) A global item (a plan or review note naming no part) still blocks every target.

## Review

Cloud adversarial review: CONFORMING WITH FINDINGS. M1 (a scoped run could finish without the rule named, if the reader report failed or the settings could not be read) fixed in assessment.py; m1 (part ids not checked) and m2 (store successor check) fixed; m3 (prompts show the scope) and m7 (evidence.md) stated above; m4 (an unknown rule value is not reachable through settings), m5 (environment overlay selects it without a record, as decomposition_scope; only the kit checks records) and m6 (serialization schema is a generic object, unused) stand.

## Tests

`tests/unit/adjudication/test_live_disagreement_scope.py` (byte identity, sealed scope rules Gate A, same answer as the after-freeze route, global item blocks, no second scope, g0 only, binding refusals, stricter floor, missing reconciliation refused, report lines); `tests/unit/web/test_part_scope_kit.py::test_the_scoped_disagreement_rule_is_named_and_needs_part_scope_v3`; `tests/integration/test_phase7_slice.py::test_real_phase7_runs_and_freezes_under_a_sealed_disagreement_scope`.
