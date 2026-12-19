# pyright: reportPrivateUsage=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnnecessaryComparison=false, reportArgumentType=false
"""ADR-097: the streamed YAML check answers exactly as ``load_report_yaml(text) == value``."""

from __future__ import annotations

import io
import json
import math
import random

import pytest
import yaml

from novelty_harness.reporting import yaml_io

pytestmark = pytest.mark.skipif(
    yaml_io._fast_safe_loader is None, reason="the streamed check needs the C parser"
)


def _old(text: str, expected: object) -> bool:
    return yaml_io.load_report_yaml(text) == expected


def _dump(value: object) -> str:
    stream = io.StringIO()
    yaml_io.dump_report_yaml(value, stream)
    return stream.getvalue()


def _random_value(rng: random.Random, depth: int = 0) -> object:
    kind = rng.randrange(9 if depth < 4 else 6)
    if kind == 0:
        return None
    if kind == 1:
        return rng.choice([True, False])
    if kind == 2:
        return rng.randint(-(10**20), 10**20)
    if kind == 3:
        return rng.choice([0.5, -1.25, 1e300, 0.0, 3.0])
    if kind in (4, 5):
        return rng.choice(
            ["", "yes", "no", "null", "~", "1", "1.0", "0x1F", "a: b", "- x", "é ☃", "x\ny", "#c"]
        )
    if kind == 6:
        return [_random_value(rng, depth + 1) for _ in range(rng.randrange(4))]
    return {
        rng.choice(["a", "b", "c", "true", "1", "null", "k k"]): _random_value(rng, depth + 1)
        for _ in range(rng.randrange(4))
    }


def _mutate(rng: random.Random, value: object) -> object:
    """A JSON-shaped value equal to, or slightly different from, ``value``."""
    if isinstance(value, dict) and value and rng.random() < 0.7:
        copy = dict(value)
        key = rng.choice(list(copy))
        action = rng.randrange(3)
        if action == 0:
            del copy[key]
        elif action == 1:
            copy[key] = _mutate(rng, copy[key])
        else:
            copy["extra"] = 1
        return copy
    if isinstance(value, list) and value and rng.random() < 0.7:
        copy = list(value)
        action = rng.randrange(3)
        if action == 0:
            copy.pop()
        elif action == 1:
            index = rng.randrange(len(copy))
            copy[index] = _mutate(rng, copy[index])
        else:
            copy.append(None)
        return copy
    return rng.choice([None, 0, 1, 1.0, True, "1", [], {}, value])


def test_random_report_shapes_agree_with_the_whole_load() -> None:
    rng = random.Random(97)
    differing = 0
    for _ in range(3000):
        value = _random_value(rng)
        text = _dump(value)
        expected = json.loads(json.dumps(value))
        assert yaml_io._streamed_match(text, expected) is True
        assert yaml_io.report_yaml_matches(text, expected) is _old(text, expected)
        other = _mutate(rng, expected)
        answer = _old(text, other)
        differing += not answer
        assert yaml_io.report_yaml_matches(text, other) is answer
        try:
            streamed = yaml_io._streamed_match(text, other)
        except yaml_io._Unsupported:
            continue
        assert streamed is answer
    assert differing > 500


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a: 1\n", {"a": 1}),
        ("a: 1\n", {"a": 1.0}),
        ("a: 1\n", {"a": True}),
        ("a: true\n", {"a": 1}),
        ("a: '1'\n", {"a": 1}),
        ("a: 1\nb: 2\n", {"a": 1}),
        ("a: 1\n", {"a": 1, "b": 2}),
        ("[1, 2]\n", [1, 2]),
        ("[1, 2]\n", [1]),
        ("[1]\n", [1, 2]),
        ("[1]\n", {"0": 1}),
        ("{}\n", []),
        ("[]\n", {}),
        ("a: .nan\n", {"a": math.nan}),
        ("a: .inf\n", {"a": math.inf}),
        ("a: 2001-12-14\n", {"a": "2001-12-14"}),
        ("a: !!str 1\n", {"a": "1"}),
        ("a: !!binary aGk=\n", {"a": "hi"}),
        ("1: x\n", {"1": "x"}),
        ("? [a]\n: x\n", {"a": "x"}),
        ('"a\\uD800b"\n', "a\ud800b"),
        ("x\n", "x"),
        ("null\n", None),
        ("", None),
        ("a: 1\n...\n", {"a": 1}),
        ("--- a\n", "a"),
        ("!!map {a: 1}\n", {"a": 1}),
        ("!!seq [1]\n", [1]),
        ("!!map {a: 1}\n", [1]),
        ("a: !!python/name:os.system\n", {"b": 1}),
    ],
)
def test_edge_cases_agree(text: str, expected: object) -> None:
    try:
        old = _old(text, expected)
    except Exception as error:  # noqa: BLE001 - the same error type must surface
        with pytest.raises(type(error)):
            yaml_io.report_yaml_matches(text, expected)
        return
    assert yaml_io.report_yaml_matches(text, expected) is old


@pytest.mark.parametrize(
    "text",
    [
        "a: &x 1\nb: *x\n",
        "<<: {a: 1}\n",
        "a: 1\na: 2\n",
        "a: 1\na: 1\n",
        "? [a]\n: x\n",
        "? {a: 1}\n: x\n",
        "--- 1\n--- 2\n",
        "",
        "!!set {a}\n",
        "!!omap [{a: 1}]\n",
    ],
)
def test_unreplayed_features_fall_back_to_the_whole_load(text: str) -> None:
    with pytest.raises((yaml_io._Unsupported, yaml.YAMLError)):
        yaml_io._streamed_match(text, {"a": 1})
    try:
        old = _old(text, {"a": 1})
    except Exception as error:  # noqa: BLE001 - the same error type must surface
        with pytest.raises(type(error)):
            yaml_io.report_yaml_matches(text, {"a": 1})
        return
    assert yaml_io.report_yaml_matches(text, {"a": 1}) is old


@pytest.mark.parametrize(
    "text",
    [
        "a: [\n",
        "a: 1\n b: 2\n  c\n",
        "!!python/object/apply:os.system ['untrusted']\n",
        "a: !!python/name:os.system\n",
        "a: 1\n--- [\n",
        "a: 1\nb: [\n",
    ],
)
def test_errors_still_raise_even_after_a_difference(text: str) -> None:
    with pytest.raises(yaml.YAMLError):
        yaml_io.load_report_yaml(text)
    for expected in ({"a": 1}, {"a": 2}, None):
        with pytest.raises(yaml.YAMLError):
            yaml_io.report_yaml_matches(text, expected)


def test_whole_stream_is_read_after_an_early_difference() -> None:
    text = "a: 1\nb: [\n"
    with pytest.raises(yaml.YAMLError):
        yaml_io._streamed_match(text, {"a": 2, "b": []})


def test_large_report_shape_agrees() -> None:
    rng = random.Random(1997)
    value = {
        f"section_{i}": [
            {"claim": f"c{i}-{j}", "basis": [f"b{k}" for k in range(rng.randrange(8))], "n": j}
            for j in range(200)
        ]
        for i in range(20)
    }
    text = _dump(value)
    assert yaml_io.report_yaml_matches(text, value) is True
    changed = json.loads(json.dumps(value))
    changed["section_19"][199]["basis"].append("late")
    assert yaml_io.report_yaml_matches(text, changed) is False


_BIG_SEXAGESIMAL = "1:" + "0:" * 199 + "0.0"


@pytest.mark.parametrize(
    "text",
    [
        "a: !!timestamp x\nb: [\n",
        "[[!!timestamp x], 2001-13-01]\n",
        "--- !!timestamp x\n--- 1\n",
        f"a: {_BIG_SEXAGESIMAL}\nb: [\n",
        f"- [{_BIG_SEXAGESIMAL}]\n- 2001-13-01\n",
        f"- [{_BIG_SEXAGESIMAL}]\n- *nope\n",
    ],
)
def test_a_different_first_error_still_gives_the_old_error(text: str) -> None:
    """Review 19 Dec: the streamed check met AttributeError or OverflowError before the
    error the whole load raises; the whole load decides, so the old error class wins."""
    with pytest.raises(Exception) as old:
        yaml_io.load_report_yaml(text)
    for expected in ({"a": 1}, [[1]], None):
        with pytest.raises(type(old.value)):
            yaml_io.report_yaml_matches(text, expected)
