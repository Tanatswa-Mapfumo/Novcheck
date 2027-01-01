"""The first k searches of a part. Every idea, work and id here is made up."""

import json
import shutil

import httpx
import pytest

from scripts import deep_search_first_k as script
from scripts import deep_search_measures as base
from tests.unit.test_deep_search_measures import NAMES, Service, args, fetch, work

__all__ = ("args",)  # the fixture
WORDS = "kettle lid base whistles glows"


def four_queries(args, parts=2):
    """The same made-up test with four queries a part."""
    for name in NAMES:
        folder = args.test_dir / "first" / name
        rows = [[f"P{p}", "Lid", f"A kettle lid {name} {p}"] for p in range(1, parts + 1)]
        (folder / "parts.json").write_text(json.dumps(rows))
        intents = [
            {"mcu_id": f"mcu_{name}_P{p}", "text": f"first kettle {name} P{p} {n}"}
            for n in range(4)
            for p in range(1, parts + 1)
        ]
        (folder / "plan.json").write_text(json.dumps({"intents": intents}))


def service(where):
    """``where``: query number to (place, known work) for part 1 of D04."""

    def answer(params):
        text = params.get("search") or params["search.semantic"]
        rows = [work(7000 + hash_of(text) * 200 + n, text="filler") for n in range(6)]
        if text.startswith("first kettle D04 P1 ") and (found := where.get(int(text[-1]))):
            place, number = found
            rows.insert(place - 1, work(number, text=WORDS))
        return rows

    return Service(answer)


def hash_of(text):
    return sum(ord(c) * (n + 1) for n, c in enumerate(text))


def test_each_k_reads_the_first_k_queries_only(args) -> None:
    four_queries(args)
    fetch(args, service({1: (2, 11), 3: (5, 12)}))
    said = script.measure(args)
    rows = said["ideas"]["D04"]["k"]
    assert [rows[str(k)][script.ONE] for k in range(5)] == [None, [], ["w11"], ["w11"], ["w11"]]
    both = ["w11", "w12"]
    assert [rows[str(k)][script.TWO] for k in range(5)] == [None, [], ["w11"], ["w11"], both]
    assert [rows[str(k)][script.THREE] for k in range(5)] == [[], [], ["w11"], ["w11"], both]
    assert said["all_ideas_for_k_0_to_4"] == {
        script.ONE: [None, 0, 1, 1, 1],
        script.TWO: [None, 0, 1, 1, 2],
        script.THREE: [0, 0, 1, 1, 2],
    }
    assert (said["known_works"], said["k_to_try"]) == (6, 2)


def test_a_merged_work_one_without_text_and_the_third_place(args, monkeypatch) -> None:
    monkeypatch.setattr(base, "KNOWN_WORKS", 8)
    four_queries(args)
    gold = json.loads((args.gold / "GOLD.json").read_text())
    gold["ideas"][0]["sources"] = ["W11", "W12", "W13", "W14"]
    (args.gold / "GOLD.json").write_text(json.dumps(gold))

    def answer(params):
        text = params.get("search") or params["search.semantic"]
        rows = [work(8000 + n, text="filler") for n in range(6)]
        if text == "first kettle D04 P1 0":  # W88: two listed works that are one by now
            rows[2], rows[3] = work(88, text=WORDS), work(13, text="")
            rows[4] = work(14, text=WORDS)
        return rows

    def by_id(number):
        if number in (11, 12):
            return httpx.Response(301, headers={"location": "https://api.openalex.org/works/W88"})
        return work(number)

    assert fetch(args, Service(answer, by_id))["left"] == 0
    row = script.measure(args)["ideas"]["D04"]["k"]["1"]
    assert row[script.ONE] == ["w11"]  # the third place; the fourth and fifth are too deep
    assert row[script.TWO] == ["w11", "w13", "w14"]
    assert row[script.THREE] == ["w11", "w14"]


def test_the_largest_k_is_the_design_of_the_first_script(args) -> None:
    four_queries(args)
    fetch(args, service({0: (1, 11), 3: (6, 12)}))
    design = base.measure(args)["ideas"]
    for name, row in script.measure(args)["ideas"].items():
        arm = design[name]["2 and 4, the design"]
        assert row["k"]["4"][script.THREE] == arm["known_kept"]
        assert row["k"]["4"]["searches_of_the_design"] == arm["requests"] == 10


def test_a_25th_search_is_let_in_and_said(args) -> None:
    four_queries(args, parts=5)
    fetch(args, Service())
    for row in script.measure(args)["ideas"].values():
        searches = [row["k"][str(k)]["searches_of_the_design"] for k in range(5)]
        assert searches == [5, 10, 15, 20, 25]
        assert [row["k"][str(k)]["above_the_limit_of_24"] for k in range(5)] == [False] * 4 + [True]


@pytest.mark.parametrize(
    ("kept", "k"),
    [
        ([0, 0, 0, 0, 0], 2),
        ([9, 9, 3, 4, 5], 3),
        ([0, 2, 4, 5, 5], 2),
        ([0, 0, 0, 0, 2], 4),
        ([0, 0, 6, 0, 5], 2),
    ],
)
def test_the_choice(kept, k) -> None:
    assert script.choose(kept) == k


def test_it_waits_for_what_the_design_needs_and_for_no_more(args) -> None:
    four_queries(args)
    office = service({})
    later = fetch(args, office)
    assert later["left"] == 0
    for q in base.needed(base.read_ideas(args, args.out)).items():
        request, kind = q
        file = args.out / "answers" / f"{request.name}.json.gz"
        away = file.with_suffix(".away")
        shutil.move(file, away)
        said = script.measure(args)
        assert (said["k_to_try"] is None) == (kind != base.FOLLOW_UP), kind
        shutil.move(away, file)


def test_it_sends_and_writes_nothing_and_prints_ids_and_counts(args, capsys) -> None:
    four_queries(args)
    office = service({1: (2, 11)})
    fetch(args, office)
    sent = len(office.sent)
    before = {p: p.read_bytes() for p in args.out.rglob("*") if p.is_file()}
    given = ["--test-dir", str(args.test_dir), "--gold", str(args.gold), "--out", str(args.out)]
    assert script.main(given) == 0
    said = capsys.readouterr().out
    assert len(office.sent) == sent
    assert {p: p.read_bytes() for p in args.out.rglob("*") if p.is_file()} == before
    assert not any(w in said.casefold() for w in ("kettle", "plain title", "filler", "whistles"))
    next((args.out / "answers").iterdir()).unlink()
    assert script.main(given) == 3


def test_the_rules_are_the_ones_in_the_document() -> None:
    text = (base.ROOT / "docs/evaluation/first-k-searches.md").read_text()
    assert "For k = 0, 1, 2, 3, 4" in text and script.MOST == 4
    assert f"first {script.TOP} results" in text and base.DEPTH == 100
    assert "smallest k, at least 2, that keeps at most one known work fewer than k = 4" in text
    assert (script.LEAST, script.MAY_LOSE) == (2, 1)
