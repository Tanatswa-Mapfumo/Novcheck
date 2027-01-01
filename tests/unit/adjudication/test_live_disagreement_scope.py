"""ADR-121: the scoped disagreement rule during the run, sealed in the Phase 7 manifest."""

import pytest

from novelty_harness.adjudication.context import Phase7InputManifest
from novelty_harness.adjudication.disagreement_scope import DisagreementScope, ScopedDisagreement
from novelty_harness.adjudication.gates import evaluate_gate_a
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.unit.adjudication.test_disagreement_scope import DISPUTED, _disputed, _item
from tests.unit.adjudication.test_gates import _reseal

CONTROL = TargetRef(kind="MCU", id="mcu_control")


def _scope(graph, *items, mode="g0") -> DisagreementScope:
    return DisagreementScope(global_mode=mode, graph_digest=canonical_hash(graph), items=items)


def _sealed(tmp_path, *items, mode="g0"):
    packet = _disputed(tmp_path)
    scope = _scope(packet.manifest.mcu_graph, *items, mode=mode)
    return packet, _reseal(packet, tmp_path, disagreement_scope=scope), scope


def test_unset_scope_leaves_the_manifest_bytes_unchanged(tmp_path) -> None:
    packet = _disputed(tmp_path)
    assert "disagreement_scope" not in packet.manifest.model_dump_json()
    assert "disagreement_scope" not in packet.model_dump_json()
    assert "disagreement_scope" not in packet.manifest.model_dump(mode="json")
    again = Phase7InputManifest.model_validate_json(packet.manifest.model_dump_json())
    assert again.content_digest() == packet.manifest.content_digest()


def test_a_sealed_scope_rules_gate_a_during_the_run(tmp_path) -> None:
    items = (_item(DISPUTED[0], "STATED_UNKNOWN"), _item(DISPUTED[1], "PARTS", "mcu_status"))
    packet, sealed, scope = _sealed(tmp_path, *items)
    assert sealed.manifest.disagreement_scope == scope
    assert "disagreement_scope" in sealed.model_dump_json()
    free, _ = evaluate_gate_a(sealed, CONTROL)
    assert "unresolved_graph_decomposition" not in free.limiting_factors
    held_items = (_item(DISPUTED[0], "STATED_UNKNOWN"), _item(DISPUTED[1], "PARTS", "mcu_control"))
    _, held_packet, _ = _sealed(tmp_path / "held", *held_items)
    held, _ = evaluate_gate_a(held_packet, CONTROL)
    assert "unresolved_graph_decomposition" in held.limiting_factors
    # The same answer as the after-freeze re-adjudication gives on the unscoped packet.
    after, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=scope)
    assert free.limiting_factors == after.limiting_factors
    assert free.missing_fields == after.missing_fields
    # The default packet still blocks every target.
    blocked, _ = evaluate_gate_a(packet, CONTROL)
    assert "unresolved_graph_decomposition" in blocked.limiting_factors


def test_a_global_item_still_blocks_every_target(tmp_path) -> None:
    items = (_item(DISPUTED[0], "EVERY_TARGET"), _item(DISPUTED[1], "STATED_UNKNOWN"))
    _, sealed, _ = _sealed(tmp_path, *items)
    finding, _ = evaluate_gate_a(sealed, CONTROL)
    assert "unresolved_graph_decomposition" in finding.limiting_factors


def test_no_second_scope_over_a_sealed_one(tmp_path) -> None:
    items = (_item(DISPUTED[0], "STATED_UNKNOWN"), _item(DISPUTED[1], "STATED_UNKNOWN"))
    _, sealed, scope = _sealed(tmp_path, *items)
    with pytest.raises(ValueError, match="already carries"):
        evaluate_gate_a(sealed, CONTROL, disagreement_scope=scope)


@pytest.mark.parametrize("mode", ["g1", "g2"])
def test_a_live_scope_must_be_g0(tmp_path, mode) -> None:
    packet = _disputed(tmp_path)
    scope = _scope(
        packet.manifest.mcu_graph,
        _item(DISPUTED[0], "STATED_UNKNOWN"),
        _item(DISPUTED[1], "STATED_UNKNOWN"),
        mode=mode,
    )
    with pytest.raises(ValueError, match="g0"):
        Phase7InputManifest.model_validate(
            {**packet.manifest.model_dump(), "disagreement_scope": scope.model_dump()}
        )


@pytest.mark.parametrize(
    "items",
    [
        # Not the graph's items in order.
        (_item(DISPUTED[1], "STATED_UNKNOWN"), _item(DISPUTED[0], "STATED_UNKNOWN")),
        (_item(DISPUTED[0], "STATED_UNKNOWN"),),
        # A combination id the item's own text does not name.
        (
            ScopedDisagreement(text=DISPUTED[0], reach="COMBINATION", combination_ids=("C1",)),
            _item(DISPUTED[1], "STATED_UNKNOWN"),
        ),
        # A part item that names no part, or a part the graph does not have.
        (_item(DISPUTED[0], "PARTS"), _item(DISPUTED[1], "STATED_UNKNOWN")),
        (_item(DISPUTED[0], "PARTS", "mcu_gone"), _item(DISPUTED[1], "STATED_UNKNOWN")),
        # Ids on a reach that takes none.
        (_item(DISPUTED[0], "EVERY_TARGET", "mcu_control"), _item(DISPUTED[1], "STATED_UNKNOWN")),
    ],
)
def test_a_scope_not_bound_to_the_graph_is_refused_by_the_manifest(tmp_path, items) -> None:
    packet = _disputed(tmp_path)
    scope = _scope(packet.manifest.mcu_graph, *items)
    with pytest.raises(ValueError, match="Disagreement scope"):
        Phase7InputManifest.model_validate(
            {**packet.manifest.model_dump(), "disagreement_scope": scope.model_dump()}
        )


def test_a_scope_for_another_graph_is_refused_by_the_manifest(tmp_path) -> None:
    packet = _disputed(tmp_path)
    scope = DisagreementScope(
        graph_digest="0" * 64,
        items=(_item(DISPUTED[0], "STATED_UNKNOWN"), _item(DISPUTED[1], "STATED_UNKNOWN")),
    )
    with pytest.raises(ValueError, match="not bound"):
        Phase7InputManifest.model_validate(
            {**packet.manifest.model_dump(), "disagreement_scope": scope.model_dump()}
        )


def test_a_stated_unknown_the_idea_does_not_state_is_refused(tmp_path) -> None:
    packet = _disputed(tmp_path)
    cir = packet.manifest.cir.model_copy(
        update={"unknowns": tuple(u for u in packet.manifest.cir.unknowns if u != DISPUTED[0])}
    )
    scope = _scope(
        packet.manifest.mcu_graph,
        _item(DISPUTED[0], "STATED_UNKNOWN"),
        _item(DISPUTED[1], "STATED_UNKNOWN"),
    )
    with pytest.raises(ValueError, match="unknown the sealed idea does not state"):
        Phase7InputManifest.model_validate(
            {
                **packet.manifest.model_dump(),
                "cir": cir.model_dump(),
                "disagreement_scope": scope.model_dump(),
            }
        )


def test_the_finish_floor_counts_judges_on_every_target_under_the_scoped_rule() -> None:
    from types import SimpleNamespace

    from novelty_harness.application.execution_budget import finish_check

    plan = SimpleNamespace(
        partition=SimpleNamespace(target_ids=tuple(f"t{i}" for i in range(8))),
        known_mandatory_calls=18,
        snapshot=SimpleNamespace(remaining=64, reserved_count=0),
    )
    common = {
        "parts": 6,
        "sources_per_part": 1,
        "documents": 36,
        "max_targets": 8,
        "assumed_input_tokens_per_call": 270_000,
    }
    default = finish_check(plan, **common)  # type: ignore[arg-type]
    scoped = finish_check(plan, **common, every_target_judged=True)  # type: ignore[arg-type]
    # ADR-141: + 4 for the 2 combinations (8 targets, 6 parts).
    assert default.judge_calls == 12 and default.finish_floor == 50
    assert scoped.judge_calls == 16 and scoped.finish_floor == 54
    assert scoped.finish_floor >= default.finish_floor


def test_live_scope_needs_this_runs_reconciliation() -> None:
    from novelty_harness.application.vertical_slice import _live_disagreement_scope

    with pytest.raises(ValueError, match="reconciliation and version"):
        _live_disagreement_scope(None, None, {})  # type: ignore[arg-type]


def test_the_report_names_the_rule_and_every_item() -> None:
    from novelty_harness.reporting.background_notice import BackgroundNotice
    from novelty_harness.reporting.reader import _disagreement_lines, _disagreement_rule_lines

    plain = BackgroundNotice(items=())
    assert _disagreement_rule_lines(plain) == [] and _disagreement_lines(plain) == []
    notice = BackgroundNotice(
        items=(),
        disagreements=(
            ("a stated question", "STATED_UNKNOWN", ()),
            ("a part question", "PARTS", ("P1",)),
            ("a links question", "COMBINATION", ("C1",)),
            ("a general note", "EVERY_TARGET", ()),
        ),
    )
    said = "\n".join(_disagreement_rule_lines(notice))
    assert "scoped-v1" in said and "default rule" in said
    listed = "\n".join(_disagreement_lines(notice))
    for words in (
        "not counted: your idea states this as unknown",
        "counted only for these parts and the combinations that include them: P1",
        "counted only for this combination of parts: C1",
        "counted for every part, because it names no part",
    ):
        assert words in listed
    unreadable = BackgroundNotice(items=(), disagreements=(), disagreements_unreadable=True)
    assert _disagreement_rule_lines(unreadable)
    assert "could not be read" in "\n".join(_disagreement_lines(unreadable))
