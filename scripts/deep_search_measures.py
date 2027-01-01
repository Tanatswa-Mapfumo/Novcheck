"""Free measures before deep search is built. Rules and stop rule:
docs/evaluation/deep-search-measures.md. OpenAlex only, no model call.

    python scripts/deep_search_measures.py fetch   --test-dir T --gold G --out O [--credentials F]
    python scripts/deep_search_measures.py measure --test-dir T --gold G --out O

T  the follow-up test's folder (first/, paid/); only read.
G  the folder with GOLD.json and the exclude files; only read.
O  a folder inside a ``.novelty-harness/yardstick`` (ignored by git). Every answer is saved
   there and never fetched twice. ``measure`` reads saved answers only.
F  optional: a file with one line, OPENALEX_API_KEY=..., readable by its owner alone.

``fetch`` stops at a 429 that is not a short pause, says why, and goes on from there when
it is run again: exit 0 when everything is saved, 3 when something is left. Both print ids
and counts only: no title, no query, no statement, no key.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import re
import stat
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from novelty_harness.providers.openalex import (  # noqa: E402
    MalformedAbstractIndex,
    _decode_abstract_index,
)
from novelty_harness.research.fusion.rrf import RRF_K  # noqa: E402
from novelty_harness.research.source_guard import (  # noqa: E402
    latest_publication_day,
    normalize_source_id,
    parse_exclusions,
)

IDEAS = ("D04", "D06", "D07")
API = "https://api.openalex.org/works"
MAX_REQUESTS, MAX_KEPT, COMPARED = 24, 36, 3
DEPTH, SEMANTIC_DEPTH, SEMANTIC_CHARS = 100, 50, 1500
LEAST_KEPT, KNOWN_WORKS = 4, 19  # the stop rule: 4 of the 19
PAUSE_SECONDS = 1.1  # OpenAlex allows one search by meaning a second
LONGEST_WAIT = 60.0  # a longer one means: another day
TRIES = 3
KEY_NAME = "OPENALEX_API_KEY"
FOLLOW_UP = "follow-up round"  # the one kind of answer the design does not need
_COMMON = frozenset(
    "a an and are as at be been by can do does each for from has have if in into is it its may "
    "more most no not of on one only or other over same so some such than that the their them "
    "then there these they this those through to under up use used uses using via was what "
    "when where which while who will with within without".split()
)


class Refused(RuntimeError):
    """Something is missing or not as expected; the message holds no private text."""


@dataclass(frozen=True)
class Request:
    """One request; its name is the hash of what is sent, so a changed one is a new one."""

    path: str
    params: tuple[tuple[str, str], ...] = ()

    @property
    def name(self) -> str:
        return hashlib.sha256(json.dumps([self.path, self.params]).encode()).hexdigest()


@dataclass(frozen=True)
class Part:
    name: str  # P1, P2, ...
    words: str  # its name and statement
    meaning: Request
    planned: tuple[Request, ...]  # the first round's keyword queries, in order
    later: tuple[Request, ...]  # the follow-up round's


@dataclass(frozen=True)
class Idea:
    name: str
    cutoff: date
    excluded: frozenset[str]
    gold: tuple[str, ...]
    parts: tuple[Part, ...]
    texts: dict[str, str]  # a keyword request's name and its text
    today: frozenset[str]  # the works the two rounds kept


@dataclass(frozen=True)
class Work:
    names: frozenset[str]  # its OpenAlex id and DOI
    id: str
    words: frozenset[str]  # of title and abstract
    has_text: bool
    refused: str | None  # why the source guard drops it
    links: dict[str, frozenset[str] | None]  # None: the field was not in the answer


# --- inputs --------------------------------------------------------------------------


def load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Refused(f"{path.name}: {type(error).__name__}") from None


def keyword(text: str, cutoff: date) -> Request:
    limits = (("filter", f"to_publication_date:{cutoff.isoformat()}"), ("per_page", str(DEPTH)))
    return Request("", (("search", text), *limits))


def meaning(text: str, cutoff: date) -> Request:
    text = " ".join(text.split())
    if len(text) > SEMANTIC_CHARS:
        text = text[: SEMANTIC_CHARS + 1].rsplit(" ", 1)[0][:SEMANTIC_CHARS]
    limits = (
        ("filter", f"publication_year:<{cutoff.year + 1}"),
        ("per_page", str(SEMANTIC_DEPTH)),
    )
    return Request("", (("search.semantic", text), *limits))


def lookup(source: str) -> Request:
    return Request("/" + source.upper())


def kept_by(result: Any) -> set[str]:
    rows = (c for batch in result["batches"] for c in batch["candidates"])
    return {normalize_source_id(c["source"]["provider_source_id"]) for c in rows}


def read_idea(test: Path, gold: Path, name: str) -> Idea:
    row = next((i for i in load(gold / "GOLD.json")["ideas"] if i["idea"] == name), None)
    if row is None:
        raise Refused(f"no row for {name} in GOLD.json")
    cutoff = date.fromisoformat(row["cutoff"])
    try:
        excluded = parse_exclusions((gold / f"exclude-{name}.txt").read_text(encoding="utf-8"))
    except OSError as error:
        raise Refused(f"exclude-{name}.txt: {type(error).__name__}") from None
    known = dict.fromkeys(normalize_source_id(s) for s in row["sources"])
    sources = tuple(s for s in known if s not in excluded)
    if not sources or any(re.fullmatch(r"w\d+", s) is None for s in sources):
        raise Refused(f"{name}: a known work is not given by its OpenAlex id")
    first, paid = test / "first" / name, test / "paid" / name
    texts: dict[str, str] = {}

    def of(rows: list[Any], part: str) -> tuple[Request, ...]:
        found: dict[Request, None] = {}
        for intent in rows:
            if intent["mcu_id"] == f"mcu_{name}_{part}":
                request = keyword(intent["text"], cutoff)
                texts[request.name] = intent["text"]
                found[request] = None
        return tuple(found)

    planned, later = load(first / "plan.json")["intents"], load(paid / "record.json")["queries"]
    parts = tuple(
        Part(p, f"{label} {text}", meaning(text, cutoff), of(planned, p), of(later, p))
        for p, label, text in load(first / "parts.json")
    )
    taken = sum(len(p.planned) + len(p.later) for p in parts)
    if not parts or not all(p.planned for p in parts) or taken < len(texts):
        raise Refused(f"{name}: the saved queries do not fit the saved parts")
    if {i["mcu_id"] for i in (*planned, *later)} != {f"mcu_{name}_{p.name}" for p in parts}:
        raise Refused(f"{name}: a saved query belongs to no part")
    today = kept_by(load(first / "result.json")) | kept_by(load(paid / "result.json"))
    return Idea(name, cutoff, excluded, sources, parts, texts, frozenset(today))


def read_ideas(args: argparse.Namespace, out: Path, *, first: bool = False) -> list[Idea]:
    """The inputs, the same ones as at the first fetch, which alone fixes them."""
    ideas = [read_idea(args.test_dir, args.gold, name) for name in IDEAS]
    if (found := sum(len(i.gold) for i in ideas)) != KNOWN_WORKS:
        raise Refused(f"{found} known works, not the {KNOWN_WORKS} the stop rule is for")
    rows = [
        [i.name, i.cutoff.isoformat(), sorted(i.excluded), i.gold, sorted(i.today)]
        + [
            [p.name, p.words, *(q.params for q in (p.meaning, *p.planned, *p.later))]
            for p in i.parts
        ]
        for i in ideas
    ]
    digest = hashlib.sha256(json.dumps(rows).encode()).hexdigest()
    path = out / "inputs.json"
    if not path.exists() and first and not (out / "answers").exists():
        write(path, json.dumps({"sha256": digest}).encode())
    elif load(path) != {"sha256": digest}:
        raise Refused("the saved rounds or the known works changed since the first fetch")
    return ideas


def needed(ideas: Sequence[Idea]) -> dict[Request, str]:
    """Everything to fetch and its kind, in the order the rules give."""
    parts = [p for i in ideas for p in i.parts]
    rows = [(lookup(s), "lookup") for i in ideas for s in i.gold]
    rows += [(p.meaning, "by meaning") for p in parts]
    rows += [(q, "first round") for p in parts for q in p.planned]
    rows += [(q, FOLLOW_UP) for p in parts for q in p.later]
    kinds: dict[Request, str] = {}
    for request, kind in rows:
        kinds.setdefault(request, kind)
    return kinds


# --- the saved answers ------------------------------------------------------------------


def through_a_link(path: Path) -> bool:
    """Whether links lead to another place than the path as written, also behind a ".."."""
    return os.path.realpath(path) != os.path.abspath(path)


def private_folder(path: Path) -> Path:
    """An existing ``.novelty-harness/yardstick`` above it, and no link on the way."""
    path, given = Path(os.path.abspath(path)), path
    places = [p for p in path.parents if p.name == "yardstick"]
    if not any(p.parent.name == ".novelty-harness" and p.is_dir() for p in places):
        raise Refused("--out must lie inside an existing .novelty-harness/yardstick")
    if through_a_link(given):
        raise Refused("--out must not pass through a link")
    return path


def saved(out: Path, request: Request) -> Any | None:
    path = out / "answers" / f"{request.name}.json.gz"
    if not path.exists():
        return None
    try:
        return json.loads(gzip.decompress(path.read_bytes()))["answer"]
    except (OSError, EOFError, ValueError, KeyError):
        raise Refused(f"a saved answer cannot be read: {path.name}") from None


def write(path: Path, data: bytes) -> None:
    """Whole or not at all, and private."""
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    part = path.with_suffix(".part")
    part.unlink(missing_ok=True)
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
        handle.write(data)
    os.replace(part, path)


def read_key(path: Path) -> str:
    try:
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) & 0o077
            or info.st_uid != os.getuid()
        ):
            raise Refused("the key file must be your own plain file, readable by you alone")
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise Refused(f"the key file: {type(error).__name__}") from None
    rows = [r.partition("=") for r in lines if r.strip() and not r.lstrip().startswith("#")]
    value = rows[0][2].strip().strip("\"'") if len(rows) == 1 else ""
    if rows[:1] and rows[0][0].strip() != KEY_NAME or not re.fullmatch(r"[!-~]+", value):
        raise Refused(f"the key file must hold exactly one line, {KEY_NAME}=...")
    return value


# --- fetch ------------------------------------------------------------------------------


class Stop(RuntimeError):
    """Nothing more can be sent now."""


def _reason(response: httpx.Response) -> str:
    """A short code from the answer, never its text."""
    try:
        said = response.json().get("reason")
    except (ValueError, AttributeError):
        said = None
    return said if isinstance(said, str) and re.fullmatch(r"[a-z_]{1,40}", said) else "no reason"


def _fault(request: Request, answer: Any, moved: bool) -> str | None:
    """Why an answer must not be saved: a hollow one would later read as "not found"."""
    if not isinstance(answer, dict):
        return "OTHER_FORM"
    rows, meta = [answer] if request.path else answer.get("results"), answer.get("meta")
    if not isinstance(rows, list) or not all(
        isinstance(r, dict) and isinstance(r.get("id"), str) for r in rows
    ):
        return "OTHER_FORM"
    for field in ("publication_date", "abstract_inverted_index"):
        if rows and not any(field in r for r in rows):  # one odd row is no reason
            return "OTHER_FORM"
    if request.path:
        same = normalize_source_id(answer["id"]) == request.path[1:].lower()
        return None if same or moved else "ANOTHER_WORK"
    params = dict(request.params)
    if "search.semantic" in params:  # by meaning there is always a nearest work
        return None if rows else "HOLLOW"
    count = meta.get("count") if isinstance(meta, dict) else None
    if not isinstance(count, int):
        return "OTHER_FORM"
    expected = min(count, int(params["per_page"]))
    return "HOLLOW" if len(rows) < 0.9 * expected else None  # a few short is shown, not refused


def ask(client: httpx.Client, request: Request, sleep: Callable[[float], None]) -> Any:
    """The answer, {"missing": True} for an unknown id, or a failure's short name."""
    url, params, why, moved = API + request.path, dict(request.params), "none", None
    for turn in range(TRIES):
        sleep(PAUSE_SECONDS * (1 if turn == 0 else 4 * turn))
        try:
            response = client.get(url, params=params)
            # A work merged into another: the id's own page names the new place.
            if request.path and response.status_code in {301, 302, 307, 308}:
                moved = re.search(r"/(W\d+)$", response.headers.get("location", ""), re.I)
                if moved is None:
                    return "REDIRECT"
                response = client.get(f"{API}/{moved[1]}")  # never another host
        except httpx.HTTPError as error:
            why = type(error).__name__
            continue
        if response.status_code == 429:
            reason, wait = _reason(response), response.headers.get("retry-after", "")
            if reason == "daily_budget" or not wait.isdigit() or int(wait) > LONGEST_WAIT:
                raise Stop(f"429 {reason}")
            why = f"429 {reason}"
            sleep(float(wait))
            continue
        if response.status_code in {401, 403}:
            raise Stop(f"HTTP {response.status_code}")
        if request.path and response.status_code == 404:
            return {"missing": True}
        why = f"HTTP {response.status_code}"
        if response.status_code >= 500:
            continue
        if response.status_code != 200:
            return why
        try:
            answer = response.json()
        except ValueError:
            return "NOT_JSON"
        return _fault(request, answer, moved is not None) or answer
    if why.startswith("429"):
        raise Stop(why)
    return why


def daily_limit(client: httpx.Client, request: Request) -> float | None:
    """The day's budget OpenAlex names beside a free lookup; None if it names none."""
    try:
        said = client.get(API + request.path).headers.get("x-ratelimit-limit", "")
    except httpx.HTTPError:
        return None
    return float(said) if re.fullmatch(r"\d{1,12}(\.\d{1,12})?", said) else None


def fetch(
    args: argparse.Namespace,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    out = private_folder(args.out)
    ideas = read_ideas(args, out, first=True)
    wanted = needed(ideas)
    todo = [r for r in wanted if saved(out, r) is None]
    headers = {}
    if args.credentials is not None:
        headers["Authorization"] = "Bearer " + read_key(args.credentials)
    stop: str | None = None
    limits: dict[str, float | None] = {}
    counts: bool | None = None
    failed: dict[str, int] = {}
    done: dict[str, int] = {}
    costs: dict[str, str] = {}
    last: list[str] = []
    in_a_row = 0

    def note_cost(response: httpx.Response) -> None:
        said = response.headers.get("x-ratelimit-credits-used", "")
        last[:] = [said] if re.fullmatch(r"\d{1,12}(\.\d{1,12})?", said) else []

    with httpx.Client(
        transport=transport,
        headers=headers,
        timeout=httpx.Timeout(60),
        follow_redirects=False,
        event_hooks={"response": [note_cost]},
    ) as client:
        if headers and todo:  # a key that is not counted must not pass unnoticed
            with httpx.Client(transport=transport, timeout=httpx.Timeout(60)) as plain:
                limits["without_key"] = daily_limit(plain, lookup(ideas[0].gold[0]))
            limits["with_key"] = daily_limit(client, lookup(ideas[0].gold[0]))
            if None not in limits.values():
                counts = limits["with_key"] > limits["without_key"]
            if counts is False:
                stop = "the key does not raise the daily limit"
        for request in todo if stop is None else []:
            try:
                answer = ask(client, request, sleep)
            except Stop as error:
                stop = str(error)
                break
            if isinstance(answer, str):
                failed[answer] = failed.get(answer, 0) + 1
                # A refusal of one request says nothing about the next one.
                in_a_row += answer.endswith("Error") or answer.endswith("Timeout") or " 5" in answer
                if in_a_row == TRIES:
                    stop = "three failures in a row"
                    break
                continue
            in_a_row = 0
            row = {
                "path": request.path,
                "params": request.params,
                "at": datetime.now(UTC).isoformat(timespec="seconds"),
                "answer": answer,
            }
            # mtime=0: the same answer gives the same file.
            data = gzip.compress(json.dumps(row, ensure_ascii=False).encode(), mtime=0)
            write(out / "answers" / f"{request.name}.json.gz", data)
            kind = wanted[request]
            done[kind] = done.get(kind, 0) + 1
            costs.update({kind: cost for cost in last})
    said = {
        "needed": len(wanted),
        "saved_now": done,
        "left": len(todo) - sum(done.values()),
        "cost_of_one_as_openalex_names_it": costs,
        "failed": failed,
        "stopped": stop,
        "with_a_key": args.credentials is not None,
        "daily_limit": limits,
        "key_counts": counts,  # null: no key, or OpenAlex named no limit
    }
    with os.fdopen(
        os.open(out / "fetches.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a"
    ) as handle:
        handle.write(json.dumps({"at": datetime.now(UTC).isoformat(), **said}) + "\n")
    return said


# --- reading the answers --------------------------------------------------------------------


def stem(word: str) -> str:
    for ending in ("ings", "ing", "ers", "er", "ed", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


def words_of(text: str) -> frozenset[str]:
    found = re.findall(r"[^\W_]+", text.casefold())
    return frozenset(stem(w) for w in found if w not in _COMMON)


def work_of(row: dict[str, Any], idea: Idea) -> Work:
    own = normalize_source_id(row["id"])
    doi = row.get("doi")
    names = {own, normalize_source_id(doi)} if isinstance(doi, str) and doi else {own}
    try:
        abstract = _decode_abstract_index(row.get("abstract_inverted_index"))[0]
    except MalformedAbstractIndex:  # none, or unreadable: the run has no text either
        abstract = None
    day = latest_publication_day({"publication_date": row.get("publication_date")})
    refused = None
    if names & idea.excluded:
        refused = "EXCLUDED"
    elif day is None:
        refused = "UNDATED"
    elif day > idea.cutoff:
        refused = "AFTER_CUTOFF"
    title = row.get("title") or row.get("display_name") or ""
    links = {
        field: frozenset(normalize_source_id(x) for x in rows if isinstance(x, str))
        if isinstance(rows := row.get(field), list)
        else None
        for field in ("referenced_works", "related_works")
    }
    return Work(
        frozenset(names),
        own,
        words_of(f"{title} {abstract or ''}"),
        bool(abstract and abstract.strip()),
        refused,
        links,
    )


def results(out: Path, request: Request, idea: Idea) -> list[Work]:
    """One answer's works in order, after the source guard, each once."""
    found: dict[str, Work] = {}
    for row in saved(out, request)["results"]:
        work = work_of(row, idea)
        if work.refused is None:
            found.setdefault(work.id, work)
    return list(found.values())


# --- the design ---------------------------------------------------------------------------


def in_turn(idea: Idea, *, with_meaning: bool) -> dict[str, list[Request]]:
    """Each part's requests, at most 24 in all."""
    turns = [[p.meaning for p in idea.parts]] if with_meaning else []
    for n in range(max(len(p.planned) for p in idea.parts)):
        turns.append([p.planned[n] if n < len(p.planned) else None for p in idea.parts])  # type: ignore[misc]
    chosen: dict[str, list[Request]] = {p.name: [] for p in idea.parts}
    sent: set[Request] = set()
    for turn in turns:
        for part, request in zip(idea.parts, turn, strict=True):
            if request is None or (request not in sent and len(sent) == MAX_REQUESTS):
                continue
            sent.add(request)
            chosen[part.name].append(request)
    return chosen


def orders_of(part: Part, lists: Sequence[Sequence[Work]]) -> tuple[list[Work], ...]:
    """The part's pool, best first: joined, by places alone, by words alone."""
    pool: dict[str, Work] = {}
    places: dict[str, float] = {}
    for rows in lists:
        for place, work in enumerate(rows, 1):
            pool.setdefault(work.id, work)
            places[work.id] = places.get(work.id, 0.0) + 1 / (RRF_K + place)
    asked = sorted(words_of(part.words))
    weight = {
        w: math.log((len(pool) + 1) / (1 + sum(w in x.words for x in pool.values()))) for w in asked
    }
    share = {i: math.fsum(weight[w] for w in asked if w in x.words) for i, x in pool.items()}
    by_place = sorted(pool, key=lambda i: (-places[i], i))
    first = {i: n for n, i in enumerate(by_place, 1)}
    by_words = sorted(pool, key=lambda i: (-share[i], first[i]))
    second = {i: n for n, i in enumerate(by_words, 1)}
    joined = {i: 1 / (RRF_K + first[i]) + 1 / (RRF_K + second[i]) for i in pool}
    ranked = sorted(pool, key=lambda i: (not pool[i].has_text, -joined[i], first[i]))
    return tuple([pool[i] for i in ids] for ids in (ranked, by_place, by_words))


def keep(orders: Sequence[Sequence[Work]]) -> list[Work]:
    """Each part in turn takes its best work not yet kept, until 36."""
    kept: dict[str, Work] = {}
    left = [list(rows) for rows in orders]
    while any(left) and len(kept) < MAX_KEPT:
        for rows in left:
            while rows and rows[0].id in kept:
                rows.pop(0)
            if rows and len(kept) < MAX_KEPT:
                work = rows.pop(0)
                kept[work.id] = work
    return list(kept.values())


# --- measures -------------------------------------------------------------------------------


def names_of(works: Iterable[Work]) -> set[str]:
    return {name for work in works for name in work.names}


def one_idea(out: Path, idea: Idea) -> dict[str, Any]:
    pages = {s: saved(out, lookup(s)) for s in idea.gold}
    there = {s: work_of(a, idea) for s, a in pages.items() if "missing" not in a}
    # A known work is found under its listed id, the id it was merged into, or its DOI.
    known = {s: {s} | (set(there[s].names) if s in there else set()) for s in idea.gold}

    # Two listed works that are one by now count once, under the first.
    for _ in idea.gold:
        known = {s: set().union(*(n for n in known.values() if n & known[s])) for s in idea.gold}
    same = {s: next(t for t in idea.gold if known[t] & known[s]) for s in idea.gold}

    def hit(names: set[str]) -> list[str]:
        return sorted({same[s] for s in idea.gold if known[s] & names})

    queries = list(dict.fromkeys(q for p in idea.parts for q in (*p.planned, *p.later)))
    lists = {q: results(out, q, idea) for q in queries if saved(out, q) is not None}
    # Whatever speaks of "no keyword query" needs the follow-up round's answers too.
    whole = len(lists) == len(queries)
    place = {
        s: min(
            (n for rows in lists.values() for n, w in enumerate(rows, 1) if known[s] & w.names),
            default=None,
        )
        for s in idea.gold
    }
    asked = [words_of(idea.texts[q.name]) for q in queries]
    share = {
        s: round(max(len(a & w.words) / len(a) for a in asked if a), 2) for s, w in there.items()
    }
    for part in idea.parts:
        lists[part.meaning] = results(out, part.meaning, idea)

    def arm(with_meaning: bool) -> tuple[dict[str, Any], dict[str, list[Work]]]:
        plan = in_turn(idea, with_meaning=with_meaning)
        every = {p.name: orders_of(p, [lists[r] for r in plan[p.name]]) for p in idea.parts}
        orders = {name: rows[0] for name, rows in every.items()}
        # Each known work's best place in any part: joined, by places alone, by words alone.
        best = {
            s: [
                min(n for rows in every.values() for n, w in enumerate(rows[way], 1) if w.names & k)
                for way in range(3)
            ]
            for s, k in known.items()
            if any(w.names & k for rows in orders.values() for w in rows)
        }
        kept = keep(list(orders.values()))
        return {
            "requests": len({r for rows in plan.values() for r in rows}),
            "pool": len({w.id for rows in orders.values() for w in rows}),
            "kept": len(kept),
            "known_kept": hit(names_of(w for w in kept if w.has_text)),
            "known_in_a_parts_best_three": hit(
                names_of(w for rows in orders.values() for w in rows[:COMPARED])
            ),
            "best_place_in_a_part_joined_by_places_by_words": best,
        }, orders

    words_only, _ = arm(False)
    design, orders = arm(True)
    by_meaning = hit(names_of(w for p in idea.parts for w in lists[p.meaning]))
    starts = [w for rows in orders.values() for w in rows[:COMPARED]]
    steps: dict[str, Any] = {}
    linked: set[str] = set()
    barred = {name for s, w in there.items() if w.refused for name in known[s]}
    for field in ("referenced_works", "related_works"):
        given = [x for w in starts if (x := w.links[field]) is not None]
        linked |= {name for names in given for name in names} - barred
        # No list at all, or only empty ones: the field may be gone, so nothing is known.
        steps[field] = hit({n for names in given for n in names} - barred) if any(given) else None
    elsewhere = {s for s in idea.gold if place[s] is not None} | set(by_meaning)
    return {
        "known_works": len(idea.gold),
        "kept_today": hit(set(idea.today)),
        "1 by id": {
            "found": len(there),
            "with_an_abstract": sum(w.has_text for w in there.values()),
            "refused_by_the_guard": {s: w.refused for s, w in there.items() if w.refused},
            "not_found": sorted(set(idea.gold) - set(there)),
            "listed_twice": sorted(s for s, t in same.items() if s != t),
            "under_another_id_now": sorted(s for s, w in there.items() if w.id != s),
        },
        "3 words": {
            "complete": whole,
            "place_in_a_keyword_list": {s: n for s, n in place.items() if n is not None},
            "in_no_keyword_list": sorted(s for s, n in place.items() if n is None)
            if whole
            else None,
            "largest_share_of_a_querys_words": share,
            "queries": len(queries),
            "answers_a_little_short": sum(
                len(a["results"]) < min(a["meta"]["count"], DEPTH)
                for a in (saved(out, q) for q in lists if q in queries)
            ),
            "queries_whose_whole_list_was_seen": sum(
                saved(out, q)["meta"]["count"] <= DEPTH for q in lists if q in queries
            ),
        },
        "2 keyword queries, ranked": words_only,
        "4 by meaning": {
            "results_of_each_part": [len(saved(out, p.meaning)["results"]) for p in idea.parts],
            "known_found": by_meaning,
            "in_no_keyword_list": sorted(s for s in by_meaning if place[s] is None)
            if whole
            else None,
        },
        "2 and 4, the design": design,
        "5 one step on": {
            "from_works": len({w.id for w in starts}),
            "linked_works": len(linked),
            **steps,
            "found_by_nothing_else": sorted(set(hit(linked)) - elsewhere) if whole else None,
        },
    }


def measure(args: argparse.Namespace) -> dict[str, Any]:
    out = private_folder(args.out)
    ideas = read_ideas(args, out)
    per_idea: dict[str, Any] = {}
    for idea in ideas:
        missing = [kind for r, kind in needed([idea]).items() if saved(out, r) is None]
        needs = sum(kind != FOLLOW_UP for kind in missing)
        per_idea[idea.name] = {
            "answers_missing": len(missing),
            "of_these_the_design_needs": needs,
            **({} if needs else one_idea(out, idea)),
        }
    whole = not any(row["of_these_the_design_needs"] for row in per_idea.values())
    kept = (
        sum(len(r["2 and 4, the design"]["known_kept"]) for r in per_idea.values()) if whole else 0
    )
    return {
        "ideas": per_idea,
        "known_works": sum(len(i.gold) for i in ideas),
        "known_kept_by_the_design": kept if whole else None,
        "stop_rule_least": LEAST_KEPT,
        "build": kept >= LEAST_KEPT if whole else None,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Free measures before deep search is built")
    parser.add_argument("step", choices=("fetch", "measure"))
    parser.add_argument("--test-dir", type=Path, required=True)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--credentials", type=Path)
    args = parser.parse_args(argv)
    try:
        said = fetch(args) if args.step == "fetch" else measure(args)
    except Refused as error:
        print("REFUSED:", error)
        return 2
    except Exception as error:  # noqa: BLE001 - its text could quote a file
        print("FAILED:", type(error).__name__)
        return 2
    print(json.dumps(said, indent=1))
    return 3 if args.step == "fetch" and said["left"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
