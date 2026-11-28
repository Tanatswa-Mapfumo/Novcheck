"""Read actual final-source native host evidence; never manufacture runtime proof."""

import importlib
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    __import__("sys").platform != "darwin", reason="Darwin qualification"
)


def test_host_canaries_are_closed_source_producers():
    specification = importlib.util.find_spec("scripts.recovery.test_cohort.host_canaries")
    assert specification is not None, "missing fixed native host-canary implementation"
    module = importlib.import_module("scripts.recovery.test_cohort.host_canaries")
    assert module.CONTROLS == (
        "host-guard-socket",
        "host-negative-preflight",
        "host-neutral-launch",
    )
    with pytest.raises(ValueError):
        module.host_canary_script("arbitrary-user-program", Path("/untrusted/marker"))


def test_actual_host_proof_has_all_required_native_results():
    specification = importlib.util.find_spec("scripts.recovery.test_cohort.host_proof")
    assert specification is not None, "missing actual native host proof reader"
    module = importlib.import_module("scripts.recovery.test_cohort.host_proof")
    module.verify_current_host_proof()
