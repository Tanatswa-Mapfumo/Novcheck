"""ADR-115: the reader's list of candidates the part-scope check treated as background.

ADR-114 sets aside a decomposition candidate that only restates the idea's framing (its
problem, a claim, a figure, a limit, the setting, the users or an unknown it states):
it is kept as context and not searched. Tanatswa accepted that risk on the condition
that the report lists each one (card of 27 Dec 2026 21:48:30 UTC), so a working step
misread as background shows up. Report text only: built from the job's own
``part-scope-v1.json`` and the run's grounded idea record, it changes no verdict, gate,
score or request.

A run made without the part-scope check (no record, no ``part_scope`` entry in
``finish-check-v1.json`` and no ``decomposition_scope`` in ``run-settings.json``) gets
no notice, and then no report byte changes. Anything else that does not add up is shown
to the reader as unreadable, never as a shorter list or as "none".
"""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import cast

PART_SCOPE_RECORD = "part-scope-v1.json"
FINISH_CHECK_RECORD = "finish-check-v1.json"
RUN_SETTINGS_RECORD = "run-settings.json"
PART_SCOPE = "part-scope-v1"
SET_ASIDE = "set_aside_as_background"
OUTCOMES = frozenset(
    {"kept_with_mechanism", "kept", SET_ASIDE, "stated_as_combination", "left_out"}
)

_READINGS = {"decompose_a": "A", "decompose_b": "B"}

# Every CIR framing path ADR-114 can match, and what the reader is told it restates.
# Any other path is malformed (Mac review of ADR-115, m4).
_FRAMING = (
    (re.compile(r"problem\.statement"), "the problem"),
    (re.compile(r"problem\.target_users_or_context"), "who it is for"),
    (re.compile(r"problem\.significance_claims\[(\d+)\]"), "a claim about why it matters"),
    (re.compile(r"context\.application_setting"), "the setting"),
    (re.compile(r"claimed_advantages\[(\d+)\]\.statement"), "a claimed advantage"),
    (re.compile(r"constraints\[(\d+)\]"), "a limit"),
    (re.compile(r"user_supplied_evidence\[(\d+)\]"), "a figure or evidence you gave"),
    (re.compile(r"unknowns\[(\d+)\]"), "an open question you stated"),
)
_STEP = re.compile(r"([a-z_]+)(?:\[(\d+)\])?")


@dataclass(frozen=True)
class BackgroundItem:
    reading: str  # "A" or "B": which of the two independent readings named it
    answer: int  # which answer of that reading named it (1 = the first answer)
    position: int  # 1-based position in that answer
    kinds: tuple[str, ...]
    texts: tuple[str, ...]  # the idea record's own text at each matched path


@dataclass(frozen=True)
class BackgroundNotice:
    items: tuple[BackgroundItem, ...]
    unreadable: bool = False


class _Unreadable(ValueError):
    pass


def _object(value: object) -> dict[str, object] | None:
    return cast(dict[str, object], value) if isinstance(value, dict) else None


def _list(value: object) -> list[object] | None:
    return cast(list[object], value) if isinstance(value, list) else None


def _count(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise _Unreadable("not a count")
    return value


def _norm(text: str) -> str:
    return " ".join(text.split())


def _resolve(idea: dict[str, object], path: str) -> tuple[str, str | None]:
    """(reader kind, text) for one CIR framing path; text None when it does not resolve.
    A path that is not a framing path is malformed."""
    kind = next((k for pattern, k in _FRAMING if pattern.fullmatch(path)), None)
    if kind is None:
        raise _Unreadable("not a framing path")
    value: object = idea
    for step in path.split("."):
        match = _STEP.fullmatch(step)
        if match is None:
            raise _Unreadable("not a framing path")
        mapping = _object(value)
        value = None if mapping is None else mapping.get(match.group(1))
        if match.group(2) is not None:
            index, items = int(match.group(2)), _list(value)
            value = items[index] if items is not None and index < len(items) else None
    if not isinstance(value, str) or not value.strip():
        return kind, None
    if path.startswith("unknowns["):  # ADR-114 counts only unknowns quoted from the input
        original = idea.get("original_input")
        if not isinstance(original, str) or _norm(value) not in _norm(original):
            raise _Unreadable("unknown not in the input")
    return kind, value


def _binding(idea: dict[str, object]) -> dict[str, str]:
    idea_id, original = idea.get("idea_id"), idea.get("original_input")
    if not isinstance(idea_id, str) or not isinstance(original, str):
        raise _Unreadable("idea record without id or input")
    return {
        "idea_id": idea_id,
        "original_input_sha256": hashlib.sha256(original.encode()).hexdigest(),
    }


def _items(record: object, idea: object) -> tuple[list[BackgroundItem], dict[str, int]]:
    """The set-aside items and the set-aside count per decomposition."""
    top, cir = _object(record), _object(idea)
    if top is None or cir is None or top.get("contract_kind") != PART_SCOPE:
        raise _Unreadable("not a part-scope-v1 record")
    decompositions, ideas = _object(top.get("decompositions")), _object(top.get("ideas"))
    if decompositions is None or ideas is None or top.get("stopped") != []:
        raise _Unreadable("no decompositions, no binding, or a stopped task")
    bound = _binding(cir)
    if set(decompositions) != set(_READINGS):  # both readings, each bound (review m-a)
        raise _Unreadable("a reading is missing")
    items: list[BackgroundItem] = []
    counts: dict[str, int] = {}
    for task, value in sorted(decompositions.items()):
        entries = _list(value)
        if task not in _READINGS or entries is None or ideas.get(task) != bound:
            raise _Unreadable("unknown decomposition, or a record of another idea")
        counts[task] = 0
        for entry in entries:
            row = _object(entry) or {}
            outcome, matched = row.get("outcome"), _list(row.get("matched"))
            position, answer = _count(row.get("first_position")), _count(row.get("named_proposal"))
            if outcome not in OUTCOMES or matched is None or answer < 1:
                raise _Unreadable("malformed row")
            if outcome != SET_ASIDE:
                continue
            paths = [p for p in matched if isinstance(p, str)]
            if row.get("rule") != "framing" or not paths or len(paths) != len(matched):
                raise _Unreadable("malformed row")
            resolved = [_resolve(cir, p) for p in paths]
            counts[task] += 1
            items.append(
                BackgroundItem(
                    reading=_READINGS[task],
                    answer=answer,
                    position=position + 1,
                    kinds=tuple(dict.fromkeys(k for k, _ in resolved)),
                    texts=tuple(dict.fromkeys(t for _, t in resolved if t is not None)),
                )
            )
    items.sort(key=lambda i: (i.reading, i.answer, i.position))
    return items, counts


def build_background_notice(record: object, idea: object) -> BackgroundNotice:
    """Every candidate whose recorded outcome is ``set_aside_as_background``, in reading,
    answer and position order. A record that cannot be read, or one bound to another
    idea, yields ``unreadable`` (shown to the reader), never a silent omission."""
    try:
        items, _ = _items(record, idea)
    except (_Unreadable, TypeError):
        return BackgroundNotice(items=(), unreadable=True)
    return BackgroundNotice(items=tuple(items))


def _read(path: Path) -> object:
    """JSON from a regular file of the job folder; a link is refused."""
    if path.is_symlink() or not path.is_file():
        raise _Unreadable("not a regular file")
    return json.loads(path.read_text())


def _exists(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def load_background_notice(job_dir: Path, asm_dir: Path) -> BackgroundNotice | None:
    """The notice for one job folder, or None for a run made without the part-scope
    check. Never raises: anything that cannot be read or does not agree is shown as
    unreadable."""
    try:
        return _load(job_dir, asm_dir)
    except Exception:  # report text only: shown to the reader, never a failed job
        return BackgroundNotice(items=(), unreadable=True)


def _load(job_dir: Path, asm_dir: Path) -> BackgroundNotice | None:
    record_path = job_dir / PART_SCOPE_RECORD
    finish_path = job_dir / FINISH_CHECK_RECORD
    settings_path = job_dir / RUN_SETTINGS_RECORD
    finish = _object(_read(finish_path)) if _exists(finish_path) else {}
    settings = _object(_read(settings_path)) if _exists(settings_path) else {}
    if finish is None or settings is None:
        raise _Unreadable("finish check or run settings not an object")
    scope = settings.get("decomposition_scope")
    if not _exists(record_path) and "part_scope" not in finish and scope in (None, "original"):
        return None  # older runs, and decomposition_scope "original" (named or not)
    # From here the run claims the part-scope check: every piece must be there and agree.
    if scope != PART_SCOPE:
        raise _Unreadable("run settings do not name the part-scope check")
    counted = _object(finish.get("part_scope"))
    if counted is None:
        raise _Unreadable("finish check has no part-scope counts")
    items, counts = _items(_read(record_path), _read(asm_dir / "canonical_idea.json"))
    if set(counted) != set(_READINGS):
        raise _Unreadable("a reading is not counted")
    for task in set(counts) | set(counted):
        entry = _object(counted.get(task))
        if entry is None or task not in counts:
            raise _Unreadable("counted decompositions differ")
        if _count(entry.get(SET_ASIDE, 0)) != counts[task]:
            raise _Unreadable("set-aside counts differ")
    return BackgroundNotice(items=tuple(items))
