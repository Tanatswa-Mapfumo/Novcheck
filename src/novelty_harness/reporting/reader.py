"""ADR-051: a short reader report and an evidence appendix rendered from one report.

Both files are deterministic projections of an accepted ``CompiledAssessmentReport``.
They add no claim, never re-decide a verdict and confer no authority: every summary
line points at an appendix entry, and the appendix carries the recorded fields with
their identifiers. Phrases come from fixed tables keyed by recorded codes, so the
language for a part can never exceed that part's recorded verdict and permission.
"""

import hashlib
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import JsonValue

from novelty_harness.adjudication.batch_prompts import SCHEMA_RULE, UNNAMED_RULE
from novelty_harness.adjudication.element_test import FLOOR as RULE_FLOOR
from novelty_harness.adjudication.frozen import LanguagePermissionClass, TargetFinding
from novelty_harness.adjudication.judge_no_decision import (
    STEP_FIELD_PATCH_REJECTED,
    STEP_PATCH_REJECTED,
    parse_no_decision_code,
)
from novelty_harness.adjudication.reask_guard import UNREADABLE_MESSAGE
from novelty_harness.domain.enums import EvidenceFamily, ValueMaturity, VerdictState
from novelty_harness.domain.part_kinds import PART_KIND_LIMITATION, part_kind_name
from novelty_harness.reporting.background_notice import BackgroundNotice
from novelty_harness.reporting.citations import ReportCitation
from novelty_harness.reporting.direct_match_notice import DirectMatchNotice
from novelty_harness.reporting.element_chart import (
    EXCERPT_RULE,
    ElementChartNotice,
    evidence_lines,
    rule_lines,
    rule_scope,
    summary_lines,
)
from novelty_harness.reporting.ir import CompiledAssessmentReport
from novelty_harness.reporting.models import ReportProposalError
from novelty_harness.reporting.reused_first_pass_notice import (
    ReusedFirstPassNotice,
)
from novelty_harness.reporting.reused_first_pass_notice import (
    appendix_lines as reused_appendix_lines,
)
from novelty_harness.reporting.reused_first_pass_notice import (
    statement_lines as reused_statement_lines,
)
from novelty_harness.reporting.review_failure_notice import (
    ReviewFailureIssue as ReviewFailureIssue,
)
from novelty_harness.reporting.review_failure_notice import (
    ReviewFailureNotice,
    statement_lines,
)
from novelty_harness.reporting.uncertainty import UncertaintyItem
from novelty_harness.runtime.semantic.reask import STEP_VERDICT_CHANGED

READER_RENDERER_VERSION = "p8-render-reader-v1"

# A recorded text longer than this is shown in the appendix as a summary line with
# its size and digest; the complete text stays in the full report export.
LONG_RECORD_CHARS = 2000
MAX_SUMMARY_SOURCES = 3
MAX_SUMMARY_RECOMMENDATIONS = 3

VERDICT_SHORT: dict[VerdictState, str] = {
    VerdictState.STRONG_EVIDENCE_OF_NOVELTY: "Strong evidence it is new",
    VerdictState.POTENTIALLY_NOVEL: "Possibly new",
    VerdictState.MIXED_CONTRIBUTION_SPECIFIC: "Mixed",
    VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL: "Not new as described",
    VerdictState.UNASSESSABLE: "Undecided",
}

VERDICT_SENTENCE: dict[VerdictState, str] = {
    VerdictState.STRONG_EVIDENCE_OF_NOVELTY: (
        "Strong evidence supports this being new, relative to the public sources "
        "reviewed as of {as_of}."
    ),
    VerdictState.POTENTIALLY_NOVEL: (
        "This may be new relative to the sources reviewed as of {as_of}, but some "
        "checks are incomplete."
    ),
    VerdictState.MIXED_CONTRIBUTION_SPECIFIC: (
        "Different parts of the idea have different results, so there is no single "
        "answer for the whole idea."
    ),
    VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL: (
        "Earlier work already does this as described. This says nothing about its value."
    ),
    VerdictState.UNASSESSABLE: (
        "No decision could be reached. This is not a sign that it is new or that it is not."
    ),
}

# Wording a reader may use, keyed by the recorded permission class. The class is
# the ceiling Phase 7 set for the part; the phrase never claims more.
PERMISSION_WORDING: dict[LanguagePermissionClass, str] = {
    LanguagePermissionClass.CLAIM_SPECIFIC_NEGATIVE: (
        "{scope} is not new as described, based on the sources reviewed as of {as_of}."
    ),
    LanguagePermissionClass.SCOPED_POTENTIAL: (
        "{scope} may be new relative to the sources reviewed as of {as_of}; some checks "
        "are incomplete."
    ),
    LanguagePermissionClass.QUALIFIED_STRONG_POSITIVE: (
        "Strong evidence supports novelty of {scope} relative to the publicly "
        "discoverable evidence reviewed as of {as_of}."
    ),
    LanguagePermissionClass.MIXED_BY_TARGET: (
        "Results differ by part; state each part's result separately."
    ),
    LanguagePermissionClass.ABSTENTION: "No novelty claim can be made yet about {scope}.",
    LanguagePermissionClass.COVERAGE_LIMITATION: (
        "Any statement covers only the sources actually searched."
    ),
    LanguagePermissionClass.SEPARATE_VALUE_FINDING: (
        "Any benefit must be stated separately from novelty."
    ),
}

# Plain-language meaning of the limitation codes Phase 7 records. A code missing
# here is shown verbatim and flagged; a unit test keeps this table complete.
LIMITATION_WORDS: dict[str, str] = {
    "budget_stopped": "The search stopped early because its budget ran out.",
    "provider_or_access_blocked": (
        "Some kinds of source had no working search provider, or could not be opened."
    ),
    "material_external_gap": "Evidence that could matter was not available to the search.",
    "judge_scope_disagrees_with_phase6_chain": (
        "The judge did not accept the evidence-stage match for exactly this part."
    ),
    "contribution_not_localized": "Where the contribution lies could not be pinned down.",
    "closest_phase6_comparison_unresolved": (
        "The comparison with the closest earlier work was left unresolved."
    ),
    "counterfactual_or_judge_basis_unresolved": (
        "The judge's basis for the difference was left unresolved."
    ),
    "coverage_not_converged": "Search coverage had not settled when the search ended.",
    "historical_research_unknown": "Whether older sources were searched is not recorded.",
    "input_clarification_required": "The description needs clarifying before a decision.",
    "role_or_judge_input_clarification_required": (
        "The reviewers asked for clarification of the description."
    ),
    "judge_contribution_unresolved": "The judge could not settle what the contribution is.",
    "judge_gate_c_claim_unproved": (
        "The judge claimed a kind of earlier work that the checked evidence does not "
        "show, so that claim was not used."
    ),
    # ADR-078: the Gate D counterpart of ADR-082's sentence.
    "judge_gate_d_claim_unproved": (
        "The judge claimed that earlier work matches this part directly, which the checked "
        "evidence does not show, so that claim was not used."
    ),
    "mechanism_unspecified": "The description does not say how it works.",
    # ADR-117 g1, and every note under ADR-126: the note itself is listed near the end.
    "unresolved_global_item_new_verdict_withheld": (
        "An open question about how to read your idea (listed near the end of this "
        "summary) kept this part from being called new; it could still be found to "
        "exist already."
    ),
    # ADR-127 (research Rule 4, selected runs only).
    "stated_unknown_new_verdict_withheld": (
        "Your idea says something about this part is unknown, so it could not be called "
        "new; it could still be found to exist already."
    ),
    # ADR-125 (research Rule 7, selected runs only).
    "mechanism_unstated_existence_only": (
        "The description does not say how this part works, so it could only be found "
        "to exist already, never to be new."
    ),
    # ADR-129 (research Rule 5, selected runs only).
    "combination_links_from_statement": (
        "The two readings of your idea agreed on no link between these parts, so they "
        "were compared using a sentence of your idea that says how two of them work "
        "together."
    ),
    "combination_links_unstated_existence_only": (
        "Your idea does not say how these parts work together, so this combination "
        "could only be found to exist already, never to be new."
    ),
    "unknown_material_mechanism": "An important part of how it works is not described.",
    "no_new_yield_is_not_saturation": (
        "Later searches found nothing new, which is not proof that nothing exists."
    ),
    "no_relevant_assessed_comparison": "No relevant earlier work was compared in detail.",
    "no_target_comparison": "No earlier work was compared with this part.",
    "research_plan_unreviewed": "The search plan was not reviewed.",
    "reviewed_scope_only": "The result covers only the reviewed scope.",
    "strong_coverage_not_established": "Search coverage was not strong enough for a firm answer.",
    "unassessed_candidate": "At least one candidate source was not assessed.",
    "unknown_combination_topology": "How the parts connect is not clear from the description.",
    "unstated_part_kind": (
        "The description does not say which kind of a named part is meant; "
        "the findings depend on it."
    ),
    "unresolved_graph_decomposition": "The idea could not be split into stable parts.",
    "unresolved_relationship_direction": (
        "The direction of a relationship between parts is unclear."
    ),
    "unresolved_proposed_research_gap": "A proposed follow-up search was not carried out.",
    "phase2_exploratory": "The description was only detailed enough for an exploratory check.",
    "phase2_insufficient": "The description was not detailed enough for a full assessment.",
    "phase6_coverage_limited": "The evidence comparison covered only part of what was searched.",
    "phase6_unassessable_comparison": "A comparison with earlier work could not be assessed.",
    "phase6_unresolved_or_contradictory_comparison": (
        "A comparison with earlier work was unresolved or contradictory."
    ),
}

# ADR-099: plain words for the fixed refusal phrases of a judge answer that could not
# be used. Any other rule is an exact validator constant and is quoted as it is.
REFUSAL_WORDS: dict[str, str] = {
    SCHEMA_RULE: "the answer did not match the required answer format",
    UNNAMED_RULE: "the answer failed a check that has no stated rule",
    STEP_VERDICT_CHANGED: (
        "the retry changed the decision the first answer had given, which a retry may not do"
    ),
    UNREADABLE_MESSAGE: "its decision could not be read from the answer",
    STEP_PATCH_REJECTED: "the corrected lists of its retry could not be applied",
    STEP_FIELD_PATCH_REJECTED: "the corrected values of its retry could not be applied",
}


def _refusal_words(rule: str) -> str:
    words = REFUSAL_WORDS.get(rule)
    return words if words is not None else f'the answer broke the rule "{_text(rule)}"'


def no_decision_reason(code: str) -> str | None:
    """ADR-099: the main reason of a part whose judge answer could not be used."""
    parsed = parse_no_decision_code(code)
    if parsed is None:
        return None
    first, retry = parsed
    text = "The judge's answer for this part could not be used: " + _refusal_words(first)
    if retry == UNREADABLE_MESSAGE:
        # An unreadable first answer is never retried: the adapter refuses it at attempt 1
        # (kind UNREADABLE, one attempt), and UNREADABLE_MESSAGE is the final rule of no
        # other kind. So the code's retry part here records no retry (review, 26 Dec).
        return text + ", and its decision could not be read from it, so no retry was made"
    if first == UNREADABLE_MESSAGE and retry is None:
        return text + ", so no retry was made"
    if retry is not None:
        text += ", and its one retry was refused because " + _refusal_words(retry)
    else:
        # The code drops the retry part when the retry was refused on the first answer's
        # own rule. Only an unreadable first answer (above) has no retry; every other
        # refusal was recorded after both attempts (JudgeRefusal.checked), so the retry
        # was made and refused (Mac review, 27 Dec).
        text += ", and its one retry was refused for the same reason"
    return text


def no_decision_sentence(code: str) -> str | None:
    """ADR-099: the reader sentence for a judge answer that could not be used."""
    reason = no_decision_reason(code)
    if reason is None:
        return None
    return reason + ". No judge decision was used for this part, so it is left unassessed."


FAMILY_WORDS: dict[EvidenceFamily, str] = {
    EvidenceFamily.SCHOLARLY: "research papers",
    EvidenceFamily.PATENT: "patents",
    EvidenceFamily.SOFTWARE: "software",
    EvidenceFamily.PRODUCT: "products",
    EvidenceFamily.GENERAL_WEB: "the general web",
    EvidenceFamily.STANDARDS: "standards",
    EvidenceFamily.REGULATORY_GOVERNMENT: "regulatory and government sources",
    EvidenceFamily.GREY_LITERATURE: "reports and grey literature",
    EvidenceFamily.HISTORICAL_ARCHIVAL: "historical archives",
}

ACCESS_WORDS: dict[str, str] = {
    "FULL_TEXT": "full text read",
    "ABSTRACT_ONLY": "abstract only",
    "METADATA_ONLY": "title and details only",
    "BLOCKED": "could not be opened",
}

COVERAGE_WORDS: dict[str, str] = {
    "NOT_APPLICABLE": "not applicable",
    "EXCLUDED_WITH_RATIONALE": "excluded, with a recorded reason",
    "PLANNED": "planned, not searched",
    "READY_FOR_SCREENING": "found, not yet screened",
    "SCREENED": "searched and screened",
    "DEGRADED": "searched, but incomplete",
    "BLOCKED_NO_PROVIDER": "no search provider",
    "BLOCKED_PLAN_DEFECT": "blocked by a search-plan problem",
    "PROVIDER_FAILURE": "provider failed",
}

MATURITY_WORDS: dict[ValueMaturity, str] = {
    ValueMaturity.CLAIMED: "claimed, not tested",
    ValueMaturity.PLAUSIBLE: "plausible, not tested",
    ValueMaturity.SUPPORTED: "supported by evidence",
    ValueMaturity.DEMONSTRATED: "demonstrated",
}

_CHALLENGE = ("recorded challenge", "recorded challenges")
_EXAMPLE = ("recorded example", "recorded examples")
_UNCERTAINTY = ("recorded uncertainty item", "recorded uncertainty items")
_UNSUPPORTED_PREFIX = "Unsupported example to avoid:"
_FIELD_RECORD = re.compile(r"^([a-z_]+): ([\[{].*)$", re.S)


# ADR-062: the Gate B code "research_plan_unreviewed" read for a run that recorded a
# failed review (the plan was reviewed and failed, so "not reviewed" would be wrong).
FAILED_REVIEW_WORDS = (
    "The search plan failed its review; the run continued only on the owner's permission."
)


@dataclass(frozen=True)
class ReaderRenditions:
    report_id: str
    summary: str
    evidence: str
    summary_digest: str
    evidence_digest: str
    renderer_version: str = READER_RENDERER_VERSION
    contract_kind: Literal["phase8-reader-renditions-v1"] = "phase8-reader-renditions-v1"


def _text(value: str) -> str:
    """Inert one-line text: recorded strings cannot open links, images or markup."""
    flat = " ".join(value.split())
    return re.sub(r"([\\`*_\[\]<>#|!])", r"\\\1", flat)


def _cell(value: str) -> str:
    return _text(value)


def _quote(scope: str) -> str:
    """A part named in the user's words, quoted without its closing full stop."""
    return '"' + _text(scope.strip().rstrip(".")) + '"'


def _count(number: int, singular: str, plural: str) -> str:
    return f"{number} {singular if number == 1 else plural}"


def _digest(report_id: str, kind: str, content: str) -> str:
    payload = json.dumps(
        {
            "report_id": report_id,
            "renderer_version": READER_RENDERER_VERSION,
            "format": kind,
            "content": content,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _record_field(reason: str) -> tuple[str, JsonValue] | None:
    """A ``field: <canonical JSON>`` reason recorded by the uncertainty projection."""
    match = _FIELD_RECORD.match(reason)
    if match is None:
        return None
    try:
        return match.group(1), json.loads(match.group(2))
    except ValueError:
        return None


def _json(text: str) -> JsonValue:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _short_record(text: str) -> str:
    """Show a recorded string whole unless it is a long record; then name it."""
    if len(text) <= LONG_RECORD_CHARS:
        return _text(text)
    field = _record_field(text)
    label = field[0] if field is not None else "recorded record"
    digest = hashlib.sha256(text.encode()).hexdigest()
    return (
        f"{_text(label)}: recorded record of {len(text):,} characters, "
        f"sha256 {digest[:16]}…; full text in the complete report export"
    )


@dataclass(frozen=True)
class _Part:
    number: int
    finding: TargetFinding

    @property
    def anchor(self) -> str:
        return f"E{self.number}"


class _View:
    """Indexes over one accepted report; every value is read, none is inferred."""

    def __init__(
        self,
        report: CompiledAssessmentReport,
        review_failure: ReviewFailureNotice | None = None,
        reused_first_passes: ReusedFirstPassNotice | None = None,
        direct_matches: DirectMatchNotice | None = None,
    ) -> None:
        self.report = report
        self.review_failure = review_failure
        self.reused_first_passes = reused_first_passes
        self.direct_matches = direct_matches
        self.ir = report.ir
        self.as_of = self.ir.as_of.isoformat()
        self.parts = tuple(_Part(i, f) for i, f in enumerate(self.ir.target_findings, 1))
        self.part_by_id = {p.finding.target_id: p for p in self.parts}
        claims = {c.claim_id: c for c in self.ir.material_claims}
        self.citation_targets: dict[int, tuple[str, ...]] = {}
        for citation in self.ir.citation_registry.citations:
            targets = dict.fromkeys(
                scope.target.id
                for claim_id in citation.claim_ids
                if claim_id in claims
                for scope in claims[claim_id].target_scopes
                if scope.target.id in self.part_by_id
            )
            self.citation_targets[citation.display_number] = tuple(targets)
        self.citations = tuple(
            sorted(self.ir.citation_registry.citations, key=lambda c: c.display_number)
        )
        limitations: dict[str, int] = {}
        for text in self._all_limitation_texts():
            limitations.setdefault(text, len(limitations) + 1)
        self.limitation_numbers = limitations

    def _all_limitation_texts(self) -> Iterable[str]:
        for finding in self.ir.target_findings:
            yield from finding.limiting_factors
        yield from self.ir.overall_finding.limiting_factors
        for wording in (
            *self.ir.supported_and_qualified_wording,
            *self.ir.unsupported_wording_examples,
        ):
            yield from wording.necessary_limitations
        for requirement in self.ir.validation_requirements:
            yield from requirement.limitations
        for citation in self.ir.citation_registry.citations:
            yield from citation.limitations
        yield from self.ir.coverage_summary.limitations
        yield from self.ir.report_limitations

    def words(self, code: str) -> str | None:
        if code == "research_plan_unreviewed" and self.review_failure is not None:
            return FAILED_REVIEW_WORDS
        no_decision = no_decision_sentence(code)  # ADR-099
        if no_decision is not None:
            return no_decision
        return LIMITATION_WORDS.get(code)

    def scope_label(self, target_id: str) -> str:
        part = self.part_by_id.get(target_id)
        return part.finding.claim_scope if part is not None else target_id

    def humanize(self, text: str) -> str:
        """Replace recorded target ids by the part they name; adds no meaning."""
        for part in self.parts:
            text = text.replace(part.finding.target_id, _quote(part.finding.claim_scope))
        return text

    def decisive(self, citation: ReportCitation, target_id: str) -> bool:
        part = self.part_by_id[target_id]
        return citation.comparison_id in part.finding.decisive_phase6_ids

    def citations_for(self, target_id: str) -> tuple[ReportCitation, ...]:
        linked = [c for c in self.citations if target_id in self.citation_targets[c.display_number]]
        return tuple(
            sorted(linked, key=lambda c: (not self.decisive(c, target_id), c.display_number))
        )

    def uncertainty(self, kind: str) -> tuple[UncertaintyItem, ...]:
        return tuple(u for u in self.ir.uncertainty_summary if u.upstream_kind == kind)

    def recorded(self, kind: str) -> JsonValue:
        for item in self.uncertainty(kind):
            field = _record_field(item.reason)
            if field is not None:
                return field[1]
        return None

    def coverage_cells(self) -> tuple[dict[str, JsonValue], ...]:
        cells: list[dict[str, JsonValue]] = []
        for item in self.uncertainty("COVERAGE_CELL"):
            value = _json(item.reason)
            if isinstance(value, dict):
                cells.append({**value, "_state": item.state})
        return tuple(cells)

    def open_part_kinds(self) -> dict[str, tuple[str, ...]]:
        """ADR-071: open part kinds, each with the parts whose own gate carried it.

        Only a part whose finding carries ``unstated_part_kind`` counts, and only a
        sentence its gate recorded that is also a recorded input unknown; so a run
        without the v2 code renders exactly as before.
        """
        limited = {
            p.finding.target_id
            for p in self.parts
            if PART_KIND_LIMITATION in p.finding.limiting_factors
        }
        recorded = {u.reason for u in self.uncertainty("INPUT_UNKNOWN")}
        kinds: dict[str, dict[str, None]] = {}
        for item in self.uncertainty("GATE_LIMITATION"):
            if (
                item.target is not None
                and item.target.id in limited
                and item.reason in recorded
                and part_kind_name(item.reason) is not None
            ):
                kinds.setdefault(item.reason, {})[self.scope_label(item.target.id)] = None
        return {sentence: tuple(scopes) for sentence, scopes in kinds.items()}

    def all_codes(self) -> tuple[str, ...]:
        codes = dict.fromkeys(code for part in self.parts for code in part.finding.limiting_factors)
        return tuple(codes)


def _family(value: JsonValue) -> str:
    try:
        return FAMILY_WORDS[EvidenceFamily(str(value))]
    except ValueError:
        return _text(str(value))


def _year(citation: ReportCitation) -> str:
    published = citation.source_metadata.source.dates.publication_date
    return str(published.year) if published is not None else "date not recorded"


def _access(citation: ReportCitation) -> str:
    state = str(citation.passage_access_state)
    return ACCESS_WORDS.get(state, _text(state))


def _source_line(citation: ReportCitation) -> str:
    source = citation.source_metadata.source
    access = ACCESS_WORDS.get(
        str(citation.passage_access_state), str(citation.passage_access_state)
    )
    title = _text(source.canonical_title)
    return f'"{title}" ({_year(citation)}, {access}) [R{citation.display_number}]'


def _limitation_sentence(code: str, view: "_View | None" = None) -> str:
    words = view.words(code) if view is not None else LIMITATION_WORDS.get(code)
    return words if words is not None else f"Other recorded limitation: {_text(code)}."


def _main_reason(view: _View, part: _Part) -> str:
    finding = part.finding
    decisive = [
        c for c in view.citations_for(finding.target_id) if view.decisive(c, finding.target_id)
    ]
    if finding.verdict == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL and decisive:
        return "Earlier work was judged to cover this part"
    # ADR-099: a judge answer that could not be used is the part's main reason.
    for code in finding.limiting_factors:
        reason = no_decision_reason(code)
        if reason is not None:
            return reason
    # ADR-082: an unproved judge claim is the part's main reason whenever it is recorded,
    # so the summary states it rather than a baseline limitation recorded before it.
    # ADR-078: likewise an unproved Gate D claim of direct applicability.
    for claim in ("judge_gate_c_claim_unproved", "judge_gate_d_claim_unproved"):
        if claim in finding.limiting_factors:
            return (view.words(claim) or LIMITATION_WORDS[claim]).rstrip(".")
    for code in finding.limiting_factors:
        if code in LIMITATION_WORDS and code not in {
            "budget_stopped",
            "provider_or_access_blocked",
            "material_external_gap",
        }:
            return (view.words(code) or LIMITATION_WORDS[code]).rstrip(".")
    if finding.limiting_factors:
        return _limitation_sentence(finding.limiting_factors[0], view).rstrip(".")
    return "No limitation recorded"


def _direct_match_lines(view: _View) -> list[str]:
    """Parts a checked source matched directly but whose verdict does not rely on it."""
    notice = view.direct_matches
    if notice is None:
        return []
    vague = [
        p for p in view.parts if (m := notice.get(p.finding.target_id)) and m.description_too_vague
    ]
    other = [
        p
        for p in view.parts
        if (m := notice.get(p.finding.target_id)) and not m.description_too_vague
    ]
    out: list[str] = []
    for group, vague_group in ((vague, True), (other, False)):
        if not group:
            continue
        one = len(group) == 1
        reason = (
            "the description was not detailed enough to rely on that match, so it is not "
            "counted as proof that the part already exists. Adding the missing details "
            + ("may let the part be judged" if one else "may let these parts be judged")
            if vague_group
            else "other checks did not allow the result to rely on that match; the "
            "limitations in evidence.md say which"
        )
        anchors = ", ".join(f"[{p.anchor}]" for p in group)
        out += [
            "",
            "**A direct match that was not relied on.** "
            + (
                f"For the part marked {anchors}, a checked earlier source matched it directly"
                if one
                else f"For each of the parts marked {anchors}, a checked earlier source "
                "matched it directly"
            )
            + f", but {reason}.",
        ]
    return out


def _direct_match_evidence(view: _View, target_id: str) -> list[str]:
    notice = view.direct_matches
    match = notice.get(target_id) if notice is not None else None
    if match is None:
        return []
    why = (
        "Gate A found the description not detailed enough"
        if match.description_too_vague
        else "another gate kept the verdict from relying on it"
    )
    return [
        f"- Direct match not relied on: Gate C {_text(match.gate_c_id)} is DIRECT_ESTABLISHED"
        + (
            " on " + ", ".join(_text(i) for i in match.comparison_ids)
            if match.comparison_ids
            else ""
        )
        + f"; {why}"
    ]


def _wording_lines(notice: BackgroundNotice | None) -> list[str]:
    """ADR-118: parts both readings found but described in different words."""
    if notice is None or notice.wording is None:
        return []
    lines = [
        "",
        "## Parts the two readings described differently",
        "",
        "Each line is a part that both readings of your idea found but described in "
        "different words. Both wordings are shown so you can check that it really is one "
        "part.",
        "",
    ]
    if notice.wording_unreadable:
        return [*lines, "- The record of these parts could not be read."]
    if not notice.wording:
        return [*lines, "- none"]
    worded = [w for w in notice.wording if w[2] != SEPARATE]
    separate = [w for w in notice.wording if w[2] == SEPARATE]
    for left, right, relation, notes in worded:
        lines.append(
            f"- Reading A's part {_text(left)} and reading B's part {_text(right)}: "
            + _RELATION_WORDS.get(relation, "matched")
            + "."
        )
        lines += [f"  - {_text(note)}" for note in notes]
    if not worded:
        lines.append("- none")
    if separate:  # ADR-120 (part-scope-v3 only)
        lines += [
            "",
            "These pairs share some words but were kept as two different parts, because "
            "each part was matched with another part, at least one of those matches "
            "confirmed by the checker's comparison step. They are not counted as a "
            "disagreement.",
            "",
        ]
        lines += [
            f"- Reading A's part {_text(left)} and reading B's part {_text(right)}."
            for left, right, _, _ in separate
        ]
    return lines


SEPARATE = "SEPARATE_PARTS_SHARED_TEXT"
_RELATION_WORDS = {
    "EQUIVALENT": "treated as the same part",
    "LEFT_SUBSUMES_RIGHT": "matched as related parts; reading A's description holds more, "
    "so they are not counted as the same part",
    "RIGHT_SUBSUMES_LEFT": "matched as related parts; reading B's description holds more, "
    "so they are not counted as the same part",
    "OVERLAPPING": "matched as related parts that only partly overlap, so they are not "
    "counted as the same part",
    "DISTINCT": "matched, but the readings link it differently; this stays an open disagreement",
}


def _carried_lines(notice: BackgroundNotice | None) -> list[str]:
    """ADR-128 (research rule set-aside-features-v1 only): features of a set-aside
    candidate that the comparison checked as part of the combination holding it."""
    if notice is None or notice.carried is None:
        return []
    lines = [
        "",
        "## Features of set-aside items, checked with their combination",
        "",
        "Each line is a feature of something set aside above. It was not dropped: the "
        "comparison checked it as part of the combination that holds its words.",
        "",
    ]
    if notice.carried_unreadable:
        return [*lines, "- The record of these features could not be read."]
    if not notice.carried:
        return [*lines, "- none"]
    for combination, label, features in notice.carried:
        for source, concept in features:
            reading, _, item = source.partition(":")
            lines.append(
                f"- Combination {_text(combination)} ({_text(label)}) was also checked "
                f"for {_text(concept)}, from reading {_text(reading)}'s {_text(item)}."
            )
    return lines


_TYPED_WORDS = {"constraint": "a constraint", "benefit": "a claimed benefit", "context": "context"}


_KIND_WORDS = {
    "COMPONENT": "component",
    "FUNCTION": "function",
    "METHOD_STEP": "method step",
    "CONTENT": "content or material",
    "SERVICE_ELEMENT": "service element",
}


def _typed_split_lines(notice: BackgroundNotice | None) -> list[str]:
    """ADR-140 (research rule typed-decomposition-v1 only): the idea's kind as each
    reading stated it, sub-parts with their depth, behaviours and attached steps."""
    if notice is None or notice.typed_split is None:
        return []
    lines = [
        "",
        "## How each reading split your idea",
        "",
        "Each reading stated what kind of idea this is and gave every part a kind. A step "
        "the reading itself tied to listed components was attached to your idea as a "
        "whole, not judged as a part; a step tied to none stayed a part. A behaviour "
        "(how a part acts or must not act toward other parts) was attached the same way, "
        "to your idea as a whole: a source showing your idea has to show it, while the "
        "part is judged on its own statement and features. Parts beyond the limit of 8 "
        "are sub-parts of the part named on their line: these sub-parts are judged "
        "together with their parent as one group, so the group is harder to find as "
        "existing; each gets its own test once the element test is built. Combinations "
        "across two parents were not judged.",
        "",
    ]
    if notice.typed_split_unreadable:
        return [*lines, "- The record of how the idea was split could not be read."]
    kinds = {kind for _, kind, _ in notice.typed_split}
    if len(kinds) > 1:
        lines.append(
            "- The two readings stated different kinds of idea ("
            + ", ".join(f"reading {r}: {k.lower()}" for r, k, _ in notice.typed_split)
            + "); each reading's own split was used."
        )
    for reading, kind, rows in notice.typed_split:
        lines.append(f"- Reading {reading} read it as a {kind.lower()} idea.")
        for item, part_kind, depth, parent, behaviours, steps in rows:
            if part_kind == "ATTACHED_STEP":
                lines.append(
                    f"  - {_text(item)} (a step this reading tied to the components that "
                    f"carry it): attached to {_text(parent)}, not judged as a part of its "
                    "own; its sentence and features are features a source has to show."
                )
            elif depth == 1 and parent:
                lines.append(
                    f"  - {_text(item)} ({_KIND_WORDS.get(part_kind, 'part')}): given as a "
                    f"sub-part of {_text(parent)}; judged as a part of its own, since the "
                    "reading has 8 parts or fewer in all."
                )
            elif part_kind in ("COMBINATION", "WHOLE_IDEA") and depth == 2:
                lines.append(
                    f"  - {_text(item)} (a combination): read together with "
                    f"{_text(parent)}, where its quotes went."
                )
            elif depth == 2:
                lines.append(
                    f"  - {_text(item)} ({_KIND_WORDS.get(part_kind, 'part')}): a sub-part of "
                    f"{_text(parent)}, depth 2."
                )
            elif part_kind == "WHOLE_IDEA" and (steps or behaviours):
                lines.append(
                    f"  - {_text(item)} (your idea as a whole): {steps} feature(s) from "
                    f"operating steps and {behaviours} behaviour(s) attached, each a "
                    "feature a source has to show."
                )
            elif behaviours:
                lines.append(
                    f"  - {_text(item)} ({_KIND_WORDS.get(part_kind, 'part')}): {behaviours} "
                    "behaviour(s), attached to your idea as a whole (or kept on this part "
                    "when it is the only one), each a feature a source has to show."
                )
    return lines


def _typed_lines(notice: BackgroundNotice | None) -> list[str]:
    """ADR-130 (research rule typed-parts-v1 only): constraints, benefits and context
    kept as attributes of parts, never judged alone."""
    if notice is None or notice.typed is None:
        return []
    lines = [
        "",
        "## Constraints, benefits and context, kept with the parts",
        "",
        "Each line is something one reading listed as a part that only repeats a "
        "constraint, a claimed benefit or the context of your idea. It was not judged on "
        "its own. A constraint was checked as part of the combinations named on its "
        "line; a benefit or context was not checked against sources.",
        "",
    ]
    if notice.typed_unreadable:
        return [*lines, "- The record of these items could not be read."]
    if not notice.typed:
        return [*lines, "- none"]
    for reading, kind, item, label, _path, attached, carried in notice.typed:
        whom = (
            "your idea as a whole"
            if attached == ("whole idea",)
            else "parts " + ", ".join(_text(a) for a in attached)
        )
        line = (
            f"- Reading {reading}'s {_text(item)} ({_text(label)}): {_TYPED_WORDS[kind]} of {whom}"
        )
        if kind == "constraint" and carried:
            # The Mac's review of ADR-130: a component stated only inside a constraint
            # sentence is checked as a condition of the device, never as a part.
            line += (
                "; checked as a condition of the device with combinations "
                + ", ".join(_text(c) for c in carried)
                + " (a component named only here was not judged as a part of its own)"
            )
        else:
            # The Mac's review of ADR-130: each benefit or context line says so itself.
            line += "; not checked against sources"
        lines.append(line + ".")
    return lines


def _structural_lines(notice: BackgroundNotice | None) -> list[str]:
    """ADR-119 (part-scope-v3 only): steps and whole-configuration items set aside."""
    if notice is None or notice.structural is None:
        return []
    lines = [
        "",
        "## Steps and the whole arrangement, not counted as parts",
        "",
        "Each line is something one reading listed as a part that was instead kept as a "
        "step of a combination, or as the whole arrangement, because its words are all "
        "inside that combination's words. If one of them is a part of its own, describe "
        "what it does and how, and check the idea again.",
        "",
    ]
    if notice.structural_unreadable:
        return [*lines, "- The record of these items could not be read."]
    if not notice.structural:
        return [*lines, "- none"]
    for reading, rule, kind, item, label, held_reading, held in notice.structural:
        what = "combination" if kind == "combination" else "part"
        why = (
            "kept as steps inside"
            if rule == "step" and kind == "combination"
            else "kept as a step of"
            if rule == "step"
            else "not checked as a part of its own; its words are exactly the words of"
        )
        lines.append(
            f"- Reading {reading}'s {what} {_text(item)} ({_text(label)}): {why} reading "
            f"{held_reading}'s combination {_text(held)}."
        )
    return lines


_REACH_WORDS = {
    "STATED_UNKNOWN": "not counted: your idea states this as unknown",
    "PARTS": "counted only for these parts and the combinations that include them: {ids}",
    "COMBINATION": "counted only for this combination of parts: {ids}",
    "EVERY_TARGET": "counted for every part, because it names no part",
    # ADR-126 (research rule general-note-new-only-v1 only).
    "GENERAL_NOTE": (
        "a general note that the word check tied to no part: it held back only a 'new' "
        "verdict on every part, never an 'already exists' one"
    ),
    # ADR-127 v2 (research rule stated-unknown-limits-v2 only).
    "STATED_UNKNOWN_PARTS": (
        "your idea states this as unknown; it could keep only these parts, and the "
        "combinations that include them, from being called new: {ids}"
    ),
    "GENERAL_UNKNOWN": (
        "a general stated unknown: your idea states this as unknown and it is tied to no "
        "part, so it held nothing back"
    ),
    "PARTS_NOTE": (
        "counted for these parts and the combinations that include them: {ids}; it also "
        "kept every other part from being called new"
    ),
}


def _disagreement_rule_lines(notice: BackgroundNotice | None) -> list[str]:
    """ADR-121: said before any finding, so no reader takes a verdict made under the
    scoped rule for one made under the default rule."""
    if notice is None or notice.disagreements is None:
        return []
    return [
        "",
        "How open questions were counted: in this run an open question about how to read "
        "your idea held back only the parts it concerns (rule scoped-v1, ADR-121), not "
        "every part as in the default rule. The list near the end of this summary shows "
        "each question and what it held back.",
        *_verdict_rule_lines(notice),
    ]


# ADR-125 onward: one sentence per research verdict rule a run named.
_VERDICT_RULE_WORDS = {
    "call-confirmed-v2": (
        "Research rule call-confirmed-v2 (ADR-120 amendment): where two parts matched "
        "another part equally well, the matching check's choice was used only when the "
        "parts' own names agreed with it; otherwise the pair stayed an open question."
    ),
    "settled-partner-separate-v1": (
        "Research rule settled-partner-separate-v1 (ADR-132): where a part of one reading "
        "already had its own match in the other, it was never also counted as contained "
        "in a different part that shares some of its text; the two were shown as separate."
    ),
    "typed-parts-v1": (
        "Research rule typed-parts-v1 (ADR-130): something listed as a part that only "
        "repeats a constraint, a claimed benefit or the context of your idea was kept "
        "with the parts it concerns, not judged on its own; a constraint was checked "
        "with its combinations."
    ),
    "direct-match-thin-description-v1": (
        "Research rule direct-match-thin-description-v1 (ADR-131): where your idea as a "
        "whole was judged too thin to assess, a part that one checked source shows with "
        "every feature you state could still be found to exist already, at the level "
        "you state it; it could never be called new."
    ),
    "structural-scope-v2": (
        "Research rule structural-scope-v2 (ADR-119 amendment): had both readings "
        "listed something as a step quoting the same words or sentence, it was kept as "
        "a part in one reading rather than dropped from both."
    ),
    "existence-only-mechanism-v1": (
        "Research rule existence-only-mechanism-v1 (ADR-125): a part whose working your "
        "idea does not describe was still compared. It could be found to exist already "
        "where a source shows it as you describe it, but never called new."
    ),
    "general-note-new-only-v1": (
        "Research rule general-note-new-only-v1 (ADR-126): an open question that names "
        "no part held back only a 'new' verdict on every part, never an 'already "
        "exists' one; a question that shares words with a part held back that part."
    ),
    "general-note-new-only-v2": (
        "Research rule general-note-new-only-v2 (ADR-126): an open question that names "
        "no part held back only a 'new' verdict on every part, never an 'already "
        "exists' one; a question that names a part, or shares a phrase with its "
        "description, held back that part."
    ),
    "combination-statement-v1": (
        "Research rule combination-statement-v1 (ADR-129): a combination the two readings "
        "linked in no agreed way was compared only where one sentence of your idea "
        "relates two of its parts; otherwise it could only be found to exist already. "
        "Links were compared by which parts they join, not their wording."
    ),
    "link-differences-to-combination-v1": (
        "Research rule link-differences-to-combination-v1 (ADR-129): a part both readings "
        "clearly found, but linked differently inside, counted as one part; the "
        "difference was checked on the combinations holding it and is shown beside it."
    ),
    "set-aside-features-v1": (
        "Research rule set-aside-features-v1 (ADR-128): the features of anything set "
        "aside as a step or as the whole arrangement were checked as part of the "
        "combination holding it; they are listed near the end."
    ),
    "stated-unknown-limits-v1": (
        "Research rule stated-unknown-limits-v1 (ADR-127): something your idea says is "
        "unknown held back only a 'new' verdict, and only on the parts it shares words "
        "with (every part when it shares none); it never held back 'already exists'."
    ),
    "stated-unknown-limits-v2": (
        "Research rule stated-unknown-limits-v2 (ADR-127): something your idea says is "
        "unknown held back only a 'new' verdict, and only on the parts it shares words "
        "with; one tied to no part held nothing back and is listed as general."
    ),
    "(unreadable)": (
        "This run named research verdict rules, but their record could not be read; "
        "treat every finding below with care."
    ),
}


def _verdict_rule_lines(notice: BackgroundNotice) -> list[str]:
    if not notice.verdict_rules:
        return []
    return [
        "",
        *(
            _VERDICT_RULE_WORDS.get(rule, f"Research rule {_text(rule)} was in use.")
            for rule in notice.verdict_rules
        ),
    ]


def _disagreement_lines(notice: BackgroundNotice | None) -> list[str]:
    """ADR-121 (scoped-v1 runs only): every open question and how far it reached."""
    if notice is None or notice.disagreements is None:
        return []
    lines = [
        "",
        "## Open questions about how to read your idea, and what each held back",
        "",
        "Under the default rule every one of these would have held back every part. "
        "In this run each held back only what it concerns; a part held back shows no "
        "verdict.",
        "",
    ]
    if notice.disagreements_unreadable:
        return [*lines, "- The record of these questions could not be read."]
    if not notice.disagreements:
        return [*lines, "- none"]
    for text, reach, ids in notice.disagreements:
        words = _REACH_WORDS.get(reach, "counted for every part")
        lines.append(
            f"- {_quote(text)}: " + words.format(ids=", ".join(_text(i) for i in ids)) + "."
        )
    return lines


def _background_lines(notice: BackgroundNotice | None) -> list[str]:
    """ADR-115: candidates the part-scope check kept as context and did not search."""
    if notice is None:
        return []
    lines = [
        "",
        "## Treated as background, not searched",
        "",
        "These candidate parts only restated the idea's background (its problem, a claim, "
        "a figure, a limit, the setting, who it is for or an open question), so they were "
        "kept as context and not searched. If one of them is something your idea does, "
        "describe what it does and how, as a working step, and check the idea again.",
        "",
    ]
    if notice.unreadable:
        return [*lines, "- The record of these candidates could not be read."]
    if not notice.items:
        return [*lines, "- none"]
    # The two readings often set aside the same sentence: one line names both.
    # A line without text stands alone (its index keeps it apart).
    groups: dict[tuple[tuple[str, ...], tuple[str, ...], int], list[str]] = {}
    for index, item in enumerate(notice.items):
        key = (item.kinds, item.texts, -1 if item.texts else index)
        groups.setdefault(key, []).append(
            f"reading {item.reading}, answer {item.answer}, candidate {item.position}"
        )
    for (kinds, texts, _), where in groups.items():
        quoted = "; ".join(_quote(text) for text in texts)
        named = " and ".join(where)
        lines.append(
            f"- {named[0].upper()}{named[1:]}: restates {', '.join(kinds)}"
            + (f": {quoted}" if quoted else "")
            + "."
        )
    return lines


def _element_chart_summary(view: _View, chart: ElementChartNotice | None) -> list[str]:
    """element-chart-v1 (report section only): what each compared source shows, per
    part; nothing when not selected."""
    if chart is None:
        return []
    body: list[str] = []
    for part in view.parts:
        found = chart.get(part.finding.target_id)
        if found is not None:
            label = f"{_quote(part.finding.claim_scope)} [{part.anchor}]"
            lines = summary_lines(found, label)
            # ADR-144: under the element rule, the decision it made, from the finding.
            decide = getattr(chart, "decision", None)
            decision = decide(part.finding.target_id) if decide is not None else None
            framed = getattr(chart, "restates_framing", None)
            framing = bool(framed(part.finding.target_id)) if framed is not None else False
            searched = getattr(chart, "searches_for", None)
            searches = searched(part.finding.target_id) if searched is not None else ()
            body += lines[:1] + rule_lines(
                found,
                part.finding,
                RULE_FLOOR,
                decision,
                framing,
                searches,
                bool(getattr(chart, "last_round_only", False)),
            )
            body += lines[1:]
    if not body:
        return []
    return [
        "",
        "## What the compared sources show, element by element",
        "",
        "Each stated element of a part was checked against each compared source. This "
        "section reports what the check found; it does not change any verdict above. "
        + EXCERPT_RULE,
        "",
        *body,
    ]


def _summary(
    view: _View,
    idea_text: str | None,
    sources_per_unit: int | None = None,
    background: BackgroundNotice | None = None,
    element_chart: ElementChartNotice | None = None,
) -> str:
    ir = view.ir
    overall = ir.overall_finding.verdict
    lines: list[str] = ["# Novelty report", ""]
    if view.review_failure is not None:
        # ADR-062: the failed review is the first thing the reader sees.
        lines += [*_review_failure_statement(view.review_failure), ""]
    if view.reused_first_passes is not None:
        # ADR-093: how the run was made, before any finding.
        lines += [*reused_statement_lines(view.reused_first_passes), ""]
    if idea_text is not None and idea_text.strip():
        lines += [f"> {_text(idea_text)}", ""]
    providers = view.recorded("PROVIDERS_ATTEMPTED")
    searched = (
        ", ".join(_text(str(p)) for p in providers)
        if isinstance(providers, list) and providers
        else "not recorded"
    )
    lines += [f"Checked against public sources up to {view.as_of}. Search providers: {searched}."]
    lines += _disagreement_rule_lines(background)
    codes = view.all_codes()
    caveats = [
        LIMITATION_WORDS[c] for c in ("budget_stopped", "provider_or_access_blocked") if c in codes
    ]
    if caveats:
        lines += ["", " ".join(caveats) + " Read the results with that in mind. [U]"]
    lines += [
        "",
        "## The answer",
        "",
        f"**{VERDICT_SHORT[overall]}{_overall_scope(view, overall)}.** "
        f"{VERDICT_SENTENCE[overall].format(as_of=view.as_of)}",
        "",
    ]
    for part in view.parts:
        f = part.finding
        lines.append(
            f"- {_quote(f.claim_scope)}: {VERDICT_SHORT[f.verdict].lower()}{_scoped(f)}. "
            f"{VERDICT_SENTENCE[f.verdict].format(as_of=view.as_of)} [{part.anchor}]"
        )
    lines += [
        "",
        "## Your idea, part by part",
        "",
        "| Part | Result | Closest earlier work | Main reason |",
        "| --- | --- | --- | --- |",
    ]
    for part in view.parts:
        f = part.finding
        linked = view.citations_for(f.target_id)
        closest = _source_line(linked[0]) if linked else "None compared"
        if linked and not view.decisive(linked[0], f.target_id):
            closest += ", matched but not accepted as decisive"
        kind = (
            " (how the parts combine)"
            if f.whole_configuration or f.target_kind == "COMBINATION"
            else ""
        )
        lines.append(
            f"| {_cell(f.claim_scope.strip().rstrip('.'))}{kind} | "
            f"{VERDICT_SHORT[f.verdict]}{_scoped(f)} | {closest} | "
            f"{_main_reason(view, part)} [{part.anchor}] |"
        )
    lines += _direct_match_lines(view)
    lines += _background_lines(background)
    lines += _structural_lines(background)
    lines += _typed_split_lines(background)
    lines += _carried_lines(background)
    lines += _typed_lines(background)
    lines += _wording_lines(background)
    lines += _disagreement_lines(background)
    lines += _element_chart_summary(view, element_chart)
    lines += ["", *_questions(view, sources_per_unit)]
    lines += [
        "",
        "---",
        "",
        "Full evidence: evidence.md. Complete record: report.json.",
        f"Report {_text(view.report.report_id)}; "
        f"adjudication {_text(view.report.scope.adjudication_id)}.",
        "",
    ]
    return "\n".join(lines)


def _review_failure_statement(notice: ReviewFailureNotice) -> list[str]:
    """ADR-062: a plain statement that the search plan failed its review."""
    return statement_lines(notice, anchors=True)


def _review_failure_appendix(notice: ReviewFailureNotice) -> list[str]:
    out = [
        "## F. Search plan review failure",
        "",
        "Copied from the run's SEARCH_PLAN_REVIEW_FAILURE record (Phase 3, checked against "
        "the plan sealed for adjudication), not from the accepted report: the plan failed "
        "its review and stays unreviewed; the run continued only on the owner's per-run "
        "permission. Full record: search-plan-review-failure.json.",
        f"- Plan sha256: {_text(notice.plan_hash)}",
        f"- Final review: {_text(notice.final_review_id)}",
        f"- Permission: {_text(notice.permission_id)}",
        f"- Unlisted material problems: {notice.unlisted_material_count}",
        "",
    ]
    for number, issue in enumerate(notice.open_material_issues, 1):
        out.append(
            f"- F{number}. {_text(issue.issue_id)} ({_text(issue.category)}): "
            f"{_text(issue.explanation)}"
        )
    out.append("")
    return out


def _questions(view: _View, sources_per_unit: int | None = None) -> list[str]:
    ir = view.ir
    out: list[str] = []

    def section(number: int, title: str, body: Sequence[str]) -> None:
        out.extend([f"## {number}. {title}", "", *body, ""])

    section(
        1,
        "What is proposed",
        [
            f"- {_quote(p.finding.claim_scope)}"
            + (" (how the parts combine)" if p.finding.target_kind == "COMBINATION" else "")
            + f" [{p.anchor}]"
            for p in view.parts
        ],
    )

    by_source: dict[str, list[ReportCitation]] = {}
    for citation in view.citations:
        by_source.setdefault(str(citation.source_id), []).append(citation)
    sources: list[str] = []
    for group in list(by_source.values())[:MAX_SUMMARY_SOURCES]:
        compared = "; ".join(
            dict.fromkeys(
                _quote(view.scope_label(t)) + (" (decisive)" if view.decisive(c, t) else "")
                for c in group
                for t in view.citation_targets[c.display_number]
            )
        )
        refs = "".join(f"[R{c.display_number}]" for c in group[1:])
        sources.append(
            f"- {_source_line(group[0])}{refs}. Compared with: {compared or 'no part recorded'}."
        )
    remaining = len(by_source) - len(sources)
    if remaining > 0:
        sources.append(
            f"- {_count(remaining, 'more source', 'more sources')} in the evidence appendix. [R]"
        )
    section(
        2,
        "Closest existing work",
        sources or ["No earlier work was cited. That is not proof that none exists. [U]"],
    )

    established = [
        p for p in view.parts if p.finding.verdict == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL
    ]
    section(
        3,
        "Already established",
        [
            f"- {_quote(p.finding.claim_scope)}. Do not present this part as original. [{p.anchor}]"
            for p in established
        ]
        or [
            "No part was shown to be already established by the sources reviewed. "
            "That is not proof that none exists. [U]"
        ],
    )

    candidates = [
        p
        for p in view.parts
        if p.finding.verdict
        in {VerdictState.STRONG_EVIDENCE_OF_NOVELTY, VerdictState.POTENTIALLY_NOVEL}
    ]
    undecided = [p for p in view.parts if p.finding.verdict == VerdictState.UNASSESSABLE]
    body = [
        f"- {_quote(p.finding.claim_scope)}: "
        f"{VERDICT_SHORT[p.finding.verdict].lower()}{_scoped(p.finding)}. [{p.anchor}]"
        for p in candidates
    ]
    if not candidates:
        body.append("No part survived as a novelty candidate.")
    if undecided:
        body.append(
            "Undecided, not ruled out: "
            + "; ".join(f"{_quote(p.finding.claim_scope)} [{p.anchor}]" for p in undecided)
            + "."
        )
    section(4, "Where novelty may live", body)

    against: list[str] = []
    for part in view.parts:
        for citation in view.citations_for(part.finding.target_id):
            if view.decisive(citation, part.finding.target_id):
                against.append(
                    f"- {_source_line(citation)} was judged decisive against "
                    f"{_quote(part.finding.claim_scope)}. [{part.anchor}]"
                )
        if part.finding.challenged_phase6_ids:
            against.append(
                f"- {_count(len(part.finding.challenged_phase6_ids), *_CHALLENGE)} to"
                f" {_quote(part.finding.claim_scope)}. [{part.anchor}]"
            )
    section(5, "Strongest evidence against", against or ["No verified challenge was recorded. [U]"])

    value: list[str] = []
    for projection in ir.value_availability:
        if projection.kind == "ATTRIBUTED_INPUT_CLAIM" and projection.claim:
            label = projection.attributed_maturity_label
            state = MATURITY_WORDS[label] if label is not None else "not assessed"
            value.append(
                f"- You state: {_quote(projection.claim)}. This is your claim ({state}). [V]"
            )
        elif projection.kind == "AUTHORITATIVE_VALUE_FINDING" and projection.claim:
            state = (
                MATURITY_WORDS[projection.maturity]
                if projection.maturity is not None
                else "not recorded"
            )
            value.append(f"- {_quote(projection.claim)}: {state}. [V]")
        elif projection.kind == "NO_VALUE_ASSESSMENT":
            value.append(
                "- No independent assessment of benefit was made. "
                "Novelty and value are separate. [V]"
            )
    section(6, "Does the difference matter", value or ["No value information was recorded. [V]"])

    recommendations: list[str] = []
    seen_rec: set[tuple[str, str]] = set()
    for number, requirement in enumerate(ir.validation_requirements, 1):
        key = (requirement.purpose, requirement.proposed_method)
        if key in seen_rec:
            continue
        seen_rec.add(key)
        parts = ", ".join(_quote(view.scope_label(t)) for t in requirement.target_ids)
        recommendations.append(
            f"- {_text(view.humanize(requirement.purpose))}: "
            f"{_text(view.humanize(requirement.proposed_method))}"
            + (f" For: {parts}." if parts else "")
            + f" [P{number}]"
        )
        if len(recommendations) == MAX_SUMMARY_RECOMMENDATIONS:
            break
    if len(seen_rec) < len({(r.purpose, r.proposed_method) for r in ir.validation_requirements}):
        recommendations.append("- More in the evidence appendix. [P]")
    section(
        7, "What would need to be shown", recommendations or ["No recommendation was recorded. [P]"]
    )

    say: list[str] = []
    for number, wording in enumerate(ir.supported_and_qualified_wording, 1):
        phrase = PERMISSION_WORDING[wording.language_class].format(
            scope=_quote(wording.claim_scope), as_of=view.as_of
        )
        ruled = next((p for p in view.parts if p.finding.target_id == wording.target.id), None)
        scope = rule_scope(ruled.finding) if ruled is not None else None
        if scope and wording.language_class == LanguagePermissionClass.SCOPED_POTENTIAL:
            # ADR-144 ruling 15 (a): the sentence the reader is told to repeat names the
            # families that were never searched.
            head, cut, tail = phrase.rpartition(f" as of {view.as_of};")
            phrase = head + f" as of {view.as_of} ({scope});" + tail if cut else phrase
        say.append(f"- Say: {phrase} [W{number}]")
    if any(p.finding.verdict != VerdictState.STRONG_EVIDENCE_OF_NOVELTY for p in view.parts):
        say.append("- Avoid: saying the whole idea is new, or that nobody has done it.")
    if ir.unsupported_wording_examples:
        say.append(
            f"- {_count(len(ir.unsupported_wording_examples), *_EXAMPLE)} of wording to avoid. [W]"
        )
    section(8, "What you can say today", say)

    section(9, "What was not checked", _not_checked(view, sources_per_unit))
    return out


_SOURCE_COUNT_WORDS = {1: ("One source", "was"), 2: ("Two sources", "were")}


def _not_checked(view: _View, sources_per_unit: int | None = None) -> list[str]:
    lines: list[str] = []
    if sources_per_unit is not None:
        # ADR-059: stated only when a per-run limit below the default was applied.
        words, verb = _SOURCE_COUNT_WORDS.get(
            sources_per_unit, (f"{sources_per_unit} sources", "were")
        )
        lines.append(f"- {words} per unit {verb} compared (a per-run limit; the default is 3). [U]")
    codes = view.all_codes()
    if "budget_stopped" in codes:
        lines.append(f"- {LIMITATION_WORDS['budget_stopped']} [U]")
    cells = view.coverage_cells()
    blocked = sorted(
        {str(c.get("evidence_family")) for c in cells if c["_state"] == "BLOCKED_NO_PROVIDER"}
    )
    if blocked:
        names = ", ".join(_family(f) for f in blocked)
        lines.append(
            "- No search provider for "
            f"{_count(len(blocked), 'kind of source', 'kinds of source')}: "
            f"{names}. [C]"
        )
    degraded = [
        c for c in cells if c["_state"] in {"DEGRADED", "PROVIDER_FAILURE", "BLOCKED_PLAN_DEFECT"}
    ]
    if degraded:
        lines.append(
            f"- {_count(len(degraded), 'search was', 'searches were')} incomplete or failed. [C]"
        )
    partial = [c for c in view.citations if str(c.passage_access_state) != "FULL_TEXT"]
    if partial:
        lines.append(
            f"- {_count(len(partial), 'cited passage', 'cited passages')} came from less than "
            "the full text. [R]"
        )
    for kind, text in (
        (
            "INPUT_UNKNOWN",
            ("detail the description leaves open", "details the description leaves open"),
        ),
        ("INPUT_NEED", ("clarification needed from you", "clarifications needed from you")),
        (
            "RESEARCH_GAP",
            ("follow-up search not carried out", "follow-up searches not carried out"),
        ),
    ):
        count = len(view.uncertainty(kind))
        if count:
            lines.append(f"- {_count(count, *text)}. [U]")
        if kind == "INPUT_UNKNOWN":
            # ADR-071: each open kind, with only the parts whose gate recorded it.
            for sentence, scopes in view.open_part_kinds().items():
                names = ", ".join(_quote(scope) for scope in scopes)
                lines.append(
                    f"- {_text(sentence)} The findings for {names} depend on which kind "
                    "is meant. [U]"
                )
    other = [c for c in codes if c not in LIMITATION_WORDS]
    if other:
        lines.append(
            f"- {_count(len(other), 'other recorded limitation', 'other recorded limitations')}. "
            "[U]"
        )
    lines.append(
        "- Full list: "
        f"{_count(len(view.ir.uncertainty_summary), *_UNCERTAINTY)} "
        "in the evidence appendix. [U]"
    )
    return lines


def _element_chart_evidence(view: _View, chart: ElementChartNotice | None) -> list[str]:
    if chart is None:
        return []
    body: list[str] = []
    for part in view.parts:
        found = chart.get(part.finding.target_id)
        if found is not None:
            body += evidence_lines(found, f"{_quote(part.finding.claim_scope)} [{part.anchor}]")
    return ["## X. Element chart", "", *body] if body else []


def _evidence(view: _View, element_chart: ElementChartNotice | None = None) -> str:
    ir = view.ir
    report = view.report
    out: list[str] = [
        "# Evidence appendix",
        "",
        f"Report {_text(report.report_id)}. Assessment {_text(report.scope.assessment_id)}. "
        f"Adjudication {_text(report.scope.adjudication_id)}. Cutoff {view.as_of}.",
        "",
        "Every entry below is copied from the accepted report. Long records are named "
        "with their size and digest; their full text is in report.json.",
        "",
        *(_review_failure_appendix(view.review_failure) if view.review_failure is not None else ()),
        *(
            reused_appendix_lines(view.reused_first_passes)
            if view.reused_first_passes is not None
            else ()
        ),
        "## E. Findings by part",
        "",
        f"Overall: {ir.overall_finding.verdict.value} "
        f"({VERDICT_SHORT[ir.overall_finding.verdict]}"
        f"{_overall_scope(view, ir.overall_finding.verdict)}).",
        "",
    ]
    for part in view.parts:
        f = part.finding
        out += [
            f"### {part.anchor}. {_text(f.claim_scope)}",
            "",
            f"- Target: {_text(f.target_id)} ({_text(str(f.target_kind))}"
            + (", whole configuration" if f.whole_configuration else "")
            + ")",
            f"- Verdict: {f.verdict.value} ({VERDICT_SHORT[f.verdict]}{_scoped(f)})",
            "- Permitted language: " + ", ".join(c.value for c in f.language_permission),
            "- Gates: "
            + ", ".join(_text(g) for g in (f.gate_a_id, f.gate_b_id, f.gate_c_id, f.gate_d_id)),
            *_direct_match_evidence(view, f.target_id),
            "- Decisive: "
            + (", ".join(_text(i) for i in f.decisive_phase6_ids) or "none recorded"),
            "- Supporting: "
            + (", ".join(_text(i) for i in f.supporting_phase6_ids) or "none recorded"),
            "- Challenged: "
            + (", ".join(_text(i) for i in f.challenged_phase6_ids) or "none recorded"),
            "- Limitations:",
            *(
                f"  - {_text(code)}: {_limitation_sentence(code, view)} "
                f"[L{view.limitation_numbers[code]}]"
                for code in f.limiting_factors
            ),
            "",
        ]
    out += ["## R. Sources", ""]
    for citation in view.citations:
        source = citation.source_metadata.source
        locator = citation.locator
        link = citation.external_link or ""
        safe_link = link if re.fullmatch(r"https://[^\s<>()\[\]`|]+", link) else ""
        out += [
            f"### R{citation.display_number}. {_text(source.canonical_title)}",
            "",
            f"- Published: {_year(citation)}; type {_text(str(source.source_type))}; "
            f"access {_access(citation)}",
            f"- Link: {_text(safe_link) if safe_link else 'not recorded'}",
            f"- Source {_text(str(citation.source_id))}; "
            f"version {_text(str(citation.source_version_id))}; "
            f"passage {_text(str(citation.passage_id))}; "
            f"comparison {_text(citation.comparison_id)}",
            f"- Locator: {_text(str(locator.kind))} {_text(locator.label or '')}, characters "
            f"{locator.char_start}-{locator.char_end}",
            "- Compared with: "
            + (
                "; ".join(
                    _quote(view.scope_label(t))
                    + (" (decisive)" if view.decisive(citation, t) else "")
                    for t in view.citation_targets[citation.display_number]
                )
                or "no part recorded"
            ),
            "- Limitations: "
            + (
                ", ".join(f"[L{view.limitation_numbers[x]}]" for x in citation.limitations)
                or "none recorded"
            ),
            "",
        ]
    out += ["## C. Search coverage", ""]
    cells = view.coverage_cells()
    if cells:
        out += [
            "| Part | Kind of source | State | Results inspected |",
            "| --- | --- | --- | --- |",
        ]
        for cell in cells:
            state = str(cell["_state"])
            out.append(
                f"| {_cell(view.scope_label(str(cell.get('mcu_id'))))} | "
                f"{_family(cell.get('evidence_family'))} | "
                f"{COVERAGE_WORDS.get(state, _text(state))} | "
                f"{_text(str(cell.get('inspected_results')))} |"
            )
    else:
        out.append("No coverage cells recorded.")
    out += ["", "## V. Value", ""]
    for projection in ir.value_availability:
        label = projection.attributed_maturity_label
        out.append(
            f"- {projection.kind}: {_text(projection.claim) if projection.claim else 'no claim'}; "
            f"maturity {projection.maturity.value if projection.maturity else 'not assessed'}; "
            f"attributed label {label.value if label is not None else 'none'}"
        )
    out += ["", "## W. Wording", ""]
    for number, wording in enumerate(ir.supported_and_qualified_wording, 1):
        out.append(
            f"- W{number} ({wording.use}, {wording.language_class.value}): "
            f"{_text(wording.wording_text)} "
            "Limitations: "
            + ", ".join(f"[L{view.limitation_numbers[x]}]" for x in wording.necessary_limitations)
        )
    for wording in ir.unsupported_wording_examples:
        text = wording.wording_text.removeprefix(_UNSUPPORTED_PREFIX).strip()
        out.append(
            f"- Avoid ({', '.join(_text(c) for c in wording.violation_reason_codes)}): "
            f"{_text(text)}"
        )
    out += ["", "## P. What would need to be shown", ""]
    for number, requirement in enumerate(ir.validation_requirements, 1):
        out += [
            f"### P{number}. {_text(requirement.purpose)}",
            "",
            f"- For: {', '.join(_text(view.scope_label(t)) for t in requirement.target_ids)}",
            f"- Method: {_text(requirement.proposed_method)}",
            f"- Baseline: {_text(requirement.generic_baseline_description or 'not recorded')}",
            "- Measurements: "
            + ("; ".join(_text(m) for m in requirement.proposed_measurements) or "none recorded"),
            "- Success criterion: "
            + (
                f"{_text(criterion.text)} (a proposed choice to justify)"
                if (criterion := requirement.proposed_success_criterion) is not None
                else "not recorded"
            ),
            "- Limitations: "
            + (
                ", ".join(f"[L{view.limitation_numbers[x]}]" for x in requirement.limitations)
                or "none recorded"
            ),
            "",
        ]
    out += _element_chart_evidence(view, element_chart)
    out += ["## U. Uncertainty", ""]
    for item in ir.uncertainty_summary:
        target = f" ({_text(view.scope_label(item.target.id))})" if item.target is not None else ""
        out.append(
            f"- {_text(item.upstream_kind)} {_text(item.state)}{target}: "
            f"{_short_record(item.reason)} "
            f"[{_text(item.uncertainty_id)}]"
        )
    out += ["", "## L. Limitations", ""]
    for text, number in view.limitation_numbers.items():
        out.append(f"- L{number}. {_short_record(text)}")
    out += ["", "## Report limitations", ""]
    out += [f"- [L{view.limitation_numbers[x]}]" for x in ir.report_limitations] or [
        "- none recorded"
    ]
    out.append("")
    return "\n".join(out)


def _scoped(finding: TargetFinding) -> str:
    """Ruling 15 (a): a "potentially new" under the element rule never stands bare."""
    scope = rule_scope(finding)
    return f" ({scope})" if scope else ""


def _overall_scope(view: "_View", overall: VerdictState) -> str:
    scopes = {s for p in view.parts if (s := rule_scope(p.finding))}
    if overall != VerdictState.POTENTIALLY_NOVEL or not scopes:
        return ""
    return f" ({next(iter(scopes))})" if len(scopes) == 1 else " (each part names its sources)"


_VERDICT_WORDS = re.compile(
    r"possibly new|may be new|potentially new|potentially novel|POTENTIALLY_NOVEL", re.I
)


def _rendered(line: str, scope: str, user: list[str]) -> bool:
    """n1: ``scope`` occurs in ``line`` at least once outside every span of the idea's
    own words (so a claim quoting the scope never stands for it, and a claim word that
    happens to lie inside the rendered scope never hides it)."""
    spans = [(m.start(), m.start() + len(t)) for t in user for m in re.finditer(re.escape(t), line)]
    start = line.find(scope)
    while start != -1:
        end = start + len(scope)
        if not any(a <= start and end <= b for a, b in spans):
            return True
        start = line.find(scope, start + 1)
    return False


def _check_rule_scope(view: "_View", summary: str, evidence: str) -> None:
    """Ruling 15 (a): refuse a reader report that prints a part's "potentially new" under
    the element rule without the scope that goes with it.

    The lines checked are the ones the renderer itself writes with a verdict: every line
    carrying a part's anchor ([E#]) or wording number ([W#], "- W# ("), a part's evidence
    "- Verdict:" line, the element rule's line under a part's chart entry, and the overall
    lines. Such a line holding the verdict's words (the idea's own wording of its parts
    set aside) must carry the scope of each ruled part it belongs to; an overall line
    must carry a scope. Recorded text that the renderer only passes through (source
    titles, element text, reasons) is not read on lines of its own."""
    scoped = {p.finding.target_id: scope for p in view.parts if (scope := rule_scope(p.finding))}
    if not scoped:
        return
    anchors = {p.anchor: p.finding.target_id for p in view.parts}
    numbers = {
        f"W{n}": w.target.id for n, w in enumerate(view.ir.supported_and_qualified_wording, 1)
    }
    user = sorted(
        {
            t
            for p in view.parts
            for t in (
                _quote(p.finding.claim_scope),
                _text(p.finding.claim_scope),
                p.finding.claim_scope,
            )
            if t.strip()
        },
        key=len,
        reverse=True,
    )
    general = (*scoped.values(), "each part names its sources")
    for text in (summary, evidence):
        block: str | None = None  # the "### X#." block a line is in
        item: str | None = None  # the chart entry ("- **name** [E#]") a line is under
        for line in text.splitlines():
            heading = re.match(r"###\s+([A-Z]+\d+)\.", line)
            if heading:
                block = heading.group(1)
            elif line.startswith("#"):
                block = None
            entry = re.match(r"- \*\*.*\[(E\d+)\]", line)
            if entry:
                item = entry.group(1)
            elif not line.startswith("  "):
                item = None
            bare = line
            for t in user:
                bare = bare.replace(t, "")
            if not _VERDICT_WORDS.search(bare):
                continue
            ids = {anchors[a] for a in re.findall(r"\[(E\d+)\]", line) if a in anchors}
            ids |= {numbers[w] for w in re.findall(r"\[(W\d+)\]", line) if w in numbers}
            own = re.match(r"- (W\d+) \(", line)
            if own and own.group(1) in numbers:
                ids.add(numbers[own.group(1)])
            if line.startswith("- Verdict:") and block in anchors:
                ids.add(anchors[block])
            if line.startswith("  - Element rule:") and item in anchors:
                ids.add(anchors[item])
            overall = line.startswith(("**", "Overall:"))
            if ids:  # the scope must be the renderer's, not the idea's own words (n1)
                missing = any(not _rendered(line, scoped[i], user) for i in ids if i in scoped)
            elif overall:
                missing = not any(_rendered(line, g, user) for g in general)
            else:
                continue
            if missing:
                raise ValueError("a potentially new part under the element rule lacks its scope")


def render_reader_report(
    report: CompiledAssessmentReport,
    *,
    idea_text: str | None = None,
    sources_per_unit: int | None = None,
    review_failure: ReviewFailureNotice | None = None,
    reused_first_passes: ReusedFirstPassNotice | None = None,
    direct_matches: DirectMatchNotice | None = None,
    background: BackgroundNotice | None = None,
    element_chart: ElementChartNotice | None = None,
) -> ReaderRenditions:
    """Render the reader report and its evidence appendix from one accepted report.

    ``sources_per_unit`` (ADR-059) is set only for a run whose Phase 6 compared fewer
    sources per unit than the default; when absent the output bytes are unchanged.
    ``background`` (ADR-115) is set only for a run made with the part-scope check; when
    absent the output bytes are unchanged.
    """
    view = _View(report, review_failure, reused_first_passes, direct_matches)
    summary = _summary(view, idea_text, sources_per_unit, background, element_chart)
    evidence = _evidence(view, element_chart)
    _check_rule_scope(view, summary, evidence)
    return ReaderRenditions(
        report_id=report.report_id,
        summary=summary,
        evidence=evidence,
        summary_digest=_digest(report.report_id, "summary", summary),
        evidence_digest=_digest(report.report_id, "evidence", evidence),
    )


_ANCHOR = re.compile(r"\[([A-Z])(\d*)\]")


def validate_reader_renditions(
    report: CompiledAssessmentReport,
    renditions: ReaderRenditions,
    *,
    idea_text: str | None = None,
    sources_per_unit: int | None = None,
    review_failure: ReviewFailureNotice | None = None,
    reused_first_passes: ReusedFirstPassNotice | None = None,
    direct_matches: DirectMatchNotice | None = None,
    background: BackgroundNotice | None = None,
    element_chart: ElementChartNotice | None = None,
) -> None:
    """Re-render and require identical bytes, and that every summary reference resolves."""
    expected = render_reader_report(
        report,
        idea_text=idea_text,
        sources_per_unit=sources_per_unit,
        review_failure=review_failure,
        reused_first_passes=reused_first_passes,
        direct_matches=direct_matches,
        background=background,
        element_chart=element_chart,
    )
    if expected != renditions:
        raise ReportProposalError("reader rendition differs from its deterministic re-render")
    sections = {m.group(1) for m in re.finditer(r"^## ([A-Z])\. ", renditions.evidence, re.M)}
    entries = set(re.findall(r"^### ([A-Z]\d+)\. ", renditions.evidence, re.M))
    entries |= set(re.findall(r"^- ([A-Z]\d+)[ .(]", renditions.evidence, re.M))
    for match in _ANCHOR.finditer(renditions.summary):
        letter, number = match.group(1), match.group(2)
        if letter not in sections or (number and f"{letter}{number}" not in entries):
            raise ReportProposalError(f"reader reference [{letter}{number}] has no appendix entry")
