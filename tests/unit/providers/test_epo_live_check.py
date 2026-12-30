"""ADR-151: the live-check script against a made-up service. No network."""

import httpx
import pytest

from scripts import epo_live_check
from tests.unit.providers.test_epo_ops import KEY, PAGE, SECRET, TOKEN


def credentials(tmp_path, text=None, mode=0o600):
    path = tmp_path / "epo-ops.env"
    path.write_text(text or f'EPO_OPS_KEY="{KEY}"\nEPO_OPS_SECRET="{SECRET}"\n')
    path.chmod(mode)
    return path


def service(request: httpx.Request) -> httpx.Response:
    if request.method == "POST":
        return httpx.Response(200, json={"access_token": TOKEN, "expires_in": "1199"})
    q, span = request.url.params["q"], request.url.params["Range"]
    if "qzxvkjw" in q:
        return httpx.Response(404)
    total = 3 if "pd<=" in q else 5
    text = PAGE.replace('total-result-count="5"', f'total-result-count="{total}"')
    if "pd<=" in q:
        text = text.replace("20160512", "20130512").replace("20160608", "20130608")
    if span != "1-25":
        text = text.replace("20150304", "20150305")
    return httpx.Response(200, text=text)


def run(monkeypatch, path, handler=service):
    seen: list[httpx.Request] = []

    def record(request):
        seen.append(request)
        return handler(request)

    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **k: original(transport=httpx.MockTransport(record), **k)
    )

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr("novelty_harness.providers.http.asyncio.sleep", no_wait)
    original_runtime = epo_live_check.HTTPRuntime
    monkeypatch.setattr(
        epo_live_check, "HTTPRuntime", lambda c, **k: original_runtime(c, sleeper=no_wait, **k)
    )
    return epo_live_check.main(["--credentials", str(path)]), seen


def test_it_passes_on_a_service_as_described_and_prints_no_secret(
    tmp_path, monkeypatch, capsys
) -> None:
    code, seen = run(monkeypatch, credentials(tmp_path))
    out = capsys.readouterr().out
    assert code == 0 and out.rstrip().endswith("PASS")
    assert len(seen) == 7 <= epo_live_check.MAX_REQUESTS
    for private in (KEY, SECRET, TOKEN, "bimetal"):
        assert private not in out


def test_it_says_so_when_the_date_limit_is_ignored(tmp_path, monkeypatch, capsys) -> None:
    def ignores_dates(request):
        return service(request) if request.method == "POST" else httpx.Response(200, text=PAGE)

    code, _ = run(monkeypatch, credentials(tmp_path), ignores_dates)
    out = capsys.readouterr().out
    assert code == 1 and '"every patent is dated within the limit": false' in out


@pytest.mark.parametrize(("joined", "answer"), [("7", "false"), ("10000", "null"), ("x", "null")])
def test_words_read_as_a_phrase_or_a_capped_total_do_not_pass(
    tmp_path, monkeypatch, capsys, joined, answer
) -> None:
    def other_total(request):
        found = service(request)
        if request.method == "GET" and "ta=robot" in request.url.params["q"]:
            return httpx.Response(200, text=PAGE.replace('count="5"', f'count="{joined}"'))
        return found

    code, _ = run(monkeypatch, credentials(tmp_path), other_total)
    out = capsys.readouterr().out
    assert code == 1 and f"\"words are joined by AND under 'all'\": {answer}" in out


def test_it_stops_at_its_request_limit_and_says_so(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(epo_live_check, "MAX_REQUESTS", 3)
    code, seen = run(monkeypatch, credentials(tmp_path))
    out = capsys.readouterr().out
    assert code == 1 and len(seen) == 3 and '"requests sent": 3' in out


@pytest.mark.parametrize(
    ("text", "mode"),
    [
        (None, 0o644),
        (f"EPO_OPS_KEY={KEY}\n", 0o600),
        (f"EPO_OPS_KEY={KEY}\nEPO_OPS_SECRET={SECRET}\nOTHER=1\n", 0o600),
        (f"EPO_OPS_KEY={KEY}\nEPO_OPS_SECRET=\n", 0o600),
    ],
)
def test_a_loose_or_odd_file_is_refused_without_its_values(
    tmp_path, monkeypatch, capsys, text, mode
) -> None:
    code, seen = run(monkeypatch, credentials(tmp_path, text, mode))
    out = capsys.readouterr().out
    assert code == 2 and seen == [] and KEY not in out and SECRET not in out


def test_a_file_that_is_not_text_is_refused_without_a_byte_of_it(
    tmp_path, monkeypatch, capsys
) -> None:
    path = credentials(tmp_path)
    path.write_bytes(path.read_bytes() + b"\xff")
    code, seen = run(monkeypatch, path)
    out = capsys.readouterr().out
    assert code == 2 and seen == []
    assert out == "REFUSED: credentials file must be plain UTF-8 text\n"


def test_an_unexpected_error_shows_only_its_kind(tmp_path, monkeypatch, capsys) -> None:
    def broken(path):
        raise ValueError(KEY)

    monkeypatch.setattr(epo_live_check, "read_credentials", broken)
    code, _ = run(monkeypatch, credentials(tmp_path))
    assert code == 2 and capsys.readouterr().out == "STOPPED: ValueError\n"
