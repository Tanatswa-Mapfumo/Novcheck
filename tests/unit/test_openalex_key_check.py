"""ADR-157: the one free request that shows whether the key works. Offline."""

import httpx
import pytest

from scripts import openalex_key_check as script

SECRET = "not-a-real-key-0123456789"


@pytest.mark.parametrize(
    ("answer", "accepted"),
    [
        (httpx.Response(200, json={"api_key": SECRET, "limits": {"daily": 1.0, SECRET: 2}}), True),
        (httpx.Response(200, json={"api_key": SECRET}), False),
        (httpx.Response(200, text=SECRET), False),
        (httpx.Response(403, json={"error": "key_not_activated", "api_key": SECRET}), False),
        (httpx.Response(302, headers={"location": "https://elsewhere.test/"}), False),
    ],
)
def test_it_sends_one_request_and_prints_numbers_only(tmp_path, answer, accepted) -> None:
    path = tmp_path / "openalex.env"
    path.write_text(f"OPENALEX_API_KEY={SECRET}\n")
    path.chmod(0o600)
    sent = []

    def respond(request):
        sent.append(request)
        return answer

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        ok, said = script.check(path, client)
    assert ok is accepted and SECRET not in said
    assert ("limits.daily: 1.0" in said) is accepted
    (request,) = sent
    assert str(request.url) == script.LIMITS
    assert request.headers["authorization"] == f"Bearer {SECRET}"


def test_a_key_of_small_letters_is_not_printed_as_a_name(tmp_path) -> None:
    path = tmp_path / "openalex.env"
    path.write_text("OPENALEX_API_KEY=madeupkeyletters\n")
    path.chmod(0o600)
    answer = httpx.Response(200, json={"madeupkeyletters": 5, "daily": 1})
    with httpx.Client(transport=httpx.MockTransport(lambda _: answer)) as client:
        assert script.check(path, client) == (True, "status 200\ndaily: 1")


def test_a_missing_or_open_file_sends_nothing(tmp_path, capsys) -> None:
    assert script.main([str(tmp_path / "openalex.env")]) == 1
    (tmp_path / "openalex.env").write_text(f"OPENALEX_API_KEY={SECRET}\n")
    (tmp_path / "openalex.env").chmod(0o644)
    assert script.main([str(tmp_path / "openalex.env")]) == 1
    printed = capsys.readouterr().out
    assert printed.count("REFUSED or no answer") == 2 and SECRET not in printed
