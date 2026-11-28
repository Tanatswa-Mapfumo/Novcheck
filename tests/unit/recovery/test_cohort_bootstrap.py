"""Bootstrap rejects authority expansion before a real child can exist."""

import importlib
from pathlib import Path

import pytest


def bootstrap_module():
    try:
        return importlib.import_module("scripts.recovery.test_cohort.bootstrap")
    except ModuleNotFoundError as exc:
        pytest.fail(f"approved cohort interface is not implemented: {exc.name}")


def test_new_admission_rejects_retained_fence_even_when_lock_is_free(tmp_path):
    bootstrap = bootstrap_module()
    (tmp_path / ".git").mkdir()
    fence = tmp_path / ".git/novcheck-macos-execution.blocked"
    fence.write_text("retained incident")
    with pytest.raises(ValueError, match="fence"):
        with bootstrap.admission(tmp_path):
            pytest.fail("a free lock must not override the fence")
    assert fence.read_text() == "retained incident"


def test_birth_incident_binds_observed_machine_and_boot_before_dispatch(tmp_path):
    bootstrap = bootstrap_module()
    assert hasattr(bootstrap, "birth_incident"), "missing pre-birth host/boot identity binding"
    identity = {"machine_digest": "11" * 32, "boot_digest": "22" * 32}
    record = bootstrap.birth_incident(
        run_id="33" * 32, evidence=tmp_path, started_ns=10, identity=identity
    )
    assert record["machine_digest"] == "11" * 32
    assert record["boot_digest"] == "22" * 32
    with pytest.raises(ValueError):
        bootstrap.birth_incident(run_id="33" * 32, evidence=tmp_path, started_ns=10, identity={})


@pytest.mark.parametrize("argv", [("/bin/sh", "-c", "true"), ("/usr/bin/clang", "-fplugin=x")])
def test_bootstrap_rejects_unlisted_tool_or_plugin(tmp_path, argv):
    bootstrap = bootstrap_module()
    recipe = {
        "contract_kind": "novcheck-tool-recipe-v1",
        "schema_version": 1,
        "profile": "clang_plan",
        "argv": list(argv),
        "source_digests": {},
        "output_paths": [],
        "timeout_seconds": 30,
        "cleanup_seconds": 5,
        "admission_identity": "11" * 32,
        "plan_receipt": None,
    }
    with pytest.raises(ValueError):
        bootstrap.validate_tool_recipe(recipe, root=tmp_path, evidence=tmp_path / "e")
    assert not (tmp_path / "e").exists()


def test_startup_budget_includes_constructor_and_reserves_cleanup():
    bootstrap = bootstrap_module()
    assert (
        bootstrap.startup_deadline_ns(
            now_ns=10_000_000_000,
            owner_deadline_ns=17_000_000_000,
            cleanup_ns=3_000_000_000,
        )
        == 14_000_000_000
    )
    assert (
        bootstrap.startup_deadline_ns(
            now_ns=10_000_000_000,
            owner_deadline_ns=30_000_000_000,
            cleanup_ns=3_000_000_000,
        )
        == 15_000_000_000
    )
    with pytest.raises(ValueError):
        bootstrap.startup_deadline_ns(now_ns=10, owner_deadline_ns=12, cleanup_ns=3)


def test_bootstrap_contract_rejects_extra_fields_and_nonfinite_budgets(tmp_path):
    bootstrap = bootstrap_module()
    for value in (float("nan"), float("inf"), 0, -1, True):
        with pytest.raises(ValueError):
            bootstrap.validate_tool_recipe(
                {"timeout_seconds": value, "arbitrary_command": ["true"]},
                root=tmp_path,
                evidence=Path(tmp_path / "e"),
            )


def test_tool_recipe_rejects_changed_inputs_and_outside_outputs(tmp_path):
    import hashlib

    bootstrap = bootstrap_module()
    source = tmp_path / "tests/fixtures/test_cohort/tool_probe.c"
    source.parent.mkdir(parents=True)
    source.write_text("int main(void) { return 0; }")
    evidence = tmp_path / "e"
    recipe = {
        "contract_kind": "novcheck-tool-recipe-v1",
        "schema_version": 1,
        "profile": "clang_plan",
        "argv": [str(bootstrap.CLANG), "-###", "-c", str(source), "-o", str(evidence / "probe.o")],
        "source_digests": {str(source): hashlib.sha256(source.read_bytes()).hexdigest()},
        "output_paths": [str(evidence / "probe.o")],
        "timeout_seconds": 30,
        "cleanup_seconds": 5,
        "admission_identity": "11" * 32,
        "plan_receipt": None,
    }
    assert bootstrap.validate_tool_recipe(recipe, root=tmp_path, evidence=evidence)["argv"]
    source.write_text("int main(void) { return 7; }")
    with pytest.raises(ValueError, match="source"):
        bootstrap.validate_tool_recipe(recipe, root=tmp_path, evidence=evidence)
    recipe["source_digests"][str(source)] = hashlib.sha256(source.read_bytes()).hexdigest()
    recipe["output_paths"] = [str(tmp_path.parent / "escape")]
    with pytest.raises(ValueError, match="output"):
        bootstrap.validate_tool_recipe(recipe, root=tmp_path, evidence=evidence)


def test_git_metadata_accepts_only_the_two_original_source_argv_shapes():
    bootstrap = bootstrap_module()
    producer = getattr(bootstrap, "git_metadata_argv", None)
    assert callable(producer), "missing fixed original metadata command producer"
    root = Path.cwd()
    expected = (
        (
            "git",
            "--no-optional-locks",
            "-C",
            str(root),
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "-z",
        ),
        ("git", "--no-optional-locks", "-C", str(root), "rev-parse", "HEAD"),
    )
    assert set(producer(root)) == set(expected)


def test_stdlib_metadata_profile_is_exactly_uname_and_current_interpreter_file(tmp_path):
    bootstrap = bootstrap_module()
    assert bootstrap.system_metadata_argv(tmp_path / "interpreter") == (
        ("uname", "-p"),
        ("file", "-b", str((tmp_path / "interpreter").resolve())),
    )


def test_fixed_host_probe_environment_keeps_explicit_pytest_plugin_policy():
    import importlib

    probes = importlib.import_module("scripts.recovery.test_cohort.entry_probes")
    factory = getattr(probes, "fixed_entry_environment", None)
    assert callable(factory), "missing fixed host environment producer"
    environment = factory(control="host-negative-preflight", seed="2", capability_fd=17)
    assert environment["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] == "1"
    assert environment["NOVCHECK_COHORT_STARTUP_FD"] == "17"
    assert environment["PYTHONHASHSEED"] == "2"
    assert "PYTEST_ADDOPTS" not in environment and "PYTEST_PLUGINS" not in environment
