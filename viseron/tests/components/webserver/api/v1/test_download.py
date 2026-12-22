"""Test the Download API handler."""

from __future__ import annotations

import os
import shutil
import sys
from unittest.mock import patch

from tornado.web import StaticFileHandler

from tns.components.webserver.download_token import DownloadToken

from tests.components.webserver.common import TestAppBaseNoAuth

DOWNLOAD_DIR = "/tmp/tns/test/download"
DOWNLOAD_MODULE = "tns.components.webserver.api.v1.download"


class TestDownloadApiHandler(TestAppBaseNoAuth):
    """Test the DownloadAPIHandler."""

    def _add_download_token(self, filename: str) -> None:
        """Write a file and register a download token pointing at it."""
        os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        with open(os.path.join(DOWNLOAD_DIR, filename), "wb") as download_file:
            download_file.write(b"test")
        self.webserver.download_tokens["token"] = DownloadToken(
            filename=os.path.join(DOWNLOAD_DIR, filename),
            token="token",
            delete_after_download=False,
        )

    def test_download(self):
        """Test downloading a file."""
        self._add_download_token("recording.mp4")
        response = self.fetch("/api/v1/download?token=token")
        assert response.code == 200
        assert response.body == b"test"
        assert (
            response.headers["Content-Disposition"]
            == 'attachment; filename="recording.mp4"'
        )
        shutil.rmtree(DOWNLOAD_DIR)

    def test_download_unsafe_filename(self):
        """Test that a basename with CR/LF or quotes cannot split headers."""
        if sys.platform != "win32":
            self._add_download_token('evil"\r\nX-Injected: yes.mp4')
            response = self.fetch("/api/v1/download?token=token")
        else:
            # NTFS cannot store this name, so a token naming it is served from a
            # real file to still exercise the header sanitization.
            self._add_download_token("recording.mp4")
            real_path = self.webserver.download_tokens["token"].filename
            unsafe_path = os.path.join(DOWNLOAD_DIR, 'evil"\r\nX-Injected: yes.mp4')
            self.webserver.download_tokens["token"] = DownloadToken(
                filename=unsafe_path, token="token", delete_after_download=False
            )

            def _real(path: str) -> str:
                return real_path if path == unsafe_path else path

            real_exists, real_getsize = os.path.exists, os.path.getsize
            real_get_content = StaticFileHandler.get_content
            with (
                patch(
                    f"{DOWNLOAD_MODULE}.os.path.exists",
                    lambda p: real_exists(_real(p)),
                ),
                patch(
                    f"{DOWNLOAD_MODULE}.os.path.getsize",
                    lambda p: real_getsize(_real(p)),
                ),
                patch(
                    f"{DOWNLOAD_MODULE}.StaticFileHandler.get_content",
                    lambda p, start, end: real_get_content(_real(p), start, end),
                ),
            ):
                response = self.fetch("/api/v1/download?token=token")
        assert response.code == 200
        assert response.body == b"test"
        assert (
            response.headers["Content-Disposition"]
            == 'attachment; filename="download.mp4"'
        )
        assert "X-Injected" not in response.headers
        shutil.rmtree(DOWNLOAD_DIR)

    def test_download_token_not_found(self):
        """Test downloading with an unknown token."""
        response = self.fetch("/api/v1/download?token=missing")
        assert response.code == 404
