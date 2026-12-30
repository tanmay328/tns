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
from typing import TYPE_CHECKING, Any, Final, NamedTuple

from tns.components.storage.queries import get_time_period_fragments
from tnsv import NotTnsv, canonical, key_code, parse_header, write_tnsv
from tns.helpers import utc_from_timestamp, utcnow
from tns.helpers.storage import Storage, StorageReadError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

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
# With several videos, so an older TNS does not say that all are unchanged after it has
# looked at one
_VERSION_WITH_SEVERAL: Final = 2
_CHUNK: Final = 1024 * 1024
# Shorter ones come from rounding the length of the pieces
_MIN_GAP_SECONDS: Final = 2.0
_MAX_GAPS: Final = 1000
_KEY_LOCK: Final = threading.Lock()

README: Final = """\
This download holds {what} and a proof that {it} not changed after the export.

{videos}
  Camera:       {camera}
  From:         {start}
  To:           {end}
  Exported:     {exported_at}{exported_by}
  Picture:      {converted}
  Missing:      {gaps}
  Key code:     {key}

HOW TO CHECK IT IN TNS
Open TNS, choose "Check a File" and select this ZIP file, or the video and
{proof} together. TNS says if the video or the proof was changed.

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
{several}
WHAT THE PROOF DOES NOT SAY
It only covers the time after the export. It does not say that the clock of the camera
was right, or what happened to the recording before.
"""
_VIDEO_LINES: Final = """\
  Video:        {name}
  Fingerprint:  {sha256}"""
SEVERAL_VIDEOS_NOTE: Final = (
    "The format of the video changed in this time, for example between HD and SD. One\n"
    "file can not hold both, so each part is a file of its own. Nothing was converted."
)
ORIGINAL_PICTURE_NOTE: Final = (
    "exactly as recorded, not converted (G.711 sound is recorded as AAC)"
)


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


class Video(NamedTuple):
    """A file to export, and the time it holds if that is not the whole period."""

    path: str
    name: str
    period: tuple[float, float] | None = None


@dataclass(frozen=True)
class ReadProof:
    """A proof that was read, and if its signature is right."""

    verdict: Verdict
    content: dict[str, Any]
    key: str = ""


# One definition for proofs and TNS Video files, so both are signed the same way
_canonical = canonical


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
    videos = content.get("videos") or [content["video"]]
    several = len(videos) > 1
    return README.format(
        what=f"{len(videos)} videos" if several else "a video",
        it="they were" if several else "it was",
        videos="\n".join(_VIDEO_LINES.format(**video) for video in videos),
        name=videos[0]["name"],
        camera=export.camera_name,
        start=_local(export.start),
        end=_local(export.end),
        exported_at=_local(now),
        exported_by=f" by {export.exported_by}" if export.exported_by else "",
        converted="converted to H.264" if export.converted else ORIGINAL_PICTURE_NOTE,
        gaps=f"{len(gaps)} parts of this time, see {PROOF_NAME}" if gaps else "nothing",
        key=key,
        proof=PROOF_NAME,
        several=f"\nWHY THERE ARE SEVERAL VIDEOS\n{SEVERAL_VIDEOS_NOTE}\n"
        if several
        else "",
    ).replace("\n", "\r\n")


def write_zip(videos: Sequence[Video], zip_path: str) -> None:
    """Write a ZIP file with videos and nothing else.

    Video does not get smaller, so nothing is compressed. Nothing is left behind when
    this fails.
    """
    try:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as archive:
            for video in videos:
                archive.write(video.path, video.name)
    except BaseException:
        if os.path.exists(zip_path):
            os.remove(zip_path)
        raise


def _add_video(archive: zipfile.ZipFile, video: Video) -> dict[str, Any]:
    """Put a video into the ZIP file, and return its fingerprint.

    It is read once and not compressed, so it takes little memory.
    """
    digest = hashlib.sha256()
    size = 0
    with (
        open(video.path, "rb") as source,
        archive.open(video.name, "w", force_zip64=True) as target,
    ):
        while chunk := source.read(_CHUNK):
            digest.update(chunk)
            size += len(chunk)
            target.write(chunk)
    entry: dict[str, Any] = {
        "name": video.name,
        "size": size,
        "sha256": digest.hexdigest(),
    }
    if video.period is not None:
        start, end = video.period
        entry |= {"from": _iso(start), "to": _iso(end)}
    return entry


def write_with_proof(
    vis: TNS,
    get_session: Callable[[], Session],
    videos: Sequence[Video],
    zip_path: str,
    export: Export,
) -> None:
    """Write a ZIP file with videos, their proof and an explanation.

    Nothing is left behind when this fails.
    """
    key = signing_key(vis)
    now = utcnow().timestamp()
    gaps = _known_gaps(get_session, export)
    several = len(videos) > 1
    try:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as archive:
            entries = [_add_video(archive, video) for video in videos]
            content = {
                "format": _FORMAT,
                "version": _VERSION_WITH_SEVERAL if several else _VERSION,
                **({"videos": entries} if several else {"video": entries[0]}),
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


TNS_VIDEO_README_NAME: Final = "How to play this video.txt"
PLAYER_FOLDER: Final = "TNS Player"

TNS_VIDEO_README: Final = """\
This download holds {what} and TNS Player, the program that plays it.

{videos}
  Camera:    {camera}
  From:      {start}
  To:        {end}
  Exported:  {exported_at}{exported_by}
  Locked:    {locked}
  Key code:  {key}

HOW TO PLAY IT
Open the folder "{player}" and start "{program}". Choose File > Open and select
{name}, or drop the file on the window.{password}

HOW IT IS CHECKED
TNS Player checks the signature and the fingerprints of the whole video before it
plays it, and shows "Verified" or "Changed". Compare the key code it shows with the
one above, and with the one that "Check a File" shows in the TNS where the video was
exported.
{several}
WHAT THE LOCK DOES AND DOES NOT DO
{lock_note}
The signature only covers the time after the export. It does not say that the clock
of the camera was right, or what happened to the recording before.
"""
_LOCKED_NOTE: Final = (
    "The video is locked with AES-256. Without the password nobody can watch it, also\n"
    "not with TNS Player. Send the password another way than the file."
)
_OPEN_NOTE: Final = (
    "This video is not locked. Only TNS Player plays it, but anybody who has TNS\n"
    "Player can watch it. Choose a password when you export if only some people may\n"
    "watch it."
)


def _at(timestamp: float, utc_offset_minutes: int) -> str:
    zone = datetime.timezone(datetime.timedelta(minutes=utc_offset_minutes))
    moment = datetime.datetime.fromtimestamp(timestamp, tz=zone)
    return moment.strftime("%Y-%m-%d %H:%M:%S (UTC%z)")


def write_tns_video(  # noqa: PLR0913
    vis: TNS,
    get_session: Callable[[], Session],
    video_path: str,
    destination: str,
    export: Export,
    *,
    password: str | None,
    utc_offset_minutes: int,
    video_info: dict[str, Any],
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Write a video into a signed TNS Video file and return its manifest."""
    now = utcnow().timestamp()
    gaps = _known_gaps(get_session, export)
    manifest = {
        "camera": {
            "identifier": export.camera_identifier,
            "name": export.camera_name,
        },
        "from": _iso(export.start),
        "to": _iso(export.end),
        "utc_offset_minutes": utc_offset_minutes,
        "exported_at": _iso(now),
        "exported_by": export.exported_by,
        "converted": export.converted,
        "tns_version": os.getenv("TNS_VERSION") or None,
        "video": {"container": "matroska", **video_info},
        "gaps": [
            {"from": _iso(start), "to": _iso(end)} for start, end in gaps[:_MAX_GAPS]
        ],
    }
    return write_tnsv(
        video_path, destination, manifest, signing_key(vis), password, progress=progress
    )


def tns_video_readme(
    manifest: dict[str, Any],
    names: Sequence[str],
    key: str,
    program: str,
    export: Export,
) -> str:
    """Return the explanation that goes with TNS Video files and TNS Player.

    All of them are locked with the same password, so one manifest is enough.
    """
    minutes = int(manifest.get("utc_offset_minutes") or 0)
    locked = manifest["payload"]["encryption"] is not None
    exported_at = datetime.datetime.fromisoformat(manifest["exported_at"]).timestamp()
    several = len(names) > 1
    return TNS_VIDEO_README.format(
        name=names[0],
        what=f"{len(names)} TNS Video files" if several else "a TNS Video file",
        videos="\n".join(f"  Video:     {name}" for name in names),
        several=f"\nWHY THERE ARE SEVERAL FILES\n{SEVERAL_VIDEOS_NOTE}\n"
        if several
        else "",
        camera=export.camera_name,
        start=_at(export.start, minutes),
        end=_at(export.end, minutes),
        exported_at=_at(exported_at, minutes),
        exported_by=f" by {export.exported_by}" if export.exported_by else "",
        locked="yes, with a password" if locked else "no",
        key=key,
        player=PLAYER_FOLDER,
        program=program,
        password=(
            "\nTNS Player asks for the password. After three wrong passwords, open the"
            "\nfile again."
            if locked
            else ""
        ),
        lock_note=_LOCKED_NOTE if locked else _OPEN_NOTE,
    ).replace("\n", "\r\n")


def write_player_zip(
    videos: Sequence[Video], zip_path: str, player_dir: str, readme: str
) -> None:
    """Write a ZIP file with TNS Video files, TNS Player once, and an explanation.

    Nothing is compressed, so it is fast and takes little memory. Nothing is left
    behind when this fails.
    """
    try:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as archive:
            for video in videos:
                archive.write(video.path, video.name)
            for folder, _dirs, files in os.walk(player_dir):
                for file in sorted(files):
                    path = os.path.join(folder, file)
                    relative = os.path.relpath(path, player_dir).replace(os.sep, "/")
                    archive.write(path, f"{PLAYER_FOLDER}/{relative}")
            archive.writestr(TNS_VIDEO_README_NAME, readme)
    except BaseException:
        if os.path.exists(zip_path):
            os.remove(zip_path)
        raise


def read_tns_video_header(vis: TNS, data: bytes) -> ReadProof:
    """Check the header of a TNS Video file. The video itself is not looked at."""
    try:
        header = parse_header(data)
    except NotTnsv:
        return ReadProof(Verdict.NO_PROOF, {})
    if not header.signature_ok:
        return ReadProof(Verdict.CHANGED, {})
    own = header.public_key == _public_bytes(signing_key(vis))
    return ReadProof(Verdict.OWN if own else Verdict.OTHER, header.manifest, header.key)
