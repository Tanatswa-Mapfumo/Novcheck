from novelty_harness.research.provider_queries import PROVIDER_QUERY_CONTRACT

APPLICABILITY_VERSION = "family-applicability-v1"
APPLICABILITY = """Assess every evidence family for every MCU, independently of provider
availability. Exclude only with a semantic incompatibility and supporting input quotes.
User assertions of absence are not exclusion evidence. Missing detail means UNRESOLVED.
Academic framing must not suppress software/product; product framing must not suppress
scholarly/patent. Consider standards and regulatory context independently of adapters.
Return the explicit prompt version and the complete assessment matrix."""

STRATEGIST_VERSION = "search-strategist-v1"
STRATEGIST = """Translate contributions into provider-neutral search intents, not provider
syntax. Cover every plausible MCU/evidence family with multiple query families. Account for
all eleven query families by intent or a meaningful omission rationale. Preserve functions,
mechanisms, contribution-bearing relationships and combinations. Historical queries change
terminology; adjacent domains identify transferable mechanisms. Do not substitute user branding
or buzzwords for core concepts. No unjustified date/language restrictions. No novelty judgments.
Named entity discovery is a query family, not authorization for entity expansion."""

REVISER_VERSION = "search-reviser-v2"
# v2 states rules revision.py and planning.validate_strategy already enforce: the
# proposal's intents and omissions replace the plan's wholesale, and every filter
# value must equal an explicit CIR constraint string.
REVISER = """Apply the structured corrections. Preserve neutral intent and applicability.
Return corrected intents and explicit omissions, not an approval. Return the complete
revised plan: your intents and omissions replace the plan's entirely, so include every
unchanged intent and omission as well as the corrected ones. Leave filters empty unless
each filter value is exactly one of the idea's constraints strings, character for
character; the compiler applies the assessment cutoff, so never add date or language
filters."""

# ADR-054: per-MCU planning batches. The orchestrator calls the strategist once per
# MCU with only that MCU's applicability rows and the combinations it belongs to,
# then merges the batches and runs the unchanged validate_strategy on the result.
STRATEGIST_BATCH_VERSION = "search-strategist-mcu-batch-v1"
STRATEGIST_BATCH = (
    STRATEGIST
    + """
This call is one batch of a larger plan. Plan only for the supplied MCU branches:
every intent and omission must use the supplied MCU's mcu_id and one of its supplied
applicability rows. Other MCUs are planned in separate calls, so do not plan for them.
Use only the supplied combinations for COMBINATION queries. Query IDs need only be
unique within this batch; the orchestrator makes them globally unique."""
)

# ADR-054: per-MCU slice revision. Only the affected MCU's slice is sent and replaced.
REVISER_SLICE_VERSION = "search-reviser-mcu-slice-v1"
REVISER_SLICE = """Apply the structured corrections to the supplied MCU slice of the plan.
Preserve neutral intent and applicability. Return corrected intents and explicit
omissions, not an approval. Plan only for the supplied MCU branches: every intent and
omission must use the supplied MCU's mcu_id. Return the complete revised slice: your
intents and omissions replace this MCU's slice entirely, so include every unchanged
intent and omission of the slice as well as the corrected ones; other MCUs' slices are
kept as they are. Keep existing query_id values for unchanged intents. Leave filters
empty unless each filter value is exactly one of the idea's constraints strings,
character for character; the compiler applies the assessment cutoff, so never add date
or language filters."""

# ADR-058 part 2 (reference profile only): the planner and the slice reviser receive
# only the applicability rows of evidence families with a wired search provider. The
# other plausible branches are recorded in the plan as unsearchable branches and are
# reported as coverage limitations (BLOCKED_NO_PROVIDER); they get no queries.
_SEARCHABLE_SCOPE = """
Only evidence families with a search provider in this run are supplied. Plausible
branches of other evidence families are recorded by the application as coverage
limitations; do not plan, omit or mention queries for them."""
STRATEGIST_BATCH_V2_VERSION = "search-strategist-mcu-batch-v2"
STRATEGIST_BATCH_V2 = STRATEGIST_BATCH + _SEARCHABLE_SCOPE
REVISER_SLICE_V2_VERSION = "search-reviser-mcu-slice-v2"
REVISER_SLICE_V2 = REVISER_SLICE + _SEARCHABLE_SCOPE

# ADR-061 (reference profile only): v2 plus the provider query contract, stated from the
# single source of truth in research/provider_queries.py. v1/v2 texts are unchanged.
STRATEGIST_BATCH_V3_VERSION = "search-strategist-mcu-batch-v3"
STRATEGIST_BATCH_V3 = STRATEGIST_BATCH_V2 + "\n" + PROVIDER_QUERY_CONTRACT.statement
REVISER_SLICE_V3_VERSION = "search-reviser-mcu-slice-v3"
REVISER_SLICE_V3 = REVISER_SLICE_V2 + "\n" + PROVIDER_QUERY_CONTRACT.statement

# ADR-063 fix 3 (reference profile only): one revision call for issues that span several
# MCUs. The slices keep their per-MCU identity and are each checked as a slice revision.
REVISER_PLAN_WIDE_VERSION = "search-reviser-plan-wide-v1"
REVISER_PLAN_WIDE = (
    """Apply the structured corrections to the supplied MCU slices of the plan. The review
block holds issues that span several MCUs: correct each of them once, consistently,
across the slices it concerns. Preserve neutral intent and applicability. Return
corrected intents and explicit omissions, not an approval. The plan block lists one
slice per MCU (its mcu_id, combination_ids, applicability rows, intents and omissions);
planning_scope gives each slice's mcu_index. Return a slice only for an MCU in the plan
block, at most one slice per MCU. A returned slice replaces that MCU's slice entirely,
so include every unchanged intent and omission of that slice as well as the corrected
ones; every intent and omission in it uses that slice's mcu_id, one of that slice's
applicability rows and only that slice's combination_ids. A slice you do not return is
kept exactly as supplied. Keep existing query_id values for unchanged intents. Each
returned slice is checked on its own by the same rules as a single-MCU slice revision."""
    + _SEARCHABLE_SCOPE
    + "\n"
    + PROVIDER_QUERY_CONTRACT.statement
)

# ADR-066 (reference profile only; owner card 2026-12-15 "Queries keep the idea's
# context"): every query carries at least one term tying it to the idea as a whole. The
# same rule text reaches the planner, both revisers and the critic, so a revision or a
# critique cannot strip what the planner was told to add. Earlier texts are unchanged.
CONTEXT_RULE = """
Idea context rule. Every query must carry the idea's context: besides the terms of its
own MCU, each query text includes at least one term that ties it to the idea as a whole,
taken from the idea block, such as the idea's domain or setting, or the relationship to
another MCU of the idea (for example, for a bicycle chain cleaned by a rotating brush, a
query about the brush also names the chain or cycling, and a query about the chain also
names the brush). A context term is plain keyword text like every other word of the query and
obeys the provider query contract: no Boolean or proximity operators, no quotes or
grouping, and filters stay empty."""
REVISER_CONTEXT_RULE = (
    CONTEXT_RULE
    + """
Keep the context terms when you revise a query, and give every new or rewritten query
one; a correction that asks to remove a context term the rule requires does not override
this rule, but a context term may be replaced by another context term from the idea."""
)
STRATEGIST_BATCH_V4_VERSION = "search-strategist-mcu-batch-v4"
STRATEGIST_BATCH_V4 = STRATEGIST_BATCH_V3 + CONTEXT_RULE
REVISER_SLICE_V4_VERSION = "search-reviser-mcu-slice-v4"
REVISER_SLICE_V4 = REVISER_SLICE_V3 + REVISER_CONTEXT_RULE
REVISER_PLAN_WIDE_V2_VERSION = "search-reviser-plan-wide-v2"
REVISER_PLAN_WIDE_V2 = REVISER_PLAN_WIDE + REVISER_CONTEXT_RULE
