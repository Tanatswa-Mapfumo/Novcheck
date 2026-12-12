"""Explicit-only pure formatter diagnostic; no report authority or workflow proof."""

import cProfile
import hashlib
import io
import json
import pstats
import time
from pathlib import Path


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def text_fingerprint(value):
    digest, size = hashlib.sha256(), 0
    for offset in range(0, len(value), 65536):
        encoded = value[offset : offset + 65536].encode("utf-8")
        digest.update(encoded)
        size += len(encoded)
    return size, digest.hexdigest()


def test_original_retained_yaml_emission_profile(tmp_path):
    from novelty_harness.reporting.rendering import _yaml_text

    directory = (
        Path.cwd()
        / ".novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T9"
        / "retained-yaml-profile-20261205-01"
    )
    inputs = json.loads((directory / "input.json").read_text())
    source = Path(inputs["json_path"])
    expected = Path(inputs["yaml_path"])
    assert not source.is_symlink() and not expected.is_symlink()
    assert file_digest(source) == inputs["json_sha256"]
    assert file_digest(expected) == inputs["yaml_sha256"]
    payload = json.loads(source.read_text())
    profile = cProfile.Profile()
    started = time.monotonic()
    rendered = profile.runcall(_yaml_text, payload)
    elapsed = time.monotonic() - started
    fingerprint = text_fingerprint(rendered)
    profile.dump_stats(str(tmp_path / "yaml-emission.prof"))
    buffer = io.StringIO()
    pstats.Stats(profile, stream=buffer).sort_stats("cumulative").print_stats(45)
    (tmp_path / "yaml-emission-top.txt").write_text(buffer.getvalue())
    (tmp_path / "yaml-emission-result.json").write_text(
        json.dumps(
            {
                "pure_formatter_only_no_native_authority_or_workflow_claim": True,
                "profiled_seconds": elapsed,
                "actual_bytes": fingerprint[0],
                "actual_sha256": fingerprint[1],
                "expected_bytes": inputs["yaml_bytes"],
                "expected_sha256": inputs["yaml_sha256"],
            },
            indent=2,
        )
        + "\n"
    )
    assert fingerprint == (inputs["yaml_bytes"], inputs["yaml_sha256"])
    assert file_digest(source) == inputs["json_sha256"]
    assert file_digest(expected) == inputs["yaml_sha256"]
