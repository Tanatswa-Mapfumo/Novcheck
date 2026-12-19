"""Fidelity of the compact role display on live run 11's packet (interface note §5).

The packet is loaded from ``tests/fixtures/run11_packet`` (run 11's canonical-typed-v2
prosecution case_packet, rebuilt offline from the saved Phase 6 graph), never from the
evidence directory, and must equal run 11's recorded packet before any measurement.
No network and no model call.
"""

import gzip
import hashlib
import json
import re
from collections import Counter
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from novelty_harness.adjudication.batch_models import RoleBatchConfigurationV1
from novelty_harness.adjudication.batch_prompts import (
    batch_context,
    batch_method,
    role_batch_request,
)
from novelty_harness.adjudication.compact_display import (
    UNCITED_PASSAGE_ALIAS,
    _display_json,
    _render_aliased,
    render_compact_display,
)
from novelty_harness.adjudication.needs import gate_d_external_fact_bases
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.prompts import UNTRUSTED_CONTEXT_SUFFIX
from novelty_harness.adjudication.reask_guard import judge_basis_ids
from novelty_harness.adjudication.target_index import target_citation_index
from novelty_harness.application.phase7_model_adapter import _packet_block
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json

FIXTURE = Path(__file__).parents[2] / "fixtures" / "run11_packet"
PACKET_GZ = FIXTURE / "run11-prosecution-packet.json.gz"
# Recorded by run 11 (tests/fixtures/run11/answers.json on claude/run11-replay): the
# packet digest, the batch partition and configuration, and the stored
# semantic_request_hash of call 31 (batch prosecution, attempt 1).
RUN11_PACKET_DIGEST = "4b5e4a260165da1ed0f8973423248b416cd89657a145e7fb5e31d2155f6b9c01"
RUN11_TARGET_IDS = (
    "mcu_comb_bfa46c7a41019798eefd124d",
    "mcu_ref_0279bc48f0f83840d4526e2a6b8b5cd3",
    "mcu_ref_105304564eab37d08da1e83fa412bbbb",
    "mcu_ref_12ffcdef10f0eebe3e163793a6d6d3f2",
    "mcu_ref_8d2b27c32a9bd578d48831e315c678c9",
    "mcu_ref_e2b0a84f223ad6ba7a2eaa378e5665a2",
)
RUN11_CONFIGURATION: dict[str, Any] = {
    "config": {
        "metadata": {
            "batch_packet_projection": "canonical-typed-v2",
            "batch_recovery_note": "named-rule-v1",
        },
        "model": "deepseek-v4-pro",
        "schema_version": "0.1",
        "temperature": 0.0,
    },
    "provider": "deepseek",
}
RUN11_PROSECUTION_REQUEST_HASH = "4a085cd337f8d01331f55f6651e77b7c67287717a09c2b2b362e558d9d1cc20f"
RUN11_CASE_ID = "p7case_8e1da4ab0858a9d9f7df9bb42b8f5875a1fe0c4bde40cea21e0c3d9db710d786"
NONE_TARGETS = ("mcu_ref_8d2b27c32a9bd578d48831e315c678c9", "mcu_comb_bfa46c7a41019798eefd124d")
# Today's canonical bytes on run 11's packet (sha256 of the block text), pinned before
# this change.
CANONICAL_V2_CASE_PACKET_SHA = "7ece1ac5be8179f9d9e5ce2287ead7d583a145aa4a81a15ea8eb8a9544af72e9"
SELECTED_TARGET_IDS_SHA = "de57d1ad47dbceba79d5421d5e2dd68eef8f113fd52d17a75a2f633740d2c4b8"
# Proposal §6 / interface §5.4: whole batch prosecution request 199,415 chars ±5%,
# measured with today's instruction plus a 2,200-char allowance for the rule text
# until the rule half pins the real instruction.
REQUEST_TARGET = 199_415
RULE_TEXT_ALLOWANCE = 2_200

# Declared allowed absences (proposal §6.1), as patterns on the generalised leaf path
# ("[]" for list positions, "{h}" for hash-valued keys). Any other absence fails.
ALLOWED_ABSENT = tuple(
    re.compile(pattern)
    for pattern in (
        # E7 type envelopes.
        r"\.contract_kind$",
        r"\.schema_version$",
        # E9 pipeline timestamps.
        r"\.(observed_at|discovered_at|retrieved_at|started_at|finished_at)$",
        r"\.attempts\[\]\.at$",
        # E10 content hashes and digests, request hashes; P5 attestation proof.
        r"\.(content_hash|source_content_hash|version_content_hash|content_digest)$",
        r"\.(claim_digest|request_hash|parent_content_digest|passage_digest)$",
        r"\.attestation\.(start_offset|end_offset|unit_start|unit_end)$",
        # E5 packet identity.
        r"^\.(manifest_id|manifest_digest|phase6_view_digest)$",
        # M4 upstream bindings.
        r"^\.manifest\.(upstream_artifact_digests\.|upstream_artifact_ids[.\[]"
        r"|unknown_upstream_artifacts\[\])",
        # C8 internal record IDs (the copies on comparisons and relation nodes; the
        # chain's own mapping, verification and proposition records keep theirs).
        r"\.(commit_id|commit_ids\[\]|input_commit_ids\[\])$",
        r"^\.phase6_view\.committed_comparisons\[\]\.(proposition_node_id"
        r"|comparison\.classification\.(mapping_id|verification_id)"
        r"|comparison\.comparison\.(chain\.edge\.)?(claim_id|mapping_id|proposition_id"
        r"|verification_id))$",
        r"^\.phase6_view\.authorized_graph_relations\[\]\.(edge\.attributes\.proposition_id"
        r"|proposition_node\.attributes\.(mapping_id|proposition_id|verification_id))$",
        # A1 trace references.
        r"^\.phase6_view\.audit_refs\[\]$",
        # S5 OpenAlex author and institution IDs and institution lineage.
        r"\.authors\[\]\.author\.id$",
        r"\.authors\[\]\.institutions\[\]\.(id|lineage\[\])$",
        r"\.authors\[\]\.affiliations\[\]\.institution_ids\[\]$",
        # Q5 request telemetry (attempt count and status codes are summarised).
        r"\.request_events\[\]\.attempts\[\]\.(pacing_delay_seconds|cooldown_seconds"
        r"|retry_delay_seconds|attempt|status_code)$",
        r"\.request_events\[\]\.attempts\[\]\.rate_limit\.",
    )
)
# S6: the constant start cursor, only with the value "*".
START_CURSOR = re.compile(r"\.params\.cursor$")
# S3: inverted indexes, only where the reconstruction equals the shown abstract.
INVERTED_INDEX = re.compile(r"\.raw_metadata\.abstract_inverted_index\.")
RENAMED_KEYS = {"view_version": "phase6_view_version"}
HEX_KEY = re.compile(r"^[0-9a-f]{32,}$")


@cache
def run11_packet() -> AdjudicationCasePacket:
    """Run 11's packet from the fixture, checked against the recorded digest and case."""
    raw = gzip.decompress(PACKET_GZ.read_bytes())
    assert hashlib.sha256(raw).hexdigest() == CANONICAL_V2_CASE_PACKET_SHA
    document = json.loads(raw)
    document.pop("gate_d_external_fact_bases")  # added by the batch projection
    packet = AdjudicationCasePacket.model_validate(document)
    assert packet.digest == RUN11_PACKET_DIGEST
    assert packet.case_id == RUN11_CASE_ID
    return packet


@pytest.fixture(scope="module")
def packet() -> AdjudicationCasePacket:
    return run11_packet()


@pytest.fixture(scope="module")
def text(packet: AdjudicationCasePacket) -> str:
    targets = RUN11_TARGET_IDS
    return render_compact_display(packet, role="PROSECUTION", target_ids=targets).text


@pytest.fixture(scope="module")
def source(packet: AdjudicationCasePacket) -> dict[str, Any]:
    targets = RUN11_TARGET_IDS
    block = batch_context(packet, targets, projection_version="canonical-typed-v2")[0]
    return json.loads(block.text)


def _todays_legacy_text(packet: AdjudicationCasePacket) -> str:
    """Today's legacy JSON-mode case_packet, as `_packet_block` built it before the
    selector existed (and as batch legacy-json-v1 builds it)."""
    display = packet.model_dump(mode="json")
    display["gate_d_external_fact_bases"] = [
        b.model_dump(mode="json") for b in gate_d_external_fact_bases(packet)
    ]
    return canonical_json(display)


def _section(text: str, start: str, end: str) -> list[str]:
    lines = text.split("\n")
    first = next(i for i, line in enumerate(lines) if line.startswith(start))
    last = next(i for i, line in enumerate(lines) if i > first and line.startswith(end))
    return lines[first + 1 : last]


def _absent_leaves(document: Any, text: str) -> Counter[str]:
    missing: Counter[str] = Counter()

    def walk(value: Any, path: str, key: str | None) -> None:
        if isinstance(value, dict):
            for name, item in value.items():
                walk(item, path + "." + ("{h}" if HEX_KEY.match(name) else name), name)
        elif isinstance(value, list):
            for item in value:
                walk(item, path + "[]", key)
        elif value is None:
            return  # Nulls convention
        elif isinstance(value, str):
            escaped = json.dumps(value, ensure_ascii=False)[1:-1]
            if escaped not in text and value not in text:
                missing[path] += 1
        elif isinstance(value, float):
            if json.dumps(value) not in text:
                missing[path] += 1
        elif key is not None:
            names = {key, RENAMED_KEYS.get(key, key)}
            if not any(f'"{name}"' in text or f"{name}=" in text for name in names):
                missing[path] += 1

    walk(document, "", None)
    return missing


def tokenised(document: Any, *, inject: bool = False) -> tuple[Any, list[tuple[str, str]]]:
    """A copy of `document` in which every non-null leaf gets a string token unique to its
    (generalised path, value), so a dropped or overwritten value cannot hide behind an
    equal string elsewhere. With `inject`, every object (except word-position and
    keyed maps) also gains an unknown field, which must be shown rather than dropped.
    Returns the copy and the (path, token) pairs to look for."""
    tokens: dict[tuple[str, str], str] = {}

    def token(path: str, value: str) -> str:
        return tokens.setdefault((path, value), f"{value}~t{len(tokens)}~")

    def walk(value: Any, path: str) -> Any:
        if isinstance(value, dict):
            out = {
                name: walk(item, path + "." + ("{h}" if HEX_KEY.match(name) else name))
                for name, item in value.items()
            }
            if inject and not MAP_PATHS.search(path):
                out["zz_unknown_field"] = token(path + ".zz_unknown_field", "unknown")
            return out
        if isinstance(value, list):
            return [walk(item, path + "[]") for item in value]
        if value is None or INVERTED_INDEX.search(path + "."):
            return value
        if isinstance(value, str):
            return token(path, value)
        # Numbers and booleans become unique strings too, so a changed, flipped or
        # dropped value cannot pass because an equal value is shown elsewhere.
        return token(path, json.dumps(value))

    return walk(document, ""), [(path, tok) for (path, _), tok in tokens.items()]


# Objects whose keys are data (words, hashes, families, signal names), not fields.
MAP_PATHS = re.compile(
    r"(abstract_inverted_index|research_result\.chronology|\.temporal_assessments|\.by_family|\.signals"
    r"|\.upstream_artifact_digests|\.method_versions|\.params|\.date_parts)$"
)


def unshown_tokens(text: str, pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [
        (path, tok)
        for path, tok in pairs
        if tok not in text
        and json.dumps(tok, ensure_ascii=False)[1:-1] not in text
        and not any(pattern.search(path) for pattern in ALLOWED_ABSENT)
    ]


def render_view(packet: AdjudicationCasePacket, view: dict[str, Any]) -> str:
    """The rendered view with ADR-088's aliases mapped back to the passage IDs, so the
    fidelity checks see every value (the alias itself is tested in test_compact_display)."""
    text, aliased = _render_aliased(
        view,
        target_citation_index(packet),
        tuple(canonical_hash(p) for p in packet.target_profiles),
    )
    plain = unalias(text, aliased)
    # ADR-088 replaces whole tokens only: each aliased ID occurs in the un-aliased text
    # exactly as often as its alias in the shown text (no partial or missed match).
    for position, passage_id in enumerate(aliased, start=1):
        assert plain.count(passage_id) == text.count(f"{UNCITED_PASSAGE_ALIAS}{position}") > 0
        assert passage_id not in text
    return plain


def unalias(text: str, aliased: tuple[str, ...]) -> str:
    return re.sub(
        re.escape(UNCITED_PASSAGE_ALIAS) + r"(\d+)",
        lambda match: aliased[int(match.group(1)) - 1],
        text,
    )


def test_no_value_is_dropped_or_overwritten(packet: AdjudicationCasePacket) -> None:
    """Every string leaf, made unique per path, is shown unless its row is declared;
    copies that differ from the shown copy (here: all of them) are shown too."""
    view, pairs = tokenised(_display_json(packet))
    assert unshown_tokens(render_view(packet, view), pairs) == []


def test_unknown_fields_are_shown(packet: AdjudicationCasePacket) -> None:
    view, pairs = tokenised(_display_json(packet), inject=True)
    text = render_view(packet, view)
    assert unshown_tokens(text, pairs) == []
    assert sum(1 for path, _ in pairs if path.endswith(".zz_unknown_field")) > 100


def test_leaf_by_leaf_only_declared_rows_lose_values(source: dict[str, Any], text: str) -> None:
    missing = _absent_leaves(source, text)
    undeclared = {
        path: count
        for path, count in missing.items()
        if not any(pattern.search(path) for pattern in ALLOWED_ABSENT)
        and not START_CURSOR.search(path)
        and not INVERTED_INDEX.search(path)
    }
    assert undeclared == {}


def test_start_cursor_and_inverted_index_absences_are_the_declared_ones(
    source: dict[str, Any], text: str
) -> None:
    research = source["manifest"]["research_result"]
    queries = [q for b in research["batches"] for q in b["compiled_queries"]] + [
        e["compiled_query"] for e in research["request_events"]
    ]
    assert queries
    for query in queries:
        cursor = query["params"].get("cursor")
        assert cursor in (None, "*") or json.dumps(cursor) in text
    candidates = [c for b in research["batches"] for c in b["candidates"]]
    for group in ("fused_candidates", "candidate_clusters"):
        candidates += [d for item in research[group] for d in item["discoveries"]]
    rebuilt = 0
    for candidate in candidates:
        metadata = candidate["raw_metadata"]
        index = metadata.get("abstract_inverted_index")
        if not index:
            continue
        words = {p: w for w, places in index.items() for p in places}
        reconstruction = " ".join(words[p] for p in sorted(words))
        shown = metadata.get("abstract") == reconstruction
        assert shown or json.dumps(reconstruction, ensure_ascii=False)[1:-1] in text
        rebuilt += 1
    assert rebuilt


def test_required_presences(packet: AdjudicationCasePacket, text: str) -> None:
    comparisons = [json.loads(line) for line in _section(text, "COMPARISONS", "AUTHORIZED")]
    assert len(comparisons) == 4
    tiers = {
        str(c.comparison.classification.classification_id): c.comparison.comparison.chain.edge
        for c in packet.comparisons
    }
    for row in comparisons:
        edge = tiers[row["classification"]["classification_id"]]
        assert edge.quality_tier is not None
        assert row["edge"]["quality_tier"] == edge.quality_tier.value == "B"

    targets = [json.loads(line) for line in _section(text, "TARGETS", "MCU GRAPH")]
    assert [t["target_id"] for t in targets] == [p.target_id for p in packet.target_profiles]
    for row, profile in zip(targets, packet.target_profiles, strict=True):
        assert row["target_profile_digest"] == canonical_hash(profile)
    assert len(targets) == 6

    batches = [json.loads(line) for line in _section(text, "QUERIES", "REQUEST SUMMARY")]
    queries = [q for b in batches for q in b["compiled_queries"]]
    assert len(queries) == 12
    for query in queries:
        assert query["endpoint"]
        assert {"per_page", "rows"} & set(query["params"])
    research = packet.manifest.research_result
    assert research is not None
    cursors = [b.next_cursor for b in research.batches if b.next_cursor is not None]
    assert [b.get("next_cursor") for b in batches if "next_cursor" in b] == cursors

    events = [json.loads(line) for line in _section(text, "REQUEST SUMMARY", "PHASE 6 LEDGER")]
    assert len(events) == 12
    assert all(e["provider_version"] for e in events)
    for row, event in zip(events, research.request_events, strict=True):
        assert row["attempts"] == len(event.attempts)
        assert row["status_codes"] == [a["status_code"] for a in event.attempts]

    assert "CANDIDATE CHRONOLOGY (unmatched key)" not in text
    sources = _section(text, "SOURCES", "QUERIES")
    rows = [json.loads(line) for line in sources if line.startswith('{"source"')]
    assert sum(len(r.get("chronology", [])) for r in rows) == 12
    assert sum(len(r.get("temporal", [])) for r in rows) == 12

    meta = next(line for line in text.split("\n") if line.startswith("MCU GRAPH META "))
    graph = json.loads(meta.removeprefix("MCU GRAPH META "))
    assert (
        graph["idea_id"] == json.loads(canonical_json(packet))["manifest"]["mcu_graph"]["idea_id"]
    )
    assert graph["provenance"].startswith("P")

    ledger = _section(text, "outcomes columns=", "COVERAGE EXCLUSIONS")
    header = json.loads(
        next(
            line for line in text.split("\n") if line.startswith("outcomes columns=")
        ).removeprefix("outcomes columns=")
    )
    rows_ = [dict(zip(header, json.loads(line), strict=True)) for line in ledger]
    failed = [r for r in rows_ if r["decision"] == "FAILED_PASSAGE_SELECTION"]
    assert len(failed) == 2
    assert all(r["citable"] == "NOT CITABLE" for r in rows_)
    assert len(rows_) == 32  # 30 EXCLUDED_SOURCE_BOUND + 2 FAILED_PASSAGE_SELECTION

    index = _section(text, "TARGET INDEX", "TARGETS")
    for target in NONE_TARGETS:
        at = next(i for i, line in enumerate(index) if line.startswith(f"- {target} "))
        assert index[at + 1].startswith("    comparisons=NONE")
        assert any(
            "NOT CITABLE: FAILED_PASSAGE_SELECTION" in line for line in index[at + 1 : at + 4]
        )


def test_index_is_rendered_from_the_shared_function(
    packet: AdjudicationCasePacket, text: str
) -> None:
    index = target_citation_index(packet)
    lines = _section(text, "TARGET INDEX", "TARGETS")
    assert [line.split(" ")[1] for line in lines if line.startswith("- ")] == [
        e.target_id for e in index
    ]
    for entry in index:
        for item in entry.comparisons:
            assert f"comparison={item.classification_id} relation={item.relation} " in text
            for relation in item.graph_relation_ids:
                assert relation in text
    assert [e.target_id for e in index if not e.comparisons] == list(NONE_TARGETS)


def test_every_citable_id_is_shown(packet: AdjudicationCasePacket, text: str) -> None:
    ids: set[str] = set()
    for item in packet.comparisons:
        chain = item.comparison.comparison.chain
        ids.add(str(item.comparison.classification.classification_id))
        ids.add(str(chain.source.source_id))
        if chain.version is not None:
            ids.add(str(chain.version.version_id))
        ids |= {str(p.passage.passage_id) for p in item.cited_passages}
    ids |= {str(r.edge.edge_id) for r in packet.authorized_relations}
    for target in packet.target_ids:
        ids |= {str(i) for i in judge_basis_ids(packet, target)}
    for exclusion in (*packet.coverage.excluded_sources, *packet.coverage.excluded_versions):
        ids.add(str(exclusion.source_id))
        if exclusion.source_version_id is not None:
            ids.add(str(exclusion.source_version_id))
    ids |= {canonical_hash(p) for p in packet.target_profiles}
    ids |= set(packet.target_ids)
    assert ids
    assert sorted(i for i in ids if i not in text) == []


def test_size_of_the_batch_prosecution_request(packet: AdjudicationCasePacket, text: str) -> None:
    _, _, instruction, response_model = batch_method("PROSECUTION")
    targets = canonical_json(list(RUN11_TARGET_IDS))
    schema = json.dumps(response_model.model_json_schema(), separators=(",", ":"))
    total = (
        len(instruction + UNTRUSTED_CONTEXT_SUFFIX)
        + RULE_TEXT_ALLOWANCE
        + len(text)
        + len(schema)
        + len(targets)
    )
    assert round(REQUEST_TARGET * 0.95) <= total <= round(REQUEST_TARGET * 1.05)


def test_legacy_projections_keep_their_bytes(packet: AdjudicationCasePacket) -> None:
    def sha(value: str) -> str:
        return hashlib.sha256(value.encode()).hexdigest()

    targets = RUN11_TARGET_IDS
    # legacy-json-v1 dumps native sets in process iteration order, so its bytes are
    # compared with today's construction in the same process, not with a pinned hash.
    legacy = batch_context(packet, targets, projection_version="legacy-json-v1")
    assert [b.text for b in legacy] == [_todays_legacy_text(packet), canonical_json(list(targets))]
    assert sha(legacy[1].text) == SELECTED_TARGET_IDS_SHA
    typed = batch_context(packet, targets, projection_version="canonical-typed-v2")
    assert [sha(b.text) for b in typed] == [CANONICAL_V2_CASE_PACKET_SHA, SELECTED_TARGET_IDS_SHA]

    # Only the fields role_batch_request reads; run 11 used batch prompt version v2.
    configuration = RoleBatchConfigurationV1.model_construct(
        role="PROSECUTION",
        prompt_version="p7-batch-prosecution-v2",
        target_ids=targets,
        configuration=RUN11_CONFIGURATION,
    )
    assert canonical_hash(role_batch_request(configuration, packet, 1)) == (
        RUN11_PROSECUTION_REQUEST_HASH
    )

    for role in ("PROSECUTION", "DEFENSE", "REBUTTAL", "JUDGE"):
        block = _packet_block(packet, {}, role=role, target_ids=targets)
        assert block.label == "case_packet"
        assert block.text == _todays_legacy_text(packet)


def test_rendering_is_deterministic(packet: AdjudicationCasePacket) -> None:
    targets = RUN11_TARGET_IDS
    first = render_compact_display(packet, role="PROSECUTION", target_ids=targets)
    again = render_compact_display(packet, role="PROSECUTION", target_ids=targets)
    round_tripped = AdjudicationCasePacket.model_validate_json(packet.model_dump_json())
    from_json = render_compact_display(round_tripped, role="PROSECUTION", target_ids=targets)
    assert first.text == again.text == from_json.text
    assert first.display_digest == again.display_digest == from_json.display_digest
    assert first.display_digest == canonical_hash(first.text)
    assert first.index_digest == from_json.index_digest
