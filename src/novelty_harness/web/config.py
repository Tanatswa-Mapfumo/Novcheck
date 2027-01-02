"""Server-only alpha configuration; no persisted scientific schema changes."""

import stat
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, DotEnvSettingsSource, SettingsConfigDict

from novelty_harness.research.adaptive.guaranteed_share import (
    MAX_PART_SEARCHES,
    MIN_PART_SEARCHES,
)
from novelty_harness.research.review_failure import PERMISSION_ID_PATTERN

ORDINARY_MAX_DEADLINE_SECONDS = 1800
LIVE_SMOKE_MAX_DEADLINE_SECONDS = 5400
# Owner-approved 2026-12-13T04:01Z, up to 60 calls a run (ADR-054). ADR-106 (Accepted,
# owner card 2026-12-27T15:53:24Z): 75 for a marked reference-profile live smoke run only; every
# other run keeps 60 (ORDINARY_MAX_MODEL_CALLS).
ORDINARY_MAX_MODEL_CALLS = 60
LIVE_SMOKE_MAX_MODEL_CALLS = 75
# ADR-059: the Phase 6 per-unit source default; a per-run setting may only lower it.
PHASE6_DEFAULT_MAX_SOURCES_PER_MCU = 3
# ADR-068: the owner-approved (15 Dec 2026 21:56 UTC) per-run search documents for a
# marked reference-profile live smoke run, with its page floor. max_documents (12) and
# max_provider_calls (24) stay the defaults and ceilings for every other run.
LIVE_SMOKE_MAX_SEARCH_DOCUMENTS = 36
# ADR-113: the most targets an owner may allow on one paid run (the default is 8).
LIVE_SMOKE_MAX_TARGETS = 32
# ADR-113 amendment: a probe's full-run cap stays within the largest approved cap (ADR-109).
LIVE_SMOKE_MAX_PROBE_FULL_RUN_CALLS = 100
LIVE_SMOKE_MAX_SEARCH_PAGE_FLOOR = 3


# ADR-139 (Proposed): one retry of an unreadable decomposition answer; an answer whose
# only fault is a top-level key repeated with identical copies is read once.
# ADR-142 (Proposed): after a v4 part-scope re-ask, the next answer keeps every open
# question and input quote of the rejected answers.
# ADR-145 (Proposed): call-time-limit-v1, a wall-clock limit on each Phase 1 to 6 call.
# ADR-146 (Proposed): 0-call repairs of a typed answer's quotes and relationship endpoints,
# and what a typed re-ask shows (every fault at once, the baseline, combination notes).
ANSWER_RECOVERY_RULES = (
    "decomposition-unreadable-retry-v1",
    "duplicate-keys-identical-v1",
    "scope-retention-questions-quotes-v1",
    "call-time-limit-v1",
    "repair-uniform-span-v1",  # ADR-146
    "repair-endpoint-concept-v1",  # ADR-146
    "repair-combination-endpoint-v1",  # ADR-146 (3c)
    "contract-combination-relation-v1",  # ADR-146 fifth piece
    "reask-all-faults-v1",  # ADR-146
    "reask-baseline-shown-v1",  # ADR-146
    "grounding-notes-combinations-v1",  # ADR-146
)


class AlphaSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NOVCHECK_ALPHA_", extra="forbid", frozen=True)

    api_key: SecretStr = Field(validation_alias="DEEPSEEK_API_KEY")
    password: SecretStr
    model: str = "deepseek-flash"
    host: Literal["127.0.0.1"] = "127.0.0.1"
    port: int = Field(default=8765, ge=1024, le=65535)
    data_dir: Path = Path.home() / ".local/share/novcheck-alpha"
    max_model_calls: int = Field(default=60, ge=1, le=LIVE_SMOKE_MAX_MODEL_CALLS)
    max_output_tokens: int = Field(default=8192, ge=256, le=32768)
    max_report_calls: int = Field(default=12, ge=0, le=12)
    max_provider_calls: int = Field(default=24, ge=1, le=24)
    max_documents: int = Field(default=12, ge=1, le=12)
    max_deep_rounds: int = Field(default=1, ge=0, le=1)
    # Web default and ordinary ceiling stay 1800 s. Only an explicitly marked,
    # owner-approved single live smoke run may extend it (see live_smoke_run).
    deadline_seconds: int = Field(default=1800, ge=60, le=LIVE_SMOKE_MAX_DEADLINE_SECONDS)
    execution_profile: Literal["legacy-v1", "private-alpha-reference-batch-v1"] = "legacy-v1"
    live_smoke_run: bool = False
    # ADR-059: absent means the unchanged default (3). Only a marked reference-profile
    # live smoke run may set it, and only to tighten (1..3), never to raise it.
    phase6_max_sources_per_mcu: int | None = Field(
        default=None, ge=1, le=PHASE6_DEFAULT_MAX_SOURCES_PER_MCU
    )
    # ADR-068: absent (the default) keeps max_documents and unit-round-robin-v1. Both or
    # neither; only a marked reference-profile live smoke run may set them. Documents
    # must exceed max_documents (13..36); the page floor is 2..3 (unit-round-robin-v2).
    search_max_documents: int | None = Field(
        default=None, ge=13, le=LIVE_SMOKE_MAX_SEARCH_DOCUMENTS
    )
    search_page_floor: int | None = Field(default=None, ge=2, le=LIVE_SMOKE_MAX_SEARCH_PAGE_FLOOR)
    # ADR-062: the owner's per-run permission identity to record a failed search-plan
    # review (BLOCKED at the revision limit with MATERIAL issues open) and continue.
    # Absent (the default) keeps BLOCKED a hard stop. Only a marked reference-profile
    # live smoke run may set it.
    search_review_failure_permission: str | None = Field(
        default=None, pattern=PERMISSION_ID_PATTERN
    )

    # ADR-064: the owner's permission for one live smoke run to start in DeepSeek peak
    # hours, with the peak prices that run is priced at. All three or none.
    peak_hours_permission: str | None = Field(default=None, pattern=PERMISSION_ID_PATTERN)
    peak_price_input_per_mtok: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    peak_price_output_per_mtok: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    # ADR-105: the paid part ends at the Phase 7 freeze; the report is written afterwards
    # at no cost (scripts/job_continuation.py --report-only --report-from-live-smoke).
    # Only a marked reference-profile live smoke run may set it.
    stop_after_freeze: bool = False
    # ADR-113: the finish check after decomposition (paid live smoke runs only). The most
    # targets (parts and combinations) the owner allows; the spend stop's assumed input
    # per call, so that a Phase 7 request expected to be larger is refused; and a probe
    # that ends the run after decomposition. Absent (the default) adds no check.
    max_targets: int | None = Field(default=None, ge=1, le=LIVE_SMOKE_MAX_TARGETS)
    assumed_input_tokens_per_call: int | None = Field(default=None, ge=1, le=1_000_000)
    stop_after_decomposition: bool = False
    # ADR-113 amendment (ADR-114 ref): a probe's calls-left are counted against the cap
    # of the full run it stands in for; the probe's own small cap only bounds its spend.
    probe_full_run_calls: int | None = Field(
        default=None, ge=1, le=LIVE_SMOKE_MAX_PROBE_FULL_RUN_CALLS
    )
    # ADR-114: parts are only what the idea is and does (decompositions v3 with the
    # framing and summary checks; the plan is unchanged). "original" (the default)
    # leaves every request byte unchanged; only a marked reference-profile live smoke
    # run may select part-scope-v1.
    # ADR-118 (Proposed): part-scope-v2 is part-scope-v1 plus alignment by mutual best match.
    decomposition_scope: Literal["original", "part-scope-v1", "part-scope-v2", "part-scope-v3"] = (
        "original"
    )
    # ADR-121 (Proposed): "scoped-v1" seals the run's own ADR-117 scope (g0) into the
    # Phase 7 manifest, so a disagreement blocks only the targets it concerns during the
    # run itself. "every-target" (the default) leaves every request byte unchanged.
    disagreement_scope: Literal["every-target", "scoped-v1"] = "every-target"
    # ADR-125 onward (Proposed): research verdict rules, comma-separated, each named by
    # the approval record; only with scoped-v1. Empty (the default) changes nothing.
    verdict_rules: str = ""
    # ADR-137 (Proposed): source-guard-v1 drops every search result dated after the
    # run's as_of or undated, and every result on excluded_sources (comma-separated
    # DOIs, OpenAlex ids or URLs). Marked reference-profile live smoke runs only.
    source_guard: Literal["off", "source-guard-v1"] = "off"
    excluded_sources: str = ""
    # ADR-139 (Proposed): answer recovery rules, comma-separated, each named by the
    # approval record; reference profile only. Empty (the default) changes nothing.
    answer_recovery: str = ""
    # ADR-154 (Proposed): when two providers return the same work, take its text from the
    # copy that has an abstract. Off (the default) takes the first provider's copy, even
    # without one. Marked reference-profile live smoke runs only.
    copy_with_text: bool = False
    # ADR-155 (Proposed): the first round asks OpenAlex, and Crossref only for a part and
    # family OpenAlex returned nothing for. Off (the default) asks both for every query.
    # Marked reference-profile live smoke runs only.
    openalex_first: bool = False
    # ADR-156 (Proposed): a Crossref record keeps its abstract when it has one. Off (the
    # default) drops it. Marked reference-profile live smoke runs only.
    crossref_abstracts: bool = False
    # ADR-159 (Proposed): this many searches for every part, and one for every combination,
    # before any other. None (the default) guarantees none. It needs OpenAlex first. Marked
    # reference-profile live smoke runs only.
    guaranteed_searches: int | None = Field(
        default=None, ge=MIN_PART_SEARCHES, le=MAX_PART_SEARCHES
    )

    @property
    def verdict_rule_names(self) -> tuple[str, ...]:
        return tuple(sorted({r.strip() for r in self.verdict_rules.split(",") if r.strip()}))

    @property
    def answer_recovery_names(self) -> tuple[str, ...]:
        return tuple(sorted({r.strip() for r in self.answer_recovery.split(",") if r.strip()}))

    @model_validator(mode="after")
    def bound_answer_recovery(self) -> "AlphaSettings":
        if self.answer_recovery_names and (
            not set(self.answer_recovery_names) <= set(ANSWER_RECOVERY_RULES)
            or self.execution_profile != "private-alpha-reference-batch-v1"
        ):
            raise ValueError("answer recovery rules need the reference profile and known names")
        if (
            "reask-all-faults-v1" in self.answer_recovery_names
            and "reask-baseline-shown-v1" not in self.answer_recovery_names
        ):
            # ADR-146, the Mac's read W2, F2: the keeping faults name positions in earlier
            # proposals, which only the baseline block shows.
            raise ValueError("reask-all-faults-v1 needs reask-baseline-shown-v1")
        return self

    @model_validator(mode="after")
    def bound_decomposition_scope(self) -> "AlphaSettings":
        if self.decomposition_scope != "original" and not (
            self.live_smoke_run and self.execution_profile == "private-alpha-reference-batch-v1"
        ):
            raise ValueError("part scope requires a marked reference-profile live smoke run")
        if self.decomposition_scope != "original" and self.max_targets is None:
            # ADR-115 follow-up: the part-scope counts are written with the finish check,
            # and the report list needs them, so the two go together.
            raise ValueError("part scope needs the finish check's maximum")
        if self.disagreement_scope != "every-target" and (
            self.decomposition_scope != "part-scope-v3" or self.max_targets is None
        ):
            # ADR-121: only with the v3 part rules and the finish check (stricter floor).
            raise ValueError("scoped disagreement rule needs part-scope-v3 and the finish check")
        from novelty_harness.adjudication.disagreement_scope import (
            ALIGN_CONTAINED,
            CALL_CONFIRMED_V2,
            COMBINATION_STATEMENT,
            DIRECT_MATCH_THIN,
            GENERAL_NOTE_RULES,
            LINKS_TO_COMBINATION,
            PLAN_NAMED_SUBSUMES,
            SETTLED_SEPARATE,
            STATED_UNKNOWN_RULES,
            TYPED_PARTS,
            VERDICT_RULES,
        )

        if self.verdict_rule_names and (
            self.disagreement_scope != "scoped-v1"
            or not set(self.verdict_rule_names) <= set(VERDICT_RULES)
            or set(GENERAL_NOTE_RULES) <= set(self.verdict_rule_names)
            or set(STATED_UNKNOWN_RULES) <= set(self.verdict_rule_names)
            or (
                LINKS_TO_COMBINATION in self.verdict_rule_names
                and COMBINATION_STATEMENT not in self.verdict_rule_names
            )
            or (  # ADR-131 needs ADR-130
                DIRECT_MATCH_THIN in self.verdict_rule_names
                and TYPED_PARTS not in self.verdict_rule_names
            )
            or (  # ADR-132 needs the ADR-120 amendment
                SETTLED_SEPARATE in self.verdict_rule_names
                and CALL_CONFIRMED_V2 not in self.verdict_rule_names
            )
            or (  # ADR-149 needs the ADR-120 amendment
                ALIGN_CONTAINED in self.verdict_rule_names
                and CALL_CONFIRMED_V2 not in self.verdict_rule_names
            )
            or (  # ADR-170 names call-confirmed pairs (the ADR-120 amendment)
                PLAN_NAMED_SUBSUMES in self.verdict_rule_names
                and CALL_CONFIRMED_V2 not in self.verdict_rule_names
            )
        ):
            raise ValueError("research verdict rules need scoped-v1 and known rule names")
        return self

    @model_validator(mode="after")
    def bound_finish_check(self) -> "AlphaSettings":
        if (
            self.max_targets is not None
            or self.assumed_input_tokens_per_call is not None
            or self.stop_after_decomposition
        ) and not (
            self.live_smoke_run and self.execution_profile == "private-alpha-reference-batch-v1"
        ):
            raise ValueError("the finish check requires a marked reference-profile live smoke run")
        if self.stop_after_decomposition and self.max_targets is None:
            raise ValueError("stopping after decomposition needs the finish check's maximum")
        if self.stop_after_decomposition != (self.probe_full_run_calls is not None):
            raise ValueError("a probe and its full-run cap go together")
        return self

    @model_validator(mode="after")
    def bound_peak_hours_permission(self) -> "AlphaSettings":
        peak = (
            self.peak_hours_permission,
            self.peak_price_input_per_mtok,
            self.peak_price_output_per_mtok,
        )
        if all(value is None for value in peak):
            return self
        if any(value is None for value in peak):
            raise ValueError("a peak-hours permission needs both peak prices, and only with it")
        if not (
            self.live_smoke_run and self.execution_profile == "private-alpha-reference-batch-v1"
        ):
            raise ValueError(
                "a peak-hours permission requires a marked reference-profile live smoke run"
            )
        return self

    @model_validator(mode="after")
    def bound_stop_after_freeze(self) -> "AlphaSettings":
        if self.stop_after_freeze and not (
            self.live_smoke_run and self.execution_profile == "private-alpha-reference-batch-v1"
        ):
            raise ValueError(
                "stopping at the freeze requires a marked reference-profile live smoke run"
            )
        return self

    @model_validator(mode="after")
    def bound_search_review_failure_permission(self) -> "AlphaSettings":
        if self.search_review_failure_permission is not None and not (
            self.live_smoke_run and self.execution_profile == "private-alpha-reference-batch-v1"
        ):
            raise ValueError(
                "a search-plan review failure permission requires a marked reference-profile "
                "live smoke run"
            )
        return self

    @model_validator(mode="after")
    def bound_copy_with_text(self) -> "AlphaSettings":
        if self.copy_with_text and not (
            self.live_smoke_run and self.execution_profile == "private-alpha-reference-batch-v1"
        ):
            raise ValueError("copy-with-text requires a marked reference-profile live smoke run")
        return self

    @model_validator(mode="after")
    def bound_openalex_first(self) -> "AlphaSettings":
        if self.openalex_first and not (
            self.live_smoke_run and self.execution_profile == "private-alpha-reference-batch-v1"
        ):
            raise ValueError("openalex-first requires a marked reference-profile live smoke run")
        return self

    @model_validator(mode="after")
    def bound_crossref_abstracts(self) -> "AlphaSettings":
        if self.crossref_abstracts and not (
            self.live_smoke_run and self.execution_profile == "private-alpha-reference-batch-v1"
        ):
            raise ValueError(
                "crossref-abstracts requires a marked reference-profile live smoke run"
            )
        return self

    @model_validator(mode="after")
    def bound_guaranteed_searches(self) -> "AlphaSettings":
        # openalex_first is itself bound to a marked reference-profile live smoke run.
        if self.guaranteed_searches is not None and not self.openalex_first:
            raise ValueError("guaranteed searches need openalex-first")
        return self

    @model_validator(mode="after")
    def bound_source_guard(self) -> "AlphaSettings":
        if self.excluded_sources.strip() and self.source_guard == "off":
            raise ValueError("excluded sources need source-guard-v1")
        if self.source_guard != "off" and not (
            self.live_smoke_run and self.execution_profile == "private-alpha-reference-batch-v1"
        ):
            raise ValueError("source-guard-v1 requires a marked reference-profile live smoke run")
        return self

    @model_validator(mode="after")
    def bound_phase6_source_limit(self) -> "AlphaSettings":
        if self.phase6_max_sources_per_mcu is not None and not (
            self.live_smoke_run and self.execution_profile == "private-alpha-reference-batch-v1"
        ):
            raise ValueError(
                "a per-run Phase 6 source limit requires a marked reference-profile live smoke run"
            )
        return self

    @model_validator(mode="after")
    def bound_search_documents(self) -> "AlphaSettings":
        values = (self.search_max_documents, self.search_page_floor)
        if all(value is None for value in values):
            return self
        if any(value is None for value in values):
            raise ValueError("per-run search documents and their page floor go together")
        if not (
            self.live_smoke_run and self.execution_profile == "private-alpha-reference-batch-v1"
        ):
            raise ValueError(
                "per-run search documents require a marked reference-profile live smoke run"
            )
        return self

    @model_validator(mode="after")
    def bound_extended_deadline(self) -> "AlphaSettings":
        if self.deadline_seconds > ORDINARY_MAX_DEADLINE_SECONDS and not (
            self.live_smoke_run
            and self.execution_profile == "private-alpha-reference-batch-v1"
            and self.max_model_calls <= LIVE_SMOKE_MAX_MODEL_CALLS
        ):
            raise ValueError(
                "deadlines above 1800 s require a marked reference-profile live smoke run "
                "capped at 75 model calls"
            )
        return self

    @model_validator(mode="after")
    def bound_live_smoke_calls(self) -> "AlphaSettings":
        # ADR-106: above 60 calls only on a marked reference-profile live smoke run.
        if self.max_model_calls > ORDINARY_MAX_MODEL_CALLS and not (
            self.live_smoke_run and self.execution_profile == "private-alpha-reference-batch-v1"
        ):
            raise ValueError(
                "more than 60 model calls require a marked reference-profile live smoke run"
            )
        return self

    @field_validator("api_key", "password")
    @classmethod
    def require_server_secret(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if not raw.strip() or "\n" in raw or "\r" in raw:
            raise ValueError("server credentials must be nonempty single-line values")
        return value

    @field_validator("password")
    @classmethod
    def require_owner_password(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 12:
            raise ValueError("owner password requires at least 12 characters")
        return value

    @field_validator("model")
    @classmethod
    def require_model(cls, value: str) -> str:
        if value not in {"deepseek-flash", "deepseek-v4-pro"}:
            raise ValueError("select an explicitly supported DeepSeek model")
        return value


OVERLAY_BASE_KEY = "NOVCHECK_ALPHA_BASE_CONFIG"
_PREFIX = "NOVCHECK_ALPHA_"
# Only bounded, non-secret run settings may be overlaid on the owner file.
_OVERLAY_FIELDS = frozenset(
    {
        "model",
        "max_model_calls",
        "max_output_tokens",
        "max_report_calls",
        "execution_profile",
        "deadline_seconds",
        "live_smoke_run",
        "phase6_max_sources_per_mcu",
        "search_max_documents",
        "search_page_floor",
        "search_review_failure_permission",
        "peak_hours_permission",
        "peak_price_input_per_mtok",
        "peak_price_output_per_mtok",
        "stop_after_freeze",
        "max_targets",
        "assumed_input_tokens_per_call",
        "stop_after_decomposition",
        "decomposition_scope",
        "disagreement_scope",
        "verdict_rules",
        "answer_recovery",
        "probe_full_run_calls",
        "source_guard",
        "excluded_sources",
        "copy_with_text",
        "openalex_first",
        "crossref_abstracts",
        "guaranteed_searches",
    }
)


def _require_private_file(path: Path) -> None:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        raise ValueError("server configuration must be a private regular file")


def _raw_keys(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, value = stripped.removeprefix("export ").partition("=")
        if not sep:
            raise ValueError("server configuration lines must be KEY=VALUE")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip().upper()] = value
    return values


def _validated(values: dict[str, object]) -> AlphaSettings:
    try:
        return AlphaSettings.model_validate(values)
    except ValidationError as error:
        # Never surface input values: a pydantic error repr can include secrets.
        fields = ", ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'settings'}:{e['type']}"
            for e in error.errors()
        )
        raise ValueError(f"server configuration is invalid ({fields})") from None


def read_private_settings(path: Path) -> AlphaSettings:
    """Load only an existing owner-private server file; never create credentials.

    A live smoke overlay names its private base file and carries only bounded,
    non-secret run settings, so credentials stay in the one owner file.
    """
    _require_private_file(path)
    raw = _raw_keys(path)
    if OVERLAY_BASE_KEY not in raw:
        values = DotEnvSettingsSource(AlphaSettings, env_file=path)()
        values["data_dir"] = path.parent / "data"
        settings = _validated(values)
        if settings.live_smoke_run:
            raise ValueError("live smoke runs require an overlay that keeps credentials in place")
        return settings
    base = Path(raw.pop(OVERLAY_BASE_KEY))
    if not base.is_absolute():
        raise ValueError("live smoke overlay must name an absolute base configuration")
    _require_private_file(base)
    if OVERLAY_BASE_KEY in _raw_keys(base):
        raise ValueError("live smoke overlays never chain")
    overrides: dict[str, str] = {}
    for key, value in raw.items():
        field = key.removeprefix(_PREFIX).lower()
        if not key.startswith(_PREFIX) or field not in _OVERLAY_FIELDS:
            raise ValueError("live smoke overlay may only set bounded non-secret run settings")
        overrides[field] = value
    if overrides.get("live_smoke_run", "").lower() != "true":
        raise ValueError("configuration overlays are reserved for marked live smoke runs")
    values = DotEnvSettingsSource(AlphaSettings, env_file=base)()
    values.update(overrides)
    values["data_dir"] = base.parent / "data"
    return _validated(values)
