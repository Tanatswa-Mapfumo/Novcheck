"""Every check a Phase 7 role answer must pass, stated once for the prompts.

Each rule pairs the instruction sentence a role prompt states with the exact validator
messages that enforce it. ``tests/unit/adjudication/test_output_rules.py`` keeps the
two in step: every PHASE7_MESSAGES constant and every ``raise ValueError("...")``
literal of the validator modules is owned by exactly one rule or listed as not
model-facing, every stated message is still raised, and each role prompt holds exactly
the rules of that role. The test does not prove which roles can reach a message; the
role lists here are by reading. Adding a validator message without stating it fails.

The rules only describe the unchanged validators (p7-validators-v2); they add none.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

RuleRole = Literal["PROSECUTION", "DEFENSE", "REBUTTAL", "JUDGE"]
RULE_ROLES: tuple[RuleRole, ...] = ("PROSECUTION", "DEFENSE", "REBUTTAL", "JUDGE")
_ALL: frozenset[RuleRole] = frozenset(RULE_ROLES)
_CASES: frozenset[RuleRole] = frozenset({"PROSECUTION", "DEFENSE"})
_CITING: frozenset[RuleRole] = frozenset({"PROSECUTION", "DEFENSE", "REBUTTAL"})


@dataclass(frozen=True, slots=True)
class OutputRule:
    rule_id: str
    roles: frozenset[RuleRole]
    text: str
    # Exact validator messages that reject an answer breaking this rule.
    messages: frozenset[str]


OUTPUT_RULES: tuple[OutputRule, ...] = (
    OutputRule(
        "scope",
        _ALL,
        "Every record you return, including each nested argument, point, input need, "
        "research gap, Gate D basis and counterfactual, repeats the packet's exact "
        "assessment_id, assessment_context_id and phase6_snapshot_id and the target_id "
        "of the case it belongs to, and that target_id is a target of the TARGET INDEX.",
        frozenset(
            {
                "Role proposal scope differs from the case packet",
                "Challenge scope differs from prosecution case",
                "Defense point scope differs from defense case",
                "Input clarification scope differs from packet",
                "Research gap scope differs from packet",
                "Proposed need/gap has foreign target",
                "Gate D external fact basis has foreign scope",
                "Judge proposal scope differs from packet arguments",
                "Counterfactual scope differs from case packet",
                "Counterfactual target is absent from packet",
                "Gate C judge finding has foreign scope",
                "Gate D judge finding has foreign scope",
                "Input need differs from gate target",
            }
        ),
    ),
    OutputRule(
        "need-gap-ids",
        _ALL,
        "input_need_ids lists exactly the need_id of each input_needs entry and "
        "research_gap_ids exactly the request_id of each research_gaps entry, each once "
        "and in the same order; no need_id or request_id repeats. Other answers about the "
        "same target are joined with yours and an ID they use with different content is "
        "rejected, so begin every need_id and request_id with this answer's stage and role "
        "(prosecution, defense, rebuttal-prosecutor, rebuttal-defender, or judge followed "
        "by the label and argument_id of the first entry in blinded_arguments) and then "
        "the full target_id, for example "
        "prosecution-<target_id>-gap-1.",
        frozenset(
            {
                "Need/gap references must exactly match typed proposed content",
                "Proposed need/gap IDs must be unique",
                "Gap references differ from typed proposed content",
                "Input need ID conflicts",
                "Proposed input need ID conflicts",
                "Proposed research gap ID conflicts",
            }
        ),
    ),
    OutputRule(
        "input-need",
        _ALL,
        "An input need is for missing claimed meaning only: material_gate A, and at least "
        "one entry in missing_input_fields or unresolved_structure. Never request research "
        "to define the user's claim.",
        frozenset({"Input clarification must name missing input or structure"}),
    ),
    OutputRule(
        "gap-links",
        _ALL,
        "A research gap's linked_comparison_ids are comparison IDs listed for its own "
        "target in the TARGET INDEX, and its linked_argument_ids are argument IDs of this "
        "answer (for a judge: the displayed argument IDs); neither list repeats an ID.",
        frozenset(
            {
                "Research gap comparison link is absent from packet target",
                "Research gap argument links must be unique",
                "Proposed research gap links absent role argument",
            }
        ),
    ),
    OutputRule(
        "gap-gate",
        _ALL,
        "A research gap's material_gate is B when the evidence may exist but was not "
        "found or searched (coverage, terminology, adjacent domains, patents, products, "
        "software), or C when a comparison of that target stays unresolved. Gate D is allowed "
        "only for a target that has a basis on the GATE D EXTERNAL FACT BASES line: copy "
        "that basis exactly into external_fact_basis, set missing_prior_art_reference to "
        "its source_version_id (its source_id when that is null), set linked_comparison_ids "
        "to its comparison_ids, and use gap_type ACCESS for UNASSESSED_IMPLEMENTATION, "
        "CHRONOLOGY for SOURCE_CHRONOLOGY or CONTRADICTORY_EVIDENCE for "
        "SOURCE_CONTRADICTION. When that line says none, no Gate D gap is possible. A gap "
        "with gate B or C has external_fact_basis null, and a target with an input need "
        "has no Gate D gap.",
        frozenset(
            {
                "Gate D research needs a missing prior-art reference",
                # Store check (Phase7AuthorityError, terminal, phase7_store.py).
                "Gate A clarification prevents external Gate D research",
                "Gate D external basis cannot label another gate",
                "Gate A does not permit a comparable Gate D target",
                "Gate D research requires a typed external fact basis",
                "Gate D external fact basis does not bind a defined contribution",
                "Gate D external fact basis differs from request references",
                "Gate D external fact basis lacks an unassessed source in Phase 6",
                "Gate D external fact basis lacks a verified source contradiction",
                "Gate D external fact basis lacks uncertain external chronology",
            }
        ),
    ),
    OutputRule(
        "citations",
        _CITING,
        "comparison_ids are classification_id values listed for the same target in the "
        "TARGET INDEX, never edge, source, version or passage IDs. source_ids, "
        "source_version_ids, passage_ids and graph_relation_ids may name only the source, "
        "the version, the cited passages and the listed relations of a comparison the same "
        "record cites; a record that cites no comparison leaves them all empty. No ID "
        "repeats within a list. Rows marked NOT CITABLE are never cited.",
        frozenset(
            {
                "Role citation IDs must be unique",
                "Role comparison ID is absent from the packet target",
                "Role citation requires a packet comparison ID",
                "Role source ID is absent from its packet comparison",
                "Role source version ID is absent from its packet comparison",
                "Role passage ID is absent from its packet comparison",
                "Role graph relation ID is absent from authorized packet relations",
            }
        ),
    ),
    OutputRule(
        "no-comparison-target",
        _ALL,
        "A target shown with comparisons=NONE has no committed comparison, so nothing "
        "about it cites a comparison, relation, source, version or passage: a prosecution "
        "challenge for it is UNRESOLVED_CHALLENGE, a defense point for it is UNRESOLVED, "
        "a rebuttal about it cites none, and a judge puts none of its IDs in "
        "phase6_basis_ids and returns no counterfactual. Record its missing evidence as "
        "research gaps with gate B (gate D only if the GATE D EXTERNAL FACT BASES line "
        "lists a basis for it) and missing claimed meaning as input needs.",
        # The case messages; the rebuttal and judge parts are enforced by the messages
        # of the citations, judge-basis and judge-counterfactual rules.
        frozenset(
            {
                "A target without a packet comparison permits only an unresolved challenge",
                "A target without a packet comparison permits only an unresolved defense point",
            }
        ),
    ),
    OutputRule(
        "direct-challenge",
        frozenset({"PROSECUTION"}),
        "A DIRECT_CHALLENGE cites exactly one comparison of its own target; never stitch "
        "several comparisons or sources into one precedent.",
        frozenset(
            {
                "One direct challenge cannot stitch multiple comparisons",
                "A direct challenge must cite exactly one packet comparison",
            }
        ),
    ),
    OutputRule(
        "case-ids",
        _CASES,
        "Within a case every argument_id (prosecution) or defense_id (defense) is unique.",
        frozenset({"Challenge IDs must be unique", "Defense IDs must be unique"}),
    ),
    OutputRule(
        "case-version",
        _CASES,
        "Each role case sets prompt_version to exactly the version named in these instructions.",
        frozenset({"Prosecution prompt version is stale", "Defense prompt version is stale"}),
    ),
    OutputRule(
        "case-targets",
        _CASES,
        "Return exactly one role case for each selected target and none for any other target.",
        frozenset(
            {
                "Batch must cover each exact selected target once",
                "Role response differs from the explicitly selected target",
            }
        ),
    ),
    OutputRule(
        "rebuttal-links",
        frozenset({"REBUTTAL"}),
        "dispute_ids and argument_ids are both non-empty and repeat no ID; argument_ids "
        "name only arguments of the selected dispute.",
        frozenset(
            {
                "Rebuttal must name a dispute and an argument",
                "Rebuttal links must be unique",
                "Rebuttal links differ from validated dispute arguments",
            }
        ),
    ),
    OutputRule(
        "judge-groups",
        frozenset({"JUDGE"}),
        "Put each displayed argument ID in at most one of accepted_challenge_ids, "
        "rejected_challenge_ids and uncertain_challenge_ids, and use no other ID there. "
        "Return only the finding fields of the schema.",
        frozenset(
            {
                "Judge proposal cites an absent or contradictory argument",
                "Judge proposal contains forbidden authority fields",
            }
        ),
    ),
    OutputRule(
        "judge-basis",
        frozenset({"JUDGE"}),
        "phase6_basis_ids contain only this target's comparison classification_id values, "
        "their cited passage IDs or their listed relation edge IDs.",
        frozenset(
            {
                "Judge proposal cites Phase 6 ID absent from target packet",
                "Gate C judge cites absent Phase 6 evidence",
            }
        ),
    ),
    OutputRule(
        "judge-gates",
        frozenset({"JUDGE"}),
        "proposed_gate_c may be DIRECT_ESTABLISHED, and proposed_gate_d "
        "NOT_APPLICABLE_TO_DIRECT, only when the target has a comparison classified "
        "DIRECT_PRECEDENT and decisive, whose support is SUPPORTED with COMPLETE context, "
        "whose chronology is PREDATES_CUTOFF, that cites passages of its own source "
        "version and has an authorized DIRECT_PRECEDENT relation; NOT_APPLICABLE_TO_DIRECT "
        "also needs proposed_gate_c DIRECT_ESTABLISHED or null. "
        "SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA needs a comparison classified "
        "STRONG_PARTIAL_PRECEDENT (decisive or not) with a missing element, missing "
        "relationship or configuration gap, support SUPPORTED or PARTIALLY_SUPPORTED with "
        "COMPLETE context, chronology PREDATES_CUTOFF, cited passages of its own source "
        "version and an authorized "
        "STRONG_PARTIAL_PRECEDENT relation. Otherwise leave them null or use DISPUTED, "
        "UNASSESSABLE or UNRESOLVED.",
        # ADR-078: this rule's one message is no longer raised (Gate D records an
        # unproved NOT_APPLICABLE_TO_DIRECT as judge_gate_d_claim_unproved instead).
        frozenset(),
    ),
    OutputRule(
        "judge-counterfactual",
        frozenset({"JUDGE"}),
        "A counterfactual names nearest_comparison_id, a comparison of this target that "
        "also appears in phase6_basis_ids; its removed_element is one of that comparison's "
        "missing elements, missing relationships or configuration gap, and "
        "remaining_differences lists exactly the others. A target with no comparison gets no "
        "counterfactual (counterfactual null); a counterfactual with a null "
        "nearest_comparison_id is always rejected.",
        frozenset(
            {
                "Judge counterfactual lacks its decisive nearest comparison",
                "Counterfactual equivalence needs a nearest Phase 6 comparison",
                "Counterfactual nearest comparison is absent from target packet",
                "Counterfactual removed element is not a localized Phase 6 difference",
                "Counterfactual must completely account for remaining Phase 6 differences",
                # ADR-101 (rubric v7): "choice N" with N past the comparison's choices.
                "Counterfactual choice number is not listed",
            }
        ),
    ),
)

# Messages of PHASE7_MESSAGES that no role answer can trigger: they guard system
# inputs (disputes, counterbalance, research dispositions, configuration and batch
# method selection), not model output.
NOT_MODEL_FACING: frozenset[str] = frozenset(
    {
        "Unbounded dispute cannot assert a candidate pair",
        "Bounded dispute needs exactly two candidates",
        "Dispute candidates must be distinct",
        "Candidate scope differs from dispute",
        "First-pass roles address different targets",
        "Judge argument order must contain A and B once",
        "Judge finding differs from run scope",
        "Dispute candidate cites foreign Phase 6 comparison",
        "Substantial candidate has no Phase 6 residual difference",
        "Supplied dispute omits or replaces a validated resolution candidate",
        "Impact gate facts have foreign dispute scope",
        "Impact requires the complete validated candidate pair",
        "Counterbalance pair differs in scope, packet, arguments, evidence, rubric or model",
        "Counterbalance needs two distinct runs in reversed orders",
        "Counterbalance needs distinct arguments and an explicit configuration",
        "Judge reconciliation requires a full counterbalance comparison pair",
        "Comparison stability, normalized resolution or identity differs from actual findings",
        "Alternate comparison differs from the primary sealed dispute",
        "Heterogeneous comparison requires a different configured model",
        "Alternate comparison reuses a primary judge run",
        "Research outcome differs from updated bound state",
        "Research request differs from sealed assessment context",
        "Research disposition differs from request scope",
        "Unavailable research disposition requires an explicit limitation",
        "Research disposition lacks its cumulative budget policy",
        "Research disposition differs from deterministic dispatch permission",
        "unsupported explicit batch packet projection",
        "unsupported batch packet projection",
        "unsupported batch recovery note",
        "batch named recovery requires the observed rejection",
        "batch named recovery rule is not an allowed constant",
        "batch method permits at most one observed-rejection recovery",
        "batch configuration requires an explicit provider",
        "Batch prompt version is stale",
        "Batch output differs from its selected semantic role",
    }
)

RULES_HEADING = (
    " Output rules: an answer that breaks any of these is rejected by an automatic check."
)


def rules_for(role: RuleRole) -> tuple[OutputRule, ...]:
    return tuple(rule for rule in OUTPUT_RULES if role in rule.roles)


def rules_section(role: RuleRole) -> str:
    """The numbered rules block of ``role``'s prompt (fixed text, no runtime data)."""
    return RULES_HEADING + "".join(
        f" ({index}) {rule.text}" for index, rule in enumerate(rules_for(role), start=1)
    )


RULE_OF_MESSAGE: Mapping[str, str] = MappingProxyType(
    {message: rule.rule_id for rule in OUTPUT_RULES for message in rule.messages}
)
