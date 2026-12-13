"""ADR-058 part 1: replay saved critic answers through the absence-claim check.

Offline and read-only. Usage::

    PYTHONPATH=src:. python scripts/replay_critic_claim_checks.py <job_dir> [<job_dir> ...]

``<job_dir>`` is a saved alpha job directory (``model-results.jsonl`` and
``runs/asm_*/phase3``). The plan each critique saw is rebuilt from the saved
``plan_research`` and ``revise_search`` answers (per-MCU batches re-keyed as the
orchestrator does; the last answer per MCU and round wins) and checked against the
persisted final ``search_plan.json``. Every model MATERIAL issue of every critique is
then run through ``check_issue`` exactly as recorded (v2 answers carry no
``absence_claim``). ``HYPOTHETICAL`` rows state, by hand, the structural claim an issue's
prose makes, to show what a v3 critic that stated it would have met.
"""

import json
import sys
from pathlib import Path
from typing import Any

from novelty_harness.research.claim_check import CriticIssueV3, check_issue
from novelty_harness.research.models import (
    EvidenceFamilyAssessment,
    QueryOmission,
    ResearchPlan,
    SearchIntent,
)
from novelty_harness.research.planning import rekey_query

# (job id prefix, round, issue id) -> absence_claim the prose states (hand transcription).
HYPOTHETICAL: dict[tuple[str, int, str], dict[str, Any]] = {
    # Run 8 round 2: "alternative semantics queries (qry_m2_sch_11 'sensor powers timer
    # circuit', qry_m2_sch_12 'sensor triggers timer start') ... only present in the
    # SCHOLARLY family".
    ("2510f4fe", 2, "iss_m2_002"): {
        "kind": "READING",
        "reading_terms": ["sensor powers timer", "sensor triggers timer"],
    },
}


def rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def replay(job: Path) -> list[tuple[Any, ...]]:
    [run] = sorted((job / "runs").glob("asm_*"))
    final = ResearchPlan.model_validate_json((run / "phase3" / "search_plan.json").read_text())
    applicability = tuple(
        EvidenceFamilyAssessment.model_validate(a)
        for a in json.loads((run / "phase3" / "family_applicability.json").read_text())
    )
    index = {m: i for i, m in enumerate(final.mcu_ids)}
    slices: dict[str, tuple[list[SearchIntent], list[QueryOmission]]] = {}
    plans: list[ResearchPlan] = []
    critiques: list[dict[str, Any]] = []
    pending: dict[str, tuple[list[SearchIntent], list[QueryOmission]]] = {}

    def apply(keep: bool) -> None:
        for mcu, (intents, omissions) in pending.items():
            slices[mcu] = (
                [rekey_query(q, index[mcu], keep_prefixed=keep) for q in intents],
                omissions,
            )
        pending.clear()

    for result in rows(job / "model-results.jsonl"):
        task, data = result["task"], result["result"]["data"]
        if task in ("plan_research", "revise_search"):
            intents = [SearchIntent.model_validate(q) for q in data["intents"]]
            omissions = [QueryOmission.model_validate(o) for o in data["omissions"]]
            mcu = (intents or omissions)[0].mcu_id
            pending[mcu] = (intents, omissions)
            continue
        if task != "criticize_search":
            continue
        apply(keep=bool(plans))
        plans.append(
            ResearchPlan.model_construct(
                **{
                    **final.model_dump(exclude={"intents", "omissions", "review", "review_id"}),
                    "family_assessments": applicability,
                    "intents": tuple(q for m in final.mcu_ids for q in slices.get(m, ([], []))[0]),
                    "omissions": tuple(
                        o for m in final.mcu_ids for o in slices.get(m, ([], []))[1]
                    ),
                    "reviewed": False,
                    "review": None,
                    "review_id": None,
                }
            )
        )
        critiques.append(data)
    if [q.model_dump() for q in plans[-1].intents] != [q.model_dump() for q in final.intents]:
        raise SystemExit(f"{job}: rebuilt final plan differs from search_plan.json")
    job_id = json.loads((job / "status.json").read_text()).get("job_id", job.parent.name)
    out: list[tuple[Any, ...]] = []
    for round_, (plan, critique) in enumerate(zip(plans, critiques, strict=True)):
        for raw in critique["issues"]:
            if raw["severity"] != "MATERIAL":
                continue
            variants = [("as recorded", raw)]
            claim = next(
                (
                    c
                    for (j, r, i), c in HYPOTHETICAL.items()
                    if str(job_id).startswith(j) and r == round_ and i == raw["issue_id"]
                ),
                None,
            )
            if claim is not None:
                # As filed (its own category), and as the v3 prompt asks a missing
                # reading to be filed (RELATIONSHIP_GAP; ADR-058 review finding 1).
                variants.append(("v3 claim, as filed", {**raw, "absence_claim": claim}))
                variants.append(
                    (
                        "v3 claim, as RELATIONSHIP_GAP",
                        {**raw, "category": "RELATIONSHIP_GAP", "absence_claim": claim},
                    )
                )
            for label, data in variants:
                issue = CriticIssueV3.model_validate(data)
                _, row = check_issue(
                    plan, issue, review_round=round_, version=critique["prompt_version"]
                )
                out.append(
                    (
                        str(job_id)[:8],
                        round_,
                        raw["issue_id"],
                        raw["category"],
                        (raw.get("mcu_id") or "-")[-6:],
                        label,
                        row.claim_kind or "-",
                        row.outcome,
                        len(row.checked_branches),
                        len(row.unmet_branches),
                        row.reason,
                    )
                )
    return out


def main(argv: list[str]) -> None:
    print(
        "job | round | issue | category | mcu | variant | claim | outcome"
        " | branches | unmet | reason"
    )
    for job in argv:
        for line in replay(Path(job)):
            print(" | ".join(str(x) for x in line))


if __name__ == "__main__":
    main(sys.argv[1:])
