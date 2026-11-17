# Planner query-accounting clarification

The latest exact baseline operation (`15de9ed8db5c47f2b9312fa83fed2887`, clean
f9452f5) passed native preparation into one MCU/no combinations and nine plausible
evidence-family branches. The planner returned complete JSON: input2454/output7616
supplied tokens, finishstop,6936 final-content characters, PlanProposal schemaVALIDATED.
Its19intents/0omissions could not satisfy the99 required branch/family accounting slots.
Reconstructing its actual native ResearchPlan and calling validate_strategy reproduces
exact ValueError: every plausible branch needs diverse queries and explicit omissions.
The child exited1/cleanuptrue398.261772seconds. All20 failed jobs remain preserved;
89actual dispatches count toward111, leaving22. No accepted report exists.

The correction changes only fixed trusted provider guidance for plan_research, in
`src/novelty_harness/providers/deepseek.py`. Each plausible supplied branch must account
for every schema QueryFamily using one-or-more actual intents OR exactly one justified
omission, never both; at least two distinct queried families/texts remain required.
Empty omissions are valid only if every family is queried for every branch. Meaningful
queries cannot be omitted for output/budget savings, nor branches excluded for provider
availability. All supplied applicability/material relationships remain. Multiple legitimate
intents in one family remain allowed. No missing row is fabricated or appended by code.

No schema, prompt version, native runner, role, retry, batching, review, validator,
freeze/report gate, provider/model, deadline, document/search limit or output ceiling
changed. Only the planner task gets this guidance; other role requests stay unchanged.
The independent whole-plan critic remains required. This fits approved alpha Tasks1–2
and preserves master§§15–16/FR-SRCH-001–004, FR-AUD-001/FR-OBS-002. No new user decision
or ADR is required under the independent scoped design/test-plan READY32283e... record.
Full review path: .novelty-harness/alpha-evidence/20261115/independentalpha-query-accounting-guidance-design-review.md.

New regression in `tests/contract/test_deepseek_provider.py` uses the actual native
SearchStrategist/SemanticRunner and real DeepSeek adapter over recorded HTTP. It proves
that a schema-valid missing-omission plan still raises the unchanged native ValueError,
checks the emitted planner contract and verifies an unrelated role lacks that guidance.
Missing-guidance RED was observed in query-accounting-guidance-red-01; the native
rejection already worked and was never weakened.

Complete14alpha owners plus the complete12-case native strategist owner passed178cases
and534phases in19.61seconds (coordinator20.151seconds), actualexit0/sourceunchanged:
query-accounting-full-green-01. Exact launched child command:

```sh
.venv/bin/python -B -m scripts.recovery.pytest_child \
  .novelty-harness/alpha-evidence/20261115/query-accounting-full-green-01/job.json
```

All15complete-owner selectors and source/environment/phase/receipt bindings remain in
that directory. Explicit offline plugins/default Internet block and credential-scrubbed
environment retained; one expected warning proves non-loopback blocking. Exact Ruff
check/format30files, configured strict DeepSeek+web Pyright and JavaScript commands in
query-accounting-static-final.json: allactualexit0, strict0errors/warnings/info.
These controls add nothing to the distinct274-node prerequisite manifest; its169 eligible
original identities remain incomplete. No formal acceptance is inferred.

The exact same baseline,32768output limit and1800-second deadline may continue within
22remaining calls/111overall after the scoped implementation disposition. Prior80-call
case-selection and65-call explicit-output approval records remain historical, not reset
allowances. Larger plan compliance/live-report success is still unproven. AWS untouched;
native prerequisite readiness and comprehensive formal acceptance remain OPEN.

Independent implementation PASS, Critical0/Important0: `independentalpha-query-accounting-guidance-implementation-review.md`, SHA256 `ba348bddc8318a11ea5ee14820bae0755f15a28b7fb9718e9b26fc8b5371950f`. No additional paid allowance or claim of native/live/formal acceptance.

## Full existing native postconditions made explicit

The next baseline operation49ce0912bc4d455a9d3a43fc2a044d92 atcleanac2afd2
returned99intents/noomissions, so accounting guidance produced complete family coverage.
Transport succeeded with12,550 supplied output tokens/33,731 final characters,
finishstop and PlanProposal schemaVALIDATED. Nativevalidate_strategy correctly rejected
relationship queries lacking required terms. Offline checks found9such relationship
violations,9historical-term violations and9COMBINATION queries without a real reference
when the actual graph had no combinations. Exit1/cleanuptrue302.370841seconds. No
accepted report exists;96actual calls/21failed jobs are preserved,15remain within111.

The supplement adds only fixed planner-task guidance for the remaining existing native
contracts: globally unique query IDs/real branch references; nonempty relationship
terms in query text adding lexical perspective beyond concept words; genuine historical
terms in text beyond both concepts and canonical-query words; actual supplied combination
reference or justified omission; filters only from explicit CIR constraints, cutoff
compiled natively. Concept-list manipulation, padding and validator-evasion omissions
are forbidden. Native semantic critique and all validators stay unchanged. No new
runner, recovery, batching, schema, phase, model, search/document limit or budget.

Independent scoped design/test plan READY473052...:
independentalpha-planner-native-contract-design-review.md. Six intended REDs at
planner-native-contract-red-01 follow real native guard rejection, not malformed
ID/schema fixtures. The regression checks full emitted guidance while unchanged native
SearchStrategist still rejects invalid relationships, history, combo, filter, duplicate
query ID and unknown branch. Complete184cases/552phases PASS20.06seconds, actualexit0/
sourceunchanged, coordinator20.647seconds, planner-native-contract-full-green-01.
Exact launched child:

```sh
.venv/bin/python -B -m scripts.recovery.pytest_child \
  .novelty-harness/alpha-evidence/20261115/planner-native-contract-full-green-01/job.json
```

All15complete-owner selectors/source/environment/phase/receipt files retained; offline
explicit plugins/default Internet block maintained. Exact Ruff/format30files/strict
DeepSeek+web Pyright/JavaScript commands at planner-native-contract-static-final.json
all exit0, strict0diagnostics. This is development evidence only; native readiness,
actual-report proof and formal acceptance remain separate/open. Source and all prior
failed artifacts are preserved; AWS untouched.

Full planner-contract supplement independent implementation PASS, Critical0/Important0: `independentalpha-planner-native-contract-implementation-review.md`, SHA256 `ad118c8886c9cd200ee1e15c792e6e7cd4fed62a8da23513a5142a836b9ecb0e`. All native gates stay unchanged; no additional paid authority or actual-report/formal acceptance inferred.
