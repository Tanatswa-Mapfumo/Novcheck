# ADR-143: The element chart, as a reader report section

- Status: **Proposed**. Report layout only (decision 6a: one cloud review, then the Mac's read). Step one of the element test, built on the build thread's ruling of 1 January 2027 ("GO for step one: the chart as a report section with the 0-call replay on run 15, no verdict change, byte-identical when not selected, new ref on d6d6f61c, one cloud review, then the Mac"). NOT approved for merge.
- Branch: `claude/v11-element-chart` on `claude/v11-typed-on-main` d6d6f61c.
- Name: `element-chart-v1`.
- Date: 1 January 2027.

## Context

Phase 6 already checks every target element by element. `build_proposition` turns each stated field of a target (mechanism, purpose, target, context, outcome, each feature, each relationship) into a commitment, and the blinded `verify_support` call gives each commitment a state (SUPPORTED, PARTIALLY_SUPPORTED, NOT_SUPPORTED, CONTRADICTED, INSUFFICIENT) with the passages it relied on, plus the comparison's context completeness. The reader report never shows these states. A reader cannot see which element a source showed, which it did not, or whether the pieces are known but spread over several sources.

The later element rule (a verdict rule, its own ADR, both reviews and a card) will rest on exactly this table. The build thread ruled that the table is shown first, on its own, and that the rule's code does not start before the chart on run 15 has been seen.

## Decision

1. A new module `reporting/element_chart.py` builds, from `Phase6AssessmentView.committed_comparisons`, one chart per target: a column per compared source (title, text compared: abstract, full text or both, context complete or not), a row per commitment (its kind and whether it is material), and a cell per source and commitment:
   - SHOWN: SUPPORTED, with at least one cited passage whose stored text is found (in the bundle or the cited passages); the first such passage is the quote. A SUPPORTED state whose passage text is not found is CANNOT_TELL.
   - NOT_SHOWN: NOT_SUPPORTED with the context COMPLETE.
   - CONTRADICTED: CONTRADICTED with the context COMPLETE; its own mark, counted as not shown.
   - CANNOT_TELL: anything else (partial, insufficient, no record, a SUPPORTED state without a passage, or a context that is not complete). It helps neither side.
2. Per target, one finding, decided on the material rows (all rows if none is marked material):
   - ALL_IN_ONE: some compared source shows every element;
   - PIECES_SPREAD: each stated element appears in some compared source, but no compared source shows them together;
   - NOT_SHOWN: every compared source has complete context and at least one element not shown or contradicted;
   - CANNOT_TELL: otherwise.
   When the only elements a source does not show (or cannot tell) are purpose, target, context or outcome, the finding says so (it shows the mechanism, every feature and every link).
   Columns are ordered by source id, then commit id, then verification id; a source compared more than once is counted once in the sentence. Rows are the union of the comparisons' commitments, in first-seen order.
3. The reader report takes an optional `element_chart` argument (`render_reader_report`, `validate_reader_renditions`, `export_reader_report`), as the direct-match note does. With `None` not one byte changes. When given:
   - the summary gets a section "What the compared sources show, element by element", which states that it changes no verdict; for each part, the finding sentence, the closest compared source (the first showing every element, else the one showing the most) and one line per material element with its own text (at most 120 characters), its state and, when shown, an excerpt of the cited passage (at most 280 characters);
   - the evidence appendix gets section "X. Element chart": every source, every element, every cell with its full quote and passage ids.
   Reader layout (build thread ruling, 1 Jan 2027, L1 to L4; 0 calls, local rules):
   - L1: a link names its features by their recorded names (part and member labels, and feature concepts, whose ids the reconciliation derives as `ref_feature_` plus the hash of owner id and concept). Where a name is not found, the line says "a feature whose name is not in the record". Ids stay in the evidence appendix.
   - L2: the excerpt is the sentence of the cited passage that holds the most of the element's own words (for a link, its features' names), the earliest on a tie, exact text. Words are lower-cased letters and digits longer than two characters, less a short fixed stop list. When no sentence holds any, the summary gives no quote and says the passage as a whole was cited, pointing to the evidence appendix. The section states this rule. A sentence already quoted above is not repeated.
   - L3: an arrangement whose name and statement are the same words shows them once.
   - L4: in a combination, each arrangement's features and links sit under it.
   Neither heading is written when no reported part has a chart. Recorded text (titles, element text, quotes, unknown kinds) is escaped as in the rest of the reader report, so it cannot open links or markup.
4. Selection in this step is only through the 0-call replay `scripts/element_chart_replay.py` on a frozen store that holds one compiled report. It writes the reader report with and without the chart and `chart.json` (ids, kinds, states and counts only), and checks that the unselected render is the same bytes and that the charted render only adds lines. The replay renders from the compiled report alone (no idea text, background, direct-match or reuse notes), so it is not byte for byte the reader report the run exported; the checks hold for that render, and the section is placed the same way in the full one. The live kit and `job_continuation.py` do not select it: that selection, and any use of the chart in a verdict, belong to the element rule's own ADR.

## Fixes after the Mac's read of fccd214c (1 January 2027)

- H1, the excerpt. A passage is split only at `.`, `!` or `?` followed by white space and a capital letter, never after a short or dotted word (three letters or fewer, a word holding a full stop such as "U.S." or "e.g.", or a fixed list: al, approx, cf, dept, eq, eqs, etc, fig, figs, inc, ltd, mr, mrs, ms, no, nos, dr, prof, ref, refs, resp, sec, sect, st, vol, vs), and never inside a number; when in doubt it does not split. Every sentence is an exact slice of the stored passage. A sentence holding a negation word (not, no, never, without, neither, nor, none, cannot, nothing, lack, lacks, lacking, absent, fail, fails, failed, unable, or any word ending in "n't") is never quoted; when none is left, the summary gives no quote and points to the evidence appendix.
- H2, one column a source. Comparisons of one source (for example two commits) are merged into one column; where they disagree on an element, that cell is CANNOT_TELL. The evidence appendix says how many comparisons were merged.
- H3, counted sources. A column is counted only when every comparison of it is as Gate C counts a source: dated before the cut-off (`PREDATES_CUTOFF`), complete context, and every compared passage attested (replaced by J1 below). Findings are decided on counted columns only. An uncounted column is still shown, with its reason, and the finding sentence names it; when such a source shows every element, a sentence says so. With no counted column the finding is CANNOT_TELL, in words.
- With one counted source the sentence speaks of that one text ("The one compared abstract does not show every stated element."), and the summary says "Compared source".
- Ids are shown as code spans only when they hold no backtick; otherwise as escaped text, so an id cannot end its span.
- Link names come first from the sealed decomposition (the Phase 7 context's graph: every part, combination and feature id with its recorded name), so typed ids resolve; then from the reconciliation's own feature ids rebuilt from the view. An end with no recorded name is said so in words, whatever its id form.
- The chart's data and builder now live in `novelty_harness/evidence/element_chart.py`; `reporting/element_chart.py` renders it and re-exports the names.

## Fixes after the Mac's delta read of 7814f3ef (1 January 2027)

- J1, counted is Gate C's test. H3 counted a column when every bundle passage carried any attestation; Gate C (verification/gates.py, the verified edge) needs a cited passage attested as a complete unit. The chart now reads the stored edge's eligibility, which that code computed and `validate_verified_chain` rebuilds and compares field by field: a column is counted when its chronology is `PREDATES_CUTOFF` and the only reason the eligibility records, if any, is the verification state (a source that does not show an element is still counted). Context not complete and no attested complete unit each have their own words; any other reason leaves the source out as "Gate C does not count it", so a later reason can only narrow the count. The eligibility is read, not copied. A test checks, on the adjudication fixture's real chains (6 counted, 3 late), that the chart counts exactly the sources whose own chain passes Gate C's three tests.
- J2, more negations. Also never quoted: absence, unlike, instead, rather, avoid, avoids, avoided, omit, omits, omitted, omitting, except, exclude, excludes, excluding, eliminate, eliminates, and "free of". The list is a heuristic: a negation it misses can still be quoted beside "shown". The evidence appendix, which prints every cited passage whole, is the backstop; the SHOWN state itself is Phase 6's.

## What does not change

No model call, prompt, gate, policy, verdict, store schema, request or ledger. The chart reads what Phase 6 stored; a target without a committed comparison has no chart.

## Limits

- The chart shows what the compared text shows. An abstract that leaves an element out gives NOT_SHOWN with complete context for that abstract; the finding names the text compared so a reader can weigh it. It never claims absence beyond the compared sources.
- "Material" is Phase 6's own mark. Phase 6 requires it to equal the judged commitments and to be non-empty, so in real data it means "was judged"; the fallback to every row exists only for safety.
- The closest compared source in the summary is a display choice; the evidence appendix shows every source.
- A passage is what Phase 6 cited; on abstracts it is often the whole abstract. The excerpt is a word-overlap choice for display, not a second check: the SHOWN state is Phase 6's own, and the evidence appendix gives the full passage.
- The element rule's floor (at least 3 sources before a "not found" can count) is not part of this step; with one source per part the chart only reports.

## Result on frozen run 15 (0 calls)

From `scripts/element_chart_replay.py` on the official run 15 store (report p8report_9ed010af…, 1 compared source a part, abstracts only). Checks: unselected render identical, summary and evidence only gain lines.

| Target | Kind | Elements | Cells | Finding |
|---|---|---|---|---|
| mcu_comb_ab00 | combination | 13 | 3 shown, 10 not shown | NOT_SHOWN |
| mcu_ref_102b | part | 4 | 4 not shown | CANNOT_TELL (after J1) |
| mcu_ref_36a1 | part | 2 | 2 shown | ALL_IN_ONE |
| mcu_ref_98d8 | part | 4 | 2 shown, 2 contradicted | NOT_SHOWN |
| mcu_ref_e1ab | part | 4 | 4 shown | ALL_IN_ONE |
| mcu_ref_f9ca | part | 4 | 2 shown, 2 not shown | NOT_SHOWN |

After the layout fixes every link end on run 15 is named, and every shown cell has a matching sentence (E5's link now quotes the sentence that states the link, not the abstract's opening). It agrees with Gate C on all six (the two direct matches are the two ALL_IN_ONE). After J1, 102b's one source is left out (its cited passage is not attested as a complete unit), so that part reads CANNOT_TELL in words where it read NOT_SHOWN; the other five are unchanged. 36a1 is a constraint that typed-parts-v1 would turn into an attribute. With one abstract a part, a NOT_SHOWN finding says only that this abstract does not show it; the element rule's floor of 3 sources is why no verdict rests on it.
