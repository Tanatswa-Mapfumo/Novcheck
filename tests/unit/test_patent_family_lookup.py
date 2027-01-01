"""ADR-152: the exclusion lookup, on hand-made answers. No network, no key."""

import json
import stat

import httpx
import pytest

from scripts import patent_family_lookup as lookup
from tests.integration.test_patent_step import EMPTY, Office, page, patent

WORK = {
    "id": "D1",
    "title": "A bimetal latch for thermal relays",
    "authors": ["Oldname, Ann", "Newname, Bo"],
}


def go(tmp_path, monkeypatch, office, works=None, **options):
    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **k: original(transport=httpx.MockTransport(office), **k)
    )
    monkeypatch.setattr("novelty_harness.providers.epo_ops.SECONDS_BETWEEN", 0.0)
    monkeypatch.setattr("novelty_harness.providers.http.asyncio.sleep", no_sleep)
    keys = tmp_path / "epo-ops.env"
    keys.write_text("EPO_OPS_KEY=made-up-1\nEPO_OPS_SECRET=made-up-2\n")
    keys.chmod(0o600)
    (tmp_path / "works.json").write_text(json.dumps([WORK] if works is None else works))
    out = tmp_path / "families.json"
    arguments = ["--credentials", str(keys), "--works", str(tmp_path / "works.json")]
    arguments += ["--out", str(out)]
    for name, value in options.items():
        arguments += [f"--{name.replace('_', '-')}", str(value)]
    code = lookup.main(arguments)
    return code, json.loads(out.read_text()) if out.exists() else None, out


async def no_sleep(_seconds) -> None:
    return None


def test_both_searches_are_sent_and_the_families_listed(tmp_path, monkeypatch, capsys) -> None:
    office = Office(
        {
            "in any": told(patent("EP9000002A1", 7, title="Bimetal latch"), patent("US90001A1", 8)),
            "ta all": told(patent("US9000001A1", 7, title="Latch")),
        }
    )
    code, found, out = go(tmp_path, monkeypatch, office)
    assert office.queries == [
        'ta all "bimetal latch thermal relays"',
        'in any "oldname newname" and ta any "bimetal thermal relays"',
    ]
    assert code == 0 and found["complete"] is True
    (row,) = found["works"]
    assert [f["family"] for f in row["families"]] == ["7", "8"]
    assert row["families"][0]["found_by"] == ["title", "authors"]
    assert len(row["families"][0]["patents"]) == 2
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    printed = capsys.readouterr().out.casefold()
    assert "latch" not in printed and "oldname" not in printed and "made-up" not in printed


def told(*records):
    return page(f'<biblio-search total-result-count="{len(records)}"/>', *records)


def test_nothing_found_is_a_complete_answer(tmp_path, monkeypatch) -> None:
    code, found, _ = go(tmp_path, monkeypatch, Office({}))
    (row,) = found["works"]
    assert code == 0 and row["searched"] is True
    assert row["families"] == [] and row["problems"] == []


@pytest.mark.parametrize("answer", [httpx.Response(500), httpx.Response(403), None])
def test_a_failed_or_unsent_search_is_not_complete(tmp_path, monkeypatch, answer) -> None:
    works = [WORK, WORK | {"id": "D2"}]
    office = Office({"in any": answer or EMPTY})
    options = {"max_requests": 2} if answer is None else {}
    code, found, _ = go(tmp_path, monkeypatch, office, works, **options)
    assert code == 1 and found["complete"] is False
    assert [r["searched"] for r in found["works"]] == [False, False]


@pytest.mark.parametrize("works", [[], [WORK, WORK], [{"id": "x"}]])
def test_a_bad_works_file_is_refused_without_quoting_it(
    tmp_path, monkeypatch, capsys, works
) -> None:
    code, found, _ = go(tmp_path, monkeypatch, Office({}), works)
    assert code == 2 and found is None
    assert "REFUSED: the works file" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("author", "names"),
    [
        ("Li, Wei", ("li",)),
        ("E, Weinan", ("e",)),
        ("M\u00fcller, J.", ("muller", "mueller")),
        ("Mu\u0308ller, J.", ("muller", "mueller")),
        ("Wa\u0142\u0119sa, \u0141.", ("walesa",)),
        ("\u00d8ster, B", ("oster", "oester")),
        ("van der Berg, Jo", ("berg",)),
        ("Le, Van", ("le",)),
        ("Garc\u00eda M\u00e1rquez, G", ("garcia", "marquez")),
        ("Smith, John, Jr.", ("smith",)),
        ("Anderson, Andy", ("anderson",)),
        ("Smith, J.; Wu, B.", ()),
        ("Smith, J., Wu, B.", ()),
        ("Smith, John and Wu, Bo", ()),
        ("Smith, John and Bo", ()),
        ("Smith, J. et al.", ()),
        ("O'Neil, A", ("oneil",)),
        ("Smith Jr., John", ("smith",)),
        ("Smith-Jones, B", ("smith-jones",)),
        ("Wei Li", ()),
        ("Smith J", ()),
        ("Li W.", ()),
        ("John Smith, Jr.", ()),
        ("Smith,", ()),
        ("\u674e, \u4f1f", ()),
        ("", ()),
    ],
)
def test_only_a_sure_family_name_is_used_however_short(author, names) -> None:
    assert lookup.family_names(author) == names


@pytest.mark.parametrize(
    "authors", [[], ["\u674e\u4f1f"], ["\u674e\u4f1f", "Smith, A"], ["Smith, A", "Smith J"]]
)
def test_an_author_who_cannot_be_searched_is_named(tmp_path, monkeypatch, authors) -> None:
    code, found, _ = go(tmp_path, monkeypatch, Office({}), [WORK | {"authors": authors}])
    (row,) = found["works"]
    assert code == 1 and found["complete"] is False and row["searched"] is False
    assert [p for p in row["problems"] if p.startswith("authors:")] == row["problems"] != []


def test_every_author_is_searched(tmp_path, monkeypatch) -> None:
    names = ["ash", "birch", "cedar", "dogwood", "elm", "fir", "gum", "hazel", "ivy", "yew"]
    office = Office({})
    code, found, _ = go(
        tmp_path, monkeypatch, office, [WORK | {"authors": [f"{n}, A" for n in names]}]
    )
    assert code == 0 and len(office.queries) == 3
    assert office.queries[1].startswith('in any "ash birch cedar dogwood elm fir gum hazel" ')
    assert office.queries[2].startswith('in any "ivy yew" ')


def counted(total, received, twice=0):
    records = [patent(f"EP9{n:06}A1", n + 1) for n in range(received)]
    records += records[:twice]
    return page(f'<biblio-search total-result-count="{total}"/>', *records)


@pytest.mark.parametrize(
    ("total", "received", "searched"),
    [(100, 100, True), (101, 100, False), (80, 25, False), (3, 3, True), ("", 100, False)],
)
def test_too_many_matches_are_narrowed_and_a_cut_is_named(
    tmp_path, monkeypatch, total, received, searched
) -> None:
    office = Office(
        {"ta any": lambda: counted(5000, 100), "in any": lambda: counted(total, received)}
    )
    _, found, _ = go(tmp_path, monkeypatch, office)
    assert office.queries[1:] == [
        'in any "oldname newname" and ta any "bimetal thermal relays"',
        'in any "oldname newname" and ta all "bimetal thermal"',
    ]
    (row,) = found["works"]
    assert row["searched"] is searched
    assert row["problems"] == ([] if searched else ["authors: not read to the end"])
    assert [(a["matches"], a["received"]) for a in row["answers"][1:]] == [
        (5000, 100),
        (total or None, received),
    ]


def test_a_match_without_title_or_text_is_still_listed(tmp_path, monkeypatch) -> None:
    office = Office({"in any": told(patent("EP9000002A1", 7, title="", text=""))})
    code, found, _ = go(tmp_path, monkeypatch, office)
    (row,) = found["works"]
    assert code == 0 and row["families"][0]["family"] == "7"
    assert row["families"][0]["patents"][0]["number"] == "EP9000002A1"


@pytest.mark.parametrize("answer", [page(), counted(30, 25, twice=5)])
def test_no_result_page_and_repeats_are_not_read_to_the_end(tmp_path, monkeypatch, answer) -> None:
    code, found, _ = go(tmp_path, monkeypatch, Office({"in any": answer}))
    assert code == 1 and found["works"][0]["problems"] == ["authors: not read to the end"]
