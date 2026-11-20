"""Lossless safe YAML acceleration; no report/native authority is cached."""

import random
from collections import Counter

import pytest
import yaml
from yaml.emitter import Emitter

from novelty_harness.reporting.rendering import _yaml_text


def payloads():
    values = [
        {},
        [],
        None,
        True,
        -0.0,
        {"z": "yes", "a": [None, False, 1, 0.625, "é雪 😀", "line\nbreak", "a\x00b", "a\ud800b"]},
        {"wrap": "word " * 100, "indent": {"empty": [], "colon": "a: b", "quote": '"'}},
        {"edges": "\x85\u2028\u2029\ufeff\ufffe\uffff\t\r\n"},
    ]
    rng = random.Random(491)
    alphabet = "a:'\" -_" + "\0\t\n\r\x7f\x85é雪😀\ud800\u2028\u2029\ufeff\ufffe"
    for _ in range(24):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randrange(1, 140)))
        values.append({"text": text, "again": [text, {text: text}], "numeric": [1, 0.625, False]})
    return values


def test_repeated_scalars_are_analyzed_once_per_write_and_freshly_next_write(monkeypatch):
    counts = Counter()
    original = Emitter.analyze_scalar
    text = "qualified repeated evidence: é雪 " * 32

    def counted(self, scalar):
        counts[scalar] += 1
        return original(self, scalar)

    monkeypatch.setattr(Emitter, "analyze_scalar", counted)
    payload = {"records": [{"claim": text} for _ in range(12)]}
    first = _yaml_text(payload)
    assert counts[text] == 1
    assert _yaml_text(payload) == first
    assert counts[text] == 2


@pytest.mark.parametrize("payload", payloads())
def test_exact_original_yaml_bytes_and_safe_reader_mapping(payload):
    from novelty_harness.reporting.yaml_io import load_report_yaml

    expected = yaml.safe_dump(payload, allow_unicode=True, sort_keys=True, default_flow_style=False)
    assert _yaml_text(payload) == expected
    assert load_report_yaml(expected) == yaml.safe_load(expected)


@pytest.mark.parametrize("failure", [False, True])
def test_emitter_cache_is_released_on_disposal(monkeypatch, failure):
    from novelty_harness.reporting import yaml_io

    observed = []
    original_dispose = yaml_io._ScalarMemoSafeDumper.dispose

    def dispose(self):
        assert self._scalar_analyses
        try:
            original_dispose(self)
        finally:
            observed.append(dict(self._scalar_analyses))

    monkeypatch.setattr(yaml_io._ScalarMemoSafeDumper, "dispose", dispose)
    if failure:
        original_write = Emitter.write_single_quoted

        def write(self, text, split=True):
            if text.startswith("quoted: "):
                raise OSError("controlled inherited emitter failure")
            return original_write(self, text, split)

        monkeypatch.setattr(Emitter, "write_single_quoted", write)
        with pytest.raises(OSError, match="controlled inherited emitter failure"):
            _yaml_text({"text": "quoted: evidence"})
    else:
        _yaml_text({"text": "quoted: evidence"})
    assert observed == [{}]


def test_safe_reader_uses_available_c_backend(monkeypatch):
    from novelty_harness.reporting import yaml_io

    if yaml_io._fast_safe_loader is None:
        pytest.skip("optional LibYAML unavailable")

    def fail(*args, **kwargs):
        pytest.fail("compatible YAML unexpectedly used the slow reader")

    monkeypatch.setattr(yaml, "safe_load", fail)
    assert yaml_io.load_report_yaml("text: evidence\n") == {"text": "evidence"}


def test_safe_reader_without_c_uses_original_safe_loader(monkeypatch):
    from novelty_harness.reporting import yaml_io

    monkeypatch.setattr(yaml_io, "_fast_safe_loader", None)
    assert yaml_io.load_report_yaml('text: "a\\uD800b"\n') == {"text": "a\ud800b"}


@pytest.mark.parametrize(
    "error", [yaml.YAMLError("parse"), UnicodeError("unicode"), ValueError("value")]
)
def test_c_rejection_uses_original_reader_on_identical_text(monkeypatch, error):
    from novelty_harness.reporting import yaml_io

    sentinel = object()
    calls = []
    original = yaml.load

    def load(stream, Loader):
        calls.append((stream, Loader))
        if Loader is sentinel:
            raise error
        return original(stream, Loader=Loader)

    monkeypatch.setattr(yaml_io, "_fast_safe_loader", sentinel)
    monkeypatch.setattr(yaml, "load", load)
    text = "claim: evidence\n"
    assert yaml_io.load_report_yaml(text) == {"claim": "evidence"}
    assert calls == [(text, sentinel), (text, yaml.SafeLoader)]


def test_safe_reader_does_not_hide_unrelated_runtime_failure(monkeypatch):
    from novelty_harness.reporting import yaml_io

    monkeypatch.setattr(yaml_io, "_fast_safe_loader", object())

    def fail(*args, **kwargs):
        raise RuntimeError("unrelated failure")

    monkeypatch.setattr(yaml, "load", fail)
    with pytest.raises(RuntimeError, match="unrelated failure"):
        yaml_io.load_report_yaml("claim: evidence\n")


@pytest.mark.parametrize(
    "text",
    [
        "!!python/object/apply:os.system ['untrusted']",
        "a: [",
        "---\na: 1\n---\nb: 2\n",
    ],
)
def test_unsafe_malformed_or_multiple_documents_remain_rejected(text):
    from novelty_harness.reporting.yaml_io import load_report_yaml

    for reader in (yaml.safe_load, load_report_yaml):
        with pytest.raises((yaml.YAMLError, ValueError)):
            reader(text)


@pytest.mark.parametrize(
    "text",
    [
        "yes: no\nnumber: 1:20\nwhen: 2026-11-19\nempty: null\n",
        "a: &base {claim: evidence}\nb: {<<: *base, other: true}\n",
        "a: first\na: second\n",
        "!!str yes\n",
        '"a\\uD800b"\n',
    ],
)
def test_safe_scalar_alias_merge_and_duplicate_resolution_matches_original(text):
    from novelty_harness.reporting.yaml_io import load_report_yaml

    assert load_report_yaml(text) == yaml.safe_load(text)
