"""ADR-150 (Proposed): the first test of the follow-up search round, on yardstick ideas.

The marks are frozen in docs/evaluation/ADR-150-marks.md; this script only applies them.
It prints idea ids, counts and yes or no. It never prints a statement, a title, a query
or the key. Every file with an idea's words, the requests sent to the model included, goes
into ``--dir``, which must lie inside this repository's ``.novelty-harness/yardstick``
(never committed). The paid step also writes the approval, the call ledger and a summary of
ids and counts where every paid step does.

    first      free: the first round per idea (OpenAlex only), and the first reading sheet;
               the queries sent stand in first/<idea>/plan.json. Try one idea first.
    status     which ideas the first reading leaves open, and which spare idea to run next
    record     free: the approval record for the paid step, not approved, to fill in after the
               card; it first looks up that every idea has two gold sources with an abstract
    paid       PAID: one model call per idea (one re-ask at most) and up to 16 free searches
    second     free: the second reading sheet, every kept and added document and the controls
    score      the six marks

First reading: a blind reader gets ``reading-1/`` and for every sheet ``<idea>.json`` writes
``<idea>.marks.json``: {"d01": ["P1"], "d02": [], ...}, naming for each document the parts
it shows in FULL. Second reading: each idea's sheet goes to its own FRESH reader, who gets
that one file of ``reading-2/`` and nothing else, and writes a level for each part:
{"d01": {"P1": "FULL", "P2": "MAIN"}, "d02": {}, ...}. What the levels mean stands in the
sheet. No reader opens ``key/``, which says which document is which. The first reading is
fixed by the approval record: a later change to it is refused.

Order of the paid step: every check, then the one-use permission is used, and the key file is
read last. A key file that cannot be read therefore costs the permission, but no call.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import json
import os
import random
import re
import secrets
import sys
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from novelty_harness.application.research_phase4 import Phase4ResearchComponents  # noqa: E402
from novelty_harness.domain.assessment import (  # noqa: E402
    AssessmentRecord,
    AssessmentRequest,
)
from novelty_harness.domain.enums import EvidenceFamily  # noqa: E402
from novelty_harness.domain.idea import ArtifactProvenance  # noqa: E402
from novelty_harness.domain.mcu import MCU, MCUFeature  # noqa: E402
from novelty_harness.ports.models import LLMCallConfig  # noqa: E402
from novelty_harness.providers.deepseek import DeepSeekProvider  # noqa: E402
from novelty_harness.providers.http import HTTPRuntime  # noqa: E402
from novelty_harness.providers.openalex import _decode_abstract_index  # noqa: E402
from novelty_harness.providers.openalex_semantic import OpenAlexRetrievalProvider  # noqa: E402
from novelty_harness.providers.registry import ProviderRegistry  # noqa: E402
from novelty_harness.research.adaptive.pipeline import ResearchResult  # noqa: E402
from novelty_harness.research.adaptive.scheduling import UNIT_ROUND_ROBIN_V2  # noqa: E402
from novelty_harness.research.adaptive.stopping import StoppingPolicy  # noqa: E402
from novelty_harness.research.coverage import CoveragePolicy  # noqa: E402
from novelty_harness.research.critique import bind_review  # noqa: E402
from novelty_harness.research.follow_up import (  # noqa: E402
    INSTRUCTION,
    MAX_REQUESTS,
    RECORD_PATH,
    FollowUpLoop,
)
from novelty_harness.research.models import (  # noqa: E402
    EvidenceFamilyAssessment,
    FamilyApplicability,
    ResearchPlan,
    SearchIntent,
    SearchPlanReview,
)
from novelty_harness.research.query_taxonomy import QueryFamily  # noqa: E402
from novelty_harness.research.source_guard import (  # noqa: E402
    SourceGuard,
    normalize_source_id,
    parse_exclusions,
)
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter  # noqa: E402
from novelty_harness.runtime.config.models import BudgetLimits  # noqa: E402
from novelty_harness.runtime.semantic.structured import SemanticRunner  # noqa: E402
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink  # noqa: E402
from novelty_harness.web.assessment import LiveUsageJournal  # noqa: E402
from scripts import final_stage_probe as probe  # noqa: E402  (its gates, ledger and lock)
from scripts import live_smoke  # noqa: E402

IDEAS = ("D04", "D06", "D07")
SPARES = ("D09", "D10")
KIND = "search-follow-up-test-v1"
MAX_CALLS = 6
MAX_SPEND_USD = 0.30
MAX_IDEA_USD = 0.06
PRICE_IN, PRICE_OUT = live_smoke.MODEL_PRICES[live_smoke.MODEL]["off_peak"]
LIMITS = BudgetLimits(
    max_provider_calls=24,
    max_retrieved_documents=36,
    max_deep_search_rounds=1,
    max_full_text_fetches=0,
    max_elapsed_seconds=1800,
)
PAGE_FLOOR = 3
QUERIES_PER_PART = 4
GOLD_CONTROLS, UNRELATED_CONTROLS = 2, 3
# Per number of ideas: gold controls that must show a part, unrelated ones that must not.
CONTROLS_NEEDED = {3: (5, 8), 2: (3, 5)}
FULL, MAIN = "FULL", "MAIN"
RANK = {None: 0, MAIN: 1, FULL: 2}
NEW_FULL, RISES = 2, 3  # mark 4: either is enough, if no part's best level falls
LEVELS = {
    FULL: "the title or abstract shows every element of the part's statement, including a "
    "named method, component or condition",
    MAIN: "it is about the same thing as the part, used for the same purpose, but at least one "
    "element of the statement is missing, different or not stated",
    "nothing (leave the part out)": "it shares only the field, the application or a keyword",
}
OPENALEX = "https://api.openalex.org/works/"
WORK_ID = re.compile(r"w\d+")  # kept documents are known by this id
_COMMON = frozenset(
    "a an and are as at be been being but by can could do does each for from has have if in "
    "into is it its may more most no not of on one only or other over same so some such than "
    "that the their them then there these they this those through to under up use used uses "
    "using very via was what when where which while who will with within without would you "
    "your".split()
)


class Refused(RuntimeError):
    """Something is missing or not as frozen; nothing was sent."""


class _NotClean(RuntimeError):
    """The first round cannot be used."""


Transport = httpx.AsyncBaseTransport | None


def load(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise Refused(f"{path.name}: {type(error).__name__}") from None


def store(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False, sort_keys=True) + "\n")


# --- inputs --------------------------------------------------------------------------


def parts_of(labels: Path, digest: str, idea: str) -> list[tuple[str, str, str]]:
    """(part id, name, statement) as the second labeller wrote them; the file is fixed."""
    data = labels.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise Refused("the labels file is not the one named by --labels-sha256")
    ideas: Any = json.loads(data)
    ideas = ideas.get("ideas", ideas) if isinstance(ideas, dict) else ideas
    if isinstance(ideas, list):
        ideas = {str(row.get("idea") or row.get("id")): row for row in ideas}
    rows = ideas.get(idea, {}).get("parts")
    if not rows:
        raise Refused(f"no parts for {idea} in the labels file")
    return [
        (f"P{n}", " ".join(str(r["name"]).split()), " ".join(str(r["statement"]).split()))
        for n, r in enumerate(rows, 1)
    ]


def gold_of(gold: Path, idea: str) -> tuple[date, tuple[str, ...], frozenset[str]]:
    """The idea's cut-off, its gold sources and the sources a search must not return."""
    row = next((i for i in load(gold / "GOLD.json")["ideas"] if i["idea"] == idea), None)
    if row is None:
        raise Refused(f"no gold row for {idea}")
    excluded = parse_exclusions((gold / f"exclude-{idea}.txt").read_text())
    sources = tuple(s for r in row["sources"] if (s := normalize_source_id(r)) not in excluded)
    if any(WORK_ID.fullmatch(s) is None for s in sources):
        raise Refused(f"{idea}: a gold source is not an OpenAlex work id")
    return date.fromisoformat(row["cutoff"]), sources, excluded


# --- the first round -----------------------------------------------------------------


def queries(name: str, statement: str) -> tuple[str, ...]:
    """Four plain queries from a part's own words: its name, the statement's first and last
    eight words that carry meaning, and the name with the statement's four longest others.
    Where two are equal (a short statement), the next of three spare ones takes the place."""

    def words(text: str) -> list[str]:
        found = re.findall(r"[^\W_]+(?:-[^\W_]+)*", text.casefold())
        return list(dict.fromkeys(w for w in found if w not in _COMMON))

    named, stated = words(name), words(statement)
    others = [w for w in stated if w not in named]
    longest = sorted(others, key=lambda w: -len(w))[:4]
    rows = (
        named,
        stated[:8],
        stated[-8:],
        [*named, *(w for w in others if w in longest)],
        [*named, *others[:2]],
        [*named, *others[-2:]],
        others,
    )
    found = tuple(dict.fromkeys(" ".join(r) for r in rows if r))[:QUERIES_PER_PART]
    if len(found) < QUERIES_PER_PART:
        raise Refused("a part has too few words for four different queries")
    return found


def plan_of(
    idea: str, parts: Sequence[tuple[str, str, str]], as_of: date
) -> tuple[tuple[MCU, ...], ResearchPlan]:
    source = ArtifactProvenance(
        kind="implemented", component=KIND, detail="Second labeller's part, taken as written"
    )
    mcus = tuple(
        MCU(
            mcu_id=f"mcu_{idea}_{part}",
            label=name,
            statement=statement,
            features=(MCUFeature(feature_id=f"{part}_F1", concept=statement),),
            provenance=source,
        )
        for part, name, statement in parts
    )
    families = (
        QueryFamily.DIRECT_CANONICAL,
        QueryFamily.FUNCTIONAL,
        QueryFamily.MECHANISM,
        QueryFamily.SYNONYM_ACRONYM,
    )
    plan = ResearchPlan(
        assessment_id=f"asm_followup_{idea}",
        as_of=as_of,
        mcu_ids=tuple(m.mcu_id for m in mcus),
        family_assessments=tuple(
            EvidenceFamilyAssessment(
                mcu_id=m.mcu_id,
                evidence_family=EvidenceFamily.SCHOLARLY,
                applicability=FamilyApplicability.APPLICABLE,
                rationale="Papers only in this test",
            )
            for m in mcus
        ),
        intents=tuple(
            SearchIntent(
                query_id=f"qry_{idea}_{m.mcu_id.rsplit('_', 1)[-1]}_{n}",
                mcu_id=m.mcu_id,
                evidence_family=EvidenceFamily.SCHOLARLY,
                query_family=families[n],
                text=text,
                rationale="Written by a script from the part's own words",
                concepts=(text,),
            )
            for m in mcus
            for n, text in enumerate(queries(m.label, m.statement))
        ),
    )
    review = SearchPlanReview(
        review_id=f"review_followup_{idea}",
        plan_hash=plan.content_hash(),
        status="PASS",
        issues=(),
        critic_prompt_version="scripted-test-plan",
    )
    return mcus, bind_review(plan, review)


def _registry(runtime: HTTPRuntime, guard: SourceGuard) -> ProviderRegistry:
    search = OpenAlexRetrievalProvider(runtime)
    search.set_source_guard(guard)
    registry = ProviderRegistry()
    registry.register(search, search.descriptor, compiler=search.compiler)
    return registry


def _search_client(transport: Transport) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=transport, timeout=httpx.Timeout(30, connect=15), follow_redirects=False
    )


async def first_round(args: argparse.Namespace, idea: str, transport: Transport) -> dict[str, int]:
    """One clean first round, or none: a failed request or an empty result would make the
    second round look better than it is. A failed try is set aside and can be run again."""
    folder = args.dir / "first" / idea
    try:
        return await _first_round(args, idea, transport)
    except _NotClean as error:
        failed = args.dir / "failed-first"
        failed.mkdir(parents=True, mode=0o700, exist_ok=True)
        folder.rename(failed / f"{idea}-{len(list(failed.iterdir())) + 1}")
        raise Refused(f"{idea}: {error}; run it again") from None


async def _first_round(args: argparse.Namespace, idea: str, transport: Transport) -> dict[str, int]:
    folder = args.dir / "first" / idea
    if folder.exists():
        raise Refused(f"{idea}: the first round has already run")
    parts = parts_of(args.labels, args.labels_sha256, idea)
    as_of, _, excluded = gold_of(args.gold, idea)
    mcus, plan = plan_of(idea, parts, as_of)
    now = datetime.now(UTC)
    folder.mkdir(parents=True, mode=0o700)
    async with _search_client(transport) as client:
        guard = SourceGuard(cutoff=as_of, excluded=excluded, record=folder / "guard.jsonl")
        phase4 = Phase4ResearchComponents(
            _registry(HTTPRuntime(client), guard),
            CoveragePolicy.standard(),
            LIMITS,
            StoppingPolicy(
                min_providers=2, min_mechanisms=2, convergence_rounds=2, max_new_candidates=0
            ),
            initial_scheduling=UNIT_ROUND_ROBIN_V2,
            initial_page_floor=PAGE_FLOOR,
        )
        execute = phase4.execute(
            assessment=AssessmentRecord(
                assessment_id=plan.assessment_id,
                request=AssessmentRequest(
                    idea_id=f"idea_{idea}", input_text="yardstick " + idea, as_of=as_of
                ),
                created_at=now,
                updated_at=now,
            ),
            mcus=mcus,
            plan=plan,
            trace_sink=InMemoryTraceSink(),
            writer=RunArtifactWriter(folder / "artifacts"),
        )
        try:
            result = await execute
        except Exception as error:  # noqa: BLE001 - named without its text
            raise _NotClean(type(error).__name__) from None
    # A query left unsent at the request limit is part of the round, not a failure. The
    # same code stands for the document and time limits, so the count must be at the limit.
    used_up = result.budget_usage.provider_calls == LIMITS.max_provider_calls
    fine = {None, "BUDGET_STOPPED"} if used_up else {None}
    failed = sum(e.failure_code not in fine for e in result.request_events)
    works = documents(result)
    if failed or not works:
        raise _NotClean(f"{failed} failed requests, {len(works)} works kept")
    store(folder / "parts.json", [list(p) for p in parts])
    store(folder / "mcus.json", [m.model_dump(mode="json") for m in mcus])
    store(folder / "plan.json", plan.model_dump(mode="json"))
    store(folder / "result.json", result.model_dump(mode="json"))
    write_sheet(args.dir, 1, idea, parts, [("first", *row) for row in works.items()])
    return {
        "parts": len(parts),
        "requests": result.budget_usage.provider_calls,
        "queries": len(plan.intents),
        "excluded_sources": len(excluded),
        "document_slots": sum(len(b.candidates) for b in result.batches),
        "works": len(works),
        "dropped_by_the_guard": len(guard.dropped),
    }


def documents(result: ResearchResult) -> dict[str, tuple[str, str]]:
    """Each kept work once: its id, title and abstract."""
    found: dict[str, tuple[str, str]] = {}
    for batch in result.batches:
        for c in batch.candidates:
            name = normalize_source_id(c.source.provider_source_id)
            abstract = c.raw_metadata.get("abstract")
            text = abstract if isinstance(abstract, str) else ""
            if name not in found or (text and not found[name][1]):
                found[name] = (c.source.title or "", text)
    return found


# --- reading sheets --------------------------------------------------------------------


def write_sheet(
    folder: Path,
    number: int,
    idea: str,
    parts: Sequence[Sequence[str]],
    rows: list[tuple[str, str, tuple[str, str]]],
) -> None:
    """``rows``: why the document is there, its id, and its title and abstract."""
    seed = secrets.token_hex(16)
    random.Random(seed).shuffle(rows)
    names = [f"d{n:02d}" for n in range(1, len(rows) + 1)]
    store(
        folder / f"reading-{number}" / f"{idea}.json",
        {
            **({"levels": LEVELS} if number == 2 else {}),
            "parts": [{"part": p, "name": n, "statement": s} for p, n, s in parts],
            "documents": [
                {"document": name, "title": title, "abstract": abstract}
                for name, (_, _, (title, abstract)) in zip(names, rows, strict=True)
            ],
        },
    )
    store(
        folder / "key" / f"{number}-{idea}.json",
        {
            "seed": seed,
            "documents": {n: [why, i] for n, (why, i, _) in zip(names, rows, strict=True)},
        },
    )


def read_marks(folder: Path, number: int, idea: str) -> dict[str, tuple[str, dict[str, str]]]:
    """Per source id why it was in the sheet, and the level the reader gave each part.

    The first reading names parts without a level: it was done at FULL."""
    key = load(folder / "key" / f"{number}-{idea}.json")["documents"]
    marks = load(folder / f"reading-{number}" / f"{idea}.marks.json")
    parts = {row[0] for row in load(folder / "first" / idea / "parts.json")}
    if not isinstance(marks, dict) or set(marks) != set(key):
        raise Refused(f"{number}-{idea}: every document needs exactly one entry")
    if any(not isinstance(v, list if number == 1 else dict) for v in marks.values()):
        raise Refused(f"{number}-{idea}: an entry has the wrong form")
    levels = {n: v if number == 2 else dict.fromkeys(v, FULL) for n, v in marks.items()}
    if any(not set(v) <= parts or not set(v.values()) <= {FULL, MAIN} for v in levels.values()):
        raise Refused(f"{number}-{idea}: a mark names something that is not a part or a level")
    return {source: (why, levels[name]) for name, (why, source) in key.items()}


def best_levels(
    marks: dict[str, tuple[str, dict[str, str]]], documents: Iterable[str]
) -> dict[str, str]:
    """The best level each part reaches in these documents."""
    best: dict[str, str] = {}
    for name in documents:
        for part, level in marks[name][1].items():
            if RANK[level] > RANK[best.get(part)]:
                best[part] = level
    return best


def full(levels: dict[str, str]) -> set[str]:
    return {part for part, level in levels.items() if level == FULL}


def is_open(folder: Path, idea: str) -> bool:
    """Whether the first reading leaves a part of the idea uncovered."""
    parts = {row[0] for row in load(folder / "first" / idea / "parts.json")}
    marks = read_marks(folder, 1, idea)
    return not parts <= full(best_levels(marks, marks))


def chosen(folder: Path) -> tuple[list[str], str | None]:
    """The ideas of the paid step, and the spare idea to run first, if one is needed."""
    kept = [idea for idea in IDEAS if is_open(folder, idea)]
    for spare in SPARES:
        if len(kept) == len(IDEAS):
            break
        if not (folder / "first" / spare).exists():
            return kept, spare
        if is_open(folder, spare):
            kept.append(spare)
    return kept, None


def ready(folder: Path) -> list[str]:
    ideas, missing = chosen(folder)
    if missing:
        raise Refused(f"run the first round of {missing} and its reading first")
    if len(ideas) < 2:
        raise Refused("fewer than two ideas have a part left open: the test does not run")
    return ideas


# --- the paid step ---------------------------------------------------------------------


def inputs_digest(folder: Path, gold: Path, ideas: Sequence[str]) -> str:
    """What the approval is for: the instruction, the exact first rounds with every first
    reading, the cut-offs, the gold sources and the exclusions."""
    digest = hashlib.sha256(INSTRUCTION.encode())
    for idea in (*IDEAS, *SPARES):
        marks = folder / "reading-1" / f"{idea}.marks.json"
        if marks.exists():
            for path in (
                marks,
                folder / "key" / f"1-{idea}.json",
                folder / "first" / idea / "parts.json",
            ):
                digest.update(f"\n{idea}/{path.name}\n".encode() + path.read_bytes())
    for idea in ideas:
        for name in ("mcus.json", "plan.json", "result.json"):
            digest.update(f"\n{idea}/{name}\n".encode())
            digest.update((folder / "first" / idea / name).read_bytes())
        as_of, sources, excluded = gold_of(gold, idea)
        digest.update(json.dumps([str(as_of), sources, sorted(excluded)]).encode())
    return digest.hexdigest()


def real_places(args: argparse.Namespace) -> int:
    """The calls already in the ledger, once the three paths are seen to be the kit's own.

    An empty or new folder would otherwise pass as a ledger of zero calls with a free lock,
    and a wrong key file would be noticed only after the permission was used."""
    jobs, evidence, config = (
        Path(os.path.abspath(p)) for p in (args.jobs_dir, args.evidence_root, args.config)
    )
    home = config.parent.parent
    if (home.name, config, jobs, evidence) != (
        ".novelty-harness",
        home / "alpha-private" / "alpha.env",
        home / "alpha-private" / "data" / "jobs",
        home / "alpha-evidence",
    ):
        raise Refused(
            "--config, --jobs-dir and --evidence-root must be alpha-private/alpha.env, "
            "alpha-private/data/jobs and alpha-evidence of one .novelty-harness folder"
        )
    for name, folder in (("--jobs-dir", jobs), ("--evidence-root", evidence)):
        if not folder.is_dir():
            raise Refused(f"{name}: no such folder")
    key_file = live_smoke.config_presence(config)
    if not key_file.ok:
        raise Refused(f"--config: {key_file.detail}")
    calls, _ = live_smoke.ledger_total(jobs)
    if not calls or not (jobs / "execution.lock").is_file():
        raise Refused("--jobs-dir holds no earlier call or no execution lock: not the ledger")
    return calls


def approval_template(args: argparse.Namespace, client: httpx.Client) -> dict[str, Any]:
    prior = real_places(args)
    ideas = ready(args.dir)
    for idea in ideas:  # found before the paid step, not after it
        kept = documents(result_of(args.dir, "first", idea))
        found = 0
        for source in gold_of(args.gold, idea)[1]:
            text = kept.get(source) or _gold_text(client, source)
            found += bool(text and text[1])
            if found == GOLD_CONTROLS:
                break
        else:
            raise Refused(f"{idea}: fewer than {GOLD_CONTROLS} gold sources with an abstract")
    return {
        "status": "NOT_APPROVED",  # EXPLICITLY_APPROVED only after the owner's card
        "owner_card_id": None,
        "kind": KIND,
        "probe_permission": args.probe_permission,
        "ideas": ready(args.dir),
        "packet_digest": inputs_digest(args.dir, args.gold, ready(args.dir)),
        "probe_call_cap": MAX_CALLS,
        "probe_max_spend_usd": MAX_SPEND_USD,
        "price_input_per_mtok": PRICE_IN,
        "price_output_per_mtok": PRICE_OUT,
        "model": live_smoke.MODEL,
        "maximum_output_tokens_per_call": live_smoke.MAX_OUTPUT_TOKENS,
        "method_set": probe.METHOD_SET,  # asked for by the shared gate; not used here
        "prior_actual_calls": prior,
        "overall_cap": args.overall_cap,
        "automatic_resubmission": False,
    }


async def _follow_up(
    args: argparse.Namespace,
    ideas: Sequence[str],
    ledger: probe.ProbeLedger,
    key: str,
    model_transport: Transport,
    search_transport: Transport,
) -> None:
    ledger_dir = args.jobs_dir / f"probe-{args.probe_permission}"

    def rows(name: str) -> int:
        path = ledger_dir / name
        return len(path.read_text().splitlines()) if path.exists() else 0

    async def gate(request: httpx.Request) -> None:
        # A token is at least one byte, so this is more than the call can cost.
        most = live_smoke.worst_call_cost(len(request.content), PRICE_IN, PRICE_OUT)
        ledger.worst_call = max(ledger.worst_call, most)
        ledger(request)  # counts the call, or refuses it, before it is sent
        path = args.dir / "paid" / "sent" / f"{rows('model-attempts.jsonl'):02d}.json"
        path.parent.mkdir(mode=0o700, exist_ok=True)
        path.write_bytes(request.content)

    async with (
        httpx.AsyncClient(
            transport=model_transport,
            timeout=httpx.Timeout(probe.CALL_TIMEOUT.total_seconds(), connect=30),
            follow_redirects=False,
            event_hooks={"request": [gate]},
        ) as model_client,
        _search_client(search_transport) as search_client,
    ):
        provider = DeepSeekProvider(
            model_client,
            api_key=key,
            model=live_smoke.MODEL,
            max_calls=MAX_CALLS,
            max_output_tokens=live_smoke.MAX_OUTPUT_TOKENS,
            on_observation=LiveUsageJournal(ledger_dir / "model-usage-live.jsonl"),
        )
        for idea in ideas:
            folder = args.dir / "first" / idea
            plan = ResearchPlan.model_validate(load(folder / "plan.json"))
            first = ResearchResult.model_validate(load(folder / "result.json"))
            as_of, _, excluded = gold_of(args.gold, idea)
            out = args.dir / "paid" / idea
            out.mkdir(mode=0o700)
            before, sent = rows("model-usage-live.jsonl"), rows("model-attempts.jsonl")
            loop = FollowUpLoop(
                SemanticRunner(
                    provider, config=LLMCallConfig(model=live_smoke.MODEL, temperature=0)
                ),
                combinations=(),
                max_requests=MAX_REQUESTS,
                calls_to_spare=lambda: 2,  # the ledger holds the real limits
            )
            guard = SourceGuard(cutoff=as_of, excluded=excluded, record=out / "guard.jsonl")
            result = await loop.run(
                assessment_id=plan.assessment_id,
                first=first,
                mcus=[MCU.model_validate(m) for m in load(folder / "mcus.json")],
                plan=plan,
                registry=_registry(HTTPRuntime(search_client), guard),
                capacity=LIMITS.max_retrieved_documents,
                writer=RunArtifactWriter(out / "artifacts"),
            )
            store(out / "result.json", result.model_dump(mode="json"))
            record = next((out / "artifacts").rglob(Path(RECORD_PATH).name))
            store(out / "record.json", load(record))
            usage = (ledger_dir / "model-usage-live.jsonl").read_text().splitlines()[before:]
            store(
                out / "usage.json",
                {
                    "calls": rows("model-attempts.jsonl") - sent,
                    "rows": [json.loads(line) for line in usage],
                },
            )


def paid(
    args: argparse.Namespace,
    *,
    model_transport: Transport = None,
    search_transport: Transport = None,
    read_key: Callable[[Path], str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """As the final-stage probe: every gate, the kit's lock, one use of the permission,
    each call counted before it is sent, and a stop before a call that could pass the cap."""
    if not args.i_approve_paid_probe:
        raise Refused("the paid step needs --i-approve-paid-probe")
    real_places(args)
    ideas = ready(args.dir)
    if (args.dir / "paid").exists():
        raise Refused("the paid step has already run in this folder")
    digest = inputs_digest(args.dir, args.gold, ideas)
    limits = probe.ApprovalLimits(KIND, MAX_CALLS, MAX_SPEND_USD)

    def check(locked: bool) -> probe.Approved:
        checks, approved = probe.gates(
            args, packet_digest=digest, now=now, locked=locked, limits=limits
        )
        if approved is None:
            raise Refused("; ".join(f"{c.name}: {c.detail}" for c in checks if not c.ok))
        prices = (
            approved.record["price_input_per_mtok"],
            approved.record["price_output_per_mtok"],
        )
        if prices != (PRICE_IN, PRICE_OUT):
            raise Refused("the record's prices are not the kit's off-peak prices")
        return approved

    approved = check(False)
    lock = probe._execution_lock(args.jobs_dir)
    try:
        if check(True) != approved:
            raise Refused("the approval record changed")
        started = now or datetime.now(UTC)
        evidence = probe.next_probe_dir(args.evidence_root, started.strftime("%Y%m%d"))
        ledger_dir = args.jobs_dir / f"probe-{args.probe_permission}"
        if ledger_dir.exists():
            raise Refused("the permission's folder in the ledger exists already")
        evidence.mkdir(parents=True, mode=0o700)
        (evidence / "probe-approval.json").write_bytes(approved.data)  # uses the permission
        ledger_dir.mkdir(mode=0o700)
        ledger = probe.ProbeLedger(
            directory=ledger_dir,
            permission=args.probe_permission,
            cap=int(approved.record["probe_call_cap"]),
            max_spend=float(approved.record["probe_max_spend_usd"]),
            worst_call=0.0,  # set from each request's own size before it is counted
            price_in=PRICE_IN,
            price_out=PRICE_OUT,
            overall_cap=args.overall_cap,
            jobs_dir=args.jobs_dir,
            ends_at=started + timedelta(seconds=args.deadline_seconds),
            **({"clock": lambda: now} if now else {}),
        )
        key = (read_key or probe._read_key)(args.config)  # only after every gate passed
        store(args.dir / "paid" / "approved.json", {"packet_digest": digest, "ideas": ideas})
        stop: str | None = None
        try:
            asyncio.run(
                asyncio.wait_for(
                    _follow_up(args, ideas, ledger, key, model_transport, search_transport),
                    timeout=args.deadline_seconds,
                )
            )
        except Exception as error:  # noqa: BLE001 - reported, and the ledger stands
            stop = type(error).__name__
        summary = {
            "ideas": ideas,
            "stop": stop,
            "rounds": {
                i: [r["status"], r["reason"], len(r["provider_failures"])]
                for i in ideas
                if (path := args.dir / "paid" / i / "record.json").exists() and (r := load(path))
            },
            "spend": live_smoke.running_spend(
                ledger_dir, price_in=PRICE_IN, price_out=PRICE_OUT, worst_call=ledger.worst_call
            ),
            "ledger_calls_after": live_smoke.ledger_total(args.jobs_dir)[0],
            "approval_sha256": hashlib.sha256(approved.data).hexdigest(),
        }
        live_smoke.dump(evidence / "summary.json", summary)
        return summary
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        os.close(lock)


# --- the second reading and the marks ---------------------------------------------------


def tested(args: argparse.Namespace) -> list[str]:
    """The ideas of the paid step, if everything it was approved for still stands."""
    approved = load(args.dir / "paid" / "approved.json")
    ideas: list[str] = approved["ideas"]
    if inputs_digest(args.dir, args.gold, ideas) != approved["packet_digest"]:
        raise Refused("a first round, first reading or gold file changed after the approval")
    return ideas


def added_by_round(folder: Path, idea: str) -> list[str]:
    """The distinct works the round gave a slot, also when another part had them already."""
    rows = load(folder / "paid" / idea / "record.json")["added_sources"]
    return list(dict.fromkeys(normalize_source_id(r) for r in rows))


def result_of(folder: Path, step: str, idea: str) -> ResearchResult:
    return ResearchResult.model_validate(load(folder / step / idea / "result.json"))


def _gold_text(client: httpx.Client, source: str) -> tuple[str, str] | None:
    response = client.get(OPENALEX + source.upper())
    if response.status_code == 404:
        return None
    response.raise_for_status()
    work = response.json()
    try:
        abstract, _ = _decode_abstract_index(work.get("abstract_inverted_index"))
    except ValueError:  # no abstract, or an unreadable one
        return None
    return (work.get("display_name") or "", abstract) if abstract else None


def second_sheet(
    args: argparse.Namespace,
    idea: str,
    ideas: Sequence[str],
    client: httpx.Client,
) -> dict[str, int]:
    folder: Path = args.dir
    first, after = (documents(result_of(folder, s, idea)) for s in ("first", "paid"))
    pick = secrets.SystemRandom()
    added = added_by_round(folder, idea)
    # Every document of the first round and every added one: the deciding mark rests on this
    # reading alone. Another idea's sheet may show one of these too: it has its own reader.
    rows = [("added", n, after[n]) for n in added]
    rows += [("kept", n, text) for n, text in first.items() if n not in added]
    used = {n for _, n, _ in rows}

    gold = list(gold_of(args.gold, idea)[1])
    pick.shuffle(gold)
    gold.sort(key=lambda s: s in after or s in first)  # those never kept come first
    found = 0
    for source in gold:
        if found == GOLD_CONTROLS:
            break
        if source in used:  # already in the sheet: it counts as a control where it stands
            text = after.get(source) or first[source]
            if not text[1]:
                continue
            rows = [("gold+" + w if n == source else w, n, t) for w, n, t in rows]
        else:
            text = after.get(source) or first.get(source) or _gold_text(client, source)
            if text is None or not text[1]:
                continue
            rows.append(("gold", source, text))
            used.add(source)
        found += 1
    if found < GOLD_CONTROLS:
        raise Refused(f"{idea}: fewer than {GOLD_CONTROLS} gold sources with an abstract")

    other = ideas[(list(ideas).index(idea) + 1) % len(ideas)]
    # Nothing that belongs to a test idea: its gold, or its own source, which is excluded.
    listed = {i["idea"]: i["sources"] for i in load(args.gold / "GOLD.json")["ideas"]}
    theirs = {normalize_source_id(s) for i in ideas for s in listed[i]}
    theirs |= {source for i in ideas for source in gold_of(args.gold, i)[2]}
    strangers = {
        n: t
        for n, t in documents(result_of(folder, "first", other)).items()
        if t[1] and n not in first and n not in after and n not in theirs
    }
    if len(strangers) < UNRELATED_CONTROLS:
        raise Refused(f"{idea}: too few documents of {other} for the controls")
    for name in pick.sample(sorted(strangers), UNRELATED_CONTROLS):
        rows.append(("unrelated", name, strangers[name]))
    write_sheet(folder, 2, idea, load(folder / "first" / idea / "parts.json"), rows)
    return {"documents": len(rows), "added": len(added), "kept": len(set(first) - set(added))}


def score(args: argparse.Namespace) -> dict[str, Any]:
    folder: Path = args.dir
    ideas = tested(args)
    usable = nothing_lost = cheap = True
    held = returned = newly = lost = rose = fell = 0
    on_topic: dict[str, bool] = {}  # each distinct added work once, over the ideas
    gold_right = strangers_right = 0
    per_idea: dict[str, Any] = {}
    for idea in ideas:
        record = load(folder / "paid" / idea / "record.json")
        usage = load(folder / "paid" / idea / "usage.json")
        first, after = (documents(result_of(folder, s, idea)) for s in ("first", "paid"))
        one, two = read_marks(folder, 1, idea), read_marks(folder, 2, idea)
        before, now = best_levels(two, first), best_levels(two, after)  # the second reading only
        gold = set(gold_of(args.gold, idea)[1])

        accepted = bool(record["targets"]) and usage["calls"] <= 2
        usable &= accepted
        good = sum(len(t["queries"]) + len(t["field_terms"]) for t in record["targets"])
        bad = sum(d["reason"] != "UNKNOWN_FEATURE" for d in record["dropped"])
        held, returned = held + good, returned + good + bad
        kept_gold = gold & set(first)
        whole = record["documents_after"] >= record["documents_before"] and kept_gold <= set(after)
        nothing_lost &= whole
        covered, covered_after = full(before), full(now)
        parts = [row[0] for row in load(folder / "first" / idea / "parts.json")]
        rose += sum(RANK[now.get(p)] > RANK[before.get(p)] for p in parts)
        fell += sum(RANK[now.get(p)] < RANK[before.get(p)] for p in parts)
        newly, lost = newly + len(covered_after - covered), lost + len(covered - covered_after)
        added = added_by_round(folder, idea)
        for n in added:
            on_topic[n] = on_topic.get(n, False) or bool(two[n][1])
        gold_right += sum(w.startswith("gold") and bool(m) for w, m in two.values())
        strangers_right += sum(w == "unrelated" and not m for w, m in two.values())
        # A call without a usage row has an unknown price, and so does not pass.
        known = [r for r in usage["rows"] if r.get("output_tokens") is not None]
        dollars = (
            sum(r["input_tokens"] * PRICE_IN + r["output_tokens"] * PRICE_OUT for r in known) / 1e6
        )
        cheap &= len(known) == usage["calls"] and dollars <= MAX_IDEA_USD
        per_idea[idea] = {
            "status": record["status"],
            "reason": record["reason"],
            "calls": usage["calls"],
            "dollars": round(dollars, 4),
            "queries": len(record["queries"]),
            "documents_before_after": [record["documents_before"], record["documents_after"]],
            "parts": len(parts),
            "covered_before_after": [len(covered), len(covered_after)],
            "covered_at_main_or_full_before_after": [len(before), len(now)],
            "documents_the_two_readings_mark_differently_at_full": sum(
                full(marks) != full(two[n][1]) for n, (_, marks) in one.items()
            ),
            "gold_kept_before_after": [len(kept_gold), len(gold & set(after))],
            "added": len(added),
            "set_aside": len(record["set_aside_sources"]),
        }
    need_gold, need_strangers = CONTROLS_NEEDED[len(ideas)]
    valid = gold_right >= need_gold and strangers_right >= need_strangers
    covers = {"a new full matches": newly >= NEW_FULL, "b best levels rose": rose >= RISES}
    added_total, added_on_topic = len(on_topic), sum(on_topic.values())
    results = {
        "1 the answer is usable": usable,
        "2 the items hold": returned > 0 and held >= 0.8 * returned,
        "3 nothing is lost": nothing_lost,
        "4 it covers more (deciding)": (fell == 0 and any(covers.values())) if valid else None,
        "5 it is on topic": (added_total > 0 and 2 * added_on_topic >= added_total)
        if valid
        else None,
        "6 it is cheap": cheap,
    }
    return {
        "marks": results,
        "passes": all(v is True for v in results.values()),
        "readings_count": valid,
        "controls": {"gold": gold_right, "unrelated": strangers_right},
        "items_held_of_returned": [held, returned],
        "mark_4_by": covers if valid else None,
        "parts_newly_covered_and_lost": [newly, lost],
        "parts_whose_best_level_rose_and_fell": [rose, fell],
        "added_on_topic_of_added": [added_on_topic, added_total],
        "ideas": per_idea,
    }


# --- commands ----------------------------------------------------------------------------


def parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("step", choices=("first", "status", "record", "paid", "second", "score"))
    private = ROOT / ".novelty-harness"
    parser.add_argument("--dir", type=Path, required=True, help="inside .novelty-harness/yardstick")
    parser.add_argument("--gold", type=Path, help="the folder with GOLD.json and the exclusions")
    parser.add_argument("--labels", type=Path, default=private / "yardstick/labels-mac.json")
    parser.add_argument("--labels-sha256")
    parser.add_argument("--ideas", nargs="+", choices=(*IDEAS, *SPARES), default=list(IDEAS))
    parser.add_argument("--config", type=Path, default=private / "alpha-private/alpha.env")
    parser.add_argument("--jobs-dir", type=Path, default=private / "alpha-private/data/jobs")
    parser.add_argument("--evidence-root", type=Path, default=private / "alpha-evidence")
    parser.add_argument("--approval-record", type=Path)
    parser.add_argument("--probe-permission")
    parser.add_argument("--overall-cap", type=int, default=live_smoke.OVERALL_CALL_CAP)
    parser.add_argument("--deadline-seconds", type=int, default=live_smoke.MIN_DEADLINE_SECONDS)
    parser.add_argument("--i-approve-paid-probe", action="store_true")
    args = parser.parse_args(argv)
    args.assumed_input_tokens_per_call = probe.DEFAULT_ASSUMED_INPUT_TOKENS  # the gate's floor
    yardstick = private / "yardstick"
    if (  # it holds the ideas' own words: no way out of the ignored folder, by link or path
        private.is_symlink()
        or yardstick.is_symlink()
        or yardstick.resolve() not in args.dir.resolve().parents
    ):
        parser.error("--dir must lie inside this repository's .novelty-harness/yardstick")
    if args.step != "status" and args.gold is None:
        parser.error("--gold is required")
    if args.step == "first" and args.labels_sha256 is None:
        parser.error("--labels-sha256 is required")
    if args.step in {"record", "paid"} and args.probe_permission is None:
        parser.error("--probe-permission is required")
    return args


def run(args: argparse.Namespace) -> Any:
    if args.step == "first":
        return {i: asyncio.run(first_round(args, i, None)) for i in dict.fromkeys(args.ideas)}
    if args.step == "status":
        kept, missing = chosen(args.dir)
        return {"ideas_with_an_open_part": kept, "run_first_and_read": missing}
    if args.step == "record":
        with httpx.Client(timeout=30, follow_redirects=True) as client:
            return approval_template(args, client)
    if args.step == "paid":
        return paid(args)
    if args.step == "second":
        ideas = tested(args)
        todo = [i for i in ideas if not (args.dir / "key" / f"2-{i}.json").exists()]
        with httpx.Client(timeout=30, follow_redirects=True) as client:
            return {i: second_sheet(args, i, ideas, client) for i in todo}
    return score(args)


def main(argv: Sequence[str] | None = None) -> int:
    try:
        outcome = run(parse(argv))
    except (Refused, probe.ProbeRefused) as error:
        print(f"REFUSED: {error}")
        return 2
    except Exception as error:  # noqa: BLE001 - its text could quote an idea or a source
        print(f"STOPPED: {type(error).__name__}")
        return 1
    print(json.dumps(outcome, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
