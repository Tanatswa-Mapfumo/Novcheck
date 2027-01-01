"""The free measures before deep search. Every idea, work and id here is made up."""

import argparse
import gzip
import json
import os
import re
from pathlib import Path

import httpx
import pytest

from novelty_harness.research.fusion.rrf import RRF_K
from scripts import deep_search_measures as script

NAMES = ("D04", "D06", "D07")
SECRET = "made-up-key-123"


def work(number, title="Plain title", text="some text", day="2020-05-05", **more):
    words = {}
    for n, word in enumerate(text.split()):
        words.setdefault(word, []).append(n)
    return {
        "id": f"https://openalex.org/W{number}",
        "doi": None,
        "title": title,
        "publication_date": day,
        "abstract_inverted_index": words or None,
        "referenced_works": [],
        "related_works": [],
        **more,
    }


@pytest.fixture
def args(tmp_path, monkeypatch):
    monkeypatch.setattr(script, "KNOWN_WORKS", 6)
    test, gold = tmp_path / "test", tmp_path / "gold"
    gold.mkdir()
    (gold / "GOLD.json").write_text(
        json.dumps(
            {
                "ideas": [
                    {"idea": n, "cutoff": "2022-06-30", "sources": [f"W{k}1", f"W{k}2"]}
                    for k, n in enumerate(NAMES, 1)
                ]
            }
        )
    )
    for name in NAMES:
        (gold / f"exclude-{name}.txt").write_text("# drawn from\nW999\n")
        result = {"batches": [{"candidates": [{"source": {"provider_source_id": "W50"}}]}]}

        def intents(kind, name=name):
            return [
                {"mcu_id": f"mcu_{name}_{p}", "text": f"{kind} kettle {name} {p} {n}"}
                for n in range(2)
                for p in ("P1", "P2")
            ]

        files = {
            "first/plan.json": {"intents": intents("first")},
            "first/parts.json": [
                ["P1", "Lid", f"A kettle lid that whistles {name}"],
                ["P2", "Base", f"A kettle base that glows {name}"],
            ],
            "first/result.json": result,
            "paid/record.json": {"queries": intents("later")[:2]},
            "paid/result.json": result,
        }
        for path, value in files.items():
            step, file = path.split("/")
            (test / step / name).mkdir(parents=True, exist_ok=True)
            (test / step / name / file).write_text(json.dumps(value))
    (tmp_path / ".novelty-harness" / "yardstick").mkdir(parents=True)
    return argparse.Namespace(
        test_dir=test,
        gold=gold,
        out=tmp_path / ".novelty-harness" / "yardstick" / "deep",
        credentials=None,
    )


def nearest(params, rows):
    """A search by meaning always gives something."""
    return rows or ([work(4000)] if "search.semantic" in params else [])


class Service:
    """OpenAlex, made up: ``by_id``, and ``answer`` for a search."""

    def __init__(self, answer=lambda p: nearest(p, []), by_id=lambda number: work(number)):
        self.answer, self.by_id, self.sent, self.broken = answer, by_id, [], {}

    def __call__(self, request):
        assert request.url.host == "api.openalex.org"
        self.sent.append(request)
        if (n := len(self.sent)) in self.broken:
            return self.broken[n]
        if found := re.fullmatch(r"/works/W(\d+)", request.url.path):
            said = self.by_id(int(found[1]))
            return said if isinstance(said, httpx.Response) else httpx.Response(200, json=said)
        rows = self.answer(dict(request.url.params))
        return httpx.Response(200, json={"meta": {"count": len(rows)}, "results": rows})


def fetch(args, service, slept=None):
    return script.fetch(
        args,
        transport=httpx.MockTransport(service),
        sleep=(slept if slept is not None else []).append,
    )


def test_each_answer_is_fetched_once_in_the_fixed_order(args) -> None:
    service = Service()
    said = fetch(args, service)
    # 3 ideas: 2 known works, 4 + 2 keyword queries, 2 parts by meaning.
    assert said == {
        "needed": 30,
        "saved_now": {"lookup": 6, "by meaning": 6, "first round": 12, "follow-up round": 6},
        "left": 0,
        "cost_of_one_as_openalex_names_it": {},
        "failed": {},
        "stopped": None,
        "with_a_key": False,
        "daily_limit": {},
        "key_counts": None,
    }
    kinds = [
        "id"
        if r.url.path != "/works"
        else "meaning"
        if "search.semantic" in r.url.params
        else "words"
        for r in service.sent
    ]
    assert kinds == ["id"] * 6 + ["meaning"] * 6 + ["words"] * 18
    asked = [r.url.params.get("search", "").split(" ")[0] for r in service.sent[12:]]
    assert asked == ["first"] * 12 + ["later"] * 6
    words, by_meaning = dict(service.sent[12].url.params), dict(service.sent[11].url.params)
    assert words == {
        "search": "first kettle D04 P1 0",
        "filter": "to_publication_date:2022-06-30",
        "per_page": "100",
    }
    assert by_meaning == {
        "search.semantic": "A kettle base that glows D07",
        "filter": "publication_year:<2023",
        "per_page": "50",
    }
    assert all("authorization" not in r.headers for r in service.sent)
    assert fetch(args, service)["saved_now"] == {} and len(service.sent) == 30


def test_a_spent_day_stops_cleanly_and_the_next_call_goes_on(args) -> None:
    service = Service()
    service.broken[9] = httpx.Response(
        429, json={"reason": "daily_budget", "message": "SECRET TEXT"}, headers={"retry-after": "5"}
    )
    said = fetch(args, service)
    assert (said["left"], said["stopped"]) == (22, "429 daily_budget")
    assert said["saved_now"] == {"lookup": 6, "by meaning": 2}
    assert script.measure(args)["build"] is None
    assert script.measure(args)["ideas"]["D04"] == {
        "answers_missing": 6,
        "of_these_the_design_needs": 4,
    }
    assert fetch(args, service)["left"] == 0
    assert len(service.sent) == 31  # only the refused one was sent twice
    record = (args.out / "fetches.jsonl").read_text()
    assert "daily_budget" in record and "SECRET" not in record


def test_the_rule_is_decided_without_the_follow_up_rounds_answers(args) -> None:
    service = deep_service()
    service.broken[25] = httpx.Response(429, json={"reason": "daily_budget"})
    assert fetch(args, service)["left"] == 6
    early = script.measure(args)
    assert early["build"] is False
    idea = early["ideas"]["D04"]
    assert (idea["answers_missing"], idea["of_these_the_design_needs"]) == (2, 0)
    assert idea["3 words"]["complete"] is False
    assert idea["3 words"]["in_no_keyword_list"] is None
    assert idea["4 by meaning"]["in_no_keyword_list"] is None
    assert idea["5 one step on"]["found_by_nothing_else"] is None
    fetch(args, service)
    late = script.measure(args)
    assert late["ideas"]["D04"]["3 words"]["complete"] is True
    for name in NAMES:
        for arm in ("2 keyword queries, ranked", "2 and 4, the design"):
            assert early["ideas"][name][arm] == late["ideas"][name][arm]


def test_the_cost_openalex_names_is_shown_for_each_kind(args) -> None:
    service = Service()

    def answer(request):
        response = service(request)
        cost = "0.01" if "search.semantic" in request.url.params else "0.001"
        response.headers["x-ratelimit-credits-used"] = cost
        return response

    costs = fetch(args, answer)["cost_of_one_as_openalex_names_it"]
    assert (costs["by meaning"], costs["first round"]) == ("0.01", "0.001")


def test_a_short_pause_is_waited_out(args) -> None:
    service, slept = Service(), []
    service.broken[2] = httpx.Response(429, json={}, headers={"retry-after": "7"})
    assert fetch(args, service, slept)["left"] == 0
    assert 7.0 in slept


def test_a_failure_is_not_saved_and_three_in_a_row_stop(args) -> None:
    service = Service()
    service.broken[7] = httpx.Response(400, json={"error": "x"})
    service.broken[14] = httpx.Response(200, json={"results": "none"})
    said = fetch(args, service)
    assert said["failed"] == {"HTTP 400": 1, "OTHER_FORM": 1} and said["left"] == 2
    assert fetch(args, service)["left"] == 0

    args.out = args.out.parent / "other"
    down = Service()
    down.broken = {n: httpx.Response(503) for n in range(1, 99)}
    said = fetch(args, down)
    assert said["stopped"] == "three failures in a row" and len(down.sent) == 9


def test_the_key_goes_to_openalex_only_and_is_never_kept(args, tmp_path, capsys) -> None:
    args.credentials = tmp_path / "openalex.env"
    args.credentials.write_text(f"# mine\nOPENALEX_API_KEY={SECRET}\n")
    args.credentials.chmod(0o600)
    service = Service()
    assert fetch(args, service)["with_a_key"] is True
    first, *rest = service.sent  # the first asks for the limit without the key
    assert "authorization" not in first.headers
    assert {r.headers["authorization"] for r in rest} == {"Bearer " + SECRET}
    assert all(SECRET not in str(r.url) for r in service.sent)
    for path in args.out.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            data = gzip.decompress(data) if path.suffix == ".gz" else data
            assert SECRET.encode() not in data
            assert path.stat().st_mode & 0o077 == 0
    assert SECRET not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("with_key", "counts", "left"), [("1.0", True, 0), ("0.1", False, 30), ("odd", None, 0)]
)
def test_a_key_that_is_not_counted_stops_before_any_search(
    args, tmp_path, with_key, counts, left
) -> None:
    args.credentials = tmp_path / "openalex.env"
    args.credentials.write_text(f"OPENALEX_API_KEY={SECRET}\n")
    args.credentials.chmod(0o600)
    service = Service()

    def answer(request):
        response = service(request)
        limit = with_key if "authorization" in request.headers else "0.1"
        response.headers["x-ratelimit-limit"] = limit
        return response

    said = fetch(args, answer)
    assert (said["key_counts"], said["left"]) == (counts, left)
    assert (len(service.sent) == 2) == (counts is False)
    if counts is not None:
        assert said["daily_limit"] == {"without_key": 0.1, "with_key": float(with_key)}


@pytest.mark.parametrize(
    ("text", "mode"),
    [
        (f"OPENALEX_API_KEY={SECRET}\n", 0o644),
        (f"OTHER={SECRET}\n", 0o600),
        (f"OPENALEX_API_KEY={SECRET}\nDEEPSEEK_API_KEY={SECRET}\n", 0o600),
        ("OPENALEX_API_KEY=\n", 0o600),
        ("", 0o600),
    ],
)
def test_another_key_file_is_refused_without_its_text(args, tmp_path, text, mode) -> None:
    path = tmp_path / "k.env"
    path.write_text(text)
    path.chmod(mode)
    with pytest.raises(script.Refused) as caught:
        script.read_key(path)
    assert SECRET not in str(caught.value)


def test_a_merged_work_is_followed_on_openalex_only(args) -> None:
    def by_id(number):
        if number == 11:
            return httpx.Response(301, headers={"location": "https://elsewhere.test/works/W77"})
        return work(number)

    service = Service(
        answer=lambda p: nearest(
            p, [work(77)] if p.get("search") == "first kettle D04 P1 0" else []
        ),
        by_id=by_id,
    )
    assert fetch(args, service)["left"] == 0  # the service asserts the host
    idea = script.measure(args)["ideas"]["D04"]
    assert idea["1 by id"]["under_another_id_now"] == ["w11"]
    assert idea["3 words"]["place_in_a_keyword_list"] == {"w11": 1}


@pytest.mark.parametrize("where", ["", "alpha-private/deep", "link/deep"])
def test_answers_go_only_into_the_ignored_folder(args, tmp_path, where) -> None:
    home = tmp_path / ".novelty-harness"
    (home / "link").symlink_to(home / "yardstick")
    args.out = home / where
    with pytest.raises(script.Refused):
        fetch(args, Service())


def test_a_link_inside_the_ignored_folder_is_refused(args, tmp_path) -> None:
    (args.out.parent / "link").symlink_to(tmp_path)
    args.out = args.out.parent / "link" / "deep"
    with pytest.raises(script.Refused):
        fetch(args, Service())


def deep_service():
    """W11 stands deep in a keyword list, W12 comes only by meaning; W21 is linked only."""

    def answer(p):
        filler = [work(1000 + n, text="nothing near") for n in range(60)]
        if p.get("search") == "first kettle D04 P1 0":
            deep = work(11, "Whistling kettle lid", "a kettle lid that whistles")
            return [*filler[:40], deep, *filler[40:]]
        if p.get("search.semantic", "").endswith("glows D04"):
            return [work(12, "Glowing kettle base", "a kettle base that glows")]
        if p.get("search") == "first kettle D06 P1 0":
            return [
                work(5, text="kettle lid", related_works=["https://openalex.org/W21"]),
                work(22, day="2022-06-01"),
                work(23, day="2023-01-05"),
                work(999),
            ]
        return nearest(p, [])

    return Service(answer, lambda n: work(n) if n != 32 else httpx.Response(404))


def test_the_measures_and_the_stop_rule(args) -> None:
    assert fetch(args, deep_service())["left"] == 0
    said = script.measure(args)
    d04, d06, d07 = (said["ideas"][n] for n in NAMES)
    assert d04["3 words"]["place_in_a_keyword_list"] == {"w11": 41}
    assert d04["3 words"]["in_no_keyword_list"] == ["w12"]
    assert d04["3 words"]["queries_whose_whole_list_was_seen"] == d04["3 words"]["queries"] == 6
    assert d04["2 keyword queries, ranked"]["known_kept"] == ["w11"]
    assert d04["4 by meaning"] == {
        "results_of_each_part": [1, 1],
        "known_found": ["w12"],
        "in_no_keyword_list": ["w12"],
    }
    design = d04["2 and 4, the design"]
    assert design["known_kept"] == ["w11", "w12"]
    assert design["known_in_a_parts_best_three"] == ["w12"]
    places = design["best_place_in_a_part_joined_by_places_by_words"]
    assert places["w11"][1:] == [42, 1] and 1 < places["w11"][0] < 42
    assert (design["requests"], design["kept"]) == (6, 36)
    # The guard: W22 lies inside the cut-off month, W23 after it, W999 is excluded.
    assert d06["2 and 4, the design"]["known_kept"] == ["w22"]
    assert d06["2 and 4, the design"]["pool"] == 3  # with W4000, by meaning
    assert d06["5 one step on"]["related_works"] == ["w21"]
    assert d06["5 one step on"]["referenced_works"] is None  # only empty lists: not known
    assert d06["5 one step on"]["found_by_nothing_else"] == ["w21"]
    assert d07["1 by id"]["not_found"] == ["w32"]
    assert (said["known_works"], said["known_kept_by_the_design"]) == (6, 3)
    assert said["build"] is False  # 3 of the 4 needed


def test_a_fourth_known_work_passes_the_rule(args) -> None:
    service = deep_service()
    before = service.answer
    service.answer = lambda p: (
        [work(31)] if p.get("search") == "first kettle D07 P1 1" else before(p)
    )
    fetch(args, service)
    assert script.measure(args)["build"] is True


@pytest.mark.parametrize(
    "answer",
    [
        {"meta": {"count": 5000}, "results": []},
        {"meta": {"count": 3}, "results": [work(1), work(2)]},
        {"meta": {"count": 1}, "results": [{"id": "https://openalex.org/W1"}]},
        {"meta": {}, "results": []},
    ],
)
def test_a_hollow_answer_is_never_saved_and_never_a_no(args, answer) -> None:
    service = Service()
    service.broken[13] = httpx.Response(200, json=answer)
    assert fetch(args, service)["left"] == 1
    assert script.measure(args)["build"] is None


def test_one_odd_row_or_a_row_short_is_accepted_and_shown(args) -> None:
    rows = [work(n) for n in range(100, 199)]
    del rows[5]["abstract_inverted_index"]
    service = Service()
    service.broken[13] = httpx.Response(200, json={"meta": {"count": 5000}, "results": rows})
    assert fetch(args, service)["left"] == 0
    assert script.measure(args)["ideas"]["D04"]["3 words"]["answers_a_little_short"] == 1


def test_answers_without_their_inputs_hash_are_refused(args) -> None:
    with pytest.raises(script.Refused):
        script.measure(args)  # only a fetch fixes the inputs
    fetch(args, Service())
    (args.out / "inputs.json").unlink()
    with pytest.raises(script.Refused):
        fetch(args, Service())


def test_by_meaning_there_is_always_a_result(args) -> None:
    said = fetch(args, Service(answer=lambda p: []))
    assert said["failed"] == {"HOLLOW": 6} and said["stopped"] is None


def test_another_work_in_place_of_the_asked_one_is_refused(args) -> None:
    assert fetch(args, Service(by_id=lambda number: work(5)))["failed"] == {"ANOTHER_WORK": 6}


def test_changed_inputs_are_refused_on_another_day(args) -> None:
    fetch(args, Service())
    path = args.gold / "exclude-D06.txt"
    path.write_text(path.read_text() + "W998\n")
    for step in (script.measure, lambda a: fetch(a, Service())):
        with pytest.raises(script.Refused):
            step(args)


def test_the_rule_is_for_19_known_works(args, monkeypatch) -> None:
    monkeypatch.setattr(script, "KNOWN_WORKS", 19)
    with pytest.raises(script.Refused):
        fetch(args, Service())


def test_two_listed_works_that_are_one_count_once(args) -> None:
    def by_id(number):
        return work(number, doi="https://doi.org/10.1/x" if number in {11, 12} else None)

    service = Service(by_id=by_id)
    first = service.answer
    service.answer = lambda p: (
        [work(12)] if p.get("search") == "first kettle D04 P1 0" else first(p)
    )
    fetch(args, service)
    idea = script.measure(args)["ideas"]["D04"]
    assert idea["2 and 4, the design"]["known_kept"] == ["w11"]
    assert idea["1 by id"]["listed_twice"] == ["w12"]
    assert idea["3 words"]["in_no_keyword_list"] == []


def test_lasting_refusals_at_the_front_do_not_block_the_rest(args) -> None:
    service = Service()
    service.broken = {n: httpx.Response(400) for n in range(1, 5)}
    said = fetch(args, service)
    assert (said["left"], said["stopped"]) == (4, None)


def test_an_unexpected_error_prints_its_kind_only(args, capsys) -> None:
    (args.gold / "GOLD.json").write_text('{"ideas": [{"idea": "D04", "cutoff": "kettle"}]}')
    flags = ["--test-dir", args.test_dir, "--gold", args.gold, "--out", args.out]
    assert script.main(["measure", *map(str, flags)]) == 2
    assert capsys.readouterr().out == "FAILED: ValueError\n"


def test_the_output_holds_ids_and_counts_only(args, capsys) -> None:
    fetch(args, deep_service())
    flags = ["--test-dir", args.test_dir, "--gold", args.gold, "--out", args.out]
    assert script.main(["measure", *map(str, flags)]) == 0
    text = capsys.readouterr().out.casefold()
    assert not any(w in text for w in ("kettle", "glow", "whistl", "plain title", "near"))


def part(words="red kettle lid"):
    nothing = script.Request("")
    return script.Part("P1", words, nothing, (), ())


def works(*rows):
    idea = argparse.Namespace(excluded=frozenset(), cutoff=script.date(2022, 1, 1))
    return [script.work_of(work(n, "", text, **more), idea) for n, text, more in rows]


def test_the_order_joins_places_and_rare_words_and_puts_no_text_last() -> None:
    a, b, c, d = works(
        (1, "kettle", {}),
        (2, "red kettle lid", {}),
        (3, "kettle", {}),
        (4, "red kettle lid", {"abstract_inverted_index": None}),
    )
    assert [w.id for w in script.orders_of(part().words, [[d, a, c, b]])[0]] == [
        "w1",
        "w2",
        "w3",
        "w4",
    ]
    # Found by two lists: the first list no longer leads alone.
    assert script.orders_of(part().words, [[a, b], [c, b]])[0][0].id == "w2"
    rows = [[a, b, c], [c, a]]
    assert script.orders_of(part().words, rows) == script.orders_of(part().words, rows)


def test_the_parts_take_turns_and_no_work_twice() -> None:
    a, b, c = works((1, "x", {}), (2, "x", {}), (3, "x", {}))
    assert [w.id for w in script.keep([[a, b], [a, c]], 36)] == ["w1", "w3", "w2"]
    many = works(*((n, "x", {}) for n in range(1, 80)))
    assert len(script.keep([many[:50], many[50:]], script.MAX_KEPT)) == 36


def test_requests_stay_within_24_and_meaning_goes_first() -> None:
    def request(n):
        return script.Request("", (("search", str(n)),))

    parts = tuple(
        script.Part(
            f"P{p}", "x", request(f"m{p}"), tuple(request(f"{p}-{n}") for n in range(4)), ()
        )
        for p in range(8)
    )
    idea = argparse.Namespace(parts=parts)
    chosen = script.in_turn(idea, with_meaning=True)
    assert sum(map(len, chosen.values())) == 24
    assert all(rows[0] == p.meaning and len(rows) == 3 for p, rows in zip(parts, chosen.values()))
    assert sum(map(len, script.in_turn(idea, with_meaning=False).values())) == 24


def test_a_long_statement_is_cut_at_a_word() -> None:
    request = script.meaning("word " * 400, script.date(2022, 6, 30))
    text = dict(request.params)["search.semantic"]
    assert len(text) <= 1500 and text.endswith("word")


def test_saved_queries_that_fit_no_part_are_refused(args) -> None:
    path = args.test_dir / "first" / "D04" / "plan.json"
    plan = json.loads(path.read_text())
    plan["intents"][0]["mcu_id"] = "mcu_D04_P9"
    path.write_text(json.dumps(plan))
    with pytest.raises(script.Refused):
        script.measure(args)


def test_the_rule_in_the_script_is_the_one_in_the_document() -> None:
    page = Path("docs/evaluation/deep-search-measures.md").read_text()
    assert f"fewer than **{script.LEAST_KEPT} of the {script.KNOWN_WORKS}**" in page
    assert (script.MAX_REQUESTS, script.MAX_KEPT, RRF_K) == (24, 36, 60)
    assert "1,500 characters: 50 results" in page and script.DEPTH == 100
    assert os.path.basename(script.__file__) == "deep_search_measures.py"
