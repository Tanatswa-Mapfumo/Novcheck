"""Flat NoCloud ISO/Joliet authoring with ordinary file I/O and no host helpers.

Wire layout references: ECMA-119 and Linux6.8's published ISO descriptor header:
https://ecma-international.org/publications-and-standards/standards/ecma-119/
https://github.com/torvalds/linux/blob/v6.8/include/uapi/linux/iso_fs.h
Actual guest mounting/NoCloud execution remains a separate P6 qualification.
"""

import hashlib
import os
import stat
import struct
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort.provision_models import MediaInputV1, NoCloudMediaV1

SECTOR = 2048


def _both16(value: int) -> bytes:
    return struct.pack("<H", value) + struct.pack(">H", value)


def _both32(value: int) -> bytes:
    if not 0 <= value <= 0xFFFFFFFF:
        raise ValueError("ISO single-extent integer exceeds its wire representation")
    return struct.pack("<I", value) + struct.pack(">I", value)


def _record(name: bytes, extent: int, size: int, stamp: datetime, *, directory: bool) -> bytes:
    length = (33 + len(name) + 1) & ~1
    if length > 255:
        raise ValueError("ISO directory identifier exceeds its wire representation")
    record = bytearray(length)
    record[0] = length
    record[2:10] = _both32(extent)
    record[10:18] = _both32(size)
    record[18:25] = bytes(
        (stamp.year - 1900, stamp.month, stamp.day, stamp.hour, stamp.minute, stamp.second, 0)
    )
    record[25] = 2 if directory else 0
    record[28:32] = _both16(1)
    record[32] = len(name)
    record[33 : 33 + len(name)] = name
    return bytes(record)


def _directory(records: Sequence[bytes]) -> bytes:
    data = bytearray()
    for record in records:
        available = SECTOR - len(data) % SECTOR
        if len(record) > available:
            data.extend(bytes(available))
        data.extend(record)
    data.extend(bytes(-len(data) % SECTOR))
    return bytes(data)


def _path_table(extent: int, *, big_endian: bool) -> bytes:
    endian = ">" if big_endian else "<"
    root = b"\x01\x00" + struct.pack(endian + "IH", extent, 1) + b"\x00\x00"
    return root + bytes(SECTOR - len(root))


def _descriptor(
    *,
    joliet: bool,
    blocks: int,
    root_extent: int,
    root_size: int,
    stamp: datetime,
) -> bytes:
    data = bytearray(SECTOR)
    data[:7] = bytes((2 if joliet else 1,)) + b"CD001\x01"
    encode = "utf-16-be" if joliet else "ascii"
    space = " ".encode(encode)
    data[8:40] = "NOVCHECK".encode(encode).ljust(32, space[:1])
    if joliet:
        data[8:40] = "NOVCHECK".ljust(16).encode(encode)
        data[40:72] = "CIDATA".ljust(16).encode(encode)
        data[88:91] = b"%/E"
    else:
        data[40:72] = b"CIDATA".ljust(32)
    data[80:88] = _both32(blocks)
    data[120:124] = _both16(1)
    data[124:128] = _both16(1)
    data[128:132] = _both16(SECTOR)
    data[132:140] = _both32(10)
    data[140:144] = struct.pack("<I", 21 if joliet else 19)
    data[148:152] = struct.pack(">I", 22 if joliet else 20)
    data[156:190] = _record(b"\x00", root_extent, root_size, stamp, directory=True)
    for start, end in ((190, 318), (318, 446), (446, 574), (574, 702)):
        data[start:end] = (" " * ((end - start) // len(space))).encode(encode)
    data[702:813] = b" " * 111
    moment = (stamp.strftime("%Y%m%d%H%M%S") + "00").encode("ascii") + b"\x00"
    data[813:830] = moment
    data[830:847] = moment
    data[847:864] = b"0000000000000000\x00"
    data[864:881] = moment
    data[881] = 1
    return bytes(data)


def _epoch(information: os.stat_result) -> tuple[int, ...]:
    return (
        information.st_dev,
        information.st_ino,
        information.st_mode,
        information.st_size,
        information.st_mtime_ns,
        information.st_ctime_ns,
    )


def write_nocloud_iso(
    files: Mapping[str, Path], *, destination: Path, timestamp: datetime
) -> NoCloudMediaV1:
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("aware UTC media timestamp required")
    stamp = timestamp.astimezone(UTC)
    if not 1900 <= stamp.year <= 2155:
        raise ValueError("UTC media timestamp exceeds the ISO recording-date representation")
    if destination.exists() or destination.is_symlink():
        raise ValueError("media destination must be fresh")
    if not {"meta-data", "user-data"}.issubset(files):
        raise ValueError("NoCloud requires both meta-data and user-data")
    names = tuple(sorted(files))
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("ambiguous case-insensitive Joliet namespace")
    information: dict[str, os.stat_result] = {}
    identifiers: dict[str, bytes] = {}
    for name in names:
        if (
            not name
            or name in {".", ".."}
            or name.endswith((".", " "))
            or any(ord(c) < 32 or ord(c) > 0xFFFF or c in '/\\:;*?"' for c in name)
        ):
            raise ValueError("invalid flat NoCloud filename")
        identifier = (name + ";1").encode("utf-16-be")
        if len(identifier) > 128:
            raise ValueError("filename exceeds the Joliet wire representation")
        path = files[name]
        if not path.is_absolute() or path.is_symlink() or not path.is_file():
            raise ValueError("actual regular NoCloud input file required")
        information[name] = path.stat()
        _both32(information[name].st_size)
        identifiers[name] = identifier
    primary_names = {name: f"FILE{index:04d};1".encode() for index, name in enumerate(names)}
    primary_size, joliet_size = (
        len(
            _directory(
                [_record(b"\x00", 0, 0, stamp, directory=True)] * 2
                + [
                    _record(mapping[name], 0, information[name].st_size, stamp, directory=False)
                    for name in names
                ]
            )
        )
        for mapping in (primary_names, identifiers)
    )
    primary_extent = 23
    joliet_extent = primary_extent + primary_size // SECTOR
    next_extent = joliet_extent + joliet_size // SECTOR
    extents: dict[str, int] = {}
    for name in names:
        extents[name] = next_extent
        next_extent += (information[name].st_size + SECTOR - 1) // SECTOR
    _both32(next_extent)
    partial = destination.with_name(destination.name + ".partial")
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    inputs: list[MediaInputV1] = []
    with os.fdopen(descriptor, "wb") as output:
        output.write(bytes(16 * SECTOR))
        for joliet, extent, size in (
            (False, primary_extent, primary_size),
            (True, joliet_extent, joliet_size),
        ):
            output.write(
                _descriptor(
                    joliet=joliet,
                    blocks=next_extent,
                    root_extent=extent,
                    root_size=size,
                    stamp=stamp,
                )
            )
        output.write(b"\xffCD001\x01" + bytes(SECTOR - 7))
        for extent in (primary_extent, joliet_extent):
            output.write(_path_table(extent, big_endian=False))
            output.write(_path_table(extent, big_endian=True))
        for mapping, extent, size in (
            (primary_names, primary_extent, primary_size),
            (identifiers, joliet_extent, joliet_size),
        ):
            records = [
                _record(special, extent, size, stamp, directory=True)
                for special in (b"\x00", b"\x01")
            ]
            records += [
                _record(
                    mapping[name], extents[name], information[name].st_size, stamp, directory=False
                )
                for name in names
            ]
            output.write(_directory(records))
        for name in names:
            digest = hashlib.sha256()
            count = 0
            fd = os.open(files[name], os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as source:
                if _epoch(os.fstat(source.fileno())) != _epoch(information[name]):
                    raise ValueError("NoCloud input changed before copying")
                while chunk := source.read(1024 * 1024):
                    output.write(chunk)
                    digest.update(chunk)
                    count += len(chunk)
                if count != information[name].st_size or _epoch(
                    os.fstat(source.fileno())
                ) != _epoch(information[name]):
                    raise ValueError("NoCloud input changed during copying")
            output.write(bytes(-count % SECTOR))
            inputs.append(
                MediaInputV1(
                    name=name,
                    path=files[name],
                    sha256=digest.hexdigest(),
                    byte_count=count,
                    mode=stat.S_IMODE(information[name].st_mode),
                )
            )
        if output.tell() != next_extent * SECTOR:
            raise ValueError("ISO byte extent accounting differs")
        output.flush()
        os.fchmod(output.fileno(), 0o444)
        os.fsync(output.fileno())
    digest = bootstrap.digest_file(partial)
    os.link(partial, destination, follow_symlinks=False)
    return NoCloudMediaV1(
        contract_kind="novcheck-nocloud-media-v1",
        schema_version=1,
        path=destination,
        partial_path=partial,
        sha256=digest,
        byte_count=next_extent * SECTOR,
        created_utc=stamp,
        volume_id="CIDATA",
        format="iso9660-joliet-level3",
        inputs=tuple(inputs),
    )
