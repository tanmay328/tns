"""File download API Handler."""

import logging
import os
from asyncio import Lock
from http import HTTPStatus

import voluptuous as vol

from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.audit_actions import camera_names, format_period
from tns.components.webserver.permissions import PLAYBACK_EXPORT
from tns.components.webserver.static_file_handler import send_file

LOGGER = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {
    ".mp4": "video/mp4",
    ".jpg": "image/jpeg",
    ".zip": "application/zip",
}

DOWNLOAD_LOCK = Lock()


class DownloadAPIHandler(BaseAPIHandler):
    """Handler for API calls related to downloading files."""

    routes = [
        {
            "requires_permission": [PLAYBACK_EXPORT],
            "path_pattern": r"/download",
            "supported_methods": ["GET"],
            "method": "download",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Required("token"): str,
                },
            ),
        },
    ]

    async def download(self) -> None:
        """Download a file."""
        async with DOWNLOAD_LOCK:
            if self.request_arguments["token"] not in self._webserver.download_tokens:
                self.response_error(HTTPStatus.NOT_FOUND, reason="Token not found")
                return

            download_token = self._webserver.download_tokens.pop(
                self.request_arguments["token"]
            )

        self.audit_as(
            target=format_period(*download_token.period)
            if download_token.period
            else os.path.basename(download_token.filename),
            cameras=camera_names(self._vis, [download_token.camera_identifier])
            if download_token.camera_identifier
            else {},
            description=download_token.description,
        )
        if not os.path.exists(download_token.filename):
            self.response_error(HTTPStatus.NOT_FOUND, reason="File not found")
            return

        # Get file extension and check if allowed
        _, ext = os.path.splitext(download_token.filename)
        ext = ext.lower()

        if ext not in ALLOWED_EXTENSIONS:
            self.response_error(
                HTTPStatus.BAD_REQUEST, reason=f"Unsupported file type: {ext}"
            )
            return

        safe_filename = os.path.basename(download_token.filename)
        if any(char in safe_filename for char in ("\r", "\n", '"', "\\")):
            safe_filename = f"download{ext}"

        try:
            file_size = os.path.getsize(download_token.filename)

            self.set_header("Content-Type", ALLOWED_EXTENSIONS[ext])
            self.set_header("Content-Length", file_size)
            self.set_header(
                "Content-Disposition", f'attachment; filename="{safe_filename}"'
            )

            if await send_file(self, download_token.filename, 0, file_size):
                self.finish()

        except Exception as e:  # pylint: disable=broad-except
            LOGGER.error("Download failed: %s", str(e))
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR, reason="Download failed"
            )
        finally:
            if download_token.delete_after_download:
                await self.run_in_executor(os.remove, download_token.filename)
