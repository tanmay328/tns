"""Tests of reading and writing TNS Video files."""

from __future__ import annotations

import json
import os
import struct
import tracemalloc

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tnsv import (
    BadPassword,
    Changed,
    NotTnsv,
    extract,
    key_code,
    parse_header,
    read_header,
    verify,
    write_tnsv,
)
from tnsv.format import CHUNK_SIZE, header_length

# Low scrypt cost keeps the tests fast; the files store the cost they were made with
FAST = 2**10
PASSWORD = "correct horse"


@pytest.fixture(name="key")
def fixture_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


def _video(path, size: int) -> str:
    with open(path, "wb") as target:
        target.write(os.urandom(size))
    return str(path)


def _manifest() -> dict:
    return {
        "camera": {"identifier": "camera_one", "name": "Synthetic"},
        "from": "2026-01-01T00:00:00+00:00",
        "to": "2026-01-01T00:01:00+00:00",
        "video": {"container": "matroska", "codec": "h264"},
        "gaps": [],
    }


def _write(tmp_path, key, size=3 * CHUNK_SIZE + 123, password=None) -> tuple[str, str]:
    source = _video(tmp_path / "in.mkv", size)
    target = str(tmp_path / "out.tnsv")
    write_tnsv(source, target, _manifest(), key, password, scrypt_n=FAST)
    return source, target


def _same(first: str, second: str) -> bool:
    with open(first, "rb") as one, open(second, "rb") as two:
        return one.read() == two.read()


@pytest.mark.parametrize("password", [None, PASSWORD])
def test_roundtrip_gives_the_same_bytes(tmp_path, key, password) -> None:
    source, target = _write(tmp_path, key, password=password)
    header = verify(target)
    assert header.locked is (password is not None)
    assert header.key == key_code(key.public_key().public_bytes_raw())
    extract(target, str(tmp_path / "back.mkv"), password)
    assert _same(source, str(tmp_path / "back.mkv"))


def test_locked_payload_does_not_hold_the_video(tmp_path, key) -> None:
    source, target = _write(tmp_path, key, password=PASSWORD)
    with open(source, "rb") as video:
        start = video.read(4096)
    with open(target, "rb") as locked:
        assert start not in locked.read()


@pytest.mark.parametrize("size", [0, 1, CHUNK_SIZE, CHUNK_SIZE + 1])
def test_edge_sizes(tmp_path, key, size) -> None:
    source, target = _write(tmp_path, key, size=size, password=PASSWORD)
    extract(target, str(tmp_path / "back.mkv"), PASSWORD)
    assert _same(source, str(tmp_path / "back.mkv"))


def test_wrong_or_missing_password(tmp_path, key) -> None:
    _source, target = _write(tmp_path, key, password=PASSWORD)
    back = tmp_path / "back.mkv"
    with pytest.raises(BadPassword):
        extract(target, str(back), "wrong password")
    with pytest.raises(BadPassword):
        extract(target, str(back))
    assert not back.exists()


def test_short_password_is_refused(tmp_path, key) -> None:
    source = _video(tmp_path / "in.mkv", 10)
    with pytest.raises(ValueError, match="at least 8"):
        write_tnsv(source, str(tmp_path / "out.tnsv"), _manifest(), key, "short")
    assert not (tmp_path / "out.tnsv").exists()


def _flip(path: str, offset: int) -> None:
    with open(path, "r+b") as target:
        target.seek(offset)
        byte = target.read(1)
        target.seek(offset)
        target.write(bytes([byte[0] ^ 0x01]))


@pytest.mark.parametrize("password", [None, PASSWORD])
def test_changed_payload_byte_is_found(tmp_path, key, password) -> None:
    _source, target = _write(tmp_path, key, password=password)
    _flip(target, os.path.getsize(target) - CHUNK_SIZE // 2)
    with pytest.raises(Changed):
        verify(target)
    back = tmp_path / "back.mkv"
    with pytest.raises(Changed):
        extract(target, str(back), password)
    assert not back.exists()


def _rewrite_header(path: str, change) -> None:
    with open(path, "rb") as source:
        data = source.read()
    end = header_length(data)
    header = json.loads(data[14:end])
    change(header)
    raw = json.dumps(header).encode()
    with open(path, "wb") as target:
        target.write(data[:8] + struct.pack(">HI", 1, len(raw)) + raw + data[end:])


def test_edited_manifest_is_found(tmp_path, key) -> None:
    _source, target = _write(tmp_path, key)

    def rename(header) -> None:
        header["manifest"]["camera"]["name"] = "Someone else"

    _rewrite_header(target, rename)
    assert read_header(target).signature_ok is False
    with pytest.raises(Changed):
        verify(target)


def test_resigned_with_another_key_shows_another_key(tmp_path, key) -> None:
    _source, target = _write(tmp_path, key)
    header = read_header(target)
    assert header.signature_ok
    assert header.key == key_code(key.public_key().public_bytes_raw())
    other_source = _video(tmp_path / "other.mkv", 100)
    other = str(tmp_path / "other.tnsv")
    write_tnsv(other_source, other, _manifest(), Ed25519PrivateKey.generate())
    assert read_header(other).key != header.key


@pytest.mark.parametrize("password", [None, PASSWORD])
def test_truncated_file_is_found(tmp_path, key, password) -> None:
    _source, target = _write(tmp_path, key, password=password)
    with open(target, "r+b") as file:
        file.truncate(os.path.getsize(target) - 10)
    with pytest.raises(Changed):
        verify(target)
    with pytest.raises(Changed):
        extract(target, str(tmp_path / "back.mkv"), password)


def test_cut_at_a_chunk_border_is_found(tmp_path, key) -> None:
    """A whole last chunk removed, with the header changed to match, still fails."""
    _source, target = _write(tmp_path, key, password=PASSWORD)
    header = read_header(target)
    stored = CHUNK_SIZE + 16
    keep = header.payload_size - (header.payload_size % stored or stored)
    with open(target, "r+b") as file:
        file.truncate(header.payload_offset + keep)
    with pytest.raises(Changed):
        extract(target, str(tmp_path / "back.mkv"), PASSWORD)


def test_swapped_chunks_are_found(tmp_path, key) -> None:
    _source, target = _write(tmp_path, key, password=PASSWORD)
    header = read_header(target)
    stored = CHUNK_SIZE + 16
    with open(target, "r+b") as file:
        file.seek(header.payload_offset)
        first = file.read(stored)
        second = file.read(stored)
        file.seek(header.payload_offset)
        file.write(second + first)
    with pytest.raises(Changed):
        verify(target)
    with pytest.raises(Changed):
        extract(target, str(tmp_path / "back.mkv"), PASSWORD)


@pytest.mark.parametrize(
    "content",
    [b"", b"RIFF....AVI LIST", b"TNSVIDEO", b"TNSVIDEO\x00\x09\x00\x00\x00\x02{}"],
)
def test_other_files_are_not_tnsv(tmp_path, content) -> None:
    path = tmp_path / "other.tnsv"
    path.write_bytes(content)
    with pytest.raises(NotTnsv):
        read_header(str(path))
    with pytest.raises(NotTnsv):
        parse_header(content)


def test_header_slice_is_enough(tmp_path, key) -> None:
    _source, target = _write(tmp_path, key)
    with open(target, "rb") as file:
        start = file.read(14)
        rest = file.read(header_length(start) - 14)
    header = parse_header(start + rest)
    assert header.signature_ok
    assert header.manifest["camera"]["name"] == "Synthetic"


def test_memory_stays_bounded(tmp_path, key) -> None:
    size = 50 * 1024 * 1024
    source = str(tmp_path / "big.mkv")
    with open(source, "wb") as target:
        for _ in range(size // CHUNK_SIZE):
            target.write(os.urandom(CHUNK_SIZE))
    tracemalloc.start()
    try:
        write_tnsv(source, str(tmp_path / "big.tnsv"), _manifest(), key, PASSWORD,
                   scrypt_n=FAST)
        extract(str(tmp_path / "big.tnsv"), str(tmp_path / "back.mkv"), PASSWORD)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 16 * 1024 * 1024


class _FailingTarget:
    """Fails after the header, as a full disk would."""

    def __init__(self, key: Ed25519PrivateKey) -> None:
        self._key = key

    def public_key(self):
        return self._key.public_key()

    def sign(self, data: bytes) -> bytes:
        return self._key.sign(data)


def test_nothing_left_when_writing_fails(tmp_path, key, monkeypatch) -> None:
    source = _video(tmp_path / "in.mkv", 3 * CHUNK_SIZE)
    target = tmp_path / "out.tnsv"
    from tnsv import format as tnsv_format  # noqa: PLC0415

    real = tnsv_format._payload_pass

    def failing(path, lock, sink, progress):
        if sink is not None:
            sink(b"partial")
            raise OSError("disk full")
        return real(path, lock, sink, progress)

    monkeypatch.setattr(tnsv_format, "_payload_pass", failing)
    with pytest.raises(OSError, match="disk full"):
        write_tnsv(source, str(target), _manifest(), _FailingTarget(key))
    assert not target.exists()


def test_source_changing_while_writing_leaves_nothing(
    tmp_path, key, monkeypatch
) -> None:
    source = _video(tmp_path / "in.mkv", 2 * CHUNK_SIZE)
    target = tmp_path / "out.tnsv"
    from tnsv import format as tnsv_format  # noqa: PLC0415

    real = tnsv_format._payload_pass
    passes = 0

    def changing(*args, **kwargs):
        nonlocal passes
        passes += 1
        if passes == 2:
            _video(tmp_path / "in.mkv", 2 * CHUNK_SIZE)
        return real(*args, **kwargs)

    monkeypatch.setattr(tnsv_format, "_payload_pass", changing)
    with pytest.raises(tnsv_format.TnsvError, match="changed while"):
        write_tnsv(source, str(target), _manifest(), key)
    assert not target.exists()


def test_manifest_holds_both_fingerprints(tmp_path, key) -> None:
    _source, target = _write(tmp_path, key, password=PASSWORD)
    manifest = read_header(target).manifest
    assert manifest["format"] == "tns-video"
    assert manifest["video"]["size"] == 3 * CHUNK_SIZE + 123
    assert manifest["payload"]["size"] == manifest["video"]["size"] + 4 * 16
    assert manifest["payload"]["encryption"]["cipher"] == "AES-256-GCM"
    assert "password" not in json.dumps(manifest).lower().replace("password_", "")
