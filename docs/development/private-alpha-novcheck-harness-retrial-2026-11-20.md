# Novcheck harness live retrial — reconciliation and resource findings

The owner explicitly approved one fresh assessment of the same343word harness
input, at most40remaining calls/169overall,32768output tokens/call and1800seconds.
Job26 `df8fd135e9d84c039e173966dc652504` ran at clean source
`a360ece84a02d36bc49dc57db5635e7bab33c2ff` (application implementation89b4fd1).

**The assessment failed before research. There is no novelty verdict or report.**
Actual usage:7model calls;645.693680seconds; native exit1,cleanup complete,no timeout.
Overall usage is136/169, leaving33unused. The single-submission approval is consumed.
All26failed jobs and original data are preserved. Paid calls are paused; AWS was
not contacted or restarted. No application code, validator or scientific gate was
changed during or after this trial.

## What the live run demonstrated

The normalization instruction correction worked for this input on its first call.
The actual native grounding validator passed; an unknown was retained and no
forbidden unknown attribution was added. Sufficiency and both independent
decompositions also passed. This establishes one real intake success, not general
LLM compliance or an end-to-end harness success.

The three reconciliation proposals failed in turn:

1. Meaningful combination preservation.
2. Material statement/qualifier preservation.
3. Structured feature preservation: `comparative improvement` was omitted from
   mapped feature objects, although it appeared in mapped material text.

The actual persisted normalization CIR and both original decompositions were
reloaded with their real contracts. Replaying all three unchanged returned
proposals through `validate_criticism` reproduced those exact rejections. Mention
in prose does not satisfy the current structured feature contract. This is not a
proven validator bug and does not justify weakening the gate, repairing responses
or retroactively accepting the graph.

## Conditional resource bound

The independent decompositions produced29MCUs/8combinations and21MCUs/6combinations.
The critic proposals contained27,36and36total targets respectively. None was
accepted. Current alpha composition includes each MCU and combination as a target;
Phase7 loops over every target and invokes separate prosecution and defense model
adapters. For a fresh run, if a proposed graph were accepted unchanged:

| Unaccepted proposal | MCUs | Combinations | Targets | Minimum first-pass model calls |
| --- | ---: | ---: | ---: | ---: |
| 1 | 21 | 6 | 27 | 54 |
| 2 | 22 | 14 | 36 | 72 |
| 3 | 22 | 14 | 36 | 72 |

Each bound already exceeds33remaining calls, before research, retries, rebuttals,
judging or reporting. These are code-derived conditional bounds, not executed
calls, accepted graphs, or a claim that every valid decomposition necessarily
needs that many targets. The findings establish a feasibility problem for these
representations under the current call architecture and allowance. Another paid
retry of the unchanged workflow has no demonstrated budget fit.

Review contribution granularity, reliable structured preservation and the
per-target call architecture before further paid work. Arbitrary MCU caps,
ignoring combinations, skipping independent roles, relaxing scientific checks and
increasing the allowance are not authorized by this receipt. Material architecture
changes require the existing independent design/plan and user decision process.

## Evidence and exact checks

Evidence directory:
`.novelty-harness/alpha-evidence/20261115/novcheck-harness-retrial-20261120/`.

- `live-submission-approval.json`: exact question/answer and input SHA256
  `f7aaf733e0f6bb1ba97debfe506853059df28737f862696086dab42271dad0fd`.
- `submission-reservation.json`, `observations.jsonl`, `terminal-reconciliation.json`:
  source, actual stages, dispatch reservations and native exit/cleanup.
- `native-normalization-progress.json`: actual first-response native grounding.
- `native-reconciliation-replay.json`: unchanged real-input/proposal native replay.
- `conditional-resource-projection.json`: exact code hashes, assumptions and bounds.
- `independent-reconciliation-diagnostic-review.md`: independent bounded diagnosis
  READY/supported, SHA256
  `379b3eadcf07a9d8151d7276856a10d74e3d13fccff63e7ac63764e1398b60ca`.

Exact executed commands:

```text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/alpha-novcheck-harness-retrial.py
.venv/bin/python .novelty-harness/alpha-evidence/20261115/novcheck-harness-retrial-20261120/observe.py
.venv/bin/python .novelty-harness/alpha-evidence/20261115/novcheck-harness-retrial-20261120/replay_reconciliation.py
.venv/bin/python .novelty-harness/alpha-evidence/20261115/novcheck-harness-retrial-20261120/close_trial.py
.venv/bin/python .novelty-harness/alpha-evidence/20261115/alpha-novcheck-retrial-terminal-service-restart.py
git diff --check
```

Native failure is the result of the first command's submitted assessment, not a
submission-HTTP failure: submission returned202; the actual worker later exited1.
Observers and diagnostic replay made no model or research calls. The terminal
helper's final stdout initially printed a stale129literal; actual journal totals,
its durable receipt and current state correctly recorded136 and its protected
configuration correctly reduced40to33. This is preserved in
`terminal-operator-output-disposition.json`; the script's print was corrected
without rerunning mutations or changing usage history.

There were no new application changes or tests in this diagnostic closure.
Prior50case guidance verification and static checks retain their original source
and receipt identities. Current application/test/runner/lock/config bytes are
reconciled against that source; documentation-only changes are separate. Required
formal verification/detached acceptance was not performed or waived.

## Delivery state

Protected configuration is33calls,32768output tokens and1800seconds; the original
40call file is backed up at mode0600. Owned loopback service PID48174 runs the same
application at127.0.0.1:8765. Previous47163 was identity-checked and stopped. Page,
login and owned recovery return200; unauthenticated job access401; failed-report
exports404. Refresh used zero model calls. Receipt:
`local-service-novcheck-retrial-terminal-proof.json` in the parent evidence folder.

Dependency readiness for completing this substantive self-assessment is not
established: reconciliation failed and the returned representations do not fit
the unused allowance. This does not erase earlier scoped implementation reviews
or the recorded native workflow proof. Original prerequisite readiness remains
169/274incomplete; Phase8/9/system formal acceptance remainsOPEN. OpenAlex/Crossref
coverage limitations still apply. No new paid submission is authorized or proposed
as a demonstrated feasible next step. No ADR or new implementation is introduced.
