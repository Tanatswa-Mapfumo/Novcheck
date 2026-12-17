"""ADR-075 rank 7: the critique re-ask names the issues at fault."""


from novelty_harness.research import critique as module
from novelty_harness.research.critique import MAX_ISSUE_TEXT, MAX_ISSUES
from novelty_harness.research.critique_faults import (
    CHECKLIST,
    DUPLICATE_IDS,
    ORDER,
    REFERENCES,
    RULE,
    TEXT_TOO_LONG,
    TOO_MANY,
    critique_faults,
)
from novelty_harness.research.models import SearchPlanIssue, SearchPlanIssueCategory
from novelty_harness.research.scope_set_aside import RESERVED_ID
from novelty_harness.runtime.semantic.fault_text import describe
from tests.fixtures.step_reask import instruction
from tests.unit.research.test_critic_set_aside import v2_plan
from tests.unit.research.test_critic_v4_bounds import critique, issue, response, warnings

SECRET = "zzmodeltextzz"


def parsed(*rows):
    return [SearchPlanIssue.model_validate(r) for r in rows]


def items(message, issues, plan, checked=tuple(SearchPlanIssueCategory), v5=False):
    return critique_faults(
        message,
        checked,
        parsed(*issues),
        plan,
        max_issues=MAX_ISSUES,
        max_text=MAX_ISSUE_TEXT,
        v5=v5,
    )


def test_every_noted_message_is_located():
    notes = {**module.CRITIC_NOTES, **module.CRITIC_NOTES_V4, **module.CRITIC_NOTES_V5}
    assert set(notes) == {
        CHECKLIST,
        TOO_MANY,
        TEXT_TOO_LONG,
        ORDER,
        REFERENCES,
        DUPLICATE_IDS,
        RESERVED_ID,
    }
    assert module.TOO_MANY_ISSUES == TOO_MANY and module.ISSUE_TEXT_TOO_LONG == TEXT_TOO_LONG
    assert module.SEVERITY_ORDER == ORDER


async def test_each_rule_names_only_the_issues_at_fault():
    plan = await v2_plan()
    query = plan.intents[0].query_id
    cats = list(SearchPlanIssueCategory)
    assert items(CHECKLIST, [], plan, checked=[*cats[1:], cats[2]]) == (
        f"checked_categories: {cats[0].value} is missing",
        f"checked_categories: {cats[2].value} is listed 2 times",
    )
    long = issue(SECRET, explanation="x" * (MAX_ISSUE_TEXT + 1))
    assert items(TEXT_TOO_LONG, [issue(), long], plan) == (
        f"issues[1].explanation: {MAX_ISSUE_TEXT + 1} characters",
    )
    order = [issue("a"), issue("b", "INFO"), issue("c", "WARNING"), issue("d")]
    assert items(ORDER, order, plan) == (
        "issues[2]: a WARNING issue after a less severe one",
        "issues[3]: a MATERIAL issue after a less severe one",
    )
    refs = [
        issue("a", query_ids=[query]),
        issue("b", mcu_id="mcu_" + SECRET, query_ids=[query, "qry_" + SECRET]),
    ]
    assert items(REFERENCES, refs, plan) == (
        "issues[1].query_ids[1]: not a query ID of the plan or plan_context",
    )
    dup = [issue(SECRET), issue("b"), issue(SECRET), issue("guard_" + SECRET)]
    assert items(DUPLICATE_IDS, dup, plan) == ("issues[2].issue_id: repeats issues[0]",)
    assert items(RESERVED_ID, [issue(), issue("contract_x")], plan, v5=True) == (
        "issues[1].issue_id: starts with the reserved prefix contract_",
    )
    assert items(RESERVED_ID, [issue("contract_x")], plan) == ()
    assert items("some other message", dup, plan) == ()
    assert items(TOO_MANY, warnings(3), plan) == (
        f"issues: 3 are listed and the cap is {MAX_ISSUES}",
    )


async def test_a_valid_answer_blames_nothing():
    plan = await v2_plan()
    ok = [issue("a"), issue("b", "WARNING", query_ids=[plan.intents[0].query_id])]
    for message in (CHECKLIST, TEXT_TOO_LONG, ORDER, REFERENCES, DUPLICATE_IDS, RESERVED_ID):
        assert items(message, ok, plan, v5=True) == ()


async def test_the_reask_names_the_issues_and_never_copies_model_text():
    first = response(issues=[issue(SECRET, "WARNING"), issue("m" + SECRET)])
    review, provider, log = await critique(
        first, response(issues=[issue("m"), issue("w", "WARNING")])
    )
    assert [r.category for r in log.records] == ["CRITIC_SEVERITY_ORDER"]
    text = instruction(provider.requests[1])
    expected = describe(("issues[1]: a MATERIAL issue after a less severe one",), RULE)
    assert expected in text
    assert SECRET not in text.split("Native rejection category")[1]
    assert "Items at fault" not in instruction(provider.requests[0])
    assert review.status == "REVISE"


async def test_a_raising_locator_keeps_the_fixed_note(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("locator failed")

    monkeypatch.setattr(module, "critique_faults", boom)
    first = response(issues=[issue("w", "WARNING"), issue("m")])
    _, provider, log = await critique(first, response(issues=[issue("m"), issue("w", "WARNING")]))
    text = instruction(provider.requests[1])
    assert module.CRITIC_NOTES_V4[ORDER][1] in text and "Items at fault" not in text
    assert [r.category for r in log.records] == ["CRITIC_SEVERITY_ORDER"]


async def test_an_unknown_mcu_id_alone_names_nothing():
    plan = await v2_plan()
    assert items(REFERENCES, [issue("a", mcu_id="mcu_" + SECRET)], plan) == ()


async def test_reference_and_duplicate_reasks_never_copy_model_ids():
    plan = await v2_plan()
    bad = issue(SECRET, query_ids=["qry_" + SECRET])
    good = issue(SECRET, query_ids=[plan.intents[0].query_id])
    _, provider, _ = await critique(response(issues=[bad]), response(issues=[good]), plan=plan)
    text = instruction(provider.requests[1])
    assert (
        describe(("issues[0].query_ids[0]: not a query ID of the plan or plan_context",), RULE)
        in text
    )
    assert SECRET not in text.split("Native rejection category")[1]
    dup = response(issues=[issue(SECRET), issue(SECRET, "WARNING")])
    fixed = response(issues=[issue(SECRET), issue("other", "WARNING")])
    _, provider, _ = await critique(dup, fixed, plan=plan)
    text = instruction(provider.requests[1])
    assert describe(("issues[1].issue_id: repeats issues[0]",), RULE) in text
    assert SECRET not in text.split("Native rejection category")[1]


async def test_first_request_bytes_are_unchanged(monkeypatch):
    reask_on = True
    first = response(issues=[issue("w", "WARNING"), issue("m")])
    retry = response(issues=[issue("m"), issue("w", "WARNING")])
    _, with_detail, _ = await critique(first, retry, reask_on=reask_on)
    original = module.run_step_reask

    async def without_detail(*args, **kwargs):
        kwargs.pop("detail", None)
        return await original(*args, **kwargs)

    monkeypatch.setattr(module, "run_step_reask", without_detail)
    _, plain, _ = await critique(first, retry, reask_on=reask_on)
    assert repr(with_detail.requests[0]) == repr(plain.requests[0])
    assert "Items at fault" in instruction(with_detail.requests[1])
    assert "Items at fault" not in instruction(plain.requests[1])
