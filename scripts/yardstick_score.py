"""ADR-138 (Proposed): score yardstick runs. Zero model calls, no network, no key.

The yardstick itself (idea texts, gold labels, sources) is never in this repository. The
script reads it from a folder (default /mnt/project-files/yardstick) and refuses unless
every file named in its MANIFEST.txt still has the recorded sha256, so the set cannot move
after the scores were fixed.

Results, one JSON file per idea and system, in a results folder:

    {"idea": "D01", "system": "novcheck", "parts": {"P1": "exists", "P2": "new"},
     "calls": 8, "usd": 0.285, "minutes": 21.0}

A part is named by its gold id (P1, P2, ... as in gold/LABELS.json). A gold part missing
from "parts" was not kept as a target. A verdict is "exists", "new", "exists in part" or
"undecided"; the report's VerdictState names are accepted and mapped. Mapping a run's
targets to gold parts is done by a person before scoring, and is part of the results file.

Scores, for each system, development and held back apart:
- share of gold parts with the right verdict, against the TRUE answer and against the
  REACHABLE answer (parts whose gold class is "uncertain" are left out; a missing or
  undecided part counts as not right);
- the count of wrong "already exists": verdict "exists" where the gold answer is "new";
- the share of gold parts kept as targets;
- calls, dollars and minutes, summed.

    python scripts/yardstick_score.py --results RESULTS_DIR [--yardstick DIR] [--out FILE]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, cast

DEFAULT_YARDSTICK = Path("/mnt/project-files/yardstick")
CLASSES = ("exists", "new", "exists in part", "undecided")
VERDICT_STATES = {
    "NOT_NOVEL_AT_CLAIMED_LEVEL": "exists",
    "STRONG_EVIDENCE_OF_NOVELTY": "new",
    "POTENTIALLY_NOVEL": "new",
    "MIXED_CONTRIBUTION_SPECIFIC": "exists in part",
    "UNASSESSABLE": "undecided",
}
HALVES = ("development", "held back")

# The single-prompt baseline, fixed before any run (ADR-138). One call per idea, the same
# model and price table as the run it is compared with; {idea} is the write-up without its
# first comment line, {as_of} its cut-off. Its answer is mapped to gold parts by a person,
# exactly as a run's targets are.
BASELINE_PROMPT = """You are checking whether an idea is new.

Idea (written by its inventor):
{idea}

Treat only work published on or before {as_of} as earlier work.

1. Split the idea into its separate parts: each component, step or feature that could
   exist on its own, and the idea as a whole.
2. For each part, say whether it already existed on or before {as_of}: answer "exists",
   "exists in part", "new" or "undecided". Answer "exists" only if you can name a
   specific earlier publication, product or patent that shows that part.
3. For each "exists" or "exists in part", name the earlier work (title, authors or maker,
   year) and say in one sentence what it shows.

Answer as JSON: {{"parts": [{{"part": "...", "verdict": "...", "earlier_work": "..."}}]}}
"""


class Refused(Exception):
    pass


def check_manifest(folder: Path) -> list[str]:
    """Every file the manifest names must still have its recorded sha256."""
    manifest = folder / "MANIFEST.txt"
    if not manifest.is_file():
        raise Refused("no MANIFEST.txt in the yardstick folder")
    named: list[str] = []
    for line in manifest.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        digest, _, name = line.partition("  ")
        path = folder / name.strip()
        if not path.is_file():
            raise Refused(f"manifest file missing: {name.strip()}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest.strip():
            raise Refused(f"manifest sha256 differs: {name.strip()}")
        named.append(name.strip())
    if "gold/LABELS.json" not in named:
        raise Refused("the manifest does not fix gold/LABELS.json")
    return named


def verdict(value: object) -> str:
    if not isinstance(value, str):
        raise Refused(f"verdict is not text: {value!r}")
    mapped = VERDICT_STATES.get(value, value.strip().lower())
    if mapped not in CLASSES:
        raise Refused(f"unknown verdict {value!r}")
    return mapped


def load_results(folder: Path, labels: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for path in sorted(folder.glob("*.json")):
        loaded: Any = json.loads(path.read_text())
        if not isinstance(loaded, dict):
            raise Refused(f"{path.name}: not an object")
        data = cast(dict[str, Any], loaded)
        idea, system = data.get("idea"), data.get("system")
        if not isinstance(idea, str) or idea not in labels["ideas"]:
            raise Refused(f"{path.name}: unknown idea")
        if not isinstance(system, str) or not system:
            raise Refused(f"{path.name}: no system")
        if (idea, system) in seen:
            raise Refused(f"{path.name}: a second result for {idea} {system}")
        seen.add((idea, system))
        gold_ids = {p["part"] for p in labels["ideas"][idea]["parts"]}
        raw: Any = data.get("parts") or {}
        if not isinstance(raw, dict):
            raise Refused(f"{path.name}: parts must be an object")
        parts = cast(dict[str, object], raw)
        if not set(parts) <= gold_ids:
            raise Refused(f"{path.name}: parts must be keyed by gold part ids")
        cost = {k: float(data.get(k) or 0) for k in ("calls", "usd", "minutes")}
        given = {k: verdict(v) for k, v in parts.items()}
        rows.append({"idea": idea, "system": system, "parts": given} | cost)
    return rows


def score(labels: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for system in sorted({r["system"] for r in rows}):
        out[system] = {}
        for half in HALVES:
            ideas = [k for k, v in labels["ideas"].items() if v["half"] == half]
            mine = {r["idea"]: r for r in rows if r["system"] == system and r["idea"] in ideas}
            s: dict[str, Any] = {
                "ideas": len(ideas),
                "ideas_with_results": len(mine),
                "ideas_missing": sorted(set(ideas) - set(mine)),
            }
            gold_parts = kept = undecided = 0
            for answer in ("true", "reachable"):
                s[f"right_{answer}"] = s[f"scored_{answer}"] = s[f"wrong_exists_{answer}"] = 0
            for idea in ideas:
                given = mine.get(idea, {}).get("parts", {})
                for part in labels["ideas"][idea]["parts"]:
                    gold_parts += 1
                    got = given.get(part["part"])
                    kept += got is not None
                    undecided += got == "undecided"
                    for answer in ("true", "reachable"):
                        gold = part[answer]
                        if gold == "uncertain":
                            continue
                        s[f"scored_{answer}"] += 1
                        s[f"right_{answer}"] += got == gold
                        s[f"wrong_exists_{answer}"] += got == "exists" and gold == "new"
            for answer in ("true", "reachable"):
                n = s[f"scored_{answer}"]
                s[f"share_right_{answer}"] = round(s[f"right_{answer}"] / n, 4) if n else None
            s["gold_parts"] = gold_parts
            s["kept_as_targets"] = kept
            s["share_kept"] = round(kept / gold_parts, 4) if gold_parts else None
            s["undecided"] = undecided
            for k in ("calls", "usd", "minutes"):
                s[k] = round(sum(r[k] for r in mine.values()), 4)
            out[system][half] = s
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--yardstick", type=Path, default=DEFAULT_YARDSTICK)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        check_manifest(args.yardstick)
        labels: dict[str, Any] = json.loads((args.yardstick / "gold" / "LABELS.json").read_text())
        scores = score(labels, load_results(args.results, labels))
    except (Refused, OSError, ValueError) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    text = json.dumps(scores, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.write_text(text)
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
