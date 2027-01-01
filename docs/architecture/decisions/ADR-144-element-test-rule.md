# ADR-144: The element test decides (research rule element-test-v1)

- Status: **Proposed**. Opt-in research verdict rule. It touches verdicts, so it needs the cloud's adversarial review, the Mac's independent review and the owner's card. NOT approved for use or merge.
- Built on the build thread's GO of 1 January 2027 ("GO for the rule: ADR-144, opt-in, Proposed, new ref on the chart ref, rulings 1 to 6 as they stand. Selecting the rule also selects the chart, and both refuse without typed parts"). It follows Tanatswa's decision 3a: the element-by-element test is the deciding path, and the debate keeps running beside it until the yardstick shows what the debate adds.
- Branch: `claude/v11-element-rule` on `claude/v11-element-chart` (ADR-143).
- Rule name: `element-test-v1`, named in `verdict_rules` (ADR-125) with the scoped rule; refused without `typed-parts-v1` (ADR-130) in every check: `DisagreementScope`, `AlphaSettings`, the port's settings, the kit's `_rules_conflict`, and the chart's selection.
- Date: 1 January 2027.

## Context

ADR-143 shows, per target, what each compared source shows element by element, read from Phase 6's own blinded support verification (0 calls). On frozen run 15 the chart agrees with Gate C on all six targets. Today every verdict still passes through the debate (roles, rebuttals, judges) and through Gates C and D, which take the judges' findings. The review of 29 December (sections 4.1, 4.5, 6, 7) and the element test note (`next-card/later/ELEMENT-TEST-NOTE.md`, rulings 1 to 8) ask for a fixed rule from the chart to the verdict.

## Decision

Under `element-test-v1`, the verdict of each target is read from the element chart (`adjudication/element_test.py`, `rule_chart` and `element_decision`). The rule reads ADR-143's chart with one column a source (H2) and decides on **counted columns only** (H3, J1, ruling 9). A column is counted when every comparison of it is dated before the cut-off, has complete context and a cited passage attested as a complete unit (the stored edge eligibility), and, for the rule, is graph-authorized for the target and compares the target's current proposition (its commitments equal `build_proposition` of the target's profile, id and text). A column the rule does not count is shown with its reason ("not authorized for this part in the evidence graph", or "compared with another wording of this part than the current one"), and the reader shows the same chart the rule read. The rule chart's rows are the current proposition's elements only, material as the counted comparisons judged them and worded from them, so a left-out comparison never adds, names or shapes a row.

1. **Already exists as described** (ruling 1's wording). A counted column shows every material element of the target, and every comparison of that column passes Gate C's own eligibility for a decisive source:
   - Gate C's graph join (`authorized_gate_c_relations`, called, not copied), the same source and version in comparison and classification, cited passages all from that source and version;
   - the whole support verification SUPPORTED;
   - a decisive classification whose relation is none of UNRESOLVED, UNASSESSABLE, CONTRADICTORY_EVIDENCE, SUPERFICIAL_SIMILARITY or NO_DIRECT_PRECEDENT_IDENTIFIED, with no missing element, missing relationship, configuration gap, contradiction or unresolved point (for a combination: every member feature and every link in that one source).
   Gate A may block it only for what ADR-131 keeps: the idea-wide sufficiency check alone does not block it. Any other missing field, any input need other than that check, a role's or judge's request for input (A7), a disagreement that reaches the part, or a part that only restates the idea's framing blocks it.
   Gate D records it (state NOT_APPLICABLE_TO_DIRECT, nearest = the showing column's classification ids, mark `element_test_one_source_shows_all`). The policy checks every condition again from the packet and never trusts the mark. The decisive ids are those classifications, and the supporting ids are their cited passages.
2. **Not found in the compared sources.** The chart's finding on counted columns is NOT_SHOWN: no counted column shows every element, and no element is shown in one and missing in another. It becomes **potentially novel** only when all of these hold:
   - Ruling 3, the floor: at least 3 distinct counted sources, each with complete context and a mechanism, feature or link not shown (or contradicted). A cell that cannot tell is no gap: a source whose mechanism cannot be told and whose purpose is not shown does not count. For a combination, each member part meets the same floor on its own chart, and no counted source shows a member in full.
   - Ruling 10: no counted source's only missing elements are purpose, target, context or outcome. Such a source shows the mechanism and every feature; a new use of a known thing is a question of novelty by kind, which is the owner's and comes later, and the rule does not settle it by the silence of an abstract. It never counts towards the floor, and its presence makes the part Undecided (it is not "already exists" either, since not every element is shown). The reader says so in words.
   - Gate A allows it fully: ASSESSABLE or LIMITED, no missing field, no unresolved decomposition, no global (G1) limit, no stated unknown (ADR-127), no existence-only limit (ADR-125, ADR-129).
   - Gate B grants `MEANINGFUL_BOUNDED_POSITIVE_COMPARISON`.
   - Gate B records no `budget_stopped` and no `provider_or_access_blocked` for the target or its members: no cut-short search and no provider failure.
   Strong evidence of novelty is never given under the rule. Gate D marks `element_test_not_found_floor_met`, or `element_test_not_found_below_floor` when the floor is not met.
3. **Undecided** in every other case (mark `element_test_undecided`): pieces spread over sources, a cannot-tell cell, no comparison, or any guard above failing.
4. **The debate.** It runs as today and its gates are computed as today. Its dispute-impact check (`application/phase7.py` and `evidence/graph/phase7_store.py`, `undisputed_d`) calls Gate D with `element_rule=False`, so which targets are debated does not change under the rule. The verdict they would give is recorded beside the chart's when it differs (limiting factor `element_test_debate_would_say_<verdict>`) and is not applied. Judge stability does not block the rule's verdict.
5. **Every target under the rule carries exactly one element mark** in Gate D's limiting factors. The marks are kept out of Gate D's unresolved questions.
6. **The chart reaches the reader only with the rule** (ADR-143's section). `element_chart_for_report` reads the run's sealed rules (the Phase 7 context's disagreement scope). It returns the chart only when they name `element-test-v1`, and refuses when they do so without `typed-parts-v1`. The web path and `job_continuation.py` pass it to the reader export. A scoped run whose reader export fails already fails the job (ADR-121), so the chart is never silently dropped. Under the rule, each part's line in the chart section is followed by the rule's decision in words:
   - "Already exists as described: <source> shows every stated element."
   - "Not found in the N counted sources compared (not necessarily independent): each has complete context in the text compared and does not show at least one stated mechanism, feature or link", with the kinds of source compared and the kinds not among them.
   - When a mark of "exists" or "not found" stands but the verdict is Undecided, that the other checks (the description, a request for input, or the search coverage) do not allow it.
   - Below the floor, that the rule needs at least 3 counted sources each missing a mechanism, feature or link (for a combination, as many for each of its parts) before it can call a part potentially new.
   - For ruling 10, "<source> shows the mechanism and every feature and link; only the stated purpose, target, context or outcome is not shown in it", and that the rule does not settle a new use of a known thing from that silence.
   The source named under "exists" is the column holding the finding's decisive classification ids.
   - Where the debate differs, "The debate would have said ...; that is recorded here and not applied."
7. The chart's data and builder move to `novelty_harness/evidence/element_chart.py`, shared by the rule and the reader. `reporting/element_chart.py` re-exports them and keeps the rendering. ADR-143's output is unchanged.

## Why typing is required (ruling 6)

On frozen run 15 the two-word location constraint (`mcu_ref_36a1`, section E3 of the chart) is shown "all in one" by an unrelated review. Judged alone, the rule would call it "already exists". Under typed-parts-v1 such a constraint is an attribute of the parts it names, never a target. So the rule and its chart both refuse without typed parts.

## What does not change

- Without the rule, nothing changes: no mark, no chart, no byte of the reader report.
- No model call, prompt, store schema, request or ledger changes.
- Gates B and C are computed as today. Gate A, under the rule, keeps `unresolved_graph_decomposition` beside a missing field, as it does under ADR-131, so that the idea-wide sufficiency check alone is what the exists branch may set aside. Gate D takes its existing path unless the exists condition holds. The default policy is unchanged.

## Limits

- When a combination is held because one of its members meets ruling 10, the reader gives the combination's below-the-floor sentence; the member's own line gives ruling 10's words.
- The reader's chart is built only when the run's sealed rules are read; that read loads the Phase 7 context, which the reader export did not load before. A store that cannot load a context it sealed already fails elsewhere; no other behaviour changes without the rule.
- The policy's exists re-check relies on Gate A's recorded role or judge need rather than recomputing Gate D's input-need condition; Gate D already withholds the mark.
- The floor counts counted sources, not independent ones (AGENTS.md: source count is not independent evidence count). Lineage clusters are not used; the reader says "not necessarily independent".
- A re-reading of a frozen run (ADR-117) under `element-test-v1` is refused unless the frozen run's own sealed rules include `typed-parts-v1`: the rule reads a typed decomposition, which a rescope cannot add.
- "Kinds of source compared" names the compared sources' recorded types. The live search today registers only OpenAlex and Crossref (ADR-137), so patents, products and web pages are never searched; the line says so only as "not among the compared sources".
- A compared abstract that leaves an element out counts as not showing it. The floor of 3 and the requirement of complete context are the guard, and the finding names the text compared.
- `material_commitment_ids` equal the judged commitments (Phase 6 requires it), so every judged element counts.
- Exists needs no Gate B negative permission and no Gate C DIRECT_ESTABLISHED (which needs the judges). Its guards are the chart on a counted column plus Gate C's own eligibility for a decisive source, item by item. Where Gate C's state disagrees, the debate-differs record shows it.
- The rule's verdict is measured against the yardstick's pass marks (note section 6, frozen by the build thread before any yardstick run) before it can be adopted.

## Fixes after the cloud's adversarial review (1 January 2027)

The first review found the rule NOT CONFORMING. Each point is fixed with a test in `tests/unit/adjudication/test_element_test.py`, `tests/unit/reporting/test_element_chart.py` or `tests/unit/adjudication/test_disagreement_scope.py`:
1. Exists read comparisons one by one and trusted less than Gate C: it now reads merged counted columns and applies Gate C's eligibility and the decisive guards to every comparison of the column.
2. The floor counted any complete source: it counts counted columns only.
3. A source missing only purpose, target, context or outcome counted towards "new": ruling 10 above.
4. The reader's chart and the rule's could differ: the reader now shows the rule's own chart, with the same columns left out.
5. Wording: counted sources, "not necessarily independent", "complete context in the text compared", the held-mark sentence, and the combination wording below the floor.
6. The rule changed which targets are debated: the dispute-impact check runs without it.
7. The ADR and the code differed on combination members: both now say each member meets the floor on its own chart.
8. A rescope could select the rule on an untyped run: refused.
9. The test fakes lacked fields the chart reads; fixed.
10. A comparison made on an older proposition could decide: the proposition must equal the target's current one.

The second round was NOT CONFORMING on two blocking points and two moderate ones, all fixed with tests:
- B1: a source whose mechanism could not be told and whose purpose was not shown counted towards the floor. A floor source now needs a mechanism, feature or link not shown or contradicted. Ruling 10 is read on its words: a counted source whose only elements not shown (or contradicted) are purpose, target, context or outcome holds the part, whatever else in it cannot be told (the confirmation round's F1 and F3), and the reader says "the only elements not shown are the stated purpose, target, context or outcome; every mechanism, feature and link is shown in it or cannot be told".
- B2: a left-out comparison on an older wording still added its elements as rows, which could turn "pieces spread" into "not shown". The rule chart's rows are now the current proposition's.
- M1: the ADR-117 rescope's impact check also runs Gate D without the rule.
- M2: the Gate A change is stated above.
- F2 (confirmation round): row wording comes from the counted comparisons, never a left-out older wording.
- m1: a chart showing every element that Gate D holds back is described as held by the other checks; m2: each left-out reason has its own words; m6: the kinds of source compared are those of counted sources.

## Testing on a real run, and cost

No saved run can exercise the rule at 0 calls:
- Runs 15 and 16 were made without typed parts, so the rule refuses them.
- Runs 17 and 18 and the typed-answer batch stop at or before decomposition, so they have no Phase 6 comparisons.

The first real test is one full run with `typed-parts-v1` and `element-test-v1` selected (with the typed decomposition rules the batch uses). It can run on the reference draft (input sha 11b86865…) or a yardstick development idea, after the typed-answer batch. Cost, from the measured sizes in `next-card/later/FRESH-RUN-COST.md` (off-peak, 36 search documents):

- **3 sources a part** (needed for any "potentially novel"): expected about 70 calls and 2.00 USD, about 88 calls and 2.50 USD with retries, worst about 98 calls and 6.10 USD. It needs a per-run call cap of about 100. ADR-109 was written for that on 27 December but is not on main, so it needs its own review and card.
- **1 source a part** (only "already exists" or Undecided can come out, because the floor cannot be met): expected about 46 calls and 1.45 USD, about 58 calls and 1.80 USD with retries, worst 66 calls and 4.20 USD, under the 75-call cap (ADR-106).

The recommended first test is 3 sources, because at 1 source the "not found" branch cannot be tested at all. Either run also gives the debate's verdict beside the chart's for every target, which is what decision 3a asks to measure. After the run, the chart and the verdicts are rebuilt from the saved store at 0 calls, and must match byte for byte (pass mark 5).

## Tests

- `tests/unit/adjudication/test_element_test.py`:
  - selection and refusal without typed parts;
  - no mark without the rule, and one mark per target with it;
  - exists, including thin description, role need, missing part field, the policy's re-check, and alongside ADR-131;
  - not found at the floor, below the floor, a thin description and a cut-short search;
  - the decision's guards on fake comparisons: verification, cut-off, classification gap, authorization, decisive, relation, contradictions, version, attested complete unit, current proposition, every comparison of a merged column, uncounted sources, a purpose-only gap (ruling 10), distinct counted sources, spread pieces, a combination's members;
  - the dispute-impact check without the rule equals Gate D without it.
- `tests/unit/reporting/test_element_chart.py`: the rule's reader lines (each decision, the held mark, ruling 10's words), the selection from sealed rules and its refusal, the reader's chart leaving out what the rule leaves out, and the line's place in the reader section.
- `tests/unit/adjudication/test_disagreement_scope.py`: a rescope selecting the rule on a run without typed parts is refused.
