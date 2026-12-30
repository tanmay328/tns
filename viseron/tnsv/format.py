"""Reading and writing TNS Video files.

Layout: ``TNSVIDEO`` + u16 version + u32 header length + header (UTF-8 JSON) + payload.

The header holds the manifest, the public key and an Ed25519 signature of the
manifest. The manifest holds the size and SHA-256 of the stored payload and of the
video inside it, so a file is checked in three steps: the signature, the stored
payload (works without the password), and the video after it is unlocked.

A locked payload is AES-256-GCM in chunks. The nonce holds the chunk number and the
authenticated data holds the chunk number and if it is the last one, so chunks that
were moved, removed or cut off are found. The key comes from the password by scrypt,
with a salt made for each file.
"""

from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import hmac
import json
import os
import struct
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import IO, TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC: Final = b"TNSVIDEO"
VERSION: Final = 1
FORMAT: Final = "tns-video"
EXTENSION: Final = "tnsv"
CONTENT_TYPE: Final = "application/x-tns-video"
MIN_PASSWORD_LENGTH: Final = 8

CHUNK_SIZE: Final = 1024 * 1024
SCRYPT_N: Final = 2**17
SCRYPT_R: Final = 8
SCRYPT_P: Final = 1

_PREFIX: Final = struct.Struct(">8sHI")
_TAG: Final = 16
_MAX_HEADER: Final = 4 * 1024 * 1024
# A signed file can still come from anybody, so its numbers are limited
_MAX_CHUNK: Final = 64 * 1024 * 1024
_MAX_N: Final = 2**20
_MAX_R: Final = 16
_MAX_P: Final = 4
_READ: Final = 1024 * 1024

Progress = Callable[[int, int], None]


class TnsvError(Exception):
    """A TNS Video file could not be read or written."""


class NotTnsv(TnsvError):
    """The file is not a TNS Video file, or one that this version cannot read."""


class Changed(TnsvError):
    """The file was changed after it was exported."""


class BadPassword(TnsvError):
    """The password is missing or wrong."""


def canonical(content: dict[str, Any]) -> bytes:
    """Return the bytes that are signed: JSON with sorted names, no spaces, UTF-8."""
    return json.dumps(
        content, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()


def key_code(public_key: bytes) -> str:
    """Return a short code for a key, that people can compare."""
    digest = hashlib.sha256(public_key).hexdigest()[:24].upper()
    return " ".join(digest[place : place + 4] for place in range(0, 24, 4))


@dataclass(frozen=True)
class Header:
    """The readable start of a TNS Video file."""

    manifest: dict[str, Any]
    public_key: bytes
    signature_ok: bool
    payload_offset: int

    @property
    def key(self) -> str:
        """Return the code of the key that signed the file."""
        return key_code(self.public_key)

    @property
    def encryption(self) -> dict[str, Any] | None:
        """Return how the payload is locked, or None."""
        return self.manifest["payload"]["encryption"]

    @property
    def locked(self) -> bool:
        """Return True when the file needs a password."""
        return self.encryption is not None

    @property
    def payload_size(self) -> int:
        """Return the size of the stored payload."""
        return int(self.manifest["payload"]["size"])


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _unb64(text: Any) -> bytes:
    if not isinstance(text, str):
        raise TypeError("not text")
    return base64.b64decode(text, validate=True)


def _password_bytes(password: str) -> bytes:
    return unicodedata.normalize("NFC", password).encode()


def _derive(password: str, encryption: dict[str, Any]) -> tuple[bytes, bytes]:
    """Return the key and the value that shows the password is right."""
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt  # noqa: PLC0415

    n, r, p = int(encryption["n"]), int(encryption["r"]), int(encryption["p"])
    if not (1 < n <= _MAX_N and n & (n - 1) == 0 and 0 < r <= _MAX_R and 0 < p <= _MAX_P):
        raise NotTnsv("The file asks for a password check this version cannot do")
    derived = Scrypt(salt=_unb64(encryption["salt"]), length=64, n=n, r=r, p=p).derive(
        _password_bytes(password)
    )
    return derived[:32], derived[32:]


def _nonce(prefix: bytes, index: int) -> bytes:
    return prefix + struct.pack(">I", index)


def _aad(index: int, last: bool) -> bytes:
    return MAGIC + struct.pack(">HIB", VERSION, index, int(last))


def _plain_chunks(source: IO[bytes], size: int) -> Iterator[tuple[int, bytes, bool]]:
    """Yield every chunk with its number and if it is the last; at least one chunk."""
    index = 0
    current = source.read(size)
    while True:
        following = source.read(size) if current else b""
        last = not following
        yield index, current, last
        if last:
            return
        index += 1
        current = following


class _Lock:
    """Locks a payload with AES-256-GCM, chunk by chunk."""

    def __init__(self, cipher: AESGCM, prefix: bytes) -> None:
        self._cipher = cipher
        self._prefix = prefix

    def seal(self, index: int, data: bytes, last: bool) -> bytes:
        return self._cipher.encrypt(_nonce(self._prefix, index), data, _aad(index, last))

    def open(self, index: int, data: bytes, last: bool) -> bytes:
        return self._cipher.decrypt(_nonce(self._prefix, index), data, _aad(index, last))


def _payload_pass(
    source_path: str,
    lock: _Lock | None,
    sink: Callable[[bytes], None] | None,
    progress: Callable[[int], None],
) -> tuple[str, int, str, int]:
    """Read the video once; return its SHA-256 and size and those of the payload."""
    plain_hash = hashlib.sha256()
    payload_hash = hashlib.sha256()
    plain_size = 0
    payload_size = 0
    with open(source_path, "rb") as source:
        for index, data, last in _plain_chunks(source, CHUNK_SIZE):
            plain_hash.update(data)
            plain_size += len(data)
            stored = lock.seal(index, data, last) if lock else data
            payload_hash.update(stored)
            payload_size += len(stored)
            if sink is not None:
                sink(stored)
            progress(len(data))
    return plain_hash.hexdigest(), plain_size, payload_hash.hexdigest(), payload_size


def write_tnsv(
    source_path: str,
    destination: str,
    manifest: dict[str, Any],
    private_key: Ed25519PrivateKey,
    password: str | None = None,
    *,
    progress: Progress | None = None,
    scrypt_n: int = SCRYPT_N,
) -> dict[str, Any]:
    """Write a video into a signed TNS Video file and return the signed manifest.

    The video is read twice, a chunk at a time: once for the fingerprints that the
    header holds, once to write. Nothing is left behind when this fails.
    """
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: PLC0415

    if password is not None and len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"The password needs at least {MIN_PASSWORD_LENGTH} characters"
        )
    manifest = copy.deepcopy(manifest)
    lock = None
    encryption = None
    if password:
        encryption = {
            "cipher": "AES-256-GCM",
            "kdf": "scrypt",
            "n": scrypt_n,
            "r": SCRYPT_R,
            "p": SCRYPT_P,
            "salt": _b64(os.urandom(16)),
            "nonce_prefix": _b64(os.urandom(8)),
            "chunk_size": CHUNK_SIZE,
        }
        key, check = _derive(password, encryption)
        encryption["check"] = _b64(check)
        lock = _Lock(AESGCM(key), _unb64(encryption["nonce_prefix"]))

    total = os.path.getsize(source_path) * 2
    done = 0

    def advance(amount: int) -> None:
        nonlocal done
        done += amount
        if progress is not None:
            progress(min(done, total), total)

    try:
        plain_sha, plain_size, payload_sha, payload_size = _payload_pass(
            source_path, lock, None, advance
        )
        manifest["format"] = FORMAT
        manifest["version"] = VERSION
        manifest.setdefault("video", {}).update(
            size=plain_size, sha256=plain_sha
        )
        manifest["payload"] = {
            "size": payload_size,
            "sha256": payload_sha,
            "encryption": encryption,
        }
        public = private_key.public_key().public_bytes_raw()
        header = json.dumps(
            {
                "format": FORMAT,
                "version": VERSION,
                "manifest": manifest,
                "public_key": _b64(public),
                "signature": _b64(private_key.sign(canonical(manifest))),
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        with open(destination, "wb") as target:
            target.write(_PREFIX.pack(MAGIC, VERSION, len(header)))
            target.write(header)
            written = _payload_pass(source_path, lock, target.write, advance)
        if written != (plain_sha, plain_size, payload_sha, payload_size):
            raise TnsvError("The video changed while it was exported")
    except BaseException:
        if os.path.exists(destination):
            os.remove(destination)
        raise
    return manifest


def _check_structure(manifest: Any) -> None:
    payload = manifest["payload"]
    if not isinstance(payload["size"], int) or payload["size"] < 0:
        raise TypeError("size")
    if not isinstance(payload["sha256"], str):
        raise TypeError("sha256")
    video = manifest["video"]
    if not isinstance(video["size"], int) or not isinstance(video["sha256"], str):
        raise TypeError("video")
    encryption = payload["encryption"]
    if encryption is not None:
        chunk = encryption["chunk_size"]
        if not isinstance(chunk, int) or not 0 < chunk <= _MAX_CHUNK:
            raise TypeError("chunk_size")
        if len(_unb64(encryption["nonce_prefix"])) != 8:
            raise TypeError("nonce_prefix")
        _unb64(encryption["salt"])
        _unb64(encryption["check"])


def header_length(prefix: bytes) -> int:
    """Return how many bytes from the start hold the whole header."""
    if len(prefix) < _PREFIX.size:
        raise NotTnsv("This is not a TNS Video file")
    magic, version, length = _PREFIX.unpack_from(prefix)
    if magic != MAGIC:
        raise NotTnsv("This is not a TNS Video file")
    if version != VERSION:
        raise NotTnsv(
            f"This TNS Video file has version {version}; this version reads {VERSION}"
        )
    if length > _MAX_HEADER:
        raise NotTnsv("This is not a TNS Video file")
    return _PREFIX.size + length


def parse_header(data: bytes) -> Header:
    """Read and check the header from the first bytes of a file."""
    from cryptography.exceptions import InvalidSignature  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: PLC0415
        Ed25519PublicKey,
    )

    end = header_length(data)
    if len(data) < end:
        raise NotTnsv("The file ends inside its header")
    try:
        header = json.loads(data[_PREFIX.size : end].decode())
        if header["format"] != FORMAT:
            raise NotTnsv("This is not a TNS Video file")
        manifest = header["manifest"]
        if not isinstance(manifest, dict):
            raise TypeError("manifest")
        public = _unb64(header["public_key"])
        signature = _unb64(header["signature"])
        key = Ed25519PublicKey.from_public_bytes(public)
        signed = canonical(manifest)
    except (
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
        binascii.Error,
        UnicodeDecodeError,
    ) as error:
        raise NotTnsv("The header of this TNS Video file cannot be read") from error
    try:
        key.verify(signature, signed)
        signature_ok = True
    except InvalidSignature:
        signature_ok = False
    if signature_ok:
        try:
            _check_structure(manifest)
        except (KeyError, TypeError, ValueError, binascii.Error) as error:
            raise NotTnsv("The header of this TNS Video file is incomplete") from error
    return Header(manifest, public, signature_ok, end)


def read_header(path: str) -> Header:
    """Read and check the header of a file."""
    with open(path, "rb") as source:
        start = source.read(_PREFIX.size)
        end = header_length(start)
        return parse_header(start + source.read(end - len(start)))


def _signed_header(path: str) -> Header:
    header = read_header(path)
    if not header.signature_ok:
        raise Changed("The signature does not match: the file was changed")
    if os.path.getsize(path) != header.payload_offset + header.payload_size:
        raise Changed("The file is longer or shorter than when it was exported")
    return header


def _stored_chunks(source: IO[bytes], header: Header) -> Iterator[tuple[int, bytes, bool]]:
    remaining = header.payload_size
    encryption = header.encryption
    size = encryption["chunk_size"] + _TAG if encryption else _READ
    index = 0
    while True:
        data = source.read(min(size, remaining))
        if len(data) != min(size, remaining):
            raise Changed("The file is shorter than when it was exported")
        remaining -= len(data)
        yield index, data, remaining == 0
        if remaining == 0:
            return
        index += 1


def verify(path: str, progress: Progress | None = None) -> Header:
    """Check the signature and the stored payload. Needs no password."""
    header = _signed_header(path)
    digest = hashlib.sha256()
    done = 0
    with open(path, "rb") as source:
        source.seek(header.payload_offset)
        for _index, data, _last in _stored_chunks(source, header):
            digest.update(data)
            done += len(data)
            if progress is not None:
                progress(done, header.payload_size)
    if not hmac.compare_digest(digest.hexdigest(), header.manifest["payload"]["sha256"]):
        raise Changed("The video does not match its fingerprint: it was changed")
    return header


def check_password(header: Header, password: str | None) -> _Lock | None:
    """Return the lock for a locked file, or None; raise BadPassword."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: PLC0415

    encryption = header.encryption
    if encryption is None:
        return None
    if not password:
        raise BadPassword("This video is locked with a password")
    key, check = _derive(password, encryption)
    if not hmac.compare_digest(check, _unb64(encryption["check"])):
        raise BadPassword("The password is wrong")
    return _Lock(AESGCM(key), _unb64(encryption["nonce_prefix"]))


def extract(
    path: str,
    destination: str,
    password: str | None = None,
    progress: Progress | None = None,
) -> Header:
    """Write the video out of a file, checking all three steps on the way.

    Nothing is left behind when the password is wrong or the file was changed.
    """
    from cryptography.exceptions import InvalidTag  # noqa: PLC0415

    header = _signed_header(path)
    lock = check_password(header, password)
    payload_hash = hashlib.sha256()
    plain_hash = hashlib.sha256()
    plain_size = 0
    done = 0
    try:
        with open(path, "rb") as source, open(destination, "wb") as target:
            source.seek(header.payload_offset)
            for index, data, last in _stored_chunks(source, header):
                payload_hash.update(data)
                if lock is not None:
                    try:
                        plain = lock.open(index, data, last)
                    except InvalidTag as error:
                        raise Changed(
                            "A part of the video was changed, moved or removed"
                        ) from error
                else:
                    plain = data
                plain_hash.update(plain)
                plain_size += len(plain)
                target.write(plain)
                done += len(data)
                if progress is not None:
                    progress(done, header.payload_size)
        video = header.manifest["video"]
        if not hmac.compare_digest(
            payload_hash.hexdigest(), header.manifest["payload"]["sha256"]
        ) or not hmac.compare_digest(plain_hash.hexdigest(), video["sha256"]):
            raise Changed("The video does not match its fingerprint: it was changed")
        if plain_size != video["size"]:
            raise Changed("The video is longer or shorter than when it was exported")
    except BaseException:
        if os.path.exists(destination):
            os.remove(destination)
        raise
    return header
