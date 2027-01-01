"""Crossref's abstracts for works OpenAlex has without one. Every work here is made up."""

import json
from urllib.parse import unquote

import httpx
import pytest

from scripts import crossref_abstract_measure as script
from tests.unit import test_deep_search_measures as deep

args = deep.args
LONG = "<jats:title>Abstract</jats:title><jats:p>" + "A kettle that whistles. " * 8 + "</jats:p>"


def bare(number, doi=True, **more):
    name = f"https://doi.org/10.1000/Made.{number}" if doi else None
    return deep.work(number, text="", doi=name, **more)


@pytest.fixture
def ready(args):
    """OpenAlex's saved answers: one keyword query of each idea has twelve results."""

    def answer(params):
        if not params.get("search", "").startswith("first") or "P1 0" not in params["search"]:
            return deep.nearest(params, [])
        rows = [bare(n) for n in range(100, 107)]
        rows += [bare(107, doi=False), deep.work(108), bare(109, day="2025-01-01"), bare(110)]
        return [*rows, bare(111), bare(112)]

    assert deep.fetch(args, deep.Service(answer=answer))["left"] == 0
    args.answers, args.out, args.send = args.out, args.out.parent / "crossref-abstracts", True
    return args


class Crossref:
    def __init__(self, special=None):
        self.special, self.sent = special or {}, []

    def __call__(self, request):
        assert request.url.host == "api.crossref.org" and request.method == "GET"
        doi = unquote(request.url.raw_path.decode()).removeprefix("/works/")
        self.sent.append(doi)
        number = int(doi.rsplit(".", 1)[1])
        said = self.special.get(number, None)
        if isinstance(said, httpx.Response):
            return said
        message = {"DOI": doi.upper(), "type": "journal-article", "title": ["SECRET TITLE"]}
        return httpx.Response(200, json={"message": message | (said or {})})


def run(args, service, slept=None):
    return script.run(
        args,
        transport=httpx.MockTransport(service),
        sleep=(slept if slept is not None else []).append,
    )


def test_it_asks_once_for_each_work_without_text_and_counts(ready, capsys) -> None:
    service, slept = (
        Crossref(
            {
                100: {"abstract": LONG},
                101: {"abstract": "<p>Short.</p>"},
                102: httpx.Response(404, text="Resource not found."),
                104: {"abstract": LONG.replace("jats:", "")},
                103: {"type": "SECRET TYPE"},
            }
        ),
        [],
    )
    said = run(ready, service, slept)
    first = said["groups"]["first ten"]
    # Ten after the guard: 100 to 108 and 110; one has text, one no DOI.
    assert (first["works"], first["without_an_abstract_at_openalex"]) == (10, 9)
    assert (first["of_these_with_a_doi"], first["chosen"], first["answered"]) == (8, 8, 8)
    assert (first["held_by_crossref"], first["with_an_abstract"], first["share"]) == (7, 1, 0.143)
    assert (first["abstract_too_short"], first["same_text_again"]) == (1, 1)
    assert first["held_by_type"] == {"?": 1, "journal-article": 6}
    assert (first["doi_prefixes"], first["doi_prefixes_with_an_abstract"]) == (1, 1)
    # The design keeps the later ones too; each DOI is asked once for both groups.
    assert said["groups"]["kept"]["chosen"] == said["to_ask"] == len(service.sent) == 10
    assert len(set(service.sent)) == 10 and slept == [1.0] * 10
    assert service.sent == sorted(service.sent, key=script.order)
    assert said["left"] == 0 and said["mark"].startswith("too few works held")
    assert "SECRET" not in json.dumps(said) and "10.1000" not in json.dumps(said)
    again = run(ready, service)
    assert len(service.sent) == 10 and again["groups"] == said["groups"]
    assert again["this_run"] == {"sent": 0, "failed": {}, "stopped": None}


def test_without_send_nothing_is_sent_or_written(ready) -> None:
    ready.send = False
    service = Crossref()
    said = run(ready, service)
    assert (said["to_ask"], said["left"], said["this_run"]) == (10, 10, None)
    assert service.sent == [] and not ready.out.exists()


def test_a_failure_is_not_saved_and_asked_again_by_the_next_run(ready) -> None:
    service = Crossref({100: httpx.Response(503), 104: {"DOI": "10.1000/other"}})
    said = run(ready, service)
    assert said["this_run"]["failed"] == {"HTTP 503": 1, "ANOTHER_WORK": 1} and said["left"] == 2
    assert run(ready, (healthy := Crossref()))["left"] == 0 and len(healthy.sent) == 2


def test_dois_that_cannot_be_read_do_not_stop_it(ready) -> None:
    moved = httpx.Response(301, headers={"location": "https://elsewhere.example/"})
    service = Crossref(dict.fromkeys((100, 101, 102, 103), moved))
    said = run(ready, service)
    assert len(service.sent) == 10 and said["this_run"]["failed"] == {"HTTP 301": 4}


@pytest.mark.parametrize(
    "answer, sent",
    [
        (httpx.Response(429), 1),
        (httpx.Response(500), 5),
        (httpx.Response(403), 1),
        (httpx.Response(200, text="<html>Sign in</html>"), 5),
        (httpx.Response(404, text="<html>No such page</html>"), 5),
    ],
)
def test_it_stops_when_crossref_refuses_or_fails(ready, answer, sent) -> None:
    service = Crossref(dict.fromkeys(range(100, 120), answer))
    said = run(ready, service)
    assert len(service.sent) == sent and said["this_run"]["stopped"] and said["left"] == 10


def test_old_failures_do_not_block_the_works_never_asked(ready, monkeypatch) -> None:
    monkeypatch.setattr(script, "FAILURES_IN_A_ROW", 2)
    learn = Crossref()
    ready.out, place = ready.out.parent / "other", ready.out
    run(ready, learn)
    ready.out = place
    number = [int(d.rsplit(".", 1)[1]) for d in learn.sent]
    bad = {n: httpx.Response(301) for n in (number[0], number[2])}
    run(ready, Crossref({**bad, number[4]: httpx.Response(429)}))
    assert run(ready, Crossref(bad))["left"] == 3  # the one Crossref refused comes after them
    assert run(ready, Crossref(bad))["left"] == 2


def test_the_limit_of_requests_holds_over_all_runs(ready, monkeypatch) -> None:
    monkeypatch.setattr(script, "MAX_REQUESTS", 6)
    down = Crossref(dict.fromkeys(range(100, 120), httpx.Response(500)))
    run(ready, down)
    service = Crossref()
    said = run(ready, service)
    assert len(service.sent) == 1 and said["requests_in_all"] == 6
    assert "6 requests" in said["this_run"]["stopped"]
    assert run(ready, service)["this_run"]["sent"] == 0


def test_it_needs_all_answers_and_a_folder_of_its_own(ready) -> None:
    for place in (
        ready.answers,
        ready.answers / "inside",
        ready.answers.parent.parent,
        ready.test_dir,
    ):
        ready.out, good = place, ready.out
        with pytest.raises(script.Refused):
            run(ready, Crossref())
        ready.out = good
    next(iter((ready.answers / "answers").iterdir())).unlink()
    service = Crossref()
    with pytest.raises(script.Refused, match="not saved yet|of OpenAlex"):
        run(ready, service)
    assert service.sent == []


def test_a_link_that_two_dots_hide_is_refused(ready, tmp_path) -> None:
    (tmp_path / "elsewhere" / "deep").mkdir(parents=True)
    link = ready.out.parent / "link"
    link.symlink_to(tmp_path / "elsewhere" / "deep")
    service = Crossref()
    for name in ("out", "answers", "test_dir", "gold"):
        good = getattr(ready, name)
        for way in (link / ".." / "out", link):
            setattr(ready, name, way)
            with pytest.raises(script.Refused, match="link"):
                run(ready, service)
        setattr(ready, name, good)
    assert service.sent == [] and not (tmp_path / "elsewhere" / "out").exists()
    ready.out = ready.out.parent / "none" / ".." / ready.out.name  # two dots, no link
    assert run(ready, service)["left"] == 0


@pytest.mark.parametrize(
    "chosen, answered, held, found, said",
    [
        (150, 150, 100, 4, "under"),
        (150, 150, 100, 5, "5% to"),
        (150, 150, 100, 15, "5% to"),
        (150, 150, 100, 16, "over"),
        (150, 150, 59, 59, "too few works held"),
        (150, 134, 100, 50, "nothing"),
        (150, 135, 100, 50, "over"),
    ],
)
def test_the_marks(chosen, answered, held, found, said) -> None:
    counts = {"answered": answered, "held_by_crossref": held, "with_an_abstract": found}
    assert script.verdict(chosen, counts).startswith(said)


def test_what_counts_as_an_abstract() -> None:
    assert script.text_of(LONG) and not script.text_of(None)
    assert not script.text_of("<jats:p " + "x" * 500 + "/>&#160;")
    assert script.text_of("<p>" + "水" * 100 + "</p>") and not script.text_of("a" * 99)
