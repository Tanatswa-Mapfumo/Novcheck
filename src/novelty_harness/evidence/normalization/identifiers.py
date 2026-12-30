"""Deterministic identifier normalization.

Every function returns a canonical form or ``None``. Nothing here guesses
identity from titles or fuzzy similarity, and every ambiguity is surfaced
instead of being silently resolved.
"""

import re
from collections.abc import Sequence
from typing import Literal, Self
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import ConfigDict, Field, JsonValue, model_validator

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.domain.ids import SourceId
from novelty_harness.evidence.normalization.models import CanonicalIdentifiers
from novelty_harness.runtime.tracing.hashing import canonical_hash

_DOI_PREFIXES = (
    "https://doi.org/",
    "http://doi.org/",
    "https://dx.doi.org/",
    "http://dx.doi.org/",
    "doi:",
)
_DOI = re.compile(r"^10\.\d{4,9}/\S+$")
_OPENALEX = re.compile(r"^W\d+$")
_SEMANTIC_SCHOLAR = re.compile(r"^[0-9a-f]{40}$")
_ARXIV_NEW = re.compile(r"^(\d{4}\.\d{4,5})(?:v(\d+))?$")
_ARXIV_OLD = re.compile(r"^([A-Za-z][A-Za-z0-9-]*(?:\.[A-Za-z]{2})?/\d{7})(?:v(\d+))?$")
_REPOSITORY = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
_PATENT = re.compile(r"^([A-Z]{2})(\d{5,})([A-Z]\d?)?$")
# ADR-151: forms with more letters (JPH09..., USRE..., IN123DE2010A) or fewer digits. Only
# those of known offices, since PMC1234567 and ISBN12345 have the same shape.
_PATENT_SERIES = re.compile(
    r"^(JP(?=H|S|WO)|US(?=RE|PP|D|H|T)|TW(?=I|M|D)|BR(?=PI|MU)|MX(?=PA|NL)|HU(?=P|T|U|D|E)"
    r"|IT(?=[A-Z]{2}(?:19|20)\d{2}))([A-Z]{1,2}\d{4,})([A-Z]\d?)?$"
)
_PATENT_SHORT = re.compile(
    r"^(AT|AU|BE|CA|CH|CN|DE|DK|EP|ES|FI|FR|GB|IT|JP|KR|NL|NO|RU|SE|US|WO)(\d{1,4})([A-Z]\d?)$"
)
_PATENT_INDIAN = re.compile(r"^(IN)(\d+[A-Z]{2}\d{4})([A-Z]\d?)?$")
_PATENT_FORMS = (_PATENT, _PATENT_SERIES, _PATENT_SHORT, _PATENT_INDIAN)
_TRACKING_PARAMETERS = frozenset(
    {"fbclid", "gclid", "igshid", "mc_cid", "mc_eid", "ref", "ref_src", "source"}
)


class ArxivIdentity(ContractModel):
    """arXiv identity with its version suffix kept separate."""

    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["arxiv-identity-v1"] = "arxiv-identity-v1"

    base_id: NonBlankText
    version: int | None = Field(default=None, ge=1)

    def canonical(self) -> str:
        return f"{self.base_id}v{self.version}" if self.version is not None else self.base_id


class IdentifierConflict(ContractModel):
    """One field where independent observations disagree."""

    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["identifier-conflict-v1"] = "identifier-conflict-v1"

    field: NonBlankText
    observed_values: tuple[NonBlankText, ...] = Field(min_length=2)


class IdentifierMerge(ContractModel):
    """Merged identifiers plus every disagreement that blocked a merge."""

    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["identifier-merge-v1"] = "identifier-merge-v1"

    identifiers: CanonicalIdentifiers
    conflicts: tuple[IdentifierConflict, ...] = ()
    unresolved: tuple[NonBlankText, ...] = ()

    @model_validator(mode="after")
    def conflicts_are_unresolved(self) -> Self:
        if not {conflict.field for conflict in self.conflicts} <= set(self.unresolved):
            raise ValueError("Every conflict must leave its field unresolved")
        return self


IdentityLevel = Literal[
    "doi",
    "patent",
    "repository",
    "arxiv",
    "openalex",
    "semantic_scholar",
    "other",
    "url",
    "discovery",
]


class SourceIdentity(ContractModel):
    """The deterministic identity chosen for a canonical source."""

    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["source-identity-v1"] = "source-identity-v1"

    source_id: SourceId
    level: IdentityLevel
    value: NonBlankText
    stable: bool


def _hash_identity(level: str, value: JsonValue) -> str:
    return "src_" + canonical_hash({"identity_level": level, "identity": value})


def canonical_source_identity(
    identifiers: CanonicalIdentifiers,
    *,
    urls: Sequence[str] = (),
    discovery_ids: Sequence[tuple[str, str]] = (),
) -> SourceIdentity:
    """Choose canonical identity by the ADR-023 ranking.

    Stable identifiers (DOI, patent, repository, arXiv, corpus IDs, other)
    always outrank URLs, which outrank the conservative discovery fallback.
    The discovery fallback is explicitly not globally stable.
    """

    if identifiers.doi:
        return SourceIdentity(
            source_id=_hash_identity("doi", identifiers.doi),
            level="doi",
            value=identifiers.doi,
            stable=True,
        )
    if identifiers.patent_numbers:
        value = tuple(sorted(identifiers.patent_numbers))
        return SourceIdentity(
            source_id=_hash_identity("patent", list(value)),
            level="patent",
            value="+".join(value),
            stable=True,
        )
    if identifiers.repository:
        return SourceIdentity(
            source_id=_hash_identity("repository", identifiers.repository),
            level="repository",
            value=identifiers.repository,
            stable=True,
        )
    if identifiers.arxiv_id:
        return SourceIdentity(
            source_id=_hash_identity("arxiv", identifiers.arxiv_id),
            level="arxiv",
            value=identifiers.arxiv_id,
            stable=True,
        )
    if identifiers.openalex_id:
        return SourceIdentity(
            source_id=_hash_identity("openalex", identifiers.openalex_id),
            level="openalex",
            value=identifiers.openalex_id,
            stable=True,
        )
    if identifiers.semantic_scholar_id:
        return SourceIdentity(
            source_id=_hash_identity("semantic_scholar", identifiers.semantic_scholar_id),
            level="semantic_scholar",
            value=identifiers.semantic_scholar_id,
            stable=True,
        )
    if identifiers.other:
        value = tuple(sorted(identifiers.other.items()))
        return SourceIdentity(
            source_id=_hash_identity("other", [[key, item] for key, item in value]),
            level="other",
            value=" ".join(f"{key}:{item}" for key, item in value),
            stable=True,
        )
    normalized_urls = tuple(sorted({url for url in urls if url}))
    if normalized_urls:
        return SourceIdentity(
            source_id=_hash_identity("url", list(normalized_urls)),
            level="url",
            value=normalized_urls[0],
            stable=False,
        )
    discovered = tuple(sorted(set(discovery_ids)))
    if not discovered:
        raise ValueError("Cannot derive source identity without any identifier, URL or discovery")
    return SourceIdentity(
        source_id=_hash_identity("discovery", [list(pair) for pair in discovered]),
        level="discovery",
        value=" ".join(f"{provider}:{identity}" for provider, identity in discovered),
        stable=False,
    )


def _strip(value: str) -> str:
    return value.strip()


def normalize_doi(value: str) -> str | None:
    """Canonicalize DOI URLs, ``doi:`` prefixes and casing."""

    text = _strip(value).casefold()
    for prefix in _DOI_PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix) :].strip()
            break
    return text if _DOI.fullmatch(text) else None


def normalize_openalex_id(value: str) -> str | None:
    text = _strip(value)
    for prefix in ("https://openalex.org/", "http://openalex.org/", "openalex:"):
        if text.casefold().startswith(prefix):
            text = text[len(prefix) :].strip()
            break
    text = text.upper()
    return text if _OPENALEX.fullmatch(text) else None


def normalize_semantic_scholar_id(value: str) -> str | None:
    text = _strip(value).casefold()
    if "semanticscholar.org/paper/" in text:
        text = text.rstrip("/").rsplit("/", 1)[-1]
    return text if _SEMANTIC_SCHOLAR.fullmatch(text) else None


def normalize_arxiv_id(value: str) -> ArxivIdentity | None:
    """Canonicalize arXiv IDs and split an explicit version suffix."""

    text = _strip(value)
    lowered = text.casefold()
    for prefix in (
        "https://arxiv.org/abs/",
        "http://arxiv.org/abs/",
        "https://arxiv.org/pdf/",
        "http://arxiv.org/pdf/",
        "arxiv:",
    ):
        if lowered.startswith(prefix):
            text = text[len(prefix) :].strip()
            break
    if text.casefold().endswith(".pdf"):
        text = text[: -len(".pdf")]
    text = text.rstrip("/").strip()
    if match := _ARXIV_NEW.fullmatch(text):
        base, version = match.groups()
        return ArxivIdentity(base_id=base, version=int(version) if version else None)
    if match := _ARXIV_OLD.fullmatch(text):
        base, version = match.groups()
        return ArxivIdentity(base_id=base.casefold(), version=int(version) if version else None)
    return None


def normalize_repository(value: str) -> str | None:
    """Canonicalize GitHub ``owner/repository`` identity; forks stay distinct."""

    text = _strip(value)
    deep_ok = False
    if text.casefold().startswith("git@github.com:"):
        text = text[len("git@github.com:") :]
        deep_ok = True
    for prefix in ("https://github.com/", "http://github.com/", "github.com/"):
        if text.casefold().startswith(prefix):
            text = text[len(prefix) :]
            deep_ok = True
            break
    text = text.split("?", 1)[0].split("#", 1)[0].strip("/")
    if text.casefold().endswith(".git"):
        text = text[: -len(".git")]
    parts = [part for part in text.split("/") if part]
    if len(parts) < 2 or (not deep_ok and len(parts) != 2):
        return None
    candidate = parts[0] + "/" + parts[1]
    return candidate.casefold() if _REPOSITORY.fullmatch(candidate) else None


def normalize_patent_number(value: str) -> str | None:
    """Conservatively compact patent publication/application identifiers."""

    compact = re.sub(r"[^A-Z0-9]", "", _strip(value).upper())
    return compact if any(form.fullmatch(compact) for form in _PATENT_FORMS) else None


def _patent_parts(number: str) -> tuple[str, str, str] | None:
    """Office, number in one spelling, and the kind's letter ("" when not given)."""
    match = next((m for form in _PATENT_FORMS if (m := form.fullmatch(number))), None)
    if match is None:
        return None
    office, digits, kind = match[1], match[2], match[3] or ""
    if office == "JP" and (era := re.fullmatch(r"([HS]|(?=\d{8}$))(\d{2})(\d{3,6})", digits)):
        # The era letter is often left out before eight digits. (Seven digits without it are
        # a granted patent's number.) Below 46 an S year could also be an H year.
        letter = "S" if era[1] == "S" and int(era[2]) < 46 else ""
        digits = f"{letter}{era[2]}-{int(era[3])}"
    elif office == "US" and re.fullmatch(r"(?:19|20)\d{8}", digits):
        digits = digits[:4] + "0" + digits[4:]  # the EPO leaves out one zero
    return office, digits, kind[:1]


def same_patent(left: str, right: str) -> bool:
    """Whether two normalized numbers name one patent, whatever stage each one names.

    The kind is not compared (A1 and B1 are one patent's application and grant), except
    where an office counts anew: a utility model (U, Y) is never the patent of the same
    number, and in Japan every kind letter has its own count."""
    if left == right:
        return True
    a, b = _patent_parts(left), _patent_parts(right)
    if a is None or b is None or a[:2] != b[:2]:
        return False
    if not a[2] or not b[2] or a[2] == b[2]:
        return True
    return a[0] != "JP" and (a[2] in "UY") == (b[2] in "UY")


def normalize_url(value: str) -> str | None:
    """Canonicalize an HTTP(S) URL for deterministic identity comparison."""

    text = _strip(value)
    try:
        split = urlsplit(text)
        if split.scheme.casefold() not in {"http", "https"} or not split.hostname:
            return None
        if split.username or split.password:
            return None
        hostname = split.hostname.casefold()
        port = split.port
        netloc = hostname
        if port is not None and not (
            (split.scheme.casefold() == "http" and port == 80)
            or (split.scheme.casefold() == "https" and port == 443)
        ):
            netloc = f"{hostname}:{port}"
        query = [
            (key, item)
            for key, item in parse_qsl(split.query, keep_blank_values=True)
            if not key.casefold().startswith("utm_") and key.casefold() not in _TRACKING_PARAMETERS
        ]
        query.sort()
        path = split.path or "/"
        return urlunsplit((split.scheme.casefold(), netloc, path, urlencode(query), ""))
    except ValueError:
        return None


def merge_identifiers(values: Sequence[CanonicalIdentifiers]) -> IdentifierMerge:
    """Merge identifier observations, preserving every disagreement.

    A field with disagreeing values is left unset and reported as both a
    conflict and an unresolved field. Empty observations cannot establish
    identity and are not treated as conflicts.
    """

    conflicts: list[IdentifierConflict] = []
    unresolved: list[str] = []
    merged: dict[str, object] = {}

    def scalar(field: str) -> None:
        observed = sorted({value for item in values if (value := getattr(item, field)) is not None})
        if len(observed) == 1:
            merged[field] = observed[0]
        elif len(observed) > 1:
            conflicts.append(IdentifierConflict(field=field, observed_values=tuple(observed)))
            unresolved.append(field)

    for field in ("doi", "openalex_id", "semantic_scholar_id", "arxiv_id", "repository"):
        scalar(field)

    patents = sorted({number for item in values for number in item.patent_numbers})
    merged["patent_numbers"] = tuple(patents)

    other: dict[str, set[str]] = {}
    for item in values:
        for key, value in item.other.items():
            other.setdefault(key, set()).add(value)
    agreed_other: dict[str, str] = {}
    for key, observed in sorted(other.items()):
        if len(observed) == 1:
            agreed_other[key] = next(iter(observed))
        else:
            conflict_field = f"other.{key}"
            conflicts.append(
                IdentifierConflict(field=conflict_field, observed_values=tuple(sorted(observed)))
            )
            unresolved.append(conflict_field)
    merged["other"] = agreed_other

    return IdentifierMerge(
        identifiers=CanonicalIdentifiers.model_validate(merged),
        conflicts=tuple(conflicts),
        unresolved=tuple(unresolved),
    )
