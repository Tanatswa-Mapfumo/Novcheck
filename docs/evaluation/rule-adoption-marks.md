# Marks for adopting the element rule: FROZEN

Written by the cloud and frozen by the build thread, 1 Jan 2027, 0 calls. Ids and rules only; label counts are kept outside the repository.

**What a pass is worth: 0 wrong among 5 parts still allows a wrong rate up to 45%, so adoption keeps the debate beside the rule, and the held-back half decides later with these marks unchanged.**

**What this page decides.** Decision 3a made `element-test-v1` (ADR-144) the deciding path, with the debate kept beside it until the yardstick shows what it adds. This page fixes, before any paid run, the marks on which the rule is **adopted** (section 1), what result keeps or lets go of the debate (section 2), and what "adopted" changes (section 3).

**No run is paid twice.** Every mark is read from the paid runs the frozen fair-test page (docs/evaluation/deep-search-fair-test.md on claude/v12-search-fair-test) names for B3, in its fixed order: D02, D03, D07, D01, then D05, D04, D06 only if B3 cannot tell. This page adds no run, no call and no mark to any single run; each run keeps only the marks its own card and frozen page give it, and this page reads all of B3's runs together, at 0 calls, from their frozen stores. The D04 rule-test run (docs/evaluation/rule-test-run-marks.md) is not one of B3's runs, since it has no deep search; it is not read here. If B3 asks for D04, that is a second paid D04 run, and the build thread may want to say so on B3's card.

**Words.** As on the frozen pages: *marked exists* = `element_test_one_source_shows_all`; *marked new* = `element_test_not_found_floor_met`; both are read from the mark, also when Gate A or B holds the verdict. Labels are the yardstick's, revision 2, class under "reachable". Run targets are matched to labelled parts by both labellers blind, before any mark or verdict is shown, as B3 says; a third reader decides where they differ. A labelled part counts once: it is "marked exists" if **any** target matched to it is. A target matched to no labelled part, or to labelled parts with different labels, is listed and not counted. Parts labelled "uncertain" or "exists in part" are reported, never counted.

## 1. The rule's other side to B3: no wrong "already exists"

| Mark | Passes when |
|---|---|
| A0. B3 itself | B3 passes as frozen on the fair-test page. Adoption needs both sides. |
| A1. No wrong "already exists" | **0** parts labelled new are marked exists, over all runs together, whether or not they were really put to the rule. One fails it. |
| A2. Every "already exists" backed | Every exists mark on any run, whatever the label, and also where the verdict is held, is backed as rule-test mark H5 (b): two blind labellers read only the passages the finding cites and say whether that one source shows every material element; a third reader decides where they differ. 0 unbacked. The labellers are the same fresh readers as B3's matching, named on the card. |
| A3. Enough new parts put to it | At least **5** labelled-new parts were really put to the rule. |
| A4. It does say "already exists" | At least **1** part labelled as existing is marked exists and backed. Without it a rule that never says "exists" passes A1. |

**Really put to the rule** serves only A3's count. For a part labelled new: it was kept as a target, and at least one of its **counted** columns (ADR-144, `rule_chart`: dated, complete context, attested passage, graph-authorised, current proposition) holds a comparison the classifier found related: DIRECT_PRECEDENT, STRONG_PARTIAL_PRECEDENT, COMPONENT_PRECEDENT_ONLY or ANALOGOUS_PRECEDENT (`domain/enums.py` PrecedentState). The classification model lets only DIRECT_PRECEDENT come without a gap (`evidence/precedent/models.py`), so on such a part the rule is fooled exactly when the classifier calls a near source a direct match: a related source it had to tell from a direct one is the trial. A part whose sources are all unrelated, or not counted, never had that trial and proves nothing. Also reported, not marked: how many of A3's parts had a counted column the classifier called DIRECT_PRECEDENT or STRONG_PARTIAL_PRECEDENT, since those are the hard trials; and how many labelled-new parts have a counted column the classifier called DIRECT_PRECEDENT, or whose chart finding shows every element in one column (near misses the guards stopped), each listed by id.

**If A0, A1 or A2 fails,** the rule is not adopted. The part is read by hand; if the label is wrong, that is a new revision of the yardstick with its reason, not a softer mark. **If they hold but A3 or A4 does not,** adoption is "cannot tell" and the rule stays opt-in. The runs are not extended for this page.

**What 0 wrong tells.** The same kind of table as the fair-test page, for labelled-new parts really put to the rule:

| New parts put to the rule | True rate of wrong "already exists" still possible (95%) | Chance a rule wrong on 2 in 10 of them passes A1 |
|---|---|---|
| 5 | up to 45% | 33% |
| 10 | up to 26% | 11% |
| 15 | up to 18% | 4% |
| 25 | up to 11% | 0.4% |

So the development runs cannot show a low rate. A pass earns adoption as **the default with the debate kept beside it** (section 3, step 1), not a claim that the rate is low. The held-out half is where a tighter bound can come from; it is scored once, later, with these marks unchanged, and ELEMENT-TEST-NOTE.md mark 1 (at most 1 wrong over all 20) is read there.

**The note's other draft marks** (ELEMENT-TEST-NOTE.md section 6): mark 3 (no "potentially novel" on an existing part) is B3 (a), so A0. Mark 2 (at least 70% correct "already exists" where a gold source was compared) and mark 4 (at least 50% decided) are **reported, not adoption marks**, because both turn on what the search found as much as on the rule. "Decide most parts" is judged for the prototype as a whole, once deep search and step B exist, not here.

## 2. What the debate adds

**The two sides, for every kept target, from the frozen store at 0 calls:**

- **The rule's side:** the verdict applied under the run's sealed rules.
- **The old side:** the verdict the gates and the policy give from the same frozen store when `element-test-v1` is taken out of the sealed rules and every other rule is kept. This is "the debate beside the rule" as a user would have seen it: Gate C's direct path, Gate D's judge outcomes and dispute impact, as before ADR-144.

Both are applied verdicts, so a held verdict counts as held on both sides. The old side is **not** read from the factor `element_test_debate_would_say_<verdict>`: under the rule, Gate D runs with the rule on (`application/phase7.py`, `evidence/graph/phase7_store.py`), so on a target marked exists Gate D never reaches the judges (`adjudication/gates.py`, NOT_APPLICABLE_TO_DIRECT) and the factor does not say what the debate concluded. The factor is only a check on targets not marked exists: there it must equal the old side; if any differs, section 2 is "cannot tell" until the cause is found.

**Scoring.** Each target is scored on each side against its matched label: **right** (not novel on an existing part; potentially novel or strong on a new part; under the rule, strong never occurs), **wrong** (the opposite), or **abstained** (undecided, or a target not counted). A target **differs** when its two applied verdicts differ. Targets that do not differ are counted; each that does is listed by id with both verdicts, the label, and whether the debate judged it (a judge finding in the store). A difference on a target no judge saw comes from the old gates, not the debate, and is listed as such.

Counted over all runs together:

| Count | Means |
|---|---|
| **V** (veto value) | targets where the rule is wrong and the old side is not (abstained or right) |
| **C** (cover value) | targets the debate judged where the rule abstains and the old side is right |
| **W** (old side's harm) | targets where the old side is wrong and the rule is not |
| **J** | targets the debate judged, in all |

**Fixed now, before any run. Rows are read in order; the first that matches decides.** Money per run at 3 sources (FRESH-RUN-COST.md): Phase 7 is about 12 calls and 1.67 dollars of 2.02 expected (83%), 20 calls and 5.15 dollars worst.

| # | Result | Then | Money per run |
|---|---|---|---|
| 1 | The rule is not adopted (section 1) | The debate stays as today; this table is not read further. | No change. |
| 2 | V ≥ 1 | **Keep the debate, as a veto.** (A V is also a wrong mark the runs must explain; it is read by hand first.) | Phase 7 stays: 1.67 expected. |
| 3 | J < 5 | **Cannot tell: keep it beside, as today.** Too few debated targets to say what it adds. | Phase 7 stays: 1.67 expected. |
| 4 | C ≥ 2 and C > W | **Keep the debate beside the rule, as the fallback where the rule abstains.** Applying it there is a new ADR with both reviews and its own card; until then it stays recorded, as today. | Phase 7 stays: 1.67 expected. |
| 5 | Anything else | **Let it go** (section 3, step 2). | Saves about 1.67 dollars and 12 calls a run expected, 5.15 dollars and 20 calls worst: a run falls to about 0.35 dollars expected. Phase 7 is also most of a run's time, up to about an hour in the worst case with retries. |

C needs 2, and more than W, because one lucky call among few targets is not a pattern, and a fallback that is wrong as often as right adds noise. If the rule is adopted, V is 0 unless a wrong mark slipped past A1 (for example on a part not really put to the rule), so row 3 is what keeps "let go" from resting on almost nothing. The judges' research-gap searches (`gate_d_research_gap`) go with the debate; their cost has not been measured.

**What this cannot show:** the debate's worth where both sides are right (it is then a second opinion), anything about the debate's text in the report, and anything on the held-out half. A "let go" here is a card for Tanatswa, not a proof.

## 3. What "adopted" would change

**Step 1, the card after section 1 passes (adopt, debate kept):**

- **For a user:** new runs decide each part by the element rule, under the same settings as B3's runs. A part is "already exists" only when one source shows every stated element, and "potentially new" only when at least 3 related works each lack a mechanism, feature or link and no search was cut short; "strong evidence of novelty" is never given. The debate still runs; where it would have said something else, the report says so and does not apply it. Old reports do not change.
- **In the code:** the default for new runs becomes **exactly** the settings B3's runs were sealed with, as their run settings and sealed context record them: the disagreement scope, every verdict rule, the recovery rules and the decomposition scope. A smaller set than the runs used would be untested. Today the default scope is `every-target` and no verdict rule is on (`adjudication/disagreement_scope.py`); verdict rules need `scoped-v1` (`ports/adjudication.py`, `web/config.py`). So the default scope changes too, which changes what reaches Gate A, and the card says so in plain words. This covers the web path, the kit's record and `scripts/job_continuation.py`. ADR-130 and ADR-144 (and the scope rule they rest on) move to Accepted and reach main with both reviews and the card. A run can still name the old settings, so frozen runs replay byte for byte as sealed.
- **Old gates that stop deciding:** Gate C's DIRECT_ESTABLISHED state alone no longer makes "already exists" (the rule asks that one counted column shows every element and still passes Gate C's own eligibility for a decisive source); Gate D's judge outcomes, dispute impact and judge stability no longer decide or block a verdict, and Gate D records the element mark instead.
- **Still blocking, unchanged.** For "already exists": any Gate A missing field other than the idea-wide sufficiency check, any input need or role or judge request (A7), an unresolved decomposition, a framing-only part. For "potentially new": any Gate A missing field, the sufficiency check included; G1; a stated unknown; existence-only (ADR-125, ADR-129); Gate B's bounded-comparison permission; a cut-short search; a provider or access block, except ruling 15 (a)'s families with no provider, if Tanatswa's card allows it; ruling 10; ruling 11 (b).

**Step 2, a separate card, only if section 2 says let it go:**

- **For a user:** no debate section and no judges; a run costs about a sixth as much and finishes much sooner. Requests for input raised by a role or judge no longer occur, and the judges' research-gap searches are not made.
- **In the code:** a new ADR skips Phase 7's first passes, rebuttals and judges when the rule is in force; Gate A's A7 then reads no role or judge requests; the "debate would say" factor and its reader line go; the finish check's floor and the kit's cost estimate drop Phase 7.

**For Tanatswa's card, in two sentences** (plus the plain words on the default scope above): "From the next run, with the same settings as the test runs, each part's verdict comes from a part-by-part check: it is 'already exists' only when one source shows every element, and 'potentially new' only when at least three related works each lack something, never from the debate. The debate still runs and its view is printed beside the verdict; dropping it, which would save about 1.67 of a run's 2 dollars, is a later card once the same runs show it adds nothing."

## Rulings (build thread, 1 Jan 2027)

1. A0 to A4, with A3 at 5 new parts really put to the rule; A1 fails on any part labelled new that is marked exists.
2. "Really put to the rule" = at least one counted column with a related classification; the DIRECT_PRECEDENT and STRONG_PARTIAL_PRECEDENT trials and the near misses are reported. Counting only parts with a direct-match column was not taken: such a part is itself nearly a wrong mark, so A3 would almost never be met.
3. ELEMENT-TEST-NOTE marks 2 and 4 are reported, not adoption marks.
4. The old side is recomputed with the rule taken out; the table of section 2 is read in order, with J at least 5.
5. "Adopted" makes the default for new runs exactly the settings B3's runs were sealed with; old runs replay as sealed.
6. Dropping the debate is its own later card and ADR, never folded into the adoption card.
