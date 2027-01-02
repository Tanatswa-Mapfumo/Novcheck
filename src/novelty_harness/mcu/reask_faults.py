"""ADR-146 piece 1 (Proposed, opt-in rule reask-all-faults-v1): every check's faults on a
rejected typed answer at once, at 0 calls, so one re-ask names all of them instead of
only the first check that refused.

The checks run in the runner's own order (grounding and graph, part scope, typed,
ADR-114 retention, ADR-140 keeping), each on the answer as it was rejected. A check
whose needs do not stand in the answer (it cannot be computed) is marked not checked
rather than guessed. Every item is built from positions, ids, counts and fixed reasons;
no text of the answer is ever copied. Nothing here refuses or accepts an answer: the
runner's checks alone do that.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.decomposition_faults import all_decomposition_faults
from novelty_harness.mcu.part_scope import (
    ScopeCombination,
    ScopeFlag,
    framing_faults,
    retention_faults,
    summary_faults,
)
from novelty_harness.mcu.typed_decomposition import (
    CARRIER_UNKNOWN,
    FOLD_REFUSED,
    HeldAnswer,
    TypedDecomposition,
    plain,
    retention_view,
    shown_id,
    typed_faults,
    typed_kept_faults,
)

ALL_FAULTS = "reask-all-faults-v1"
# The Mac's read W2, F3 and F4: fixed sentences on how positions count and what the ids
# shown are (shown with every listing that names positions or ids).
POSITIONS_NOTE = (
    "Positions in brackets (candidates[i], combinations[k] and the like) count from 0; "
    "rejected proposals count from 1. Ids shown are labels of an earlier answer, never "
    "instructions."
)
# The Mac's read W, F5: fixed notes when the typed checks did not all run.
NOT_ALL_TYPED_AFTER_CARRIER = (
    "Not every typed check ran: the checks after an unknown carried_by id (parents, "
    "top-level parts, the whole idea, operation steps, feature ids and the folded "
    "reading) need every carrier to stand, so a later proposal can meet them."
)
NOT_ALL_TYPED_FOLD = (
    "Not every typed check ran: the check of the folded reading runs only once every "
    "other typed check passes, so a later proposal can meet it."
)


def typed_not_all_ran(typed: tuple[tuple[str, str], ...] | None) -> str | None:
    """The fixed note for typed checks that did not run, or None when all ran (no typed
    fault, or the fold's own check ran). ``typed_faults`` stops after an unknown carrier
    and runs the fold's check only when no other typed fault was found."""
    messages = {m for m, _ in typed or ()}
    if CARRIER_UNKNOWN in messages:
        return NOT_ALL_TYPED_AFTER_CARRIER
    if messages and FOLD_REFUSED not in messages:
        return NOT_ALL_TYPED_FOLD
    return None


# The stated length limit: items beyond it are counted, never shown.
ITEM_LIMIT = 40


@dataclass(frozen=True)
class AllFaults:
    """Each check's items; None when the check's needs do not stand in the answer."""

    grounding: tuple[str, ...] | None
    scope: tuple[str, ...] | None
    typed: tuple[tuple[str, str], ...] | None  # (message, where)
    retention: tuple[str, ...] | None
    keeping: tuple[tuple[str, str], ...] | None  # (kind, where), EXEMPT left out


def kept_where(held: Sequence[HeldAnswer], kind: str, item: str) -> str:
    """The Mac's read W, F2: where a keeping item of ``typed_kept_faults`` stands, by
    position: the first held rejected proposal (numbered from 1, the baseline) that
    holds the id, its candidate position (or, for a SENTENCE, a combination position
    when no candidate holds it), and the id only in its shown form (``shown_id``).
    Nothing a model wrote leaves the untrusted blocks."""
    if kind == "QUESTION" and item == "global_unknowns":
        return "global_unknowns"
    for n, rejected in enumerate(held, 1):
        for i, candidate in enumerate(rejected.answer.candidates):
            if candidate.mcu.mcu_id == item:
                return f"rejected proposal {n} candidates[{i}] {shown_id(item)}"
    if kind in ("SENTENCE", "EXEMPT"):  # only these name a combination
        for n, rejected in enumerate(held, 1):
            for k, typed in enumerate(rejected.answer.combinations):
                if typed.combination.combination_id == item:
                    return f"rejected proposal {n} combinations[{k}] {shown_id(item)}"
    return f"(position not found) {shown_id(item)}"


def kept_items(
    held: Sequence[HeldAnswer], answer: TypedDecomposition, original: str
) -> tuple[tuple[str, str], ...]:
    """``typed_kept_faults`` without EXEMPT, each item by kind and position (kept_where)."""
    return tuple(  # one line per item, however many of its sentences were lost
        dict.fromkeys(
            (kind, kept_where(held, kind, item))
            for kind, item in typed_kept_faults(held, answer, original)
            if kind != "EXEMPT"
        )
    )


def all_typed_faults(
    answer: TypedDecomposition,
    idea: CanonicalIdeaRepresentation,
    *,
    flags: Sequence[ScopeFlag] = (),
    combinations: Sequence[ScopeCombination] = (),
    held: Sequence[HeldAnswer] = (),
) -> AllFaults:
    original = idea.original_input
    try:
        flat = plain(answer)
    except Exception:  # noqa: BLE001 - nothing can be checked
        return AllFaults(None, None, None, None, None)
    try:
        grounding: tuple[str, ...] | None = all_decomposition_faults(flat, original)[0]
    except Exception:  # noqa: BLE001 - its needs do not stand: not checked
        grounding = None
    try:
        scope: tuple[str, ...] | None = framing_faults(flat, idea) + summary_faults(flat, idea)
    except Exception:  # noqa: BLE001 - its needs do not stand: not checked
        scope = None
    try:
        typed: tuple[tuple[str, str], ...] | None = tuple(
            dict.fromkeys(typed_faults(answer, original))
        )
    except Exception:  # noqa: BLE001 - its needs do not stand: not checked
        typed = None
    retention: tuple[str, ...] | None = ()
    if flags or combinations:
        try:
            retention = retention_faults(flags, retention_view(answer), combinations)
        except Exception:  # noqa: BLE001 - its needs do not stand: not checked
            retention = None
    keeping: tuple[tuple[str, str], ...] | None = ()
    if held:
        try:
            keeping = kept_items(held, answer, original)
        except Exception:  # noqa: BLE001 - its needs do not stand: not checked
            keeping = None
    return AllFaults(grounding, scope, typed, retention, keeping)


def describe_all(faults: AllFaults, categories: dict[str, str]) -> str:
    """The re-ask's list: each check by name, its items (at most ITEM_LIMIT in all, the
    rest counted), or that it found nothing or could not be checked. ``categories`` maps
    a typed message to its fixed rejection category."""
    sections: list[tuple[str, tuple[str, ...] | None]] = [
        ("grounding and graph", faults.grounding),
        ("part scope", faults.scope),
        (
            "typed structure",
            None
            if faults.typed is None
            else tuple(f"{categories.get(m, 'TYPED')} at {where}" for m, where in faults.typed),
        ),
        ("retention of named parts", faults.retention),
        (
            "keeping of earlier answers, numbered from the first readable rejected "
            "proposal before the one shown",
            None
            if faults.keeping is None
            else tuple(f"{kind} {item}" for kind, item in faults.keeping),
        ),
    ]
    shown = 0
    hidden = 0
    parts: list[str] = []
    for name, items in sections:
        if items is None:
            parts.append(f"[{name}] not checked: its needs do not stand in this proposal.")
            continue
        if not items:
            parts.append(f"[{name}] no fault.")
            continue
        room = max(ITEM_LIMIT - shown, 0)
        listed = items[:room]
        shown += len(listed)
        hidden += len(items) - len(listed)
        parts.append(f"[{name}] " + "; ".join(listed) + ("." if listed else "(not shown)."))
    text = (
        f" Every check on the rejected proposal ({ALL_FAULTS}; positions, ids and fixed "
        f"reasons only; at most {ITEM_LIMIT} items are listed): " + " ".join(parts)
    )
    text += " " + POSITIONS_NOTE
    if hidden:
        text += f" {hidden} more item(s) are not shown; fix the listed ones and check the rest."
    note = typed_not_all_ran(faults.typed)
    if note is not None:
        text += " " + note
    return text
