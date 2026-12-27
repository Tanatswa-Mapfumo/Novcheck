"""ADR-115: the reader's list of candidates the part-scope check treated as background.

ADR-114 sets aside a decomposition candidate that only restates the idea's framing (its
problem, a claim, a figure, a limit, the setting, the users or an unknown it states):
it is kept as context and not searched. Tanatswa accepted that risk on the condition
that the report lists each one (card of 27 Dec 2026 21:48:30 UTC), so a working step
misread as background shows up. Report text only: built from the job's own
``part-scope-v1.json`` and the run's grounded idea record, it changes no verdict, gate,
score or request. A run with neither ``part-scope-v1.json`` nor a ``part_scope`` entry
in ``finish-check-v1.json`` gets no notice, and then no report byte changes.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import cast

PART_SCOPE_RECORD = "part-scope-v1.json"
FINISH_CHECK_RECORD = "finish-check-v1.json"
SET_ASIDE = "set_aside_as_background"
OUTCOMES = frozenset(
    {"kept_with_mechanism", "kept", SET_ASIDE, "stated_as_combination", "left_out"}
)

_READINGS = {"decompose_a": "A", "decompose_b": "B"}

# CIR framing path (without indexes) -> what the reader is told it restates.
_KINDS = {
    "problem.statement": "the problem",
    "problem.target_users_or_context": "who it is for",
    "problem.significance_claims": "a claim about why it matters",
    "context.application_setting": "the setting",
    "claimed_advantages.statement": "a claimed advantage",
    "constraints": "a limit",
    "user_supplied_evidence": "a figure or evidence you gave",
    "unknowns": "an open question you stated",
}
_STEP = re.compile(r"([a-z_]+)(?:\[(\d+)\])?")


@dataclass(frozen=True)
class BackgroundItem:
    reading: str  # "A" or "B": which of the two independent readings named it
    position: int  # 1-based position in that reading's answer
    kinds: tuple[str, ...]
    texts: tuple[str, ...]  # the idea record's own text at each matched path


@dataclass(frozen=True)
class BackgroundNotice:
    items: tuple[BackgroundItem, ...]
    unreadable: bool = False


def _object(value: object) -> dict[str, object] | None:
    return cast(dict[str, object], value) if isinstance(value, dict) else None


def _list(value: object) -> list[object] | None:
    return cast(list[object], value) if isinstance(value, list) else None


def _resolve(idea: object, path: str) -> tuple[str, str | None]:
    """(reader kind, text) for one CIR framing path; text None when it does not resolve."""
    value: object = idea
    names: list[str] = []
    for step in path.split("."):
        match = _STEP.fullmatch(step)
        if match is None:
            return "part of the idea's framing", None
        names.append(match.group(1))
        mapping = _object(value)
        value = None if mapping is None else mapping.get(match.group(1))
        if match.group(2) is not None:
            index, items = int(match.group(2)), _list(value)
            value = items[index] if items is not None and index < len(items) else None
    kind = _KINDS.get(".".join(names), "part of the idea's framing")
    return kind, value if isinstance(value, str) and value.strip() else None


def _rows(record: object) -> list[tuple[str, dict[str, object]]]:
    top = _object(record)
    if top is None or top.get("contract_kind") != "part-scope-v1":
        raise ValueError("not a part-scope-v1 record")
    decompositions = _object(top.get("decompositions"))
    if decompositions is None:
        raise ValueError("no decompositions")
    rows: list[tuple[str, dict[str, object]]] = []
    for task, value in sorted(decompositions.items()):
        entries = _list(value)
        if task not in _READINGS or entries is None:
            raise ValueError("unknown decomposition")
        for entry in entries:
            row = _object(entry)
            if row is None:
                raise ValueError("row is not an object")
            rows.append((task, row))
    return rows


def build_background_notice(record: object, idea: object) -> BackgroundNotice:
    """Every candidate whose recorded outcome is ``set_aside_as_background``, in reading
    and position order. A record that cannot be read yields ``unreadable`` (shown to the
    reader), never a silent omission."""
    try:
        items: list[BackgroundItem] = []
        for task, row in _rows(record):
            if row.get("outcome") not in OUTCOMES:
                raise ValueError("unknown outcome")
            if row.get("outcome") != SET_ASIDE:
                continue
            position, matched = row.get("first_position"), _list(row.get("matched"))
            if (
                not isinstance(position, int)
                or isinstance(position, bool)
                or position < 0
                or matched is None
                or not matched
            ):
                raise ValueError("malformed row")
            paths = [p for p in matched if isinstance(p, str)]
            if len(paths) != len(matched):
                raise ValueError("malformed row")
            resolved = [_resolve(idea, p) for p in paths]
            items.append(
                BackgroundItem(
                    reading=_READINGS[task],
                    position=position + 1,
                    kinds=tuple(dict.fromkeys(k for k, _ in resolved)),
                    texts=tuple(dict.fromkeys(t for _, t in resolved if t is not None)),
                )
            )
    except (ValueError, TypeError):
        return BackgroundNotice(items=(), unreadable=True)
    items.sort(key=lambda i: (i.reading, i.position))
    return BackgroundNotice(items=tuple(items))


def _read(path: Path) -> object:
    """JSON from a regular file of the job folder; a link is refused (OSError)."""
    if path.is_symlink() or not path.is_file():
        raise OSError("not a regular file")
    return json.loads(path.read_text())


def _counted(finish: object) -> dict[str, int] | None:
    """Set-asides per decomposition as finish-check-v1.json counted them, or None."""
    top = _object(finish)
    tasks = None if top is None else _object(top.get("part_scope"))
    if tasks is None:
        return None
    found: dict[str, int] = {}
    for task, value in tasks.items():
        outcome = (_object(value) or {}).get(SET_ASIDE, 0)
        found[task] = outcome if isinstance(outcome, int) else -1
    return found


def load_background_notice(job_dir: Path, asm_dir: Path) -> BackgroundNotice | None:
    """The notice for one job folder, or None for a run made without the part-scope
    check (older runs, or ``decomposition_scope`` "original"). Never raises: anything
    that cannot be read, or a record that disagrees with the finish check's counts, is
    shown as unreadable."""
    try:
        return _load(job_dir, asm_dir)
    except Exception:  # report text only: shown to the reader, never a failed job
        return BackgroundNotice(items=(), unreadable=True)


def _load(job_dir: Path, asm_dir: Path) -> BackgroundNotice | None:
    record_path = job_dir / PART_SCOPE_RECORD
    finish_path = job_dir / FINISH_CHECK_RECORD
    present = record_path.exists() or record_path.is_symlink()
    counted: dict[str, int] | None = None
    if finish_path.exists() or finish_path.is_symlink():
        try:
            counted = _counted(_read(finish_path))
        except (OSError, ValueError):
            counted = None
    if not present and counted is None:
        return None
    if not present:
        if counted and any(n != 0 for n in counted.values()):
            return BackgroundNotice(items=(), unreadable=True)  # counted, but no record
        return BackgroundNotice(items=())  # the check ran and named nothing
    notice = build_background_notice(_read(record_path), _read(asm_dir / "canonical_idea.json"))
    if counted is not None and not notice.unreadable:
        listed = {
            task: sum(1 for i in notice.items if i.reading == reading)
            for task, reading in _READINGS.items()
        }
        if any(listed.get(task, -1) != n for task, n in counted.items() if n) or any(
            n and counted.get(task, 0) != n for task, n in listed.items()
        ):
            return BackgroundNotice(items=(), unreadable=True)
    return notice
