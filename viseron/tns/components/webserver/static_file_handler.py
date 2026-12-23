"""Static file handler with authentication."""

from __future__ import annotations

import os
import re
import time
from http import HTTPStatus
from typing import TYPE_CHECKING

import tornado.web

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


class AccessTokenStaticFileHandler(tornado.web.StaticFileHandler, TNSRequestHandler):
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

    @classmethod
    def get_content_version(cls, abspath: str) -> str:
        """Version large recordings without hashing the whole file.

        Tornado 6.6+ ``StaticFileHandler.get_content_version`` raises when the
        file exceeds ``MAX_VERSION_CONTENT_SIZE`` (64 MiB). Hourly continuous
        MP4s often exceed that; hashing them also blocks the IOLoop. Use a
        mtime+size token instead so ``/files`` view/download still works.
        """
        try:
            stat_result = os.stat(abspath)
        except OSError:
            return super().get_content_version(abspath)

        if stat_result.st_size > cls.MAX_VERSION_CONTENT_SIZE:
            return f"{int(stat_result.st_mtime)}-{stat_result.st_size}"
        return super().get_content_version(abspath)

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
