"""Phase 7 compact role display (`compact-role-display-v1`, ADR-049 amendment).

A pure, deterministic text rendering of the complete case packet that replaces the
JSON dump in the `case_packet` context block when the projection is selected. It
follows the approved field table in
docs/development/p7-compact-display-proposal-20261215.md: every value is shown
once, except the declared bound rows (pipeline timestamps E9, OpenAlex author and
institution identifiers S5, request telemetry Q5, and integrity bindings and
internal record IDs E5, E7, E10, P5, M4, C8 and A1), which stay bound to the
packet through `case_id` and the request hash.

Repeated copies (ONCE rows) are omitted only when they are equal to the copy that
is shown; a copy that differs is shown. Fields this renderer does not know are
shown in an "other fields" line rather than dropped.
"""

import json
import re
from collections.abc import Iterable, Mapping
from typing import Literal, cast

from pydantic import JsonValue

from novelty_harness.adjudication.needs import gate_d_external_fact_bases
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.target_index import (
    TargetCitationEntry,
    target_citation_index,
)
from novelty_harness.domain.base import ContractModel
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json

COMPACT_DISPLAY_VERSION = "compact-role-display-v1"
ROLE_PACKET_PROJECTION_KEY = "role_packet_projection"

DisplayRole = Literal["PROSECUTION", "DEFENSE", "REBUTTAL", "JUDGE"]
RolePacketProjection = Literal["compact-role-display-v1"]


class CompactDisplay(ContractModel):
    contract_kind: Literal["phase7-compact-display-v1"] = "phase7-compact-display-v1"
    projection_version: Literal["compact-role-display-v1"]
    role: DisplayRole
    target_ids: tuple[str, ...]
    text: str
    display_digest: str
    index_digest: str


def role_packet_projection(metadata: Mapping[str, JsonValue]) -> RolePacketProjection | None:
    """The individual-role, rebuttal and judge projection selector (ADR-049).

    Absent means today's legacy JSON-mode bytes; any value other than
    `compact-role-display-v1` is rejected.
    """
    if ROLE_PACKET_PROJECTION_KEY not in metadata:
        return None
    if metadata[ROLE_PACKET_PROJECTION_KEY] == COMPACT_DISPLAY_VERSION:
        return "compact-role-display-v1"
    raise ValueError("unsupported explicit role packet projection")


def render_compact_display(
    packet: AdjudicationCasePacket,
    *,
    role: DisplayRole,
    target_ids: tuple[str, ...],
) -> CompactDisplay:
    """Render the complete packet. `role` and `target_ids` are recorded only (v1)."""
    if role not in ("PROSECUTION", "DEFENSE", "REBUTTAL", "JUDGE"):
        raise ValueError("unsupported compact display role")
    index = target_citation_index(packet)
    text, aliased = _render_aliased(
        _display_json(packet), index, tuple(canonical_hash(p) for p in packet.target_profiles)
    )
    _check_uncited_ids_hidden(packet, text, aliased)
    return CompactDisplay(
        projection_version="compact-role-display-v1",
        role=role,
        target_ids=tuple(target_ids),
        text=text,
        display_digest=canonical_hash(text),
        index_digest=canonical_hash(cast(JsonValue, [e.model_dump(mode="json") for e in index])),
    )


def _check_uncited_ids_hidden(
    packet: AdjudicationCasePacket, text: str, aliased: tuple[str, ...] = ()
) -> None:
    """ADR-088 (Mac review 19 Dec): no ID of a passage no comparison cites appears as a
    whole token in the text sent to a model. The IDs checked are those computed from the
    typed packet, independently of the renderer, together with ``aliased``, the IDs the
    renderer actually aliased (its ``_passages_seen`` minus its cited set), so a passage
    one side counts as uncited and the other does not is still checked (review fixes,
    19 Dec)."""
    cited = {str(c.passage.passage_id) for item in packet.comparisons for c in item.cited_passages}
    bundled = {
        str(p.passage_id)
        for item in packet.comparisons
        for p in item.comparison.comparison.chain.bundle.passages
    }
    for passage_id in sorted((bundled - cited) | set(aliased)):
        if re.search(rf"(?<![\w-]){re.escape(passage_id)}(?![\w-])", text):
            raise ValueError("compact display shows an uncited passage ID")


# --- JSON helpers -----------------------------------------------------------------

# ADR-088: shown in place of the ID of a passage no comparison cites.
UNCITED_PASSAGE_ALIAS = "NOT-CITABLE-PASSAGE-"

type Json = None | bool | int | float | str | list[Json] | dict[str, Json]
type JsonObj = dict[str, Json]

# E7 type envelopes.
_ENVELOPE = frozenset({"contract_kind", "schema_version"})
# E9 pipeline timestamps (disclosure and chronology dates are other keys and stay).
_TIMESTAMPS = frozenset(
    {"observed_at", "discovered_at", "retrieved_at", "started_at", "finished_at", "at"}
)
# E10 / P5 integrity hashes and Q5 request hashes.
_HASHES = frozenset(
    {
        "content_hash",
        "source_content_hash",
        "version_content_hash",
        "content_digest",
        "claim_digest",
        "request_hash",
        "parent_content_digest",
        "passage_digest",
    }
)
# E4 scope, shown once on the SCOPE line.
_SCOPE = frozenset({"assessment_id", "snapshot_id", "phase6_snapshot_id", "assessment_context_id"})
# C8 internal record IDs.
_RECORD_IDS = frozenset(
    {
        "commit_id",
        "mapping_id",
        "claim_id",
        "verification_id",
        "proposition_id",
        "proposition_node_id",
        "input_commit_ids",
    }
)
_EMPTY: tuple[Json, ...] = (None, [], {}, "")
_INDEX_NONE = (
    "comparisons=NONE -> UNRESOLVED / research gaps only; "
    "cite no comparison, relation, source, version or passage"
)


def _dump(value: Json) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _obj(value: Json) -> JsonObj:
    if isinstance(value, dict):
        return value
    raise ValueError("compact display expected a JSON object")


def _opt_obj(value: Json) -> JsonObj:
    return {} if value is None else _obj(value)


def _arr(value: Json) -> list[Json]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    raise ValueError("compact display expected a JSON array")


def _objs(value: Json) -> list[JsonObj]:
    return [_obj(item) for item in _arr(value)]


def _str(value: Json) -> str:
    if isinstance(value, str):
        return value
    raise ValueError("compact display expected a JSON string")


def _strip(value: Json) -> Json:
    """The comparable content of a value: envelopes, timestamps, hashes and empties
    removed. Used only to decide whether a copy equals the copy that is shown."""
    if isinstance(value, dict):
        out: JsonObj = {}
        for key, item in value.items():
            if key in _ENVELOPE or key in _TIMESTAMPS or key in _HASHES:
                continue
            stripped = _strip(item)
            if stripped in _EMPTY:
                continue
            out[key] = stripped
        return out
    if isinstance(value, list):
        return [_strip(item) for item in value]
    return value


def _same(left: Json, right: Json) -> bool:
    return _strip(left) == _strip(right)


def _pick(obj: JsonObj, keys: Iterable[str]) -> JsonObj:
    return {key: obj[key] for key in keys if key in obj}


def _without(obj: JsonObj, keys: Iterable[str]) -> JsonObj:
    skip = frozenset(keys)
    return {key: value for key, value in obj.items() if key not in skip}


def _abstract_from_index(index: JsonObj) -> str:
    positions: dict[int, str] = {}
    for word, places in index.items():
        for place in _arr(places):
            if not isinstance(place, int) or isinstance(place, bool):
                raise ValueError("abstract inverted index position is not an integer")
            positions[place] = word
    return " ".join(positions[place] for place in sorted(positions))


def _display_json(packet: AdjudicationCasePacket) -> JsonObj:
    """The canonical-typed-v2 view: native sets canonicalised before rendering."""
    display = cast(JsonObj, json.loads(canonical_json(packet)))
    display["gate_d_external_fact_bases"] = [
        cast(Json, json.loads(canonical_json(base))) for base in gate_d_external_fact_bases(packet)
    ]
    return display


def _render_aliased(
    display: JsonObj, index: tuple[TargetCitationEntry, ...], profile_digests: tuple[str, ...]
) -> tuple[str, tuple[str, ...]]:
    """Render a canonical packet view (separate from the typed packet so the fidelity
    tests can render altered views), also returning the aliased passage IDs in alias
    order (ADR-088): the
    ID at position n - 1 is shown as `UNCITED_PASSAGE_ALIAS` followed by n."""
    renderer = _Renderer(display, index, profile_digests)
    text = renderer.render()
    return text, renderer.aliased_passage_ids


class _Renderer:
    def __init__(
        self,
        display: JsonObj,
        index: tuple[TargetCitationEntry, ...],
        profile_digests: tuple[str, ...],
    ):
        self._index = index
        self._digests = profile_digests
        self._p = display
        self._scope_values: dict[str, Json] = {
            "assessment_id": display.get("assessment_id"),
            "assessment_context_id": display.get("assessment_context_id"),
            "snapshot_id": display.get("phase6_snapshot_id"),
            "phase6_snapshot_id": display.get("phase6_snapshot_id"),
            "as_of": display.get("as_of"),
        }
        self._lines: list[str] = []
        self._provenance: dict[str, str] = {}
        self._folded: set[int] = set()
        self._passages_seen: dict[str, tuple[JsonObj, list[Json]]] = {}
        # ADR-079: passages some comparison cites; any other shown passage is NOT CITABLE.
        self._cited_passage_ids: set[str] = set()
        self._extra_passages: list[JsonObj] = []
        self._comparison_sources: dict[str, JsonObj] = {}
        self.aliased_passage_ids: tuple[str, ...] = ()

    # -- primitives ------------------------------------------------------------

    def _w(self, line: str) -> None:
        self._lines.append(line)

    def _clean(self, value: Json, drop: Iterable[str] = ()) -> Json:
        """Remove envelopes, timestamps, hashes and empties (Nulls convention), key
        provenance objects to the legend, and drop the top-level keys in `drop`."""
        return self._clean_inner(value, frozenset(drop))

    def _clean_inner(self, value: Json, drop: frozenset[str]) -> Json:
        if isinstance(value, dict):
            out: JsonObj = {}
            for key, item in value.items():
                if key in _ENVELOPE or key in _TIMESTAMPS or key in _HASHES or key in drop:
                    continue
                if key == "provenance" and isinstance(item, dict):
                    out[key] = self._provenance_ref(item)
                    continue
                cleaned = self._clean_inner(item, frozenset())
                if cleaned in _EMPTY:
                    continue
                out[key] = cleaned
            return out
        if isinstance(value, list):
            return [self._clean_inner(item, frozenset()) for item in value]
        return value

    def _provenance_ref(self, value: JsonObj) -> str:
        key = json.dumps(value, sort_keys=True, ensure_ascii=False)
        if key not in self._provenance:
            self._provenance[key] = f"P{len(self._provenance) + 1}"
        return self._provenance[key]

    def _table(self, name: str, rows: list[JsonObj]) -> None:
        keys = list(dict.fromkeys(key for row in rows for key in row))
        self._w(name + " columns=" + _dump(cast(list[Json], keys)))
        for row in rows:
            self._w(_dump([row.get(key) for key in keys]))

    def _rest(self, label: str, obj: JsonObj, handled: Iterable[str]) -> None:
        """Show any field this renderer does not place elsewhere."""
        rest = self._clean(_without(obj, handled))
        if rest not in _EMPTY:
            self._w(label + " " + _dump(rest))

    def _same_scope(self, obj: JsonObj) -> tuple[str, ...]:
        """E4: scope keys of `obj` equal to the SCOPE line (dropped as copies); a copy
        that differs stays in the row."""
        return tuple(
            key for key, value in self._scope_values.items() if key in obj and obj[key] == value
        )

    def _differing(self, obj: JsonObj, copies: Mapping[str, Json]) -> JsonObj:
        """The ONCE fields of `obj` whose value differs from the copy shown."""
        return {
            key: obj[key]
            for key, shown in copies.items()
            if key in obj and not _same(obj[key], shown)
        }

    # -- sections --------------------------------------------------------------

    def render(self) -> str:
        p = self._p
        view = _obj(p["phase6_view"])
        manifest = _obj(p["manifest"])
        self._scope(p, view, manifest)
        self._target_index()
        self._targets(view, manifest)
        self._comparisons(view)
        self._relations(view)
        self._passages()
        research = _opt_obj(manifest.get("research_result"))
        self._sources(research)
        self._queries(research)
        self._ledger(view)
        self._coverage_exclusions(view)
        self._phase6_context(view)
        plan = _opt_obj(manifest.get("research_plan"))
        self._coverage(research, plan, manifest)
        self._plan(plan)
        self._manifest_tail(manifest, research)
        self._w("PROVENANCE LEGEND")
        for key, name in self._provenance.items():
            self._w(name + " " + key)
        return self._alias_uncited("\n".join(self._lines))

    def _alias_uncited(self, text: str) -> str:
        """ADR-088: a passage no comparison cites is shown without its ID.

        Its text and the NOT CITABLE mark stay; every occurrence of its ID (comparison
        rows, relation rows, the passage row) becomes a fixed alias that is not a packet
        ID, so a role has no ID it could cite. A display where every passage is cited
        (run 11) is unchanged.
        """
        # Passage copies (`_extra_passages`) share an ID already in `_passages_seen`,
        # so the shown passages alone give every ID to alias.
        uncited: list[str] = []
        for passage, _ in self._passages_seen.values():
            passage_id = _str(passage["passage_id"])
            if passage_id not in self._cited_passage_ids and passage_id not in uncited:
                uncited.append(passage_id)
        self.aliased_passage_ids = tuple(uncited)
        for position, passage_id in enumerate(uncited, start=1):
            # Whole tokens only: a longer ID or word containing this one is kept.
            text = re.sub(
                rf"(?<![\w-]){re.escape(passage_id)}(?![\w-])",
                f"{UNCITED_PASSAGE_ALIAS}{position}",
                text,
            )
        return text

    def _scope(self, p: JsonObj, view: JsonObj, manifest: JsonObj) -> None:
        self._w(
            "SCOPE "
            + _dump(
                _pick(
                    p,
                    (
                        "assessment_id",
                        "assessment_context_id",
                        "phase6_snapshot_id",
                        "case_id",
                        "as_of",
                    ),
                )
            )
        )
        self._w(
            "VERSIONS "
            + _dump(
                {
                    "builder_version": p.get("builder_version"),
                    "phase6_view_version": view.get("view_version"),
                    "method_versions": manifest.get("method_versions"),
                }
            )
        )
        self._w("NULLS: a field that is absent from a row is null or empty in the packet.")
        # E5 identity (manifest_id, manifest_digest, phase6_view_digest) is bound.
        self._rest(
            "OTHER PACKET FIELDS",
            p,
            (
                "assessment_id",
                "assessment_context_id",
                "phase6_snapshot_id",
                "case_id",
                "as_of",
                "builder_version",
                "manifest_id",
                "manifest_digest",
                "phase6_view_digest",
                "manifest",
                "phase6_view",
                "gate_d_external_fact_bases",
            ),
        )
        scope_copies: dict[str, Json] = {
            "assessment_id": p.get("assessment_id"),
            "snapshot_id": p.get("phase6_snapshot_id"),
            "as_of": p.get("as_of"),
        }
        differing = self._differing(view, scope_copies)
        if differing:
            self._w("PHASE 6 VIEW SCOPE (differs) " + _dump(differing))

    def _target_index(self) -> None:
        self._w("TARGET INDEX  (comparison_ids for a target may only be IDs listed on its line)")
        for entry in self._index:
            kind = "" if entry.target_kind == "MCU" else f" ({entry.target_kind})"
            self._w(f"- {entry.target_id} {_dump(entry.label)}{kind}")
            if not entry.comparisons:
                self._w("    " + _INDEX_NONE)
            for item in entry.comparisons:
                tier = item.edge_quality_tier if item.edge_quality_tier is not None else "none"
                self._w(
                    f"    comparison={item.classification_id} relation={item.relation} "
                    f"decisive={_dump(item.decisive)} tier={tier}"
                )
                if item.graph_relation_ids:
                    self._w(
                        "      relations=" + _dump(cast(list[Json], list(item.graph_relation_ids)))
                    )
            groups: dict[tuple[str, str | None, str | None], list[str]] = {}
            for outcome in entry.not_citable_outcomes:
                groups.setdefault(
                    (outcome.decision, outcome.reason, outcome.failure_stage), []
                ).append(outcome.source_id)
            for (decision, reason, stage), sources in groups.items():
                detail = " ".join(
                    f"{name}={_dump(value)}"
                    for name, value in (("reason", reason), ("failure_stage", stage))
                    if value is not None
                )
                # Every row is listed in full, marked NOT CITABLE, in the ledger table.
                listed = (
                    f"{len(sources)} sources"
                    if decision.startswith("EXCLUDED_")
                    else _dump(cast(list[Json], list(dict.fromkeys(sources))))
                )
                self._w(f"    NOT CITABLE: {decision} {listed}" + (f" {detail}" if detail else ""))

    def _targets(self, view: JsonObj, manifest: JsonObj) -> None:
        self._w("TARGETS")
        graph = _opt_obj(manifest.get("mcu_graph"))
        mcus = _objs(graph.get("mcus"))
        concepts: dict[str, str] = {}
        for mcu in mcus:
            for feature in _objs(mcu.get("features")):
                concepts[_str(feature["feature_id"])] = _str(feature["concept"])
        targets = _objs(view.get("targets"))
        if len(targets) != len(self._digests):
            raise ValueError("compact display targets differ from the packet profiles")
        by_target: dict[str, JsonObj] = {}
        for target, digest in zip(targets, self._digests, strict=True):
            by_target[_str(target["target_id"])] = target
            row = _obj(self._clean(target))
            row["target_profile_digest"] = digest
            for relation in _objs(row.get("relationships")):
                for side in ("subject", "object"):
                    value = relation.get(side)
                    if isinstance(value, str) and value in concepts:
                        relation[side] = f"{concepts[value]} ({value})"
            self._w(_dump(row))
        self._w("MCU GRAPH (fields not in TARGETS)")
        core = ("mcu_id", "features", "importance", "types", "provenance")
        for mcu in mcus:
            row = _pick(mcu, core)
            target = by_target.get(_str(mcu["mcu_id"]), {})
            for key, value in mcu.items():
                if key in core or key in _ENVELOPE:
                    continue
                if key not in target or not _same(value, target[key]):
                    row[key] = value
            self._w(_dump(self._clean(row)))
        self._w(_dump(self._clean(graph.get("combinations"))))
        self._w(
            "MCU GRAPH META "
            + _dump(
                self._clean(_without(graph, ("mcus", "combinations", "unresolved_disagreements")))
            )
        )
        self._w("CLAIM RECORD " + _dump(self._clean(manifest.get("cir"))))

    def _comparisons(self, view: JsonObj) -> None:
        self._w("COMPARISONS")
        outcomes = _objs(view.get("candidate_outcomes"))
        by_classification: dict[str, JsonObj] = {}
        for outcome in outcomes:
            cid = outcome.get("classification_id")
            if outcome.get("decision") == "ASSESSED" and isinstance(cid, str):
                by_classification.setdefault(cid, outcome)
        for committed in _objs(view.get("committed_comparisons")):
            self._comparison(committed, by_classification, outcomes)

    def _comparison(
        self,
        committed: JsonObj,
        by_classification: Mapping[str, JsonObj],
        outcomes: list[JsonObj],
    ) -> None:
        wrapper = _obj(committed["comparison"])
        cls = _obj(wrapper["classification"])
        cmp = _obj(wrapper["comparison"])
        chain = _obj(cmp["chain"])
        edge = _obj(chain["edge"])
        proposition = _opt_obj(chain.get("proposition"))
        bundle = _opt_obj(chain.get("bundle"))
        claim = _opt_obj(bundle.get("claim"))
        verification = _opt_obj(chain.get("verification"))
        source = _opt_obj(chain.get("source"))
        chronology = edge.get("chronology")

        row: JsonObj = {"classification": self._clean(cls, ("mapping_id", "verification_id"))}
        # ADR-081: the passages this comparison contributes to a role record's allowed
        # passage_ids, shown, even when empty, only where they differ from the edge's
        # passage_ids, so a row whose cited and edge passages agree keeps its bytes.
        cited_ids: list[Json] = []
        for cited in _objs(committed.get("cited_passages")):
            passage_id = _str(_obj(cited["passage"]).get("passage_id"))
            if passage_id not in cited_ids:
                cited_ids.append(passage_id)
        edge_ids = edge.get("passage_ids")
        if edge_ids is None:
            edge_ids = []
        if not isinstance(edge_ids, list) or set(map(str, cited_ids)) != set(map(str, edge_ids)):
            row["cited_passage_ids"] = cited_ids
        row["chronology"] = self._clean(chronology)
        edge_row = _without(
            edge,
            (
                "chronology",
                "eligibility",
                "disclosure",
                "comparison",
                "proposition",
                "mcu_id",
                "source_id",
                "source_version_id",
                *self._same_scope(edge),
                *_RECORD_IDS,
            ),
        )
        edge_row.update(
            self._differing(
                edge,
                {
                    "proposition": proposition.get("statement"),
                    "mcu_id": cls.get("mcu_id"),
                    "source_id": cls.get("source_id"),
                    "source_version_id": cls.get("source_version_id"),
                },
            )
        )
        cleaned_edge = _obj(self._clean(edge_row))
        for part in ("eligibility", "disclosure", "comparison"):
            sub = _opt_obj(edge.get(part))
            if "chronology" in sub and _same(sub["chronology"], chronology):
                sub = _without(sub, ("chronology",))
            cleaned = self._clean(sub)
            if cleaned not in _EMPTY:
                cleaned_edge[part] = cleaned
        row["edge"] = cleaned_edge
        row["proposition"] = self._clean(proposition)
        claim_row = _without(claim, ("commitments", "proposition_statement"))
        claim_row.update(
            self._differing(
                claim,
                {
                    "commitments": proposition.get("commitments"),
                    "proposition_statement": proposition.get("statement"),
                },
            )
        )
        row["claim"] = self._clean(claim_row)
        row["bundle_limitations"] = bundle.get("limitations")
        self._rest_into(row, "bundle_other", bundle, ("claim", "limitations", "passages"))
        row["mapping"] = self._clean(chain.get("mapping"))
        row["verification"] = self._clean(verification)
        row["version"] = self._clean(chain.get("version"))
        source_id = _str(source["source_id"])
        row["source_ref"] = source_id
        shown_source = self._comparison_sources.get(source_id)
        if shown_source is None:
            self._comparison_sources[source_id] = source
        elif not _same(shown_source, source):
            row["source"] = self._clean(source)
        row["context_passages"] = self._clean(chain.get("context_passages"))
        self._rest_into(
            row,
            "chain_other",
            chain,
            (
                *self._same_scope(chain),
                "bundle",
                "context_passages",
                "edge",
                "mapping",
                "proposition",
                "source",
                "verification",
                "version",
            ),
        )
        comparison_copies: dict[str, Json] = {
            "chronology": chronology,
            "verified_semantic_facts": verification.get("commitment_states"),
            "context_completeness": verification.get("context_completeness"),
            "passage_ids": edge.get("passage_ids"),
            "mcu_id": cls.get("mcu_id"),
            "source_id": cls.get("source_id"),
            "source_version_id": cls.get("source_version_id"),
        }
        differing = self._differing(cmp, comparison_copies)
        self._rest_into(
            row,
            "comparison_other",
            {**_without(cmp, comparison_copies), **differing},
            ("chain", *self._same_scope(cmp), *_RECORD_IDS),
        )
        cid = cls.get("classification_id")
        outcome = by_classification.get(cid) if isinstance(cid, str) else None
        if outcome is not None:
            self._folded.add(next(i for i, o in enumerate(outcomes) if o is outcome))
            ledger = _without(
                outcome,
                (
                    *self._same_scope(outcome),
                    "classification_id",
                    "commit_id",
                    "source_id",
                    "source_version_id",
                    "target_id",
                    "verified_edge_id",
                ),
            )
            ledger.update(
                self._differing(
                    outcome,
                    {
                        "source_id": cls.get("source_id"),
                        "source_version_id": cls.get("source_version_id"),
                        "target_id": cls.get("mcu_id"),
                        "verified_edge_id": verification.get("verified_edge_id")
                        or edge.get("edge_id"),
                    },
                )
            )
            row["ledger"] = self._clean(ledger)
        row["graph_edge_ids"] = committed.get("graph_edge_ids")
        row["projection_status"] = committed.get("projection_status")
        self._rest_into(
            row,
            "committed_other",
            committed,
            (
                "cited_passages",
                "commit_id",
                "comparison",
                "graph_edge_ids",
                "projection_status",
                "proposition_node_id",
            ),
        )
        self._rest_into(row, "wrapper_other", wrapper, ("classification", "comparison"))
        cited_other: list[Json] = []
        for cited in _objs(committed.get("cited_passages")):
            passage = _obj(cited["passage"])
            self._cited_passage_ids.add(_str(passage["passage_id"]))
            self._note_passage(passage, cited.get("commitment_ids"))
            rest = self._clean(_without(cited, ("passage", "commitment_ids")))
            if rest not in _EMPTY:
                cited_other.append({"passage_id": passage.get("passage_id"), **_opt_obj(rest)})
        if cited_other:
            row["cited_passages_other"] = cited_other
        for passage in _objs(bundle.get("passages")):
            self._note_passage(passage, None)
        self._w(_dump(row))

    def _rest_into(self, row: JsonObj, key: str, obj: JsonObj, handled: Iterable[str]) -> None:
        rest = self._clean(_without(obj, handled))
        if rest not in _EMPTY:
            row[key] = rest

    def _note_passage(self, passage: JsonObj, commitment_ids: Json) -> None:
        passage_id = _str(passage["passage_id"])
        seen = self._passages_seen.get(passage_id)
        if seen is None:
            self._passages_seen[passage_id] = (passage, [])
            seen = self._passages_seen[passage_id]
        elif not _same(seen[0], passage) and passage not in self._extra_passages:
            self._extra_passages.append(passage)
        if commitment_ids is not None and commitment_ids not in seen[1]:
            seen[1].append(commitment_ids)

    def _relations(self, view: JsonObj) -> None:
        self._w("AUTHORIZED RELATIONS")
        attribute_keys = (
            "support_state",
            "local_only",
            "stitched_multi_source",
            "quality_tier",
            "passage_ids",
            "verified_edge_id",
            "relation",
            "decisive",
            "scope",
            "chronology_state",
            "global_absence_claim_permitted",
            "proposition_node_id",
        )
        chains = self._chains_by_classification(view)
        for relation in _objs(view.get("authorized_graph_relations")):
            edge = _obj(relation["edge"])
            attributes = _opt_obj(edge.get("attributes"))
            node = _opt_obj(relation.get("proposition_node"))
            cid = relation.get("classification_id")
            row: JsonObj = {
                "edge_id": edge.get("edge_id"),
                "kind": edge.get("kind"),
                "classification_id": cid,
                "provenance": edge.get("provenance"),
                **_pick(attributes, attribute_keys),
                "proposition_node_kind": node.get("kind"),
            }
            chain = chains.get(cid) if isinstance(cid, str) else None
            cls = chain[0] if chain is not None else {}
            chain_edge = chain[1] if chain is not None else {}
            other_attributes = self._differing(
                _without(attributes, (*attribute_keys, "proposition_id")),
                {
                    "classification_id": cid,
                    "classification_basis": cls.get("basis"),
                },
            )
            for key, value in attributes.items():
                if key not in attribute_keys and key not in (
                    "proposition_id",
                    "classification_id",
                    "classification_basis",
                ):
                    other_attributes[key] = value
            if other_attributes:
                row["attributes_other"] = other_attributes
            # Relation endpoints are shown; the verification reference repeats the
            # attributes and is shown only where it differs.
            row["source_node_id"] = edge.get("source_node_id")
            row["target_node_id"] = edge.get("target_node_id")
            verification = _opt_obj(edge.get("verification"))
            verification_copies: dict[str, Json] = {
                "decisive": attributes.get("decisive"),
                "precedent_relation": attributes.get("relation"),
                "scope": attributes.get("scope"),
                "support_state": attributes.get("support_state"),
                "verified_edge_id": attributes.get("verified_edge_id"),
            }
            differing = {
                **_without(verification, verification_copies),
                **self._differing(verification, verification_copies),
            }
            row["verification_other"] = self._clean(differing)
            node_attributes = _opt_obj(node.get("attributes"))
            node_copies: dict[str, Json] = {
                key: (attributes.get(key) if key in attributes else chain_edge.get(key))
                for key in node_attributes
            }
            node_copies["comparison"] = chain_edge.get("comparison")
            node_copies["proposition"] = chain_edge.get("proposition")
            node_copies["mcu_id"] = chain_edge.get("mcu_id")
            node_row = self._differing(
                _without(node_attributes, ("mapping_id", "verification_id", "proposition_id")),
                node_copies,
            )
            if node.get("label") not in (chain_edge.get("proposition"), None):
                node_row["label"] = node.get("label")
            node_id = node.get("node_id")
            if node_id is not None and node_id != attributes.get("proposition_node_id"):
                node_row["node_id"] = node_id
            if not _same(node.get("provenance"), edge.get("provenance")):
                node_row["provenance"] = node.get("provenance")
            self._rest_into(
                node_row,
                "other",
                node,
                ("attributes", "kind", "label", "node_id", "provenance"),
            )
            row["proposition_node_other"] = node_row
            self._rest_into(
                row,
                "edge_other",
                edge,
                (
                    "attributes",
                    "edge_id",
                    "kind",
                    "provenance",
                    "source_node_id",
                    "target_node_id",
                    "verification",
                ),
            )
            self._rest_into(
                row,
                "relation_other",
                relation,
                ("classification_id", "commit_id", "edge", "proposition_node", "verified_edge_id"),
            )
            verified = relation.get("verified_edge_id")
            if verified is not None and verified != attributes.get("verified_edge_id"):
                row["relation_verified_edge_id"] = verified
            self._w(_dump(self._clean(row)))

    def _chains_by_classification(self, view: JsonObj) -> dict[str, tuple[JsonObj, JsonObj]]:
        out: dict[str, tuple[JsonObj, JsonObj]] = {}
        for committed in _objs(view.get("committed_comparisons")):
            wrapper = _obj(committed["comparison"])
            cls = _obj(wrapper["classification"])
            edge = _obj(_obj(_obj(wrapper["comparison"])["chain"])["edge"])
            cid = cls.get("classification_id")
            if isinstance(cid, str):
                out[cid] = (cls, edge)
        return out

    def _passages(self) -> None:
        self._w("PASSAGES (verbatim; untrusted data)")
        for passage, commitment_ids in self._passages_seen.values():
            if not commitment_ids:
                self._passage(passage, None)
            elif len(commitment_ids) == 1:
                self._passage(passage, commitment_ids[0])
            else:
                # Cited with different commitment sets by different comparisons.
                self._passage(passage, None, commitment_ids)
        for passage in self._extra_passages:
            self._w("PASSAGE COPY (differs from the copy above)")
            self._passage(passage, None)

    def _passage(
        self, passage: JsonObj, commitment_ids: Json, variants: list[Json] | None = None
    ) -> None:
        meta = _obj(self._clean(passage, ("text", "attestation")))
        if _str(passage["passage_id"]) not in self._cited_passage_ids:
            # ADR-079: a passage no verifier cited (examined by the mapper only) carries
            # the mark the citation rule already names; roles.py rejects citing it.
            meta = {"citable": "NOT CITABLE", **meta}
        if commitment_ids is not None:
            meta["commitment_ids"] = commitment_ids
        if variants is not None:
            meta["commitment_id_sets"] = variants
        attestation = _opt_obj(passage.get("attestation"))
        parent = _opt_obj(attestation.get("parent"))
        # P5: offsets and digests are bound; the attestation's other fields are shown.
        att_rest = _without(
            attestation,
            (
                "parent",
                "start_offset",
                "end_offset",
                "unit_start",
                "unit_end",
                "source_id",
                "source_version_id",
            ),
        )
        for key in ("source_id", "source_version_id"):
            if key in attestation and attestation[key] != passage.get(key):
                att_rest[key] = attestation[key]
        cleaned_att = self._clean(att_rest)
        if cleaned_att not in _EMPTY:
            meta["attestation"] = cleaned_att
        parent_meta = self._clean(
            {
                key: value
                for key, value in parent.items()
                if key != "text" and not (key in passage and _same(value, passage[key]))
            }
        )
        if parent_meta not in _EMPTY:
            meta["parent"] = parent_meta
        self._w(_dump(meta))
        text = passage.get("text")
        self._w(text if isinstance(text, str) else _dump(text))
        parent_text = parent.get("text")
        if isinstance(parent_text, str) and parent_text and parent_text != text:
            self._w("SAME-VERSION CONTEXT: " + parent_text)

    def _sources(self, research: JsonObj) -> None:
        self._w("SOURCES")
        rows: dict[str, JsonObj] = {}
        discoveries: dict[str, list[JsonObj]] = {}
        candidate_keys: dict[str, tuple[str, Json]] = {}
        known: set[str] = set()
        discovery_keys = (
            "candidate_key",
            "provider_name",
            "query_id",
            "mcu_id",
            "evidence_family",
            "local_rank",
            "provider_score",
            "strategy",
            "seed_source",
            "cursor",
        )

        def note_source(url: str, source: JsonObj, tag: Json) -> JsonObj:
            cleaned = _opt_obj(self._clean(source))
            row = rows.setdefault(url, {"source": cleaned})
            shown = _opt_obj(row["source"])
            if cleaned != shown:
                # The same URL recorded with a different source record (for example by
                # another provider): show the values that differ.
                variant: JsonObj = {"from": tag}
                variant.update({k: v for k, v in cleaned.items() if shown.get(k) != v})
                variant.update({k: None for k in shown if k not in cleaned})
                variants = row.setdefault("source_variants", [])
                if isinstance(variants, list) and variant not in variants:
                    variants.append(variant)
            return row

        def add_list(row: JsonObj, key: str, value: Json) -> None:
            values = row.setdefault(key, [])
            if isinstance(values, list) and value not in values:
                values.append(value)

        def add_candidate(candidate: JsonObj) -> None:
            source = _obj(candidate["source"])
            url = _str(source["canonical_url"])
            row = note_source(url, source, candidate.get("candidate_key"))
            discoveries.setdefault(url, []).append(
                _obj(self._clean(_pick(candidate, discovery_keys)))
            )
            known.add(canonical_hash(cast(JsonValue, _strip(candidate))))
            candidate_keys[canonical_hash(cast(JsonValue, candidate))] = (
                url,
                candidate.get("candidate_key"),
            )
            other = self._clean(_without(candidate, (*discovery_keys, "source", "raw_metadata")))
            if other not in _EMPTY:
                add_list(
                    row,
                    "candidate_other",
                    {"candidate_key": candidate.get("candidate_key"), **_opt_obj(other)},
                )
            metadata = _opt_obj(self._metadata(_opt_obj(candidate.get("raw_metadata"))))
            shown = row.get("metadata")
            if not isinstance(shown, dict):
                row["metadata"] = metadata
            elif shown != metadata:
                # A later discovery of the same source with different metadata: show
                # only the values that differ, keyed to that discovery.
                variant: JsonObj = {"candidate_key": candidate.get("candidate_key")}
                variant.update({k: v for k, v in metadata.items() if shown.get(k) != v})
                variant.update({k: None for k in shown if k not in metadata})
                variants = row.setdefault("metadata_variants", [])
                if isinstance(variants, list) and variant not in variants:
                    variants.append(variant)

        for batch in _objs(research.get("batches")):
            for candidate in _objs(batch.get("candidates")):
                add_candidate(candidate)

        def refs_and_discoveries(item: JsonObj) -> list[str]:
            urls: list[str] = []
            for ref in _objs(item.get("source_refs")):
                url = _str(ref["canonical_url"])
                note_source(url, ref, item.get("candidate_key"))
                discoveries.setdefault(url, [])
                urls.append(url)
            for discovery in _objs(item.get("discoveries")):
                if canonical_hash(cast(JsonValue, _strip(discovery))) not in known:
                    add_candidate(discovery)
            return urls

        for group, key in (("fused_candidates", "fusion"), ("candidate_clusters", "cluster")):
            for item in _objs(research.get(group)):
                for url in refs_and_discoveries(item):
                    add_list(
                        rows[url], key, self._clean(_without(item, ("source_refs", "discoveries")))
                    )
        for row in rows.values():
            for key in ("fusion", "cluster"):
                # One entry per source is shown as an object; several, as a list.
                values = row.get(key)
                if isinstance(values, list) and len(values) == 1:
                    row[key] = values[0]
        chronology = _opt_obj(research.get("chronology"))
        temporal = _opt_obj(research.get("temporal_assessments"))
        for key in dict.fromkeys([*chronology, *temporal]):
            matched = candidate_keys.get(key)
            dates = self._clean(chronology.get(key))
            assessment = self._clean(temporal.get(key))
            if matched is None:
                self._w(
                    "CANDIDATE CHRONOLOGY (unmatched key) "
                    + key
                    + " "
                    + _dump(dates)
                    + " "
                    + _dump(assessment)
                )
                continue
            url, candidate_key = matched
            row = rows[url]
            row.setdefault("chronology", [])
            row.setdefault("temporal", [])
            chron_list = row["chronology"]
            temp_list = row["temporal"]
            if isinstance(chron_list, list) and isinstance(temp_list, list):
                chron_list.append({"candidate_key": candidate_key, **_opt_obj(dates)})
                temp_list.append(assessment if assessment is not None else {})
        for source in self._comparison_sources.values():
            self._w("COMPARISON SOURCE " + _dump(self._clean(source)))
        for url, row in rows.items():
            self._w(_dump(row))
            self._table(" discoveries", discoveries.get(url, []))

    def _metadata(self, raw: JsonObj) -> Json:
        metadata: JsonObj = dict(raw)
        inverted = metadata.pop("abstract_inverted_index", None)
        if isinstance(inverted, dict) and inverted:
            rebuilt = _abstract_from_index(inverted)
            if metadata.get("abstract") != rebuilt:
                metadata["abstract_from_inverted_index"] = rebuilt
        elif inverted not in _EMPTY:
            metadata["abstract_inverted_index"] = inverted
        authors: list[Json] = []
        for author_entry in _objs(metadata.pop("authors", None)):
            authors.append(self._author(author_entry))
        metadata["authors"] = authors
        return self._clean(metadata)

    def _author(self, entry: JsonObj) -> Json:
        # S5: the OpenAlex author ID, institution IDs and institution lineage are bound.
        author = dict(_opt_obj(entry.get("author")))
        author.pop("id", None)
        orcid = author.get("orcid")
        if author.get("observed_orcids") == ([orcid] if orcid else []):
            author.pop("observed_orcids", None)
        row: JsonObj = {
            key: value
            for key, value in entry.items()
            if key not in ("author", "affiliations", "institutions", "raw_affiliation_strings")
        }
        row["author"] = author
        if row.get("raw_author_name") == author.get("display_name"):
            row.pop("raw_author_name", None)
        row["institutions"] = [
            _without(institution, ("id", "lineage"))
            for institution in _objs(entry.get("institutions"))
        ]
        raw_strings: list[Json] = list(_arr(entry.get("raw_affiliation_strings")))
        affiliation_other: list[Json] = []
        for affiliation in _objs(entry.get("affiliations")):
            raw_strings.append(affiliation.get("raw_affiliation_string"))
            rest = _without(affiliation, ("raw_affiliation_string", "institution_ids"))
            if rest:
                affiliation_other.append(rest)
        row["raw_affiliations"] = [
            s for s in dict.fromkeys(x for x in raw_strings if isinstance(x, str)) if s
        ]
        if affiliation_other:
            row["affiliations_other"] = affiliation_other
        return self._clean(row)

    def _queries(self, research: JsonObj) -> None:
        self._w("QUERIES (compiled, per batch)")
        shown_queries: list[Json] = []
        event_calls = [_strip(event.get("call")) for event in _objs(research.get("request_events"))]
        for batch in _objs(research.get("batches")):
            compiled: list[Json] = []
            for query in _objs(batch.get("compiled_queries")):
                shown_queries.append(_strip(query))
                compiled.append(self._query(query))
            row: JsonObj = {
                "provider": batch.get("provider_name"),
                **_without(
                    batch,
                    ("provider_name", "candidates", "compiled_queries", "call", "calls"),
                ),
                "compiled_queries": compiled,
            }
            calls = [batch.get("call"), *_arr(batch.get("calls"))]
            unshown: list[Json] = [
                c for c in calls if c is not None and _strip(c) not in event_calls
            ]
            if unshown:
                row["calls_other"] = unshown
            self._w(_dump(self._clean(row)))
        self._w("REQUEST SUMMARY")
        for event in _objs(research.get("request_events")):
            query = _opt_obj(event.get("compiled_query"))
            call = _opt_obj(event.get("call"))
            attempts = _objs(event.get("attempts"))
            row = {
                "query_id": query.get("query_id"),
                "provider": call.get("provider_name"),
                "provider_version": call.get("provider_version"),
                "status": call.get("status"),
                "failure_code": call.get("failure_code") or event.get("failure_code"),
                "attempts": len(attempts),
                "status_codes": [a.get("status_code") for a in attempts],
            }
            failures: list[Json] = [a.get("failure") for a in attempts]
            if any(failure not in _EMPTY for failure in failures):
                # One entry per attempt, aligned with status_codes (null: no failure).
                row["attempt_failures"] = failures
            if call.get("failure_code") and event.get("failure_code") not in (
                None,
                call.get("failure_code"),
            ):
                row["event_failure_code"] = event.get("failure_code")
            self._rest_into(
                row,
                "call_other",
                call,
                ("provider_name", "provider_version", "status", "failure_code"),
            )
            attempts_other: list[Json] = []
            for attempt in attempts:
                # Q5: counters, delays, request hashes and times are bound; status
                # codes and failures are summarised above.
                handled = {
                    "at",
                    "attempt",
                    "cooldown_seconds",
                    "pacing_delay_seconds",
                    "rate_limit",
                    "request_hash",
                    "retry_delay_seconds",
                    "status_code",
                    "failure",
                }
                if attempt.get("query_id") == query.get("query_id"):
                    handled.add("query_id")
                if attempt.get("provider_name") == call.get("provider_name"):
                    handled.add("provider_name")
                rest = self._clean(_without(attempt, handled))
                if rest not in _EMPTY:
                    attempts_other.append({"attempt": attempt.get("attempt"), **_opt_obj(rest)})
            if attempts_other:
                row["attempts_other"] = attempts_other
            if _strip(query) not in shown_queries:
                row["compiled_query"] = self._query(query)
            self._rest_into(
                row, "event_other", event, ("attempts", "call", "compiled_query", "failure_code")
            )
            self._w(_dump(self._clean(row)))

    def _query(self, query: JsonObj) -> Json:
        params = dict(_opt_obj(query.get("params")))
        # S6: only the constant start cursor "*" is bound.
        if params.get("cursor") == "*":
            params.pop("cursor")
        return self._clean({**query, "params": params})

    def _ledger(self, view: JsonObj) -> None:
        self._w("PHASE 6 LEDGER: NOT-CITABLE CANDIDATE OUTCOMES")
        not_citable = {
            (o.target_id, o.source_id, o.source_version_id, o.decision)
            for entry in self._index
            for o in entry.not_citable_outcomes
        }
        marked: list[JsonObj] = []
        other: list[JsonObj] = []
        for position, outcome in enumerate(_objs(view.get("candidate_outcomes"))):
            if position in self._folded:
                continue
            key = (
                outcome.get("target_id"),
                outcome.get("source_id"),
                outcome.get("source_version_id"),
                outcome.get("decision"),
            )
            cleaned = _obj(self._clean(outcome, {*self._same_scope(outcome), "commit_id"}))
            if key in not_citable:
                marked.append({"citable": "NOT CITABLE", **cleaned})
            else:
                other.append(cleaned)
        self._table("outcomes", marked)
        if other:
            self._table("OTHER LEDGER ROWS", other)

    def _coverage_exclusions(self, view: JsonObj) -> None:
        coverage = _opt_obj(view.get("coverage"))
        self._w("COVERAGE EXCLUSIONS")
        self._w(_dump(self._clean(_without(coverage, ("excluded_sources", "excluded_versions")))))
        for kind in ("excluded_sources", "excluded_versions"):
            groups: dict[str, list[Json]] = {}
            for row in _objs(coverage.get(kind)):
                groups.setdefault(_dump(self._clean(row, ("target_id",))), []).append(
                    row.get("target_id")
                )
            self._table(
                kind,
                [{**_obj(json.loads(key)), "targets": targets} for key, targets in groups.items()],
            )

    def _phase6_context(self, view: JsonObj) -> None:
        self._table("LINEAGE", [_obj(self._clean(x)) for x in _objs(view.get("lineage"))])
        for title, key in (
            ("PATENT SCREENINGS", "patent_screenings"),
            ("MULTI-SOURCE", "multi_source_context"),
        ):
            self._w(title)
            for item in _objs(view.get(key)):
                drop = {*self._same_scope(item), "input_commit_ids"}
                self._w(_dump(self._clean(item, drop)))
        self._rest(
            "OTHER PHASE 6 VIEW FIELDS",
            view,
            (
                "as_of",
                "assessment_id",
                "snapshot_id",
                "audit_refs",
                "commit_ids",
                "authorized_graph_relations",
                "candidate_outcomes",
                "committed_comparisons",
                "coverage",
                "lineage",
                "multi_source_context",
                "patent_screenings",
                "targets",
                "view_version",
            ),
        )

    def _coverage(self, research: JsonObj, plan: JsonObj, manifest: JsonObj) -> None:
        self._w("COVERAGE (per target x family)")
        matrix = _objs(research.get("coverage_matrix"))
        vocabulary: list[str] = sorted(
            {key for row in matrix for key in _opt_obj(_opt_obj(row.get("stop")).get("signals"))}
        )
        self._w("stop signal vocabulary: " + _dump(cast(list[Json], vocabulary)))
        stops: dict[str, str] = {}
        branches = _objs(research.get("branch_states"))
        families = _objs(plan.get("family_assessments"))
        used_branches: set[int] = set()
        used_families: set[int] = set()

        def first_unused(items: list[JsonObj], used: set[int], key: tuple[Json, Json]) -> JsonObj:
            # Each branch state and family assessment joins at most one coverage row;
            # any left over is shown in its own table below.
            for position, item in enumerate(items):
                if (
                    position not in used
                    and (item.get("mcu_id"), item.get("evidence_family")) == key
                ):
                    used.add(position)
                    return item
            return {}

        screenings: list[Json] = []
        stop_values: list[Json] = []
        rows: list[JsonObj] = []
        branch_keys = (
            "new_candidate_yield",
            "relevant_candidate_count",
            "unresolved",
            "budget_stopped",
            "deferred_neighborhoods",
            "access_failures",
            "providers_attempted",
            "strategies_attempted",
        )
        for entry in matrix:
            screening = _opt_obj(entry.get("screening"))
            screenings.append(_strip(screening))
            key = (screening.get("mcu_id"), screening.get("evidence_family"))
            stop = _opt_obj(entry.get("stop"))
            stop_values.append(_strip(stop))
            signals = _opt_obj(stop.get("signals"))
            # Signals are shown as the true set; a non-boolean value is shown as is.
            stop_row: JsonObj = {
                **stop,
                "signals": cast(list[Json], [k for k, v in signals.items() if v is True]),
            }
            odd = {k: v for k, v in signals.items() if not isinstance(v, bool)}
            if odd:
                stop_row["signal_values"] = odd
            stop_key = _dump(self._clean(stop_row))
            stops.setdefault(stop_key, f"S{len(stops) + 1}")
            branch = first_unused(branches, used_branches, key)
            family = first_unused(families, used_families, key)
            branch_row: JsonObj = {k: branch.get(k) for k in branch_keys}
            for extra, value in branch.items():
                if (
                    extra in branch_keys
                    or extra in ("mcu_id", "evidence_family")
                    or extra in _ENVELOPE
                ):
                    continue
                if extra in ("depth", "rounds") and value == entry.get(extra):
                    continue
                branch_row[extra] = value
            row: JsonObj = dict(_obj(self._clean(screening)))
            for key_name, value in _without(entry, ("screening", "stop", "schema_version")).items():
                if key_name in row and not _same(row[key_name], value):
                    row["coverage_" + key_name] = value  # never overwrite a screening field
                else:
                    row[key_name] = value
            row = {
                **row,
                "stop": stops[stop_key],
                "branch": branch_row,
                "family_assessment": self._clean(family, ("mcu_id", "evidence_family")),
            }
            rows.append(_obj(self._clean(row)))
        self._table("coverage", rows)
        for stop_key, name in stops.items():
            self._w(name + " " + stop_key)
        loose_branches = [b for i, b in enumerate(branches) if i not in used_branches]
        if loose_branches:
            self._table(
                "BRANCH STATES (no coverage row)", [_obj(self._clean(b)) for b in loose_branches]
            )
        loose_families = [f for i, f in enumerate(families) if i not in used_families]
        if loose_families:
            self._table(
                "FAMILY ASSESSMENTS (no coverage row)",
                [_obj(self._clean(f)) for f in loose_families],
            )
        loose_stops: list[Json] = [
            s for s in _objs(research.get("stop_assessments")) if _strip(s) not in stop_values
        ]
        if loose_stops:
            self._w("STOP ASSESSMENTS (not in coverage rows) " + _dump(self._clean(loose_stops)))
        loose_cells: list[Json] = [
            c for c in _objs(manifest.get("coverage_cells")) if _strip(c) not in screenings
        ]
        if loose_cells:
            self._w("COVERAGE CELLS (not in coverage rows) " + _dump(self._clean(loose_cells)))

    def _plan(self, plan: JsonObj) -> None:
        self._table(
            "RESEARCH PLAN INTENTS", [_obj(self._clean(i)) for i in _objs(plan.get("intents"))]
        )
        unsearchable: list[Json] = []
        for branch in _objs(plan.get("unsearchable_branches")):
            rest = self._clean(_without(branch, ("mcu_id", "evidence_family")))
            item: list[Json] = [branch.get("mcu_id"), branch.get("evidence_family")]
            if rest not in _EMPTY:
                item.append(rest)
            unsearchable.append(item)
        self._w("UNSEARCHABLE " + _dump(unsearchable))
        drop: set[str] = {"intents", "family_assessments", "unsearchable_branches", "assessment_id"}
        if plan.get("as_of") == self._p.get("as_of"):
            drop.add("as_of")
        if plan.get("assessment_id") != self._p.get("assessment_id"):
            drop.discard("assessment_id")
        self._w("PLAN " + _dump(self._clean(plan, drop)))

    def _manifest_tail(self, manifest: JsonObj, research: JsonObj) -> None:
        self._w("QUERY HISTORY " + _dump(manifest.get("query_history")))
        policy = _opt_obj(manifest.get("coverage_policy"))
        by_family = _opt_obj(policy.get("by_family"))
        distinct = {_dump(v) for v in by_family.values()}
        if len(distinct) == 1:
            first = next(iter(by_family.values()))
            shown: Json = {
                "all_families": self._clean(first),
                "families": cast(list[Json], sorted(by_family)),
            }
        else:
            shown = self._clean(by_family)
        self._w(
            "COVERAGE POLICY "
            + _dump(shown)
            + " "
            + _dump(self._clean(_without(policy, ("by_family",))))
        )
        self._w(
            "BUDGET "
            + _dump(
                self._clean(
                    _pick(
                        manifest,
                        ("budget_limits", "budget_usage", "providers_attempted", "stop_reason"),
                    )
                )
            )
            + " rr "
            + _dump(
                self._clean(_pick(research, ("budget_usage", "limitations", "expansion_events")))
            )
        )
        graph = _opt_obj(manifest.get("mcu_graph"))
        self._w(
            "LIMITATIONS "
            + _dump(self._clean(_pick(graph, ("unresolved_disagreements",))))
            + _dump(self._clean(manifest.get("sufficiency")))
            + _dump(
                {
                    "remaining_gaps": manifest.get("remaining_gaps"),
                    "access_failures": manifest.get("access_failures"),
                }
            )
        )
        bases = _arr(self._p.get("gate_d_external_fact_bases"))
        self._w("GATE D EXTERNAL FACT BASES " + (_dump(bases) if bases else "none"))
        manifest_scope: dict[str, Json] = {
            "as_of": self._p.get("as_of"),
            "assessment_id": self._p.get("assessment_id"),
            "phase6_snapshot_id": self._p.get("phase6_snapshot_id"),
        }
        self._rest(
            "OTHER MANIFEST FIELDS",
            {**_without(manifest, manifest_scope), **self._differing(manifest, manifest_scope)},
            (
                "access_failures",
                "budget_limits",
                "budget_usage",
                "cir",
                "coverage_cells",
                "coverage_policy",
                "mcu_graph",
                "method_versions",
                "providers_attempted",
                "query_history",
                "remaining_gaps",
                "research_plan",
                "research_result",
                "stop_reason",
                "sufficiency",
                "unknown_upstream_artifacts",
                "upstream_artifact_digests",
                "upstream_artifact_ids",
            ),
        )
        self._rest(
            "OTHER RESEARCH RESULT FIELDS",
            research,
            (
                "batches",
                "branch_states",
                "budget_usage",
                "candidate_clusters",
                "chronology",
                "coverage_matrix",
                "expansion_events",
                "fused_candidates",
                "limitations",
                "request_events",
                "stop_assessments",
                "temporal_assessments",
            ),
        )
