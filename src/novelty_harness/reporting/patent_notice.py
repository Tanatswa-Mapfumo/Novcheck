"""ADR-152: what the separate patent step of a run did, told to the reader.

The coverage entries of such a run stay "no search provider" for patents, because a few
searches are not coverage. Without this note the report would say that no patent search
was made at all. Report text only: built from the job's own ``run-settings.json`` and
``phase4/patents.json`` after the report is accepted; no gate, finding or request reads it.
None for every run made without the step, and then no report byte changes.
"""

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

RUN_SETTINGS_RECORD = "run-settings.json"
PATENT_RECORD = "phase4/patents.json"
RULE = "patent-step-v1"
DEFAULT_PAPERS = 3  # Phase 6's own limit when a run sets none
MAX_PATENT_PLACES = 8  # parts and combinations that can compare a patent

Status = Literal["RAN", "SKIPPED", "FAILED", "UNREADABLE"]


@dataclass(frozen=True)
class PatentNotice:
    status: Status
    tried: int = 0  # a search whose access token was refused was tried, not sent
    answered: int = 0
    parts: tuple[str, ...] = ()
    # Parts without an answered search, by target id: the provider failed, or none was finished.
    failed: tuple[str, ...] = ()
    unfinished: tuple[str, ...] = ()
    with_patent: int = 0
    ended: Literal["", "REQUEST_LIMIT", "EARLY"] = ""

    @property
    def searched(self) -> int:
        return len(self.parts) - len(self.failed) - len(self.unfinished)


def load_patent_notice(job_dir: Path, asm_dir: Path) -> PatentNotice | None:
    """The notice for one job folder, or None for a run made without the patent step.
    Never raises: a record that cannot be read or does not agree is shown as unreadable."""
    record = asm_dir / PATENT_RECORD
    try:
        settings = _object(_read(job_dir / RUN_SETTINGS_RECORD))
        rule, limit = settings.get("patent_search"), settings.get("patent_search_requests")
    except Exception:  # no settings: only the step's own record can tell
        rule = limit = None
    if rule is None and not (record.exists() or record.is_symlink()):
        return None
    try:
        found = _object(_read(record))
        if (rule, limit) != (RULE, found["max_requests"]) or found["contract_kind"] != RULE:
            raise ValueError("the settings and the record do not name the same step")
        return _notice(found)
    except Exception:  # report text only: shown to the reader, never a failed job
        return PatentNotice(status="UNREADABLE")


def _notice(record: dict[str, object]) -> PatentNotice:
    status = record["status"]
    if status == "SKIPPED":
        return PatentNotice(status="SKIPPED")
    if status == "FAILED":
        return PatentNotice(status="FAILED")
    if status != "RAN":
        raise ValueError("unknown status")
    queries = [_object(q) for q in _list(record["queries"])]
    asked = {(_text(q["part"]), _text(q["outcome"])) for q in queries}
    outcomes = Counter(_text(q["outcome"]) for q in queries)
    if not set(outcomes) <= {"ANSWERED", "FAILED", "STOPPED"}:
        raise ValueError("unknown outcome")
    parts = [_object(p) for p in _list(record["parts"])]
    names = [_text(p["part"]) for p in parts]
    open_parts = [n for n in names if (n, "ANSWERED") not in asked]
    if (
        not names
        or len(set(names)) != len(names)
        or not {part for part, _ in asked} <= set(names)
        or open_parts != [n for n, p in zip(names, parts, strict=True) if p["searched"] is not True]
    ):
        raise ValueError("the parts and the queries do not agree")
    reason = record["reason"]
    ended = "" if reason is None else "REQUEST_LIMIT" if reason == "REQUEST_LIMIT" else "EARLY"
    failed = tuple(n for n in open_parts if (n, "FAILED") in asked)
    return PatentNotice(
        status="RAN",
        tried=len(queries),
        answered=outcomes["ANSWERED"],
        parts=tuple(names),
        failed=failed,
        unfinished=tuple(n for n in open_parts if n not in failed),
        with_patent=sum(p["compared_patent"] is not None for p in parts),
        ended=ended,
    )


def _read(path: Path) -> object:
    """JSON from a regular file of the job folder; a link is refused."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("not a regular file")
    return json.loads(path.read_text(encoding="utf-8"))


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError("not an object")
    return cast(dict[str, object], value)


def _list(value: object) -> list[object]:
    if not isinstance(value, list):
        raise ValueError("not a list")
    return cast(list[object], value)


def _text(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("not a text")
    return value
