"""ADR-145 (call-time-limit-v1): a wall-clock limit on each Phase 1 to 6 call."""

import ast
import asyncio
import gzip
import json
from pathlib import Path

import httpx
import pytest

from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.providers import deepseek
from novelty_harness.providers.deepseek import (
    CALL_TIME_LIMIT,
    CALL_TIME_LIMIT_SECONDS,
    CALL_TIME_LIMITED_TASKS,
    CALL_TIME_TIMED_ONLY_PREFIXES,
    DeepSeekProvider,
    call_time_limit_ready,
    call_time_limited,
    observation_record,
)
from novelty_harness.web.assessment import WireBudget
from tests.contract.test_deepseek_streaming import encode, events

LIMIT = 0.2


class SlowStream(httpx.AsyncByteStream):
    """A stream that keeps sending a little, well inside the 180 s read timeout, and
    never ends before the test's limit."""

    def __init__(self, body: bytes, pause: float) -> None:
        self.body, self.pause = body, pause

    async def __aiter__(self):
        for offset in range(0, len(self.body), 4):
            yield self.body[offset : offset + 4]
            await asyncio.sleep(self.pause)


def answer(pause: float = 0.0) -> httpx.Response:
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream; charset=utf-8"},
        stream=SlowStream(encode(events()), pause),
    )


async def run(
    *replies,
    task="decompose_a",
    wait=20.0,
    max_calls=5,
    limit=LIMIT,
    hooks=None,
    on_unreadable=None,
):
    sent: list[bytes] = []
    queue = list(replies)
    waits: list[float] = []
    observed: list[deepseek.DeepSeekObservation] = []

    def wire(request):
        sent.append(request.content)
        return queue.pop(0)()

    async def sleep(seconds):
        waits.append(seconds)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(wire), event_hooks={"request": hooks or []}
    ) as client:
        provider = DeepSeekProvider(
            client,
            api_key="recorded-key",
            max_calls=max_calls,
            transport_retry_wait_seconds=wait,
            sleep=sleep,
            on_observation=observed.append,
            on_unreadable=on_unreadable,
            call_time_limit_seconds=limit,
        )
        result = await provider.generate_structured(
            task=task, schema={}, context=[], config=LLMCallConfig()
        )
    return result, provider, sent, waits, observed


def slow():
    return answer(pause=0.05)  # about 90 chunks: far past LIMIT


def fast():
    return answer()


def test_the_figures_and_which_tasks_are_limited():
    assert CALL_TIME_LIMIT_SECONDS == 600.0
    assert call_time_limited("decompose_a") and call_time_limited("plan_research")
    assert not call_time_limited("phase7_judge")
    assert not call_time_limited("phase7_batch_prosecution")
    assert not call_time_limited("phase8-writer") and not call_time_limited("phase8-repair-ab12")
    assert not call_time_limited("a_task_nobody_named")  # unknown: timed, never limited
    with pytest.raises(ValueError, match="call time limit"):
        DeepSeekProvider(httpx.AsyncClient(), api_key="k", call_time_limit_seconds=0)


@pytest.mark.asyncio
async def test_a_slow_call_trips_and_nothing_of_it_is_kept():
    kept = []
    result, provider, sent, waits, observed = await run(slow, wait=None, on_unreadable=kept.append)
    assert result.call.failure_code == CALL_TIME_LIMIT and result.data == {}
    assert len(sent) == 1 and not waits and not kept
    (row,) = observed
    assert row.outcome == CALL_TIME_LIMIT
    assert row.input_tokens is None and row.output_tokens is None  # priced as unseen
    assert row.first_token_seconds is not None and row.whole_call_seconds >= LIMIT
    assert provider.unreadable_answer(row.request_hash) is None


@pytest.mark.asyncio
async def test_a_tripped_unbound_call_is_resent_once_and_counts_twice(tmp_path):
    budget = WireBudget(tmp_path / "model-attempts.jsonl", limit=5, category="model")
    result, _, sent, waits, observed = await run(slow, fast, hooks=[budget.before_request])
    assert result.call.failure_code is None and result.data == {"answer": "recorded"}
    assert len(sent) == 2 and sent[0] == sent[1] and waits == [20.0]
    assert [o.outcome for o in observed] == [CALL_TIME_LIMIT, "SUCCESS"]  # the ledger
    rows = (tmp_path / "model-attempts.jsonl").read_text().splitlines()
    assert [json.loads(r)["attempt"] for r in rows] == [1, 2]  # the cap's wire journal


@pytest.mark.asyncio
async def test_the_cap_is_checked_before_the_resend():
    result, provider, sent, _, observed = await run(slow, fast, max_calls=1)
    assert result.call.failure_code == "DEEPSEEK_CALL_BUDGET" and len(sent) == 1
    assert [o.outcome for o in observed] == [CALL_TIME_LIMIT, "DEEPSEEK_CALL_BUDGET"]


@pytest.mark.asyncio
async def test_a_second_trip_is_final():
    result, _, sent, waits, _ = await run(slow, slow, fast)
    assert result.call.failure_code == CALL_TIME_LIMIT and len(sent) == 2 and waits == [20.0]


@pytest.mark.asyncio
async def test_a_call_bound_to_a_batch_dispatch_intent_is_never_resent(monkeypatch):
    monkeypatch.setattr(deepseek, "current_dispatch_intent", lambda: object())
    result, _, sent, waits, _ = await run(slow, fast)
    assert result.call.failure_code == CALL_TIME_LIMIT and len(sent) == 1 and not waits


@pytest.mark.asyncio
async def test_phase_7_is_timed_not_limited():
    result, _, sent, _, observed = await run(slow, task="phase7_judge")
    assert result.call.failure_code is None and len(sent) == 1
    assert observed[0].whole_call_seconds >= LIMIT


@pytest.mark.asyncio
async def test_phase_8_is_timed_not_limited():
    result, _, sent, _, observed = await run(slow, task="phase8-writer-0f3a")
    assert result.call.failure_code is None and len(sent) == 1
    assert observed[0].whole_call_seconds >= LIMIT


@pytest.mark.asyncio
async def test_a_call_in_time_is_read_as_before_and_timed():
    result, _, _, _, observed = await run(fast)
    assert result.data == {"answer": "recorded"}
    row = observed[0]
    assert row.input_tokens == 25 and row.output_tokens == 8
    assert 0 <= row.first_token_seconds <= row.whole_call_seconds < LIMIT
    record = observation_record(row)
    assert {"first_token_seconds", "whole_call_seconds"} <= set(record)


@pytest.mark.asyncio
async def test_a_compressed_answer_is_read_once_decoded():
    def gzipped():
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream", "content-encoding": "gzip"},
            stream=SlowStream(gzip.compress(encode(events())), 0.0),  # as on the wire
        )

    result, _, _, _, _ = await run(gzipped)
    assert result.data == {"answer": "recorded"}


@pytest.mark.asyncio
async def test_without_the_rule_the_request_and_the_journal_row_are_as_before():
    on, _, sent_on, _, seen_on = await run(fast)
    off, _, sent_off, _, seen_off = await run(fast, limit=None)
    assert sent_on == sent_off  # no request byte changes
    assert on.data == off.data
    record = observation_record(seen_off[0])
    assert set(record) == {
        "request_hash",
        "actual_model",
        "input_tokens",
        "output_tokens",
        "outcome",
    }
    assert seen_off[0].first_token_seconds is None and seen_off[0].whole_call_seconds is None


@pytest.mark.asyncio
async def test_the_spend_stop_prices_a_tripped_call_at_its_worst_case(tmp_path):
    from scripts import live_smoke

    _, _, _, _, observed = await run(slow, fast)
    (tmp_path / "model-attempts.jsonl").write_text('{"attempt": 1}\n{"attempt": 2}\n')
    (tmp_path / "model-usage-live.jsonl").write_text(
        "".join(json.dumps(observation_record(o)) + "\n" for o in observed)
    )
    spend = live_smoke.running_spend(tmp_path, price_in=1.0, price_out=2.0, worst_call=5.0)
    assert spend["measured_cost"] == round((25 * 1.0 + 8 * 2.0) / 1_000_000, 4)
    assert spend["committed_cost_bound"] == round(5.0 + (25 + 16) / 1_000_000, 4)


@pytest.mark.asyncio
async def test_a_call_the_cap_refuses_carries_no_times():
    _, _, _, _, observed = await run(slow, fast, max_calls=1)
    assert observed[1].outcome == "DEEPSEEK_CALL_BUDGET"
    assert observed[1].first_token_seconds is None and observed[1].whole_call_seconds is None


class StalledStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b": keep-alive\r\n\r\n"
        await asyncio.sleep(0.05)
        raise httpx.ReadTimeout("stalled")


@pytest.mark.asyncio
async def test_a_timed_read_timeout_keeps_its_code_and_its_times():
    def stalled():
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=StalledStream()
        )

    result, _, _, _, observed = await run(stalled, wait=None, task="phase7_judge")
    assert result.call.failure_code == "DEEPSEEK_TIMEOUT"
    assert observed[0].first_token_seconds is not None
    assert observed[0].whole_call_seconds >= 0.05


@pytest.mark.asyncio
async def test_another_timeout_error_is_not_a_trip():
    def hook(request):
        raise TimeoutError("a lock wait, not the limit")

    with pytest.raises(TimeoutError, match="lock wait"):
        await run(fast, hooks=[hook], task="phase7_judge")
    with pytest.raises(TimeoutError, match="lock wait"):
        await run(fast, hooks=[hook])


# Every task name the code sends, found by reading the source: each SemanticTaskSpec
# name, each task_name= and each generate_structured(task=...). A literal is read as
# is, a module constant by its value, a local variable by its assignments in the same
# function, and a function parameter is a name chosen by the caller (whose own call is
# read in turn). A computed name is accepted only at a place this list knows, so a new
# task, or a name built in a new way, fails this test until its side is decided here.
_BUILT_NAMES = {
    "'decompose_' + strategy": {"decompose_a", "decompose_b"},
    "'phase8-' + configuration.role.value.lower()": {"phase8-<role>"},
    "'phase8-' + role.value.lower()": {"phase8-<role>"},
    # The Phase 7 batch names come from the method registry's task_name= literals.
    "batch_method_for(self.role, configuration.prompt_version)": {"phase7_batch_<role>"},
}
_CHOSEN_ELSEWHERE = {"spec.task_name"}  # a spec's own name, read where the spec is built


def _task_args(node: ast.Call) -> list[ast.expr]:
    called = getattr(node.func, "id", getattr(node.func, "attr", ""))
    found = [k.value for k in node.keywords if k.arg == "task_name"]
    if called == "SemanticTaskSpec" and node.args:
        found.append(node.args[0])
    if called == "generate_structured":
        found += [k.value for k in node.keywords if k.arg == "task"]
        found += node.args[:1]  # the Mac's join nit: a positional name is read too
    return found


def _names(expr, func, consts, where) -> set[str]:
    text = ast.unparse(expr)
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return {expr.value}
    if isinstance(expr, ast.JoinedStr):  # f-strings: only Phase 8's role names
        assert text.startswith("f'phase8-"), f"{where} {text}"
        return {"phase8-<role>"}
    if text in _BUILT_NAMES:
        return _BUILT_NAMES[text]
    if text in _CHOSEN_ELSEWHERE:
        return set()
    if isinstance(expr, ast.Name):
        if func is not None:
            params = {
                a.arg for a in (*func.args.posonlyargs, *func.args.args, *func.args.kwonlyargs)
            }
            found: set[str] = set()
            assigned = False
            for node in ast.walk(func):
                if not isinstance(node, ast.Assign):
                    continue
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == expr.id:
                        assigned = True
                        found |= _names(node.value, func, consts, where)
                    elif isinstance(target, ast.Tuple) and any(
                        isinstance(e, ast.Name) and e.id == expr.id for e in target.elts
                    ):
                        assigned = True
                        found |= _names(node.value, func, consts, where)
            if assigned:
                return found
            if expr.id in params:
                return set()  # the caller's name: read at the caller's own call
        if expr.id in consts:
            return {consts[expr.id]}
    raise AssertionError(f"{where} builds a task name ADR-145 has not placed: {text}")


def _sent_task_names() -> set[str]:
    root = Path(deepseek.__file__).resolve().parents[1]
    names: set[str] = set()
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text())
        consts = {
            t.id: n.value.value
            for n in tree.body
            if isinstance(n, ast.Assign)
            and isinstance(n.value, ast.Constant)
            and isinstance(n.value.value, str)
            for t in n.targets
            if isinstance(t, ast.Name)
        }
        funcs = [
            n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for arg in _task_args(node):
                func = min(
                    (f for f in funcs if f.lineno <= node.lineno <= (f.end_lineno or f.lineno)),
                    key=lambda f: (f.end_lineno or f.lineno) - f.lineno,
                    default=None,
                )
                names |= _names(arg, func, consts, f"{path}:{node.lineno}")
    names.discard("phase7_batch_<role>")  # its real names are task_name= literals
    return names


def test_the_task_scan_finds_a_new_name_however_it_is_built(tmp_path, monkeypatch):
    bad = tmp_path / "novelty_harness" / "providers"
    bad.mkdir(parents=True)
    (bad / "deepseek.py").write_text("")
    cases = [
        "async def f(p):\n    await p.generate_structured(task='new_step', schema={})\n",
        "def f():\n    task = 'new_step'\n    return SemanticTaskSpec(task, 'v', M)\n",
        "NEW = 'new_step'\ndef f():\n    return SemanticTaskSpec(NEW, 'v', M)\n",
        "async def f(p):\n    await p.generate_structured('new_step', {})\n",
    ]
    for code in cases:
        (bad.parent / "m.py").write_text(code)
        monkeypatch.setattr(deepseek, "__file__", str(bad / "deepseek.py"))
        assert "new_step" in _sent_task_names()
    (bad.parent / "m.py").write_text("def f(x):\n    return SemanticTaskSpec(x.name(), 'v', M)\n")
    with pytest.raises(AssertionError, match="has not placed"):
        _sent_task_names()


def test_every_task_the_code_sends_is_placed_on_one_side():
    names = _sent_task_names()
    timed = {n for n in names if n.startswith(CALL_TIME_TIMED_ONLY_PREFIXES)}
    limited = names - timed
    assert limited == set(CALL_TIME_LIMITED_TASKS), limited ^ set(CALL_TIME_LIMITED_TASKS)
    assert {n for n in timed if n.startswith("phase8-")} == {"phase8-<role>"}
    assert all(call_time_limited(n) for n in limited)
    assert not any(call_time_limited(n) for n in timed)
    assert {"phase7_judge", "phase7_batch_defense", "phase7_rebuttal"} <= timed


def test_the_decoder_is_checked_before_any_call(monkeypatch):
    assert call_time_limit_ready()
    DeepSeekProvider(httpx.AsyncClient(), api_key="k", call_time_limit_seconds=600.0)
    monkeypatch.delattr(httpx.Response, "_get_content_decoder")
    assert not call_time_limit_ready()
    with pytest.raises(RuntimeError, match="_get_content_decoder"):
        DeepSeekProvider(httpx.AsyncClient(), api_key="k", call_time_limit_seconds=600.0)
    DeepSeekProvider(httpx.AsyncClient(), api_key="k")  # without the rule: not needed
