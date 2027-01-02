"""One-command capped LIVE smoke run of the recorded reference idea.

Reuses the production private-alpha submission path exactly as the browser
service does: ``JobStore.submit`` -> ``create_launcher`` supervisor
(``python -I -m novelty_harness.web.launch``) -> native-guarded
``novelty_harness.web.worker`` -> ``run_live_assessment``. No parallel pipeline.

``--dry-run`` performs pre-flight only: it never opens the credential file,
never builds a launcher and makes no network call. A paid run additionally
requires ``--i-approve-paid-run`` and a matching owner approval record.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]

# Same idea text as tests/fixtures/reference_alpha_transport.small_reference_recording.
REFERENCE_IDEA = (
    "Sensor controls relay. Timer controls lamp. Sensor enables Timer. Only indoors. "
    "The relay controller uses less energy than a fixed timer."
)
REFERENCE_IDEA_SHA256 = "0057e35add18d20a8110b54e6575a20866f48685a70b84f3fced1a0352243e28"
REFERENCE_AS_OF = "2026-11-29"
# ADR-104 (Proposed): --idea-file runs another idea. Its exact text (UTF-8, as read) is
# what is submitted; the approval record names its sha256 under input_sha256 and its
# cutoff under as_of. The text is never written to preflight, refusal or summary records
# (the copied job folder holds it, as it holds the reference idea).
IDEA_FILE_MAX_BYTES = 32000


def load_idea(path: Path | None, as_of: str | None) -> tuple[str, str, str]:
    """The idea text, its sha256 and its as-of date; the reference idea when no file."""
    if path is None:
        if as_of is not None:
            raise ValueError("--as-of is only for --idea-file")
        return REFERENCE_IDEA, REFERENCE_IDEA_SHA256, REFERENCE_AS_OF
    if as_of is None:
        raise ValueError("--idea-file needs --as-of (YYYY-MM-DD)")
    with path.open("rb") as stream:
        raw = stream.read(IDEA_FILE_MAX_BYTES + 1)
    if len(raw) > IDEA_FILE_MAX_BYTES:
        raise ValueError(f"idea file is over {IDEA_FILE_MAX_BYTES} bytes")
    text = raw.decode("utf-8")
    if not text.strip():
        raise ValueError("idea file is empty")
    if date.fromisoformat(as_of).isoformat() != as_of:
        raise ValueError("--as-of must be YYYY-MM-DD")
    if date.fromisoformat(as_of) > datetime.now(UTC).date():
        raise ValueError("--as-of cannot be in the future")
    return text, hashlib.sha256(raw).hexdigest(), as_of


PROFILE = "private-alpha-reference-batch-v1"
MODEL = "deepseek-v4-pro"
# ADR-136 (Proposed): the model a run uses, with the prices its spend check uses, per
# million tokens, every input priced as a cache miss: (input, output) off-peak and peak.
# DeepSeek's pricing page, read 29 Dec 2026. A model not named here is refused. Only the
# default model takes --price-input/--price-output (unchanged); any other model's prices
# come from this table alone and price arguments are refused.
SOURCE_GUARD = "source-guard-v1"  # ADR-137
MODEL_PRICES: dict[str, dict[str, tuple[float, float]]] = {
    "deepseek-v4-pro": {"off_peak": (0.66, 1.98), "peak": (1.32, 3.96)},
    "deepseek-flash": {"off_peak": (0.15, 0.60), "peak": (0.30, 1.20)},
}
MAX_OUTPUT_TOKENS = 32768
MAX_REPORT_CALLS = 0
# Owner-approved 2026-12-13T04:01Z, up to 60 calls a run (ADR-054). 75 (ADR-106, Accepted:
# owner card 2026-12-27T15:53:24Z) for a marked reference-profile live smoke run;
# the --cap default stays 60.
HARD_CALL_CAP = 75
DEFAULT_CALL_CAP = 60
OVERALL_CALL_CAP = 169
DEFAULT_DEADLINE_SECONDS = 5400
MIN_DEADLINE_SECONDS = 1800
MAX_DEADLINE_SECONDS = 5400
MIN_FREE_BYTES = 3 * 1024**3
POLL_SECONDS = 15
WATCH_SECONDS = 1
SUPERVISOR_GRACE_SECONDS = 600
# ADR-059: Phase 6 sources per unit; a per-run value may only tighten this default.
PHASE6_DEFAULT_MAX_SOURCES_PER_MCU = 3
PHASE6_SOURCES_KEY = "NOVCHECK_ALPHA_PHASE6_MAX_SOURCES_PER_MCU"
# ADR-068: owner-approved per-run search documents (13..36) with a page floor (2..3)
# under unit-round-robin-v2. Both or neither; absent keeps 12 documents and v1 paging.
SEARCH_DOCUMENTS_RANGE = (13, 36)
SEARCH_PAGE_FLOOR_RANGE = (2, 3)
SEARCH_DOCUMENTS_KEY = "NOVCHECK_ALPHA_SEARCH_MAX_DOCUMENTS"
SEARCH_PAGE_FLOOR_KEY = "NOVCHECK_ALPHA_SEARCH_PAGE_FLOOR"
# ADR-105: the paid part ends at the Phase 7 freeze; the report step follows at no cost.
STOP_AFTER_FREEZE_KEY = "NOVCHECK_ALPHA_STOP_AFTER_FREEZE"
# ADR-068 (Mac review, 27 Dec): every Phase 7 request carries the whole case packet,
# which grows with the search documents and the Phase 6 comparisons. The spend stop
# prices each unobserved call at the assumed input, so with per-run search documents
# that value must cover the largest Phase 7 request the settings allow. Run 15's first
# Phase 7 request was 220,727 characters (6 targets, 6 comparisons, 12 documents) and
# 89,563 input tokens, 0.376 tokens a character. The sizes below are at or above the
# largest item of each kind in it (a target at 1.5 times the average), with Phase 7's
# limit of 8 targets, every target compared with the full sources per unit, 0.40
# tokens a character, and one whole earlier answer on top (rebuttal and judge requests
# also carry earlier arguments). Not measured at 36 documents; see FRESH-RUN-COST.md.
PHASE7_PACKET_FIXED_CHARS = 36_000
PHASE7_PACKET_TARGET_CHARS = 14_000
PHASE7_PACKET_COMPARISON_CHARS = 20_500
PHASE7_PACKET_DOCUMENT_CHARS = 7_700
PHASE7_TOKENS_PER_CHAR = 0.40
PHASE7_MAX_TARGETS = 8
# ADR-113: the finish check after decomposition. Every run from this kit names the most
# targets it allows (default 8, one Phase 7 group; the approval record names any other
# value), passes the spend stop's assumed input so a Phase 7 request expected to be
# larger is refused, and may end after decomposition as a probe.
DEFAULT_MAX_TARGETS = 8
MAX_TARGETS_RANGE = (1, 32)
ASSUMED_INPUT_MAX = 1_000_000  # the worker setting's own bound
MAX_TARGETS_KEY = "NOVCHECK_ALPHA_MAX_TARGETS"
ASSUMED_INPUT_KEY = "NOVCHECK_ALPHA_ASSUMED_INPUT_TOKENS_PER_CALL"
STOP_AFTER_DECOMPOSITION_KEY = "NOVCHECK_ALPHA_STOP_AFTER_DECOMPOSITION"
PROBE_FULL_RUN_KEY = "NOVCHECK_ALPHA_PROBE_FULL_RUN_CALLS"
# ADR-114: parts are only what the idea is and does. The kit selects it by default; an
# approval record names any other choice ("original") as decomposition_scope.
# ADR-118 (Proposed): part-scope-v2 adds alignment by mutual best match; a record names it.
DECOMPOSITION_SCOPES = ("part-scope-v1", "part-scope-v2", "part-scope-v3", "original")
DEFAULT_DECOMPOSITION_SCOPE = "part-scope-v1"
DECOMPOSITION_SCOPE_KEY = "NOVCHECK_ALPHA_DECOMPOSITION_SCOPE"
# ADR-121 (Proposed): the scoped disagreement rule (ADR-117 scoped-v1 at g0) during the
# run itself. Default every-target; a record names scoped-v1 to select it.
DISAGREEMENT_SCOPES = ("every-target", "scoped-v1")
DEFAULT_DISAGREEMENT_SCOPE = "every-target"
DISAGREEMENT_SCOPE_KEY = "NOVCHECK_ALPHA_DISAGREEMENT_SCOPE"
# ADR-125 onward (Proposed): research verdict rules sealed with the scoped rule. None by
# default; each one must be named by the approval record under verdict_rules.
VERDICT_RULES = (
    "align-contained-unmatched-v1",  # ADR-149
    "call-confirmed-v2",
    "combination-statement-v1",
    "direct-match-thin-description-v1",
    "existence-only-mechanism-v1",
    "general-note-new-only-v1",
    "general-note-new-only-v2",
    "link-differences-to-combination-v1",
    "plan-named-subsumes-v1",  # ADR-170
    "review-failed-parts-v1",  # ADR-148
    "set-aside-features-v1",
    "settled-partner-separate-v1",
    "stated-unknown-limits-v1",
    "stated-unknown-limits-v2",
    "structural-scope-v2",
    "typed-decomposition-v1",
    "typed-parts-v1",
)
GENERAL_NOTE_RULES = ("general-note-new-only-v1", "general-note-new-only-v2")  # one at most
STATED_UNKNOWN_RULES = ("stated-unknown-limits-v1", "stated-unknown-limits-v2")  # one at most
# ADR-129: the link rule needs Rule 5's link comparison.
LINK_RULE_NEEDS = ("link-differences-to-combination-v1", "combination-statement-v1")
# ADR-131: the thin-description direct match needs typed parts (ADR-130).
THIN_RULE_NEEDS = ("direct-match-thin-description-v1", "typed-parts-v1")
# ADR-132: the settled-partner guard needs the ADR-120 amendment's pairing.
SEPARATE_RULE_NEEDS = ("settled-partner-separate-v1", "call-confirmed-v2")
# ADR-149: the contained-quote alignment check needs the ADR-120 amendment's pairing.
CONTAINED_RULE_NEEDS = ("align-contained-unmatched-v1", "call-confirmed-v2")
PAIRS_RULE_NEEDS = ("plan-named-subsumes-v1", "call-confirmed-v2")  # ADR-170


def _rules_conflict(rules: tuple[str, ...] | list[str]) -> bool:
    """Two versions of one rule, or a rule without the rule it needs (ADR-129, 131, 132)."""
    return (
        set(GENERAL_NOTE_RULES) <= set(rules)
        or set(STATED_UNKNOWN_RULES) <= set(rules)
        or (LINK_RULE_NEEDS[0] in rules and LINK_RULE_NEEDS[1] not in rules)
        or (THIN_RULE_NEEDS[0] in rules and THIN_RULE_NEEDS[1] not in rules)
        or (SEPARATE_RULE_NEEDS[0] in rules and SEPARATE_RULE_NEEDS[1] not in rules)
        or (CONTAINED_RULE_NEEDS[0] in rules and CONTAINED_RULE_NEEDS[1] not in rules)
        or (PAIRS_RULE_NEEDS[0] in rules and PAIRS_RULE_NEEDS[1] not in rules)
    )


VERDICT_RULES_KEY = "NOVCHECK_ALPHA_VERDICT_RULES"
# ADR-139 (Proposed): answer recovery rules. None by default; each one must be named by
# the approval record under answer_recovery.
# ADR-145 (Proposed): call-time-limit-v1, a wall-clock limit on each Phase 1 to 6 call.
ANSWER_RECOVERY_RULES = (
    "decomposition-unreadable-retry-v1",
    "duplicate-keys-identical-v1",
    "scope-retention-questions-quotes-v1",  # ADR-142
    "call-time-limit-v1",
    "repair-uniform-span-v1",  # ADR-146
    "repair-endpoint-concept-v1",  # ADR-146
    "repair-combination-endpoint-v1",  # ADR-146 (3c)
    "contract-combination-relation-v1",  # ADR-146 fifth piece
    "reask-all-faults-v1",  # ADR-146
    "reask-baseline-shown-v1",  # ADR-146
    "grounding-notes-combinations-v1",  # ADR-146
)
ANSWER_RECOVERY_KEY = "NOVCHECK_ALPHA_ANSWER_RECOVERY"
# ADR-062: the owner's per-run permission to record a failed search-plan review and
# continue. Absent (the default): a BLOCKED review stops the run as before.
SEARCH_REVIEW_PERMISSION_KEY = "NOVCHECK_ALPHA_SEARCH_REVIEW_FAILURE_PERMISSION"
# ADR-064: the owner's recorded permission for ONE run to start in DeepSeek peak hours,
# priced at the recorded peak prices. Absent (the default): the off-peak check refuses.
PEAK_PERMISSION_KEY = "NOVCHECK_ALPHA_PEAK_HOURS_PERMISSION"
PEAK_PRICE_INPUT_KEY = "NOVCHECK_ALPHA_PEAK_PRICE_INPUT_PER_MTOK"
PEAK_PRICE_OUTPUT_KEY = "NOVCHECK_ALPHA_PEAK_PRICE_OUTPUT_PER_MTOK"
PEAK_FIELDS = ("peak_hours_permission", "peak_price_input_per_mtok", "peak_price_output_per_mtok")

OVERRIDE_KEYS = (
    "NOVCHECK_ALPHA_MODEL",
    "NOVCHECK_ALPHA_MAX_MODEL_CALLS",
    "NOVCHECK_ALPHA_MAX_OUTPUT_TOKENS",
    "NOVCHECK_ALPHA_MAX_REPORT_CALLS",
    "NOVCHECK_ALPHA_EXECUTION_PROFILE",
    "NOVCHECK_ALPHA_DEADLINE_SECONDS",
    "NOVCHECK_ALPHA_LIVE_SMOKE_RUN",
)


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def validate_run_bounds(cap: int, deadline: int) -> None:
    """Cap may be lowered, never raised; the deadline override is bounded."""
    if not 1 <= cap <= HARD_CALL_CAP:
        raise ValueError(f"call cap must be within 1..{HARD_CALL_CAP}")
    if not MIN_DEADLINE_SECONDS <= deadline <= MAX_DEADLINE_SECONDS:
        raise ValueError(
            f"deadline must be within {MIN_DEADLINE_SECONDS}..{MAX_DEADLINE_SECONDS} seconds"
        )


def validate_phase6_sources(value: int) -> None:
    """A per-run Phase 6 source limit may lower the default, never raise it."""
    if not 1 <= value <= PHASE6_DEFAULT_MAX_SOURCES_PER_MCU:
        raise ValueError(
            f"phase 6 sources per unit must be within 1..{PHASE6_DEFAULT_MAX_SOURCES_PER_MCU}"
        )


def validate_search_documents(documents: int | None, page_floor: int | None) -> None:
    """ADR-068: per-run search documents and their page floor, both or neither."""
    if documents is None and page_floor is None:
        return
    if documents is None or page_floor is None:
        raise ValueError("search documents and the page floor go together")
    low, high = SEARCH_DOCUMENTS_RANGE
    if isinstance(documents, bool) or not low <= documents <= high:
        raise ValueError(f"search documents must be within {low}..{high}")
    low, high = SEARCH_PAGE_FLOOR_RANGE
    if isinstance(page_floor, bool) or not low <= page_floor <= high:
        raise ValueError(f"search page floor must be within {low}..{high}")


def guaranteed_searches_ok(searches: int, openalex_first: bool) -> bool:
    """ADR-159: 2 to 4 searches a part, and only with OpenAlex first."""
    from novelty_harness.research.adaptive.guaranteed_share import (
        MAX_PART_SEARCHES,
        MIN_PART_SEARCHES,
    )

    return (
        type(searches) is int
        and MIN_PART_SEARCHES <= searches <= MAX_PART_SEARCHES
        and openalex_first
    )


def validate_search_review_permission(value: str) -> None:
    """ADR-062: a short non-secret permission identity, matched exactly everywhere."""
    from novelty_harness.research.review_failure import (
        PERMISSION_ID_PATTERN,
        valid_permission_id,
    )

    if not valid_permission_id(value):
        raise ValueError(f"search review failure permission must match {PERMISSION_ID_PATTERN}")


def _recovery_conflict(rules: tuple[str, ...] | list[str]) -> bool:
    """ADR-146, the Mac's read W2, F2 (the settings' own check, mirrored before any file
    is written): piece 1 names positions that only piece 2's block shows."""
    return "reask-all-faults-v1" in rules and "reask-baseline-shown-v1" not in rules


def overrides(
    cap: int,
    deadline: int,
    *,
    phase6_max_sources_per_mcu: int | None = None,
    search_review_failure_permission: str | None = None,
    peak_hours_permission: str | None = None,
    peak_prices: tuple[float, float] | None = None,
    search_max_documents: int | None = None,
    search_page_floor: int | None = None,
    stop_after_freeze: bool = False,
    max_targets: int | None = None,
    assumed_input_tokens_per_call: int | None = None,
    stop_after_decomposition: bool = False,
    decomposition_scope: str = "original",
    probe_full_run_cap: int | None = None,
    disagreement_scope: str = DEFAULT_DISAGREEMENT_SCOPE,
    verdict_rules: tuple[str, ...] = (),
    model: str = MODEL,
    source_guard: str | None = None,
    excluded_sources: tuple[str, ...] = (),
    answer_recovery: tuple[str, ...] = (),
    copy_with_text: bool = False,
    openalex_first: bool = False,
    crossref_abstracts: bool = False,
    guaranteed_searches: int | None = None,
) -> dict[str, str]:
    validate_run_bounds(cap, deadline)
    if model not in MODEL_PRICES:
        raise ValueError(f"model {model!r} is not in the kit's price table")
    if excluded_sources and source_guard is None:
        raise ValueError("excluded sources need --source-guard")
    values = {
        "NOVCHECK_ALPHA_MODEL": model,
        "NOVCHECK_ALPHA_MAX_MODEL_CALLS": str(cap),
        "NOVCHECK_ALPHA_MAX_OUTPUT_TOKENS": str(MAX_OUTPUT_TOKENS),
        "NOVCHECK_ALPHA_MAX_REPORT_CALLS": str(MAX_REPORT_CALLS),
        "NOVCHECK_ALPHA_EXECUTION_PROFILE": PROFILE,
        "NOVCHECK_ALPHA_DEADLINE_SECONDS": str(deadline),
        "NOVCHECK_ALPHA_LIVE_SMOKE_RUN": "true",
    }
    if phase6_max_sources_per_mcu is not None:
        validate_phase6_sources(phase6_max_sources_per_mcu)
        values[PHASE6_SOURCES_KEY] = str(phase6_max_sources_per_mcu)
    validate_search_documents(search_max_documents, search_page_floor)
    if search_max_documents is not None and search_page_floor is not None:
        values[SEARCH_DOCUMENTS_KEY] = str(search_max_documents)
        values[SEARCH_PAGE_FLOOR_KEY] = str(search_page_floor)
    if search_review_failure_permission is not None:
        validate_search_review_permission(search_review_failure_permission)
        values[SEARCH_REVIEW_PERMISSION_KEY] = search_review_failure_permission
    if peak_hours_permission is not None:
        validate_search_review_permission(peak_hours_permission)  # same id pattern
        if peak_prices is None:
            raise ValueError("a peak-hours permission needs the peak prices it runs at")
        values[PEAK_PERMISSION_KEY] = peak_hours_permission
        values[PEAK_PRICE_INPUT_KEY] = str(peak_prices[0])
        values[PEAK_PRICE_OUTPUT_KEY] = str(peak_prices[1])
    if stop_after_freeze:
        values[STOP_AFTER_FREEZE_KEY] = "true"
    if max_targets is not None:  # ADR-113
        validate_max_targets(max_targets)
        values[MAX_TARGETS_KEY] = str(max_targets)
        if assumed_input_tokens_per_call is not None:
            values[ASSUMED_INPUT_KEY] = str(assumed_input_tokens_per_call)
        if stop_after_decomposition != (probe_full_run_cap is not None):
            raise ValueError("a probe and its full-run cap go together")
        if stop_after_decomposition and probe_full_run_cap is not None:
            validate_run_bounds(probe_full_run_cap, MIN_DEADLINE_SECONDS)
            values[STOP_AFTER_DECOMPOSITION_KEY] = "true"
            values[PROBE_FULL_RUN_KEY] = str(probe_full_run_cap)
    elif (
        assumed_input_tokens_per_call is not None
        or stop_after_decomposition
        or probe_full_run_cap is not None
    ):
        raise ValueError("the finish check's settings need its maximum of targets")
    if decomposition_scope not in DECOMPOSITION_SCOPES:  # ADR-114
        raise ValueError(f"decomposition scope must be one of {DECOMPOSITION_SCOPES}")
    if decomposition_scope != "original":
        values[DECOMPOSITION_SCOPE_KEY] = decomposition_scope
    if disagreement_scope not in DISAGREEMENT_SCOPES:  # ADR-121
        raise ValueError(f"disagreement scope must be one of {DISAGREEMENT_SCOPES}")
    if disagreement_scope != DEFAULT_DISAGREEMENT_SCOPE:
        if decomposition_scope != "part-scope-v3" or max_targets is None:
            raise ValueError("the scoped disagreement rule needs part-scope-v3 and max targets")
        values[DISAGREEMENT_SCOPE_KEY] = disagreement_scope
    if verdict_rules:  # ADR-125 onward
        if (
            disagreement_scope != "scoped-v1"
            or not set(verdict_rules) <= set(VERDICT_RULES)
            or _rules_conflict(verdict_rules)
        ):
            raise ValueError(f"verdict rules need scoped-v1 and must be in {VERDICT_RULES}")
        values[VERDICT_RULES_KEY] = ",".join(sorted(set(verdict_rules)))
    if source_guard is not None:  # ADR-137; absent by default
        values["NOVCHECK_ALPHA_SOURCE_GUARD"] = source_guard
        values["NOVCHECK_ALPHA_EXCLUDED_SOURCES"] = ",".join(excluded_sources)
    if answer_recovery:  # ADR-139
        if not set(answer_recovery) <= set(ANSWER_RECOVERY_RULES):
            raise ValueError(f"answer recovery rules must be in {ANSWER_RECOVERY_RULES}")
        if _recovery_conflict(answer_recovery):
            raise ValueError("answer recovery: reask-all-faults-v1 needs reask-baseline-shown-v1")
        values[ANSWER_RECOVERY_KEY] = ",".join(sorted(set(answer_recovery)))
    if copy_with_text:  # ADR-154; absent by default
        values["NOVCHECK_ALPHA_COPY_WITH_TEXT"] = "true"
    if openalex_first:  # ADR-155; absent by default
        values["NOVCHECK_ALPHA_OPENALEX_FIRST"] = "true"
    if crossref_abstracts:  # ADR-156; absent by default
        values["NOVCHECK_ALPHA_CROSSREF_ABSTRACTS"] = "true"
    if guaranteed_searches is not None:  # ADR-159; absent by default
        if not guaranteed_searches_ok(guaranteed_searches, openalex_first):
            raise ValueError("guaranteed searches are 2 to 4 a part and need openalex-first")
        values["NOVCHECK_ALPHA_GUARANTEED_SEARCHES"] = str(guaranteed_searches)
    return values


def validate_max_targets(value: int) -> None:
    low, high = MAX_TARGETS_RANGE
    if isinstance(value, bool) or not low <= value <= high:
        raise ValueError(f"maximum targets must be within {low}..{high}")


def config_presence(path: Path) -> Check:
    """Metadata only (lstat); the credential file content is never opened here."""
    if not os.path.lexists(path):
        return Check("credential_file_present", False, f"missing: {path}")
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        return Check("credential_file_present", False, "not a private (0600) regular file")
    return Check("credential_file_present", True, f"{path} private regular file")


def openalex_key_presence(config: Path) -> Check | None:
    """ADR-157: metadata only, like the file above; None where the owner has no key file."""
    from novelty_harness.web.openalex_key import KEY_FILE, through_a_link

    path = config.parent / KEY_FILE
    if not os.path.lexists(path):
        return None
    info = os.lstat(path)
    ok = (
        stat.S_ISREG(info.st_mode)
        and not info.st_mode & 0o077
        and info.st_uid == os.getuid()
        and not through_a_link(path)
    )
    said = (
        "private regular file; its key is sent to OpenAlex"
        if ok
        else "not your own private file, or behind a link"
    )
    return Check("openalex_key_file", ok, said)


def ledger_total(jobs_dir: Path) -> tuple[int, int]:
    """Cumulative actual model wire reservations across every retained job."""
    total = jobs = 0
    for path in sorted(jobs_dir.glob("*/model-attempts.jsonl")):
        jobs += 1
        total += sum(1 for line in path.read_text().splitlines() if line.strip())
    return total, jobs


def active_jobs(jobs_dir: Path) -> list[str]:
    active: list[str] = []
    for path in jobs_dir.glob("*/status.json"):
        try:
            state = json.loads(path.read_text()).get("state")
        except (OSError, ValueError):
            active.append(path.parent.name + ":unreadable")
            continue
        if state in {"queued", "running"}:
            active.append(path.parent.name)
    return active


def admission_free(jobs_dir: Path) -> Check:
    if (jobs_dir / "execution.blocked").exists():
        return Check("admission_free", False, "execution.blocked fence present")
    lock = jobs_dir / "execution.lock"
    if lock.exists():
        descriptor = os.open(lock, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        except BlockingIOError:
            return Check("admission_free", False, "execution.lock held by another job")
        finally:
            os.close(descriptor)
    active = active_jobs(jobs_dir)
    if active:
        return Check("admission_free", False, "queued/running jobs: " + ",".join(active))
    return Check("admission_free", True, "no fence, lock free, no active job")


def git_state(root: Path) -> tuple[str, bool]:
    head = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return head, not dirty


def supervisor_import_root() -> Path:
    """Where the isolated (-I) supervisor/worker will import novelty_harness from."""
    output = subprocess.run(
        [sys.executable, "-I", "-c", "import novelty_harness;print(novelty_harness.__file__)"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return Path(output).resolve().parents[2]


def validate_approval(
    record: dict[str, Any],
    *,
    cap: int,
    deadline: int,
    prior_calls: int,
    overall_cap: int = OVERALL_CALL_CAP,
    phase6_max_sources_per_mcu: int | None = None,
    search_review_failure_permission: str | None = None,
    peak_hours_permission: str | None = None,
    search_max_documents: int | None = None,
    search_page_floor: int | None = None,
    input_sha256: str = REFERENCE_IDEA_SHA256,
    as_of: str | None = None,
    stop_after_freeze: bool = False,
    max_targets: int | None = None,
    stop_after_decomposition: bool = False,
    decomposition_scope: str | None = None,
    probe_full_run_cap: int | None = None,
    disagreement_scope: str = DEFAULT_DISAGREEMENT_SCOPE,
    verdict_rules: tuple[str, ...] = (),
    model: str = MODEL,
    source_guard: str | None = None,
    excluded_sources: tuple[str, ...] = (),
    answer_recovery: tuple[str, ...] = (),
    copy_with_text: bool = False,
    openalex_first: bool = False,
    crossref_abstracts: bool = False,
    guaranteed_searches: int | None = None,
) -> list[str]:
    """Return every mismatch between the owner approval record and this run."""
    expected: dict[str, Any] = {
        "status": "EXPLICITLY_APPROVED",
        "input_sha256": input_sha256,
        "execution_profile": PROFILE,
        "model": model,
        "authorized_submissions": 1,
        "automatic_resubmission": False,
        "maximum_output_tokens_per_call": MAX_OUTPUT_TOKENS,
        "overall_cap": overall_cap,
        "prior_actual_calls": prior_calls,
    }
    # ADR-104: an --idea-file run's record also names its as-of date exactly.
    # A record that names as_of must match the run's date, so a file record holding the
    # reference text cannot authorise a reference run with another date (review F2).
    if as_of is not None or "as_of" in record:
        expected["as_of"] = REFERENCE_AS_OF if as_of is None else as_of
    problems = [
        f"{key}: expected {value!r}, found {record.get(key)!r}"
        for key, value in expected.items()
        if record.get(key) != value
    ]
    # ADR-059: the record names the per-run source limit exactly, or none at all.
    if record.get("phase6_max_sources_per_mcu") != phase6_max_sources_per_mcu:
        problems.append(
            f"phase6_max_sources_per_mcu: expected {phase6_max_sources_per_mcu!r}, "
            f"found {record.get('phase6_max_sources_per_mcu')!r}"
        )
    # ADR-062: the record names the owner's review-failure permission exactly, or none.
    if record.get("search_review_failure_permission") != search_review_failure_permission:
        problems.append(
            "search_review_failure_permission: expected "
            f"{search_review_failure_permission!r}, "
            f"found {record.get('search_review_failure_permission')!r}"
        )
    # ADR-068: the record names the per-run search documents and page floor exactly, or
    # neither.
    for key, value in (
        ("search_max_documents", search_max_documents),
        ("search_page_floor", search_page_floor),
    ):
        found = record.get(key)
        if found != value or type(found) is not type(value):  # no 36.0 or True
            problems.append(f"{key}: expected {value!r}, found {found!r}")
    # ADR-064: the record names the one-run peak-hours permission exactly, or none,
    # and with it the positive peak prices the run must be priced at.
    if record.get("peak_hours_permission") != peak_hours_permission:
        problems.append(
            f"peak_hours_permission: expected {peak_hours_permission!r}, "
            f"found {record.get('peak_hours_permission')!r}"
        )
    if record.get("peak_hours_permission") is not None:
        for key in ("peak_price_input_per_mtok", "peak_price_output_per_mtok"):
            price = record.get(key)
            if (
                isinstance(price, bool)
                or not isinstance(price, int | float)
                or not math.isfinite(price)
                or price <= 0
            ):
                problems.append(f"{key}: a finite positive price is required, found {price!r}")
    # ADR-105: the record says whether the paid part ends at the freeze; absent means no.
    found_stop = record.get("stop_after_freeze", False)
    if found_stop is not stop_after_freeze:
        problems.append(f"stop_after_freeze: expected {stop_after_freeze!r}, found {found_stop!r}")
    # ADR-113: the record names the maximum of targets when it is not the default 8 (or
    # always may), and whether the run ends after decomposition; absent means no.
    if max_targets is not None:
        found_targets = record.get("maximum_targets", DEFAULT_MAX_TARGETS)
        if found_targets != max_targets or type(found_targets) is not int:
            problems.append(f"maximum_targets: expected {max_targets!r}, found {found_targets!r}")
    elif "maximum_targets" in record:
        problems.append("maximum_targets: named in the record but not set for this run")
    found_probe = record.get("stop_after_decomposition", False)
    if found_probe is not stop_after_decomposition:
        problems.append(
            f"stop_after_decomposition: expected {stop_after_decomposition!r}, "
            f"found {found_probe!r}"
        )
    # ADR-114: absent means the kit default (part-scope-v1); "original" must be named.
    if decomposition_scope is not None:
        found_scope = record.get("decomposition_scope", DEFAULT_DECOMPOSITION_SCOPE)
        if found_scope != decomposition_scope:
            problems.append(
                f"decomposition_scope: expected {decomposition_scope!r}, found {found_scope!r}"
            )
    # ADR-121: absent means every-target; scoped-v1 must be named.
    found_disagreement = record.get("disagreement_scope", DEFAULT_DISAGREEMENT_SCOPE)
    if found_disagreement != disagreement_scope:
        problems.append(
            f"disagreement_scope: expected {disagreement_scope!r}, found {found_disagreement!r}"
        )
    # ADR-125 onward: absent means none; each rule must be named, in sorted order.
    # ADR-137: the source guard and its exclusion list are named exactly, or not at all.
    if record.get("source_guard") != source_guard:
        problems.append(
            f"source_guard: expected {source_guard!r}, found {record.get('source_guard')!r}"
        )
    found_excluded = record.get("excluded_sources", [])
    if found_excluded != sorted(set(excluded_sources)):
        problems.append(
            f"excluded_sources: expected {sorted(set(excluded_sources))!r}, "
            f"found {found_excluded!r}"
        )
    # ADR-154: named as true when chosen; absent (or false) otherwise.
    if record.get("copy_with_text", False) is not copy_with_text:
        problems.append(
            f"copy_with_text: expected {copy_with_text!r}, found {record.get('copy_with_text')!r}"
        )
    # ADR-155: named as true when chosen; absent (or false) otherwise.
    if record.get("openalex_first", False) is not openalex_first:
        problems.append(
            f"openalex_first: expected {openalex_first!r}, found {record.get('openalex_first')!r}"
        )
    # ADR-156: named as true when chosen; absent (or false) otherwise.
    if record.get("crossref_abstracts", False) is not crossref_abstracts:
        problems.append(
            f"crossref_abstracts: expected {crossref_abstracts!r}, "
            f"found {record.get('crossref_abstracts')!r}"
        )
    # ADR-159: named with its number when chosen; absent otherwise.
    share = record.get("guaranteed_searches")
    if share != guaranteed_searches or type(share) is not type(guaranteed_searches):
        problems.append(f"guaranteed_searches: expected {guaranteed_searches!r}, found {share!r}")
    found_rules = record.get("verdict_rules", [])
    if found_rules != sorted(set(verdict_rules)):
        problems.append(
            f"verdict_rules: expected {sorted(set(verdict_rules))!r}, found {found_rules!r}"
        )
    # ADR-139: absent means none; each rule must be named, in sorted order.
    found_recovery = record.get("answer_recovery", [])
    if found_recovery != sorted(set(answer_recovery)):
        problems.append(
            f"answer_recovery: expected {sorted(set(answer_recovery))!r}, found {found_recovery!r}"
        )
    found_full = record.get("probe_full_run_cap")  # with the probe: named exactly
    if found_full != probe_full_run_cap or (found_full is not None and type(found_full) is not int):
        problems.append(
            f"probe_full_run_cap: expected {probe_full_run_cap!r}, found {found_full!r}"
        )
    approved_calls = record.get("maximum_new_calls")
    if not isinstance(approved_calls, int) or approved_calls < cap:
        problems.append(f"maximum_new_calls {approved_calls!r} does not cover cap {cap}")
    approved_deadline = record.get("deadline_seconds")
    if not isinstance(approved_deadline, int) or approved_deadline < deadline:
        problems.append(f"deadline_seconds {approved_deadline!r} does not cover {deadline}")
    if prior_calls + cap > overall_cap:
        problems.append(f"{prior_calls}+{cap} exceeds overall cap {overall_cap}")
    return problems


def token_bound(cap: int, *, input_tokens_per_call: int) -> dict[str, int]:
    return {
        "max_output_tokens": cap * MAX_OUTPUT_TOKENS,
        "assumed_max_input_tokens": cap * input_tokens_per_call,
    }


def spend_bound(
    cap: int, *, input_tokens_per_call: int, price_in: float, price_out: float
) -> float:
    bound = token_bound(cap, input_tokens_per_call=input_tokens_per_call)
    return (
        bound["assumed_max_input_tokens"] * price_in + bound["max_output_tokens"] * price_out
    ) / 1_000_000


def peak_conflict(start: datetime, seconds: int) -> bool:
    """True when any minute of the run window falls in DeepSeek peak pricing.

    Peak: Monday-Friday 01:00-04:00 and 06:00-10:00 UTC; weekends are off-peak.
    """
    for minute in range(0, seconds // 60 + 2):
        moment = start + timedelta(minutes=minute)
        if moment.weekday() < 5 and (1 <= moment.hour < 4 or 6 <= moment.hour < 10):
            return True
    return False


def off_peak_check(
    now: datetime,
    seconds: int,
    *,
    permission: str | None,
    record: dict[str, Any] | None,
    price_in: float | None,
    price_out: float | None,
) -> Check:
    """ADR-064: off-peak as before, or peak on the owner's recorded one-run permission
    only when the run's prices (and so its running spend stop) are the recorded peak prices.
    """
    window = f"run window from {now.isoformat(timespec='minutes')} must avoid peak pricing"
    if not peak_conflict(now, seconds):
        return Check("off_peak_window", True, window)
    if permission is None:
        return Check("off_peak_window", False, window)
    if record is None or record.get("peak_hours_permission") != permission:
        return Check(
            "off_peak_window", False, f"peak hours permission {permission!r} is not recorded"
        )
    recorded = (record.get("peak_price_input_per_mtok"), record.get("peak_price_output_per_mtok"))
    if price_in is None or price_out is None or (price_in, price_out) != recorded:
        return Check(
            "off_peak_window", False, "peak run must be priced at the recorded peak prices"
        )
    return Check(
        "off_peak_window",
        True,
        f"peak hours permitted for this one run by {permission}; peak prices apply",
    )


def peak_permission_uses(jobs_dir: Path, evidence_root: Path, permission: str) -> list[str]:
    """ADR-064: earlier jobs or kit runs that already recorded this permission.

    The kit's reservation and copied approval are written before submission, so a kit
    stopped before the worker writes run-settings.json still uses the id up.
    """
    evidence = "*/live-smoke-*/"
    paths = [
        *sorted(jobs_dir.glob("*/run-settings.json")),
        *sorted(evidence_root.glob(evidence + "summary.json")),
        *sorted(evidence_root.glob(evidence + "submission-reservation.json")),
        *sorted(evidence_root.glob(evidence + "live-submission-approval.json")),
    ]
    used: list[str] = []
    for path in paths:
        try:
            recorded: Any = json.loads(path.read_text())
        except (OSError, ValueError):
            used.append("unreadable:" + str(path))
            continue
        if not isinstance(recorded, dict):
            continue
        record = cast(dict[str, Any], recorded)
        nested: Any = record.get("effective_settings")
        effective = cast(dict[str, Any], nested) if isinstance(nested, dict) else {}
        if permission in (
            record.get("peak_hours_permission"),
            effective.get("peak_hours_permission"),
        ):
            used.append(str(path))
    return used


def safe_assumed_input_tokens(documents: int, sources_per_mcu: int) -> int:
    """ADR-068: the smallest assumed input per call that covers the largest Phase 7
    request at these search settings, rounded up to 10,000 tokens."""
    chars = (
        PHASE7_PACKET_FIXED_CHARS
        + PHASE7_MAX_TARGETS * PHASE7_PACKET_TARGET_CHARS
        + PHASE7_MAX_TARGETS * sources_per_mcu * PHASE7_PACKET_COMPARISON_CHARS
        + documents * PHASE7_PACKET_DOCUMENT_CHARS
    )
    tokens = math.ceil(chars * PHASE7_TOKENS_PER_CHAR) + MAX_OUTPUT_TOKENS
    return math.ceil(tokens / 10_000) * 10_000


def worst_call_cost(input_tokens_per_call: int, price_in: float, price_out: float) -> float:
    return (input_tokens_per_call * price_in + MAX_OUTPUT_TOKENS * price_out) / 1_000_000


def running_spend(
    job_dir: Path, *, price_in: float, price_out: float, worst_call: float
) -> dict[str, Any]:
    """Cost so far from logged usage; every unobserved reservation is priced worst-case.

    Every input token is priced as a cache miss. ``projected`` adds one further
    worst-case call, so the run stops before a call that could pass the ceiling.
    """

    def rows(name: str) -> list[dict[str, Any]]:
        path = job_dir / name
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    reserved = len(rows("model-attempts.jsonl"))
    # Per-call usage is journaled as each call finishes; the end-of-run file is the
    # fallback for jobs from code without the live journal.
    observed = rows("model-usage-live.jsonl") or rows("model-observations.jsonl")
    measured = 0.0
    unmeasured = 0
    for row in observed:
        tokens_in, tokens_out = row.get("input_tokens"), row.get("output_tokens")
        if tokens_in is None or tokens_out is None:
            unmeasured += 1
        else:
            measured += (int(tokens_in) * price_in + int(tokens_out) * price_out) / 1_000_000
    in_flight = max(reserved - len(observed), 0)
    committed = measured + (unmeasured + in_flight) * worst_call
    return {
        "reserved_calls": reserved,
        "observed_calls": len(observed),
        "in_flight_calls": in_flight,
        "measured_cost": round(measured, 4),
        "committed_cost_bound": round(committed, 4),
        "projected_with_next_call": round(committed + worst_call, 4),
    }


def stop_job(job_dir: Path) -> None:
    """Terminate only the supervisor and worker processes of this one job."""
    subprocess.run(["pkill", "-TERM", "-f", str(job_dir.absolute())], check=False)


def preflight(
    args: argparse.Namespace, *, now: datetime | None = None
) -> tuple[list[Check], dict[str, Any]]:
    checks: list[Check] = []
    facts: dict[str, Any] = {}
    try:
        validate_run_bounds(args.cap, args.deadline_seconds)
        checks.append(
            Check("cap_and_deadline", True, f"cap={args.cap} deadline={args.deadline_seconds}s")
        )
    except ValueError as error:
        checks.append(Check("cap_and_deadline", False, str(error)))
    sources: int | None = args.phase6_max_sources_per_mcu
    if sources is not None:
        try:
            validate_phase6_sources(sources)
            checks.append(
                Check("phase6_source_limit", True, f"{sources} per unit (default 3; tighten only)")
            )
        except ValueError as error:
            checks.append(Check("phase6_source_limit", False, str(error)))
            sources = None
    search_documents: int | None = args.search_max_documents
    search_floor: int | None = args.search_page_floor
    if search_documents is not None or search_floor is not None:
        try:
            validate_search_documents(search_documents, search_floor)
            checks.append(
                Check(
                    "search_documents",
                    True,
                    f"{search_documents} documents, page floor {search_floor} "
                    "(unit-round-robin-v2; default 12 documents, v1 paging)",
                )
            )
        except ValueError as error:
            checks.append(Check("search_documents", False, str(error)))
            search_documents = search_floor = None
    if search_documents is not None:
        # ADR-068 (Mac review, 27 Dec): refuse per-run search documents unless the spend
        # stop's assumed input per call covers the largest Phase 7 request they allow.
        safe = safe_assumed_input_tokens(
            search_documents, sources or PHASE6_DEFAULT_MAX_SOURCES_PER_MCU
        )
        facts["safe_assumed_input_tokens_per_call"] = safe
        checks.append(
            Check(
                "assumed_input_covers_search",
                args.assumed_input_tokens_per_call >= safe,
                f"--assumed-input-tokens-per-call {args.assumed_input_tokens_per_call}; "
                f"at least {safe} needed for {search_documents} documents and "
                f"{sources or PHASE6_DEFAULT_MAX_SOURCES_PER_MCU} sources per unit",
            )
        )
    permission: str | None = args.search_review_failure_permission
    if permission is not None:
        try:
            validate_search_review_permission(permission)
            checks.append(
                Check(
                    "search_review_failure_permission",
                    True,
                    f"{permission}: a BLOCKED search-plan review is recorded and the run "
                    "continues (reference profile; plan stays unreviewed)",
                )
            )
        except ValueError as error:
            checks.append(Check("search_review_failure_permission", False, str(error)))
            permission = None
    peak: str | None = args.peak_hours_permission
    if peak is not None:
        try:
            validate_search_review_permission(peak)
            checks.append(Check("peak_hours_permission", True, f"{peak}: one peak-hours run"))
        except ValueError as error:
            checks.append(Check("peak_hours_permission", False, str(error)))
            peak = None
    if args.stop_after_freeze:  # ADR-105
        checks.append(
            Check(
                "stop_after_freeze",
                True,
                "the paid part ends at the Phase 7 freeze; the report step follows at 0 calls",
            )
        )
    try:  # ADR-113
        validate_max_targets(args.max_targets)
        if not 1 <= args.assumed_input_tokens_per_call <= ASSUMED_INPUT_MAX:
            raise ValueError(f"assumed input per call must be within 1..{ASSUMED_INPUT_MAX}")
        if args.stop_after_decomposition != (args.probe_full_run_cap is not None):
            raise ValueError("a probe and its full-run cap go together")
        if args.probe_full_run_cap is not None:
            validate_run_bounds(args.probe_full_run_cap, MIN_DEADLINE_SECONDS)
        checks.append(
            Check(
                "finish_check",
                True,
                f"at most {args.max_targets} targets; refused after decomposition if the run "
                "cannot be expected to reach the freeze"
                + (
                    f"; ends after decomposition (probe for a {args.probe_full_run_cap}-call run)"
                    if args.stop_after_decomposition
                    else ""
                ),
            )
        )
        max_targets: int | None = args.max_targets
    except ValueError as error:
        checks.append(Check("finish_check", False, str(error)))
        max_targets = None
    checks.append(  # ADR-114
        Check(
            "decomposition_scope",
            args.decomposition_scope in DECOMPOSITION_SCOPES,
            "parts are only what the idea is and does (decompositions v3)"
            if args.decomposition_scope == "part-scope-v1"
            else "part scope, and parts paired by mutual best match (ADR-118)"
            if args.decomposition_scope == "part-scope-v2"
            else "part scope, mutual best pairs, steps and whole configuration set aside (ADR-119)"
            if args.decomposition_scope == "part-scope-v3"
            else f"decomposition scope {args.decomposition_scope!r}",
        )
    )
    checks.append(  # ADR-121
        Check(
            "disagreement_scope",
            getattr(args, "disagreement_scope", DEFAULT_DISAGREEMENT_SCOPE) in DISAGREEMENT_SCOPES
            and (
                getattr(args, "disagreement_scope", DEFAULT_DISAGREEMENT_SCOPE)
                == DEFAULT_DISAGREEMENT_SCOPE
                or (args.decomposition_scope == "part-scope-v3" and max_targets is not None)
            ),
            "every disagreement blocks every target (default)"
            if getattr(args, "disagreement_scope", DEFAULT_DISAGREEMENT_SCOPE)
            == DEFAULT_DISAGREEMENT_SCOPE
            else "a disagreement blocks only the targets it concerns, during the run; "
            "global items block all (ADR-117 scoped-v1 at g0, ADR-121); "
            "finish floor counts judges on every target",
        )
    )
    rules = tuple(sorted(set(getattr(args, "verdict_rule", None) or ())))
    if getattr(args, "disagreement_scope", DEFAULT_DISAGREEMENT_SCOPE) == "scoped-v1":
        # Mac review, 28 Dec: under scoped-v1 a stated unknown blocks nothing (ADR-117
        # V1), so a part could be called new although a stated unknown concerns it.
        # A scoped run must name one version of Rule 4 (ADR-127). Default runs have no
        # such line.
        checks.append(
            Check(
                "stated_unknown_rule",
                bool(set(rules) & set(STATED_UNKNOWN_RULES)),
                "scoped-v1 names a stated-unknown rule: "
                + (", ".join(sorted(set(rules) & set(STATED_UNKNOWN_RULES))) or "none (refused)"),
            )
        )
    recovery = tuple(getattr(args, "answer_recovery", None) or ())
    if recovery:  # ADR-139; no check line by default, so the preflight is unchanged
        checks.append(
            Check(
                "answer_recovery",
                set(recovery) <= set(ANSWER_RECOVERY_RULES) and not _recovery_conflict(recovery),
                "answer recovery rules: "
                + ", ".join(sorted(set(recovery)))
                + (
                    " (reask-all-faults-v1 needs reask-baseline-shown-v1)"
                    if _recovery_conflict(recovery)
                    else ""
                ),
            )
        )
        if "call-time-limit-v1" in recovery:  # ADR-145: checked before any paid call
            from novelty_harness.providers.deepseek import call_time_limit_ready

            checks.append(
                Check(
                    "call_time_limit_decoder",
                    call_time_limit_ready(),
                    "httpx provides the content decoder the timed call path uses",
                )
            )
    share, first = (
        getattr(args, "guaranteed_searches", None),
        getattr(args, "openalex_first", False),
    )
    share_ok = share is not None and guaranteed_searches_ok(share, first)
    if share is not None:  # ADR-159; no check line by default, so the preflight is unchanged
        checks.append(
            Check(
                "guaranteed_searches",
                share_ok,
                f"{share} guaranteed searches a part (2 to 4, with --openalex-first)",
            )
        )
    if rules:  # ADR-125 onward; no check line by default, so the preflight is unchanged
        checks.append(
            Check(
                "verdict_rules",
                set(rules) <= set(VERDICT_RULES)
                and not _rules_conflict(rules)
                and getattr(args, "disagreement_scope", DEFAULT_DISAGREEMENT_SCOPE) == "scoped-v1",
                "research verdict rules: " + ", ".join(rules),
            )
        )
    prices: tuple[float, float] | None = None
    if args.price_input_per_mtok is not None and args.price_output_per_mtok is not None:
        prices = (args.price_input_per_mtok, args.price_output_per_mtok)
    facts["effective_overlay"] = {
        key: value
        for key, value in overrides(
            min(max(args.cap, 1), HARD_CALL_CAP),
            min(max(args.deadline_seconds, MIN_DEADLINE_SECONDS), MAX_DEADLINE_SECONDS),
            phase6_max_sources_per_mcu=sources,
            search_review_failure_permission=permission,
            peak_hours_permission=peak if prices is not None else None,
            peak_prices=prices,
            search_max_documents=search_documents,
            search_page_floor=search_floor,
            stop_after_freeze=args.stop_after_freeze,
            max_targets=max_targets,
            assumed_input_tokens_per_call=args.assumed_input_tokens_per_call
            if max_targets is not None
            else None,
            stop_after_decomposition=args.stop_after_decomposition and max_targets is not None,
            decomposition_scope=args.decomposition_scope,
            probe_full_run_cap=args.probe_full_run_cap
            if args.stop_after_decomposition and max_targets is not None
            else None,
            disagreement_scope=getattr(args, "disagreement_scope", DEFAULT_DISAGREEMENT_SCOPE)
            if args.decomposition_scope == "part-scope-v3" and max_targets is not None
            else DEFAULT_DISAGREEMENT_SCOPE,
            verdict_rules=rules
            if args.decomposition_scope == "part-scope-v3"
            and max_targets is not None
            and getattr(args, "disagreement_scope", DEFAULT_DISAGREEMENT_SCOPE) == "scoped-v1"
            and set(rules) <= set(VERDICT_RULES)
            and not _rules_conflict(rules)
            else (),
            model=getattr(args, "model", MODEL),
            source_guard=getattr(args, "source_guard", None),
            excluded_sources=getattr(args, "excluded_source_ids", ()),
            answer_recovery=recovery
            if set(recovery) <= set(ANSWER_RECOVERY_RULES) and not _recovery_conflict(recovery)
            else (),
            copy_with_text=getattr(args, "copy_with_text", False),
            openalex_first=getattr(args, "openalex_first", False),
            crossref_abstracts=getattr(args, "crossref_abstracts", False),
            guaranteed_searches=share if share_ok else None,
        ).items()
    }
    checks.append(
        Check(
            "execution_profile",
            facts["effective_overlay"]["NOVCHECK_ALPHA_EXECUTION_PROFILE"] == PROFILE,
            f"forced by derived config overlay: {PROFILE} (web default legacy-v1 unchanged)",
        )
    )
    checks.append(config_presence(args.config))
    if key_check := openalex_key_presence(args.config):
        checks.append(key_check)
    facts["DEEPSEEK_API_KEY_env_present_informational"] = (
        os.environ.get("DEEPSEEK_API_KEY") is not None
    )
    idea_sha256 = REFERENCE_IDEA_SHA256
    idea_as_of: str | None = None
    if args.idea_file is None and args.as_of is None:
        idea_ok = hashlib.sha256(REFERENCE_IDEA.encode()).hexdigest() == REFERENCE_IDEA_SHA256
        checks.append(Check("reference_idea", idea_ok, f"sha256={REFERENCE_IDEA_SHA256}"))
    else:
        # ADR-104: only the hash, size and date are recorded, never the text.
        try:
            text, idea_sha256, idea_as_of = load_idea(args.idea_file, args.as_of)
            facts.update(idea_sha256=idea_sha256, idea_bytes=len(text.encode()), as_of=idea_as_of)
            checks.append(Check("idea_file", True, f"sha256={idea_sha256} as_of={idea_as_of}"))
        except (OSError, ValueError) as error:
            checks.append(
                Check(
                    "idea_file",
                    False,
                    type(error).__name__
                    + ": "
                    + (
                        str(error)
                        if isinstance(error, ValueError)
                        and not isinstance(error, UnicodeDecodeError)
                        else "unreadable"
                    ),
                )
            )
    jobs_dir = args.config.parent / "data" / "jobs"
    if jobs_dir.is_dir():
        total, jobs = ledger_total(jobs_dir)
        remaining = args.overall_cap - total
        facts.update(ledger_calls=total, ledger_jobs=jobs, remaining_overall=remaining)
        checks.append(
            Check(
                "overall_ledger",
                remaining >= args.cap,
                f"{total}/{args.overall_cap} used across {jobs} jobs; {remaining} remaining",
            )
        )
        checks.append(admission_free(jobs_dir))
        if args.peak_hours_permission is not None:
            uses = peak_permission_uses(jobs_dir, args.evidence_root, args.peak_hours_permission)
            checks.append(
                Check(
                    "peak_permission_unused",
                    not uses,
                    "already used by " + ", ".join(uses) if uses else "not used by any job",
                )
            )
    else:
        checks.append(Check("overall_ledger", False, f"jobs ledger missing: {jobs_dir}"))
    evidence_parent = args.evidence_root if args.evidence_root.exists() else ROOT
    free = shutil.disk_usage(evidence_parent).free
    checks.append(
        Check("disk_free", free >= MIN_FREE_BYTES, f"{free / 1024**3:.1f} GiB free (>= 3 GiB)")
    )
    try:
        head, clean = git_state(ROOT)
        facts["head"] = head
        checks.append(Check("clean_tree", clean, f"HEAD {head} at {ROOT}"))
    except (OSError, subprocess.CalledProcessError) as error:
        checks.append(Check("clean_tree", False, type(error).__name__))
    try:
        imported = supervisor_import_root()
        checks.append(
            Check(
                "supervisor_imports_this_checkout",
                imported == ROOT,
                f"python -I imports novelty_harness from {imported}",
            )
        )
    except (OSError, subprocess.CalledProcessError) as error:
        checks.append(Check("supervisor_imports_this_checkout", False, type(error).__name__))
    checks.append(Check("platform_darwin", sys.platform == "darwin", sys.platform))
    bound = token_bound(args.cap, input_tokens_per_call=args.assumed_input_tokens_per_call)
    facts["token_bound"] = bound
    if getattr(args, "model", MODEL) != MODEL:  # ADR-136; no line for the default model
        facts["model"] = args.model
        facts["model_prices_per_mtok"] = [args.price_input_per_mtok, args.price_output_per_mtok]
    if args.price_input_per_mtok is not None and args.price_output_per_mtok is not None:
        spend = spend_bound(
            args.cap,
            input_tokens_per_call=args.assumed_input_tokens_per_call,
            price_in=args.price_input_per_mtok,
            price_out=args.price_output_per_mtok,
        )
        facts["spend_bound"] = round(spend, 4)
        # Whole-run worst case is informational; the running ceiling stops spend.
    elif args.max_spend is not None:
        checks.append(Check("spend_ceiling", False, "--max-spend needs both price arguments"))
    priced = args.price_input_per_mtok is not None and args.price_output_per_mtok is not None
    checks.append(
        Check(
            "running_spend_ceiling",
            priced and args.max_spend is not None,
            f"stop before any call that could pass {args.max_spend} USD"
            if priced and args.max_spend is not None
            else "--max-spend and both prices are required",
        )
    )
    now = now or datetime.now(UTC)
    recorded_approval: dict[str, Any] | None = None
    if args.approval_record is not None:
        try:
            loaded: Any = json.loads(args.approval_record.read_text())
            if isinstance(loaded, dict):
                recorded_approval = cast(dict[str, Any], loaded)
        except (OSError, ValueError):
            recorded_approval = None
    checks.append(
        off_peak_check(
            now,
            args.deadline_seconds + SUPERVISOR_GRACE_SECONDS,
            permission=peak,
            record=recorded_approval,
            price_in=args.price_input_per_mtok,
            price_out=args.price_output_per_mtok,
        )
    )
    if args.approval_record is not None:
        try:
            record = json.loads(args.approval_record.read_text())
            problems = validate_approval(
                record,
                cap=args.cap,
                deadline=args.deadline_seconds,
                prior_calls=int(facts.get("ledger_calls", -1)),
                overall_cap=args.overall_cap,
                phase6_max_sources_per_mcu=args.phase6_max_sources_per_mcu,
                search_review_failure_permission=args.search_review_failure_permission,
                peak_hours_permission=args.peak_hours_permission,
                search_max_documents=args.search_max_documents,
                search_page_floor=args.search_page_floor,
                input_sha256=idea_sha256,
                as_of=idea_as_of,
                stop_after_freeze=args.stop_after_freeze,
                max_targets=args.max_targets,
                stop_after_decomposition=args.stop_after_decomposition,
                decomposition_scope=args.decomposition_scope,
                probe_full_run_cap=args.probe_full_run_cap,
                disagreement_scope=getattr(args, "disagreement_scope", DEFAULT_DISAGREEMENT_SCOPE),
                verdict_rules=tuple(getattr(args, "verdict_rule", None) or ()),
                model=getattr(args, "model", MODEL),
                source_guard=getattr(args, "source_guard", None),
                excluded_sources=getattr(args, "excluded_source_ids", ()),
                answer_recovery=tuple(getattr(args, "answer_recovery", None) or ()),
                copy_with_text=getattr(args, "copy_with_text", False),
                openalex_first=getattr(args, "openalex_first", False),
                crossref_abstracts=getattr(args, "crossref_abstracts", False),
                guaranteed_searches=getattr(args, "guaranteed_searches", None),
            )
            consumed = consumed_approvals(args.evidence_root)
            digest = hashlib.sha256(args.approval_record.read_bytes()).hexdigest()
            if digest in consumed:
                problems.append("approval record already consumed by " + consumed[digest])
            checks.append(Check("approval_record", not problems, "; ".join(problems) or digest))
        except (OSError, ValueError) as error:
            checks.append(Check("approval_record", False, type(error).__name__))
    return checks, facts


def consumed_approvals(evidence_root: Path) -> dict[str, str]:
    consumed: dict[str, str] = {}
    for path in evidence_root.glob("*/live-smoke-*/submission-reservation.json"):
        try:
            consumed[json.loads(path.read_text())["approval_sha256"]] = str(path.parent)
        except (OSError, ValueError, KeyError):
            consumed["unreadable:" + str(path)] = str(path.parent)
    return consumed


def next_evidence_dir(evidence_root: Path, day: str) -> Path:
    parent = evidence_root / day
    used = [int(p.name.rsplit("-", 1)[1]) for p in parent.glob("live-smoke-[0-9][0-9]")]
    return parent / f"live-smoke-{max(used, default=0) + 1:02d}"


def write_smoke_overlay(base: Path, destination: Path, values: dict[str, str]) -> None:
    """Write only bounded non-secret settings plus a pointer to the owner file.

    The owner credential file is never opened, read or copied here.
    """
    from novelty_harness.web.config import OVERLAY_BASE_KEY

    lines = [f"{OVERLAY_BASE_KEY}={base.absolute()}"]
    lines.extend(f"{key}={value}" for key, value in values.items())
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def dump(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, default=str) + "\n")


class SummaryError(RuntimeError):
    """The job's evidence cannot be summarized as it stands."""


def checked_review_failure(failures: list[Path], *, permission_id: object) -> Any:
    """ADR-062: validate the one failure record against its contract, the plan the run
    wrote beside it, and the run's recorded permission. Any mismatch fails loudly."""
    from pydantic import ValidationError

    from novelty_harness.research.models import ResearchPlan
    from novelty_harness.research.review_failure import SearchPlanReviewFailure

    if len(failures) != 1:
        raise SummaryError(f"expected one search-plan review failure record, found {len(failures)}")
    plan_path = failures[0].parent / "search_plan.json"
    try:
        failure = SearchPlanReviewFailure.model_validate_json(failures[0].read_text())
        plan = ResearchPlan.model_validate_json(plan_path.read_text())
    except (OSError, ValidationError) as error:
        raise SummaryError(
            f"search-plan review failure record or plan is invalid ({type(error).__name__})"
        ) from None
    if not failure.binds(plan) or failure.permission_id != permission_id:
        raise SummaryError(
            "search-plan review failure record does not bind the run's plan and permission"
        )
    return failure


def summarize_job(job: Path) -> dict[str, Any]:
    def rows(name: str) -> list[dict[str, Any]]:
        path = job / name
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    observations = rows("model-observations.jsonl")
    status = json.loads((job / "status.json").read_text())
    summary: dict[str, Any] = {
        "job_id": job.name,
        "state": status.get("state"),
        "stage": status.get("stage"),
        "error_code": status.get("error_code"),
        "model_wire_reservations": len(rows("model-attempts.jsonl")),
        "research_reservations": len(rows("research-attempts.jsonl")),
        "tasks": [row.get("task") for row in rows("model-results.jsonl")],
        "observed_input_tokens": sum(o.get("input_tokens") or 0 for o in observations),
        "observed_output_tokens": sum(o.get("output_tokens") or 0 for o in observations),
        "unobserved_usage_calls": sum(1 for o in observations if o.get("input_tokens") is None),
        # Information only: DeepSeek's cache split of the input tokens above, where
        # reported. Spend is still priced on every input token at the full price.
        "observed_cache_hit_input_tokens": sum(
            o.get("cache_hit_input_tokens") or 0 for o in observations
        ),
        "observed_cache_miss_input_tokens": sum(
            o.get("cache_miss_input_tokens") or 0 for o in observations
        ),
        "calls_reporting_cache_split": sum(
            1 for o in observations if o.get("cache_hit_input_tokens") is not None
        ),
    }
    run_settings = job / "run-settings.json"
    if run_settings.exists():  # ADR-059/062: written only when a per-run setting applied
        recorded = json.loads(run_settings.read_text())
        if "phase6_max_sources_per_mcu" in recorded:
            summary["phase6_max_sources_per_mcu"] = recorded["phase6_max_sources_per_mcu"]
        for key in ("search_max_documents", "search_page_floor"):  # ADR-068
            if key in recorded:
                summary[key] = recorded[key]
        if "copy_with_text" in recorded:  # ADR-154
            summary["copy_with_text"] = recorded["copy_with_text"]
        if "openalex_first" in recorded:  # ADR-155
            summary["openalex_first"] = recorded["openalex_first"]
        if "crossref_abstracts" in recorded:  # ADR-156
            summary["crossref_abstracts"] = recorded["crossref_abstracts"]
        if "guaranteed_searches" in recorded:  # ADR-159
            summary["guaranteed_searches"] = recorded["guaranteed_searches"]
        if "search_review_failure_permission" in recorded:
            summary["search_review_failure_permission"] = recorded[
                "search_review_failure_permission"
            ]
        for key in PEAK_FIELDS:  # ADR-064
            if key in recorded:
                summary[key] = recorded[key]
        if recorded.get("stop_after_freeze") is True:  # ADR-105
            summary["stop_after_freeze"] = True
        for key in (
            "max_targets",
            "stop_after_decomposition",
            "probe_full_run_calls",
            "decomposition_scope",
            "disagreement_scope",
            "verdict_rules",
            "answer_recovery",
        ):
            if key in recorded:  # ADR-113, ADR-114, ADR-121, ADR-125, ADR-139
                summary[key] = recorded[key]
    finish = job / "finish-check-v1.json"
    if finish.is_file() and not finish.is_symlink():  # ADR-113: passed or refused
        try:
            checked: Any = json.loads(finish.read_text())
        except (OSError, ValueError):
            checked = None
        if isinstance(checked, dict):
            summary["finish_check"] = {
                key: cast(dict[str, Any], checked).get(key)
                for key in (
                    "parts",
                    "targets",
                    "finish_floor",
                    "combination_phase6_calls",  # ADR-141
                    "remaining_calls",
                    "refusals",
                    "part_scope",  # ADR-114
                    "decomposition_disagreements",  # ADR-116
                )
                # ADR-114, ADR-116, ADR-141: only when recorded
                if key
                not in ("combination_phase6_calls", "part_scope", "decomposition_disagreements")
                or key in checked
            }
        else:
            summary["finish_check"] = "unreadable"
    frozen = job / "frozen.json"
    artifacts: Any = status.get("artifacts")
    artifact: Any = (
        cast(dict[str, Any], artifacts).get("frozen") if isinstance(artifacts, dict) else None
    )
    if (
        summary.get("stop_after_freeze")
        and summary["state"] == "succeeded"
        and frozen.is_file()
        and not frozen.is_symlink()
        and isinstance(artifact, dict)
    ):
        frozen_bytes = frozen.read_bytes()
        # The record the job store accepted at completion, not a later copy.
        if cast(dict[str, Any], artifact).get("sha256") != hashlib.sha256(frozen_bytes).hexdigest():
            frozen_bytes = None
    else:
        frozen_bytes = None
    if frozen_bytes is not None:
        record = json.loads(frozen_bytes)
        summary["adjudication_id"] = record.get("adjudication_id")
        summary["frozen_store_sha256"] = record.get("frozen_store_sha256")
        # Mac review, 27 Dec: printed, so the report step can expect the request too.
        summary["request_sha256"] = record.get("request_sha256")
        summary["report_step"] = {"owed": True, "model_calls": 0}
    # ADR-062: a run that continued past a failed search-plan review says so plainly.
    failures = sorted(job.glob("runs/*/phase3/search_plan_review_failure.json"))
    if failures:
        failure = checked_review_failure(
            failures, permission_id=summary.get("search_review_failure_permission")
        )
        summary["search_plan_review_failed"] = True
        summary["search_plan_review_failure"] = {
            "failure_class": failure.failure_class.value,
            "plan_hash": failure.plan_hash,
            "final_review_id": failure.final_review_id,
            "permission_id": failure.permission_id,
            "open_material_issue_ids": [i.issue_id for i in failure.open_material_issues],
            "unlisted_material_count": failure.unlisted_material_count,
        }
    return summary


def paid_run(args: argparse.Namespace, checks: list[Check], facts: dict[str, Any]) -> int:
    from novelty_harness.web.config import read_private_settings
    from novelty_harness.web.jobs import AlphaSubmission, JobStore
    from novelty_harness.web.launch import create_launcher
    from novelty_harness.web.macos_guard import build_native_guard
    from novelty_harness.web.openalex_key import KEY_FILE, BadKeyFile, read_openalex_key

    try:  # ADR-157: a file that is not as it should be stops here, before the job
        openalex_key = read_openalex_key(args.config.parent / KEY_FILE)
    except BadKeyFile as error:
        print(f"REFUSED: {error}")
        return 2
    started = datetime.now(UTC)
    evidence = next_evidence_dir(args.evidence_root, started.strftime("%Y%m%d"))
    evidence.mkdir(parents=True, mode=0o700)
    dump(evidence / "preflight.json", {"checks": [asdict(c) for c in checks], "facts": facts})
    approval_bytes = args.approval_record.read_bytes()
    (evidence / "live-submission-approval.json").write_bytes(approval_bytes)
    derived = args.config.parent / f"alpha-live-smoke-{evidence.parent.name}-{evidence.name}.env"
    values = overrides(
        args.cap,
        args.deadline_seconds,
        phase6_max_sources_per_mcu=args.phase6_max_sources_per_mcu,
        search_review_failure_permission=args.search_review_failure_permission,
        peak_hours_permission=args.peak_hours_permission,
        peak_prices=(args.price_input_per_mtok, args.price_output_per_mtok),
        search_max_documents=args.search_max_documents,
        search_page_floor=args.search_page_floor,
        stop_after_freeze=args.stop_after_freeze,
        max_targets=args.max_targets,
        assumed_input_tokens_per_call=args.assumed_input_tokens_per_call,
        stop_after_decomposition=args.stop_after_decomposition,
        decomposition_scope=args.decomposition_scope,
        probe_full_run_cap=args.probe_full_run_cap,
        disagreement_scope=getattr(args, "disagreement_scope", DEFAULT_DISAGREEMENT_SCOPE),
        verdict_rules=tuple(getattr(args, "verdict_rule", None) or ()),
        model=getattr(args, "model", MODEL),
        source_guard=getattr(args, "source_guard", None),
        excluded_sources=getattr(args, "excluded_source_ids", ()),
        answer_recovery=tuple(getattr(args, "answer_recovery", None) or ()),
        copy_with_text=getattr(args, "copy_with_text", False),
        openalex_first=getattr(args, "openalex_first", False),
        crossref_abstracts=getattr(args, "crossref_abstracts", False),
        guaranteed_searches=getattr(args, "guaranteed_searches", None),
    )
    write_smoke_overlay(args.config, derived, values)
    settings = read_private_settings(derived)
    effective: dict[str, Any] = {
        "execution_profile": settings.execution_profile,
        "model": settings.model,
        "max_model_calls": settings.max_model_calls,
        "max_output_tokens": settings.max_output_tokens,
        "max_report_calls": settings.max_report_calls,
        "deadline_seconds": settings.deadline_seconds,
        "live_smoke_run": settings.live_smoke_run,
        "data_dir": str(settings.data_dir),
    }
    if args.phase6_max_sources_per_mcu is not None:
        effective["phase6_max_sources_per_mcu"] = settings.phase6_max_sources_per_mcu
    if args.search_max_documents is not None:
        effective["search_max_documents"] = settings.search_max_documents
        effective["search_page_floor"] = settings.search_page_floor
    if args.search_review_failure_permission is not None:
        effective["search_review_failure_permission"] = settings.search_review_failure_permission
    if args.peak_hours_permission is not None:
        effective |= {key: getattr(settings, key) for key in PEAK_FIELDS}
    if args.stop_after_freeze:
        effective["stop_after_freeze"] = settings.stop_after_freeze
    effective |= {  # ADR-113
        "max_targets": settings.max_targets,
        "assumed_input_tokens_per_call": settings.assumed_input_tokens_per_call,
        "stop_after_decomposition": settings.stop_after_decomposition,
        "decomposition_scope": settings.decomposition_scope,  # ADR-114
        "probe_full_run_calls": settings.probe_full_run_calls,
        "disagreement_scope": settings.disagreement_scope,  # ADR-121
    }
    if settings.copy_with_text:  # ADR-154; absent by default
        effective["copy_with_text"] = True
    if settings.openalex_first:  # ADR-155; absent by default
        effective["openalex_first"] = True
    if settings.crossref_abstracts:  # ADR-156; absent by default
        effective["crossref_abstracts"] = True
    if settings.guaranteed_searches is not None:  # ADR-159; absent by default
        effective["guaranteed_searches"] = settings.guaranteed_searches
    if settings.verdict_rule_names:  # ADR-125 onward; absent by default
        effective["verdict_rules"] = list(settings.verdict_rule_names)
    if settings.answer_recovery_names:  # ADR-139; absent by default
        effective["answer_recovery"] = list(settings.answer_recovery_names)
    print("effective settings: " + json.dumps(effective))
    wanted = (
        PROFILE,
        getattr(args, "model", MODEL),  # ADR-136 (review F1): the run's own model
        args.cap,
        MAX_OUTPUT_TOKENS,
        MAX_REPORT_CALLS,
        args.deadline_seconds,
    )
    if openalex_key and settings.data_dir.parent != args.config.parent:
        dump(evidence / "refused.json", {"reason": "the job would read another OpenAlex key file"})
        print("REFUSED: the job would read another OpenAlex key file than the one checked")
        return 2
    if (
        settings.execution_profile,
        settings.model,
        settings.max_model_calls,
        settings.max_output_tokens,
        settings.max_report_calls,
        settings.deadline_seconds,
    ) != wanted or (
        not settings.live_smoke_run
        or settings.phase6_max_sources_per_mcu != args.phase6_max_sources_per_mcu
        or settings.search_max_documents != args.search_max_documents
        or settings.search_page_floor != args.search_page_floor
        or settings.search_review_failure_permission != args.search_review_failure_permission
        or settings.peak_hours_permission != args.peak_hours_permission
        or settings.stop_after_freeze is not args.stop_after_freeze
        or settings.max_targets != args.max_targets
        or settings.assumed_input_tokens_per_call != args.assumed_input_tokens_per_call
        or settings.stop_after_decomposition is not args.stop_after_decomposition
        or settings.decomposition_scope != args.decomposition_scope
        or settings.probe_full_run_calls != args.probe_full_run_cap
        or settings.source_guard != (getattr(args, "source_guard", None) or "off")
        or settings.excluded_sources != ",".join(getattr(args, "excluded_source_ids", ()))
        or settings.copy_with_text is not getattr(args, "copy_with_text", False)
        or settings.openalex_first is not getattr(args, "openalex_first", False)
        or settings.crossref_abstracts is not getattr(args, "crossref_abstracts", False)
        or settings.guaranteed_searches != getattr(args, "guaranteed_searches", None)
        or settings.disagreement_scope
        != getattr(args, "disagreement_scope", DEFAULT_DISAGREEMENT_SCOPE)
        or settings.verdict_rule_names
        != tuple(sorted(set(getattr(args, "verdict_rule", None) or ())))
    ):
        dump(evidence / "refused.json", {"reason": "effective settings mismatch", **effective})
        print("REFUSED: effective settings do not match the approved run")
        return 2
    # The guard's build receipt pins the compiler; a toolchain update needs a fresh
    # build of the same reviewed source in its own directory (older builds are kept).
    guard_dir = args.native_guard_dir or settings.data_dir / "native-guard"
    library = build_native_guard(guard_dir)
    store = JobStore(
        settings.data_dir / "jobs",
        launcher=create_launcher(config=derived, library=library, cwd=ROOT),
    )
    try:
        idea, idea_sha256, idea_as_of = load_idea(args.idea_file, args.as_of)
    except (OSError, ValueError) as error:
        print(f"REFUSED: the idea file could not be read again ({type(error).__name__})")
        return 2
    if idea_sha256 != facts.get("idea_sha256", REFERENCE_IDEA_SHA256):
        print("REFUSED: the idea file changed after the checks")
        return 2
    submission = AlphaSubmission.model_validate(
        {"idea": idea, "as_of": idea_as_of, "consent": True}
    )
    reservation = {
        "state": "SUBMITTING",
        "approval_sha256": hashlib.sha256(approval_bytes).hexdigest(),
        "source": facts.get("head"),
        "prior_actual_model_attempts": facts.get("ledger_calls"),
        "max_new_attempts": args.cap,
        "overall_attempt_cap": args.overall_cap,
        # ADR-104: which idea and date this submission was (hash only, never the text).
        **(
            {"input_sha256": idea_sha256, "as_of": idea_as_of} if args.idea_file is not None else {}
        ),
        "deadline_seconds": args.deadline_seconds,
        "derived_config": str(derived),
        "effective_settings": effective,
        "submitted_at": datetime.now(UTC).isoformat(),
    }
    dump(evidence / "submission-reservation.json", reservation)
    job = store.submit(submission)  # exactly one submission; never retried
    job_id = str(job["job_id"])
    reservation.update(state="SUBMITTED", job_id=job_id)
    dump(evidence / "submission-reservation.json", reservation)
    print(f"submitted job {job_id}; evidence {evidence}")
    job_dir = settings.data_dir / "jobs" / job_id
    limit = time.monotonic() + args.deadline_seconds + SUPERVISOR_GRACE_SECONDS
    state = "queued"
    worst = worst_call_cost(
        args.assumed_input_tokens_per_call, args.price_input_per_mtok, args.price_output_per_mtok
    )
    spend_stop: dict[str, Any] | None = None
    last_print = 0.0
    while time.monotonic() < limit:
        state = str(store.get(job_id)["state"])
        spend = running_spend(
            job_dir,
            price_in=args.price_input_per_mtok,
            price_out=args.price_output_per_mtok,
            worst_call=worst,
        )
        if spend_stop is None and spend["projected_with_next_call"] > args.max_spend:
            spend_stop = {**spend, "ceiling": args.max_spend, "at": datetime.now(UTC).isoformat()}
            dump(evidence / "spend-stop.json", spend_stop)
            print("SPEND STOP: next call could pass the ceiling; stopping the job", flush=True)
            stop_job(job_dir)
        if time.monotonic() - last_print >= POLL_SECONDS:
            last_print = time.monotonic()
            print(
                f"{datetime.now(UTC).isoformat()} state={state} "
                f"model_calls={spend['reserved_calls']} cost_bound={spend['committed_cost_bound']}",
                flush=True,
            )
        if (
            state in {"succeeded", "failed", "interrupted"}
            and (job_dir / "supervision.json").exists()
        ):
            break
        time.sleep(WATCH_SECONDS)
    shutil.copytree(job_dir, evidence / "job", symlinks=True)
    summary = summarize_job(job_dir)
    total, _jobs = ledger_total(settings.data_dir / "jobs")
    summary.update(
        kit_elapsed_seconds=(datetime.now(UTC) - started).total_seconds(),
        ledger_calls_after=total,
        remaining_overall_after=args.overall_cap - total,
        kit_observation_timed_out=state not in {"succeeded", "failed", "interrupted"},
        spend=running_spend(
            job_dir,
            price_in=args.price_input_per_mtok,
            price_out=args.price_output_per_mtok,
            worst_call=worst,
        ),
        spend_stop=spend_stop,
        novelty_verdict_claimed=False,
        formal_acceptance=False,
    )
    dump(evidence / "summary.json", summary)
    print(json.dumps(summary, indent=2))
    return 0 if summary["state"] == "succeeded" else 1


def parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=ROOT / ".novelty-harness/alpha-private/alpha.env"
    )
    parser.add_argument(
        "--evidence-root", type=Path, default=ROOT / ".novelty-harness/alpha-evidence"
    )
    # ADR-106: the default stays 60; a run above it names --cap and its record covers it.
    parser.add_argument("--cap", type=int, default=DEFAULT_CALL_CAP)
    parser.add_argument("--deadline-seconds", type=int, default=DEFAULT_DEADLINE_SECONDS)
    parser.add_argument("--approval-record", type=Path)
    parser.add_argument("--assumed-input-tokens-per-call", type=int, default=160_000)
    parser.add_argument("--price-input-per-mtok", type=float)
    parser.add_argument("--price-output-per-mtok", type=float)
    parser.add_argument("--max-spend", type=float)
    # ADR-136: the record's model must equal it; a model other than the default takes
    # its prices from MODEL_PRICES only.
    parser.add_argument("--model", default=MODEL)
    # ADR-137: yardstick runs. The record names both exactly; needs --idea-file and --as-of.
    parser.add_argument("--source-guard", choices=(SOURCE_GUARD,), default=None)
    parser.add_argument("--exclude-sources", type=Path, default=None)
    # ADR-154 (Proposed): take a work's text from the copy that has an abstract; the
    # record must say copy_with_text.
    parser.add_argument("--copy-with-text", action="store_true")
    # ADR-155 (Proposed): the first round asks Crossref only where OpenAlex returned
    # nothing; the record must say openalex_first.
    parser.add_argument("--openalex-first", action="store_true")
    # ADR-156 (Proposed): a Crossref record keeps its abstract; the record must say
    # crossref_abstracts.
    parser.add_argument("--crossref-abstracts", action="store_true")
    # ADR-159 (Proposed): this many searches for every part, and one for every combination,
    # before any other; the record must name the number under guaranteed_searches.
    parser.add_argument("--guaranteed-searches", type=int)
    parser.add_argument("--native-guard-dir", type=Path)
    # The owner-approved overall ledger ceiling; the approval record must name it.
    parser.add_argument("--overall-cap", type=int, default=OVERALL_CALL_CAP)
    # ADR-059: optional per-run Phase 6 sources per unit (1..3, tighten only); the
    # approval record must name the same value under phase6_max_sources_per_mcu.
    parser.add_argument("--phase6-max-sources-per-mcu", type=int)
    # ADR-068: optional per-run search documents (13..36) and page floor (2..3), both or
    # neither; the approval record must name the same values under search_max_documents
    # and search_page_floor. Absent: 12 documents and unit-round-robin-v1 paging.
    parser.add_argument("--search-max-documents", type=int)
    parser.add_argument("--search-page-floor", type=int)
    # ADR-105: end the paid part at the Phase 7 freeze; the record must name it. The report
    # is then written at no cost: scripts/job_continuation.py --report-only
    # --report-from-live-smoke <evidence folder>.
    parser.add_argument("--stop-after-freeze", action="store_true")
    # ADR-113: the most targets (parts and combinations) this run allows, checked right
    # after decomposition with the finish floor; a value other than 8 must be named in
    # the approval record as maximum_targets. --stop-after-decomposition ends the run
    # there (a probe of Phases 1 to 2); the record must say stop_after_decomposition.
    parser.add_argument("--max-targets", type=int, default=DEFAULT_MAX_TARGETS)
    parser.add_argument("--stop-after-decomposition", action="store_true")
    # With the probe: the cap of the full run it stands in for (the record names it as
    # probe_full_run_cap); the finish floor is counted against it, not the probe's cap.
    parser.add_argument("--probe-full-run-cap", type=int, default=None)
    # ADR-114: parts are only what the idea is and does (default); "original" keeps the
    # earlier decomposition and plan requests and must be named in the approval record.
    parser.add_argument(
        "--decomposition-scope", choices=DECOMPOSITION_SCOPES, default=DEFAULT_DECOMPOSITION_SCOPE
    )
    # ADR-121 (Proposed): scoped-v1 lets a disagreement block only the targets it
    # concerns during the run (g0); needs part-scope-v3 and --max-targets, and the
    # approval record must name it.
    parser.add_argument(
        "--disagreement-scope", choices=DISAGREEMENT_SCOPES, default=DEFAULT_DISAGREEMENT_SCOPE
    )
    # ADR-125 onward (Proposed): a research verdict rule (repeatable); needs scoped-v1, and
    # the approval record must name every one under verdict_rules.
    parser.add_argument("--verdict-rule", action="append", choices=VERDICT_RULES, default=None)
    # ADR-139 (Proposed): an answer recovery rule (repeatable); the approval record must
    # name every one under answer_recovery.
    parser.add_argument(
        "--answer-recovery", action="append", choices=ANSWER_RECOVERY_RULES, default=None
    )
    # ADR-062: optional owner permission identity to record a failed search-plan review
    # and continue; the approval record must name the same value under
    # search_review_failure_permission. Absent: a BLOCKED review stops the run.
    parser.add_argument("--search-review-failure-permission")
    # ADR-104: optional idea file (UTF-8, at most 32,000 bytes) with its as-of date; the
    # approval record must name its sha256 under input_sha256 and the date under as_of.
    # Absent: the built-in reference idea, as before.
    parser.add_argument("--idea-file", type=Path)
    parser.add_argument("--as-of")
    # ADR-064: optional owner permission identity for ONE run to start in DeepSeek peak
    # hours; the approval record must name it under peak_hours_permission together with
    # peak_price_input_per_mtok/peak_price_output_per_mtok, and the price flags must equal
    # those peak prices. Absent: a run touching peak hours is refused as before.
    parser.add_argument("--peak-hours-permission")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--i-approve-paid-run", action="store_true")
    return parser.parse_args(argv)


def refusal(args: argparse.Namespace, checks: list[Check]) -> str | None:
    """Return why a paid run must not start, or None when every gate passes."""
    failed = [c.name for c in checks if not c.ok]
    if failed:
        return "pre-flight failed: " + ", ".join(failed)
    if not args.i_approve_paid_run:
        return "paid run requires --i-approve-paid-run"
    if args.approval_record is None or not any(c.name == "approval_record" for c in checks):
        return "paid run requires --approval-record"
    return None


def job_models(job_dir: Path) -> set[str]:
    """ADR-136: the models a saved job's calls were answered by.

    Read from the live usage journal and the end-of-run observations (same record
    shape); a row without a model counts as the unknown model "".
    """
    models: set[str] = set()
    for name in ("model-usage-live.jsonl", "model-observations.jsonl"):
        path = job_dir / name
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            if line.strip():
                row: Any = json.loads(line)
                value = (
                    cast(dict[str, Any], row).get("actual_model") if isinstance(row, dict) else None
                )
                models.add(value if isinstance(value, str) else "")
    return models


def other_model_refusal(job_dir: Path) -> str | None:
    """Pro-only tools (continuation, final-stage probe) refuse a job another model ran,
    and a job whose model cannot be shown (no journal, or a row without a model)."""
    try:
        models = job_models(job_dir)
    except (OSError, ValueError):
        return "the job's usage journal is unreadable, so its model is unknown"
    if not models or "" in models:
        return "the job's model is unknown (no usage journal or a row without a model)"
    other = models - {MODEL}
    if other:
        return f"the job ran on {', '.join(sorted(other))}; this tool runs {MODEL} only"
    return None


def resolve_model_prices(args: argparse.Namespace) -> str | None:
    """ADR-136: refuse an unknown model; price any non-default model from the table only."""
    model = getattr(args, "model", MODEL)
    if model not in MODEL_PRICES:
        return f"--model {model!r} is not in the kit's price table ({', '.join(MODEL_PRICES)})"
    window = "peak" if args.peak_hours_permission is not None else "off_peak"
    if model == MODEL:
        # The default model takes the price arguments as before, but never below the
        # table's price for the window (Mac m1: a low price would under-count spend).
        floor_in, floor_out = MODEL_PRICES[model][window]
        given = (args.price_input_per_mtok, args.price_output_per_mtok)
        if any(p is not None and p < f for p, f in zip(given, (floor_in, floor_out))):
            return (
                f"--price-input/output-per-mtok are below {model}'s {window} price "
                f"({floor_in}/{floor_out} USD per million tokens)"
            )
        return None
    if args.price_input_per_mtok is not None or args.price_output_per_mtok is not None:
        return f"--model {model} takes its prices from the kit's table; give no price arguments"
    args.price_input_per_mtok, args.price_output_per_mtok = MODEL_PRICES[model][window]
    return None


def resolve_source_guard(args: argparse.Namespace) -> str | None:
    """ADR-137: read the exclusion list; the guard needs a dated idea file."""
    guard = getattr(args, "source_guard", None)
    path = getattr(args, "exclude_sources", None)
    args.excluded_source_ids = ()
    if guard is None:
        return None if path is None else "--exclude-sources needs --source-guard"
    if getattr(args, "idea_file", None) is None or getattr(args, "as_of", None) is None:
        return "--source-guard needs --idea-file and --as-of (the cut-off)"
    if path is not None:
        from novelty_harness.research.source_guard import parse_exclusions

        try:
            args.excluded_source_ids = tuple(sorted(parse_exclusions(path.read_text())))
        except OSError as error:
            return f"--exclude-sources unreadable: {type(error).__name__}"
    return None


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    model_refusal = resolve_model_prices(args) or resolve_source_guard(args)
    if model_refusal is not None:
        print("REFUSED: " + model_refusal)
        return 2
    args.config = args.config.absolute()
    checks, facts = preflight(args)
    for check in checks:
        print(f"[{'PASS' if check.ok else 'FAIL'}] {check.name}: {check.detail}")
    print("facts: " + json.dumps(facts, default=str))
    if args.dry_run:
        print("DRY RUN: pre-flight only; no credentials read, no job submitted, no network.")
        return 0 if all(c.ok for c in checks) else 1
    reason = refusal(args, checks)
    if reason is not None:
        print("REFUSED: " + reason)
        return 2
    return paid_run(args, checks, facts)


if __name__ == "__main__":
    raise SystemExit(main())
