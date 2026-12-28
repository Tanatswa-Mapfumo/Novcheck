"""ADR-117 (Proposed): re-read a frozen run's verdicts under the scoped disagreement rule.

No model call and no network. The frozen run is checked in full under the default
rules first; Gate A, Gate D and the verdict policy are then re-run under the selected
scope with the run's own validated answers. The store is opened read-only and the
frozen verdicts are never replaced: the output is a separate record marked
"RE-ADJUDICATED UNDER ADR-117; NOT THE FROZEN VERDICT".

The scope is derived from the job's own decomposition files and refused unless the
reconciliation is the MCU version's source and the graph is the case packet's:

  readjudicate_scoped.py --store STORE --adjudication-id ID --run-dir RUN_DIR \\
      --global-mode g0 --out OUT_DIR

RUN_DIR holds mcu_reconciliation.json, mcu_version.json, mcu_graph.json and
canonical_idea.json. OUT_DIR receives rescoped-adjudication-v1.json and
rescoped-summary.md (the before and after table and every unresolved item with the
targets it reaches). Both hold idea text: keep them with the run's evidence.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from novelty_harness.adjudication.disagreement_scope import (
    DisagreementScope,
    GlobalMode,
    derive_disagreement_scope,
)
from novelty_harness.adjudication.readjudication import RescopedAdjudication
from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.evidence.graph.phase7_models import Phase7FrozenManifestRow
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.mcu.overrides import MCUVersion
from novelty_harness.mcu.reference_critic import parse_reconciliation_result
from novelty_harness.runtime.tracing.hashing import canonical_json

REACH_TEXT = {
    "STATED_UNKNOWN": "your own stated unknown; not counted as a disagreement",
    "PARTS": "blocks only these parts and the combinations that include them: {parts}",
    "COMBINATION": "blocks only this combination, not its parts as targets: {combinations}",
    "GENERAL_NOTE": "a note naming no part; withholds every new verdict (ADR-126)",
    "EVERY_TARGET": {
        "g0": "names no part; blocks every target",
        "g1": "names no part; withholds every new verdict, never an 'already exists' one",
        "g2": "names no part; shown here, blocks nothing",
    },
}


def load_scope(run_dir: Path, global_mode: GlobalMode) -> DisagreementScope:
    return derive_disagreement_scope(
        MCUGraph.model_validate_json((run_dir / "mcu_graph.json").read_text("utf-8")),
        CanonicalIdeaRepresentation.model_validate_json(
            (run_dir / "canonical_idea.json").read_text("utf-8")
        ),
        parse_reconciliation_result((run_dir / "mcu_reconciliation.json").read_text("utf-8")),
        MCUVersion.model_validate_json((run_dir / "mcu_version.json").read_text("utf-8")),
        global_mode=global_mode,
    )


def summary(result: RescopedAdjudication) -> str:
    scope = result.scope
    lines = [
        f"# {result.mark}",
        "",
        f"Frozen adjudication {result.adjudication_id}; rule {scope.selector}, "
        f"unattached items {scope.global_mode}; scope {result.scope_digest}.",
        "",
        "| Target | Frozen verdict | Re-adjudicated verdict |",
        "| --- | --- | --- |",
    ]
    lines += [
        f"| {t.target_id} | {t.frozen_verdict.value} | {t.rescoped.verdict.value} |"
        for t in result.targets
    ]
    lines += [
        f"| (whole idea) | {result.frozen_overall_verdict.value} "
        f"| {result.overall_finding.verdict.value} |",
        "",
        "## Every unresolved item and what it reaches",
        "",
    ]
    for item in scope.items:
        reach = REACH_TEXT[item.reach]
        if isinstance(reach, dict):
            reach = reach[scope.global_mode]
        lines.append(
            f"- {item.text}: {
                reach.format(
                    parts=', '.join(item.part_ids),
                    combinations=', '.join(item.combination_ids),
                )
            }"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--adjudication-id", required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--global-mode", choices=("g0", "g1", "g2"), default="g0")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.store.is_file():
        parser.error("--store must be an existing store file")
    scope = load_scope(args.run_dir, args.global_mode)
    repository = SqlAlchemyEvidenceGraphRepository(args.store, read_only=True)
    try:
        with Session(repository._engine) as session:  # noqa: SLF001 - read one id
            row = session.scalar(
                select(Phase7FrozenManifestRow).where(
                    Phase7FrozenManifestRow.adjudication_id == args.adjudication_id
                )
            )
            if row is None:
                parser.error("no frozen adjudication with that id in the store")
            assessment_id = row.assessment_id
        result = repository.readjudicate_frozen_adjudication(
            assessment_id, adjudication_id=args.adjudication_id, scope=scope
        )
    finally:
        repository.close()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "rescoped-adjudication-v1.json").write_text(canonical_json(result), "utf-8")
    text = summary(result)
    (args.out / "rescoped-summary.md").write_text(text, "utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
