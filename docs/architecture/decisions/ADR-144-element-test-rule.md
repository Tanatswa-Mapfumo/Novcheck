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
   Gate D records it (state NOT_APPLICABLE_TO_DIRECT, nearest = the showing column's classification ids, mark `element_test_one_source_shows_all`). The policy checks every condition again from the packet and never trusts the mark. It also reads the rules in force itself (m1): the packet's sealed disagreement scope, or a rescope's scope passed to it; unless they name `element-test-v1` with `typed-parts-v1`, an element mark is ignored and the verdict is the one the gates give. The decisive ids are those classifications, and the supporting ids are their cited passages.
2. **Not found in the compared sources.** The chart's finding on counted columns is NOT_SHOWN: no counted column shows every element, and no element is shown in one and missing in another. It becomes **potentially novel** only when all of these hold:
   - Ruling 3, the floor, as ruling 11 (a) and ruling 12 define it: at least 3 distinct **works** among the counted sources that each have complete context, a mechanism, feature or link not shown (or contradicted), at least one mechanism, feature or link **shown** in its own column of the rule's chart (ruling 13: a near miss shares something real and lacks something real; read from the chart's cells, not from the classifier again), and every comparison of which the classifier found **related with a named gap**. A cell that cannot tell is no gap: a source whose mechanism cannot be told and whose purpose is not shown does not count. "Mechanism, feature or link" is an allow-list of row kinds (MECHANISM, ARCHITECTURE, FEATURES, RELATIONSHIPS, CONTROL_FLOW; n3): a constraint row that is not shown is no gap. For a combination, each member part meets the same floor on its own chart, and no counted source shows a member in full.
     - Related with a named gap: the relation is STRONG_PARTIAL_PRECEDENT, COMPONENT_PRECEDENT_ONLY or ANALOGOUS_PRECEDENT, and the classification names a missing element, a missing relationship or a configuration gap. These are the relations the ADR-028 classifier (`evidence/precedent/gates.py`) gives a source with some supported material commitment: strong partial needs a matched mechanism and more, component-only a supported structural commitment (a constraint alone is enough), analogous a supported analogous commitment, and each lists what is missing. NO_DIRECT_PRECEDENT_IDENTIFIED is left out because the classifier gives it when verification is not supported or no material commitment and no dimension matched, so it says nothing of relatedness; an unrelated abstract that shares no element must not count as a source the idea is "not found in". SUPERFICIAL_SIMILARITY, UNRESOLVED, UNASSESSABLE and CONTRADICTORY_EVIDENCE say the source is not, or not knowably, related.
     - Own finds only (ruling 16): a floor work needs at least one source that a search for the target, or for one of its members, found. The sealed record is the Phase 6 view's candidate ledger (`Phase6AssessmentView.candidate_outcomes`): its routing priority 0 records a discovery path whose part id is in the selection's own set (`select_candidate_sources`, target plus members); a record without a routing priority is not own. A related work with a named gap found only by other parts' searches is recorded (`ElementDecision.elsewhere`, with relation and elements) and counted by the reader, never toward the floor, so the looser reading can be scored at 0 calls. "Already exists" is untouched: a source that shows every element counts wherever it was found.
     - Same text, one work (ruling 14, floor only): sources whose compared text (every passage of the comparison's evidence bundle, white space normalised; n2) is the same text count as one work, whatever their ids. Sources are joined one by one with the lineage keys; an empty text joins nothing.
     - Distinct works: fusion already joins one DOI, or one provider id, into one source before Phase 5 (`research/fusion/clustering.py`; titles alone never join). The floor then reads the sealed Phase 5 lineage clusters (`Phase6AssessmentView.lineage`, built from confirmed dependency relations such as versions and mirrors): a source counts as its cluster's one root. Where clusters are joined through a shared source, or a root is ambiguous, the joined group counts as one work, the safe side. A source in no cluster is its own work.
   - Ruling 11 (b): no counted comparison of the target, or of a combination's member, is UNASSESSABLE, UNRESOLVED or CONTRADICTORY_EVIDENCE. Otherwise the target is Undecided, and the reader says why.
   - Ruling 10: no counted source's only missing elements are purpose, target, context or outcome. Such a source shows the mechanism and every feature; a new use of a known thing is a question of novelty by kind, which is the owner's and comes later, and the rule does not settle it by the silence of an abstract. It never counts towards the floor, and its presence makes the part Undecided (it is not "already exists" either, since not every element is shown). The reader says so in words.
   - Gate A allows it fully: ASSESSABLE or LIMITED, no missing field, no unresolved decomposition, no global (G1) limit, no stated unknown (ADR-127), no existence-only limit (ADR-125, ADR-129).
   - Gate B grants `MEANINGFUL_BOUNDED_POSITIVE_COMPARISON`.
   - Gate B records no `budget_stopped`: no cut-short search (ruling 15 b: it stays a block). The flag is run-wide (any research stop assessment BUDGET_STOPPED); on run 15 each part had planned searches that were never run (12 of 53 sent). When it holds a "not found" whose floor is met, the floor-met mark stays recorded (so the yardstick can score the rule's decision apart from the held verdict), and the reader says in numbers how many of the part's planned searches were run (for a combination, each member's), from the sealed research plan's intents for that part alone and the research record's answered requests (`planned_searches`): a query counts once however many providers or pages it took, and a query none of whose requests was answered is not run. Run 15: 6 of 50 part queries (1, 1, 2, 1, 1).
   - Gate B records no `provider_or_access_blocked`, except (ruling 15 a, AWAITING TANATSWA'S CARD) where the only cause is evidence families with no registered provider (`unsearched_only`: every access failure is `BLOCKED_NO_PROVIDER`, and no coverage cell of the target or a member is `PROVIDER_FAILURE`). Those families were never searched, so the verdict is scoped: the finding carries `element_test_not_searched_<family>` for each, and the reader prints "Potentially new among the sources compared; <families> were not searched" wherever the verdict appears (the answer list, the table, the part's section and the evidence file), and the wording record itself (the compiled report's supported wording, and the reader's "Say:" sentence from it) names them too (S1). The reader refuses a report in which any line the renderer writes with a verdict, holding the verdict's words ("possibly new", "may be new", "potentially new", "potentially novel", POTENTIALLY_NOVEL), belongs to such a part and lacks its scope, or is an overall line without a scope (S2). The lines checked: every line with a part's anchor or wording number, each part's evidence "- Verdict:" line, the element rule's line under a part's chart entry, and the overall lines. The idea's own wording of its parts is set aside, and text the renderer only passes through (source titles, element text, reasons) is not read on lines of its own, so it cannot refuse a valid report. A provider that failed still blocks.
   Strong evidence of novelty is never given under the rule. Gate D marks `element_test_not_found_floor_met`, or `element_test_not_found_below_floor` when the floor is not met.
3. **Undecided** in every other case (mark `element_test_undecided`): pieces spread over sources, a cannot-tell cell, no comparison, or any guard above failing.
4. **The debate.** It runs as today and its gates are computed as today. Its dispute-impact check (`application/phase7.py` and `evidence/graph/phase7_store.py`, `undisputed_d`) and the research-gap loop (`application/phase7.py`, `gate_d_research_gap`; n1) call Gate D with `element_rule=False`, so which targets are debated, and which gaps are researched, do not change under the rule. The verdict they would give is recorded beside the chart's when it differs (limiting factor `element_test_debate_would_say_<verdict>`) and is not applied. Judge stability does not block the rule's verdict.
5. **Every target under the rule carries exactly one element mark** in Gate D's limiting factors. The marks are kept out of Gate D's unresolved questions.
6. **The chart reaches the reader only with the rule** (ADR-143's section). `element_chart_for_report` reads the run's sealed rules (the Phase 7 context's disagreement scope). It returns the chart only when they name `element-test-v1`, and refuses when they do so without `typed-parts-v1`. The web path, and the report-only continuation (`scripts/job_continuation.py`, from the job's `run-settings.json`, which names `verdict_rules` only when the rule is selected; n4'), call it only when the run's settings select the rule, with `required=True`, so a run without the rule never loads the Phase 7 context for the reader (n4), and a run that selects the rule but whose sealed rules do not name it fails loudly. A scoped run whose reader export fails already fails the job (ADR-121), so the chart is never silently dropped. Under the rule, each part's line in the chart section is followed by the rule's decision in words:
   - "Already exists as described: <source> shows every stated element."
   - "Not found in the N distinct works compared that are related to it: each has complete context in the text compared, is related to this part with a named gap, shows at least one of its stated mechanisms, features or links, and does not show at least one", then how many further compared sources were left out as unrelated (ruling 11 c), with the kinds of source compared and the kinds not among them. The counts come from the rule's own decision, recomputed from the sealed view at 0 calls (`RuleChartNotice`), and are shown only when its mark is the one the finding recorded.
   - When one source shows every element but the rule's own guard stops "exists" (not decisive, not wholly supported, or a gap named; m2): "One compared source shows every stated element, but its comparison is not decisive, not wholly supported, or names a gap, so the element rule does not call this part already existing."
   - When an open comparison holds it (ruling 11 b): "At least one compared source could not be assessed, was left unresolved, or contradicts itself on this part, so the element rule does not call it potentially new."
   - When a mark of "exists" or "not found" stands but the verdict is Undecided, that the other checks (the description, a request for input, or the search coverage) do not allow it.
   - Below the floor, that the rule needs at least 3 distinct works, each related with a named gap and missing a mechanism, feature or link (for a combination, as many for each of its parts), before it can call a part potentially new, with the count of sources left out as unrelated.
   - For ruling 10, "In <source> the only elements not shown are not a mechanism, feature or link (the stated purpose, target, context, constraint or outcome); every mechanism, feature and link is shown in it or cannot be told", and that the rule does not settle a new use of a known thing from that silence.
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
- A judge can no longer hold back an "already exists". The debate's differing view is shown beside the verdict and not applied.
- Under the rule, the reader export loads the Phase 7 context to read the sealed rules; without the rule it does not (n4). The web path asks for the chart when the run's settings select the rule; the same settings sealed the scope, so a run sealed with the rule is always exported with it.
- When the reader has no recomputed decision matching the recorded mark (for example a run recorded under an earlier version of the rule), it gives the neutral count of counted sources, "not necessarily independent", and claims no relatedness.
- The chart summary's own sentence about a source missing only secondary elements still uses ADR-143's list (purpose, context, outcome, target); the rule's line uses the wider hold (anything that is not a mechanism, feature or link). They do not contradict, but the rule line is the one that decides.
- "Related with a named gap" is the classifier's relation, and the classifier gives ANALOGOUS_PRECEDENT when only a purpose, target or outcome is supported, and COMPONENT_PRECEDENT_ONLY when only a constraint is. Ruling 13 closes that: a floor source must also show a mechanism, feature or link in its own column. So a part with a single mechanism, feature or link (and nothing else of those kinds) can never be called potentially new alone, only inside its combination.
- A feature that is a common word is shown by many abstracts, so three loosely related works can still meet the floor. This is a known weak spot; the yardstick's marks are the check.
- The decision carries a record of each floor work (`ElementDecision.floor`, `FloorWork`: the work, its sources, relations, and the mechanism, feature and link elements it shows and misses), so a stricter floor (for example strong partial only) can be scored on the yardstick from the same stored run at 0 calls. It is recomputed from the sealed packet, not stored, and nothing in the rule reads it.
- The policy's exists re-check relies on Gate A's recorded role or judge need rather than recomputing Gate D's input-need condition; Gate D already withholds the mark.
- The floor counts distinct works as fusion and the Phase 5 lineage know them (ruling 12), and joins sources whose compared text is the same after white space is normalised (ruling 14, floor only). Two records of one work that share no DOI or provider id, no confirmed lineage relation and not the same compared text (for example, a preprint and its journal version with differently worded abstracts) still count twice.
- Ruling 15 (a) is built at risk and awaits Tanatswa's card: with only OpenAlex and Crossref registered, every live run today has families with no provider, so without it "potentially new" cannot be reached. Under it, the verdict says which families were not searched. Ruling 15 (b): the budget stop stays a block. Until the search plan fits its budget, a live run gives "already exists" or Undecided under the rule; "potentially new" needs a run whose planned searches were all run.
- The reader's scope check (S2) fails closed: recorded text with the verdict's words on a checked line of a ruled part (for example a reason in that part's table row) can make a valid report refuse to render.
- Reports compiled under the rule before S1 carry wording records without the scope; re-validating or re-rendering them fails, and they must be compiled again. Runs without the rule are byte-identical.
- A search answered on its retry still leaves a run-wide access entry, which holds back "potentially new" everywhere (ruling 15 a does not set it aside). It stays as built.
- Ruling 16 reads the Phase 6 routing of each assessed source; a source Phase 6 assessed for the part only to fill its places (found for another part) never meets the floor, even when it is a near miss.
- Framing: `restates_framing` holds a part back from "exists" when every sentence of its statement is a framing field of the idea. If a decomposition put the whole idea into the problem statement, every part would be framing and "exists" could never be reached. Measured on 11 saved real answers (runs 11 to 18 and the 29 December samples), the problem statement held at most 2 of the input's 40 sentences, and no part was framing because of it, except 2 of run 16's 48 (the layout split). The recorded rehearsal did put the whole idea there; that was the recording's fault.
- A source the classifier finds unrelated is never a floor source, so a search that finds only unrelated sources gives Undecided, not "potentially novel" (ruling 11). The reader says how many were left out.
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

## Fixes after the Mac's read (1 January 2027)

The Mac's read found the rule NOT CONFORMING on two rulings and several minors; the build thread ruled on each. All are fixed as new commits on the rule ref, each with a test:
- Ruling 11: (a) a floor source is related with a named gap, from the classifier's own relations; (b) no "potentially novel" while a counted comparison of the target or a member is unassessable, unresolved or contradictory; (c) the reader counts floor works and the sources left out as unrelated.
- Ruling 12: the floor counts distinct works (fusion identity, then lineage roots).
- m1: the policy reads the rules in force itself and ignores a mark without them.
- m2: a guard stop of "exists" has its own reason and sentence.
- n1: the research-gap loop reads Gate D without the rule.
- n3: the gap kinds are an allow-list.
- n4: the reader does not load the Phase 7 context without the rule, and fails loudly when the rule is selected but not sealed. The Mac's delta read found the report-only continuation still loading it (n4'); it now reads the rule from the job's run settings as the web path does.
- Ruling 13 (after the cloud's own review of this round): a floor source must show a mechanism, feature or link too, and the decision records each floor work.
- A test rebuilds the reader's chart twice from one store and compares the bytes.
- c1 (the Mac's delta read of ruling 13): the report-only continuation refuses the export when a frozen finding carries an element mark but the job's run settings do not name the rule, before any context is loaded, instead of dropping the rule's lines.

## Fixes after the recorded rehearsal (1 January 2027)

A full run on recorded answers (3 sources and 1 source, rebuilt twice byte for byte) showed:
- A part that only restates the idea's framing was blocked from "exists" with the words "the other checks". The reader now says so: "One compared source shows every stated element, but this part only restates the idea's own framing (its problem, constraint, benefit or context), so the element rule does not call it already existing; it stays undecided."
- Two parts with the same short name made the chart's link rows ambiguous; where names collide, the reader adds the part's anchor ("[E2]").
- Identical abstracts under different ids counted as separate works: ruling 14.
- "Potentially new" was unreachable because of unsearched families: ruling 15 (a).
A recording cannot show how often a real decomposition puts the whole idea in the problem statement, which makes every part framing; measured on saved real answers, it does not happen (see the limits).

## Fixes after the Mac's read of the rehearsal fixes (1 January 2027)

- S1: the wording record and the "Say:" sentence name the families not searched.
- S2: the reader refuses any unscoped line with the verdict's words for a ruled part, tested by removing the scope at each place in turn.
- n2: ruling 14's text says the bundle's passages, as the code reads them.
- Ruling 15 (b): the held floor-met verdict gives the planned searches run, in numbers (answered queries, not requests).
- Ruling 16: the floor counts only works the part's own searches (or a member's) found.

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
  - the dispute-impact check without the rule equals Gate D without it;
  - the Mac's read: related-with-gap floor sources (11 a), open comparisons (11 b), distinct works by lineage (12), the guard-stop reason (m2), the gap allow-list (n3), the policy ignoring a mark without the sealed rules (m1), the research-gap loop without the rule (n1).
- `tests/unit/reporting/test_element_chart.py`: the rule's reader lines (each decision, the held mark, ruling 10's words), the selection from sealed rules and its refusal, the reader's chart leaving out what the rule leaves out, and the line's place in the reader section; the counts of works and of unrelated sources, each undecided reason, n4's refusal and guard, and the chart rebuilt twice from one store byte for byte.
- Rehearsal fixes and the Mac's read of them: S1's wording record and Say sentence, S2's refusal at every place the scope is removed and on the rule line, with passed-through text never refusing, the planned-search counts under a budget stop (answered queries only), ruling 16 (three related works found for another part are below the floor; two own and one other are below; a combination counts a member's finds; a record without routing is not own; exists untouched), ruling 14 (same text joins, a different word does not), ruling 15 (a) (only no-provider families are set aside; a failed provider or another access failure still blocks; the marks name the families), the framing sentence, anchored names, the scoped verdict line and the reader's refusal without it, and c1's refusal in the continuation.
- `tests/unit/adjudication/test_disagreement_scope.py`: a rescope selecting the rule on a run without typed parts is refused.
