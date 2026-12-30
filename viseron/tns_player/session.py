"""One opened TNS Video file, without any window: check, unlock, unpack, clean up."""

from __future__ import annotations

import datetime
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any, Final

from tnsv import BadPassword, Changed, Header, extract, read_header

MAX_TRIES: Final = 3
TEMP_PREFIX: Final = "tns-player-"
# Older folders were left by a player that was killed
_STALE_SECONDS: Final = 24 * 3600


class Verdict(Enum):
    """What the check of a file found."""

    UNCHECKED = "unchecked"
    VERIFIED = "verified"
    CHANGED = "changed"


class TooManyTries(Exception):
    """The password was wrong too often."""


@dataclass(frozen=True)
class Gap:
    """A part of the exported time without a recording, cut out of the video."""

    start: datetime.datetime
    end: datetime.datetime


def _parse_time(text: Any) -> datetime.datetime | None:
    if not isinstance(text, str):
        return None
    try:
        moment = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment


def sweep_stale_folders(now: float | None = None) -> None:
    """Remove folders that a player left behind when it was killed."""
    now = time.time() if now is None else now
    root = tempfile.gettempdir()
    try:
        names = os.listdir(root)
    except OSError:
        return
    for name in names:
        if not name.startswith(TEMP_PREFIX):
            continue
        path = os.path.join(root, name)
        try:
            if now - os.path.getmtime(path) > _STALE_SECONDS:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            continue


class Session:
    """A TNS Video file that is open in the player."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.header: Header = read_header(path)
        self.verdict = Verdict.UNCHECKED if self.header.signature_ok else Verdict.CHANGED
        self.reason = "" if self.header.signature_ok else (
            "The signature does not match: the file was changed after it was exported"
        )
        self.tries = 0
        self.video_path: str | None = None
        self._folder: str | None = None

    @property
    def manifest(self) -> dict[str, Any]:
        """Return the manifest of the file."""
        return self.header.manifest

    @property
    def locked(self) -> bool:
        """Return True when the file needs a password."""
        return self.header.signature_ok and self.header.locked

    @property
    def tries_left(self) -> int:
        """Return how many passwords can still be tried."""
        return MAX_TRIES - self.tries

    def open_video(
        self,
        password: str | None = None,
        progress: Callable[[int, int], None] | None = None,
    ) -> str:
        """Check the file, unpack its video to a private folder and return its path.

        Raises BadPassword, TooManyTries or Changed.
        """
        if self.verdict is Verdict.CHANGED:
            raise Changed(self.reason)
        if self.locked and self.tries >= MAX_TRIES:
            raise TooManyTries("The password was wrong too often")
        self._remove_folder()
        self._folder = tempfile.mkdtemp(prefix=TEMP_PREFIX)
        target = os.path.join(self._folder, "video.mkv")
        try:
            extract(self.path, target, password, progress)
        except BadPassword:
            self._remove_folder()
            if password:
                self.tries += 1
            if self.tries >= MAX_TRIES:
                raise TooManyTries("The password was wrong too often") from None
            raise
        except Changed as error:
            self._remove_folder()
            self.verdict = Verdict.CHANGED
            self.reason = str(error)
            raise
        except BaseException:
            self._remove_folder()
            raise
        self.verdict = Verdict.VERIFIED
        self.video_path = target
        return target

    def _remove_folder(self) -> None:
        if self._folder is not None:
            # Windows keeps a file busy for a moment after the player lets it go
            for _attempt in range(10):
                shutil.rmtree(self._folder, ignore_errors=True)
                if not os.path.exists(self._folder):
                    break
                time.sleep(0.1)
        self._folder = None
        self.video_path = None

    def close(self) -> None:
        """Remove the unpacked video. Release it from the media player first."""
        self._remove_folder()

    def gaps(self) -> list[Gap]:
        """Return the cut-out parts, in order."""
        found = []
        for gap in self.manifest.get("gaps") or []:
            if not isinstance(gap, dict):
                continue
            start, end = _parse_time(gap.get("from")), _parse_time(gap.get("to"))
            if start is not None and end is not None and end > start:
                found.append(Gap(start, end))
        return sorted(found, key=lambda gap: gap.start)

    def site_zone(self) -> datetime.timezone:
        """Return the time zone that TNS used where the video was exported."""
        minutes = self.manifest.get("utc_offset_minutes")
        if isinstance(minutes, int) and -24 * 60 < minutes < 24 * 60:
            return datetime.timezone(datetime.timedelta(minutes=minutes))
        return datetime.timezone.utc

    def camera_time(self, position_ms: int) -> datetime.datetime | None:
        """Return the camera's time at a position, skipping the cut-out parts."""
        start = _parse_time(self.manifest.get("from"))
        if start is None:
            return None
        moment = start + datetime.timedelta(milliseconds=max(0, position_ms))
        for gap in self.gaps():
            if gap.start <= moment:
                moment += gap.end - gap.start
        return moment.astimezone(self.site_zone())

    def start_time(self) -> datetime.datetime | None:
        """Return the camera's time at the first picture."""
        return _parse_time(self.manifest.get("from"))

    def end_time(self) -> datetime.datetime | None:
        """Return the camera's time at the end of the export."""
        return _parse_time(self.manifest.get("to"))

    def gap_positions(self) -> list[tuple[int, Gap]]:
        """Return where in the video each gap was cut out, in milliseconds."""
        start = self.start_time()
        if start is None:
            return []
        found = []
        removed = datetime.timedelta()
        for gap in self.gaps():
            if gap.end <= start:
                continue
            cut = max(gap.start, start) - start - removed
            found.append((max(0, int(cut.total_seconds() * 1000)), gap))
            removed += gap.end - max(gap.start, start)
        return found

    def position_at(
        self, moment: datetime.datetime
    ) -> tuple[int, datetime.datetime | None]:
        """Return the video position of a camera time.

        A time inside a gap gives the place of the cut and the end of the gap,
        where the video goes on.
        """
        start = self.start_time()
        if start is None:
            return 0, None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=self.site_zone())
        offset = max(datetime.timedelta(), moment - start)
        for _cut, gap in self.gap_positions():
            gap_start = max(gap.start, start)
            if moment >= gap.end:
                offset -= gap.end - gap_start
            elif moment >= gap_start:
                offset -= moment - gap_start
                return int(offset.total_seconds() * 1000), gap.end
        return int(offset.total_seconds() * 1000), None

    def camera_name(self) -> str:
        """Return the camera name of the export."""
        camera = self.manifest.get("camera")
        if isinstance(camera, dict) and isinstance(camera.get("name"), str):
            return camera["name"]
        return "camera"

    def snapshot_name(self, position_ms: int) -> str:
        """Return a file name for a picture taken at a position."""
        moment = self.camera_time(position_ms)
        stamp = moment.strftime("%Y-%m-%d_%H-%M-%S") if moment else str(position_ms)
        camera = re.sub(r"[^\w\-]+", "_", self.camera_name()).strip("_") or "camera"
        return f"{camera}_{stamp}.png"

    def info(self) -> list[tuple[str, str]]:
        """Return what the info panel shows, as label and text."""
        manifest = self.manifest
        zone = self.site_zone()

        def when(name: str) -> str:
            moment = _parse_time(manifest.get(name))
            if moment is None:
                return "not known"
            return moment.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S (UTC%z)")

        video = manifest.get("video") if isinstance(manifest.get("video"), dict) else {}
        size = ""
        if video.get("width") and video.get("height"):
            size = f", {video['width']}x{video['height']}"
        gaps = self.gaps()
        rows = [
            ("Camera", self.camera_name()),
            ("From", when("from")),
            ("To", when("to")),
            ("Exported", when("exported_at")),
            ("Exported by", str(manifest.get("exported_by") or "not known")),
            ("Video", f"{str(video.get('codec') or 'not known').upper()}{size}"),
            (
                "Zoom",
                f"enlarges the recorded {size[2:]} picture, it adds no detail"
                if size
                else "enlarges the recorded picture, it adds no detail",
            ),
            (
                "Missing",
                f"{len(gaps)} parts, cut out of the video" if gaps else "nothing",
            ),
            ("Locked", "with a password" if self.header.locked else "no"),
            ("Key code", self.header.key),
        ]
        return rows
