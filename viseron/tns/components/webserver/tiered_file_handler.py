"""Static file handler that looks through tiers to find a potentially moved file."""

from __future__ import annotations

import asyncio
import logging
import os
from http import HTTPStatus
from typing import TYPE_CHECKING

from tns.components.storage.const import TIER_CATEGORY_RECORDER
from tns.components.webserver.audit_actions import (
    WATCHED_FILE,
    camera_names,
    record,
)
from tns.components.webserver.const import MAX_FILE_SEARCH_TRIES
from tns.components.webserver.static_file_handler import (
    AccessTokenStaticFileHandler,
)
from tns.helpers.platform import to_files_url

if TYPE_CHECKING:
    from tns import TNS

LOGGER = logging.getLogger(__name__)


class TieredFileHandler(AccessTokenStaticFileHandler):
    """Static file handler that looks through tiers to find a potentially moved file."""

    # pylint: disable-next=arguments-differ
    def initialize(  # type: ignore[override]
        self,
        path: str,
        vis: TNS,
        camera_identifier: str,
        failed: bool,
        category: str,
        subcategory: str,
        default_filename: str | None = None,
    ) -> None:
        """Initialize the handler."""
        super().initialize(path, vis, camera_identifier, failed, default_filename)
        self._category = category
        self._subcategory = subcategory
        self._tries = 0
        self._redirect = False

    def _search_file(self, path: str) -> str | None:
        """Search for a file in the tiers."""
        _path = os.path.join(self.root, path)
        LOGGER.debug("Searching for file %s", _path)
        with self._storage.camera_requested_files_count[self._camera_identifier](
            os.path.basename(_path)
        ):
            if os.path.exists(_path):
                LOGGER.debug("File %s exists, not searching tiers", _path)
                return None
            return self._storage.search_file(
                self._camera_identifier,
                self._category,
                self._subcategory,
                _path,
            )

    def on_finish(self) -> None:
        """Remember who watched a clip that is played as a plain file."""
        super().on_finish()
        path = self.path_args[0] if self.path_args else None
        if (
            self._category != TIER_CATEGORY_RECORDER
            or self.get_status() not in (HTTPStatus.OK, HTTPStatus.PARTIAL_CONTENT)
            or not str(path or "").lower().endswith(".mp4")
        ):
            return
        record(
            self,
            self._vis,
            WATCHED_FILE,
            user=self.session_user(),
            target=os.path.basename(str(path)),
            cameras=camera_names(self._vis, [self._camera_identifier]),
        )

    def compute_etag(self) -> str | None:
        """Compute the etag."""
        if self._redirect:
            return None
        return super().compute_etag()

    async def get(
        self,
        path: str,
        include_body: bool = True,  # noqa: FBT001, FBT002
    ) -> None:
        """Look through tiers to find a potentially moved file."""
        if not self._failed:
            while self._tries < MAX_FILE_SEARCH_TRIES:
                self._tries += 1
                redirect_path = await self.run_in_executor(self._search_file, path)
                if redirect_path:
                    subpath = self.get_subpath()
                    redirect_url = to_files_url(subpath, redirect_path)
                    LOGGER.debug("Redirecting to %s", redirect_url)
                    self._redirect = True
                    self.redirect(redirect_url, permanent=True)
                    return

                if not await self.run_in_executor(
                    os.path.exists, os.path.join(self.root, path)
                ):
                    await asyncio.sleep(0.1)
                    continue
                break
        await super().get(path, include_body)
