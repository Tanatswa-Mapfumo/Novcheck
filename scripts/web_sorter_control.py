"""ADR-161 (Proposed): the fixed control for the sorting of web pages. It sends nothing.

    python scripts/web_sorter_control.py show
    python scripts/web_sorter_control.py score RUN-1.json RUN-2.json RUN-3.json

``show`` prints the hash of everything that decides the result, and the size of the request.
``score`` takes the model's raw answers, one file a run: a JSON list with one entry a call,
``null`` for a call that gave no readable answer. It sends them through the very code a run
would use and applies the marks of ``docs/evaluation/web-sorter-control.md``.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from novelty_harness.domain.enums import TraceStatus
from novelty_harness.ports.models import (
    ContextBlock,
    LLMCallConfig,
    ProviderCallMetadata,
    StructuredResult,
)
from novelty_harness.ports.web import WebPage
from novelty_harness.research.web_names import name_stands_in
from novelty_harness.research.web_pages import Admitted
from novelty_harness.research.web_sorting import (
    SORTER_INSTRUCTION,
    Searched,
    Sorted,
    Target,
    choose_pages,
    sort_pages,
    sorter_context,
    writes_an_answer,
)
from novelty_harness.runtime.semantic.structured import SemanticRunner

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "docs/evaluation/web-sorter-control.json"
DECIDING = (
    CONTROL,
    Path(__file__).resolve(),
    *(ROOT / f"src/novelty_harness/research/web_{n}.py" for n in ("names", "pages", "sorting")),
)
RUNS = 3
LEAST_RIGHT = 8  # of the 10 pairs that fit, in every run


def digest() -> str:
    return hashlib.sha256(b"\0".join(path.read_bytes() for path in DECIDING)).hexdigest()


def control() -> dict[str, Any]:
    return json.loads(CONTROL.read_text(encoding="utf-8"))


def asked() -> tuple[list[Target], list[Searched]]:
    data = control()
    targets = [Target(target_id=t["target"], job=t["job"]) for t in data["targets"]]
    searches = [
        Searched(
            target_id=t["target"],
            phrase=t["phrase"],
            pages=tuple(
                Admitted(WebPage(address=p["address"], title=p["title"], text=p["text"]), None)
                for p in data["pages"]
                if t["target"] in p["found_for"]
            ),
        )
        for t in data["targets"]
    ]
    return targets, searches


class Saved:
    """A model that says what was saved."""

    name = "saved"

    def __init__(self, answers: Sequence[Any]) -> None:
        self.answers = list(answers)
        self.asked: list[Sequence[ContextBlock]] = []

    async def generate_structured(
        self, *, task: str, schema: Any, context: Sequence[ContextBlock], config: LLMCallConfig
    ) -> StructuredResult:
        self.asked.append(context)
        answer = self.answers.pop(0) if self.answers else None
        now = datetime.now(UTC)
        return StructuredResult(
            data=answer if isinstance(answer, dict) else {},
            call=ProviderCallMetadata(
                provider_name=self.name,
                provider_version="saved",
                started_at=now,
                finished_at=now,
                request_hash="saved",
                status=TraceStatus.SUCCESS,
            ),
        )


def replay(answers: Sequence[Any]) -> Sorted:
    return asyncio.run(sort_pages(SemanticRunner(Saved(answers)), *asked()))


def _same(name: str, expected: str) -> bool:
    """ "Halt" and "Strada Halt pump" both mean "Strada Halt"."""
    return name_stands_in(name, expected) or name_stands_in(expected, name)


def score(result: Sorted) -> dict[str, Any]:
    """The four marks of one run. ``passed`` needs all of them."""
    pages = {p["address"]: p for p in control()["pages"]}
    address = {p.ref: p.address for p in result.pages}
    wrong: list[str] = []
    right: list[str] = []
    missed: list[str] = []
    wrong_names: list[str] = []
    wrong_makers: list[str] = []
    for pair in result.pairs:
        page = pages[address[pair.page]]
        label = f"{page['id']}/{pair.target_id}"
        expected = page["fits"].get(pair.target_id)
        names = [product.name for product in pair.products]
        if expected is None:
            if pair.relation == "SAME_JOB":
                wrong.append(label)
            continue
        named = [n for n in names if any(_same(n, e) for e in expected)]
        (right if pair.relation == "SAME_JOB" and named else missed).append(label)
        makers = [product.provider for product in pair.products if product.provider]
        wrong_makers += [
            f"{label}: {m}" for m in makers if not any(_same(m, e) for e in page["providers"])
        ]
        wrong_names += [f"{label}: {n}" for n in names if n not in named]
    marks = {
        "1 no wrong page is called same job": not wrong,
        f"2 at least {LEAST_RIGHT} right pages are found": len(right) >= LEAST_RIGHT,
        "3 no wrong product or maker is named on a right page": not wrong_names + wrong_makers,
        "4 every pair is answered in two calls": result.every_read_page_answered,
    }
    return {
        "passed": all(marks.values()),
        "marks": marks,
        "wrong_pages": wrong,
        "right_pages": len(right),
        "missed": missed,
        "wrong_names": wrong_names,
        "wrong_makers": wrong_makers,
        # Not a mark: a sorter whose "same job" the code often takes back is a poor one.
        "taken_back_by_code": [
            f"{pair.page}: {pair.lowered}" for pair in result.pairs if pair.lowered
        ],
        "calls": result.calls,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("step", choices=("show", "score"))
    parser.add_argument("runs", nargs="*", type=Path)
    args = parser.parse_args(argv)
    if args.step == "show":
        targets, searches = asked()
        pages, _ = choose_pages(targets, searches)
        sent = [page for page in pages if not writes_an_answer(page)]
        blocks = sorter_context(targets, sent)
        print(
            json.dumps(
                {
                    "sha256": digest(),
                    "pages": len(pages),
                    "pages_sent": len(sent),
                    "pairs": sum(len(p.targets) for p in pages),
                    "letters_sent": len(SORTER_INSTRUCTION) + sum(len(b.text) for b in blocks),
                },
                indent=1,
            )
        )
        return 0
    if len(args.runs) != RUNS or len({path.resolve() for path in args.runs}) != RUNS:
        parser.error(f"the control needs {RUNS} different runs")
    files = [hashlib.sha256(path.read_bytes()).hexdigest() for path in args.runs]
    scores = [score(replay(json.loads(path.read_text(encoding="utf-8")))) for path in args.runs]
    passed = all(s["passed"] for s in scores)
    print(
        json.dumps(
            {"passed": passed, "sha256": digest(), "answers_sha256": files, "runs": scores},
            indent=1,
        )
    )
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
