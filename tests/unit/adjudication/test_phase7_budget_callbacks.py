"""Native schedule creation precedes budget callback; no semantic call may bypass it."""

import pytest

from novelty_harness.application.phase7_roles import run_neutral_judging, run_rebuttals
from tests.unit.adjudication.test_judge import _judging_fixture, _scripted_judge


@pytest.fixture
def judging_fixture(tmp_path):
    value = _judging_fixture(tmp_path)
    try:
        yield value
    finally:
        value[1].close()


class BeforeDispatchFailure(ValueError):
    pass


@pytest.mark.asyncio
async def test_both_required_rebuttals_are_reserved_before_either_role_dispatch(judging_fixture):
    packet, repository, run, _, _, disputes, _ = judging_fixture
    calls = []
    observed = []

    class Rebuttal:
        async def propose(self, *args, **_kwargs):
            calls.append(args)
            pytest.fail("budget failure reached semantic rebuttal dispatch")

    def before_dispatch(work):
        observed.append(work)
        raise BeforeDispatchFailure("mandatory rebuttal floor rejected")

    with pytest.raises(BeforeDispatchFailure):
        await run_rebuttals(
            run.run_id,
            packet,
            disputes,
            Rebuttal(),
            Rebuttal(),
            repository,
            before_dispatch=before_dispatch,
        )
    assert calls == []
    assert len(observed) == 1 and len(observed[0]) == 2
    assert all(stage == "REBUTTAL" for stage, _, _ in observed[0])
    assert len({key for _, key, _ in observed[0]}) == 2


@pytest.mark.asyncio
async def test_reversed_order_schedule_is_reserved_before_the_first_judge_dispatch(judging_fixture):
    packet, repository, run, prosecution, _, disputes, facts = judging_fixture
    judge = _scripted_judge(packet, prosecution)
    observed = []

    def before_dispatch(work):
        observed.append(work)
        raise BeforeDispatchFailure("mandatory tail rejected")

    with pytest.raises(BeforeDispatchFailure):
        await run_neutral_judging(
            run.run_id,
            packet,
            disputes,
            facts,
            judge,
            repository,
            before_dispatch=before_dispatch,
        )
    assert judge.calls == []
    assert len(observed) == 1
    assert len(observed[0]) == 2
    assert all(stage == "JUDGE" for stage, _, _ in observed[0])
    assert len({key for _, key, _ in observed[0]}) == 2
    assert {target for _, _, targets in observed[0] for target in targets} == {
        prosecution.target_id
    }


@pytest.mark.asyncio
async def test_callback_retains_all_known_alternate_work_until_current_model_finishes(
    judging_fixture,
):
    packet, repository, run, prosecution, _, disputes, facts = judging_fixture
    judge = _scripted_judge(packet, prosecution)
    observed = []

    def before_dispatch(work):
        observed.append(work)

    result = await run_neutral_judging(
        run.run_id,
        packet,
        disputes,
        facts,
        judge,
        repository,
        before_dispatch=before_dispatch,
        future_judge_config_ids=("recorded-alternate-v1",),
    )
    assert len(result) == len(judge.calls) == 2
    assert [len(work) for work in observed] == [4, 3]
    assert len(set(observed[0]) & set(observed[1])) == 3
    assert all(stage == "JUDGE" for work in observed for stage, _, _ in work)
