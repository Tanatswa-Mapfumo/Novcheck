# Private alpha normalization attribution guidance correction

Scope: focused local correction under the owner's standing instruction to fix
workflow issues promptly with proportionate verification. The separately approved
Novcheck harness self-assessment consumed its single submission: job25 failed
normalization after3paid calls,129/169overall,40unused. No new paid submission,
input edit, AWS action, native validator or scientific gate change is authorized.

## Reproduced defect and dependency readiness

At clean26014d1392e68584b43ce1d36a4fd4fef5d0e2ca, the approved343word harness input
received three schema-valid normalization proposals. Each had exact original-text
material values, one matching attribution for every material value, and two extra
attributions for `explicit_unknowns.0` and `.1`. Replaying the unmodified proposals
through the actual native `validate_extractive_grounding` reproduces the exact-set
rejection. No search, adjudication or report ran; actual native exit1,cleanuptrue,
342.300283seconds. All originals and model outputs remain preserved in job25.

The native validator deliberately requires an exact attribution set for10material
fields: problem, target_users_or_context, domains, application_setting, mechanism,
relationship_statements, extracted_claims, advantage_statements, constraints and
user_supplied_evidence. Unknowns/ambiguities remain separate and are preserved in
CIR. Both the base instruction and alpha-owned fixed first/retry feedback refer
to "material" without enumerating that boundary. The model repeatedly attributed
explicitly supplied unknowns as well. This is a demonstrated instruction ambiguity;
clarification does not prove that a live model will subsequently comply.

## Decision

Expand only the alpha's fixed `EXACT_ATTRIBUTION_REQUIRED` instruction in
`web/semantic.py`. Enumerate the4scalar and6array material fields; require exactly
one attribution for each populated scalar and each array item with numeric dot
paths, exact field/excerpt equality and original-text support. No attribution for
absent/null values, explicit_unknowns, ambiguities, metadata or the attribution
container. Preserve unknown/ambiguous content in its separate fields; never remove
uncertainty to manufacture a valid result. The existing instruction is already
used on first normalization request and exact native retry feedback, so one fixed
clarification covers both. It applies to the existing exact task/model branch.

Do not change native models/validator, version checks, schemas, persisted records,
base normalization prompt, retry policy/version/count, response contents, accepted
stage replay, other roles, budgets or validators. Do not drop extra output fields,
coerce responses or retroactively accept any failed proposal. Native failure
remains explicit. No schema migration, new dependency or ADR is required because
no persisted contract or scientific meaning changes.

## Proof and limits

Test-first the alpha-owned trusted instruction on both initial and recovery calls:
all ten material field names and the excluded uncertainty fields are explicit;
the rejected proposal remains untrusted and native grounding still rejects extra
unknown attributions. A separate valid recorded fixture preserves explicit unknowns
without attaching forbidden paths; the real normalizer must retain them in CIR.
Retain all existing three-attempt failure, cancellation/provider/budget, prompt/data
isolation, unknown-error/version and native material-grounding controls.

Complete affected owners: semantic recovery, critic recovery, native normalization
and Phase2 understanding pipeline; add the existing production recorded HTTP
preparation-failure consumer. Native report/persistence/research modules remain
unchanged; no26minute report repeat or historical campaign is warranted. Use finite
explicit offline/plugin/socket checks with source/exit/phase receipts and complete
Ruff/format/strict Pyright. Separate independent architecture, plan and implementation
reviews required. A passing clarification test proves local instruction/contract
coverage, not live model reliability or a novelty result. Master §§9/10 and
INV05/12/15, ADR044 and original overall readiness/formal acceptance stay intact.
