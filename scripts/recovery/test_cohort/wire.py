"""Bounded binary startup protocol shared with the native entry."""

import hashlib
import os
import struct
from dataclasses import dataclass

from scripts.recovery.test_cohort.models import (
    BirthIntentV1,
    CohortRunV1,
    RuntimeManifestV1,
    StartupFrameV1,
)

MAGIC = b"NVCHKCF1"
MAX_FRAME = 65536
_DIGEST_FIELDS = (
    "run_nonce",
    "birth_nonce",
    "source_sha256",
    "environment_sha256",
    "argv_sha256",
    "helper_sha256",
    "guard_sha256",
)


def argv_digest(argv: tuple[str, ...]) -> str:
    data = bytearray(struct.pack(">I", len(argv)))
    for argument in argv:
        raw = os.fsencode(argument)
        if b"\0" in raw:
            raise ValueError("NUL in argv")
        data.extend(struct.pack(">I", len(raw)))
        data.extend(raw)
    return hashlib.sha256(data).hexdigest()


def encode_frame(frame: StartupFrameV1) -> bytes:
    payload = bytearray(struct.pack(">I", frame.role))
    for name in _DIGEST_FIELDS:
        payload.extend(bytes.fromhex(getattr(frame, name)))
    payload.extend(
        struct.pack(
            ">QQI", frame.outer_deadline_ns, frame.startup_deadline_ns, len(frame.descriptors)
        )
    )
    for descriptor in frame.descriptors:
        payload.extend(
            struct.pack(
                ">IIQQ", descriptor.kind, descriptor.fd, descriptor.device, descriptor.inode
            )
        )
    payload.extend(struct.pack(">I", len(frame.paths)))
    for path in frame.paths:
        raw = path.path.encode("utf-8")
        payload.extend(struct.pack(">II", path.kind, len(raw)))
        payload.extend(raw)
    result = MAGIC + struct.pack(">II", 1, len(payload)) + payload
    if len(result) > MAX_FRAME:
        raise ValueError("startup frame exceeds control protocol bound")
    return result


def encode_startup(run: CohortRunV1, birth: BirthIntentV1) -> bytes:
    """Bind immutable per-birth endpoint data to its admitted run before encoding."""
    if birth.run_id != run.run_id:
        raise ValueError("foreign birth cannot use this run's startup endpoints")
    frame = StartupFrameV1.model_validate_json(
        (run.evidence_root / "births" / birth.birth_id / "startup-frame.json").read_bytes()
    )
    manifest_bytes = run.runtime_manifest.read_bytes()
    if hashlib.sha256(manifest_bytes).hexdigest() != run.runtime_sha256:
        raise ValueError("startup runtime authority changed")
    runtime = RuntimeManifestV1.model_validate_json(manifest_bytes)
    if (
        frame.run_nonce != run.run_id
        or frame.birth_nonce != birth.birth_id
        or frame.role != birth.role
        or frame.source_sha256 != run.source_sha256
        or frame.environment_sha256 != run.runtime_sha256
        or frame.argv_sha256 != birth.argv_sha256
        or frame.helper_sha256 != runtime.helper_sha256
        or frame.guard_sha256 != runtime.guard_sha256
        or frame.outer_deadline_ns != run.cleanup_deadline_ns
        or frame.startup_deadline_ns > run.owner_deadline_ns
    ):
        raise ValueError("startup endpoints differ from their run/birth authority")
    return encode_frame(frame)


@dataclass
class _Cursor:
    data: bytes
    offset: int = 0

    def take(self, count: int) -> bytes:
        if count < 0 or count > len(self.data) - self.offset:
            raise ValueError("truncated startup frame")
        result = self.data[self.offset : self.offset + count]
        self.offset += count
        return result

    def u32(self) -> int:
        return struct.unpack(">I", self.take(4))[0]

    def u64(self) -> int:
        return struct.unpack(">Q", self.take(8))[0]


def decode_frame(data: bytes) -> StartupFrameV1:
    if not 16 <= len(data) <= MAX_FRAME:
        raise ValueError("invalid startup frame size")
    cursor = _Cursor(data)
    if cursor.take(8) != MAGIC or cursor.u32() != 1 or cursor.u32() != len(data) - 16:
        raise ValueError("unknown startup frame or length")
    values: dict[str, object] = {"role": cursor.u32()}
    for name in _DIGEST_FIELDS:
        values[name] = cursor.take(32).hex()
    values["outer_deadline_ns"] = cursor.u64()
    values["startup_deadline_ns"] = cursor.u64()
    if cursor.u32() != 7:
        raise ValueError("invalid descriptor count")
    values["descriptors"] = [
        {"kind": cursor.u32(), "fd": cursor.u32(), "device": cursor.u64(), "inode": cursor.u64()}
        for _ in range(7)
    ]
    if cursor.u32() != 6:
        raise ValueError("invalid path count")
    paths: list[dict[str, object]] = []
    for _ in range(6):
        kind, size = cursor.u32(), cursor.u32()
        paths.append({"kind": kind, "path": cursor.take(size).decode("utf-8", errors="strict")})
    values["paths"] = paths
    if cursor.offset != len(data):
        raise ValueError("trailing startup bytes")
    frame = StartupFrameV1.model_validate(values)
    if encode_frame(frame) != data:
        raise ValueError("noncanonical startup frame")
    return frame
