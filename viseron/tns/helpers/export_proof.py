"""Proof that a downloaded video was not changed since it left TNS.

The proof holds the SHA-256 fingerprint of the video, and is signed with a key that is
made once per installation and never leaves it. It says nothing about the time before
the download.
"""

from __future__ import annotations

import base64
import binascii
import datetime
import hashlib
import json
import logging
import os
import threading
import zipfile
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, Final

from tns.components.storage.queries import get_time_period_fragments
from tns.helpers import utc_from_timestamp, utcnow
from tns.helpers.storage import Storage, StorageReadError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from sqlalchemy.orm import Session

    from tns import TNS

LOGGER = logging.getLogger(__name__)

STORAGE_KEY: Final = "export_proof"
PROOF_NAME: Final = "proof.json"
README_NAME: Final = "How to check this video.txt"
ZIP_TYPE: Final = "application/zip"
_FORMAT: Final = "tns-export-proof"
_VERSION: Final = 1
_CHUNK: Final = 1024 * 1024
# Shorter ones come from rounding the length of the pieces
_MIN_GAP_SECONDS: Final = 2.0
_MAX_GAPS: Final = 1000
_KEY_LOCK: Final = threading.Lock()

README: Final = """\
This download holds a video and a proof that it was not changed after it was exported.

  Video:        {name}
  Camera:       {camera}
  From:         {start}
  To:           {end}
  Exported:     {exported_at}{exported_by}
  Picture:      {converted}
  Missing:      {gaps}
  Fingerprint:  {sha256}
  Key code:     {key}

HOW TO CHECK IT IN TNS
Open TNS, choose "Check a File" and select this ZIP file, or both the video and
{proof}. TNS says if the video or the proof was changed.

HOW TO CHECK THE FINGERPRINT WITHOUT TNS
Unpack the ZIP file and compare the result of this command with the fingerprint above
and with "sha256" in {proof}:

  Windows (PowerShell):  Get-FileHash "{name}" -Algorithm SHA256
  Linux:                 sha256sum "{name}"
  Mac:                   shasum -a 256 "{name}"

Anybody can calculate a new fingerprint, so this alone does not show who made the
file. The signature does. It is an Ed25519 signature of "proof" in {proof}, written as
JSON with sorted names, no spaces, and UTF-8. Compare the key code with the one that
"Check a File" shows in the TNS where the video was exported.

WHAT THE PROOF DOES NOT SAY
It only covers the time after the export. It does not say that the clock of the camera
was right, or what happened to the recording before.
"""


class Verdict(Enum):
    """What a check of the proof found."""

    OWN = "own"
    OTHER = "other"
    CHANGED = "changed"
    NO_PROOF = "no_proof"


@dataclass(frozen=True)
class Export:
    """What is exported."""

    camera_identifier: str
    camera_name: str
    start: float
    end: float
    exported_by: str | None
    converted: bool


@dataclass(frozen=True)
class ReadProof:
    """A proof that was read, and if its signature is right."""

    verdict: Verdict
    content: dict[str, Any]
    key: str = ""


def _canonical(content: dict[str, Any]) -> bytes:
    return json.dumps(
        content, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()


def key_code(public_key: bytes) -> str:
    """Return a short code for a key, that people can compare."""
    digest = hashlib.sha256(public_key).hexdigest()[:24].upper()
    return " ".join(digest[place : place + 4] for place in range(0, 24, 4))


def _public_bytes(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes_raw()


def signing_key(vis: TNS) -> Ed25519PrivateKey:
    """Return the key of this installation, which is made when it is needed first."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: PLC0415
        Ed25519PrivateKey,
    )

    storage = Storage(vis, STORAGE_KEY)
    with _KEY_LOCK:
        saved = storage.load().get("private_key")
        if saved is None:
            key = Ed25519PrivateKey.generate()
            storage.save(
                {"private_key": base64.b64encode(key.private_bytes_raw()).decode()}
            )
            LOGGER.info("Made the key that signs downloads")
            return key
        try:
            return Ed25519PrivateKey.from_private_bytes(base64.b64decode(saved))
        except (ValueError, TypeError) as error:
            # A new key would make all earlier proofs look like those of another TNS
            raise StorageReadError("The key that signs downloads is damaged") from error


def own_key_code(vis: TNS) -> str:
    """Return the code of the key of this installation."""
    return key_code(_public_bytes(signing_key(vis)))


def find_gaps(
    pieces: Iterable[tuple[float, float]], start: float, end: float
) -> list[tuple[float, float]]:
    """Return the parts of a period without a recording, by the pieces' start and end."""
    gaps = []
    covered = start
    for begins, ends in sorted(pieces):
        if min(begins, end) - covered >= _MIN_GAP_SECONDS:
            gaps.append((covered, min(begins, end)))
        covered = max(covered, ends)
    if end - covered >= _MIN_GAP_SECONDS:
        gaps.append((covered, end))
    return gaps


def _known_gaps(
    get_session: Callable[[], Session], export: Export
) -> list[tuple[float, float]]:
    files = get_time_period_fragments(
        [export.camera_identifier], export.start, export.end, get_session
    )
    return find_gaps(
        (
            (
                file.orig_ctime.timestamp(),
                file.orig_ctime.timestamp() + (file.duration or 0),
            )
            for file in files
        ),
        export.start,
        export.end,
    )


def _iso(timestamp: float) -> str:
    return utc_from_timestamp(timestamp).isoformat(timespec="seconds")


def _local(timestamp: float) -> str:
    moment = datetime.datetime.fromtimestamp(timestamp).astimezone()
    return moment.strftime("%Y-%m-%d %H:%M:%S (UTC%z)")


def _readme(content: dict[str, Any], export: Export, key: str, now: float) -> str:
    gaps = content["gaps"]
    return README.format(
        name=content["video"]["name"],
        camera=export.camera_name,
        start=_local(export.start),
        end=_local(export.end),
        exported_at=_local(now),
        exported_by=f" by {export.exported_by}" if export.exported_by else "",
        converted="converted to another format"
        if export.converted
        else "as recorded, not converted",
        gaps=f"{len(gaps)} parts of this time, see {PROOF_NAME}" if gaps else "nothing",
        sha256=content["video"]["sha256"],
        key=key,
        proof=PROOF_NAME,
    ).replace("\n", "\r\n")


def write_with_proof(
    vis: TNS,
    get_session: Callable[[], Session],
    video_path: str,
    video_name: str,
    zip_path: str,
    export: Export,
) -> None:
    """Write a ZIP file with a video, its proof and an explanation.

    The video is read once and is not compressed, so it takes little memory. Nothing is
    left behind when this fails.
    """
    key = signing_key(vis)
    now = utcnow().timestamp()
    gaps = _known_gaps(get_session, export)
    digest = hashlib.sha256()
    size = 0
    try:
        with (
            zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as archive,
            open(video_path, "rb") as video,
        ):
            with archive.open(video_name, "w", force_zip64=True) as target:
                while chunk := video.read(_CHUNK):
                    digest.update(chunk)
                    size += len(chunk)
                    target.write(chunk)
            content = {
                "format": _FORMAT,
                "version": _VERSION,
                "video": {
                    "name": video_name,
                    "size": size,
                    "sha256": digest.hexdigest(),
                },
                "camera": export.camera_name,
                "from": _iso(export.start),
                "to": _iso(export.end),
                "exported_at": _iso(now),
                "exported_by": export.exported_by,
                "converted": export.converted,
                "gaps": [
                    {"from": _iso(start), "to": _iso(end)}
                    for start, end in gaps[:_MAX_GAPS]
                ],
            }
            public = _public_bytes(key)
            proof = {
                "proof": content,
                "public_key": base64.b64encode(public).decode(),
                "signature": base64.b64encode(key.sign(_canonical(content))).decode(),
            }
            archive.writestr(
                PROOF_NAME, json.dumps(proof, indent=2, ensure_ascii=False)
            )
            archive.writestr(
                README_NAME, _readme(content, export, key_code(public), now)
            )
    except BaseException:
        if os.path.exists(zip_path):
            os.remove(zip_path)
        raise


def read_proof(vis: TNS, text: str) -> ReadProof:
    """Read a proof, and check its signature. The video is not looked at."""
    from cryptography.exceptions import InvalidSignature  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: PLC0415
        Ed25519PublicKey,
    )

    try:
        proof = json.loads(text)
        content = proof["proof"]
        public = base64.b64decode(proof["public_key"], validate=True)
        signature = base64.b64decode(proof["signature"], validate=True)
        if content["format"] != _FORMAT:
            return ReadProof(Verdict.NO_PROOF, {})
        key = Ed25519PublicKey.from_public_bytes(public)
        signed = _canonical(content)
    except (ValueError, KeyError, TypeError, RecursionError, binascii.Error):
        return ReadProof(Verdict.NO_PROOF, {})
    try:
        key.verify(signature, signed)
    except InvalidSignature:
        return ReadProof(Verdict.CHANGED, {})
    own = public == _public_bytes(signing_key(vis))
    return ReadProof(Verdict.OWN if own else Verdict.OTHER, content, key_code(public))
