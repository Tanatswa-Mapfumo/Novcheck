# ADR-071: Record an unstated part kind as an unknown

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmB6GF5PZw6vHNXiaKx5jYVV answered 2026-12-16T08:04:39Z (answer cmsg_013vPvbKqECnSwXDG4Wp1FhmWjXJ6WVuMh3y77efMhxoyG): "Record it and tell the reader". Accepted as designed at 20e8d74, with the limit `unstated_part_kind` (not a missing field); independently reviewed CONFORMING. Recorded in `docs/development/private-alpha-status.yaml` `unstated_part_decision_20261216`. Not covered: asking the user or pausing, searching each reading, the paid flooding check (own card), any paid run. **Code not on main.** It travels in the search part (`claude/v7-search`, now `claude/v9-search`). The Mac's review of 27 Dec found that leaving part-kind sentences out of every Gate A keyword check made Gate A less cautious for topology and relationship direction (finding 1). The fix of 27 Dec (below, Gate A row) is **Proposed** until the Mac reviews it again. Finding 2 (an ungrounded sentence is deleted, not kept) is an open owner question, recorded under "Open owner question" below; the code keeps the approved behaviour.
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
3. **The reader report** shows it under what the description leaves open, and names the parts whose findings depend on it.

**What the rule does NOT do.** It does not ask the user. It does not pause or stop the run. It does not search each possible kind. It does not choose, guess or list kinds. It does not lower a verdict that rests on direct earlier work.

**Versions (ADR-008).** `normalization-v1` and `sufficiency-v1` stay byte-identical and are pinned by sha256. `normalization-v2` and `sufficiency-v2` are v1 plus one rule each. They are selected only by an explicit switch, `intake_prompts="intake-v2"`, which defaults to `"intake-v1"`. No execution profile sets it yet, so the product default does not change.

**No schema change.** The unknown is an ordinary string in `CanonicalIdeaRepresentation.unknowns` and `SufficiencyAssessment.missing_information`. Code recognises it only when all three of these hold:

- the sentence form matches, which must name the part in at most four words. Runs of whitespace and a lower-case leading "the" are tolerated;
- the part is named, as whole words, in the user's input;
- the CIR's recorded provenance is `prompt normalization-v2;`.

A v1 CIR that happens to hold the same sentence is therefore treated exactly as before. The reader needs no switch, because it acts only for parts whose finding carries `unstated_part_kind`, and no v1 run can carry that code.

**Ungrounded sentences never abort a run, and never enter the record.** Examples are a plural ("sensors"), a paraphrase, or a chosen kind ("occupancy sensor"). The native normalization flow has no re-ask for grounding failures; the alpha re-proposal loop is outside it. So the second option was chosen: the sentence is removed from `explicit_unknowns` and from the CIR unknowns. No kind the model chose itself enters the idea record (FR-IN-006). The removal is recorded as a `PART_KIND_UNGROUNDED` diagnostic on the normalizer. That diagnostic is only logged, as a warning, until a schema change persists it.

**Sufficiency-v2 does not ask the model to copy the unknown.** The ceiling already adds it to `missing_information` and removes duplicates. The v2 text only says the unknown bounds comparison and is not novelty. Dropping the word "verbatim" also keeps the DeepSeek adapter from appending its verbatim-extraction block to this task.

## Design by stage

| Stage | Change | Where |
|---|---|---|
| Sentence and gating helpers | `part_kind_name` (`:20`), `part_named_in`, `part_kind_rule_applies`, `grounded_part_kind` (`:51`), `part_kind_unknowns` (`:57`) | `src/novelty_harness/domain/part_kinds.py` |
| Prompts | v2 texts and the `INTAKE_PROMPTS` switch table | `src/novelty_harness/intake/prompts.py:29-62` |
| Normalizer | Switch at `normalization.py:68`, version chosen at `:78`. Under v2 (`:88-96`), `ungrounded_part_kind_unknowns` (`:58`) finds sentences whose part is not in the input. Examples: "occupancy sensor" when the input says only "sensor", "sensors", or "thermistor". These are removed from the unknowns and logged as diagnostics. This is the FR-IN-006 guard: a chosen kind never becomes a part-kind unknown. | `src/novelty_harness/intake/normalization.py` |
| Sufficiency | Ceiling at `sufficiency.py:111-114`: adds the unknowns to `missing_information` and adds the consequence. The existing rule that any CIR unknown caps the state at ASSESSABLE (`:96`) still applies. Provenance names the actual prompt version (`:123`). Analyzer switch at `:158`. | `src/novelty_harness/intake/sufficiency.py` |
| Pipeline | `UnderstandingComponents(intake_prompts=...)` at `pipeline.py:80-87`, passed to both steps at `:111` and `:120` | `src/novelty_harness/intake/pipeline.py` |
| Gate A | `_unstated_part_kinds` (`gates.py:95`) matches the part against the target profile's own text: label, statement, purpose, object, mechanism, context, effect, features and relationships. `gates.py:196-201` adds the limit; `:237` adds the open question. Nothing is added to `missing_fields`, so no `InputClarificationNeed` is created (`:220`). Recognised part-kind sentences are left out of the keyword check for "mechanism" only (`gates.py:157-166`, used at `:183`). For example, "The kind of drive mechanism is not stated." does not make a target INSUFFICIENT. The checks for "topology" and "relationship direction" still read every unknown, as before ADR-071, so a sentence such as "The kind of network topology is not stated." still marks a combination's topology unknown (fix of 27 Dec after the Mac's review, finding 1; tests in `tests/unit/adjudication/test_gate_a_part_kind.py`). | `src/novelty_harness/adjudication/gates.py` |
| Frozen findings | Unchanged. CIR unknowns already belong to the frozen unresolved questions (`evidence/graph/phase7_store.py:2027`). | none |
| Reader | `LIMITATION_WORDS["unstated_part_kind"]` (`reader.py:134`). After the "details the description leaves open" count, one line per open kind (`reader.py:772`). A kind is listed only if a part's gate recorded it and that part's finding carries the limit (`_View.open_part_kinds`, `:380`). The line names those parts: "- The kind of sensor is not stated. The findings for "Sensor controls relay" depend on which kind is meant. [U]". `minimal.py:102-104` and `uncertainty.py:110` already list CIR unknowns and are unchanged. | `src/novelty_harness/reporting/reader.py` |
| Over-reach scoring | `score_part_kind_answer` (found, missed, over-reach). Its tests feed stub answers, so they test only the scorer and the grounding (`tests/unit/intake/test_part_kind_scoring_and_grounding.py`). | `src/novelty_harness/evaluation/part_kinds.py` |

**Design choice (recorded): a limit, not a missing field.** Gate A records `unstated_part_kind` as a limiting factor and an open question. This matches the option text of the owner's card: the report states what is left open and that the findings depend on it. A missing field would make every part that names the general word UNASSESSABLE, and the card does not say that. The mechanics are as follows. Gate A's clarification path puts a field into `missing_fields`. The verdict policy then requires `not gate_a.missing_fields` (`adjudication/policy.py:73-77`), and Gate D adds `input_clarification_required` (`gates.py:728-729`). Either one would make every target that names the part UNASSESSABLE, even when direct earlier work exists. Earlier work with any kind of sensor already anticipates a claim about "a sensor". So a missing field would contradict two AGENTS.md rules: "Direct earlier precedent can justify a negative novelty finding faster" and "Missing detail != novelty". As a limit, the unknown:

- leaves negative findings possible;
- blocks STRONG_EVIDENCE_OF_NOVELTY, because that verdict requires no limitations;
- appears in every positive finding's limitations.

Changing this later is one line at `gates.py:201`. The owner accepted this choice on 16 Dec (status above).

## Open owner question (Mac review of 27 Dec, finding 2)

`normalization.py:91-102` deletes an ungrounded part-kind sentence, such as the plural "The kind of sensors is not stated.", instead of keeping it as an unknown. That is the behaviour the owner accepted on 16 Dec ("Ungrounded sentences never abort a run, and never enter the record", above). The reason is FR-IN-006: a chosen kind ("The kind of thermistor is not stated." for an input that says "sensor") must not enter the idea record. Keeping such a sentence as a plain unknown would make the run more cautious: it caps sufficiency at ASSESSABLE, and Gate A reads it in its keyword checks. But it would also let a part name the model chose enter the record, which the accepted decision rules out. So the code is unchanged, and the choice is the owner's:

- **Keep as decided (recommended for now).** The sentence is removed and logged as `PART_KIND_UNGROUNDED`. The run loses an uncertainty the model saw, but no invented name enters the record.
- **Keep it as a plain unknown.** It is more cautious, but a chosen kind or paraphrase can enter the CIR. This needs this ADR amended and a new owner answer.
- **Keep only plurals of a word in the input** (for example "sensors" for "sensor") as a plain unknown, and remove the rest. This is a middle way, about half a day with tests. It still needs an owner answer.

## Consequences

- A v2 run's findings for the named parts say that they depend on the unstated kind. Search planning is unchanged.
- The model may over-reach, recording unknowns for parts whose kind does not matter. Code cannot judge relevance. It enforces only the sentence form, that the part uses the user's own words, and the version gate. **Flooding goes unmeasured until the paid check.** The offline tests use stub answers, so they cannot show it. The design note pre-registers the pass mark: across the 11-idea set, the 4 ideas that name their parts and the 3 kind-irrelevant ideas get no part-kind unknown, and the 4 kind-matters ideas get exactly one each, for the expected part.
- If this ADR is rejected, remove the v2 texts, the switch, `domain/part_kinds.py`, `evaluation/part_kinds.py`, the Gate A helper and the reader line. No v1 artifact depends on them.
