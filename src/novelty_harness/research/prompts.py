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
