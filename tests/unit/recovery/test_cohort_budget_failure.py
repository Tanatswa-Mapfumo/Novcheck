"""The typed-failure native fixture has distinct, closed source authority."""

import hashlib
import importlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from tests.unit.recovery.test_cohort_births import run_contract

OWNER = "tests/integration/test_private_alpha_budget_failure.py"


def module():
    name = "scripts.recovery.test_cohort.budget_failure"
    assert importlib.util.find_spec(name) is not None, "typed-budget boundary authority missing"
    return importlib.import_module(name)


def authority_case(tmp_path):
    from scripts.recovery.test_cohort import births

    run = run_contract(births, tmp_path).model_copy(update={"owners": (OWNER,)})
    (tmp_path / "run.json").write_text(run.model_dump_json())
    config = tmp_path / "budget.env"
    config.write_text("fixture-only-no-provider-dispatch\n")
    config.chmod(0o600)
    authority = {
        "contract_kind": "novcheck-budget-failure-after-native-ack-v1",
        "schema_version": 1,
        "run_id": run.run_id,
        "source_sha256": run.source_sha256,
        "job_id": "a" * 32,
        "config": str(config),
        "config_sha256": hashlib.sha256(config.read_bytes()).hexdigest(),
        "deadline_seconds": 60,
        "max_model_calls": 1,
    }
    (tmp_path / "budget-failure-authority.json").write_text(json.dumps(authority))
    return run, config, authority


@pytest.mark.parametrize("attack", [None, "run", "source", "extra", "version", "config", "mixed"])
def test_budget_boundary_requires_its_exact_run_source_config_and_distinct_authority(
    tmp_path, attack
):
    run, config, authority = authority_case(tmp_path)
    if attack == "run":
        authority["run_id"] = "ff" * 32
    elif attack == "source":
        authority["source_sha256"] = "ff" * 32
    elif attack == "extra":
        authority["callback"] = "arbitrary.module"
    elif attack == "version":
        authority["schema_version"] = True
    elif attack == "config":
        config.write_text("changed fixture")
    elif attack == "mixed":
        (tmp_path / "neutral-authority.json").write_text("{}")
    (tmp_path / "budget-failure-authority.json").write_text(json.dumps(authority))
    if attack is None:
        assert module().verify_budget_authority(tmp_path, config=config) == authority
    else:
        with pytest.raises(ValueError):
            module().verify_budget_authority(tmp_path, config=config)
    assert not (tmp_path / "budget-boundary.json").exists()


def test_budget_launch_registration_is_scoped_to_only_its_native_proof_owner(tmp_path):
    from scripts.recovery.test_cohort import births

    run, config, authority = authority_case(tmp_path)
    run.runtime_manifest.write_text(json.dumps({"guard": str(tmp_path / "guard.dylib")}))
    directory = tmp_path / ("a" * 32)
    directory.mkdir()
    slots = {
        "command_kind": "budget-launch-supervisor",
        "arguments": (str(directory), "15", str(config), str(tmp_path / "guard.dylib")),
        "artifact_sha256": authority["config_sha256"],
    }
    with births.registry_scope(run, executable=Path(sys.executable)):
        argv = births.command_argv("original-source-v1", slots)
        assert len(births.register_command("original-source-v1", slots, argv)) == 64
    wrong = run.model_copy(
        update={"owners": ("tests/integration/test_local_cohort_qualification.py",)}
    )
    with births.registry_scope(wrong, executable=Path(sys.executable)):
        with pytest.raises(ValueError):
            births.register_command("original-source-v1", slots, argv)
    authority["job_id"] = "b" * 32
    (tmp_path / "budget-failure-authority.json").write_text(json.dumps(authority))
    with births.registry_scope(run, executable=Path(sys.executable)):
        with pytest.raises(ValueError, match="exact owned job"):
            births.command_argv("original-source-v1", slots)
    assert not (tmp_path / "births").exists()


def test_budget_production_child_has_its_own_closed_owner_and_config_binding(tmp_path):
    from scripts.recovery.test_cohort import births

    run, config, authority = authority_case(tmp_path)
    guard = tmp_path / "guard.dylib"
    run.runtime_manifest.write_text(json.dumps({"guard": str(guard)}))
    directory = tmp_path / authority["job_id"]
    directory.mkdir()
    recipe = tmp_path / "bootstrap.json"
    recipe.write_text(
        json.dumps(
            {
                "module": "novelty_harness.web.worker",
                "arguments": [str(directory), str(config), str(guard)],
                "native_library": str(guard),
                "binary_sha256": "aa" * 32,
                "lease_fd": 3,
                "ready_fd": 4,
                "ack_fd": 5,
                "lock_fd": 6,
            }
        )
    )
    slots = {
        "command_kind": "budget-production-child",
        "arguments": (str(recipe),),
        "artifact_sha256": hashlib.sha256(recipe.read_bytes()).hexdigest(),
    }
    with births.registry_scope(run, executable=Path(sys.executable)):
        argv = births.command_argv("original-source-v1", slots)
        assert len(births.register_command("original-source-v1", slots, argv)) == 64
    wrong = run.model_copy(
        update={"owners": ("tests/integration/test_local_cohort_qualification.py",)}
    )
    with births.registry_scope(wrong, executable=Path(sys.executable)):
        with pytest.raises(ValueError):
            births.register_command("original-source-v1", slots, argv)
    job = tmp_path / "job.json"
    job.write_text(
        json.dumps({"nodes": ["tests/fixtures/alpha_macos_cases.py::test_control_success"]})
    )
    altered = json.loads(recipe.read_bytes())
    altered.update(module="scripts.recovery.pytest_child", arguments=[str(job)])
    recipe.write_text(json.dumps(altered))
    slots["artifact_sha256"] = hashlib.sha256(recipe.read_bytes()).hexdigest()
    with births.registry_scope(run, executable=Path(sys.executable)):
        with pytest.raises(ValueError, match="fixed worker"):
            births.command_argv("original-source-v1", slots)
    assert not (tmp_path / "births").exists()
