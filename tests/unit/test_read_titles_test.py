"""The two free tests of a better search. Every idea, work and id here is made up."""

import json
import re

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
        found = [work(31), work(11), work(12), work(21)] if "vessel" in text + str(params) else []
        return found + [work(7000)]
    number = 1000 + sum(ord(c) * (n + 1) for n, c in enumerate(text)) % 5000
    rows = [work(number * 100 + n, title=f"Own {n}\nline", text="long " * 200) for n in range(10)]
    if text.startswith("first kettle D06 P1 0"):
        rows += [
            work(21, title="Known one"),
            work(999),
            work(60, text=""),
            work(61, day="2023-01-01"),
        ]
    if text.startswith("first kettle D06 P2 3"):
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


def say(ready, name, value):
    path = ready.out / "answers" / f"{name}.json"
    path.parent.mkdir(exist_ok=True)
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
        lines = rows.splitlines()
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
    own = [line.split("] ")[1][:5] for line in one[0][1].partition("\nWORKS\n")[2].splitlines()]
    assert own != sorted(own)


def test_two_known_works_kept_pass_and_one_fails(ready, capsys) -> None:
    _, sheets = made(ready, capsys)
    (a, one), (b, two) = sheets
    first, second = number_of(one, "Known one"), number_of(two, "Known two")
    others = [n for n in range(1, 52) if n not in (first, second)]
    say(ready, a, {"best": [*others[:3], first, first, 0, 99, "4", True]})
    assert ready("score", "--ideas", "D06") == 2  # one answer is still missing
    assert "REFUSED" in capsys.readouterr().out
    say(ready, b, "```json\n" + json.dumps({"best": [second, *others[:12]]}) + "\n```")
    assert ready("score", "--ideas", "D06") == 0
    said = printed(capsys)
    assert said["test 1a"] == "passed"
    assert said["D06"] == {
        "known_works": 2,
        "kept": said["D06"]["kept"],
        "known_works_kept": 2,
        "known_works_among_the_best_three_of_a_part": 1,
        "named_by_the_readers": 2,
        "entries_refused_by_code": 5 + 3,
    }
    say(ready, b, {"best": others[:10]})
    assert ready("score", "--ideas", "D06") == 2  # the answers are fixed by now
    assert "not the same" in capsys.readouterr().out
    (ready.out / "scored-D06-0.json").unlink()
    assert ready("score", "--ideas", "D06") == 0
    assert printed(capsys)["test 1a"] == "failed: option 1 ends"


@pytest.mark.parametrize("bad", ["no json", "[1]", '{"best": 3}', '{"best": [0, 99]}', "{}"])
def test_an_answer_that_cannot_be_read_gives_no_score(ready, capsys, bad) -> None:
    _, sheets = made(ready, capsys)
    for name, _ in sheets:
        say(ready, name, bad)
    assert ready("score", "--ideas", "D06") == 2
    assert not (ready.out / "scored-D06-0.json").exists()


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
    for out in (ready.saved, tmp_path / "elsewhere"):
        more = ["--saved", ready.saved, "--out", out]
        assert script.main(["sheets", *map(str, given + more)]) == 2


# --- wider words -----------------------------------------------------------------------------


def write_words(ready, capsys, answer=ANSWER):
    assert ready("word-sheets") == 0
    names = printed(capsys)["sheets"]
    for name in names.values():
        say(ready, name, {"P1": answer, "P2": answer})
    return names


def search(ready, service, credentials=None):
    ready.args.saved, ready.args.out, ready.args.credentials = ready.saved, ready.out, credentials
    ideas = base.read_ideas(ready.args, ready.saved)
    transport = httpx.MockTransport(service)
    return script.fetch(ready.args, ideas, transport=transport, sleep=lambda _: None)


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
    assert said == {"queries": 2, "left": 0, "failed": [], "stopped": None}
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
        "without_the_two_old_queries",
        "in_the_lists_after",
        "with_old_and_new_queries",
    )
    assert [[said[name][key] for key in keys] for name in NAMES] == [
        [0, 0, 2, 2],
        [2, 1, 1, 2],  # the second known work stood in the fourth query's list
        [0, 0, 1, 1],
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
    write_words(ready, capsys, {"synonyms": [["secret words!"]], "broader": []})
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
