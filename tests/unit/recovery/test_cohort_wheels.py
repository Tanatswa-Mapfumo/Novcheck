"""Guest inputs must be compatible locked wheels, with no source-build fallback."""

import pytest

from tests.unit.recovery.test_cohort_models import cohort_module


def wheel(filename, digest="11" * 32):
    return {
        "url": "https://files.pythonhosted.org/packages/fixture/" + filename,
        "hash": "sha256:" + digest,
    }


def package(wheels):
    return {
        "name": "pydantic-core",
        "version": "2.0.0",
        "source": {"registry": "https://pypi.org/simple"},
        "wheels": wheels,
    }


def requirement(digest="11" * 32):
    return "pydantic-core==2.0.0 \\\n    --hash=sha256:" + digest + "\n"


def test_linux_wheel_selection_uses_the_actual_guest_abi_arch_and_both_hash_bindings():
    chosen = "pydantic_core-2.0.0-cp312-cp312-manylinux_2_17_aarch64.whl"
    lock = {
        "package": [
            package(
                [
                    wheel("pydantic_core-2.0.0-cp312-cp312-macosx_11_0_arm64.whl"),
                    wheel("pydantic_core-2.0.0-cp313-cp313-manylinux_2_17_aarch64.whl"),
                    wheel(chosen),
                ]
            )
        ]
    }
    artifacts = cohort_module("wheels").select_linux_wheels(lock, requirement())
    assert len(artifacts) == 1 and artifacts[0].filename == chosen
    assert artifacts[0].sha256 == "11" * 32 and artifacts[0].kind == "project_wheel"


@pytest.mark.parametrize(
    "filename",
    [
        "pydantic_core-2.0.0-cp313-cp313-manylinux_2_17_aarch64.whl",
        "pydantic_core-2.0.0-cp312-cp312-manylinux_2_17_x86_64.whl",
        "pydantic_core-2.0.0-cp312-cp312-musllinux_1_2_aarch64.whl",
        "pydantic_core-2.0.0-cp312-cp312-manylinux_2_5_aarch64.whl",
    ],
)
def test_incompatible_wheel_cannot_trigger_an_sdist_or_platform_fallback(filename):
    lock = {"package": [package([wheel(filename)])]}
    with pytest.raises(ValueError, match="compatible"):
        cohort_module("wheels").select_linux_wheels(lock, requirement())


def test_windows_marker_is_ignored_and_universal_wheel_is_accepted_for_linux():
    lock = {
        "package": [
            {
                "name": "anyio",
                "version": "4.0.0",
                "source": {"registry": "https://pypi.org/simple"},
                "wheels": [wheel("anyio-4.0.0-py3-none-any.whl")],
            }
        ]
    }
    text = (
        "anyio==4.0.0 --hash=sha256:" + "11" * 32 + "\n"
        "colorama==0.4.6 ; sys_platform == 'win32' --hash=sha256:" + "22" * 32 + "\n"
    )
    selected = cohort_module("wheels").select_linux_wheels(lock, text)
    assert len(selected) == 1 and selected[0].name == "anyio"


@pytest.mark.parametrize("fault", ["hash", "registry", "version", "sdist_only", "url"])
def test_guest_wheel_cannot_escape_the_frozen_export_and_publisher_inputs(fault):
    value = package([wheel("pydantic_core-2.0.0-cp312-cp312-manylinux_2_17_aarch64.whl")])
    if fault == "hash":
        value["wheels"][0]["hash"] = "sha256:" + "22" * 32
    elif fault == "registry":
        value["source"] = {"git": "https://untrusted.invalid/repository"}
    elif fault == "version":
        value["version"] = "2.1.0"
    elif fault == "sdist_only":
        value["wheels"] = []
        value["sdist"] = {"url": "https://files.pythonhosted.org/fixture/source.tar.gz"}
    else:
        value["wheels"][0]["url"] = "file:///private/host-file.whl"
    with pytest.raises(ValueError):
        cohort_module("wheels").select_linux_wheels({"package": [value]}, requirement())
