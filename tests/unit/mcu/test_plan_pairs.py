"""ADR-170 (research rule plan-named-subsumes-v1): call-confirmed one-to-one SUBSUMES
pairs the plan left in two single-reading groups are named in ONE plan re-ask; the plan
answers ONE_GROUP or KEPT_APART; the code never merges; off, nothing changes."""

import json
from copy import deepcopy

import pytest

from novelty_harness.mcu.alignment import CONFIRMED_NOTE, DecompositionAlignment
from novelty_harness.mcu.plan_pairs import (
    BINDINGS_CHANGED,
    DECISIONS_NOT_ONE_PER_PAIR,
    GROUPS_CHANGED,
    MERGED_GROUP_NOT_FROM_BOTH,
    ONE_GROUP_NOT_ONE_GROUP,
    PLAN_PAIRS_ARTIFACT,
    PLAN_PAIRS_VERSION,
    REASON_NOT_FOR_DECISION,
    RESOLUTIONS_CHANGED,
    PairsRefused,
    ReconciliationPlanPairsV1,
    check_pairs,
    named_pairs,
)
from novelty_harness.mcu.reference_models import ReconciliationPlanV1
from novelty_harness.mcu.reference_reconciliation import construct_reconciliation
from novelty_harness.mcu.source_inventory import build_source_inventory
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.reference_batch import identity_reference_plan, reference_inputs
from tests.unit.mcu.test_reference_understanding import ReferenceLLM, merged_fixture_plan

LEFT, RIGHT = "INDEPENDENCE_FOCUSED", "RELATIONSHIP_FOCUSED"
# The fixture's second part, whatever its id (the first is mcu_control).
OTHER = next(
    c.mcu.mcu_id for c in reference_inputs()[1].candidates if c.mcu.mcu_id != "mcu_control"
)


def _pair(left, right, relation, confirmed=True):
    reasons = ["compared"] + ([CONFIRMED_NOTE] if confirmed else [])
    return {
        "left_mcu_id": left,
        "right_mcu_id": right,
        "relation": relation,
        "structural_reasons": reasons,
        "relationship_differences": [],
    }


def _alignment(*pairs):
    return DecompositionAlignment.model_validate(
        {"pairs": list(pairs), "unmatched_left": [], "unmatched_right": []}
    )


CONTAINED = _alignment(
    _pair("mcu_control", "mcu_control", "RIGHT_SUBSUMES_LEFT"),
    _pair(OTHER, OTHER, "OVERLAPPING"),
)


def _setup(plan=None):
    idea, left, right = reference_inputs()
    inventory = build_source_inventory(idea, left, right)
    data = plan or identity_reference_plan(inventory)
    return idea, inventory, ReconciliationPlanV1.model_validate(data), data


def _ref(inventory, strategy, owner, kind="CANDIDATE"):
    return next(
        r.ref_id
        for r in inventory.references
        if r.strategy == strategy and r.owner_id == owner and r.kind == kind
    )


def _answer(data, named, decision="ONE_GROUP", reason=None, change=None):
    """The second plan: for ONE_GROUP the right group joins the left one."""
    plan = deepcopy(data)
    for pair in named:
        if decision == "ONE_GROUP":
            plan["groups"] = [g for g in plan["groups"] if g["group_id"] != pair.right_group_id]
            for resolution in plan["resolutions"]:
                if resolution["output_group_ids"] == [pair.right_group_id]:
                    resolution["output_group_ids"] = [pair.left_group_id]
    if change:
        change(plan)
    return ReconciliationPlanPairsV1.model_validate(
        {
            "plan": plan,
            "pair_decisions": [
                {
                    "left_ref_id": p.left_ref_id,
                    "right_ref_id": p.right_ref_id,
                    "decision": decision,
                    "reason": reason
                    or (
                        "SAME_PART_ONE_READING_MORE_DETAILED"
                        if decision == "ONE_GROUP"
                        else "DIFFERENT_ROLE_IN_THE_IDEA"
                    ),
                }
                for p in named
            ],
        }
    )


# ---- which pairs are named --------------------------------------------------------


def test_only_the_confirmed_subsumes_pair_left_in_two_groups_is_named():
    _, inventory, plan, _ = _setup()
    (pair,) = named_pairs(CONTAINED, inventory, plan)
    assert (pair.left_mcu_id, pair.right_mcu_id) == ("mcu_control", "mcu_control")
    assert pair.left_ref_id == _ref(inventory, LEFT, "mcu_control")
    assert pair.right_ref_id == _ref(inventory, RIGHT, "mcu_control")
    assert pair.relation == "RIGHT_SUBSUMES_LEFT"
    assert pair.left_group_id != pair.right_group_id


@pytest.mark.parametrize(
    "pairs",
    [
        # OVERLAPPING is never named, confirmed or not
        [_pair("mcu_control", "mcu_control", "OVERLAPPING")],
        # not confirmed by the call
        [_pair("mcu_control", "mcu_control", "RIGHT_SUBSUMES_LEFT", confirmed=False)],
        # EQUIVALENT is not this rule's
        [_pair("mcu_control", "mcu_control", "EQUIVALENT")],
        # one-to-many: the right part also contains another left part
        [
            _pair("mcu_control", "mcu_control", "RIGHT_SUBSUMES_LEFT"),
            _pair(OTHER, "mcu_control", "RIGHT_SUBSUMES_LEFT", confirmed=False),
        ],
        [
            _pair("mcu_control", "mcu_control", "LEFT_SUBSUMES_RIGHT"),
            _pair("mcu_control", OTHER, "EQUIVALENT", confirmed=False),
        ],
    ],
)
def test_no_other_pair_is_named(pairs):
    _, inventory, plan, _ = _setup()
    assert named_pairs(_alignment(*pairs), inventory, plan) == ()


def test_a_pair_the_plan_already_grouped_or_mixed_is_not_named():
    idea, left, right = reference_inputs()
    inventory = build_source_inventory(idea, left, right)
    merged = ReconciliationPlanV1.model_validate(merged_fixture_plan(inventory))
    assert named_pairs(CONTAINED, inventory, merged) == ()
    # a left group that also holds a right reference is not single-reading
    data = identity_reference_plan(inventory)
    other_right = _ref(inventory, RIGHT, OTHER)
    control_left_group = next(
        r["output_group_ids"][0]
        for r in data["resolutions"]
        if r["source_ref_id"] == _ref(inventory, LEFT, "mcu_control")
    )
    for resolution in data["resolutions"]:
        if resolution["source_ref_id"] == other_right:
            resolution["output_group_ids"] = [control_left_group]
    mixed = ReconciliationPlanV1.model_validate(data)
    assert named_pairs(CONTAINED, inventory, mixed) == ()


def test_both_directions_are_named():
    _, inventory, plan, _ = _setup()
    alignment = _alignment(_pair("mcu_control", "mcu_control", "LEFT_SUBSUMES_RIGHT"))
    (pair,) = named_pairs(alignment, inventory, plan)
    assert pair.relation == "LEFT_SUBSUMES_RIGHT"


# ---- the second plan ----------------------------------------------------------------


def test_one_group_is_accepted_and_joins_the_two_parts():
    idea, inventory, plan, data = _setup()
    named = named_pairs(CONTAINED, inventory, plan)
    before = construct_reconciliation(idea, inventory, plan)
    after = check_pairs(idea, inventory, plan, _answer(data, named), named)
    assert len(after.candidates) == len(before.candidates) - 1


def test_kept_apart_with_the_plan_unchanged_is_accepted():
    idea, inventory, plan, data = _setup()
    named = named_pairs(CONTAINED, inventory, plan)
    after = check_pairs(idea, inventory, plan, _answer(data, named, "KEPT_APART"), named)
    assert after == construct_reconciliation(idea, inventory, plan)


def _group_of(data, inventory, strategy, owner):
    ref = _ref(inventory, strategy, owner)
    return next(r for r in data["resolutions"] if r["source_ref_id"] == ref)["output_group_ids"][0]


def _refused(message, **answer_args):
    idea, inventory, plan, data = _setup()
    named = named_pairs(CONTAINED, inventory, plan)
    answer = _answer(data, named, **answer_args)
    with pytest.raises(PairsRefused, match=message):
        check_pairs(idea, inventory, plan, answer, named)


def test_a_missing_or_doubled_decision_is_refused():
    idea, inventory, plan, data = _setup()
    named = named_pairs(CONTAINED, inventory, plan)
    answer = _answer(data, named)
    none = answer.model_copy(update={"pair_decisions": ()})
    doubled = answer.model_copy(update={"pair_decisions": answer.pair_decisions * 2})
    for bad in (none, doubled):
        with pytest.raises(PairsRefused, match=DECISIONS_NOT_ONE_PER_PAIR):
            check_pairs(idea, inventory, plan, bad, named)


def test_a_reason_of_the_other_decision_is_refused():
    _refused(REASON_NOT_FOR_DECISION, reason="DIFFERENT_ROLE_IN_THE_IDEA")
    _refused(
        REASON_NOT_FOR_DECISION,
        decision="KEPT_APART",
        reason="SAME_PART_ONE_READING_MORE_DETAILED",
    )


def test_one_group_left_in_two_groups_is_refused():
    def split_again(plan):
        plan["groups"] = identity_reference_plan(_setup()[1])["groups"]
        plan["resolutions"] = identity_reference_plan(_setup()[1])["resolutions"]

    _refused(ONE_GROUP_NOT_ONE_GROUP, change=split_again)


def test_kept_apart_that_joins_them_anyway_is_refused():
    idea, inventory, plan, data = _setup()
    named = named_pairs(CONTAINED, inventory, plan)
    joined = _answer(data, named)
    answer = joined.model_copy(
        update={
            "pair_decisions": tuple(
                d.model_copy(
                    update={"decision": "KEPT_APART", "reason": "DIFFERENT_ROLE_IN_THE_IDEA"}
                )
                for d in joined.pair_decisions
            )
        }
    )
    with pytest.raises(PairsRefused, match=GROUPS_CHANGED):
        check_pairs(idea, inventory, plan, answer, named)


def test_a_change_to_another_group_or_resolution_is_refused():
    inventory = _setup()[1]

    def other_group(plan):
        other = _group_of(plan, inventory, LEFT, OTHER)
        group = next(g for g in plan["groups"] if g["group_id"] == other)
        group["materials"] = group["materials"][:-1]

    def other_resolution(plan):
        other = _ref(inventory, LEFT, OTHER)
        resolution = next(r for r in plan["resolutions"] if r["source_ref_id"] == other)
        resolution["reason"] = "Changed."

    _refused(GROUPS_CHANGED, change=other_group)
    _refused(RESOLUTIONS_CHANGED, change=other_resolution)


def test_a_joined_group_must_take_its_label_and_materials_from_the_two_groups():
    inventory = _setup()[1]

    def foreign_label(plan):
        control = _group_of(plan, inventory, LEFT, "mcu_control")
        group = next(g for g in plan["groups"] if g["group_id"] == control)
        group["label_ref"] = _ref(inventory, LEFT, OTHER, "LABEL")

    def field_lost(plan):
        control = _group_of(plan, inventory, LEFT, "mcu_control")
        group = next(g for g in plan["groups"] if g["group_id"] == control)
        group["materials"] = group["materials"][:1]

    _refused(MERGED_GROUP_NOT_FROM_BOTH, change=foreign_label)
    _refused(MERGED_GROUP_NOT_FROM_BOTH, change=field_lost)


def test_a_new_disagreement_text_is_refused():
    def added(plan):
        plan["unresolved_disagreements"] = ["A new note."]

    _refused(BINDINGS_CHANGED, change=added)


# ---- the step ----------------------------------------------------------------------


class PairsLLM(ReferenceLLM):
    """Answers the first plan with the identity plan and the re-ask with ``pairs``."""

    def __init__(self, pairs=None, plan_factory=identity_reference_plan, mode=None):
        super().__init__(plan_factory=plan_factory)
        self.pairs = pairs
        self.plan_calls = []
        self.mode = mode  # "failure" (provider failure) or "unreadable" on the re-ask

    async def generate_structured(self, *, task, schema, context, config):
        blocks = {b.label: b.text for b in context}
        if task == "plan_mcu_reconciliation":
            self.plan_calls.append((config.metadata["prompt_version"], blocks))
            if "named_pairs" in blocks:
                from novelty_harness.mcu.plan_pairs import NamedPairV1

                named = tuple(
                    NamedPairV1.model_validate(p) for p in json.loads(blocks["named_pairs"])
                )
                data = json.loads(blocks["accepted_plan"])
                if self.mode == "failure":
                    result = self.result({})
                    from novelty_harness.domain.enums import TraceStatus

                    call = result.call.model_copy(update={"status": TraceStatus.FAILURE})
                    return result.model_copy(update={"call": call})
                if self.mode == "unreadable":
                    self.responses[task] = {"prompt_version": PLAN_PAIRS_VERSION}
                    return await super(ReferenceLLM, self).generate_structured(
                        task=task, schema=schema, context=context, config=config
                    )
                self.responses[task] = {
                    "prompt_version": PLAN_PAIRS_VERSION,
                    **_answer(data, named, **(self.pairs or {})).model_dump(mode="json"),
                }
                return await super(ReferenceLLM, self).generate_structured(
                    task=task, schema=schema, context=context, config=config
                )
        return await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )


async def _reconcile(provider, **rule):
    from novelty_harness.mcu.reference_critic import reconcile_reference_decompositions

    idea, left, right = reference_inputs()
    names = []
    result = await reconcile_reference_decompositions(
        idea,
        left,
        right,
        CONTAINED,
        runner=SemanticRunner(provider),
        on_artifact=lambda name, value: names.append((name, value)),
        **rule,
    )
    return result, names


@pytest.mark.asyncio
async def test_off_no_re_ask_is_made():
    provider = PairsLLM()
    result, names = await _reconcile(provider)
    assert len(provider.plan_calls) == 1
    assert PLAN_PAIRS_ARTIFACT not in [n for n, _ in names]
    assert len(result.source_audits) == 2


@pytest.mark.asyncio
async def test_on_with_no_pair_to_name_no_call_and_no_record():
    off, off_names = await _reconcile(PairsLLM(plan_factory=merged_fixture_plan))
    provider = PairsLLM(plan_factory=merged_fixture_plan)
    on, names = await _reconcile(provider, plan_pairs=True)
    assert len(provider.plan_calls) == 1
    assert [n for n, _ in names] == [n for n, _ in off_names]
    assert on.mcus == off.mcus


@pytest.mark.asyncio
async def test_on_one_re_ask_names_the_pair_and_a_one_group_answer_joins_them():
    off, _ = await _reconcile(PairsLLM())
    provider = PairsLLM()
    on, names = await _reconcile(provider, plan_pairs=True)
    assert [v for v, _ in provider.plan_calls] == ["mcu-reference-plan-v3", PLAN_PAIRS_VERSION]
    blocks = provider.plan_calls[1][1]
    named = json.loads(blocks["named_pairs"])
    assert [(p["left_mcu_id"], p["right_mcu_id"]) for p in named] == [
        ("mcu_control", "mcu_control")
    ]
    assert len(on.mcus) == len(off.mcus) - 1
    record = dict(names)[PLAN_PAIRS_ARTIFACT]
    assert record.outcome == "ACCEPTED" and record.decisions[0].decision == "ONE_GROUP"
    labels = [n for n, _ in names]
    assert labels.count("mcu_reconciliation_plan_v1.json") == 1
    assert "mcu_reconciliation_plan_v1.before-pairs.json" in labels
    assert len(on.source_audits) == 3


@pytest.mark.asyncio
async def test_on_a_refused_answer_leaves_the_first_plan_and_is_recorded():
    off, off_names = await _reconcile(PairsLLM())
    provider = PairsLLM(pairs={"reason": "DIFFERENT_ROLE_IN_THE_IDEA"})
    on, names = await _reconcile(provider, plan_pairs=True)
    record = dict(names)[PLAN_PAIRS_ARTIFACT]
    assert record.outcome == "ANSWER_REFUSED" and record.refusal == REASON_NOT_FOR_DECISION
    assert on.mcus == off.mcus
    assert (
        dict(names)["mcu_reconciliation_plan_v1.json"]
        == dict(off_names)["mcu_reconciliation_plan_v1.json"]
    )
    assert "mcu_reconciliation_plan_v1.before-pairs.json" not in [n for n, _ in names]


def test_the_rule_is_known_everywhere_and_needs_call_confirmed_v2():
    from novelty_harness.adjudication.disagreement_scope import (
        PLAN_NAMED_SUBSUMES,
        VERDICT_RULES,
        DisagreementScope,
    )
    from novelty_harness.intake.pipeline import UnderstandingComponents
    from novelty_harness.mcu.plan_pairs import RULE
    from novelty_harness.web.config import AlphaSettings
    from scripts import live_smoke
    from tests.unit.web.test_live_smoke_kit import SECRETS

    assert PLAN_NAMED_SUBSUMES == RULE and RULE in VERDICT_RULES
    assert live_smoke.VERDICT_RULES == VERDICT_RULES
    assert live_smoke._rules_conflict([RULE])
    assert not live_smoke._rules_conflict([RULE, "call-confirmed-v2"])
    DisagreementScope(graph_digest="0" * 64, items=(), rules=(RULE,))
    with pytest.raises(ValueError, match="reference profile"):
        UnderstandingComponents(None, plan_pairs=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="call-confirmed-v2"):
        UnderstandingComponents(
            None,  # type: ignore[arg-type]
            reconciliation_profile="mcu-reference-plan-v1",
            plan_pairs=True,
        )
    base = {
        **SECRETS,
        "_env_file": None,
        "execution_profile": "private-alpha-reference-batch-v1",
        "live_smoke_run": True,
        "decomposition_scope": "part-scope-v3",
        "max_targets": 8,
        "disagreement_scope": "scoped-v1",
    }
    with pytest.raises(ValueError, match="research verdict rules"):
        AlphaSettings(**base, verdict_rules=RULE)
    AlphaSettings(**base, verdict_rules=f"{RULE},call-confirmed-v2")


@pytest.mark.asyncio
async def test_a_provider_failure_on_the_re_ask_ends_the_step_as_on_every_step():
    # Review H1: only an unreadable answer leaves the first plan standing.
    from novelty_harness.mcu.reference_critic import reconcile_reference_decompositions
    from novelty_harness.runtime.semantic.structured import SemanticOutputValidationError

    idea, left, right = reference_inputs()
    names, values = [], []
    with pytest.raises(SemanticOutputValidationError) as caught:
        await reconcile_reference_decompositions(
            idea,
            left,
            right,
            CONTAINED,
            runner=SemanticRunner(PairsLLM(mode="failure")),
            on_artifact=lambda name, value: (names.append(name), values.append(value)),
            plan_pairs=True,
        )
    assert caught.value.audit.validation_state == "PROVIDER_FAILURE"
    record = values[names.index(PLAN_PAIRS_ARTIFACT)]
    assert record.outcome == "PROVIDER_FAILURE" and len(record.named) == 1
    assert record.decisions == ()
    # the first plan and its construction are still left, as with the rule off
    assert names.count("mcu_reconciliation_plan_v1.json") == 1
    assert names.count("mcu_reconciliation_construction_v1.json") == 1
    # the Mac's read A10-F1: the record says the re-ask was made and what was named
    assert names.count(PLAN_PAIRS_ARTIFACT) == 1


@pytest.mark.asyncio
async def test_an_unreadable_answer_leaves_the_first_plan_and_is_recorded():
    off, _ = await _reconcile(PairsLLM())
    on, names = await _reconcile(PairsLLM(mode="unreadable"), plan_pairs=True)
    assert dict(names)[PLAN_PAIRS_ARTIFACT].outcome == "ANSWER_UNREADABLE"
    assert on.mcus == off.mcus


def test_model_written_group_ids_are_shown_in_their_shown_form_only():
    # Review H2.
    from novelty_harness.mcu.plan_pairs import pairs_context

    _, inventory, plan, data = _setup()
    named = named_pairs(CONTAINED, inventory, plan)
    loud = "Group " + "x" * 60
    renamed = json.loads(json.dumps(data).replace(named[0].left_group_id, loud))
    plan = ReconciliationPlanV1.model_validate(renamed)
    (pair,) = named_pairs(CONTAINED, inventory, plan)
    assert pair.left_group_id == loud  # kept for the check
    blocks = {b.label: b for b in pairs_context((), plan, (pair,))}
    shown = json.loads(blocks["named_pairs"].text)[0]
    assert shown["left_group_id"] == "(id not shown)" and loud not in blocks["named_pairs"].text
    assert not blocks["accepted_plan"].trusted_instruction
    assert not blocks["named_pairs"].trusted_instruction


def test_a_reordered_plan_is_refused():
    # Review M3: the order makes the targets' order.
    from novelty_harness.mcu.plan_pairs import ORDER_CHANGED

    def reverse(plan):
        plan["groups"] = plan["groups"][::-1]

    def reverse_resolutions(plan):
        plan["resolutions"] = plan["resolutions"][::-1]

    _refused(ORDER_CHANGED, decision="KEPT_APART", change=reverse)
    _refused(ORDER_CHANGED, decision="KEPT_APART", change=reverse_resolutions)


def test_a_part_with_an_overlapping_sibling_is_not_named():
    # Review L3: a part that shares with another part is left alone.
    _, inventory, plan, _ = _setup()
    alignment = _alignment(
        _pair("mcu_control", "mcu_control", "RIGHT_SUBSUMES_LEFT"),
        _pair("mcu_control", OTHER, "OVERLAPPING", confirmed=False),
    )
    assert named_pairs(alignment, inventory, plan) == ()


@pytest.mark.asyncio
async def test_with_the_rule_a_plan_refused_for_good_keeps_its_artifact():
    # Review M1: the held final proposal is still emitted when the step fails.
    def foreign(inventory):
        data = identity_reference_plan(inventory)
        data["inventory_id"] = "foreign"
        return data

    for rule in ({}, {"plan_pairs": True}):
        names = []
        from novelty_harness.mcu.reference_critic import reconcile_reference_decompositions

        idea, left, right = reference_inputs()
        with pytest.raises(ValueError):
            await reconcile_reference_decompositions(
                idea,
                left,
                right,
                CONTAINED,
                runner=SemanticRunner(PairsLLM(plan_factory=foreign)),
                on_artifact=lambda name, _: names.append(name),
                **rule,
            )
        assert "mcu_reconciliation_plan_v1.json" in names, rule


@pytest.mark.parametrize("settled", [None, "DISTINCT", "SEPARATE_PARTS_SHARED_TEXT"])
def test_a_part_with_an_unresolved_pair_is_not_named(settled):
    # The Mac's read A10-F3: an unsettled pair keeps the part out; settled ones do not.
    _, inventory, plan, _ = _setup()
    alignment = _alignment(
        _pair("mcu_control", "mcu_control", "RIGHT_SUBSUMES_LEFT"),
        _pair(OTHER, "mcu_control", settled or "UNRESOLVED", confirmed=False),
    )
    assert len(named_pairs(alignment, inventory, plan)) == (0 if settled is None else 1)


def test_a_joined_group_records_the_wording_it_does_not_carry():
    # The Mac's read A10-F2: recorded beside the joined group; the check is unchanged.
    from novelty_harness.mcu.plan_pairs import not_carried

    idea, inventory, plan, data = _setup()
    named = named_pairs(CONTAINED, inventory, plan)
    answer = _answer(data, named)
    check_pairs(idea, inventory, plan, answer, named)
    (kept,) = [
        g
        for g in answer.plan.groups
        if g.group_id in (named[0].left_group_id, named[0].right_group_id)
    ]
    dropped = {
        m.model_dump_json()
        for g in plan.groups
        if g.group_id in (named[0].left_group_id, named[0].right_group_id)
        for m in g.materials
    } - {m.model_dump_json() for m in kept.materials}
    assert dropped  # the right group's own wording
    found = not_carried(plan, answer.plan, named)
    assert {m.model_dump_json() for n in found for m in n.materials} == dropped
    assert all(n.group_id == kept.group_id for n in found)
    kept_apart = _answer(data, named, "KEPT_APART")
    assert not_carried(plan, kept_apart.plan, named) == ()
