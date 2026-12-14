"""Recordings API Handler."""

from __future__ import annotations

import asyncio
import datetime
from functools import partial
import logging
import os
import re
from http import HTTPStatus
from typing import cast

from tornado import iostream
from tornado.web import StaticFileHandler
import voluptuous as vol

from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.auth import Role
from tns.domains.camera.const import CONFIG_RECORDER
from tns.domains.camera.hourly_compactor import (
    _safe_unlink,
    prepare_continuous_download,
)
from tns.domains.camera.recorder import (
    delete_all_recordings,
    delete_camera_recordings_with_counts,
    delete_continuous_segments,
    get_continuous_recordings,
)
from tns.helpers.recording_config import (
    DEFAULT_RECORDING_FORMAT,
    VALID_RECORDING_FORMATS,
    detect_recording_format,
)
from tns.helpers.validators import request_argument_bool, request_argument_no_value

LOGGER = logging.getLogger(__name__)

LATEST_DAILY_GROUP = "latest_daily"
LATEST_DAILY_MSG = "'daily' must be used together with 'latest'"
DATE_REGEX = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def _valid_date_str(value: str) -> str:
    """Validate YYYY-MM-DD calendar date string."""
    if not isinstance(value, str) or not DATE_REGEX.match(value):
        raise vol.Invalid(f"Invalid date format (expected YYYY-MM-DD): {value}")
    try:
        datetime.date.fromisoformat(value)
    except ValueError as err:
        raise vol.Invalid(f"Invalid calendar date: {value}") from err
    return value


def _camera_recording_format(camera: object) -> str:
    """Detect the active recording_format preset for a camera."""
    cam_config = getattr(camera, "config", None)
    if isinstance(cam_config, dict):
        rec_cfg = cam_config.get(CONFIG_RECORDER)
        if isinstance(rec_cfg, dict):
            return detect_recording_format(rec_cfg)
    return DEFAULT_RECORDING_FORMAT


class RecordingsAPIHandler(BaseAPIHandler):
    """Handler for API calls related to recordings."""

    routes = [
        {
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": r"/recordings",
            "supported_methods": ["GET"],
            "method": "get_recordings",
            "request_arguments_schema": vol.Schema(
                vol.Any(
                    {
                        vol.Inclusive(
                            "latest",
                            LATEST_DAILY_GROUP,
                            default=False,
                            msg=LATEST_DAILY_MSG,
                        ): request_argument_no_value,
                        vol.Inclusive(
                            "daily",
                            LATEST_DAILY_GROUP,
                            default=False,
                            msg=LATEST_DAILY_MSG,
                        ): request_argument_no_value,
                        vol.Optional("failed", default=False): request_argument_bool,
                    },
                    {
                        vol.Optional(
                            "latest", default=False
                        ): request_argument_no_value,
                        vol.Optional("failed", default=False): request_argument_bool,
                    },
                ),
            ),
        },
        {
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": r"/recordings",
            "supported_methods": ["DELETE"],
            "method": "delete_all_recordings",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("camera_identifiers", default=None): vol.Maybe(str),
                    vol.Optional(
                        "include_continuous", default=True
                    ): request_argument_bool,
                },
            ),
        },
        {
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": r"/recordings/continuous",
            "supported_methods": ["GET"],
            "method": "get_continuous_recordings",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("date", default=None): vol.Maybe(_valid_date_str),
                    vol.Optional("failed", default=False): request_argument_bool,
                },
            ),
        },
        {
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": (
                r"/recordings/continuous/(?P<camera_identifier>[A-Za-z0-9_]+)/download"
            ),
            "supported_methods": ["GET"],
            "method": "download_continuous_recording",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Required("start_timestamp"): vol.Coerce(int),
                    vol.Required("end_timestamp"): vol.Coerce(int),
                    vol.Optional("format", default=DEFAULT_RECORDING_FORMAT): vol.In(
                        VALID_RECORDING_FORMATS
                    ),
                    vol.Optional("failed", default=False): request_argument_bool,
                },
            ),
        },
        {
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": (
                r"/recordings/continuous/(?P<camera_identifier>[A-Za-z0-9_]+)"
                r"/(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})"
            ),
            "supported_methods": ["GET"],
            "method": "get_continuous_recordings_camera",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("failed", default=False): request_argument_bool,
                },
            ),
        },
        {
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": (
                r"/recordings/continuous/(?P<camera_identifier>[A-Za-z0-9_]+)"
            ),
            "supported_methods": ["GET"],
            "method": "get_continuous_recordings_camera",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("failed", default=False): request_argument_bool,
                },
            ),
        },
        {
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": (
                r"/recordings/continuous/(?P<camera_identifier>[A-Za-z0-9_]+)/download"
            ),
            "supported_methods": ["GET"],
            "method": "download_continuous_recording",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Required("start_timestamp"): vol.Coerce(int),
                    vol.Required("end_timestamp"): vol.Coerce(int),
                    vol.Optional("format", default=DEFAULT_RECORDING_FORMAT): vol.In(
                        VALID_RECORDING_FORMATS
                    ),
                    vol.Optional("failed", default=False): request_argument_bool,
                },
            ),
        },
        {
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": (
                r"/recordings/continuous/(?P<camera_identifier>[A-Za-z0-9_]+)"
                r"/(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})"
            ),
            "supported_methods": ["DELETE"],
            "method": "delete_continuous_recordings_camera",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("start_timestamp", default=None): vol.Maybe(
                        vol.Coerce(int)
                    ),
                    vol.Optional("end_timestamp", default=None): vol.Maybe(
                        vol.Coerce(int)
                    ),
                    vol.Optional("failed", default=False): request_argument_bool,
                },
            ),
        },
        {
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": (
                r"/recordings/continuous/(?P<camera_identifier>[A-Za-z0-9_]+)"
            ),
            "supported_methods": ["DELETE"],
            "method": "delete_continuous_recordings_camera",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("start_timestamp", default=None): vol.Maybe(
                        vol.Coerce(int)
                    ),
                    vol.Optional("end_timestamp", default=None): vol.Maybe(
                        vol.Coerce(int)
                    ),
                    vol.Optional("failed", default=False): request_argument_bool,
                },
            ),
        },
        {
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": (
                r"/recordings/(?P<camera_identifier>[A-Za-z0-9_]+)"
                r"/(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})"
            ),
            "supported_methods": ["GET"],
            "method": "get_recordings_camera",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("latest", default=False): request_argument_no_value,
                    vol.Optional("failed", default=False): request_argument_bool,
                },
            ),
        },
        {
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": r"/recordings/(?P<camera_identifier>[A-Za-z0-9_]+)",
            "supported_methods": ["GET"],
            "method": "get_recordings_camera",
            "request_arguments_schema": vol.Schema(
                vol.Any(
                    {
                        vol.Inclusive(
                            "latest",
                            LATEST_DAILY_GROUP,
                            default=False,
                            msg=LATEST_DAILY_MSG,
                        ): request_argument_no_value,
                        vol.Inclusive(
                            "daily",
                            LATEST_DAILY_GROUP,
                            default=False,
                            msg=LATEST_DAILY_MSG,
                        ): request_argument_no_value,
                        vol.Optional("failed", default=False): request_argument_bool,
                    },
                    {
                        vol.Optional(
                            "latest", default=False
                        ): request_argument_no_value,
                        vol.Optional("failed", default=False): request_argument_bool,
                    },
                ),
            ),
        },
        {  # Delete a specific recording
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": (
                r"/recordings/(?P<camera_identifier>[A-Za-z0-9_]+)"
                r"/(?P<recording_id>[0-9]+)"
            ),
            "supported_methods": ["DELETE"],
            "method": "delete_recording",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("failed", default=False): request_argument_bool,
                },
            ),
        },
        {  # Delete all recordings for a specific camera and date
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": (
                r"/recordings/(?P<camera_identifier>[A-Za-z0-9_]+)"
                r"/(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})"
            ),
            "supported_methods": ["DELETE"],
            "method": "delete_recording",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("failed", default=False): request_argument_bool,
                    vol.Optional(
                        "include_continuous", default=False
                    ): request_argument_bool,
                },
            ),
        },
        {  # Delete all recordings for a specific camera
            "requires_role": [Role.ADMIN, Role.WRITE],
            "path_pattern": r"/recordings/(?P<camera_identifier>[A-Za-z0-9_]+)",
            "supported_methods": ["DELETE"],
            "method": "delete_recording",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("failed", default=False): request_argument_bool,
                    vol.Optional(
                        "include_continuous", default=False
                    ): request_argument_bool,
                },
            ),
        },
    ]

    async def get_recordings(self) -> None:
        """Get recordings for all cameras."""
        cameras = self._get_cameras()

        if not cameras:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason="No cameras found",
            )
            return

        subpath = self.get_subpath()
        recordings = {}
        for camera in cameras.values():
            if self.request_arguments["latest"] and self.request_arguments.get(
                "daily", False
            ):
                recordings[camera.identifier] = await self.run_in_executor(
                    camera.recorder.get_latest_recording_daily, self.utc_offset, subpath
                )
                continue
            if self.request_arguments["latest"]:
                recordings[camera.identifier] = await self.run_in_executor(
                    camera.recorder.get_latest_recording, self.utc_offset, None, subpath
                )
                continue
            recordings[camera.identifier] = await self.run_in_executor(
                camera.recorder.get_recordings, self.utc_offset, None, subpath
            )

        await self.response_success(response=recordings)
        return

    async def get_recordings_camera(
        self, camera_identifier: str, date: str | None = None
    ) -> None:
        """Get recordings for a single camera."""
        camera = self._get_camera(
            camera_identifier, failed=cast(bool, self.request_arguments["failed"])
        )

        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        subpath = self.get_subpath()
        if self.request_arguments["latest"] and self.request_arguments.get(
            "daily", False
        ):
            await self.response_success(
                response=await self.run_in_executor(
                    camera.recorder.get_latest_recording_daily, self.utc_offset, subpath
                )
            )
            return

        if self.request_arguments["latest"]:
            await self.response_success(
                response=await self.run_in_executor(
                    camera.recorder.get_latest_recording, self.utc_offset, date, subpath
                )
            )
            return

        await self.response_success(
            response=await self.run_in_executor(
                camera.recorder.get_recordings, self.utc_offset, date, subpath
            )
        )
        return

    async def get_continuous_recordings(self) -> None:
        """Get continuous 24/7 recordings for all cameras."""
        cameras = dict(self._get_cameras() or {})
        if self.request_arguments["failed"]:
            failed_cameras = self._get_failed_cameras() or {}
            cameras.update(failed_cameras)

        if not cameras:
            await self.response_success(response={})
            return

        subpath = self.get_subpath()
        date = cast("str | None", self.request_arguments["date"])
        recordings = {}
        for camera in cameras.values():
            recordings[camera.identifier] = await self.run_in_executor(
                get_continuous_recordings,
                self._get_session,
                camera.identifier,
                self.utc_offset,
                date,
                subpath,
                _camera_recording_format(camera),
            )

        await self.response_success(response=recordings)
        return

    async def get_continuous_recordings_camera(
        self, camera_identifier: str, date: str | None = None
    ) -> None:
        """Get continuous 24/7 recordings for a single camera."""
        if date is not None:
            try:
                _valid_date_str(date)
            except vol.Invalid as err:
                self.response_error(HTTPStatus.BAD_REQUEST, reason=str(err))
                return

        camera = self._get_camera(
            camera_identifier, failed=cast("bool", self.request_arguments["failed"])
        )

        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        subpath = self.get_subpath()
        await self.response_success(
            response=await self.run_in_executor(
                get_continuous_recordings,
                self._get_session,
                camera.identifier,
                self.utc_offset,
                date,
                subpath,
                _camera_recording_format(camera),
            )
        )
        return

    async def download_continuous_recording(self, camera_identifier: str) -> None:
        """Download a continuous recording block in the requested format."""
        start_timestamp = cast("int", self.request_arguments["start_timestamp"])
        end_timestamp = cast("int", self.request_arguments["end_timestamp"])
        if start_timestamp > end_timestamp:
            self.response_error(
                HTTPStatus.BAD_REQUEST,
                reason="start_timestamp must be less than or equal to end_timestamp",
            )
            return

        camera = self._get_camera(
            camera_identifier, failed=cast("bool", self.request_arguments["failed"])
        )
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        if (
            self.current_user
            and self.current_user.assigned_cameras is not None
            and self.current_user.role != Role.ADMIN
            and camera.identifier not in self.current_user.assigned_cameras
        ):
            self.response_error(
                HTTPStatus.FORBIDDEN,
                reason="Insufficient permissions for requested camera",
            )
            return

        requested_format = cast("str", self.request_arguments["format"])
        stored_format = _camera_recording_format(camera)
        segments_folder = str(getattr(camera, "segments_folder", "") or "")

        try:
            artifact = await self.run_in_executor(
                partial(
                    prepare_continuous_download,
                    self._get_session,
                    camera.identifier,
                    start_timestamp,
                    end_timestamp,
                    requested_format=requested_format,
                    stored_format=stored_format,
                    utc_offset=self.utc_offset,
                    segments_folder=segments_folder,
                )
            )
        except RuntimeError as err:
            LOGGER.error(
                "Continuous recording download failed for %s: %s",
                camera_identifier,
                err,
            )
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason=str(err),
            )
            return

        if artifact is None or not os.path.isfile(artifact.file_path):
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason="No continuous recording found for the requested time range",
            )
            return

        try:
            file_size = os.path.getsize(artifact.file_path)
            self.set_header("Content-Type", "video/mp4")
            self.set_header("Content-Length", str(file_size))
            self.set_header(
                "Content-Disposition",
                f'attachment; filename="{artifact.download_filename}"',
            )
            self.set_header("Access-Control-Expose-Headers", "Content-Disposition")

            content = StaticFileHandler.get_content(artifact.file_path, None, None)
            for chunk in content:
                try:
                    self.write(chunk)
                    await self.flush()
                    await asyncio.sleep(0)
                except iostream.StreamClosedError:
                    return
            self.finish()
        except Exception as err:  # pylint: disable=broad-except
            LOGGER.error(
                "Streaming continuous recording download failed for %s: %s",
                camera_identifier,
                err,
            )
            if not self._finished:
                self.response_error(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    reason="Download failed",
                )
        finally:
            if artifact.delete_after_send:
                _safe_unlink(artifact.file_path)
        return

    async def delete_continuous_recordings_camera(
        self, camera_identifier: str, date: str | None = None
    ) -> None:
        """Delete continuous recording segments for a single camera."""
        if date is not None:
            try:
                _valid_date_str(date)
            except vol.Invalid as err:
                self.response_error(HTTPStatus.BAD_REQUEST, reason=str(err))
                return

        camera = self._get_camera(
            camera_identifier, failed=cast("bool", self.request_arguments["failed"])
        )

        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        start_timestamp = cast(
            "int | None", self.request_arguments["start_timestamp"]
        )
        end_timestamp = cast("int | None", self.request_arguments["end_timestamp"])
        if (
            start_timestamp is not None
            and end_timestamp is not None
            and start_timestamp > end_timestamp
        ):
            self.response_error(
                HTTPStatus.BAD_REQUEST,
                reason="start_timestamp must be less than or equal to end_timestamp",
            )
            return

        result = await self.run_in_executor(
            delete_continuous_segments,
            self._get_session,
            camera.identifier,
            self.utc_offset,
            date,
            start_timestamp,
            end_timestamp,
        )
        await self.response_success(response=result)
        return

    async def delete_all_recordings(self) -> None:
        """Delete all event recordings and optionally continuous segments."""
        raw_cameras = cast("str | None", self.request_arguments["camera_identifiers"])
        requested_cams: list[str] | None = None
        if raw_cameras is not None and raw_cameras.strip():
            requested_cams = [
                cam.strip() for cam in raw_cameras.split(",") if cam.strip()
            ]

        target_cams: list[str] | None = requested_cams
        if (
            self.current_user
            and self.current_user.assigned_cameras is not None
            and self.current_user.role != Role.ADMIN
        ):
            assigned = set(self.current_user.assigned_cameras)
            if requested_cams is None:
                target_cams = list(self.current_user.assigned_cameras)
            else:
                unauthorized = [cam for cam in requested_cams if cam not in assigned]
                if unauthorized:
                    self.response_error(
                        HTTPStatus.FORBIDDEN,
                        reason="Insufficient permissions for requested cameras",
                    )
                    return

        include_continuous = cast(
            "bool", self.request_arguments["include_continuous"]
        )
        result = await self.run_in_executor(
            delete_all_recordings,
            self._get_session,
            self.utc_offset,
            target_cams,
            include_continuous,
        )
        await self.response_success(response=result)
        return

    async def delete_recording(
        self,
        camera_identifier: str,
        date: str | None = None,
        recording_id: str | None = None,
    ) -> None:
        """Delete recording(s)."""
        camera = self._get_camera(
            camera_identifier, failed=cast("bool", self.request_arguments["failed"])
        )

        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        include_continuous = cast(
            "bool", self.request_arguments.get("include_continuous", False)
        )
        if include_continuous and recording_id is None:
            if date is not None:
                try:
                    _valid_date_str(date)
                except vol.Invalid as err:
                    self.response_error(HTTPStatus.BAD_REQUEST, reason=str(err))
                    return

            result = await self.run_in_executor(
                delete_camera_recordings_with_counts,
                self._get_session,
                camera.identifier,
                self.utc_offset,
                date,
            )
            await self.response_success(response=result)
            return

        # Try to delete recording
        if await self.run_in_executor(
            camera.recorder.delete_recording, self.utc_offset, date, recording_id
        ):
            await self.response_success()
            return
        self.response_error(
            HTTPStatus.INTERNAL_SERVER_ERROR,
            reason=(
                f"Failed to delete recording. Date={date} recording_id={recording_id}"
            ),
        )
        return
