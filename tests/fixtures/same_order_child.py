"""ADR-160: run in a process of its own, under a chosen hash seed, and write down what the
model was asked. Ids and the clock are fixed, so that only the order of a set can differ.

    PYTHONHASHSEED=1 python -m tests.fixtures.same_order_child run|attached FOLDER
"""

import asyncio
import json
import random
import sys
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

NOW = datetime(2026, 11, 30, tzinfo=UTC)
FILES = ("phase3/preflight_coverage.json", "phase4/coverage_matrix.json", "mcu_graph.json")
RUN = {
    "DEEPSEEK_API_KEY": "recorded-only-key",
    "password": "recorded-only-owner-password",
    "execution_profile": "private-alpha-reference-batch-v1",
    "model": "deepseek-v4-pro",
    "max_model_calls": 75,
    "max_report_calls": 0,
    "max_output_tokens": 32768,
    "live_smoke_run": True,
    "stop_after_freeze": True,
}


def fix_ids_and_clock() -> None:
    """Before anything else of the package is imported: most of it imports them by name."""
    numbers = random.Random(160)
    uuid.uuid4 = lambda: uuid.UUID(int=numbers.getrandbits(128), version=4)
    from novelty_harness.domain import base

    base.utc_now = lambda: NOW
    from novelty_harness.providers.http import HTTPRuntime

    defaults = HTTPRuntime.__init__.__kwdefaults__
    assert defaults is not None and "clock" in defaults
    defaults["clock"] = lambda: NOW


def recorded_run(folder: Path) -> dict[str, Any]:
    import httpx

    from novelty_harness.domain.assessment import AssessmentRequest
    from novelty_harness.web.assessment import run_live_assessment
    from novelty_harness.web.config import AlphaSettings
    from tests.fixtures.reference_alpha_transport import ReferenceHTTPRecording

    recording, original = ReferenceHTTPRecording(), httpx.AsyncClient
    asked: list[str] = []

    def transport(request: httpx.Request) -> httpx.Response:
        asked.append(request.content.decode() or str(request.url))
        return recording(request)

    job = folder / "data" / "job"
    job.mkdir(parents=True)
    httpx.AsyncClient = lambda **kwargs: original(  # type: ignore[assignment,misc]
        transport=httpx.MockTransport(transport), **kwargs
    )
    asyncio.run(
        run_live_assessment(
            AssessmentRequest(
                idea_id="idea_reference_alpha",
                input_text=recording.input_text,
                as_of=date(2026, 11, 29),
            ),
            settings=AlphaSettings.model_validate({**RUN, "data_dir": job.parent}),
            data_dir=job,
            progress=lambda _stage: None,
        )
    )
    run = next(job.glob("runs/asm_*"))
    return {"requests": asked, "files": {name: (run / name).read_text() for name in FILES}}


def attached_features(_folder: Path) -> dict[str, Any]:
    """The structure review's request where a part gets features of a context candidate."""
    from novelty_harness.mcu.alignment import DecompositionAlignment
    from novelty_harness.mcu.models import MCUCandidate
    from novelty_harness.mcu.reference_critic import reference_review_context
    from novelty_harness.mcu.reference_models import ReconciliationPlanV1
    from novelty_harness.mcu.reference_reconciliation import construct_reconciliation
    from novelty_harness.mcu.source_inventory import build_source_inventory
    from tests.fixtures.reference_batch import identity_reference_plan, reference_inputs

    idea, left, right = reference_inputs()
    words = ("indoors", "Sensor", "relay", "Timer", "lamp", "controls")
    context = MCUCandidate.model_validate(
        {
            "mcu": {
                "mcu_id": "mcu_context_only",
                "label": "Scope",
                "statement": "Only indoors.",
                "features": [{"feature_id": f"F{n}", "concept": w} for n, w in enumerate(words)],
                "provenance": idea.provenance.model_dump(),
            },
            "source_support": [idea.original_input],
            "rationale": "Scope limitation",
        }
    )
    left = left.model_copy(update={"candidates": (*left.candidates, context)})
    inventory = build_source_inventory(idea, left, right)
    plan = identity_reference_plan(inventory)
    own = [r for r in inventory.references if r.owner_id == "mcu_context_only"]
    owner = next(r.ref_id for r in own if r.kind == "CANDIDATE")
    resolution = next(r for r in plan["resolutions"] if r["source_ref_id"] == owner)
    removed = resolution["output_group_ids"][0]
    resolution.update(disposition="CONTEXT_ONLY", output_group_ids=[])
    plan["groups"] = [g for g in plan["groups"] if g["group_id"] != removed]
    plan["context_bindings"] = [
        {
            "source_ref_id": next(r.ref_id for r in own if r.kind == "MATERIAL"),
            "destination": {"kind": "CIR", "field": "constraints", "index": 0},
            "scope": "GLOBAL",
            "target_group_ids": [],
        }
    ]
    plan["feature_attachments"] = [
        {"source_ref_id": r.ref_id, "group_id": group}
        for r in own
        if r.kind == "FEATURE"
        for group in ("group_1", "group_0")
    ]
    bound = ReconciliationPlanV1.model_validate(plan)
    built = construct_reconciliation(idea, inventory, bound)
    alignment = DecompositionAlignment.model_construct()
    blocks = reference_review_context(idea, left, right, alignment, bound, built)
    return {
        "requests": [block.text for block in blocks],
        "attached": [
            next(r.value.concept for r in own if r.ref_id == a.source_ref_id)
            for a in bound.feature_attachments
            if a.group_id == "group_0"
        ],
        "features": [f.concept for f in built.candidates[0].mcu.features],
    }


if __name__ == "__main__":
    fix_ids_and_clock()
    mode, target = sys.argv[1], Path(sys.argv[2])
    target.mkdir(parents=True, exist_ok=True)
    found = {"run": recorded_run, "attached": attached_features}[mode](target)
    (target / "asked.json").write_text(json.dumps(found), encoding="utf-8")
