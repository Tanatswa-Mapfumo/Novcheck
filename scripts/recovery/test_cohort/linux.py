"""Exact helper-free offline TCG command construction; no execution on import."""

from pathlib import Path

QEMU_PREFIX = Path("/opt/homebrew/Cellar/qemu/11.1.1")
QEMU = QEMU_PREFIX / "bin/qemu-system-aarch64"
QEMU_DATA = QEMU_PREFIX / "share/qemu"


def _safe_path(path: Path) -> str:
    value = str(path)
    if not path.is_absolute() or any(character in value for character in (",", "\0", "\n")):
        raise ValueError("absolute unambiguous QEMU artifact path required")
    if any(part in {".", ".."} for part in value.split("/")):
        raise ValueError("canonical QEMU artifact path required")
    return value


def qemu_argv(*, overlay: Path, seed_iso: Path, serial: Path) -> tuple[str, ...]:
    return (
        str(QEMU),
        "-machine",
        "virt-11.1",
        "-cpu",
        "cortex-a57",
        "-accel",
        "tcg,thread=single",
        "-m",
        "2048",
        "-L",
        str(QEMU_DATA),
        "-bios",
        str(QEMU_DATA / "edk2-aarch64-code.fd"),
        "-display",
        "none",
        "-monitor",
        "none",
        "-nic",
        "none",
        "-no-reboot",
        "-drive",
        "file=" + _safe_path(overlay) + ",if=virtio,format=qcow2",
        "-drive",
        "file=" + _safe_path(seed_iso) + ",if=virtio,media=cdrom,readonly=on,format=raw",
        "-serial",
        "file:" + _safe_path(serial),
    )


def _drive_path(value: str, suffix: str) -> Path:
    if not value.startswith("file=") or not value.endswith(suffix):
        raise ValueError("unapproved QEMU drive backend")
    return Path(value[5 : -len(suffix)])


def validate_qemu_argv(argv: tuple[str, ...]) -> tuple[str, ...]:
    if len(argv) != 26 or not argv[25].startswith("file:"):
        raise ValueError("unapproved QEMU helper, accelerator, network or timing option")
    expected = qemu_argv(
        overlay=_drive_path(argv[21], ",if=virtio,format=qcow2"),
        seed_iso=_drive_path(argv[23], ",if=virtio,media=cdrom,readonly=on,format=raw"),
        serial=Path(argv[25][5:]),
    )
    if argv != expected:
        raise ValueError("QEMU command differs from the exact offline TCG recipe")
    return argv
