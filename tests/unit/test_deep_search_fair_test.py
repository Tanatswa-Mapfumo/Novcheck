"""The fair test of deep search. Every idea, work, query and id here is made up."""

import argparse
import asyncio
import hashlib
import json
import subprocess

import httpx
import pytest

from scripts import deep_search_fair_test as script
from scripts import deep_search_measures as base
from tests.unit.test_deep_search_measures import Service, work

REAL_CHECK = script.same_code
SMALL = {"1", "2", "3", "4", "5"}


def number_of(text):
    return int(hashlib.sha256(text.encode()).hexdigest()[:6], 16) * 1000


def fillers(text, count=60):
    return [work(number_of(text) + n, text=f"filler {n}") for n in range(1, count + 1)]


class OpenAlex(Service):
    """Ranks as OpenAlex would: a page is a cut of one list. ``found`` puts works into lists:
    {query text: [(place, row), ...]}."""

    def __init__(self, found=None, *, changed=(), by_id=lambda number: work(number), long=300):
        super().__init__(by_id=by_id)
        self.found, self.changed, self.long = found or {}, changed, long

    def __call__(self, request):
        params = dict(request.url.params)
        if request.url.path != "/works":
            return super().__call__(request)
        self.sent.append(request)
        if (n := len(self.sent)) in self.broken:
            return self.broken[n]
        text = params.get("search") or params.get("search.semantic") or params["filter"]
        rows = fillers(text, 50 if "search.semantic" in params else self.long)
        for place, row in self.found.get(text, ()):
            rows.insert(place - 1, row)
        start = 0 if params.get("cursor", "*") == "*" else int(params["cursor"])
        size = int(params["per_page"])
        page = rows[start : start + size]
        if text in self.changed and size < 50:  # a small page in another order
            page = page[::-1]
        meta = {
            "count": len(rows),
            "next_cursor": str(start + size) if start + size < len(rows) else None,
        }
        return httpx.Response(200, json={"meta": meta, "results": page})


@pytest.fixture
def args(tmp_path, monkeypatch):
    monkeypatch.setattr(script, "same_code", lambda: None)
    gold = tmp_path / "gold"
    gold.mkdir()
    rows = [
        {
            "idea": n,
            "cutoff": "2022-06-30",
            "sources": [f"W{k}{n}" for n in range(1, 7 if k == 5 else 6)],
        }
        for k, n in enumerate(script.IDEAS, 1)
    ]
    (gold / "GOLD.json").write_text(json.dumps({"ideas": rows}))
    parts = [
        {"name": f"Lid {p}", "statement": f"A kettle lid of kind {p} that whistles"}
        for p in range(1, 6)
    ]
    for name in script.IDEAS:
        (gold / f"exclude-{name}.txt").write_text("W999\n")
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"ideas": {n: {"parts": parts} for n in script.IDEAS}}))
    queries = {
        n: {f"P{p}": [f"kettle {n} P{p} {q}" for q in range(4)] for p in range(1, 6)}
        for n in script.IDEAS
    }
    (tmp_path / "queries.json").write_text(json.dumps(queries))
    (tmp_path / ".novelty-harness" / "yardstick").mkdir(parents=True)
    return argparse.Namespace(
        labels=labels,
        labels_sha256=hashlib.sha256(labels.read_bytes()).hexdigest(),
        gold=gold,
        queries=tmp_path / "queries.json",
        out=tmp_path / ".novelty-harness" / "yardstick" / "fair",
        credentials=None,
        k=2,
    )


def fetch(args, service):
    return script.fetch(args, transport=httpx.MockTransport(service), sleep=lambda _s: None)


def same_again(args):
    return json.loads(json.dumps(script.arms(script.fixed(args)[0])))


def measure(args):
    return script.measure(args, second=same_again)


def rewrite(args, change):
    queries = json.loads(args.queries.read_text())
    change(queries)
    args.queries.write_text(json.dumps(queries))


def test_both_arms_read_one_set_of_answers(args) -> None:
    # Found at place 2 by both; at place 9 by deep search alone; and by meaning alone.
    service = OpenAlex(
        {
            "kettle D01 P1 0": [(2, work(11, text="kettle lid whistles"))],
            "kettle D01 P2 0": [(9, both := work(12, text="kettle lid whistles kind"))],
            "kettle D01 P2 1": [(9, both)],
            "A kettle lid of kind 1 that whistles": [(1, work(21, text="kettle lid whistles"))],
        }
    )
    script.fix(args)
    said = fetch(args, service)
    assert said["left"] == 0 and said["small_pages_differ"] == []
    words = [r for r in service.sent if r.url.params.get("search")]
    # 100 queries once with the large page and one an idea with the small one.
    assert len(words) == 105
    assert sum(r.url.params["per_page"] in SMALL for r in words) == 5
    sent = len(service.sent)
    assert fetch(args, service)["left"] == 0 and len(service.sent) == sent  # nothing twice
    found = measure(args)
    d01, d02 = found["ideas"]["D01"], found["ideas"]["D02"]
    assert d01["today"]["known_kept"] == ["w11"] and d01["today"]["documents"] <= 36
    assert d01["deep"]["known_kept"] == ["w11", "w12"]
    assert d01["deep"]["requests"] == 24
    assert d02["today"]["known_kept"] == [] and d02["deep"]["known_kept"] == ["w21"]
    assert d01["best_place"]["w12"] == {"by meaning": None, "by words": 9}
    assert d02["best_place"]["w21"] == {"by meaning": 1, "by words": None}
    assert found["marks"]["3"] == found["marks"]["4"] == "PASS"
    assert found["kept_today_and_deep"] == [1, 3] and found["marks"]["1"] == "CANNOT TELL"
    assert found["B1"] == "DOES NOT HOLD"


def test_todays_arm_is_the_run_on_small_pages(args) -> None:
    """With pages that fit, sending its own requests gives today's arm the same documents."""
    found = {"kettle D03 P4 1": [(3, work(31, text="kettle lid"))]}
    script.fix(args)
    fetch(args, OpenAlex(found))
    inputs, _ = script.fixed(args)
    shared = script.arms(inputs)
    idea = inputs.ideas[2]
    live = OpenAlex(found)

    class Direct(script.Saved):
        async def handle_async_request(self, request):
            self.asked += 1
            answer = live(request)
            for row in answer.json().get("results", []):
                self.rows.setdefault(script.normalize_source_id(row["id"]), row)
            return answer

    arm = asyncio.run(script.play(inputs, idea, Direct(inputs.out, {}, False)))
    assert [w.id for w in arm.kept] == shared["D03"]["today"]["documents"]
    assert {p: [w.id for w in rows] for p, rows in arm.best.items()} == shared["D03"]["today"][
        "compared"
    ]
    assert arm.requests == shared["D03"]["today"]["requests"]
    assert all(len(rows) == 3 for rows in arm.best.values())


def test_a_small_page_in_another_order_gives_todays_arm_its_own_requests(args) -> None:
    script.fix(args)
    inputs, _ = script.fixed(args)
    text = dict(script.checked_queries(inputs.ideas)["D05"].params)["search"]
    service = OpenAlex(changed={text})
    said = fetch(args, service)
    assert said["small_pages_differ"] == ["D05"]
    found = measure(args)
    for name, row in found["ideas"].items():
        assert row["answers_not_from_a_large_page"] == row["today"]["requests"] <= 24
        # The page check of an idea is one of its requests already.
        assert said["sent_for_todays_arm"][name] >= row["today"]["requests"] - 1


def test_an_empty_place_stays_empty_in_both_arms(args) -> None:
    def empty(queries):
        queries["D01"]["P1"][1] = None

    rewrite(args, empty)
    assert script.check(args) == {"queries": 100, "empty_places": 1, "refused": {}}
    script.fix(args)
    service = OpenAlex()
    fetch(args, service)
    assert sum("search" in r.url.params for r in service.sent) == 99 + 5
    inputs, _ = script.fixed(args)
    chosen = base.in_turn(inputs.ideas[0], with_meaning=True)
    assert len(chosen["P1"]) == 4 and sum(map(len, chosen.values())) == 24
    _, plan = script.plan_of(inputs.ideas[0], inputs.parts["D01"], inputs.queries["D01"])
    first = [i.query_family.value for i in plan.intents if i.mcu_id == "mcu_D01_P1"]
    assert len(plan.intents) == 19 and len(first) == 3
    assert measure(args)["marks"]["3"] == "PASS"


def test_what_the_run_refuses_is_named_by_its_place(args) -> None:
    def spoil(queries):
        queries["D02"]["P3"][0] = "kettle AND lid"
        queries["D05"]["P1"][3] = "Kettle  D05 p1 0"

    rewrite(args, spoil)
    assert script.check(args)["refused"] == {
        "D02 P3 1": "boolean_or_proximity",
        "D05 P1 4": "the same query twice in this part",
    }
    with pytest.raises(script.Refused, match="refuse a query"):
        script.fix(args)


def test_nothing_is_sent_before_the_inputs_are_fixed_or_after_they_changed(args) -> None:
    service = OpenAlex()
    with pytest.raises(script.Refused, match="run the step fix"):
        fetch(args, service)
    script.fix(args)
    args.k = 3
    with pytest.raises(script.Refused, match="another k"):
        script.fix(args)
    rewrite(args, lambda q: q["D01"]["P1"].__setitem__(0, "another kettle"))
    for step in (lambda: fetch(args, service), lambda: measure(args)):
        with pytest.raises(script.Refused, match="changed since"):
            step()
    assert service.sent == []


def test_a_missing_answer_is_no_result(args) -> None:
    script.fix(args)
    service = OpenAlex()
    service.broken[40] = httpx.Response(429, json={"reason": "daily_budget"})
    said = fetch(args, service)
    assert said["left"] > 0 and said["stopped"] == "429 daily_budget"
    assert measure(args)["mark_1"] is None
    assert fetch(args, service)["left"] == 0  # goes on where it stopped
    assert measure(args)["marks"]["1"] == "FAILED"


def test_known_works_that_cannot_be_kept_are_listed(args) -> None:
    def by_id(number):
        if number == 11:
            return httpx.Response(404)
        return (
            work(number, text="" if number == 12 else "text", day="2023-01-01")
            if (number in (12, 21))
            else work(number)
        )

    script.fix(args)
    fetch(args, OpenAlex(by_id=by_id))
    found = measure(args)
    assert found["ideas"]["D01"]["cannot_be_kept"] == {"w11": "NOT_HELD", "w12": "AFTER_CUTOFF"}
    assert found["ideas"]["D02"]["cannot_be_kept"] == {"w21": "AFTER_CUTOFF"}
    assert found["known_works_that_can_be_kept"] == 23


def test_todays_arm_as_a_run_plays_it(args) -> None:
    """Fixed numbers, so that no setting of the arm can change unseen."""
    late, out = work(31, day="2022-07-01"), work(999)
    twice = work(32, text="seen twice")
    script.fix(args)
    service = OpenAlex(
        {
            "kettle D01 P1 0": [(1, late), (2, out), (3, twice)],
            "kettle D01 P1 1": [(1, twice)],
        }
    )
    fetch(args, service)
    rows = script.arms(script.fixed(args)[0])
    d02 = rows["D02"]["today"]
    assert (d02["requests"], len(d02["documents"])) == (12, 36)  # twelve pages of three
    d01 = rows["D01"]["today"]
    assert not {"w31", "w999"} & set(d01["documents"]) and d01["not_allowed"] == []
    assert d01["compared"]["P1"][0] == "w32"  # found by two queries, so first of its part
    lists = [fillers(f"kettle D02 P3 {q}", 3) for q in range(2)]
    first, second = ([base.normalize_source_id(rows[n]["id"]) for rows in lists] for n in (0, 1))
    found = d02["compared"]["P3"]  # the best place counts: both first ones, then a second
    assert sorted(found[:2]) == sorted(first) and found[2] in second and len(found) == 3


def test_todays_arm_goes_on_after_short_answers(args) -> None:
    script.fix(args)
    service = OpenAlex(long=1)
    said = fetch(args, service)
    assert all(n >= 1 for n in said["sent_for_todays_arm"].values())
    assert set(said["sent_for_todays_arm"]) == set(script.IDEAS)
    row = script.arms(script.fixed(args)[0])["D01"]["today"]
    assert row["requests"] > 20 and len(row["documents"]) > 20
    texts = {r.url.params.get("search.semantic", "") for r in service.sent}
    assert any(t.startswith("kettle D01") for t in texts)  # its own search by meaning


def test_how_a_known_work_is_recognised(args) -> None:
    def by_id(number):
        if number in (11, 12):  # two listed works that OpenAlex has merged into W88
            return httpx.Response(301, headers={"location": "https://api.openalex.org/works/W88"})
        return work(number, doi="https://doi.org/10.5555/abc" if number == 13 else None)

    script.fix(args)
    service = OpenAlex(
        {
            "kettle D01 P1 0": [(1, work(88)), (2, work(14, text=""))],
            "kettle D01 P2 0": [(1, work(77, doi="https://doi.org/10.5555/abc"))],
        },
        by_id=by_id,
    )
    fetch(args, service)
    row = script.arms(script.fixed(args)[0])["D01"]
    assert row["today"]["known_kept"] == ["w11", "w13"]  # W14 came without an abstract
    assert "w14" in row["today"]["documents"]
    assert row["cannot_be_kept"] == {"w12": "SAME_AS_w11"}


def test_an_excluded_known_work_is_listed_and_stays_in_the_number(args) -> None:
    (args.gold / "exclude-D01.txt").write_text("W11\n")
    script.fix(args)
    fetch(args, OpenAlex({"kettle D01 P1 0": [(1, work(11))]}))
    found = measure(args)
    assert found["ideas"]["D01"]["cannot_be_kept"] == {"w11": "EXCLUDED"}
    assert (found["known_works"], found["known_works_that_can_be_kept"]) == (26, 25)
    assert found["ideas"]["D01"]["deep"]["known_kept"] == []


def test_the_deep_arm_is_the_pinned_ranking(args) -> None:
    script.fix(args)
    text = "kettle lid whistles kind"
    found = {f"kettle D01 P1 {q}": [(1, work(10 + q + 1, text=text))] for q in range(4)}
    fetch(args, OpenAlex(found))
    inputs, _ = script.fixed(args)
    idea = inputs.ideas[0]
    rows = script.arms(inputs)["D01"]
    chosen = base.in_turn(idea, with_meaning=True)
    lists = {r: base.results(inputs.out, r, idea) for part in chosen.values() for r in part}
    orders = [base.orders_of(p, [lists[r] for r in chosen[p.name]])[0] for p in idea.parts]
    kept = [w.id for w in base.keep(orders)]
    assert rows["deep"]["documents"] == kept and len(kept) == 36
    for part, order in zip(idea.parts, orders, strict=True):
        assert rows["deep"]["compared"][part.name] == [w.id for w in order if w.id in kept][:3]
    # k = n reads the first n searches by words and the one by meaning.
    for n in range(5):
        assert rows["k"][str(n)]["known_kept"] == [f"w1{q + 1}" for q in range(n)]
        assert rows["k"][str(n)]["requests"] == 5 + 5 * n


def test_only_kept_documents_are_compared(args) -> None:
    """A part's best that went to no place among the 36 cannot be compared."""
    script.fix(args)
    fetch(args, OpenAlex())
    inputs, _ = script.fixed(args)
    arm = script.deep_arm(inputs, inputs.ideas[0], None)
    there = {w.id for w in arm.kept}
    assert all(w.id in there for rows in arm.best.values() for w in rows)
    few = pytest.MonkeyPatch()
    few.setattr(base, "MAX_KEPT", 5)
    try:
        arm = script.deep_arm(inputs, inputs.ideas[0], None)
    finally:
        few.undo()
    assert [len(rows) for rows in arm.best.values()] == [1] * 5


def made_up(today, deep, *, compared=(1, 1), requests=24, documents=36, refused=()):
    """What ``arms`` gives for two ideas with these numbers of known works."""

    def arm(kept, among):
        return {
            "known_kept": list(range(kept)),
            "known_compared": list(range(among)),
            "documents": list(range(documents)),
            "requests": requests,
            "not_allowed": list(refused),
            "answers_not_from_a_large_page": 0,
        }

    return {
        name: {
            "today": arm(today[n], compared[0]),
            "deep": arm(deep[n], compared[1]),
            "k": {str(k): arm(deep[n], compared[1]) for k in range(5)},
            "cannot_be_kept": {},
            "best_place": {},
        }
        for n, name in enumerate(("D01", "D02"))
    }


@pytest.mark.parametrize(
    ("rows", "repeat", "marks", "passed", "b1"),
    [
        (made_up([0, 0], [2, 2]), True, "PASS PASS PASS PASS", True, "HOLDS"),
        (made_up([0, 0], [1, 1]), True, "CANNOT TELL PASS PASS PASS", False, "DOES NOT HOLD"),
        (made_up([0, 0], [2, 2], compared=(2, 1)), True, "PASS FAILED PASS PASS", False, None),
        (made_up([0, 0], [2, 2], compared=(0, 0)), True, "PASS PASS PASS PASS", True, None),
        (made_up([0, 0], [2, 2], requests=25), True, "PASS PASS FAILED PASS", False, None),
        (made_up([0, 0], [2, 2], documents=37), True, "PASS PASS FAILED PASS", False, None),
        (made_up([0, 0], [2, 2], refused=["w1"]), True, "PASS PASS FAILED PASS", False, None),
        (made_up([0, 0], [2, 2]), False, "PASS PASS PASS FAILED", False, None),
    ],
)
def test_the_test_passes_only_with_all_four_marks(rows, repeat, marks, passed, b1) -> None:
    said = script.verdict(rows, {"D01": 13, "D02": 13}, k=2, repeat=repeat)
    assert " ".join(said["marks"].values()) == marks
    assert said["test_passed"] is passed and said["B1"] == (b1 or "DOES NOT HOLD")


def test_a_second_run_with_other_documents_fails_mark_4(args) -> None:
    script.fix(args)
    fetch(args, OpenAlex())

    def another(args):
        rows = same_again(args)
        rows["D08"]["deep"]["documents"].reverse()
        return rows

    assert script.measure(args, second=another)["marks"]["4"] == "FAILED"


def test_each_arm_is_held_to_the_limits() -> None:
    for arm in ("today", "deep"):
        for change in ({"requests": 25}, {"documents": [0] * 37}, {"not_allowed": ["w1"]}):
            rows = made_up([0, 0], [2, 2])
            rows["D02"][arm] |= change
            said = script.verdict(rows, {"D01": 13, "D02": 13}, k=2, repeat=True)
            assert said["marks"]["3"] == "FAILED"


def test_the_table_of_k_and_b2_in_the_result() -> None:
    rows = made_up([1, 1], [3, 3])
    for name, kept, among in (("D01", (0, 1, 1, 3, 3), (0, 1, 2, 3, 4)), ("D02", *[(1,) * 5] * 2)):
        for k in range(5):
            row = rows[name]["k"][str(k)]
            row["known_kept"], row["known_compared"] = [0] * kept[k], [0] * among[k]
    said = {k: script.verdict(rows, {"D01": 13, "D02": 13}, k=k, repeat=True) for k in (2, 3, 4)}
    assert said[2]["kept_for_k_0_to_4"] == [1, 2, 2, 4, 4]
    assert said[2]["compared_for_k_0_to_4"] == [1, 2, 3, 4, 5]
    # Fewer than the deep arm in D02, which B2 does not ask; as many as today's.
    assert [said[k]["B2"] for k in (2, 3, 4)] == ["FAILS", "HOLDS", "SAYS NOTHING"]
    assert [said[k]["B2_waits_for_a_ruling"] for k in (2, 3, 4)] == [False, True, True]


def test_a_script_changed_after_fix(args, monkeypatch) -> None:
    script.fix(args)
    fetch(args, OpenAlex())
    assert measure(args)["this_script_changed_since_fix"] is False
    now = script.scripts()
    assert len(now) == 3
    monkeypatch.setattr(script, "scripts", lambda: {**now, "deep_search_fair_test.py": "x"})
    said = measure(args)  # a repair is possible, but nothing passes by itself
    assert said["this_script_changed_since_fix"] is True and said["test_passed"] is False
    assert said["B1"] == "WAITS FOR A RULING"
    with pytest.raises(script.Refused, match="another version"):
        script.fix(args)
    for pinned in ("deep_search_measures.py", "deep_search_first_k.py"):
        monkeypatch.setattr(script, "scripts", lambda name=pinned: {**now, name: "x"})
        with pytest.raises(script.Refused, match="pinned"):
            measure(args)


def test_a_repaired_script_passes_nothing() -> None:
    rows = made_up([0, 0], [2, 2])
    said = script.verdict(rows, {"D01": 13, "D02": 13}, k=2, repeat=True, repaired=True)
    assert set(said["marks"].values()) == {"PASS"} and said["test_passed"] is False
    assert said["B1"] == said["B2"] == script.RULING


@pytest.mark.parametrize(
    ("today", "deep", "possible", "mark"),
    [
        ([0, 0], [2, 2], 12, "PASS"),
        ([0, 1], [5, 0], 12, "CANNOT TELL"),  # one idea worse off
        ([0, 0], [1, 2], 12, "CANNOT TELL"),
        ([0, 0], [1, 1], 12, "CANNOT TELL"),
        ([0, 0], [1, 0], 12, "FAILED"),
        ([1, 1], [0, 0], 12, "FAILED"),
        ([0, 0], [4, 4], 11, "CANNOT TELL"),
    ],
)
def test_mark_1(today, deep, possible, mark) -> None:
    assert script.mark_1(today, deep, possible) == mark


@pytest.mark.parametrize(
    ("kept", "k", "says"),
    [
        ([[0, 0], [1, 1], [2, 2], [2, 2], [3, 2]], 2, "HOLDS"),
        ([[0, 0], [1, 1], [2, 1], [3, 1], [3, 2]], 2, "FAILS"),
        ([[0, 0], [1, 1], [3, 0], [3, 1], [3, 1]], 2, "CANNOT TELL"),
        ([[0, 0], [1, 1], [0, 0], [3, 1], [3, 1]], 4, "SAYS NOTHING"),
    ],
)
def test_condition_b2(kept, k, says) -> None:
    assert script.condition_b2(kept, [1, 1], k) == says


def test_only_ids_and_counts_are_printed(args, monkeypatch, capsys) -> None:
    monkeypatch.setattr(script, "again", same_again)
    given = [f"--{n}={getattr(args, n)}" for n in ("labels", "gold", "out", "queries")]
    given.append(f"--labels-sha256={args.labels_sha256}")
    assert script.main(["sheets", *given]) == 0 and script.main(["check", *given]) == 0
    assert script.main(["fix", *given]) == 2  # without k
    assert script.main(["fix", *given, "--k=2"]) == 0
    fetch(args, OpenAlex())
    assert script.main(["measure", *given]) == 0
    said = capsys.readouterr().out.casefold()
    assert "kettle" not in said and "filler" not in said and "whistles" not in said
    sheet = (args.out / "for-the-reader" / "D01.json").read_text()
    assert "deep" not in sheet.casefold() and "W11" not in sheet and "D02" not in sheet


def the_named_code():
    try:
        REAL_CHECK()
    except script.Refused:
        pytest.skip("the code in src has moved on from the main the test names")


def test_the_second_run_is_a_process_under_another_hash_seed(args) -> None:
    the_named_code()  # the child looks for itself
    script.fix(args)
    fetch(args, OpenAlex({"kettle D01 P1 0": [(1, work(11))]}))
    assert script.again(args) == same_again(args)
    (args.out / "inputs.json").unlink()
    with pytest.raises(script.Refused, match="second run"):  # no silent pass
        script.again(args)


def test_another_code_than_the_named_mains_is_refused(tmp_path, monkeypatch) -> None:
    def git(*command):
        who = ("-c", "user.name=x", "-c", "user.email=x", "-c", "commit.gpgsign=false")
        subprocess.run(["git", *who, *command], cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "src").mkdir()
    code = tmp_path / "src" / "a.py"
    code.write_text("1")
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "the main")
    git("tag", "named")
    monkeypatch.setattr(script, "ROOT", tmp_path)
    monkeypatch.setattr(script, "TODAY", "named")
    (tmp_path / "other.txt").write_text("a script beside it")
    REAL_CHECK()
    code.write_text("2")
    with pytest.raises(script.Refused, match="not that of named"):
        REAL_CHECK()
    git("commit", "-qam", "changed")
    with pytest.raises(script.Refused, match="not that of named"):
        REAL_CHECK()
    monkeypatch.setattr(script, "TODAY", "unknown")
    with pytest.raises(script.Refused):
        REAL_CHECK()
