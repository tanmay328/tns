"""Static file handler with authentication."""

from __future__ import annotations

import asyncio
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from typing import TYPE_CHECKING

import tornado.web
from tornado.iostream import StreamClosedError

from tns.components.webserver.permissions import LIVE_ALERTS, PLAYBACK_VIEW
from tns.components.webserver.request_handler import TNSRequestHandler

if TYPE_CHECKING:
    from tns import TNS


# Tripwire evidence written at the crossing: tw_<epoch_ms>_<seq>_<in|out>.jpg
_TRIPWIRE_SNAPSHOT_RE = re.compile(
    r"^tw_(?P<ms>\d{10,16})_\d+_(?:in|out)\.jpe?g$", re.I
)
# How long a crossing's snapshot counts as a live alert (the live-tile pop-up)
# rather than recorded evidence, which needs playback rights.
LIVE_ALERT_SNAPSHOT_MAX_AGE_SECONDS = 600
# Tolerate a slightly fast camera/host clock on a just-written file.
LIVE_ALERT_CLOCK_SKEW_SECONDS = 60

# Files have threads of their own, so a slow disk delays nothing but files.
_FILE_POOL = ThreadPoolExecutor(max_workers=16, thread_name_prefix="tns_files")
_CHUNK_BYTES = 256 * 1024


async def send_file(
    handler: tornado.web.RequestHandler, path: str, start: int, end: int
) -> bool:
    """Send a part of a file and return if the browser stayed until the end.

    One thread does all the work of the web server, also relaying live video, so it must
    not wait for a disk. A virus scanner checks a new file when it is opened for the
    first time, which can take seconds, and a disk can be busy, asleep or far away.
    """
    loop = asyncio.get_running_loop()
    file = await loop.run_in_executor(_FILE_POOL, open, path, "rb")
    try:
        file.seek(start)
        while start < end:
            chunk = await loop.run_in_executor(
                _FILE_POOL, file.read, min(_CHUNK_BYTES, end - start)
            )
            if not chunk:
                break
            start += len(chunk)
            handler.write(chunk)
            await handler.flush()
    except StreamClosedError:
        return False
    finally:
        file.close()
    return True


class NonBlockingFileHandler(tornado.web.StaticFileHandler):
    """Serve files without holding up all other requests."""

    _part: tuple[int, int] | None = None

    @classmethod
    def get_content_version(cls, abspath: str) -> str:
        """Tell the versions of a file apart without reading it."""
        stat = os.stat(abspath)
        return f"{stat.st_mtime_ns:x}-{stat.st_size:x}"

    def compute_etag(self) -> str | None:
        """Return the version of the file. Tornado would keep the first one it saw."""
        if self.absolute_path is None:
            return None
        return f'"{self.get_content_version(self.absolute_path)}"'

    def get_content(  # type: ignore[override]
        self, abspath: str, start: int | None = None, end: int | None = None
    ) -> tuple[()]:
        """Leave the content to ``get``. Tornado would read it in its only thread."""
        self._part = (start or 0, self.get_content_size() if end is None else end)
        return ()

    async def get(
        self,
        path: str,
        include_body: bool = True,  # noqa: FBT001, FBT002
    ) -> None:
        """Send the headers, and then the content."""
        await super().get(path, include_body)
        if self._part is None or self.absolute_path is None:
            return
        try:
            await send_file(self, self.absolute_path, *self._part)
        except OSError as err:
            # It was there a moment ago, but recordings are moved and deleted
            raise tornado.web.HTTPError(HTTPStatus.NOT_FOUND) from err


def required_file_permission(path: str, now: float | None = None) -> str:
    """Return the permission needed to fetch a recorded-media file.

    Everything under /files is recorded media (playback). The one exception is a
    fresh tripwire snapshot, which the live view shows as an alert pop-up.
    """
    match = _TRIPWIRE_SNAPSHOT_RE.match(os.path.basename(path.replace("\\", "/")))
    if match:
        age = (time.time() if now is None else now) - int(match.group("ms")) / 1000
        if -LIVE_ALERT_CLOCK_SKEW_SECONDS <= age <= LIVE_ALERT_SNAPSHOT_MAX_AGE_SECONDS:
            return LIVE_ALERTS
    return PLAYBACK_VIEW


class AccessTokenStaticFileHandler(NonBlockingFileHandler, TNSRequestHandler):
    """Static file handler."""

    def initialize(  # type: ignore[override] # pylint: disable=arguments-differ
        self,
        path: str,
        vis: TNS,
        camera_identifier: str,
        failed: bool,
        default_filename: str | None = None,
    ) -> None:
        """Initialize the handler."""
        tornado.web.StaticFileHandler.initialize(self, path, default_filename)
        TNSRequestHandler.initialize(self, vis)
        self._camera_identifier = camera_identifier
        self._failed = failed

    async def prepare(self) -> None:
        """Validate access token."""
        if self._webserver.auth:
            if not self._camera_identifier:
                self.set_status(
                    HTTPStatus.BAD_REQUEST,
                    reason="Missing camera identifier in request",
                )
                self.finish()
                return

            camera = self._get_camera(self._camera_identifier, failed=self._failed)
            if not camera:
                self.set_status(
                    HTTPStatus.NOT_FOUND,
                    reason=f"Camera {self._camera_identifier} not found",
                )
                self.finish()
                return

            requested = self.path_args[0] if self.path_args else ""
            permission = required_file_permission(str(requested or ""))
            if not await self.run_in_executor(
                self.validate_camera_token, camera, permission
            ):
                self.set_status(
                    HTTPStatus.UNAUTHORIZED,
                    reason="Unauthorized",
                )
                self.finish()
                return

        await super().prepare()
