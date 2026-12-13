# Grounded estimate: one full live reference run (2026-12-13)

**Sources:**
- Live run 5 (job `103131b4`, 2026-12-13, deepseek-v4-pro, off-peak). This gives real tokens and seconds per call up to and including the research review. Calls ran one after another; the 1,510 s of model time matched the 1,513 s wall time.
- Recorded reference e2e (`batch-e2e-02`, 26 reservations). This gives call counts for the later stages: per target, 1 `map_evidence` and 1 `verify_support`, plus 1 batch prosecution, 1 batch defense, 2 rebuttals and 2 judges.
- The later-stage token sizes below are **assumptions**, because no live run has reached them yet. They are marked "est." and sized from the recorded request shapes. Treat them as ±50%.

Prices are DeepSeek v4-pro off-peak, per 1M tokens: input (cache miss) $0.66, output $1.98. Peak prices are double. Observed output speed was 135–240 tokens/s.

## Per stage, run-5 shape (5 MCUs incl. 1 combination, 9 families, about 5 Phase 7 targets)

| Stage | Calls | Input tok | Output tok | Minutes | USD | Basis |
|---|---|---|---|---|---|---|
| Intake (normalize, sufficiency, decompose A/B) | 4 | 7.5k | 17.9k | 2.2 | 0.04 | run 5 |
| Alignment (only with unresolved pairs) | 0–1 | 3.3k | 2.6k | 0.3 | 0.01 | run 5 |
| Reference plan + structural review | 2 | 59.6k | 19.5k | 2.2 | 0.08 | run 5 |
| Family applicability | 1 | 2.7k | 3.7k | 0.3 | 0.01 | run 5 |
| Per-unit research planning | 5 | 16.2k | 77.1k | 6.7 | 0.16 | run 5 |
| Search critique, first round | 1 | 84k | 17k | 1.3 | 0.09 | run 5 (half of 2) |
| Revision rounds (0–2) × (5 slices + 1 critique) | 0–12 | 0–437k | 0–172k | 0–13.5 | 0–0.63 | run 5 |
| Live OpenAlex/Crossref retrieval | 0 | — | — | 2–5 est. | 0 | not yet live |
| Phase 6 map + verify (5 targets) | 10 | 70k est. | 32k est. | 3 est. | 0.11 est. | recorded counts |
| Phase 7 batch prosecution + defense | 2 | 80k est. | 24k est. | 2 est. | 0.10 est. | recorded counts |
| Phase 7 rebuttals | 2 | 60k est. | 10k est. | 1 est. | 0.06 est. | recorded counts |
| Phase 7 judges (2 orders per dispute) | ~10 | 200k est. | 40k est. | 3.5 est. | 0.21 est. | recorded ratio |
| Phase 8 report (p8-fallback-v2, no model calls) | 0 | — | — | 3–8 est. | 0 | e2e-02 |

## Totals

| Case | Calls | Minutes | USD (off-peak) |
|---|---|---|---|
| Critique passes first time | 37–38 | about 30–36 | about 0.85 |
| One revision round | 43–44 | about 37–43 | about 1.15 |
| Two revision rounds (like run 5) | 49–50 | about 43–50 | about 1.50 |

All retries come on top of these. ADR-053 allows up to one extra call each for plan and review; intake schema recovery up to 8; Phase 6 verify expansions; Phase 7 attempt retries.

## Against the product limits (60 calls, 30 minutes)

- **Calls.** The 60-call cap fits every no-retry case, but two revision rounds plus a few retries leave only about 10 calls of margin. Judge calls have no constant bound, because they scale with disputes.
- **Time.** The 30-minute (1,800 s) web deadline is the binding limit. Even the best case sits at the edge, because of about 7 minutes of sequential per-unit planning and 3–8 minutes of report export. Any revision round goes over it. The live-smoke runs have a 90-minute allowance that the web product does not.
- **Biggest time levers, none built yet:**
  1. Run the per-unit planning calls, and the slice revisions, concurrently instead of sequentially. 5 calls at about 80 s each would take about 1.5 minutes instead of about 7, and the same applies to the revision rounds. The model calls are independent, and the budget reservations already happen per call. This needs an ADR and a rate-limit check.
  2. Cut revision context and re-critique only the changed units. This is in progress on a branch, unmerged. It saves input tokens and some seconds.
  3. Make report export faster. That was the dominant time cost before fallback v2.
- **Cost** is not the constraint. A full run costs about $1–1.5 off-peak, or $2–3 at peak.
