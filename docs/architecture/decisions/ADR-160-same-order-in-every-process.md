# ADR-160: The same order in every process

- Status: **Proposed**. Built at 0 paid calls on the lead thread's order of 1 January 2027. It changes the bytes of model requests in new runs, so it needs the cloud's review, the Mac's review and the owner's card.
- Branch: `claude/v12-same-order`, on d6d6f61c.
- It is a plain fix: no setting turns it on or off.
- Date: 1 January 2027.

## Context

Python orders the strings of a set differently in every process. Two places walked such a set while building a part, and the order went on into the part's features, and from there into the prompts:

1. `mcu/reference_reconciliation.py`, `_routes`: a part that is not split gets every source fact routed to its one group. The facts were taken from a set.
2. The same file, `construct_reconciliation`: features attached to a part from a context candidate were added in the order of a set.

Two files list coverage rows whose sets were written in the set's own order: `phase3/preflight_coverage.json` and `phase4/coverage_matrix.json`.

Measured on the recorded reference run, with ids, clock and answers held fixed: between two processes (hash seeds 1 and 2), 21 of 26 model requests differed. So two runs of one idea did not ask the model the same questions, a provider's prompt cache was missed without cause, and a test that compares two arms would compare their feature order too.

## Decision

1. `_routes` keeps the inventory's order.
2. The attached features are added in the plan's order. The set stays for the checks only.
3. The two files are written through `canonical_row`, which sorts sets. Their content is the same.

## What changes in a new run

- The order of a part's features, where the part was not split or has attached features. It is one of the orders that were possible before; now it is always the same one.
- Everything computed from that order: the part's version and the ids and hashes built from it, lists that follow the features (reconciliation, search plan concepts, mappings, comparisons, classifications), prompts that show features, and the hashes of those prompts.
- The order inside the coverage rows of the two files.

Which features a part has, which checks refuse a plan, and every rule, gate and verdict are unchanged. A model may answer a differently ordered prompt differently; that was already so between any two runs.

## Saved runs

Nothing sealed is rewritten. Parts are constructed only when a new run is built; a saved run's parts are loaded as they were saved, and its ids are not worked out again. Checked at 0 calls: a full recorded run made by the code before this change was reported again from its frozen store, once with the old code and once with this one, in two processes with different seeds. No path was found that resumes a run stopped halfway, so the two orders cannot mix inside one run. The reader report, its evidence file and the full report in Markdown are byte-equal. The JSON and YAML reports are equal except for the time of writing and the ids made from it.

## Tests

`tests/integration/test_same_order_in_every_process.py` starts three processes with three hash seeds:

- the recorded reference run, from the first understanding step to the last judge: every model request and every search request byte-equal, and the two coverage files equal. Without the first fix 21 requests differ; without the third the two files differ;
- a plan that attaches features from a context candidate: the features stand in the plan's order and the requests showing them are byte-equal. It fails without the second fix.

Limits: a set is caught only if it reaches one of these requests and holds two things or more in this recording. Not covered: the report's own model steps, retries and re-asks the recording does not need, the typed decomposition, follow-up research, and the older profile `legacy-v1`.

**The typed decomposition**, which the test above does not reach, was checked once by the first build thread, at 0 calls: its rehearsal with all eleven rules, under three seeds, with ids and clock fixed. Without this change 33 of 38 model requests differed between processes, everything from the structural review on. With 58ccecf4 merged, 0 of 61 differed.

The second reader's read (at 58ccecf4): CONFORMING WITH FINDINGS, nothing blocking. Under six seeds the old code asked in six different ways and the new code in one. Part and feature ids are unchanged; only the order of features and the construction id move. Its one finding is the store hash, named below.

## The same pattern elsewhere

Looked for in three ways: every file and table of the recorded run compared across three seeds, every place in `src` that walks a set or writes a model in JSON mode, and a separate review. In the reference profile, which the recorded run and the live runs use, nothing else was found that reaches a model request.

**So "every process" holds for the reference profile only.** The places below still write a set in its own order. They are left as they are (the lead thread's ruling of 1 January 2027):

- `application/phase7_model_adapter.py`, `_packet_block`: without the compact display, the advocates' and judges' requests show the packet through a JSON-mode dump. Its planned families, strategies and attempted sources then change order with the process. That is the older profile `legacy-v1`, the web application's default. The comment there keeps those bytes on purpose (ADR-049). No live run uses this profile. Before the web application's default is ever used for a real run, either the default becomes the reference profile or this path is fixed.
- `adjudication/batch_prompts.py`, the packet form `legacy-json-v1`: the same dump, kept for stored configurations.
- `application/phase7_execution.py`, `completed_invocation`: the request hash recorded for a port that is not a model adapter is taken over what the caller hands in, which can be such a dump.
- `research/adaptive/pipeline.py`, the trace event's `providers_attempted`: only in `trace.jsonl`.
- `research/screening.py`, the older screening path's `coverage_matrix.json`: the same writer as above, not used by the recorded run.
- The hash of the evidence store, `frozen_store_sha256`: the store holds clock times, and SQLAlchemy creates the indexes of three tables (`graph_edges`, `verified_edges`, `phase6_assessment_candidates`) in the order of memory addresses, so no hash seed holds it still. Only the separate report step reads the hash, and compares one saved store with what its own paid step printed. It reaches no model request, id, gate or report text.
