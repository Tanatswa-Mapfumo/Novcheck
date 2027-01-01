"""ADR-153 (Proposed): web pages from DeepSeek's own search. No run uses it.

One host, and no website is contacted: the service returns the page text. What leaves the
machine is a short product phrase and, for a dated test run, a date. Every search costs
money, so each is written to a journal before it is sent, there are no retries, and a
journal that exists already is refused. A search whose outcome is unknown counts as paid.

The live check of 1 January 2027 found: ``before:`` kept later and undated pages out;
quotation marks do not hold results to a phrase; ``after:`` could not be told. So only
``before:`` is ever added, and a phrase with an operator or a quotation mark is refused.
"""

from __future__ import annotations

import asyncio
import html
import json
import os
import re
import unicodedata
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Final, cast
from urllib.parse import urlsplit

import httpx
from pydantic import JsonValue, SecretStr, TypeAdapter

from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.ports.web import WebAnswer, WebPage
from novelty_harness.providers.errors import FailureCategory, provider_error

NAME: Final = "deepseek-web"
URL: Final = "https://api.deepseek.com/v1/tools/search"
PRICE_USD: Final = 0.75 / 1000  # a search, on 29 December 2026; an empty one may cost it too
COUNT: Final = 20  # the product check's yes was measured with 20 results and page text
MAX_SEARCHES: Final = 22
MAX_WORDS: Final = 8
MAX_LETTERS: Final = 80
MAX_BYTES: Final = 32 * 1024 * 1024
MAX_PAGE_TEXT: Final = 200_000
_PHRASE: Final = re.compile(r"[^\W_]+(?:[-'’.+&][^\W_]+)*")
_OPERATORS: Final = {"AND", "OR", "NOT", "NEAR"}
_MOST_DIGITS: Final = 5  # more may be the number of a work or a patent
_ERROR_FIELDS: Final = ("error", "errors", "detail", "code", "status", "msg", "message")
_FINE: Final = {"0", "200", "ok", "success", "none", "false", "[]", "{}", ""}
# After one of these every later search would fail the same way, or should not be sent.
_STOPS: Final = {
    401: FailureCategory.AUTHENTICATION_FAILURE,
    402: FailureCategory.QUOTA_EXHAUSTED,
    403: FailureCategory.AUTHORIZATION_FAILURE,
    429: FailureCategory.RATE_LIMITED,
}


def product_phrase(text: str) -> str:
    """The phrase as it may leave the machine, or ``ValueError``.

    At most eight plain words: no quotation mark, operator, address, line break or long
    number. Code cannot tell a short sentence of the idea from the name of a kind of
    product; whoever writes the phrases must see to that."""
    words = text.split(" ")
    if len(text) > MAX_LETTERS or len(words) > MAX_WORDS:
        raise ValueError("a web search phrase has at most eight words and 80 characters")
    if not all(_PHRASE.fullmatch(word) for word in words):
        raise ValueError("a web search phrase is plain words, one space apart")
    if _OPERATORS & set(words) or sum(c.isdigit() for c in text) > _MOST_DIGITS:
        raise ValueError("a web search phrase holds no operator and no long number")
    return text


class DeepSeekWebSource:
    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: SecretStr,
        journal: Path,
        max_searches: int = MAX_SEARCHES,
        seconds_left: Callable[[], float] = lambda: 60.0,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if not 1 <= max_searches <= MAX_SEARCHES:
            raise ValueError(f"a run sends 1 to {MAX_SEARCHES} web searches")
        if re.fullmatch(r"[!-~]+", api_key.get_secret_value()) is None:
            raise ValueError("the web search needs a key of plain signs")
        self.client, self._key, self.journal = client, api_key, journal
        self.max_searches, self.seconds_left, self.clock = max_searches, seconds_left, clock
        self.sent = 0
        self.stopped: FailureCategory | None = None
        # A second start must not pay again for what a first one may have sent.
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        os.close(os.open(journal, flags, 0o600))

    @property
    def highest_cost_usd(self) -> float:
        return round(self.sent * PRICE_USD, 5)

    def _note(self, number: int, **row: JsonValue) -> None:
        line = json.dumps({**row, "search": number, "at": self.clock().isoformat()})
        with os.fdopen(
            os.open(self.journal, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW), "w", encoding="utf-8"
        ) as file:
            file.write(line + "\n")
            file.flush()
            os.fsync(file.fileno())

    async def ask(self, phrase: str, *, cutoff: date | None = None) -> WebAnswer:
        """One paid search. ``cutoff`` is for a dated test run: pages up to and with that
        day are asked for. The caller's own date guard still checks every page.

        Raises ``ValueError`` for a phrase that may not be sent, ``BudgetExhausted`` at the
        limit of searches or time, and ``ProviderError`` when no further search should be
        sent. Any other failure is an answer with the state ``FAILED``."""
        query = product_phrase(phrase)
        if cutoff is not None:
            query += f" before:{(cutoff + timedelta(days=1)).isoformat()}"
        if self.stopped is not None:
            raise provider_error(NAME, self.stopped, "the web search was stopped before")
        if self.sent >= self.max_searches:
            raise BudgetExhausted("the run's web searches are used up")
        left = self.seconds_left()
        if left <= 0:
            raise BudgetExhausted("the time for web searches is used up")
        self.sent += 1
        number = self.sent
        self._note(
            number, state="SENDING", query=query, highest_cost_usd=round(self.sent * PRICE_USD, 5)
        )
        seconds = min(left, 60.0)
        try:
            async with asyncio.timeout(seconds):  # the whole search, not each read of it
                status, body = await self._post(query, seconds)
        except (TimeoutError, httpx.TimeoutException):
            return self._failed(number, FailureCategory.TIMEOUT)
        except httpx.HTTPError:
            return self._failed(number, FailureCategory.TRANSPORT_FAILURE)
        if status != 200:
            if status in _STOPS:
                self.stopped = _STOPS[status]
                self._note(number, state="REFUSED", status=status)
                raise provider_error(NAME, self.stopped, "the web search was refused")
            return self._failed(
                number,
                FailureCategory.SERVER_FAILURE if status >= 500 else FailureCategory.BAD_REQUEST,
                status,
            )
        read = self._read(body)
        if read is None:
            return self._failed(number, FailureCategory.PARSE_FAILURE, status)
        answer, scores = read
        self._note(
            number,
            state=answer.state,
            status=status,
            results=answer.results,
            pages=len(answer.pages),
            without_address=answer.without_address,
            without_text=answer.without_text,
            # For later study only. Nothing reads them: one search scores its pages alike.
            lowest_score=min(scores, default=None),
            highest_score=max(scores, default=None),
        )
        return answer

    async def _post(self, query: str, seconds: float) -> tuple[int, bytes | None]:
        """The body is None when it is larger than any honest answer."""
        async with self.client.stream(
            "POST",
            URL,
            json={"query": query, "count": COUNT, "need_content": True},
            headers={"Authorization": f"Bearer {self._key.get_secret_value()}"},
            timeout=seconds,
            follow_redirects=False,
        ) as response:
            body = bytearray()
            async for part in response.aiter_bytes():
                body += part
                if len(body) > MAX_BYTES:
                    return response.status_code, None
            return response.status_code, bytes(body)

    def _failed(
        self, number: int, category: FailureCategory, status: int | None = None
    ) -> WebAnswer:
        self._note(number, state="FAILED", failure=category.value, status=status)
        return WebAnswer(state="FAILED", failure=category.value)

    def _read(self, body: bytes | None) -> tuple[WebAnswer, list[float]] | None:
        """The answer, and the service's scores for the journal. None when it has another
        form than expected: that is a failure, never "found nothing"."""
        try:
            data = TypeAdapter[JsonValue](JsonValue).validate_json(body or b"")
        except ValueError:
            return None
        rows = data.get("results") if isinstance(data, dict) else None
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            return None
        if (
            not rows
            and isinstance(data, dict)
            and any(str(data.get(f)).casefold() not in _FINE for f in _ERROR_FIELDS)
        ):
            return None
        pages: list[WebPage] = []
        no_address = no_text = 0
        for row in cast(list[dict[str, JsonValue]], rows):
            address, text = self._address(row.get("url")), self._words(row.get("content"))
            if not _web_address(address):
                no_address += 1
            elif not text:
                no_text += 1
            else:
                pages.append(
                    WebPage(
                        address=address,
                        title=self._words(row.get("title")),
                        text=text[:MAX_PAGE_TEXT],
                        stated_date=self._words(row.get("date"))[:40] or None,
                    )
                )
        answer = WebAnswer(
            state="ANSWERED" if rows else "EMPTY",
            results=len(rows),
            pages=tuple(pages),
            without_address=no_address,
            without_text=no_text,
        )
        scores = [row.get("rerank_score") for row in cast(list[dict[str, JsonValue]], rows)]
        return answer, [
            float(s) for s in scores if isinstance(s, int | float) and not isinstance(s, bool)
        ]

    def _address(self, value: JsonValue) -> str:
        """As it is: an address must still open the page."""
        text = value.strip() if isinstance(value, str) else ""
        return text.replace(self._key.get_secret_value(), "[REDACTED]")

    def _words(self, value: JsonValue) -> str:
        """One line of text, without codes for signs, invisible signs, or our key should
        the service ever send it back."""
        if not isinstance(value, str):
            return ""
        text = unicodedata.normalize("NFC", html.unescape(html.unescape(value)))
        text = "".join(c for c in text if unicodedata.category(c) != "Cf")
        return " ".join(text.replace(self._key.get_secret_value(), "[REDACTED]").split())


def _web_address(address: str) -> bool:
    try:
        parts = urlsplit(address)
        _ = parts.port  # an impossible port raises
        return parts.scheme in {"http", "https"} and bool(parts.hostname)
    except ValueError:
        return False
