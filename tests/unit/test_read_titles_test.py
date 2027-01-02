"""The two free tests of a better search. Every idea, work and id here is made up."""

import gzip
import json
import re
from datetime import date

import httpx
import pytest

from scripts import deep_search_measures as base
from scripts import read_titles_test as script
from tests.unit.test_deep_search_measures import (  # noqa: F401 - args is a fixture
    NAMES,
    SECRET,
    Service,
    args,
    nearest,
    work,
)

ANSWER = {"synonyms": [["kettle", "tea pot"], ["lid", "cap"]], "broader": [["vessel"], ["sound"]]}


def results(params):
    """Each list holds ten works of its own, and two known works stand in lists of D06."""
    text = params.get("search", params.get("search.semantic", ""))
    if "search.title_and_abstract" in params:
        found = (
            [work(n, text="vessel sound kettle cap") for n in (31, 11, 12, 21)]
            if "vessel" in text + str(params)
            else []
        )
        return found + [work(7000, text="vessel sound kettle lid")]
    number = 1000 + sum(ord(c) * (n + 1) for n, c in enumerate(text)) % 5000
    rows = [work(number * 100 + n, title=f"Own {n}\nline", text="long " * 200) for n in range(10)]
    if text.startswith("first kettle D06 P1 0"):
        rows += [
            work(21, title="Known one"),
            work(999),
            work(60, text=""),
            work(61, day="2023-01-01"),
        ]
    if text.startswith("first kettle D07 P2 1"):
        rows += [work(32)]
    if text.startswith("first kettle D06 P2 2"):
        rows += [work(22, title="Known two"), rows[0]]
    return nearest(params, rows)


@pytest.fixture
def ready(args, tmp_path):  # noqa: F811
    """Four queries a part, as in the real rounds, all fetched."""
    for name in NAMES:
        intents = [
            {"mcu_id": f"mcu_{name}_{p}", "text": f"first kettle {name} {p} {n}"}
            for n in range(4)
            for p in ("P1", "P2")
        ]
        (args.test_dir / "first" / name / "plan.json").write_text(json.dumps({"intents": intents}))
    said = base.fetch(args, transport=httpx.MockTransport(Service(results)), sleep=lambda _: None)
    assert said["left"] == 0
    folder = tmp_path / ".novelty-harness" / "yardstick" / "titles"
    given = ["--test-dir", args.test_dir, "--gold", args.gold, "--saved", args.out, "--out", folder]

    def call(step, *more):
        return script.main([step, *map(str, given), *map(str, more)])

    call.out, call.saved, call.args = folder, args.out, args
    return call


def printed(capsys):
    return json.loads(capsys.readouterr().out)


def say(ready, name, value, *, last=51, file=None):
    """What the reader of that sheet answered, with the sheet's name and the list's end."""
    path = ready.out / "answers" / f"{file or name}.json"
    path.parent.mkdir(exist_ok=True)
    if isinstance(value, dict):
        value = {"sheet": name, "last": last} | value
    path.write_text(value if isinstance(value, str) else json.dumps(value))


def made(ready, capsys, order=0):
    assert ready("sheets", "--ideas", "D06", "--order", order) == 0
    said = printed(capsys)["D06"]
    return said, [
        (row["sheet"], (ready.out / "sheets" / f"{row['sheet']}.txt").read_text())
        for row in said["sheets"]
    ]


def number_of(text, title):
    found = re.search(rf"^\[(\d+)\] {title} \|", text, re.M)
    return int(found[1]) if found else None


def test_a_sheet_holds_what_a_run_could_fetch_and_names_no_idea(ready, capsys) -> None:
    said, sheets = made(ready, capsys)
    assert said["known_works"] == said["known_works_in_the_lists"] == 2
    assert [r["works"] for r in said["sheets"]] == [51, 51]  # five lists of ten and one known
    for name, text in sheets:
        assert "D06" not in name + text.replace("kettle lid that whistles D06", "").replace(
            "kettle base that glows D06", ""
        )
        head, _, rows = text.partition("\nWORKS\n")
        assert head.count("FEATURE\n") == 1
        *lines, end = rows.splitlines()
        assert end == "END OF LIST" and f'"sheet": "{name}"' in head
        assert [line.split("]")[0] for line in lines] == [f"[{n}" for n in range(1, 52)]
        assert not re.search(r"W\d+|later kettle|openalex", rows)
        longest = max(len(line.split(" | ")[1]) for line in lines)
        assert longest == script.LETTERS


def test_the_order_is_mixed_and_another_order_is_another_sheet(ready, capsys) -> None:
    _, one = made(ready, capsys)
    _, again = made(ready, capsys)
    _, other = made(ready, capsys, order=1)
    assert one == again
    rows = [set(t.partition("\nWORKS\n")[2].split("\n")) for _, t in (one[0], other[0])]
    assert one[0][0] != other[0][0] and one[0][1] != other[0][1] and len(rows[0]) == len(rows[1])
    own = [
        line.split("] ")[1][:5] for line in one[0][1].partition("\nWORKS\n")[2].splitlines()[:-1]
    ]
    assert own != sorted(own)


def test_two_known_works_kept_pass_and_one_fails(ready, capsys) -> None:
    _, sheets = made(ready, capsys)
    (a, one), (b, two) = sheets
    first, second = number_of(one, "Known one"), number_of(two, "Known two")
    others = [n for n in range(1, 52) if n not in (first, second)]
    say(ready, a, {"best": [*others[1:4], first, first, 0, 99, "4", True, 1.0]})
    assert ready("score", "--ideas", "D06") == 2  # one answer is still missing
    assert "REFUSED" in capsys.readouterr().out
    row = {"sheet": b, "last": 51, "best": [second, *others[:12]]}
    say(ready, b, "```json\n" + json.dumps(row) + "\n```")
    assert ready("score", "--ideas", "D06") == 0
    said = printed(capsys)
    assert said["test 1a"] == "passed"
    assert said["D06"] == {
        "known_works": 2,
        "kept": said["D06"]["kept"],
        "known_works_kept": 2,
        "known_works_among_the_best_three_of_a_part": 1,
        "named_by_the_readers": 2,
        "entries_refused_by_code": 6 + 3,
        "answers_by_a_second_reader": 0,
    }
    say(ready, b, {"best": others[:10]})
    assert ready("score", "--ideas", "D06") == 2  # the answers are fixed by now
    assert "not the same" in capsys.readouterr().out
    assert ready("score", "--ideas", "D04", "D06") == 2  # nor beside another idea
    capsys.readouterr()
    (ready.out / f"fixed-{b}.json").unlink()
    assert ready("score", "--ideas", "D06") == 0
    assert printed(capsys)["test 1a"] == "failed: option 1 ends"


@pytest.mark.parametrize(
    "bad", ["no json", "[1]", '{"best": 3}', '{"best": [0, 99]}', "{}", {"best": []}]
)
def test_an_answer_that_cannot_be_read_gives_no_score(ready, capsys, bad) -> None:
    _, sheets = made(ready, capsys)
    for name, _ in sheets:
        say(ready, name, bad)
    assert ready("score", "--ideas", "D06") == 2
    assert not list(ready.out.glob("fixed-*"))


def test_a_swapped_answer_and_a_list_read_in_part_give_no_score(ready, capsys) -> None:
    _, [(a, _), (b, _)] = made(ready, capsys)
    say(ready, a, {"best": [1]})
    say(ready, a, {"best": [1]}, file=b)
    assert ready("score", "--ideas", "D06") == 2
    assert "does not name this sheet" in capsys.readouterr().out
    say(ready, b, {"best": [1]}, last=34)
    assert ready("score", "--ideas", "D06") == 2
    assert "not read to its end" in capsys.readouterr().out
    say(ready, b, {"best": [2]}, file=f"{b}.again")
    assert ready("score", "--ideas", "D06") == 0
    assert printed(capsys)["D06"]["answers_by_a_second_reader"] == 1
    say(ready, b, {"best": [3]}, file=f"{b}.again")
    assert ready("score", "--ideas", "D06") == 2
    say(ready, b, {"best": [2]}, file=f"{b}.again")
    assert ready("score", "--ideas", "D06") == 0
    (ready.out / "answers" / f"{b}.json").write_text("other")
    assert ready("score", "--ideas", "D06") == 2


def test_a_second_answer_never_replaces_a_usable_first(ready, capsys) -> None:
    _, sheets = made(ready, capsys)
    for name, _ in sheets:
        say(ready, name, {"best": [1]})
        say(ready, name, {"best": [2]}, file=f"{name}.again")
    assert ready("score", "--ideas", "D06") == 0
    assert printed(capsys)["D06"]["answers_by_a_second_reader"] == 0


def test_lists_that_hold_too_little_give_no_failure(ready, capsys, monkeypatch) -> None:
    _, sheets = made(ready, capsys)
    monkeypatch.setattr(script, "PASS_1A", 3)
    assert ready("sheets", "--ideas", "D06") == 0
    assert "start no reader" in printed(capsys)["test 1a"]
    for name, _ in sheets:
        say(ready, name, {"best": [1]})
    assert ready("score", "--ideas", "D06") == 0
    assert printed(capsys)["test 1a"] == "cannot tell"


def test_a_score_needs_the_sheet_that_was_read(ready, capsys) -> None:
    _, sheets = made(ready, capsys)
    for name, _ in sheets:
        say(ready, name, {"best": [1]})
    path = ready.out / "sheets" / f"{sheets[0][0]}.txt"
    path.write_text(path.read_text() + "more")
    assert ready("score", "--ideas", "D06") == 2
    path.unlink()
    assert ready("score", "--ideas", "D06") == 2


def test_a_missing_saved_answer_is_refused(ready, capsys) -> None:
    idea = base.read_ideas(ready.args, ready.saved)[1]
    (ready.saved / "answers" / f"{idea.parts[0].planned[3].name}.json.gz").unlink()
    assert ready("sheets", "--ideas", "D06") == 2
    assert not ready.out.exists()


def test_it_writes_only_into_a_new_folder(ready, capsys, tmp_path) -> None:
    before = sorted(p.name for p in ready.saved.rglob("*"))
    made(ready, capsys)
    assert sorted(p.name for p in ready.saved.rglob("*")) == before
    given = ["--test-dir", ready.args.test_dir, "--gold", ready.args.gold, "--ideas", "D06"]
    inside = ready.saved / "answers" / "x"
    for out in (ready.saved, inside, ready.saved.parent, tmp_path / "elsewhere"):
        more = ["--saved", ready.saved, "--out", out]
        assert script.main(["sheets", *map(str, given + more)]) == 2
    assert not inside.exists()


# --- wider words -----------------------------------------------------------------------------


def write_words(ready, capsys, answer=ANSWER):
    assert ready("word-sheets") == 0
    names = printed(capsys)["sheets"]
    for name in names.values():
        say(ready, name, {"parts": {"P1": answer, "P2": answer}})
    return names


def search(ready, service, credentials=None, today=None):
    ready.args.saved, ready.args.out, ready.args.credentials = ready.saved, ready.out, credentials
    ideas = base.read_ideas(ready.args, ready.saved)
    transport = httpx.MockTransport(service)
    return script.fetch(ready.args, ideas, transport=transport, sleep=lambda _: None, today=today)


def test_the_writer_sees_the_rules_and_the_parts_alone(ready, capsys) -> None:
    names = write_words(ready, capsys)
    text = (ready.out / "sheets" / f"{names['D04']}.txt").read_text()
    assert text.endswith(
        "PARTS\nP1: Lid A kettle lid that whistles D04\nP2: Base A kettle base that glows D04\n"
    )
    assert "first kettle" not in text and "Known" not in text


def test_the_new_queries_are_built_by_code_and_fetched_once(ready, capsys) -> None:
    write_words(ready, capsys)
    service = Service(results)
    said = search(ready, service)
    # Both parts of an idea say the same here; ideas share the cut-off, so two requests in all.
    assert said == {"queries": 2, "left": 0, "given_up": 0, "failed": [], "stopped": None}
    sent = [dict(r.url.params) for r in service.sent]
    assert sent == [
        {
            "search.title_and_abstract": text,
            "filter": "to_publication_date:2022-06-30",
            "per_page": "100",
        }
        for text in ("(vessel) AND (sound)", '(kettle OR "tea pot") AND (lid OR cap)')
    ]
    search(ready, service)
    assert len(service.sent) == 2


def test_the_new_lists_take_the_place_of_the_last_two(ready, capsys) -> None:
    write_words(ready, capsys)
    assert ready("lists") == 2  # nothing fetched yet
    capsys.readouterr()
    search(ready, Service(results))
    assert ready("lists") == 0
    said = printed(capsys)
    keys = (
        "in_the_lists_before",
        "without_the_old_queries_replaced",
        "in_the_lists_after",
        "with_old_and_new_queries",
    )
    assert [[said[name][key] for key in keys] for name in NAMES] == [
        [0, 0, 2, 2],
        [2, 1, 1, 2],  # the second known work stood in the third query's list
        [1, 1, 2, 2],
    ]
    assert said["known_works_more"] == 2 and said["test 2"] == "cannot tell"


@pytest.mark.parametrize(
    ("most", "said"), [(1, "failed"), (2, "cannot tell"), (3, "passed"), (4, "passed")]
)
def test_the_marks_of_test_2(ready, capsys, monkeypatch, most, said) -> None:
    write_words(ready, capsys)
    search(ready, Service(results))
    counted = iter([0, most, 0, 0] + [0] * 8)
    monkeypatch.setattr(script, "hits", lambda known, works: next(counted))
    assert ready("lists") == 0
    assert printed(capsys)["test 2"] == said


def test_a_query_that_fails_on_two_days_counts_as_nothing_found(ready, capsys) -> None:
    """Then the test can no longer fail."""
    write_words(ready, capsys)
    for day, left, gone in ((3, 1, 0), (3, 1, 0), (4, 0, 1)):
        service = Service(results)
        service.broken = {1: httpx.Response(400)}
        said = search(ready, service, today=date(2027, 1, day))
        assert (said["left"], said["given_up"]) == (left, gone)
        assert ready("lists") == (2 if left else 0)
        out = capsys.readouterr().out
    said = json.loads(out)
    assert said["queries_given_up"] == 6 and said["test 2"] == "cannot tell"
    assert said["known_works_more"] < 2
    service = Service(results)
    search(ready, service, today=date(2027, 1, 5))
    assert not service.sent


@pytest.mark.parametrize("text", ["nothing of it", "vessel sound kettle tea pot lid cap"])
def test_results_that_show_another_reading_of_the_query_decide_nothing(ready, capsys, text) -> None:
    write_words(ready, capsys)
    search(ready, Service(lambda p: [work(n, text=text) for n in (11, 12, 21, 22, 31, 32)]))
    assert ready("lists") == 0
    said = printed(capsys)
    assert said["known_works_more"] >= 3 and said["test 2"] == "cannot tell"


def test_a_part_with_three_old_queries_loses_its_third(ready, capsys) -> None:
    idea = base.read_ideas(ready.args, ready.saved)[1]
    short = base.Part("P2", "x", idea.parts[1].meaning, idea.parts[1].planned[1:], ())
    lists = script.first_round(short)
    assert len(lists) == 4 and lists[:3] == [short.meaning, *short.planned[:2]]
    long = base.Part("P2", "x", short.meaning, (*short.planned, *idea.parts[0].planned), ())
    assert script.first_round(long) == [long.meaning, *long.planned[:4]]


def test_a_known_work_is_found_under_any_of_its_names(ready, capsys) -> None:
    idea = base.read_ideas(ready.args, ready.saved)[1]
    doi = "https://doi.org/10.1/one"
    rows = {"w21": work(21, doi=doi), "w22": work(77, doi=doi)}
    for source, row in rows.items():
        path = ready.saved / "answers" / f"{base.lookup(source).name}.json.gz"
        path.write_bytes(gzip.compress(json.dumps({"answer": row}).encode()))
    known = script.known_works(ready.saved, idea)
    assert len(known) == 1 and {"w21", "w22", "w77"} <= known[0]
    for row in (work(77), work(5, doi=doi), work(22)):
        assert script.hits(known, [base.work_of(row, idea)]) == 1
    assert script.hits(known, [base.work_of(work(5), idea)]) == 0


def test_a_work_under_two_ids_stands_once_and_36_are_kept(ready, capsys, monkeypatch) -> None:
    idea = base.read_ideas(ready.args, ready.saved)[1]
    rows = [work(1, doi="https://doi.org/10.1/a"), work(2, doi="https://doi.org/10.1/a"), work(3)]
    with monkeypatch.context() as patch:
        patch.setattr(base, "saved", lambda *_: {"results": rows})
        assert list(script.pool(ready.saved, idea, [idea.parts[0].meaning])) == ["w1", "w3"]
    monkeypatch.setattr(base, "MAX_KEPT", 3)
    _, sheets = made(ready, capsys)
    for name, _ in sheets:
        say(ready, name, {"best": list(range(1, 11))})
    assert ready("score", "--ideas", "D06") == 0
    assert printed(capsys)["D06"]["kept"] == 3


def test_a_lost_connection_never_gives_a_query_up(ready, capsys) -> None:
    write_words(ready, capsys)

    def offline(request):
        raise httpx.ConnectError("no network")

    for day in (3, 4, 5):
        said = search(ready, offline, today=date(2027, 1, day))
        assert (said["left"], said["given_up"]) == (2, 0)
    service = Service(results)
    service.broken = {n: httpx.Response(503) for n in range(1, 7)}
    assert search(ready, service, today=date(2027, 1, 6))["given_up"] == 0
    assert search(ready, Service(results), today=date(2027, 1, 7))["left"] == 0


def test_other_word_endings_still_show_that_the_query_was_understood(ready, capsys) -> None:
    idea = base.read_ideas(ready.args, ready.saved)[1]
    request = script.title_search('(battery OR "power cell") AND (analysis)', date(2022, 6, 30))

    def found(text):
        return script.holds(request, base.work_of(work(1, text=text), idea))

    assert found("batteries and their analyses") == (True, False)
    assert found("battery power cell analysis") == (True, True)
    assert found("power analysis") == (False, False)
    alone = script.title_search("(battery) AND (analysis)", date(2022, 6, 30))
    assert script.holds(alone, base.work_of(work(1, text="battery analysis"), idea))[1] is None


def test_three_failures_stop_the_day(ready, capsys, monkeypatch) -> None:
    write_words(ready, capsys)
    requests = [script.title_search(f"(a{n}) AND (b)", date(2022, 6, 30)) for n in range(5)]
    monkeypatch.setattr(script, "wider", lambda *_: ({"D06": {"P1": requests}}, 0))
    service = Service(results)
    service.broken = {n: httpx.Response(400) for n in range(1, 6)}
    said = search(ready, service)
    assert len(service.sent) == 3 and said["stopped"] == "three failures"


def test_no_query_is_changed_once_it_may_have_been_sent(ready, capsys) -> None:
    write_words(ready, capsys)
    search(ready, Service(results))
    write_words(ready, capsys, ANSWER | {"broader": [["pot"], ["sound"]]})
    with pytest.raises(script.Refused, match="not the same"):
        search(ready, Service(results))


def test_a_failure_leaves_the_query_open_and_a_spent_day_stops(ready, capsys) -> None:
    write_words(ready, capsys)
    service = Service(results)
    service.broken = {1: httpx.Response(400), 2: httpx.Response(429, json={})}
    said = search(ready, service)
    assert said["left"] == 2 and said["failed"] == ["HTTP 400"] and "429" in said["stopped"]
    everything = Service(results)
    everything.broken = {
        1: httpx.Response(200, json={"meta": {"count": 250_000_000}, "results": [work(1)] * 100})
    }
    said = search(ready, everything)
    assert said["failed"] == ["NOT_SEARCHED"] and said["left"] == 1
    assert ready("lists") == 2


def test_the_key_is_sent_to_openalex_only_and_not_kept(ready, capsys, tmp_path) -> None:
    write_words(ready, capsys)
    key = tmp_path / "key.env"
    key.write_text(f"OPENALEX_API_KEY={SECRET}\n")
    key.chmod(0o600)
    service = Service(results)
    search(ready, service, key)
    assert {r.headers["authorization"] for r in service.sent} == {f"Bearer {SECRET}"}
    kept = b"".join(p.read_bytes() for p in ready.out.rglob("*") if p.is_file())
    assert SECRET.encode() not in kept


@pytest.mark.parametrize(
    "groups",
    [
        "kettle",
        [["kettle"]],
        [["kettle"]] * 5,
        [["kettle"], []],
        [["kettle"], ["a b c d e"]],
        [["kettle"], ['lid" OR "x']],
        [["kettle"], ["lid)"]],
        [["kettle"], ["lid*"]],
        [["kettle"], [3]],
        [["kettle"], "lid"],
    ],
)
def test_anything_else_than_groups_of_words_is_refused(groups) -> None:
    with pytest.raises(script.Refused):
        script.built(groups, synonyms=False)


def test_words_are_never_operators_and_synonyms_are_needed() -> None:
    assert (
        script.built([["NOT", "Heart  Rate"], ["hands-free", "cap", "Cap"]], synonyms=True)
        == '(not OR "heart rate") AND ("hands-free" OR cap)'
    )
    with pytest.raises(script.Refused, match="too few of them"):
        script.built([["lid", "cap"], ["pot"]], synonyms=True)


def test_nothing_printed_holds_a_title_a_query_or_a_statement(ready, capsys) -> None:
    _, sheets = made(ready, capsys)
    for name, _ in sheets:
        say(ready, name, {"best": [1, 2]})
    write_words(ready, capsys, {"synonyms": [["secret words!"], ["x"]], "broader": []})
    outputs = []
    for step in (["score", "--ideas", "D06"], ["fetch"], ["lists"], ["word-sheets"]):
        ready(*step)
        outputs.append(capsys.readouterr().out)
    assert not re.search("kettle|Known|Own|secret|whistles", "".join(outputs))


def test_the_marks_in_the_script_are_those_in_the_document() -> None:
    page = (script.ROOT / "docs/evaluation/read-titles-marks.md").read_text()
    assert f"at least {script.PASS_1A} of the 5 known works kept" in page
    assert f"at least {script.LEAST_2} more known works in the lists" in page
    assert f"first {script.LETTERS} letters" in page
