"""Compact role display contract and its individual-role selector (ADR-049 amendment)."""

import asyncio
import copy
from collections.abc import Callable
from typing import Any

import pytest

from novelty_harness.adjudication.compact_display import (
    COMPACT_DISPLAY_VERSION,
    UNCITED_PASSAGE_ALIAS,
    CompactDisplay,
    _display_json,
    _render_aliased,
    render_compact_display,
    role_packet_projection,
)
from novelty_harness.adjudication.needs import gate_d_external_fact_bases
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.target_index import target_citation_index
from novelty_harness.application.phase7_model_adapter import (
    DefenseModelAdapter,
    Phase7ModelOutputError,
    ProsecutionModelAdapter,
    _packet_block,
)
from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json
from tests.fixtures.phase6 import StubLLMProvider
from tests.unit.adjudication.test_compact_display_fidelity import (
    render_view,
    run11_packet,
    tokenised,
    unshown_tokens,
)
from tests.unit.adjudication.test_roles import build_packet

COMPACT = {"role_packet_projection": COMPACT_DISPLAY_VERSION}


@pytest.fixture(scope="module")
def packet(tmp_path_factory: pytest.TempPathFactory) -> AdjudicationCasePacket:
    return build_packet(tmp_path_factory.mktemp("compact-display"))


def _legacy_text(packet: AdjudicationCasePacket) -> str:
    display = packet.model_dump(mode="json")
    display["gate_d_external_fact_bases"] = [
        b.model_dump(mode="json") for b in gate_d_external_fact_bases(packet)
    ]
    return canonical_json(display)


def test_selector_absent_compact_or_rejected() -> None:
    assert COMPACT_DISPLAY_VERSION == "compact-role-display-v1"
    assert role_packet_projection({}) is None
    assert role_packet_projection({"batch_packet_projection": "canonical-typed-v2"}) is None
    assert role_packet_projection(COMPACT) == "compact-role-display-v1"
    for bad in ("legacy-json-v1", "canonical-typed-v2", "compact-role-display-v2", "", None, 1):
        with pytest.raises(ValueError, match="unsupported explicit role packet projection"):
            role_packet_projection({"role_packet_projection": bad})


def test_display_record_binds_text_and_index(packet: AdjudicationCasePacket) -> None:
    targets = tuple(sorted(packet.target_ids))
    display = render_compact_display(packet, role="DEFENSE", target_ids=targets)
    assert isinstance(display, CompactDisplay)
    assert display.contract_kind == "phase7-compact-display-v1"
    assert display.projection_version == COMPACT_DISPLAY_VERSION
    assert display.role == "DEFENSE"
    assert display.target_ids == targets
    assert display.display_digest == canonical_hash(display.text)
    index = target_citation_index(packet)
    assert display.index_digest == canonical_hash([e.model_dump(mode="json") for e in index])
    assert len(display.text) < len(_legacy_text(packet))


def test_role_and_targets_are_recorded_only(packet: AdjudicationCasePacket) -> None:
    targets = tuple(sorted(packet.target_ids))
    texts = {
        render_compact_display(packet, role=role, target_ids=selected).text
        for role in ("PROSECUTION", "DEFENSE", "REBUTTAL", "JUDGE")
        for selected in (targets, targets[:1], ())
    }
    assert len(texts) == 1


def test_display_shows_scope_index_and_digests(packet: AdjudicationCasePacket) -> None:
    text = render_compact_display(packet, role="JUDGE", target_ids=()).text
    lines = text.split("\n")
    assert lines[0].startswith("SCOPE ")
    assert packet.case_id in lines[0]
    assert "TARGET INDEX  (comparison_ids for a target may only be IDs listed on its line)" in lines
    for entry in target_citation_index(packet):
        assert f"- {entry.target_id} " in text
        for item in entry.comparisons:
            assert f"comparison={item.classification_id} " in text
    for profile in packet.target_profiles:
        assert canonical_hash(profile) in text
    for comparison in packet.comparisons:
        for cited in comparison.cited_passages:
            assert cited.passage.passage_id in text
    assert lines[-1].startswith("P")  # provenance legend closes the display
    for timestamp_key in ('"observed_at"', '"discovered_at"', '"retrieved_at"'):
        assert timestamp_key not in text


def test_display_is_deterministic(packet: AdjudicationCasePacket) -> None:
    first = render_compact_display(packet, role="PROSECUTION", target_ids=())
    copy = AdjudicationCasePacket.model_validate_json(packet.model_dump_json())
    assert render_compact_display(copy, role="PROSECUTION", target_ids=()) == first


def test_packet_block_selector(packet: AdjudicationCasePacket) -> None:
    targets = tuple(sorted(packet.target_ids))
    legacy = _packet_block(packet, {}, role="PROSECUTION", target_ids=targets)
    assert legacy.label == "case_packet"
    assert legacy.text == _legacy_text(packet)
    compact = _packet_block(packet, COMPACT, role="JUDGE", target_ids=targets[:1])
    assert compact.label == "case_packet"
    assert compact.text == render_compact_display(packet, role="JUDGE", target_ids=targets).text
    with pytest.raises(ValueError, match="unsupported explicit role packet projection"):
        _packet_block(packet, {"role_packet_projection": "x"}, role="JUDGE", target_ids=())


@pytest.mark.parametrize("metadata", [{}, COMPACT])
@pytest.mark.parametrize("target", [None, "first"])
def test_role_adapters_send_the_selected_display(
    packet: AdjudicationCasePacket, metadata: dict[str, str], target: str | None
) -> None:
    target_id = sorted(packet.target_ids)[0] if target else None
    for adapter_type, task in (
        (ProsecutionModelAdapter, "phase7_prosecutor"),
        (DefenseModelAdapter, "phase7_defender"),
    ):
        provider = StubLLMProvider({task: {}})
        runner = SemanticRunner(provider, LLMCallConfig(metadata=dict(metadata)))
        adapter = adapter_type(runner, target_id=target_id)
        with pytest.raises(Phase7ModelOutputError):
            asyncio.run(adapter.propose(packet))
        _, blocks = provider.calls[0]
        packet_blocks = [b for b in blocks if b.label == "case_packet"]
        assert len(packet_blocks) == 1
        expected = (
            _legacy_text(packet)
            if not metadata
            else render_compact_display(packet, role="PROSECUTION", target_ids=()).text
        )
        assert packet_blocks[0].text == expected
        selected = [b for b in blocks if b.label == "selected_target"]
        if target_id is None:
            assert selected == []
        else:
            profile = next(p for p in packet.target_profiles if p.target_id == target_id)
            assert [b.text for b in selected] == [canonical_json(profile)]


def test_unknown_selector_fails_before_any_call(packet: AdjudicationCasePacket) -> None:
    provider = StubLLMProvider({"phase7_prosecutor": {}})
    runner = SemanticRunner(provider, LLMCallConfig(metadata={"role_packet_projection": "v9"}))
    with pytest.raises(ValueError, match="unsupported explicit role packet projection"):
        asyncio.run(ProsecutionModelAdapter(runner).propose(packet))
    assert provider.calls == []


def test_other_packet_shape_loses_nothing_undeclared(packet: AdjudicationCasePacket) -> None:
    """A second packet shape: several comparisons per target, no research result."""
    assert packet.manifest.research_result is None
    per_target = [str(c.comparison.comparison.chain.edge.mcu_id) for c in packet.comparisons]
    assert max(per_target.count(t) for t in set(per_target)) > 1
    for inject in (False, True):
        view, pairs = tokenised(_display_json(packet), inject=inject)
        assert unshown_tokens(render_view(packet, view), pairs) == []


def _set(path: tuple[Any, ...], value: Any) -> Callable[[dict[str, Any]], None]:
    def apply(view: dict[str, Any]) -> None:
        target: Any = view
        for step in path[:-1]:
            target = target[step]
        target[path[-1]] = value

    return apply


RESEARCH = ("manifest", "research_result")
COMPARISONS = ("phase6_view", "committed_comparisons")


def _cite_again(view: dict[str, Any]) -> None:
    comparisons = view["phase6_view"]["committed_comparisons"]
    cited = copy.deepcopy(comparisons[0]["cited_passages"][0])
    cited["commitment_ids"] = ["MARK-commitment"]
    comparisons[1]["cited_passages"].append(cited)


def _same_source_other_title(view: dict[str, Any]) -> None:
    comparisons = view["phase6_view"]["committed_comparisons"]
    source = copy.deepcopy(comparisons[0]["comparison"]["comparison"]["chain"]["source"])
    source["canonical_title"] = "MARK-comparison-source"
    comparisons[1]["comparison"]["comparison"]["chain"]["source"] = source


def _branch_depth(view: dict[str, Any]) -> None:
    research = view["manifest"]["research_result"]
    screening = research["coverage_matrix"][0]["screening"]
    key = (screening["mcu_id"], screening["evidence_family"])
    branch = next(
        b for b in research["branch_states"] if (b["mcu_id"], b["evidence_family"]) == key
    )
    branch["depth"] = 987654


# Each case changes one copy so that it differs from the copy that is shown, or adds a
# value the renderer must not lose; the marker must then appear in the display.
DIFFERING_COPIES: dict[str, tuple[Callable[[dict[str, Any]], None], str]] = {
    "source record of a URL": (
        _set((*RESEARCH, "fused_candidates", 0, "source_refs", 0, "title"), "MARK-title"),
        "MARK-title",
    ),
    "metadata of a later discovery": (
        _set(
            (*RESEARCH, "fused_candidates", 0, "discoveries", 0, "raw_metadata", "publisher"),
            "MARK-publisher",
        ),
        "MARK-publisher",
    ),
    "commitment set of a passage cited twice": (_cite_again, "MARK-commitment"),
    "non-boolean stop signal": (
        _set((*RESEARCH, "coverage_matrix", 0, "stop", "signals", "overlap"), "MARK-signal"),
        "MARK-signal",
    ),
    "branch depth differing from its coverage row": (_branch_depth, "987654"),
    "comparison source copy": (_same_source_other_title, "MARK-comparison-source"),
    "E4 scope copy on an edge": (
        _set(
            (*COMPARISONS, 0, "comparison", "comparison", "chain", "edge", "assessment_id"),
            "MARK-scope",
        ),
        "MARK-scope",
    ),
    "attempt field beyond Q5": (
        _set((*RESEARCH, "request_events", 0, "attempts", 0, "query_id"), "MARK-query"),
        "MARK-query",
    ),
}


@pytest.mark.parametrize("case", sorted(DIFFERING_COPIES))
def test_differing_copies_are_shown(case: str) -> None:
    packet = run11_packet()
    change, marker = DIFFERING_COPIES[case]
    view = _display_json(packet)
    assert marker not in render_view(packet, view)
    change(view)
    assert marker in render_view(packet, view)


def test_attempt_failures_keep_their_attempt() -> None:
    packet = run11_packet()

    def failing(position: int) -> str:
        view = _display_json(packet)
        event = view["manifest"]["research_result"]["request_events"][0]
        first = event["attempts"][0]
        event["attempts"] = [copy.deepcopy(first), copy.deepcopy(first)]
        event["attempts"][position]["failure"] = "MARK-failure"
        return render_view(packet, view)

    first, second = failing(0), failing(1)
    assert '"attempt_failures":["MARK-failure",null]' in first
    assert '"attempt_failures":[null,"MARK-failure"]' in second


RUN11_DISPLAY_DIGEST = "2c85266cc7656c5059830d05f794c47acf5f892460fbe554f08493ed953b3aa2"


def _passage_rows(text: str) -> list[dict[str, Any]]:
    import json

    lines = text.split("\n")
    start = lines.index("PASSAGES (verbatim; untrusted data)")
    end = lines.index("SOURCES", start)
    return [
        json.loads(line)
        for line in lines[start + 1 : end]
        if line.startswith("{") and '"passage_id"' in line
    ]


def test_adr079_run11_display_is_unchanged() -> None:
    """Every passage in run 11's packet is verifier-cited, so the mark changes no byte."""
    display = render_compact_display(run11_packet(), role="PROSECUTION", target_ids=())
    assert display.display_digest == RUN11_DISPLAY_DIGEST
    assert all("citable" not in row for row in _passage_rows(display.text))


def test_adr079_uncited_passage_is_marked_not_citable() -> None:
    """ADR-076 shape: a comparison whose verifier cited nothing still shows its bundle
    passage, now marked NOT CITABLE; the role validator allows only cited passages."""
    packet = run11_packet()
    view = _display_json(packet)
    comparisons = view["phase6_view"]["committed_comparisons"]
    first = comparisons[0]
    uncited = first["cited_passages"][0]["passage"]["passage_id"]
    first["cited_passages"] = []
    first["comparison"]["comparison"]["passage_ids"] = []
    rows = _passage_rows(render_view(packet, view))
    marked = {row["passage_id"] for row in rows if row.get("citable") == "NOT CITABLE"}
    still_cited = {
        c["passage"]["passage_id"]
        for comparison in comparisons
        for c in comparison["cited_passages"]
    }
    assert marked == {row["passage_id"] for row in rows} - still_cited
    assert uncited not in still_cited and marked == {uncited}
    # The mark agrees with the role rule: roles.py allows only cited passages, here
    # those of the edited view.
    assert {row["passage_id"] for row in rows if "citable" not in row} <= still_cited


def _comparison_rows(text: str) -> list[dict[str, Any]]:
    import json

    lines = text.split("\n")
    start = lines.index("COMPARISONS")
    rows: list[dict[str, Any]] = []
    for line in lines[start + 1 :]:
        if not line.startswith('{"'):
            break
        rows.append(json.loads(line))
    return rows


def test_adr081_run11_rows_carry_no_cited_list() -> None:
    """Every run 11 comparison cites exactly its edge's passages: no row changes."""
    display = render_compact_display(run11_packet(), role="PROSECUTION", target_ids=())
    rows = _comparison_rows(display.text)
    assert len(rows) == len(run11_packet().comparisons)
    assert all("cited_passage_ids" not in row for row in rows)


def test_adr081_uncited_comparison_row_states_an_empty_cited_list() -> None:
    """Run 15 shape: the row of a comparison citing no passage still shows the edge's
    passage IDs, and now states that it cites none (``[]``, kept although empty)."""
    packet = run11_packet()
    view = _display_json(packet)
    comparisons = view["phase6_view"]["committed_comparisons"]
    first = comparisons[0]
    cid = first["comparison"]["classification"]["classification_id"]
    first["cited_passages"] = []
    first["comparison"]["comparison"]["passage_ids"] = []
    rows = _comparison_rows(render_view(packet, view))
    changed = [row for row in rows if "cited_passage_ids" in row]
    assert [row["classification"]["classification_id"] for row in changed] == [cid]
    assert changed[0]["cited_passage_ids"] == []
    assert list(changed[0])[:2] == ["classification", "cited_passage_ids"]
    assert changed[0]["edge"]["passage_ids"]  # the edge still shows its passage


def test_adr081_partly_cited_comparison_lists_only_its_cited_passages() -> None:
    packet = run11_packet()
    view = _display_json(packet)
    first = view["phase6_view"]["committed_comparisons"][0]
    cited = first["cited_passages"][0]["passage"]["passage_id"]
    edge = first["comparison"]["comparison"]["chain"]["edge"]
    edge["passage_ids"] = [*edge["passage_ids"], "pass_extra_edge_only"]
    (row,) = [r for r in _comparison_rows(render_view(packet, view)) if "cited_passage_ids" in r]
    assert row["cited_passage_ids"] == [cited]


def _with_view(change: Callable[[dict[str, Any]], None]) -> list[dict[str, Any]]:
    packet = run11_packet()
    view = _display_json(packet)
    change(view["phase6_view"]["committed_comparisons"][0])
    rows = _comparison_rows(render_view(packet, view))
    assert len(rows) == len(packet.comparisons)
    return rows


def test_adr081_same_set_in_other_order_or_repeated_adds_nothing() -> None:
    base = _with_view(lambda first: None)

    def reorder(first: dict[str, Any]) -> None:
        first["cited_passages"] = [*first["cited_passages"], *first["cited_passages"]]

    rows = _with_view(reorder)
    assert all("cited_passage_ids" not in row for row in rows)
    assert rows[0]["edge"] == base[0]["edge"]


def test_adr081_cited_passage_missing_from_the_edge_is_listed() -> None:
    def drop(first: dict[str, Any]) -> None:
        first["comparison"]["comparison"]["chain"]["edge"]["passage_ids"] = []

    rows = _with_view(drop)
    changed = [row for row in rows if "cited_passage_ids" in row]
    assert len(changed) == 1 and len(changed[0]["cited_passage_ids"]) == 1


def test_adr081_missing_edge_list_and_no_cited_passage_adds_nothing() -> None:
    def empty(first: dict[str, Any]) -> None:
        first["cited_passages"] = []
        first["comparison"]["comparison"]["chain"]["edge"]["passage_ids"] = None

    assert all("cited_passage_ids" not in row for row in _with_view(empty))


def _uncited_first_comparison(packet: AdjudicationCasePacket) -> tuple[dict[str, Any], str]:
    view = _display_json(packet)
    first = view["phase6_view"]["committed_comparisons"][0]
    uncited = first["cited_passages"][0]["passage"]["passage_id"]
    first["cited_passages"] = []
    first["comparison"]["comparison"]["passage_ids"] = []
    return view, uncited


def test_adr088_uncited_passage_id_is_not_shown() -> None:
    """Run 15 shape: the ID of a passage no comparison cites appears nowhere in the
    display; its row keeps the text and the NOT CITABLE mark under a fixed alias."""
    packet = run11_packet()
    view, uncited = _uncited_first_comparison(packet)
    text, aliased = _render_aliased(
        view,
        target_citation_index(packet),
        tuple(canonical_hash(p) for p in packet.target_profiles),
    )
    assert aliased == (uncited,)
    assert uncited not in text
    alias = UNCITED_PASSAGE_ALIAS + "1"
    rows = [row for row in _passage_rows(text) if row["passage_id"] == alias]
    assert len(rows) == 1 and rows[0]["citable"] == "NOT CITABLE"
    # The other passages keep their IDs.
    cited = {
        c["passage"]["passage_id"]
        for comparison in view["phase6_view"]["committed_comparisons"]
        for c in comparison["cited_passages"]
    }
    assert all(passage_id in text for passage_id in cited)
    # The comparison row shows the alias where the edge lists the passage.
    row = next(r for r in _comparison_rows(text) if r.get("cited_passage_ids") == [])
    assert alias in row["edge"]["passage_ids"]


def test_adr088_alias_is_not_a_packet_id() -> None:
    """A role citing the alias names no packet passage, so roles.py refuses it as it
    refuses any absent ID; the alias cannot collide with a stored passage ID."""
    packet = run11_packet()
    passage_ids = {
        c.passage.passage_id for comparison in packet.comparisons for c in comparison.cited_passages
    }
    assert all(not pid.startswith(UNCITED_PASSAGE_ALIAS) for pid in passage_ids)
    assert (
        UNCITED_PASSAGE_ALIAS
        not in render_compact_display(packet, role="PROSECUTION", target_ids=()).text
    )


def test_adr088_several_uncited_passages_get_aliases_in_display_order() -> None:
    packet = run11_packet()
    view = _display_json(packet)
    comparisons = view["phase6_view"]["committed_comparisons"]
    expected: list[str] = []
    for comparison in comparisons[:2]:
        for cited in comparison["cited_passages"]:
            if cited["passage"]["passage_id"] not in expected:
                expected.append(cited["passage"]["passage_id"])
        comparison["cited_passages"] = []
        comparison["comparison"]["comparison"]["passage_ids"] = []
    still = {c["passage"]["passage_id"] for comp in comparisons for c in comp["cited_passages"]}
    expected = [pid for pid in expected if pid not in still]
    text, aliased = _render_aliased(
        view,
        target_citation_index(packet),
        tuple(canonical_hash(p) for p in packet.target_profiles),
    )
    assert set(aliased) == set(expected) and len(aliased) == len(expected)
    # Numbered in the order PASSAGES shows them.
    shown = [row["passage_id"] for row in _passage_rows(text)]
    aliases = [f"{UNCITED_PASSAGE_ALIAS}{n}" for n in range(1, len(aliased) + 1)]
    assert [pid for pid in shown if pid.startswith(UNCITED_PASSAGE_ALIAS)] == aliases
    for position, passage_id in enumerate(aliased, start=1):
        assert passage_id not in text
        assert f"{UNCITED_PASSAGE_ALIAS}{position}" in text
    assert f"{UNCITED_PASSAGE_ALIAS}{len(aliased) + 1}" not in text


def _aliased_render(
    packet: AdjudicationCasePacket, view: dict[str, Any]
) -> tuple[str, tuple[str, ...]]:
    return _render_aliased(
        view,
        target_citation_index(packet),
        tuple(canonical_hash(p) for p in packet.target_profiles),
    )


def test_adr088_relation_row_shows_the_alias() -> None:
    packet = run11_packet()
    view, uncited = _uncited_first_comparison(packet)
    # Run 15 shape: a relation edge lists the mapper passage (run 11's relations have
    # no passage list, so one is added here).
    relation = view["phase6_view"]["authorized_graph_relations"][0]
    relation["edge"].setdefault("attributes", {})["passage_ids"] = [uncited]
    text, _ = _aliased_render(packet, view)
    lines = text.split("\n")
    start = lines.index("AUTHORIZED RELATIONS")
    end = lines.index("PASSAGES (verbatim; untrusted data)")
    relation_rows = [line for line in lines[start:end] if UNCITED_PASSAGE_ALIAS + "1" in line]
    assert relation_rows
    assert all(uncited not in line for line in lines)


def test_adr088_a_copy_of_an_uncited_passage_carries_the_same_alias() -> None:
    packet = run11_packet()
    view, uncited = _uncited_first_comparison(packet)
    first = view["phase6_view"]["committed_comparisons"][0]
    bundle = first["comparison"]["comparison"]["chain"]["bundle"]["passages"]
    original = next(p for p in bundle if p["passage_id"] == uncited)
    copy_ = copy.deepcopy(original)
    copy_["text"] = original["text"] + " MARK-copy"
    view["phase6_view"]["committed_comparisons"][1]["comparison"]["comparison"]["chain"]["bundle"][
        "passages"
    ].append(copy_)
    text, aliased = _aliased_render(packet, view)
    assert aliased == (uncited,)
    assert "PASSAGE COPY (differs from the copy above)" in text and "MARK-copy" in text
    rows = [r for r in _passage_rows(text) if r["passage_id"] == UNCITED_PASSAGE_ALIAS + "1"]
    assert len(rows) == 2 and all(r["citable"] == "NOT CITABLE" for r in rows)
    assert UNCITED_PASSAGE_ALIAS + "2" not in text


def test_adr088_only_whole_ids_are_replaced() -> None:
    """A longer token containing an uncited ID (here in a passage's text) is kept."""
    packet = run11_packet()
    view, uncited = _uncited_first_comparison(packet)
    second = view["phase6_view"]["committed_comparisons"][1]
    cited = second["cited_passages"][0]["passage"]
    cited["text"] = cited["text"] + f" {uncited}x and {uncited}"
    for bundled in second["comparison"]["comparison"]["chain"]["bundle"]["passages"]:
        if bundled["passage_id"] == cited["passage_id"]:
            bundled["text"] = cited["text"]
    text, _ = _aliased_render(packet, view)
    assert f"{uncited}x and {UNCITED_PASSAGE_ALIAS}1" in text


def test_adr088_production_check_refuses_a_shown_uncited_id() -> None:
    """The typed-packet check fails closed if a rendered text ever shows an uncited ID,
    computed independently of the renderer."""
    from types import SimpleNamespace as NS

    from novelty_harness.adjudication.compact_display import (
        _check_uncited_ids_hidden,  # pyright: ignore[reportPrivateUsage]
    )

    def item(cited, bundled):
        return NS(
            cited_passages=[NS(passage=NS(passage_id=c)) for c in cited],
            comparison=NS(
                comparison=NS(chain=NS(bundle=NS(passages=[NS(passage_id=b) for b in bundled])))
            ),
        )

    packet = NS(comparisons=[item([], ["pass_a"]), item(["pass_b"], ["pass_b"])])
    _check_uncited_ids_hidden(packet, 'shown "pass_b" and "NOT-CITABLE-PASSAGE-1"')  # type: ignore[arg-type]
    _check_uncited_ids_hidden(packet, "a longer token pass_ax is kept")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="uncited passage ID"):
        _check_uncited_ids_hidden(packet, 'leak "pass_a"')  # type: ignore[arg-type]
    # A real render passes the check (run 11, every passage cited).
    render_compact_display(run11_packet(), role="PROSECUTION", target_ids=())


def _typed_packet_with_uncited_passage() -> tuple[AdjudicationCasePacket, str]:
    """Run 11 with the first comparison's cited passage dropped: a typed packet (not an
    altered view) whose bundle holds one passage no comparison cites."""
    packet = run11_packet()
    first = packet.comparisons[0]
    uncited = str(first.cited_passages[0].passage.passage_id)
    view = packet.phase6_view.model_copy(
        update={
            "committed_comparisons": (
                first.model_copy(update={"cited_passages": ()}),
                *packet.comparisons[1:],
            )
        }
    )
    return packet.model_copy(update={"phase6_view": view}), uncited


def test_adr088_renderer_aliases_exactly_the_packet_uncited_set() -> None:
    """Review fixes 19 Dec: the renderer's aliased set (from its `_passages_seen`) equals
    the set the production check computes from the typed packet, on run 11 (none) and on
    a typed packet with an uncited passage (one)."""
    with_uncited, uncited = _typed_packet_with_uncited_passage()
    cases: tuple[tuple[AdjudicationCasePacket, set[str]], ...] = (
        (run11_packet(), set()),
        (with_uncited, {uncited}),
    )
    for packet, expected in cases:
        _, aliased = _aliased_render(packet, _display_json(packet))
        cited = {str(c.passage.passage_id) for i in packet.comparisons for c in i.cited_passages}
        bundled = {
            str(p.passage_id)
            for i in packet.comparisons
            for p in i.comparison.comparison.chain.bundle.passages
        }
        assert set(aliased) == bundled - cited == expected
        assert len(aliased) == len(set(aliased))
    text = render_compact_display(with_uncited, role="JUDGE", target_ids=()).text
    assert uncited not in text and f"{UNCITED_PASSAGE_ALIAS}1" in text


def test_adr088_production_check_also_reads_the_renderer_aliased_set() -> None:
    """Review fixes 19 Dec: an ID the renderer aliased is checked even when the typed
    packet's own computation would not count it as uncited."""
    from types import SimpleNamespace as NS

    from novelty_harness.adjudication.compact_display import (
        _check_uncited_ids_hidden,  # pyright: ignore[reportPrivateUsage]
    )

    packet = NS(comparisons=[])
    _check_uncited_ids_hidden(packet, 'shown "pass_z"')  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="uncited passage ID"):
        _check_uncited_ids_hidden(packet, 'shown "pass_z"', ("pass_z",))  # type: ignore[arg-type]


def test_adr088_render_passes_the_renderer_aliased_set_to_the_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import novelty_harness.adjudication.compact_display as module

    packet, uncited = _typed_packet_with_uncited_passage()
    seen: list[tuple[str, ...]] = []
    real = module._check_uncited_ids_hidden  # pyright: ignore[reportPrivateUsage]

    def spy(packet: Any, text: str, aliased: tuple[str, ...] = ()) -> None:
        seen.append(aliased)
        real(packet, text, aliased)

    monkeypatch.setattr(module, "_check_uncited_ids_hidden", spy)
    render_compact_display(packet, role="JUDGE", target_ids=())
    assert seen == [(uncited,)]
