"""NoCloud media has explicit ISO/Joliet wire structure and immutable inputs."""

import hashlib
import stat
import struct
from datetime import UTC, datetime

import pytest

from tests.unit.recovery.test_cohort_models import cohort_module

SECTOR = 2048
STAMP = datetime(2026, 11, 25, 12, tzinfo=UTC)


def inputs(tmp_path):
    content = {
        "meta-data": b"instance-id: novcheck-fixture\n",
        "user-data": b"#cloud-config\n",
        "source.tar": b"source bytes\0" * 1000,
    }
    paths = {}
    for name, data in content.items():
        path = tmp_path / name
        path.write_bytes(data)
        paths[name] = path
    return paths, content


def read_joliet_root(data):
    descriptor = data[17 * SECTOR : 18 * SECTOR]
    assert descriptor[:7] == b"\x02CD001\x01" and descriptor[88:91] == b"%/E"
    extent = struct.unpack_from("<I", descriptor, 158)[0]
    length = struct.unpack_from("<I", descriptor, 166)[0]
    directory = data[extent * SECTOR : extent * SECTOR + length]
    observed = {}
    offset = 0
    while offset < length:
        size = directory[offset]
        if not size:
            offset = (offset // SECTOR + 1) * SECTOR
            continue
        record = directory[offset : offset + size]
        assert offset // SECTOR == (offset + size - 1) // SECTOR
        name = record[33 : 33 + record[32]]
        if name not in (b"\x00", b"\x01"):
            file_extent = struct.unpack_from("<I", record, 2)[0]
            file_length = struct.unpack_from("<I", record, 10)[0]
            assert file_extent == struct.unpack_from(">I", record, 6)[0]
            assert file_length == struct.unpack_from(">I", record, 14)[0]
            assert (file_extent * SECTOR + file_length) <= len(data)
            observed[name.decode("utf-16-be").removesuffix(";1")] = data[
                file_extent * SECTOR : file_extent * SECTOR + file_length
            ]
        offset += size
    return observed


def test_nocloud_iso_has_valid_descriptor_numbers_exact_names_and_payloads(tmp_path):
    paths, content = inputs(tmp_path)
    before = {name: (path.read_bytes(), path.stat().st_mode) for name, path in paths.items()}
    target = tmp_path / "seed.iso"
    receipt = cohort_module("media").write_nocloud_iso(paths, destination=target, timestamp=STAMP)
    data = target.read_bytes()
    primary = data[16 * SECTOR : 17 * SECTOR]
    assert primary[:7] == b"\x01CD001\x01" and primary[40:72].rstrip() == b"CIDATA"
    assert struct.unpack_from("<I", primary, 80)[0] == len(data) // SECTOR
    assert struct.unpack_from(">I", primary, 84)[0] == len(data) // SECTOR
    assert struct.unpack_from("<H", primary, 128)[0] == SECTOR
    assert struct.unpack_from(">H", primary, 130)[0] == SECTOR
    assert data[18 * SECTOR : 18 * SECTOR + 7] == b"\xffCD001\x01"
    assert read_joliet_root(data) == content
    assert receipt.sha256 == hashlib.sha256(data).hexdigest()
    assert stat.S_IMODE(target.stat().st_mode) == 0o444
    assert before == {
        name: (path.read_bytes(), path.stat().st_mode) for name, path in paths.items()
    }


def test_nocloud_media_is_reproducible_for_frozen_inputs_and_utc_time(tmp_path):
    paths, _ = inputs(tmp_path)
    media = cohort_module("media")
    one = media.write_nocloud_iso(paths, destination=tmp_path / "one.iso", timestamp=STAMP)
    two = media.write_nocloud_iso(paths, destination=tmp_path / "two.iso", timestamp=STAMP)
    assert one.sha256 == two.sha256


@pytest.mark.parametrize("name", ["../escape", "folder/file", "bad;1", "bad\0name", "."])
def test_nocloud_flat_namespace_rejects_escape_before_creating_output(tmp_path, name):
    paths, _ = inputs(tmp_path)
    paths[name] = paths["source.tar"]
    target = tmp_path / "seed.iso"
    with pytest.raises(ValueError):
        cohort_module("media").write_nocloud_iso(paths, destination=target, timestamp=STAMP)
    assert not target.exists() and not (tmp_path / "seed.iso.partial").exists()


def test_nocloud_requires_metadata_and_an_aware_timestamp(tmp_path):
    paths, _ = inputs(tmp_path)
    media = cohort_module("media")
    with pytest.raises(ValueError):
        media.write_nocloud_iso(
            {"user-data": paths["user-data"]}, destination=tmp_path / "missing.iso", timestamp=STAMP
        )
    with pytest.raises(ValueError):
        media.write_nocloud_iso(
            paths, destination=tmp_path / "naive.iso", timestamp=STAMP.replace(tzinfo=None)
        )
    assert not (tmp_path / "missing.iso").exists() and not (tmp_path / "naive.iso").exists()


def test_nocloud_refuses_existing_outputs_and_indirect_inputs(tmp_path):
    paths, _ = inputs(tmp_path)
    media = cohort_module("media")
    target = tmp_path / "existing.iso"
    target.write_bytes(b"preserved work")
    with pytest.raises(ValueError, match="fresh"):
        media.write_nocloud_iso(paths, destination=target, timestamp=STAMP)
    assert target.read_bytes() == b"preserved work"
    link = tmp_path / "indirect"
    link.symlink_to(paths["source.tar"])
    paths["source.tar"] = link
    with pytest.raises(ValueError):
        media.write_nocloud_iso(paths, destination=tmp_path / "indirect.iso", timestamp=STAMP)
    assert not (tmp_path / "indirect.iso").exists()
