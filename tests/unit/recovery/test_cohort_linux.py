"""Pinned Linux preparation must preserve scope, containment and unknowns."""

import hashlib
import io
import json
import tarfile
from pathlib import Path

import pytest

from tests.unit.recovery.test_cohort_models import cohort_module

PLAN = Path("docs/superpowers/plans/2026-11-25-private-alpha-runner-runtime-artifacts.json")


@pytest.mark.parametrize("fault", ["digest", "upgrade", "package", "url"])
def test_provisioning_rejects_unknown_digest_or_unlisted_upgrade(tmp_path, fault):
    provision = cohort_module("provision")
    approved = provision.load_provisioning_plan(PLAN)
    assert approved.qemu_version == "11.1.1"
    value = json.loads(PLAN.read_bytes())
    if fault == "digest":
        value["homebrew_changes"][0]["bottle"]["sha256"] = "00" * 32
    elif fault == "upgrade":
        value["protected_existing_changes"]["xz"]["to"] = "99.0"
    elif fault == "package":
        value["homebrew_changes"][0]["name"] = "unlisted"
    else:
        value["linux_image"]["url"] = "https://untrusted.invalid/replacement.img"
    changed = tmp_path / "changed-plan.json"
    changed.write_text(json.dumps(value))
    with pytest.raises(ValueError):
        provision.load_provisioning_plan(changed)


@pytest.mark.parametrize(
    ("name", "kind", "target"),
    [
        ("../outside", "file", ""),
        ("/absolute", "file", ""),
        ("keg/../../outside", "file", ""),
        ("keg/link", "symlink", "../../outside"),
        ("keg/link", "hardlink", "/absolute"),
    ],
)
def test_archive_paths_cannot_escape_staging(name, kind, target):
    provision = cohort_module("provision")
    with pytest.raises(ValueError):
        provision.validate_archive_member(name, kind=kind, target=target)
    assert str(provision.validate_archive_member("qemu/11.1.1/bin/tool", kind="file")) == (
        "qemu/11.1.1/bin/tool"
    )


@pytest.mark.parametrize(
    "extra",
    [
        ("-accel", "hvf"),
        ("-daemonize",),
        ("-nic", "user"),
        ("-icount", "auto"),
        ("-chardev", "socket,id=helper,path=/tmp/helper"),
    ],
)
def test_linux_argv_forbids_helpers_hvf_daemon_network_icount(tmp_path, extra):
    linux = cohort_module("linux")
    argv = linux.qemu_argv(
        overlay=tmp_path / "disk.qcow2", seed_iso=tmp_path / "seed.iso", serial=tmp_path / "serial"
    )
    assert "tcg,thread=single" in argv and "virt-11.1" in argv
    assert linux.validate_qemu_argv(argv) == argv
    with pytest.raises(ValueError):
        linux.validate_qemu_argv(argv + extra)


@pytest.mark.parametrize("changed", ["Cellar/pcre2/10.47_1/lib/old", "bin/unrelated"])
def test_original_keg_and_unrelated_link_changes_are_rejected(changed):
    provision = cohort_module("provision")
    before = {
        "Cellar/pcre2/10.47_1/lib/old": "sha256:original",
        "bin/unrelated": "link:../Cellar/unrelated/1/bin/tool",
        "opt/pcre2": "link:../Cellar/pcre2/10.47_1",
    }
    after = before | {"opt/pcre2": "link:../Cellar/pcre2/10.48"}
    provision.verify_prefix_preservation(before, after, allowed_links=("opt/pcre2",))
    after[changed] = "changed"
    with pytest.raises(ValueError):
        provision.verify_prefix_preservation(before, after, allowed_links=("opt/pcre2",))


def test_provisioning_stage_deadlines_clip_to_enclosing_budget():
    provision = cohort_module("provision")
    budget = provision.provisioning_deadlines(
        run_started_ns=1_000_000_000,
        now_ns=881_000_000_000,
        stage="staging",
        enclosing_deadline_ns=1_801_000_000_000,
    )
    assert budget.cleanup_deadline_ns == 901_000_000_000
    assert budget.work_deadline_ns == 891_000_000_000
    assert budget.cleanup_deadline_ns - 881_000_000_000 < 180_000_000_000
    with pytest.raises(ValueError):
        provision.provisioning_deadlines(
            run_started_ns=1_000_000_000,
            now_ns=901_000_000_000,
            stage="staging",
            enclosing_deadline_ns=1_801_000_000_000,
        )


def test_lost_installer_observation_preserves_partial_results_and_fence(tmp_path):
    provision = cohort_module("provision")
    partial = tmp_path / "partially-installed-keg"
    partial.mkdir()
    observations = (
        {
            "job_id": "installer-01",
            "actual_pid": 407,
            "raw_wait": None,
            "normal_completion": False,
            "helpers_accounted": False,
            "forced_stop": True,
        },
    )
    outcome = provision.evaluate_provisioning_jobs(observations, partial_paths=(partial,))
    assert outcome.state == "INCOMPLETE" and outcome.retain_fence
    assert outcome.jobs[0].raw_wait is None
    assert outcome.partial_paths == (partial,) and partial.is_dir()
    observed_root_only = observations[0] | {"raw_wait": (407, 0)}
    assert (
        provision.evaluate_provisioning_jobs((observed_root_only,), partial_paths=(partial,)).state
        == "INCOMPLETE"
    )


def test_fast_staging_does_not_expand_the_sixty_second_dry_run_stage():
    budget = cohort_module("provision").provisioning_deadlines(
        run_started_ns=1_000_000_000,
        stage_started_ns=51_000_000_000,
        now_ns=51_000_000_000,
        stage="dry_run",
        enclosing_deadline_ns=1_801_000_000_000,
    )
    assert budget.cleanup_deadline_ns == 111_000_000_000
    assert budget.work_deadline_ns == 81_000_000_000


def test_streamed_artifact_is_verified_before_publication_and_preserves_bad_bytes(tmp_path):
    provision = cohort_module("provision")
    payload = b"publisher bytes\0" * 1000
    digest = hashlib.sha256(payload).hexdigest()
    target = tmp_path / "verified-artifact"
    receipt = provision.stage_artifact_stream(io.BytesIO(payload), target, expected_sha256=digest)
    assert receipt.verified and receipt.actual_sha256 == digest
    assert receipt.byte_count == len(payload) and target.read_bytes() == payload
    bad = tmp_path / "bad-artifact"
    with pytest.raises(ValueError, match="digest"):
        provision.stage_artifact_stream(io.BytesIO(b"wrong"), bad, expected_sha256=digest)
    assert not bad.exists() and (tmp_path / "bad-artifact.partial").read_bytes() == b"wrong"


def test_archive_rejects_escape_before_extracting_any_member(tmp_path):
    provision = cohort_module("provision")
    archive = tmp_path / "bottle.tar.gz"
    with tarfile.open(archive, "w:gz") as output:
        good = tarfile.TarInfo("keg/1/file")
        good.size = 2
        output.addfile(good, io.BytesIO(b"ok"))
        bad = tarfile.TarInfo("keg/1/escape")
        bad.type = tarfile.SYMTYPE
        bad.linkname = "../../../outside"
        output.addfile(bad)
    destination = tmp_path / "unpacked"
    with pytest.raises(ValueError, match="staging"):
        provision.extract_archive_safely(
            archive, destination, expected_sha256=hashlib.sha256(archive.read_bytes()).hexdigest()
        )
    assert not destination.exists() and not (tmp_path / "outside").exists()


def test_artifact_staging_requires_current_scope_authority_before_io(tmp_path):
    provision = cohort_module("provision")
    plan = provision.load_provisioning_plan(PLAN)
    destination = tmp_path / "artifacts"
    with pytest.raises(ValueError, match="authority"):
        provision.stage_artifacts(plan, destination=destination)
    assert not destination.exists()


def test_bottle_names_preserve_exact_version_revision_and_platform_tag():
    provision = cohort_module("provision")
    artifacts = provision.planned_artifacts(provision.load_provisioning_plan(PLAN))
    names = {item.name: item.filename for item in artifacts}
    assert names["qemu"] == "qemu--11.1.1.arm64_tahoe.bottle.tar.gz"
    assert names["gnutls"] == "gnutls--3.8.13_2.arm64_tahoe.bottle.tar.gz"
    assert len(artifacts) == 19


def test_install_order_requires_all_external_dependencies_and_preserves_pinned_set():
    provision = cohort_module("provision")
    plan = provision.load_provisioning_plan(PLAN)
    changes = {package.name for package in plan.homebrew_changes}
    external = {dep for package in plan.homebrew_changes for dep in package.dependencies} - changes
    installed = dict.fromkeys(external, "preserved-existing-keg")
    order = provision.dependency_order(plan, installed=installed)
    names = [package.name for package in order]
    assert len(names) == 17 and set(names) == changes
    assert names.index("glib") < names.index("qemu")
    assert names.index("libidn2") < names.index("gnutls")
    installed.pop(sorted(external)[0])
    with pytest.raises(ValueError, match="dependency"):
        provision.dependency_order(plan, installed=installed)


@pytest.mark.parametrize(("status", "expected"), [(0, "PASSED"), (256, "FAILED")])
def test_known_normal_installer_completion_keeps_its_actual_status(status, expected):
    outcome = cohort_module("provision").evaluate_provisioning_jobs(
        (
            {
                "job_id": "installer-01",
                "actual_pid": 407,
                "raw_wait": (407, status),
                "normal_completion": True,
                "helpers_accounted": True,
                "forced_stop": False,
            },
        ),
        partial_paths=(),
    )
    assert outcome.state == expected and not outcome.retain_fence
    assert outcome.jobs[0].raw_wait == (407, status)


def test_verified_safe_archive_extracts_only_into_fresh_owned_destination(tmp_path):
    provision = cohort_module("provision")
    archive = tmp_path / "bottle.tar.gz"
    with tarfile.open(archive, "w:gz") as output:
        member = tarfile.TarInfo("keg/1/bin/tool")
        member.mode = 0o755
        member.size = 2
        output.addfile(member, io.BytesIO(b"ok"))
    destination = tmp_path / "unpacked"
    provision.extract_archive_safely(
        archive, destination, expected_sha256=hashlib.sha256(archive.read_bytes()).hexdigest()
    )
    assert (destination / "keg/1/bin/tool").read_bytes() == b"ok"
    with pytest.raises(ValueError, match="fresh"):
        provision.extract_archive_safely(
            archive, destination, expected_sha256=hashlib.sha256(archive.read_bytes()).hexdigest()
        )
    other = tmp_path / "other"
    with pytest.raises(ValueError, match="digest"):
        provision.extract_archive_safely(archive, other, expected_sha256="00" * 32)
    assert not other.exists()


@pytest.mark.parametrize("fault", ["design_only", "manifest", "extra"])
def test_execution_authority_requires_exact_full_scope_approval(tmp_path, fault):
    provision = cohort_module("provision")
    fixture = Path("tests/fixtures/test_cohort/provisioning-owner-approval.json")
    owner = provision.load_provisioning_authorization(fixture)
    assert owner.approved_scope == (
        "INLINE_P0_P7_IMPLEMENTATION_AND_QUALIFICATION_INCLUDING_CONDITIONAL_LINUX_PROVISIONING"
    )
    changed = json.loads(fixture.read_bytes())
    if fault == "design_only":
        changed["approved_scope"] = "DESIGN_AND_PLANNING_ONLY"
    elif fault == "manifest":
        changed["linux_manifest_sha256"] = "00" * 32
    else:
        changed["unlisted_upgrade_authorized"] = True
    path = tmp_path / "unapproved.json"
    path.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="approval"):
        provision.load_provisioning_authorization(path)


@pytest.mark.parametrize("fault", [None, "formula", "arch", "version", "foreign_package"])
def test_bottle_metadata_binds_publisher_formula_and_exact_keg(tmp_path, fault):
    provision = cohort_module("provision")
    staging, keg, package, archive, official, _ = authenticated_bottle(
        tmp_path, different_official=False, receipt_fault=fault
    )
    if fault == "formula":
        (keg / ".brew" / (package.name + ".rb")).write_bytes(b"unapproved formula")
    elif fault == "foreign_package":
        (staging / "unlisted-package").mkdir()
    if fault is None:
        result = provision.inspect_bottle_metadata(
            staging, package, archive=archive, official_formula=official
        )
        assert result.formula_sha256 == package.source_sha256
        assert result.package == package.name and result.keg == keg
    else:
        with pytest.raises(ValueError):
            provision.inspect_bottle_metadata(
                staging, package, archive=archive, official_formula=official
            )


def authenticated_bottle(tmp_path, *, different_official=True, receipt_fault=None):
    provision = cohort_module("provision")
    original = provision.load_provisioning_plan(PLAN).homebrew_changes[1]
    embedded = b"class Fixture < Formula\nend\n"
    official = embedded + (b"# published bottle metadata\n" if different_official else b"")
    published = tmp_path / "published.rb"
    published.write_bytes(official)
    staging = tmp_path / "unpacked"
    version = original.version + (f"_{original.revision}" if original.revision else "")
    keg = staging / original.name / version
    (keg / ".brew").mkdir(parents=True)
    (keg / ".brew" / (original.name + ".rb")).write_bytes(embedded)
    receipt = {
        "arch": "x86_64" if receipt_fault == "arch" else "arm64",
        "built_as_bottle": True,
        "source": {
            "versions": {"stable": "99.0" if receipt_fault == "version" else original.version}
        },
    }
    (keg / "INSTALL_RECEIPT.json").write_text(json.dumps(receipt))
    archive = tmp_path / "bottle.tar.gz"
    with tarfile.open(archive, "w:gz") as output:
        output.add(staging / original.name, arcname=original.name)
    package = original.model_copy(
        update={
            "source_sha256": hashlib.sha256(official).hexdigest(),
            "bottle": original.bottle.model_copy(
                update={"sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}
            ),
        }
    )
    return staging, keg, package, archive, published, embedded


@pytest.mark.parametrize("fault", [None, "archive", "official", "extracted_receipt"])
def test_embedded_bottle_formula_and_published_formula_keep_independent_pinned_hashes(
    tmp_path, fault
):
    provision = cohort_module("provision")
    staging, keg, package, archive, official, embedded = authenticated_bottle(tmp_path)
    assert hashlib.sha256(embedded).hexdigest() != package.source_sha256
    if fault == "archive":
        archive.write_bytes(archive.read_bytes() + b"unapproved bytes")
    elif fault == "official":
        official.write_bytes(b"unapproved published formula")
    elif fault == "extracted_receipt":
        receipt = keg / "INSTALL_RECEIPT.json"
        receipt.write_bytes(receipt.read_bytes() + b"\n")
    if fault is None:
        observed = provision.inspect_bottle_metadata(
            staging, package, archive=archive, official_formula=official
        )
        assert observed.formula_sha256 == hashlib.sha256(embedded).hexdigest()
        assert observed.official_formula_sha256 == package.source_sha256
        assert observed.archive_sha256 == package.bottle.sha256
    else:
        with pytest.raises(ValueError):
            provision.inspect_bottle_metadata(
                staging, package, archive=archive, official_formula=official
            )


def frozen_formula_metadata(plan):
    path = Path("tests/fixtures/test_cohort/frozen-formula-metadata.json")
    metadata = json.loads(path.read_bytes())
    assert {item["name"] for item in metadata["formulae"]} == {
        package.name for package in plan.homebrew_changes
    }
    return metadata


def test_official_formula_sources_use_frozen_core_commit_paths_and_manifest_hashes():
    provision = cohort_module("provision")
    plan = provision.load_provisioning_plan(PLAN)
    metadata = frozen_formula_metadata(plan)
    artifacts = provision.formula_metadata_artifacts(plan, metadata)
    assert len(artifacts) == 17
    qemu = next(item for item in artifacts if item.name == "qemu")
    assert qemu.url == (
        "https://raw.githubusercontent.com/Homebrew/homebrew-core/"
        "87b31c623462c05a194d2d73a964e25cfe1ab9a0/Formula/q/qemu.rb"
    )
    assert qemu.sha256 == plan.homebrew_changes[0].source_sha256
    assert qemu.filename == "qemu.rb" and qemu.kind == "homebrew_formula"


def test_lib_formula_source_paths_come_from_the_frozen_snapshot():
    provision = cohort_module("provision")
    plan = provision.load_provisioning_plan(PLAN)
    artifacts = provision.formula_metadata_artifacts(plan, frozen_formula_metadata(plan))
    ssh = next(item for item in artifacts if item.name == "libssh")
    assert ssh.url.endswith("/Formula/lib/libssh.rb")
    assert not ssh.url.endswith("/Formula/l/libssh.rb")


@pytest.mark.parametrize(
    "fault", ["checksum", "commit", "path", "version", "post", "service", "extra"]
)
def test_formula_metadata_cannot_substitute_latest_sources_hooks_or_services(fault):
    provision = cohort_module("provision")
    plan = provision.load_provisioning_plan(PLAN)
    metadata = frozen_formula_metadata(plan)
    qemu = metadata["formulae"][0]
    if fault == "checksum":
        qemu["ruby_source_checksum"]["sha256"] = "00" * 32
    elif fault == "commit":
        qemu["tap_git_head"] = "11" * 20
    elif fault == "path":
        qemu["ruby_source_path"] = "../unlisted.rb"
    elif fault == "version":
        qemu["versions"]["stable"] = "99.0"
    elif fault == "post":
        qemu["post_install_steps"] = [{"type": "shell", "command": "unapproved"}]
    elif fault == "service":
        qemu["service"] = {"run": "unapproved daemon"}
    else:
        metadata["formulae"].append(qemu.copy())
    with pytest.raises(ValueError):
        provision.formula_metadata_artifacts(plan, metadata)
