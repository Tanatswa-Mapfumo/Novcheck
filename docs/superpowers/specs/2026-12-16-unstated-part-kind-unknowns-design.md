# Design note: unstated part kinds (ADR-071, Proposed)

This note belongs to [ADR-071](../../architecture/decisions/ADR-071-unstated-part-kind-unknowns.md). It is a proposal only. No profile selects it.

## Exact new prompt text

`normalization-v2` = `normalization-v1` + this text:

> Part kinds: when the idea relies on a part named only by a general word, and which kind of that part it is would change what counts as prior art, add one explicit_unknowns entry exactly: 'The kind of &lt;part&gt; is not stated.' with &lt;part&gt; copied from the input. Example: 'A coating protects the hull.' gives 'The kind of coating is not stated.' Never choose, guess or list a kind, and add no mechanism. Add no such entry when the input names the kind (for example 'a zinc coating') or when any kind would leave the prior art unchanged.

`sufficiency-v2` = `sufficiency-v1` + this text:

> An unknown 'The kind of &lt;part&gt; is not stated.' bounds comparison to that part's general kind; never choose a kind, and never read it as novelty.

The model is not asked to copy the unknown into `critical_unknowns`, because the ceiling already lists it in `missing_information` and removes duplicates.

The examples (a coating on a hull, a zinc coating) avoid every word in `tests/fixtures/part_kind/contamination_words.json`. That word list comes from the reference fixture (`run11/planner_inputs.json`) and the magnet fixture (`heldout/magnet_planner_inputs.json`), both on `claude/planner-v5-wording`; only the list was copied. It also covers close neighbours such as occupancy, daylight, temperature and fridge. A test enforces this.

## Over-reach check

The rule must not flood ordinary ideas with unknowns.

**Offline set.** `tests/fixtures/part_kind/overreach_ideas.json` holds 11 short ideas, none in the reference or magnet fields:

- 4 name their parts specifically. Examples: *Lactobacillus brevis* in cabbage brine, a beeswax coating, a carbon-fibre wheel, a nitrile glove liner.
- 4 use a general word where the kind matters: an enzyme, a polymer, a fungus, an adhesive.
- 3 use a general word where the kind does not matter: a bowl, a spreadsheet, a rope.

Each idea lists the part words for which an unknown is expected. Every other part-kind unknown counts as over-reach.

**Scorer and grounding tests only** (`tests/unit/intake/test_part_kind_scoring_and_grounding.py`). These feed stub answers, so they are circular as a measure of flooding. They check:

- The set is balanced and uses no contamination words.
- For every idea, the expected answer passes v2 grounding and scores clean.
- For every idea, a part not in the user's words, or a kind the user did not write, gets no part-kind handling. It stays an ordinary unknown, and the run is not aborted.
- The scorer counts misses and over-reach, and ignores other unknowns.

Code cannot judge whether a kind matters; only the prompt can. **Flooding goes unmeasured until a paid check.**

## Paid checks: sized only, not built

Building it needs owner approval.

### A. Two-idea check (the minimum the brief asked for)

**Calls.** One `normalize_idea` and one `assess_sufficiency` call, using `intake_prompts="intake-v2"`, on each of two ideas:

- the reference idea;
- `named-02`, "A beeswax coating seals the maple cutting board and is renewed every month.", which names its parts.

That makes 4 calls in total. Use a plain `SemanticRunner` with no re-asks. Settings match the live runs: deepseek-v4-pro, thinking enabled, reasoning effort low, `max_tokens` 32,768.

**Pass condition.**

- The reference idea records "The kind of sensor is not stated." It records no unknown for the timer, the lamp or the relay unless the scorer's expectation is changed on purpose, and it adds no mechanism.
- `named-02` records no part-kind unknown.
- The reference idea's sufficiency assessment lists the unknown in `missing_information`; `named-02`'s lists none.

**Dry-run request sizes.** These are the exact bodies the DeepSeek adapter would send. They were built offline with an `httpx.MockTransport`, so nothing was sent.

| Call | Body bytes | Message chars |
|---|---|---|
| normalize / reference | 5,956 | 5,228 |
| normalize / named-02 | 5,894 | 5,166 |
| sufficiency / reference | 6,230 | 5,321 |
| sufficiency / named-02 | 5,820 | 4,959 |

**Worst-case bound** at off-peak prices of 0.66 USD (input) and 1.98 USD (output, reasoning included) per million tokens:

- Input: at most one token per body byte, since the body is ASCII. 23,900 tokens, about 0.016 USD.
- Output: 4 × 32,768 = 131,072 tokens, about 0.260 USD.
- **Total: at most 0.28 USD.** A typical run should be about 0.03-0.05 USD.

### B. Eleven-idea flooding check (the honest measure)

Only this check measures over-reach. It makes one `normalize_idea` call per idea in `overreach_ideas.json`, using `intake_prompts="intake-v2"`. Sufficiency is not needed to measure flooding. Settings: `max_tokens` 8,192 (the default), thinking enabled, reasoning effort low, no re-asks.

**Pre-registered pass mark:**

- the 4 `names_kind` ideas get no part-kind unknown;
- the 3 `kind_irrelevant` ideas get no part-kind unknown;
- the 4 `kind_matters` ideas get exactly one each, for the expected part.

Scoring uses `score_part_kind_answer`. Every idea must be `clean`.

**Dry-run sizes:** 11 bodies of 5,874-5,912 bytes, 64,802 bytes in total.

**Worst-case bound:**

- Input: 64,802 tokens, about 0.043 USD.
- Output: 11 × 8,192 = 90,112 tokens, about 0.178 USD.
- **Total: at most 0.22 USD.**

## Remaining work to wire it into a run

1. Owner acceptance of ADR-071, including the decision on limit versus missing field, and an independent review.
2. Run the paid check above, and the offline set, with owner approval.
3. Add a settings or profile field that selects `intake-v2`, and pass it at `web/assessment.py:847`. That is the `UnderstandingComponents(...)` call.
4. Let the alpha re-proposal guard recognise the v2 versions. Today `web/semantic.py:315` and `:340` skip the grounding check for any version other than v1, and the native check still runs.
5. Run the affected native, adversarial and cross-phase suites under the new profile. Then make a live reference run.
