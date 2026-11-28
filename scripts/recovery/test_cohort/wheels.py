"""Select only frozen CPython 3.12/aarch64 wheels for the pinned Ubuntu guest."""

import re
from collections.abc import Iterator
from urllib.parse import unquote, urlsplit

from packaging.requirements import InvalidRequirement, Requirement
from packaging.tags import Tag, compatible_tags, cpython_tags
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version
from pydantic import ConfigDict

from scripts.recovery.test_cohort.models import FrozenContract
from scripts.recovery.test_cohort.provision_models import ArtifactPinV1


# These are input projections, not a replacement for the retained raw uv.lock.
# uv.lock supplies additional resolver metadata outside this consumer's contract.
class _LockSubset(FrozenContract):
    model_config = ConfigDict(extra="ignore", frozen=True)


class _Wheel(_LockSubset):
    url: str
    hash: str


class _Package(_LockSubset):
    name: str
    version: str
    source: dict[str, str]
    wheels: tuple[_Wheel, ...] = ()


class _Lock(_LockSubset):
    package: tuple[_Package, ...]


_HASH = re.compile(r"--hash=sha256:([0-9a-f]{64})(?=\s|$)")
_LINUX_ENVIRONMENT = {
    "implementation_name": "cpython",
    "implementation_version": "3.12.3",
    "os_name": "posix",
    "platform_machine": "aarch64",
    "platform_release": "",
    "platform_system": "Linux",
    "platform_version": "",
    "python_full_version": "3.12.3",
    "platform_python_implementation": "CPython",
    "python_version": "3.12",
    "sys_platform": "linux",
    "extra": "",
}


def _requirements(text: str) -> Iterator[tuple[Requirement, set[str]]]:
    pending = ""
    for line in text.splitlines():
        piece = line.strip()
        if not piece or piece.startswith("#"):
            continue
        continued = piece.endswith("\\")
        pending += " " + (piece[:-1].rstrip() if continued else piece)
        if continued:
            continue
        hashes = set(_HASH.findall(pending))
        specification = _HASH.sub("", pending).strip()
        pending = ""
        try:
            requirement = Requirement(specification)
        except InvalidRequirement as exc:
            raise ValueError("non-frozen requirement or unsupported export option") from exc
        if requirement.marker is not None and not requirement.marker.evaluate(_LINUX_ENVIRONMENT):
            continue
        specifiers = tuple(requirement.specifier)
        if (
            requirement.url is not None
            or len(specifiers) != 1
            or specifiers[0].operator != "=="
            or "*" in specifiers[0].version
            or not hashes
        ):
            raise ValueError("guest requirements need exact versions and frozen SHA256 hashes")
        yield requirement, hashes
    if pending:
        raise ValueError("truncated frozen requirements continuation")


def _guest_tag_ranks() -> dict[Tag, int]:
    # Ubuntu24.04 is glibc2.39; P6 independently verifies the actual guest runtime.
    platforms = tuple(f"manylinux_2_{minor}_aarch64" for minor in range(39, 16, -1)) + (
        "manylinux2014_aarch64",
        "linux_aarch64",
    )
    tags = list(cpython_tags((3, 12), abis=("cp312",), platforms=platforms))
    tags += compatible_tags((3, 12), interpreter="cp312", platforms=platforms)
    ranks: dict[Tag, int] = {}
    for tag in tags:
        if tag not in ranks:
            ranks[tag] = len(ranks)
    return ranks


def select_linux_wheels(lock_data: object, requirements: str) -> tuple[ArtifactPinV1, ...]:
    lock = _Lock.model_validate(lock_data)
    ranks = _guest_tag_ranks()
    selected: dict[str, ArtifactPinV1] = {}
    for requirement, export_hashes in _requirements(requirements):
        name = canonicalize_name(requirement.name)
        version = Version(next(iter(requirement.specifier)).version)
        packages = [
            package
            for package in lock.package
            if canonicalize_name(package.name) == name and Version(package.version) == version
        ]
        if len(packages) != 1 or packages[0].source != {"registry": "https://pypi.org/simple"}:
            raise ValueError("active requirement is not an unambiguous frozen PyPI package")
        candidates: list[tuple[int, str, ArtifactPinV1]] = []
        for wheel in packages[0].wheels:
            url = urlsplit(wheel.url)
            filename = unquote(url.path.rsplit("/", 1)[-1])
            if (
                url.scheme != "https"
                or url.netloc != "files.pythonhosted.org"
                or url.query
                or url.fragment
                or "/" in filename
                or "\\" in filename
                or re.fullmatch(r"sha256:[0-9a-f]{64}", wheel.hash) is None
            ):
                raise ValueError("unapproved publisher URL, filename or locked wheel hash")
            wheel_name, wheel_version, _, tags = parse_wheel_filename(filename)
            if wheel_name != name or wheel_version != version:
                raise ValueError("wheel identity differs from its frozen package")
            compatible = tags.intersection(ranks)
            if not compatible:
                continue
            digest = wheel.hash.removeprefix("sha256:")
            if digest not in export_hashes:
                raise ValueError("selected wheel hash is absent from the actual frozen export")
            artifact = ArtifactPinV1(
                name=name,
                kind="project_wheel",
                filename=filename,
                url=wheel.url,
                sha256=digest,
            )
            candidates.append((min(ranks[tag] for tag in compatible), filename, artifact))
        if not candidates:
            raise ValueError(
                "no compatible locked Linux wheel; source builds/fallbacks are forbidden"
            )
        artifact = min(candidates, key=lambda candidate: (candidate[0], candidate[1]))[2]
        if name in selected and selected[name] != artifact:
            raise ValueError("conflicting active frozen requirement")
        selected[name] = artifact
    if not selected:
        raise ValueError("no active frozen Linux wheel requirements")
    return tuple(selected[name] for name in sorted(selected))
