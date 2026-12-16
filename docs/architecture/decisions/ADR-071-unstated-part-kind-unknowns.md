# ADR-071: Record an unstated part kind as an unknown

- Status: **Proposed**. Built on branch `claude/unstated-part-unknowns` only. Not approved, not merged, not selected by any profile. Needs owner acceptance and an independent review.
- Date: 16 December 2026
- Design note: [2026-12-16 unstated part kinds](../../superpowers/specs/2026-12-16-unstated-part-kind-unknowns-design.md)
- Scope: intake prompts (`normalization-v2`, `sufficiency-v2`), the sufficiency ceiling, Gate A, the reader report. No schema change.

## Context

The reference idea is "Sensor controls relay. Timer controls lamp. Sensor enables Timer. Only indoors. The relay controller uses less energy than a fixed timer." It names its sensor only by a general word. An occupancy, daylight or temperature sensor each changes what counts as prior art. No step recorded this. The only unknown saved was "The mechanism by which the sensor enables the timer is not described".

The spec allows this input: no field is mandatory (FR-IN-002, `docs/specs/master-design-spec.md:363`). A partly assessable idea continues and states the limitation (FR-IN-005, `:387`). The normalizer must not add a mechanism (FR-IN-006, `:391`), and the CIR must preserve uncertainty (`:450`). The gap is that the uncertainty about the part's kind is never written down.

## Decision

**Rule.** When a part the idea relies on is named only by a general word, and the part's kind would change what counts as prior art, the normalizer records an unknown in the user's own terms, in exactly this form: "The kind of sensor is not stated." The normalizer still may not add a mechanism or pick a kind (FR-IN-006).

Then:

1. **Sufficiency** treats the unknown as a signal. It is listed in `missing_information`, and a consequence says the findings depend on it.
2. **Gate A** carries it to each target whose own text names the part. It does this as the limiting factor `unstated_part_kind` and as an unresolved question.
3. **The reader report** shows it under what the description leaves open, and says that the findings depend on it.

**What the rule does NOT do.** It does not ask the user. It does not pause or stop the run. It does not search each possible kind. It does not choose, guess or list kinds. It does not lower a verdict that rests on direct earlier work.

**Versions (ADR-008).** `normalization-v1` and `sufficiency-v1` stay byte-identical and are pinned by sha256. `normalization-v2` and `sufficiency-v2` are v1 plus one rule each. They are selected only by an explicit switch, `intake_prompts="intake-v2"`, which defaults to `"intake-v1"`. No execution profile sets it yet, so the product default does not change.

**No schema change.** The unknown is an ordinary string in `CanonicalIdeaRepresentation.unknowns`, `SufficiencySignals.critical_unknowns` and `SufficiencyAssessment.missing_information`. Code recognises it by two things together:

- its exact sentence form, which must name the part in at most four words; and
- the CIR's recorded provenance `prompt normalization-v2;`.

A v1 CIR that happens to hold the same sentence is therefore treated exactly as before. The reader needs no switch, because it acts only when a gate recorded `unstated_part_kind`, and no v1 run can carry that code.

## Design by stage

| Stage | Change | Where |
|---|---|---|
| Sentence and gating helpers | `part_kind_name`, `part_named_in`, `part_kind_rule_applies`, `part_kind_unknowns` | `src/novelty_harness/domain/part_kinds.py` |
| Prompts | v2 texts and the `INTAKE_PROMPTS` switch table | `src/novelty_harness/intake/prompts.py:29-62` |
| Normalizer | Switch at `normalization.py:63`, version chosen at `:72`. Under v2, `validate_part_kind_unknowns` (`:54`, called at `:82`) rejects a part not named in the input as whole words. Examples: "occupancy sensor" when the input says only "sensor", or "thermistor". This is the FR-IN-006 guard. | `src/novelty_harness/intake/normalization.py` |
| Sufficiency | Ceiling at `sufficiency.py:111-114`: adds the unknowns to `missing_information` and adds the consequence. The existing rule that any CIR unknown caps the state at ASSESSABLE (`:96`) still applies. Provenance names the actual prompt version (`:123`). Analyzer switch at `:158`. | `src/novelty_harness/intake/sufficiency.py` |
| Pipeline | `UnderstandingComponents(intake_prompts=...)` at `pipeline.py:80-87`, passed to both steps at `:111` and `:120` | `src/novelty_harness/intake/pipeline.py` |
| Gate A | `_unstated_part_kinds` (`gates.py:89`) matches the part against the target profile's own text: label, statement, purpose, object, mechanism, context, effect, features and relationships. `gates.py:173-175` adds the limit; `:211` adds the open question. Nothing is added to `missing_fields`, so no `InputClarificationNeed` is created (`:214`). | `src/novelty_harness/adjudication/gates.py` |
| Frozen findings | Unchanged. CIR unknowns already belong to the frozen unresolved questions (`evidence/graph/phase7_store.py:2027`). | none |
| Reader | `LIMITATION_WORDS["unstated_part_kind"]` (`reader.py:134`). After the "details the description leaves open" count, one line per open kind (`reader.py:746-752`): "- The kind of sensor is not stated. The findings depend on which kind is meant. [U]". `minimal.py:102-104` and `uncertainty.py:110` already list CIR unknowns and are unchanged. | `src/novelty_harness/reporting/reader.py` |
| Over-reach scoring | `score_part_kind_answer` (found / missed / over-reach) | `src/novelty_harness/evaluation/part_kinds.py` |

**Why a limit, not a missing field.** Gate A's clarification path puts a field into `missing_fields`. The verdict policy then requires `not gate_a.missing_fields` (`adjudication/policy.py:73-77`), and Gate D adds `input_clarification_required` (`gates.py:724-725`). Either one would make every target that names the part UNASSESSABLE, even when direct earlier work exists. Earlier work with any kind of sensor already anticipates a claim about "a sensor". So a missing field would contradict two AGENTS.md rules: "Direct earlier precedent can justify a negative novelty finding faster" and "Missing detail != novelty". As a limit, the unknown:

- leaves negative findings possible;
- blocks STRONG_EVIDENCE_OF_NOVELTY, because that verdict requires no limitations;
- appears in every positive finding's limitations.

**Owner decision requested.** Should the unknown instead raise a missing field and an input need? That would be a one-line change at `gates.py:175`.

## Consequences

- A v2 run's findings for the named parts say that they depend on the unstated kind. Search planning is unchanged.
- The model may over-reach, recording unknowns for parts whose kind does not matter. Code cannot judge relevance. It enforces only the sentence form, that the part uses the user's own words, and the version gate. The offline over-reach set and the sized paid check (see the design note) measure the prompt.
- If this ADR is rejected, remove the v2 texts, the switch, `domain/part_kinds.py`, `evaluation/part_kinds.py`, the Gate A helper and the reader line. No v1 artifact depends on them.
