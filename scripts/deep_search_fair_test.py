"""Deep search against today's search on five other ideas. Marks, arms and numbers are frozen
in docs/evaluation/deep-search-fair-test.md; this script only applies them. OpenAlex only, no
model call.

    python scripts/deep_search_fair_test.py STEP --labels L --labels-sha256 H --gold G \
        --queries Q --out O [--k K] [--credentials F]

L  the second labeller's parts (fixed by its hash), G the folder with GOLD.json and the
exclude files; only read. Q  the queries: {"D01": {"P1": [four texts], ...}, ...}, in the order
own wording, synonyms, function, mechanism. null is a place that stays empty in both arms.
O  a folder inside a ``.novelty-harness/yardstick`` (ignored by git). F  as in
deep_search_measures.py.

The steps, in this order:
    sheets   one file an idea for the fresh reader who writes the queries: the planner's own
             instructions and that idea's parts, nothing else. Needs no Q
    check    which queries the run's own checks refuse, by idea, part and place; exit 3 if any
    fix      fixes all inputs and k by a hash, before the first search
    fetch    the only step that sends. Every answer is saved and never fetched twice; exit 3
             when something is left, and then it goes on from there when it is run again
    measure  both arms from the saved answers alone, and the marks; exit 3 without an answer

It prints ids and counts only: no title, no query, no statement, no key.

Today's arm is the run's own search code, so the code here must be that of TODAY. It gets each
answer as the first results of the same large page that deep search reads. What was not saved
for deep search (a search by meaning of its own, a citation step) is sent by ``fetch`` as the
run asks for it: the arm is played from saved answers until it asks for one that is missing,
that one is fetched, and it is played again from the start.

What it leaves to people: that the free measures passed their stop rule and that K is what
the first-k rule gave; that one folder O is used from start to end; the blind reading of the
page, for which it writes no sheet. The split of the gains by meaning and by depth is read
from ``best_place``. With a key, each turn of ``fetch`` looks up one known work twice more
(free), to see that the key counts. The two scripts it reuses are pinned: a change in one after
``fix`` is refused. This one may be repaired, but ``measure`` then says so, and nothing counts
as passed before somebody has ruled.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import itertools
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "src")):
    if place not in sys.path:
        sys.path.insert(0, place)

from novelty_harness.application.evidence_phase5 import Phase5EvidenceComponents  # noqa: E402
from novelty_harness.application.research_phase4 import Phase4ResearchComponents  # noqa: E402
from novelty_harness.domain.assessment import (  # noqa: E402
    AssessmentRecord,
    AssessmentRequest,
)
from novelty_harness.domain.enums import EvidenceFamily  # noqa: E402
from novelty_harness.domain.idea import ArtifactProvenance  # noqa: E402
from novelty_harness.domain.mcu import MCU, MCUFeature  # noqa: E402
from novelty_harness.evidence.phase6_pipeline import (  # noqa: E402
    UNIT_RRF_V1,
    select_candidate_sources,
)
from novelty_harness.providers.http import HTTPRuntime  # noqa: E402
from novelty_harness.providers.openalex_semantic import OpenAlexRetrievalProvider  # noqa: E402
from novelty_harness.providers.registry import ProviderRegistry  # noqa: E402
from novelty_harness.research.adaptive.scheduling import UNIT_ROUND_ROBIN_V2  # noqa: E402
from novelty_harness.research.adaptive.stopping import StoppingPolicy  # noqa: E402
from novelty_harness.research.coverage import CoveragePolicy  # noqa: E402
from novelty_harness.research.critique import bind_review  # noqa: E402
from novelty_harness.research.models import (  # noqa: E402
    EvidenceFamilyAssessment,
    FamilyApplicability,
    ResearchPlan,
    SearchIntent,
    SearchPlanReview,
)
from novelty_harness.research.prompts import STRATEGIST_BATCH_V4  # noqa: E402
from novelty_harness.research.provider_queries import (  # noqa: E402
    PROVIDER_QUERY_CONTRACT,
    compile_intent,
)
from novelty_harness.research.query_taxonomy import QueryFamily  # noqa: E402
from novelty_harness.research.source_guard import (  # noqa: E402
    SourceGuard,
    normalize_source_id,
    parse_exclusions,
)
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter  # noqa: E402
from novelty_harness.runtime.config.models import BudgetLimits  # noqa: E402
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink  # noqa: E402
from novelty_harness.web.assessment import MetadataOnlyResolver  # noqa: E402
from scripts import deep_search_first_k as first_k  # noqa: E402
from scripts import deep_search_measures as base  # noqa: E402

# The main whose search code is today's arm. Another main needs a new commit, before the
# first search.
TODAY = "d6d6f61c"
IDEAS = ("D01", "D02", "D03", "D05", "D08")
KNOWN_WORKS, PARTS = 26, 5
KINDS = (
    ("own wording", QueryFamily.DIRECT_CANONICAL),
    ("synonyms", QueryFamily.SYNONYM_ACRONYM),
    ("function", QueryFamily.FUNCTIONAL),
    ("mechanism", QueryFamily.MECHANISM),
)
PAGE_FLOOR = 3
LIMITS = BudgetLimits(
    max_provider_calls=base.MAX_REQUESTS,
    max_retrieved_documents=base.MAX_KEPT,
    max_deep_search_rounds=1,
    max_full_text_fetches=0,
    max_elapsed_seconds=1800,
)
PASS_MORE, FAILED_BELOW, LEAST_POSSIBLE = 4, 2, 12  # mark 1
MAY_LOSE = 1  # condition B2
LOOKUP, MEANING, WORDS, PAGE_CHECK, OWN = (
    "lookup",
    "by meaning",
    "by words",
    "page check",
    "today's arm",
)
START = datetime(2027, 1, 1, tzinfo=UTC)  # the arm's clock: no answer depends on the hour
RULING = "WAITS FOR A RULING"  # this script was changed after the inputs were fixed
Refused = base.Refused


# --- inputs --------------------------------------------------------------------------


def parts_of(labels: Path, digest: str) -> dict[str, list[tuple[str, str, str]]]:
    """Each idea's (part, name, statement) as the second labeller wrote them."""
    try:
        data = labels.read_bytes()
    except OSError as error:
        raise Refused(f"the labels file: {type(error).__name__}") from None
    if hashlib.sha256(data).hexdigest() != digest:
        raise Refused("the labels file is not the one named by --labels-sha256")
    rows: Any = json.loads(data)
    rows = rows.get("ideas", rows) if isinstance(rows, dict) else rows
    if isinstance(rows, list):
        rows = {str(row.get("idea") or row.get("id")): row for row in rows}
    found = {
        idea: [
            (f"P{n}", " ".join(str(r["name"]).split()), " ".join(str(r["statement"]).split()))
            for n, r in enumerate((rows.get(idea) or {}).get("parts") or (), 1)
        ]
        for idea in IDEAS
    }
    for idea, parts in found.items():
        if len(parts) != PARTS:
            raise Refused(f"{idea}: {len(parts)} parts in the labels file, not {PARTS}")
    return found


Queries = dict[str, dict[str, list[str | None]]]


def queries_of(path: Path, parts: dict[str, list[tuple[str, str, str]]]) -> Queries:
    rows = base.load(path)
    for idea, its in parts.items():
        names = [p for p, _, _ in its]
        written = rows.get(idea) if isinstance(rows, dict) else None
        if not isinstance(written, dict) or sorted(written) != names:
            raise Refused(f"{idea}: the queries do not name its parts {names[0]} to {names[-1]}")
        for name, texts in written.items():
            if (
                not isinstance(texts, list)
                or len(texts) != len(KINDS)
                or not all(t is None or (isinstance(t, str) and t.strip()) for t in texts)
            ):
                raise Refused(f"{idea} {name}: not {len(KINDS)} queries or empty places")
    return {i: {p: rows[i][p] for p, _, _ in its} for i, its in parts.items()}


def ideas_of(
    gold: Path, parts: dict[str, list[tuple[str, str, str]]], queries: Queries
) -> list[base.Idea]:
    """As the first measures know an idea. An empty place stays one: in turn, its part is
    passed over."""
    listed = {row["idea"]: row for row in base.load(gold / "GOLD.json")["ideas"]}
    ideas: list[base.Idea] = []
    for name, its in parts.items():
        row = listed.get(name)
        if row is None:
            raise Refused(f"no row for {name} in GOLD.json")
        cutoff = date.fromisoformat(row["cutoff"])
        try:
            excluded = parse_exclusions((gold / f"exclude-{name}.txt").read_text("utf-8"))
        except OSError as error:
            raise Refused(f"exclude-{name}.txt: {type(error).__name__}") from None
        known = dict.fromkeys(normalize_source_id(s) for s in row["sources"])
        sources = tuple(known)  # an excluded one stays among them and is listed as lost
        if any(not s.startswith("w") or not s[1:].isdecimal() for s in sources):
            raise Refused(f"{name}: a known work is not given by its OpenAlex id")
        texts: dict[str, str] = {}
        rows: list[base.Part] = []
        for part, label, statement in its:
            planned = [None if t is None else base.keyword(t, cutoff) for t in queries[name][part]]
            texts |= {q.name: dict(q.params)["search"] for q in planned if q is not None}
            rows.append(
                base.Part(
                    part,
                    f"{label} {statement}",
                    base.meaning(statement, cutoff),
                    tuple(planned),  # type: ignore[arg-type]
                    (),
                )
            )
        ideas.append(
            base.Idea(name, cutoff, excluded, sources, tuple(rows), texts, frozenset[str]())
        )
    if (found := sum(len(i.gold) for i in ideas)) != KNOWN_WORKS:
        raise Refused(f"{found} known works, not the {KNOWN_WORKS} the marks are for")
    return ideas


def same_code() -> None:
    """Today's arm is the code beside this script, so that must be the named main's."""
    found = subprocess.run(
        ["git", "status", "--porcelain", "--", "src"], cwd=ROOT, capture_output=True, text=True
    )
    same = subprocess.run(["git", "diff", "--quiet", TODAY, "HEAD", "--", "src"], cwd=ROOT)
    if found.returncode or found.stdout.strip() or same.returncode:
        raise Refused(f"the code in src is not that of {TODAY}")


def scripts() -> dict[str, str]:
    files = (Path(m.__file__ or "") for m in (base, first_k, sys.modules[__name__]))
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}


def changed(at_fix: dict[str, Any]) -> list[str]:
    return [name for name, digest in scripts().items() if at_fix["scripts"].get(name) != digest]


@dataclass(frozen=True)
class Inputs:
    out: Path
    ideas: list[base.Idea]
    parts: dict[str, list[tuple[str, str, str]]]
    queries: Queries
    digest: str


def inputs(args: argparse.Namespace) -> Inputs:
    out = base.private_folder(args.out)
    parts = parts_of(args.labels, args.labels_sha256)
    queries = queries_of(args.queries, parts)
    ideas = ideas_of(args.gold, parts, queries)
    rows = [
        TODAY,
        parts,
        queries,
        [[i.name, i.cutoff.isoformat(), sorted(i.excluded), i.gold] for i in ideas],
    ]
    digest = hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()
    return Inputs(out, ideas, parts, queries, digest)


def fixed(args: argparse.Namespace) -> tuple[Inputs, int]:
    """The inputs, if they are those ``fix`` saw, and k."""
    same_code()
    found = inputs(args)
    path = found.out / "inputs.json"
    if not path.exists():
        raise Refused("nothing is fixed yet: run the step fix first")
    row = base.load(path)
    if row.get("sha256") != found.digest:
        raise Refused("the parts, the queries or the known works changed since they were fixed")
    if set(changed(row)) - {Path(__file__).name}:
        raise Refused("a pinned script changed since the inputs were fixed")
    return found, row["k"]


# --- before the first search -------------------------------------------------------------


def sheets(args: argparse.Namespace) -> dict[str, Any]:
    out = base.private_folder(args.out)
    parts = parts_of(args.labels, args.labels_sha256)
    for idea, its in parts.items():
        sheet = {
            "instructions": STRATEGIST_BATCH_V4,  # with the query contract
            "what_to_write": "For papers only: four queries for each part, in this order: "
            + ", ".join(kind for kind, _ in KINDS)
            + ". There is no idea block: for the term that ties a query to the idea, use the "
            "other parts" + '. Answer with {"P1": [four texts], "P2": ...} and nothing else.',
            "parts": [{"part": p, "name": n, "statement": s} for p, n, s in its],
        }
        text = json.dumps(sheet, indent=1, ensure_ascii=False)
        base.write(out / "for-the-reader" / f"{idea}.json", text.encode())
    return {"sheets": len(parts)}


def intent(idea: base.Idea, part: str, place: int, text: str) -> SearchIntent:
    return SearchIntent(
        query_id=f"qry_{idea.name}_{part}_{place + 1}",
        mcu_id=f"mcu_{idea.name}_{part}",
        evidence_family=EvidenceFamily.SCHOLARLY,
        query_family=KINDS[place][1],
        text=text,
        rationale="Written by the test's reader",
        concepts=(text,),
    )


def check(args: argparse.Namespace) -> dict[str, Any]:
    """What the run would refuse: its query contract, its OpenAlex compiler, and a query twice
    in one part, which would leave deep search one fewer than today's arm."""
    found = inputs(args)
    compiler = OpenAlexRetrievalProvider.compiler
    refused: dict[str, str] = {}
    for idea in found.ideas:
        for part, texts in found.queries[idea.name].items():
            seen: set[str] = set()
            for place, text in enumerate(texts):
                if text is None:
                    continue
                written = intent(idea, part, place, text)
                why = PROVIDER_QUERY_CONTRACT.violation(written)
                if why is None and " ".join(text.casefold().split()) in seen:
                    why = "the same query twice in this part"
                if why is None:
                    try:
                        compile_intent(compiler, written, as_of=idea.cutoff)
                    except Exception as error:  # noqa: BLE001 - its text could quote the query
                        why = type(error).__name__
                if why is not None:
                    refused[f"{idea.name} {part} {place + 1}"] = why
                seen.add(" ".join(text.casefold().split()))
    texts = [t for rows in found.queries.values() for its in rows.values() for t in its]
    return {"queries": len(texts), "empty_places": texts.count(None), "refused": refused}


def fix(args: argparse.Namespace) -> dict[str, Any]:
    same_code()
    if args.k is None:
        raise Refused("fix needs --k, the number the first-k rule gives")
    if check(args)["refused"]:
        raise Refused("the run's own checks refuse a query: see the step check")
    found = inputs(args)
    path = found.out / "inputs.json"
    row = {"sha256": found.digest, "k": args.k, "today": TODAY, "scripts": scripts()}
    if not path.exists():
        if (found.out / "answers").exists():
            raise Refused("answers stand here already, without fixed inputs")
        base.write(path, json.dumps(row).encode())
    elif (before := base.load(path)) != row:
        if changed(before):
            raise Refused("the inputs are fixed already, by another version of the scripts")
        raise Refused("other inputs or another k are fixed already")
    return row


# --- today's arm -------------------------------------------------------------------------


def small_page(request: base.Request, size: int) -> base.Request:
    """A search by words in the run's own form."""
    sent = {**dict(request.params), "per_page": str(size), "cursor": "*"}
    return as_sent("", sent)


def as_sent(path: str, params: dict[str, str]) -> base.Request:
    return base.Request(path, tuple(sorted(params.items())))


@dataclass
class Saved(httpx.AsyncBaseTransport):
    """OpenAlex as far as it is saved. The first request without an answer is kept in
    ``missing``; what is played after it is worth nothing."""

    out: Path
    large: dict[tuple[str, str], base.Request]  # (text, filter) of the searches by words
    own: bool  # the arm's own requests, because the large pages do not fit
    missing: base.Request | None = None
    asked: int = 0
    not_from_the_large: int = 0
    rows: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.asked += 1
        if request.url.host != "api.openalex.org":
            raise Refused("today's arm asked another source")
        params = dict(request.url.params)
        path = request.url.path.removeprefix("/works")
        large = self.large.get((params.get("search", ""), params.get("filter", "")))
        if large is not None and not path and not self.own:
            answer = self.part_of(base.saved(self.out, large), params)
        else:
            self.not_from_the_large += 1
            wanted = as_sent(path, params)
            answer = base.saved(self.out, wanted)
            if answer is None:
                self.missing = self.missing or wanted
                return httpx.Response(400, json={})
        if "missing" in answer:
            return httpx.Response(404, json={})
        for row in answer["results"] if "results" in answer else [answer]:
            self.rows.setdefault(normalize_source_id(row["id"]), row)
        return httpx.Response(200, json=answer)

    def part_of(self, answer: Any, params: dict[str, str]) -> dict[str, Any]:
        """The page the run asked for, cut out of the large one. Its cursor is the place
        where the next page starts."""
        if answer is None:
            raise Refused("today's arm was played before the large pages were saved")
        cursor = params["cursor"]
        start = 0 if cursor == "*" else int(cursor)
        end = start + int(params["per_page"])
        rows, count = answer["results"], answer["meta"]["count"]
        if end > base.DEPTH:
            raise Refused("today's arm read past the large page")
        more = str(end) if end < min(count, len(rows)) else None
        return {"meta": {**answer["meta"], "next_cursor": more}, "results": rows[start:end]}


def plan_of(
    idea: base.Idea, parts: Sequence[tuple[str, str, str]], queries: dict[str, list[str | None]]
) -> tuple[tuple[MCU, ...], ResearchPlan]:
    source = ArtifactProvenance(
        kind="implemented",
        component="deep-search-fair-test",
        detail="Second labeller's part, taken as written",
    )
    mcus = tuple(
        MCU(
            mcu_id=f"mcu_{idea.name}_{part}",
            label=name,
            statement=statement,
            features=(MCUFeature(feature_id=f"{part}_F1", concept=statement),),
            provenance=source,
        )
        for part, name, statement in parts
    )
    plan = ResearchPlan(
        assessment_id=f"asm_fairtest_{idea.name}",
        as_of=idea.cutoff,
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
            intent(idea, part, place, text)
            for part, _, _ in parts
            for place, text in enumerate(queries[part])
            if text is not None
        ),
    )
    review = SearchPlanReview(
        review_id=f"review_fairtest_{idea.name}",
        plan_hash=plan.content_hash(),
        status="PASS",
        issues=(),
        critic_prompt_version="scripted-test-plan",
    )
    return mcus, bind_review(plan, review)


@dataclass(frozen=True)
class Arm:
    kept: list[base.Work]
    best: dict[str, list[base.Work]]  # a part's three compared documents
    requests: int


async def no_wait(_seconds: float) -> None:
    return None


async def play(found: Inputs, idea: base.Idea, server: Saved) -> Arm | None:
    """The run's search, its evidence step and its choice of three, from saved answers.
    None when an answer is missing."""
    mcus, plan = plan_of(idea, found.parts[idea.name], found.queries[idea.name])
    assessment = AssessmentRecord(
        assessment_id=plan.assessment_id,
        request=AssessmentRequest(
            idea_id=f"idea_{idea.name}", input_text="yardstick " + idea.name, as_of=idea.cutoff
        ),
        created_at=START,
        updated_at=START,
    )
    ticks = itertools.count()
    with tempfile.TemporaryDirectory(dir=found.out) as scratch:
        writer = RunArtifactWriter(Path(scratch) / "runs")
        async with httpx.AsyncClient(transport=server) as client:
            search = OpenAlexRetrievalProvider(
                HTTPRuntime(
                    client,
                    sleeper=no_wait,
                    clock=lambda: START + timedelta(milliseconds=next(ticks)),
                )
            )
            guard = Path(scratch) / "guard.jsonl"
            search.set_source_guard(
                SourceGuard(cutoff=idea.cutoff, excluded=idea.excluded, record=guard)
            )
            registry = ProviderRegistry()
            registry.register(search, search.descriptor, compiler=search.compiler)
            components = Phase4ResearchComponents(
                registry,
                CoveragePolicy.standard(),
                LIMITS,
                StoppingPolicy(
                    min_providers=2, min_mechanisms=2, convergence_rounds=2, max_new_candidates=0
                ),
                initial_scheduling=UNIT_ROUND_ROBIN_V2,
                initial_page_floor=PAGE_FLOOR,
            )
            try:
                research = await components.execute(
                    assessment=assessment,
                    mcus=mcus,
                    plan=plan,
                    trace_sink=InMemoryTraceSink(),
                    writer=writer,
                    clock=lambda: START,
                )
            except Exception:
                if server.missing is not None:
                    return None
                raise
        if server.missing is not None:
            return None
        evidence = await Phase5EvidenceComponents().execute(
            assessment=assessment,
            research=research,
            resolver=MetadataOnlyResolver(),
            writer=writer,
            trace_sink=InMemoryTraceSink(),
            clock=lambda: START,
        )
    passages: dict[str, tuple[Any, ...]] = {}
    for passage in evidence.passages:
        passages[passage.source_id] = (*passages.get(passage.source_id, ()), passage)

    def works(names: Iterator[str]) -> list[base.Work]:
        return [base.work_of(server.rows[n], idea) for n in dict.fromkeys(names)]

    def of(source: Any) -> str:
        """The source's OpenAlex id, by the candidate it was made from."""
        return next(
            name
            for path in source.discovery_paths
            if (name := normalize_source_id(path.provider_source_id)) in server.rows
        )

    best = {
        part.name: works(
            of(s)
            for s in select_candidate_sources(
                target_id=mcu.mcu_id,
                member_ids=(mcu.mcu_id,),
                sources=evidence.sources,
                passages_by_source=passages,
                max_sources=base.COMPARED,
                rule=UNIT_RRF_V1,
            ).selected
        )
        for part, mcu in zip(idea.parts, mcus, strict=True)
    }
    kept = works(
        normalize_source_id(c.source.provider_source_id)
        for batch in research.batches
        for c in batch.candidates
    )
    if research.budget_usage.provider_calls != server.asked:
        raise Refused(f"{idea.name}: the arm's own count of its requests is another")
    return Arm(kept, best, server.asked)


def server_for(found: Inputs, idea: base.Idea, *, own: bool) -> Saved:
    large = {
        (dict(q.params)["search"], dict(q.params)["filter"]): q
        for part in idea.parts
        for q in part.planned
        if q is not None  # pyright: ignore[reportUnnecessaryComparison]
    }
    return Saved(found.out, large, own)


# --- fetch -----------------------------------------------------------------------------


def checked_queries(ideas: Sequence[base.Idea]) -> dict[str, base.Request]:
    """One query an idea: the one whose text has the smallest sha256."""

    def digest(request: base.Request) -> str:
        return hashlib.sha256(dict(request.params)["search"].encode()).hexdigest()

    return {i.name: min((q for p in i.parts for q in p.planned if q), key=digest) for i in ideas}


def needed(ideas: Sequence[base.Idea]) -> dict[base.Request, str]:
    parts = [p for i in ideas for p in i.parts]
    rows = [(base.lookup(s), LOOKUP) for i in ideas for s in i.gold]
    rows += [(p.meaning, MEANING) for p in parts]
    rows += [(q, WORDS) for p in parts for q in p.planned if q]
    rows += [(small_page(q, PAGE_FLOOR), PAGE_CHECK) for q in checked_queries(ideas).values()]
    kinds: dict[base.Request, str] = {}
    for request, kind in rows:
        kinds.setdefault(request, kind)
    return kinds


def pages_differ(found: Inputs) -> list[str] | None:
    """The ideas whose small page is not the start of the large one; None before all ten
    pages are saved."""
    other: list[str] = []
    for name, query in checked_queries(found.ideas).items():
        pages = base.saved(found.out, small_page(query, PAGE_FLOOR)), base.saved(found.out, query)
        if None in pages:
            return None
        small, large = ([row["id"] for row in page["results"]] for page in pages)
        if small != large[:PAGE_FLOOR]:
            other.append(name)
    return other


@contextlib.contextmanager
def sending(found: Inputs, wanted: dict[base.Request, str]) -> Iterator[None]:
    """The fetch of the first measures, unchanged, for this test's requests."""
    before = base.read_ideas, base.needed
    base.read_ideas = lambda *_args, **_kwargs: found.ideas
    base.needed = lambda _ideas: wanted
    try:
        yield
    finally:
        base.read_ideas, base.needed = before


def fetch(
    args: argparse.Namespace,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    found, _ = fixed(args)
    first = needed(found.ideas)
    with sending(found, first):
        said = base.fetch(args, transport=transport, sleep=sleep)
    if said["left"]:
        return said
    own = bool(pages_differ(found))
    sent: dict[str, int] = {}
    for idea in found.ideas:
        # Each turn sends one request the arm has not had yet, and it has 24 at most.
        for _ in range(base.MAX_REQUESTS + 1):
            server = server_for(found, idea, own=own)
            asyncio.run(play(found, idea, server))
            if server.missing is None:
                break
            with sending(found, {server.missing: OWN}):
                turn = base.fetch(args, transport=transport, sleep=sleep)
            if turn["left"]:
                return {**said, "sent_for_todays_arm": sent, **turn}
            sent[idea.name] = sent.get(idea.name, 0) + 1
        else:
            raise Refused(f"{idea.name}: today's arm asks for more than it may send")
    return {**said, "small_pages_differ": pages_differ(found), "sent_for_todays_arm": sent}


# --- measure ----------------------------------------------------------------------------


def deep_arm(found: Inputs, idea: base.Idea, k: int | None) -> Arm:
    """``k`` None: the 24 requests of the fair test; else one by meaning and the first k."""
    if k is None:
        chosen = base.in_turn(idea, with_meaning=True)
    else:
        chosen = {p.name: [p.meaning, *(q for q in p.planned[:k] if q)] for p in idea.parts}
    lists = {r: base.results(found.out, r, idea) for rows in chosen.values() for r in rows}
    orders = {p.name: base.orders_of(p, [lists[r] for r in chosen[p.name]])[0] for p in idea.parts}
    kept = base.keep(list(orders.values()))
    there = {w.id for w in kept}
    best = {
        name: [w for w in rows if w.id in there and w.has_text][: base.COMPARED]
        for name, rows in orders.items()
    }
    return Arm(kept, best, len(lists))


def known_of(found: Inputs, idea: base.Idea) -> tuple[Callable[..., list[str]], dict[str, str]]:
    """What finds the known works among some works, and why a known one cannot be kept."""
    names, lost = {s: {s} for s in idea.gold}, dict[str, str]()
    for s in idea.gold:
        page = base.saved(found.out, base.lookup(s))
        if "missing" in page:
            lost[s] = "NOT_HELD"
            continue
        work = base.work_of(page, idea)
        names[s] |= work.names
        if work.refused is not None or not work.has_text:
            lost[s] = work.refused or "NO_ABSTRACT"
    # Two listed works that are one by now count once, under the first.
    for _ in idea.gold:
        names = {s: set().union(*(n for n in names.values() if n & names[s])) for s in idea.gold}
    same = {s: next(t for t in idea.gold if names[t] & names[s]) for s in idea.gold}

    def hit(works: Sequence[base.Work]) -> list[str]:
        there = base.names_of(w for w in works if w.has_text)
        return sorted({same[s] for s in idea.gold if names[s] & there})

    return hit, lost | {s: "SAME_AS_" + t for s, t in same.items() if s != t}


def arms(found: Inputs) -> dict[str, Any]:
    """Both arms and the first k searches of every idea: ids in order, and counts."""
    own = bool(pages_differ(found))
    rows: dict[str, Any] = {}
    for idea in found.ideas:
        hit, lost = known_of(found, idea)
        server = server_for(found, idea, own=own)
        today = asyncio.run(play(found, idea, server))
        if today is None:
            raise Refused(f"{idea.name}: an answer that today's arm needs is missing; run fetch")

        def said(arm: Arm, hit: Callable[..., list[str]] = hit) -> dict[str, Any]:
            compared = [w for works in arm.best.values() for w in works]
            return {
                "documents": [w.id for w in arm.kept],
                "compared": {p: [w.id for w in works] for p, works in arm.best.items()},
                "known_kept": hit(arm.kept),
                "known_compared": hit(compared),
                "requests": arm.requests,
                "not_allowed": sorted(w.id for w in arm.kept if w.refused is not None),
            }

        places = {
            kind: [base.results(found.out, r, idea) for r in dict.fromkeys(requests)]
            for kind, requests in (
                (MEANING, [p.meaning for p in idea.parts]),
                (WORDS, [q for p in idea.parts for q in p.planned if q]),
            )
        }
        rows[idea.name] = {
            "today": {**said(today), "answers_not_from_a_large_page": server.not_from_the_large},
            "deep": said(deep_arm(found, idea, None)),
            "k": {str(k): said(deep_arm(found, idea, k)) for k in range(first_k.MOST + 1)},
            "cannot_be_kept": lost,
            "best_place": {
                s: {
                    kind: min(
                        (n for works in lists for n, w in enumerate(works, 1) if s in hit([w])),
                        default=None,
                    )
                    for kind, lists in places.items()
                }
                for s in idea.gold
            },
        }
    return rows


def mark_1(today: Sequence[int], deep: Sequence[int], possible: int) -> str:
    more = sum(deep) - sum(today)
    if possible < LEAST_POSSIBLE:
        return "CANNOT TELL"
    if more < FAILED_BELOW:
        return "FAILED"
    worse = any(d < t for t, d in zip(today, deep, strict=True))
    return "PASS" if more >= PASS_MORE and not worse else "CANNOT TELL"


def condition_b2(kept: Sequence[Sequence[int]], today: Sequence[int], k: int) -> str:
    """``kept``: for each k, each idea's known works."""
    if k == first_k.MOST:
        return "SAYS NOTHING"  # k is compared with itself
    if sum(kept[first_k.MOST]) - sum(kept[k]) > MAY_LOSE:
        return "FAILS"
    worse = any(a < b for a, b in zip(kept[k], today, strict=True))
    return "CANNOT TELL" if worse else "HOLDS"


def again(args: argparse.Namespace) -> Any:
    """Both arms in another process, where Python orders every set in another way."""
    own = os.environ.get("PYTHONHASHSEED", "")
    command = [sys.executable, str(Path(__file__).resolve()), "arms"]
    for name in ("labels", "labels_sha256", "gold", "queries", "out"):
        command += ["--" + name.replace("_", "-"), str(getattr(args, name))]
    done = subprocess.run(
        command,
        env={**os.environ, "PYTHONHASHSEED": "1" if own != "1" else "2"},
        capture_output=True,
        text=True,
    )
    if done.returncode:
        raise Refused("the second run of both arms did not end")
    return json.loads(done.stdout)


def measure(
    args: argparse.Namespace, *, second: Callable[[argparse.Namespace], Any] | None = None
) -> dict[str, Any]:
    found, k = fixed(args)
    missing = sum(base.saved(found.out, r) is None for r in needed(found.ideas))
    if missing:
        return {"answers_missing": missing, "mark_1": None}
    started = time.perf_counter()
    for idea in found.ideas:
        deep_arm(found, idea, None)
    seconds = time.perf_counter() - started
    rows = arms(found)
    repeat = json.loads(json.dumps(rows)) == (second or again)(args)

    repaired = bool(changed(base.load(found.out / "inputs.json")))
    return {
        "today": TODAY,
        "this_script_changed_since_fix": repaired,
        "small_pages_differ": pages_differ(found),
        "ranking_seconds": round(seconds, 2),
        **verdict(
            rows, {i.name: len(i.gold) for i in found.ideas}, k=k, repeat=repeat, repaired=repaired
        ),
    }


def verdict(
    rows: dict[str, Any], listed: dict[str, int], *, k: int, repeat: bool, repaired: bool = False
) -> dict[str, Any]:
    """The marks and conditions, from what ``arms`` gives. ``listed``: known works an idea."""

    def counts(arm: str, what: str) -> list[int]:
        return [len(r[arm][what]) for r in rows.values()]

    def for_each_k(what: str) -> list[list[int]]:
        return [[len(r["k"][str(n)][what]) for r in rows.values()] for n in range(first_k.MOST + 1)]

    today, deep = counts("today", "known_kept"), counts("deep", "known_kept")
    compared = sum(counts("today", "known_compared")), sum(counts("deep", "known_compared"))
    by_k = for_each_k("known_kept")
    possible = sum(n - len(rows[name]["cannot_be_kept"]) for name, n in listed.items())
    within = all(
        r[arm]["requests"] <= base.MAX_REQUESTS
        and len(r[arm]["documents"]) <= base.MAX_KEPT
        and not r[arm]["not_allowed"]
        for r in rows.values()
        for arm in ("today", "deep")
    )
    marks = {
        "1": mark_1(today, deep, possible),
        "2": "PASS" if compared[1] >= compared[0] else "FAILED",
        "3": "PASS" if within else "FAILED",
        "4": "PASS" if repeat else "FAILED",
    }
    passed = set(marks.values()) == {"PASS"} and not repaired
    return {
        "known_works": sum(listed.values()),
        "known_works_that_can_be_kept": possible,
        "kept_today_and_deep": [sum(today), sum(deep)],
        "compared_today_and_deep": list(compared),
        "marks": marks,
        "mark_2_says_nothing": compared == (0, 0),
        "test_passed": passed,
        "B1": RULING if repaired else "HOLDS" if passed and compared[1] else "DOES NOT HOLD",
        "k": k,
        "kept_for_k_0_to_4": [sum(row) for row in by_k],
        "compared_for_k_0_to_4": [sum(row) for row in for_each_k("known_compared")],
        "B2": RULING if repaired else condition_b2(by_k, today, k),
        "B2_waits_for_a_ruling": k > 2,
        "ideas": {
            name: {
                **{arm: short(r[arm]) for arm in ("today", "deep")},
                "answers_not_from_a_large_page": r["today"]["answers_not_from_a_large_page"],
                "k": {
                    n: {**short(row), "above_the_limit": row["requests"] > base.MAX_REQUESTS}
                    for n, row in r["k"].items()
                },
                "cannot_be_kept": r["cannot_be_kept"],
                "best_place": r["best_place"],
            }
            for name, r in rows.items()
        },
    }


def short(arm: dict[str, Any]) -> dict[str, Any]:
    return {
        "known_kept": arm["known_kept"],
        "known_compared": arm["known_compared"],
        "documents": len(arm["documents"]),
        "requests": arm["requests"],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deep search against today's search")
    parser.add_argument("step", choices=("sheets", "check", "fix", "fetch", "measure", "arms"))
    for name in ("--labels", "--gold", "--out"):
        parser.add_argument(name, type=Path, required=True)
    parser.add_argument("--labels-sha256", required=True)
    parser.add_argument("--queries", type=Path)
    parser.add_argument("--k", type=int, choices=range(first_k.LEAST, first_k.MOST + 1))
    parser.add_argument("--credentials", type=Path)
    args = parser.parse_args(argv)
    steps: dict[str, Callable[[argparse.Namespace], dict[str, Any]]] = {
        "sheets": sheets,
        "check": check,
        "fix": fix,
        "fetch": fetch,
        "measure": measure,
        "arms": lambda args: arms(fixed(args)[0]),
    }
    try:
        if args.queries is None and args.step != "sheets":
            raise Refused(f"{args.step} needs --queries")
        said = steps[args.step](args)
    except Refused as error:
        print("REFUSED:", error)
        return 2
    except Exception as error:  # noqa: BLE001 - its text could quote a file
        print("FAILED:", type(error).__name__)
        return 2
    print(json.dumps(said, indent=1))
    return 3 if said.get("refused") or said.get("left") or said.get("answers_missing") else 0


if __name__ == "__main__":
    raise SystemExit(main())
