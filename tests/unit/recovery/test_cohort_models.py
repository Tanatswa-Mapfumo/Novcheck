"""Startup capabilities must reject malformed or foreign control authority."""

import importlib
import struct

import pytest


def cohort_module(name):
    try:
        return importlib.import_module(f"scripts.recovery.test_cohort.{name}")
    except ModuleNotFoundError as exc:
        pytest.fail(f"approved cohort interface is not implemented: {exc.name}")


def frame_values():
    return {
        "role": 2,
        "run_nonce": "11" * 32,
        "birth_nonce": "22" * 32,
        "source_sha256": "33" * 32,
        "environment_sha256": "44" * 32,
        "argv_sha256": "55" * 32,
        "helper_sha256": "66" * 32,
        "guard_sha256": "77" * 32,
        "outer_deadline_ns": 200_000_000_000,
        "startup_deadline_ns": 100_000_000_000,
        "descriptors": [
            {"kind": kind, "fd": kind + 9, "device": 1, "inode": kind + 20} for kind in range(1, 8)
        ],
        "paths": [{"kind": kind, "path": f"/qualified/path{kind}"} for kind in range(1, 7)],
    }


def test_frame_round_trip_and_rejects_truncation_foreign_role_extra_bytes():
    models, wire = cohort_module("models"), cohort_module("wire")
    frame = models.StartupFrameV1.model_validate(frame_values())
    encoded = wire.encode_frame(frame)
    assert encoded[:12] == b"NVCHKCF1\x00\x00\x00\x01"
    assert struct.unpack(">I", encoded[12:16])[0] == len(encoded) - 16
    assert wire.decode_frame(encoded) == frame
    for bad in (encoded[:-1], encoded + b"x", encoded[:16], b"x" * 65537):
        with pytest.raises(ValueError):
            wire.decode_frame(bad)
    foreign_role = encoded[:16] + struct.pack(">I", 999) + encoded[20:]
    with pytest.raises(ValueError):
        wire.decode_frame(foreign_role)


@pytest.mark.parametrize("mutation", ["extra", "stdio", "duplicate", "bad_deadline", "nul"])
def test_invalid_startup_authority_is_rejected(mutation):
    models = cohort_module("models")
    values = frame_values()
    if mutation == "extra":
        values["memory_cap"] = 1
    elif mutation == "stdio":
        values["descriptors"][0]["fd"] = 1
    elif mutation == "duplicate":
        values["descriptors"][1]["fd"] = values["descriptors"][0]["fd"]
    elif mutation == "bad_deadline":
        values["startup_deadline_ns"] = values["outer_deadline_ns"] + 1
    else:
        values["paths"][0]["path"] = "/bad\0path"
    with pytest.raises(ValueError):
        models.StartupFrameV1.model_validate(values)


def test_coordinator_cannot_hold_lifetime_writer_and_frames_are_frozen():
    models = cohort_module("models")
    values = frame_values()
    values["role"] = 1
    with pytest.raises(ValueError):
        models.StartupFrameV1.model_validate(values)
    values["descriptors"][2].update(fd=0xFFFFFFFF, device=0, inode=0)
    frame = models.StartupFrameV1.model_validate(values)
    with pytest.raises(ValueError):
        frame.role = 2
    assert frame.descriptors[2].fd == 0xFFFFFFFF


def test_argv_identity_preserves_boundaries_and_raw_filesystem_bytes():
    wire = cohort_module("wire")
    assert wire.argv_digest(("ab", "c")) != wire.argv_digest(("a", "bc"))
    assert wire.argv_digest(("a", "")) != wire.argv_digest(("a",))
    assert wire.argv_digest(("\udcff",)) != wire.argv_digest(("ÿ",))
    with pytest.raises(ValueError):
        wire.argv_digest(("bad\0arg",))
