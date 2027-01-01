"""ADR-153 (Proposed): what a web search source does and hands on."""

from datetime import date
from typing import Literal, Protocol, runtime_checkable

from pydantic import ConfigDict, Field

from novelty_harness.domain.base import ContractModel


class WebPage(ContractModel):
    """One result with the page's own words. The service's snippet and summary are left
    out on purpose: they may not be the page's words, so nothing may be quoted from them."""

    model_config = ConfigDict(frozen=True)
    address: str
    title: str
    text: str
    stated_date: str | None = None  # the service's "publication time"; may be the last edit


class WebAnswer(ContractModel):
    """What came of one search.

    ``EMPTY`` is its own state. The service answered a made-up phrase with ten results, so
    neither an empty answer nor a full one says anything about what exists."""

    model_config = ConfigDict(frozen=True)
    state: Literal["ANSWERED", "EMPTY", "FAILED"]
    results: int = Field(default=0, ge=0)
    pages: tuple[WebPage, ...] = ()
    without_address: int = Field(default=0, ge=0)
    without_text: int = Field(default=0, ge=0)
    failure: str | None = None


@runtime_checkable
class WebSearch(Protocol):
    """One paid search for one phrase. Whoever searches the web knows this, never a
    concrete source."""

    async def ask(self, phrase: str, *, cutoff: date | None = None) -> WebAnswer: ...
