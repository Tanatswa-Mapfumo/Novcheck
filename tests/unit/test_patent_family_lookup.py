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
    "authors": ["Ann Oldname", "Newname, Bo"],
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
            "in any": page(patent("EP9000002A1", 7, title="Bimetal latch"), patent("US90001A1", 8)),
            "ta all": page(patent("US9000001A1", 7, title="Latch")),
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


def test_nothing_found_is_a_complete_answer(tmp_path, monkeypatch) -> None:
    code, found, _ = go(tmp_path, monkeypatch, Office({}))
    assert code == 0 and found["works"] == [{"id": "D1", "searched": True, "families": []}]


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
