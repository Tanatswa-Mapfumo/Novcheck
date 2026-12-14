import re
from dataclasses import dataclass
from datetime import date
from typing import Literal, Protocol, Self
from urllib.parse import urlsplit

from pydantic import ConfigDict, Field, JsonValue, model_validator

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.domain.ids import QueryId
from novelty_harness.research.models import SearchIntent


class CompiledProviderQuery(ContractModel):
    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["compiled-query-v1"] = "compiled-query-v1"
    query_id: QueryId
    provider_name: NonBlankText
    evidence_family: EvidenceFamily
    endpoint: NonBlankText
    method: Literal["GET", "POST"]
    params: dict[str, JsonValue] = Field(default_factory=dict)
    body: dict[str, JsonValue] | None = None
    headers_profile: NonBlankText | None = None
    compilation_notes: tuple[NonBlankText, ...] = ()

    @model_validator(mode="after")
    def safe_request(self) -> Self:
        url = urlsplit(self.endpoint)
        if url.scheme != "https" or not url.netloc or url.query or url.username or url.fragment:
            raise ValueError("compiled endpoint must be a credential-free HTTPS endpoint")

        def inspect(value: JsonValue) -> None:
            if isinstance(value, dict):
                for key, child in value.items():
                    if key.casefold() in {
                        "api_key",
                        "token",
                        "access_token",
                        "authorization",
                        "mailto",
                        "email",
                        "password",
                    }:
                        raise ValueError(
                            "credentials and personal identification stay outside artifacts"
                        )
                    inspect(child)
            elif isinstance(value, list):
                for child in value:
                    inspect(child)

        inspect(self.params)
        inspect(self.body)
        return self


class ProviderQueryCompiler(Protocol):
    def compile(self, intent: SearchIntent, *, as_of: date) -> CompiledProviderQuery: ...


def compile_intent(
    compiler: ProviderQueryCompiler, intent: SearchIntent, *, as_of: date
) -> CompiledProviderQuery:
    compiled = CompiledProviderQuery.model_validate(
        compiler.compile(intent.model_copy(deep=True), as_of=as_of).model_dump()
    )
    if compiled.query_id != intent.query_id or compiled.evidence_family != intent.evidence_family:
        raise ValueError("compiled query must preserve intent identity and family")
    return compiled


# ADR-061: the provider query contract. One source of truth, kept here because both the
# provider compilers and research/ may import this module (research/ may not import
# novelty_harness.providers). The Crossref compiler refuses text matching this pattern
# (and Semantic Scholar a subset of it); OpenAlex and Crossref refuse any filters.
BOOLEAN_OR_PROXIMITY = re.compile(r'\b(?:AND|OR|NOT)\b|\bNEAR/|"\s*~\s*\d+')


@dataclass(frozen=True, slots=True)
class ProviderQueryContract:
    """What every wired keyword-search compiler accepts (reference profile).

    ``violation`` refuses exactly what the OpenAlex or Crossref compiler refuses for a
    scholarly intent (tests/unit/research/test_provider_query_contract.py checks this
    against the compilers). ``statement`` is the plain text given to the model.
    """

    version: str
    statement: str

    def violation(self, intent: SearchIntent) -> str | None:
        if intent.filters:
            return "filters"
        if BOOLEAN_OR_PROXIMITY.search(intent.text):
            return "boolean_or_proximity"
        return None


PROVIDER_QUERY_CONTRACT = ProviderQueryContract(
    version="provider-query-contract-v1",
    statement="""Provider query contract (provider-query-contract-v1). Each query text is
sent unchanged to keyword relevance search (OpenAlex works search and Crossref
bibliographic search). Write plain keyword text: words and short phrases only.
- No Boolean operators: never write AND, OR or NOT in capitals; the providers refuse
such a query. To search alternatives, write separate queries, not one joined with OR.
- No proximity operators: no NEAR/n and no ~n after a quoted phrase. No grouping
parentheses, field tags or wildcards either; no provider gives them a meaning.
- No filters: every intent's filters object is empty. The providers accept no filters,
so date, language, document-type or venue restrictions cannot be expressed. The system
itself applies the assessment's date cutoff to every query. This overrides any other
instruction about filters.
- A double-quoted phrase is passed through unchanged: OpenAlex matches it as an exact
phrase and Crossref ignores the quote marks. Quote only a fixed multi-word term.
A review issue that asks for Boolean or proximity operators, filters, or date,
language or type restrictions cannot be met under this contract: keep every query
within the contract and leave that part of the issue unaddressed.""",
)
