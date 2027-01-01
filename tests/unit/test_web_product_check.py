"""ADR-153: the paid check that the web search finds products. Offline, made-up answers."""

import json
from pathlib import Path

import httpx
import pytest

from scripts import web_live_check
from scripts import web_product_check as script

KEY = "made-up-key"
KINDS = list(script.PRODUCTS)


def page(content="", *, title="zebra title", **more):
    return {"title": title, "url": "https://a.example/x", "content": content} | more


def service(calls, *, per_kind=4, late=(), status=200, extra=()):
    """Each search finds the first ``per_kind`` products of its kind in one page's text."""

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append((request, body))
        if body["query"] in late:
            raise httpx.ReadTimeout("late")
        if status != 200:
            return httpx.Response(status, json={"error": KEY})
        names = script.PRODUCTS[body["query"]][:per_kind]
        rows = [page("zebra " + ", ".join(names).upper()), *extra]
        return httpx.Response(200, json={"results": rows})

    return httpx.MockTransport(respond)


@pytest.fixture
def go(tmp_path):
    kit = tmp_path / ".novelty-harness"
    config, evidence = kit / "alpha-private/alpha.env", kit / "alpha-evidence"
    evidence.mkdir(parents=True)
    config.parent.mkdir()
    config.touch(mode=0o600)
    record = tmp_path / "record.json"

    def run(transport, said, *, approve=True, places=None, indent=None, **changes):
        filled = script.template(evidence) | {
            "status": "EXPLICITLY_APPROVED",
            "owner_card_id": "cmsg_madeup",
        }
        record.write_text(json.dumps(filled | changes, indent=indent))
        args = type("Args", (), {})()
        args.i_approve_paid_check, args.approval_record = approve, record
        args.config, args.evidence_root = places or (config, evidence)
        return script.run(
            args,
            transport=transport,
            read_key=lambda _: KEY,
            say=lambda label, value: said.update({label: value}),
        )

    return run


def test_ten_searches_counts_only_and_a_card_used_once(go, tmp_path) -> None:
    calls, said = [], {}
    assert go(service(calls), said) is True
    assert [body["query"] for _, body in calls] == KINDS and len(calls) == 10
    assert all(str(r.url) == web_live_check.URL for r, _ in calls)
    assert said["answer"] == {
        "finds products well enough": True,
        "why it cannot tell": None,
        "names_found": 40,
        "of": 40,
        "kinds_with_two_or_more": 10,
        "kinds": 10,
        "searches_unanswered": 0,
        "names_of_other_kinds": 0,
    }
    assert said["spend"]["searches_sent"] == said["spend"]["with_results"] == 10
    assert said["spend"]["cost_usd_if_every_search_is_charged"] == 0.0075
    files = [p for p in (tmp_path / ".novelty-harness/alpha-evidence").rglob("*") if p.is_file()]
    everything = json.dumps(said) + "".join(p.read_text() for p in files)
    assert "zebra" not in everything and KEY not in everything and "a.example" not in everything
    assert len(files) == 4 and all(p.stat().st_mode & 0o777 == 0o600 for p in files)
    for indent in (None, 1):
        with pytest.raises(script.Refused, match="used"):
            go(service(calls), {}, indent=indent)
    assert len(calls) == 10


def test_the_same_card_covers_both_checks_with_a_folder_each() -> None:
    assert script.KIND != web_live_check.KIND
    assert script.MAX_USD + web_live_check.MAX_USD < 0.02
    assert len(script.PRODUCTS) * script.PRICE_USD < script.MAX_USD


def test_the_list_is_ten_kinds_of_four_products() -> None:
    names = [name for four in script.PRODUCTS.values() for name in four]
    assert len(script.PRODUCTS) == 10 and len(names) == len(set(names)) == 40
    for kind, four in script.PRODUCTS.items():  # the search must not name what it looks for
        assert not script.names_in([{"title": kind}], ("title",), four)
    # No name counts for another.
    for name in names:
        assert script.names_in([{"title": name}], ("title",), tuple(names)) == {name}


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("The M\u00c4RKLIN set", "M\u00e4rklin"),
        ("The Marklin or Maerklin set", "M\u00e4rklin"),
        ("Audio\u2010Technica", "Audio-Technica"),
        ("an audiotechnica deck", "Audio-Technica"),
        ("by D\u2019Addario", "D'Addario"),
        ("by D&amp;#39;Addario", "D'Addario"),
        ("by D Addario", "D'Addario"),
        ("Winsor &amp; Newton", "Winsor & Newton"),
        ("winsor and newton", "Winsor & Newton"),
        ("Winsor\u00ae  &  Newton\u2122", "Winsor & Newton"),
        ("**Winsor** &\n    **Newton**", "Winsor & Newton"),
        ("Cele\u00adstron", "Celestron"),
        ("Celestron\u2122 and more", "Celestron"),
        ("Celestron's best", "Celestron"),
        ("Fluval\u8fc7\u6ee4\u5668", "Fluval"),
        ("Magnatiles", "Magna-Tiles"),
        ("Picasso Tiles", "PicassoTiles"),
        ("Poly Tune", "PolyTune"),
        ("Skywatcher", "Sky-Watcher"),
        ("a TWSBI pen", "TWSBI"),
    ],
)
def test_a_name_is_found_however_it_is_written(text, name) -> None:
    names = tuple(n for four in script.PRODUCTS.values() for n in four)
    assert script.names_in([{"content": text}], ("content",), names) == {name}


@pytest.mark.parametrize(
    "text",
    [
        "",
        "the marklinette",
        "skywatchers",
        "regain",
        "rega\u0142",
        "Winsor, a small town; Newton",
        "sogar",
    ],
)
def test_a_part_of_a_word_or_a_broken_name_is_not_found(text) -> None:
    names = tuple(n for four in script.PRODUCTS.values() for n in four)
    assert script.names_in([{"content": text}], ("content",), names) == set()


def test_a_snippet_or_summary_does_not_count() -> None:
    kind = KINDS[0]
    one, two, three, _ = script.PRODUCTS[kind]
    row = page("", title=one, snippet=two, summary=three)
    found = script.describe(kind, [row, {"content": None}])
    assert found["found"] == [one] and found["in_a_title"] == 1
    assert found["only_in_snippet_or_summary"] == sorted([two, three])
    assert found["results"] == 2 and found["with_page_text"] == 0


def rows(*counts, stray=0, text=1):
    return {
        kind: {
            "found": ["x"] * n,
            "names_of_other_kinds": ["y"] * (stray if i == 0 else 0),
            "results": 1,
            "with_page_text": text,
        }
        for i, (kind, n) in enumerate(zip(KINDS, counts, strict=False))
    }


@pytest.mark.parametrize(
    ("found", "answer"),
    [
        (rows(3, 3, 3, 3, 3, 3, 3, 3, 0, 0), True),  # both on the line
        (rows(3, 3, 3, 3, 3, 3, 3, 2, 0, 0), False),  # 23 names
        (rows(4, 4, 4, 4, 4, 4, 4, 1, 1, 1), False),  # 7 kinds
        (rows(4, 4, 4, 4, 4, 4, 4, 4), None),  # a yes needs every search
        (rows(3, 3, 3, 3, 3, 3, 3, 0, 0), None),  # the last one could lift it
        (rows(2, 2, 2, 2, 2, 2, 1, 1, 0), False),  # the last one could not
        (rows(4, 4, 4, 4, 4, 4, 4, 4, 4, 4, stray=4), True),
        (rows(4, 4, 4, 4, 4, 4, 4, 4, 4, 4, stray=5), None),  # the rule may be too loose
        (rows(1, 1, 1, 1, 1, 1, 1, 1, 1, 1, stray=5), False),  # too loose, and still too few
        (rows(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, text=0), None),  # no page text at all
        ({}, None),
    ],
)
def test_the_line(found, answer) -> None:
    said = script.verdict(found)
    assert said["finds products well enough"] is answer
    assert (said["why it cannot tell"] is None) is (answer is not None)


def test_no_result_at_all_is_a_no() -> None:
    nothing = {kind: script.describe(kind, []) for kind in KINDS}
    assert script.verdict(nothing)["finds products well enough"] is False


def test_results_in_another_form_are_unanswered(go) -> None:
    said = {}
    assert go(service([], extra=("not a result",)), said) is False
    assert said[KINDS[0]] == {"error": "ValueError"}
    assert said["answer"]["searches_unanswered"] == 10


def test_an_unanswered_search_is_not_a_search_that_found_nothing(go) -> None:
    said = {}
    assert go(service([], per_kind=3, late=KINDS[:3]), said) is False
    assert said["answer"]["finds products well enough"] is None
    assert said["answer"]["searches_unanswered"] == 3
    assert said["spend"]["outcome_unknown"] == 3


def test_a_refused_key_stops_after_one_request(go) -> None:
    calls, said = [], {}
    assert go(service(calls, status=401), said) is False
    assert len(calls) == 1 and KEY not in json.dumps(said)
    assert said["answer"]["finds products well enough"] is None


def test_the_ceiling_stops_the_next_search(go, monkeypatch) -> None:
    monkeypatch.setattr(script, "PRICE_USD", 0.003)
    calls, said = [], {}
    assert go(service(calls), said) is False
    assert len(calls) == 2 and said[KINDS[2]] == {"not_sent": "the ceiling"}


@pytest.mark.parametrize(
    "changes",
    [
        {"approve": False},
        {"status": "NOT_APPROVED"},
        {"owner_card_id": None},
        {"max_spend_usd": 1},
        {"script_sha256": "0"},
        {"kind": web_live_check.KIND},
        {"kit_sha256": "0"},
    ],
)
def test_any_other_record_sends_nothing(go, tmp_path, changes) -> None:
    calls = []
    with pytest.raises(script.Refused):
        go(service(calls), {}, **changes)
    assert not calls and not list((tmp_path / ".novelty-harness/alpha-evidence").iterdir())


def test_a_wrong_folder_sends_nothing(go, tmp_path) -> None:
    calls = []
    with pytest.raises(script.Refused):
        go(service(calls), {}, places=(tmp_path / "alpha.env", tmp_path))
    assert not calls


@pytest.mark.parametrize("which", ["script", "helpers"])
def test_a_change_in_either_file_needs_a_new_record(monkeypatch, tmp_path, which) -> None:
    before, module = script.digest(), script if which == "script" else web_live_check
    changed = tmp_path / "changed.py"
    changed.write_bytes(Path(module.__file__).read_bytes() + b"\n")
    monkeypatch.setattr(module, "__file__", str(changed))
    assert script.digest() != before


def test_the_frozen_list_and_rule_are_the_ones_committed() -> None:
    """A change here is a new check: it needs a new commit with a reason, before any search."""
    assert script.digest() == "ca9ba1281ed6e571b6594d8c16e00d5ec701857c084e50c87f38c09c999d7376"
