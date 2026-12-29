# ADR-136: The live-smoke kit can run a second model, priced from a fixed table

- Status: **Proposed**. Built at 0 paid calls on the build thread's request of 29 Dec 2026 (D note, item 1). NOT approved: it is on the paid path and needs the Mac's independent review. Each Flash batch needs its own owner card.
- Branch: `claude/v11-kit-model`, on main e49170a.
- Date: 29 December 2026.

## Context

The run settings already accept `deepseek-flash` and `deepseek-v4-pro` (`web/config.py`), but the live-smoke kit pins `MODEL = "deepseek-v4-pro"`. The approval record must name that model, and the spend check takes its prices from `--price-input-per-mtok` and `--price-output-per-mtok`. A split-only batch on Flash, to compare it with Pro, therefore cannot be run through the reviewed path.

## Decision

1. **`--model`** on `scripts/live_smoke.py`. The default is `deepseek-v4-pro`. It is carried into the overlay (`NOVCHECK_ALPHA_MODEL`), and the approval record's `model` must equal it.
2. **A fixed price table**, `MODEL_PRICES` in the kit, per million tokens with every input priced as a cache miss (DeepSeek's pricing page, read 29 Dec 2026):

   | Model | Off-peak (input, output) | Peak (input, output) |
   |---|---|---|
   | deepseek-v4-pro | 0.66, 1.98 | 1.32, 3.96 |
   | deepseek-flash | 0.15, 0.60 | 0.30, 1.20 |

   A model not in the table is refused before the pre-flight, and `overrides()` refuses it too.
3. **Any model other than the default** takes its prices from the table alone. Price arguments are refused, even one of the two. The kit uses the off-peak pair, or the peak pair when a peak-hours permission is named; the existing peak record check then requires the record's peak prices to equal it. The pre-flight facts name the model and its prices.
4. **The default model is unchanged.** It still takes the price arguments as before, with no new check line and no new fact. Its overlay, record check and spend check are byte-identical. The table's Pro row is documentation for now: enforcing it on Pro would change Pro's command line, so that is left for its own decision.

## Review

Cloud review round 1: CONFORMING WITH FINDINGS, nothing material. F1: the paid run's effective-settings check still compared with the fixed Pro name, so a Flash run would stop (fail closed) before any call; it now compares with the run's model, with a test. F2: the continuation and final-stage probe tools are Pro-only; they now refuse a job whose usage journal shows another model (`other_model_refusal`), with a test.

## Flash pass marks (fixed before any Flash sample exists)

For the split-only Flash batch: 5 samples on the probe path, the same idea file and eight rules as the Pro batch of 29 Dec, scored with `scripts/split_stability.py` at claude/v11-rank-cap 1fce82a5. Flash is "as good as Pro on the split" only if all of these hold:

1. Marks 1 to 4 hold in at least as many Flash samples as Pro samples.
2. No gold part is missing from any Flash sample's parts, capped or not.
3. Flash has no wrong settled pair that Pro does not have.
4. In at least 4 of the 5 Flash samples, every call validates on the first try.

The batch says nothing about judges, search critics or Phase 7 roles; each needs its own comparison before a full run on Flash.

## Costs

- One probe sample (run 18's tokens: about 177,000 input and 85,000 output): about 0.08 dollars on Flash, against about 0.285 on Pro, off-peak.
- 5 Flash samples: about 0.40 dollars and 40 calls. A ceiling of 1.00 dollar is suggested for the card.

## Risks

- The table goes stale if DeepSeek changes its prices. The kit then over-states or under-states spend. Read the pricing page again before each Flash card, and change the table only by a commit.
- Flash may answer in a shape that our schemas refuse more often. That costs re-asks within the same call cap, and mark 4 measures it.

## Tests

`tests/unit/web/test_kit_model.py`:
- the default is unchanged, and keeps its price arguments and facts;
- an unknown model is refused, by the script and by `overrides()`;
- Flash refuses price arguments, takes the off-peak or peak pair from the table, and names model and prices in the facts and the overlay;
- the record must name the run's model.

The existing kit tests (`test_live_smoke_kit`, `test_part_scope_kit`, `test_peak_hours_permission_worker`, `test_search_review_failure_permission`) pass unchanged: 94 passed.
