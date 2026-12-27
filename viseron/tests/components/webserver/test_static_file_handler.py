"""Test that files are sent completely, and without holding up the web server."""

from __future__ import annotations

import asyncio
import os
import threading
from http import HTTPStatus
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
import tornado.web
from tornado.testing import AsyncHTTPTestCase

from tns.components.webserver import static_file_handler
from tns.components.webserver.static_file_handler import (
    NonBlockingFileHandler,
    send_file,
)

if TYPE_CHECKING:
    from pathlib import Path

    from tornado.httpclient import HTTPResponse

CONTENT = os.urandom(static_file_handler._CHUNK_BYTES * 2 + 1000)
OPEN = "tns.components.webserver.static_file_handler.open"


class _QuickHandler(tornado.web.RequestHandler):
    def get(self) -> None:
        self.finish("quick")


class _DownloadHandler(tornado.web.RequestHandler):
    complete: list[bool] = []

    def initialize(self, path: str) -> None:
        self._path = path

    async def get(self) -> None:
        self.complete.append(await send_file(self, self._path, 0, len(CONTENT)))


class TestNonBlockingFileHandler(AsyncHTTPTestCase):
    """Test the handler that all recordings, pictures and page files are sent with."""

    _folder: Path

    @pytest.fixture(autouse=True)
    def inject_folder(self, tmp_path: Path) -> None:
        """Store a file that is larger than what is read at once."""
        self._folder = tmp_path
        (tmp_path / "piece.mp4").write_bytes(CONTENT)
        _DownloadHandler.complete = []

    def get_app(self) -> tornado.web.Application:
        """Serve the folder, and something that needs no disk."""
        return tornado.web.Application(
            [
                (r"/files/(.*)", NonBlockingFileHandler, {"path": str(self._folder)}),
                (r"/quick", _QuickHandler),
                (
                    r"/download",
                    _DownloadHandler,
                    {"path": str(self._folder / "piece.mp4")},
                ),
            ]
        )

    def _get(self, **headers: str) -> HTTPResponse:
        return self.fetch(
            "/files/piece.mp4",
            headers={name.replace("_", "-"): value for name, value in headers.items()},
        )

    def test_whole_file(self) -> None:
        """Every byte arrives, with and without a body."""
        response = self._get()
        assert response.code == HTTPStatus.OK
        assert response.body == CONTENT
        assert response.headers["Accept-Ranges"] == "bytes"
        head = self.fetch("/files/piece.mp4", method="HEAD")
        assert head.code == HTTPStatus.OK
        assert head.headers["Content-Length"] == str(len(CONTENT))
        assert head.body == b""

    def test_part_of_a_file(self) -> None:
        """Players jump within a video."""
        size = len(CONTENT)
        for requested, start, end in (
            ("0-9", 0, 10),
            ("5-300000", 5, 300001),
            (f"{size - 7}-", size - 7, size),
            ("-20", size - 20, size),
            (f"100-{size * 2}", 100, size),
        ):
            response = self._get(Range=f"bytes={requested}")
            assert response.code == HTTPStatus.PARTIAL_CONTENT, requested
            assert response.body == CONTENT[start:end], requested
            assert (
                response.headers["Content-Range"] == f"bytes {start}-{end - 1}/{size}"
            )
        response = self._get(Range=f"bytes={size}-")
        assert response.code == HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE
        assert response.body == b""

    def test_file_that_changes(self) -> None:
        """The browser keeps its copy, but only as long as the file is the same."""
        etag = self._get().headers["Etag"]
        response = self._get(If_None_Match=etag)
        assert response.code == HTTPStatus.NOT_MODIFIED
        assert response.body == b""

        (self._folder / "piece.mp4").write_bytes(b"new")
        response = self._get(If_None_Match=etag)
        assert response.code == HTTPStatus.OK
        assert response.body == b"new"
        assert response.headers["Etag"] != etag

    def test_missing_file(self) -> None:
        """A file can be moved or deleted at any moment, also after it was found."""
        assert self.fetch("/files/missing.mp4").code == HTTPStatus.NOT_FOUND
        with patch(OPEN, side_effect=FileNotFoundError, create=True):
            assert self._get().code == HTTPStatus.NOT_FOUND
        assert self.fetch("/files/%2e%2e/piece.mp4").code == HTTPStatus.FORBIDDEN

    def test_slow_disk_holds_up_nothing_else(self) -> None:
        """Live video of all cameras goes through the same web server."""
        answered = threading.Event()
        waited: list[bool] = []

        def _slow_open(*args: str) -> object:
            waited.append(answered.wait(10))
            return open(*args)

        async def _fetch_both() -> bytes:
            file = asyncio.ensure_future(
                self.http_client.fetch(self.get_url("/files/piece.mp4"))
            )
            while not opened.called:
                await asyncio.sleep(0.01)
            quick = await self.http_client.fetch(self.get_url("/quick"))
            assert quick.body == b"quick"
            assert not file.done()
            answered.set()
            return (await file).body

        with patch(OPEN, side_effect=_slow_open, create=True) as opened:
            assert self.io_loop.run_sync(_fetch_both, timeout=30) == CONTENT
        assert waited == [True]

    def test_download(self) -> None:
        """Downloads are sent in the same way."""
        assert self.fetch("/download").body == CONTENT
        assert _DownloadHandler.complete == [True]

    def test_browser_that_goes_away(self) -> None:
        """This is no error, and nothing more is read."""

        async def _leave() -> None:
            reader, writer = await asyncio.open_connection(
                "127.0.0.1", self.get_http_port()
            )
            writer.write(b"GET /download HTTP/1.1\r\nHost: localhost\r\n\r\n")
            await reader.read(10)
            writer.transport.abort()
            left.set()
            while not _DownloadHandler.complete:
                await asyncio.sleep(0.01)

        left = asyncio.Event()
        flush = tornado.web.RequestHandler.flush

        async def _flush_after_leaving(handler: tornado.web.RequestHandler) -> None:
            await flush(handler)
            await left.wait()
            await asyncio.sleep(0.05)

        with patch.object(_DownloadHandler, "flush", _flush_after_leaving, create=True):
            self.io_loop.run_sync(_leave, timeout=30)
        assert _DownloadHandler.complete == [False]
