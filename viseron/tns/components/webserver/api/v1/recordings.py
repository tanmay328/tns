"""Recordings API Handler."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import datetime
from functools import partial
import logging
import os
import re
import time
import uuid
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import select
import voluptuous as vol

from tns.components.storage.const import LATEST_SNAPSHOT_FILENAME
from tns.components.storage.locks import (
    LockedFiles,
    active_locks,
    describe_lock,
)
from tns.components.storage.models import RecordingLocks, Recordings, TriggerTypes
from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.auth import Role
from tns.components.webserver.permissions import (
    LIVE_PEOPLE_COUNT,
    PLAYBACK_EXPORT,
    PLAYBACK_VIEW,
)
from tns.components.webserver.static_file_handler import send_file
from tns.domains.events.registry import get_event_type_registry
from tns.domains.camera.hourly_compactor import (
    ContinuousDownloadArtifact,
    DownloadCancelled,
    _safe_unlink,
    discard_download,
    prepare_download_files,
    probe_video_info,
    recorded_parts,
    zip_download,
    zip_filename,
)
from tns.domains.camera.recorder import (
    delete_all_recordings,
    delete_camera_recordings_with_counts,
    delete_camera_snapshots,
    delete_continuous_segments,
    get_continuous_recordings,
    get_continuous_thumbnail,
    get_people_counter_counts,
    pending_file_removals,
    reset_people_counter,
    retry_pending_file_removals,
    wipe_camera_media_directories,
)
from tns.domains.camera.recordings_changed import announce_recordings_changed
from tns.exceptions import DomainNotRegisteredError, TNSError
from tns.const import TEMP_DIR
from tns.helpers import utc_from_timestamp
from tns.helpers.download_formats import (
    DEFAULT_DOWNLOAD_CONTAINER,
    DEFAULT_DOWNLOAD_FORMAT,
    DOWNLOAD_CONTAINER_PRESETS,
    TNS_VIDEO_CONTAINER,
    VALID_DOWNLOAD_CONTAINERS,
    VALID_DOWNLOAD_FORMATS,
    can_hold,
)
from tns.helpers.export_proof import (
    ZIP_TYPE,
    Export,
    Video,
    own_key_code,
    tns_video_readme,
    write_player_zip,
    write_tns_video,
    write_with_proof,
)
from tns.helpers.platform import (
    find_player_bundle,
    list_names,
    player_program_name,
    to_picture_url,
)
from tns.helpers.recording_config import get_max_analytics_snapshots
from tns.helpers.video_encoder import NoVideoEncoderError
from tns.helpers.validators import request_argument_bool, request_argument_no_value
from tns.tns_types import Domain
from tnsv import CONTENT_TYPE as TNS_VIDEO_TYPE
from tnsv import MIN_PASSWORD_LENGTH, TnsvError

if TYPE_CHECKING:
    from collections.abc import Callable

    from tns.domains.camera import AbstractCamera, FailedCamera

LOGGER = logging.getLogger(__name__)

# Give Windows time to release a just-closed event clip before it is deleted.
_PURGE_SETTLE_SECONDS = 0.75
# Files a reader still held during a purge are retried after these delays.
PENDING_REMOVAL_RETRY_DELAYS = (10.0, 60.0, 300.0)
# Dedicated single-worker executor so multi-GB purges serialize safely and never
# starve Tornado's shared default ThreadPoolExecutor (auth/API/UI requests).
_PURGE_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tns_purge")
# Bounds FFmpeg spawns when a 24/7 page requests many block thumbnails at once.
_CONTINUOUS_THUMBNAIL_EXECUTOR = ThreadPoolExecutor(
    max_workers=2, thread_name_prefix="tns_continuous_thumb"
)
# How much of a running download is converted, by camera and the id its page made up
_DOWNLOAD_PROGRESS: dict[tuple[str, str | None], float] = {}
DOWNLOAD_ID_PATTERN = r"^[A-Za-z0-9-]{8,64}$"
# Part of the progress of a TNS Video export that making the video takes
_VIDEO_SHARE = 50.0
MAX_EXPORT_PASSWORD = 1024
# Tracks fire-and-forget purge coroutines created by delete_all_recordings so
# callers (notably tests) can await their completion without reaching into
# handler internals.
_PENDING_BACKGROUND_PURGES: set[asyncio.Task] = set()


async def wait_pending_background_purges() -> None:
    """Await every outstanding fire-and-forget purge task (for tests)."""
    while _PENDING_BACKGROUND_PURGES:
        await asyncio.gather(*list(_PENDING_BACKGROUND_PURGES), return_exceptions=True)


LATEST_DAILY_GROUP = "latest_daily"
LATEST_DAILY_MSG = "'daily' must be used together with 'latest'"
DATE_REGEX = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
ANALYTICS_SNAPSHOT_KINDS = frozenset({"trespass", "people_counter", "license_plate"})
_PEOPLE_COUNTER_DIRECTIONS = frozenset({"both", "in", "out"})
_ANALYTICS_SNAPSHOT_FILENAME_RE = re.compile(
    r"^(?P<recording_id>\d+)_\d{2}-\d{2}-\d{2}"
    r"(?:_(?:\d+_\d+)(?:_(?P<direction>in|out|both))?"
    r"|_(?P<direction_short>in|out|both)"
    r"|_[\w-]+)?\.jpe?g$",
    re.IGNORECASE,
)
# Crossing snapshots written at the exact crossing moment by tripwire_capture:
# tw_<epoch_ms>_<seq>_<in|out>.jpg (not tied to a recording).
_TRIPWIRE_SNAPSHOT_FILENAME_RE = re.compile(
    r"^tw_(?P<captured_ms>\d+)_\d+_(?P<direction>in|out)\.jpe?g$",
    re.IGNORECASE,
)
_KIND_TO_FOLDER_ATTR = {
    "trespass": "snapshots_trespass_folder",
    "people_counter": "snapshots_people_counter_folder",
    "license_plate": "snapshots_license_plate_analytics_folder",
}


def _validate_snapshot_kind(value: object) -> str:
    """Accept any registered snapshot-capable event type (built-in or custom).

    Keeps ``trespass`` / ``people_counter`` / ``license_plate`` working
    identically while letting future registered types with
    ``supports_snapshots=True`` pass without editing this closed set.
    """
    registry = get_event_type_registry()
    raw = value if isinstance(value, str) else None
    normalized = registry.normalize_event_type(raw)
    if normalized is not None:
        spec = registry.get(normalized)
        if (spec is not None and spec.supports_snapshots) or (
            normalized in ANALYTICS_SNAPSHOT_KINDS
        ):
            return normalized
    raise vol.Invalid(f"Unknown analytics snapshot kind: {value!r}")


def _valid_date_str(value: str) -> str:
    """Validate YYYY-MM-DD calendar date string."""
    if not isinstance(value, str) or not DATE_REGEX.match(value):
        raise vol.Invalid(f"Invalid date format (expected YYYY-MM-DD): {value}")
    try:
        datetime.date.fromisoformat(value)
    except ValueError as err:
        raise vol.Invalid(f"Invalid calendar date: {value}") from err
    return value


def _normalize_trigger_value(value: object) -> str | None:
    """Serialize TriggerTypes enum or string trigger name to lowercase string."""
    if isinstance(value, TriggerTypes):
        return str(value.value)
    if isinstance(value, str) and value:
        return value.lower()
    return None


def _attach_recording_triggers(
    get_session: object, entries: list[dict[str, object]]
) -> None:
    """Batch-attach recording trigger_type and initial_trigger_type onto snapshots."""
    if not entries or not callable(get_session):
        return
    rec_ids = sorted(
        {
            rec_id
            for entry in entries
            if isinstance((rec_id := entry.get("recording_id")), int)
            and not isinstance(rec_id, bool)
        }
    )
    if not rec_ids:
        return

    trigger_map: dict[int, tuple[str | None, str | None, str | None]] = {}
    try:
        with get_session() as session:
            stmt = select(
                Recordings.id,
                Recordings.trigger_type,
                Recordings.initial_trigger_type,
                Recordings.trigger_direction,
            ).where(Recordings.id.in_(rec_ids))
            rows = session.execute(stmt).all()
            for row in rows:
                row_id = row[0]
                if isinstance(row_id, int) and not isinstance(row_id, bool):
                    raw_dir = row[3] if len(row) > 3 else None
                    norm_dir = (
                        raw_dir.lower()
                        if isinstance(raw_dir, str)
                        and raw_dir.lower() in ("in", "out", "both")
                        else None
                    )
                    trigger_map[row_id] = (
                        _normalize_trigger_value(row[1]),
                        _normalize_trigger_value(row[2]),
                        norm_dir,
                    )
    except Exception:  # pylint: disable=broad-except
        LOGGER.debug(
            "Unable to batch-load recording triggers for analytics snapshots",
            exc_info=True,
        )
        return

    for entry in entries:
        rec_id = entry.get("recording_id")
        if isinstance(rec_id, int) and rec_id in trigger_map:
            trig, init_trig, rec_dir = trigger_map[rec_id]
            entry["trigger_type"] = trig
            entry["initial_trigger_type"] = init_trig
            if entry.get("direction") is None and rec_dir is not None:
                entry["direction"] = rec_dir


def _schedule_pending_removal_retries(
    loop: asyncio.AbstractEventLoop,
    delays: tuple[float, ...] = PENDING_REMOVAL_RETRY_DELAYS,
) -> None:
    """Retry deleting files that were locked during a purge, off the loop."""

    def _attempt(remaining: tuple[float, ...]) -> None:
        future = loop.run_in_executor(_PURGE_EXECUTOR, retry_pending_file_removals)

        def _after(fut) -> None:
            if not fut.cancelled() and fut.exception() is not None:
                LOGGER.debug("Locked-file retry failed", exc_info=fut.exception())
            if remaining and pending_file_removals():
                loop.call_later(remaining[0], _attempt, remaining[1:])

        future.add_done_callback(_after)

    if delays:
        loop.call_later(delays[0], _attempt, delays[1:])


class RecordingsAPIHandler(BaseAPIHandler):
    """Handler for API calls related to recordings."""

    routes = [
        {
            "requires_permission": [PLAYBACK_VIEW],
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
            "requires_role": [Role.ADMIN],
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
            "requires_permission": [PLAYBACK_VIEW],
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
            "requires_permission": [PLAYBACK_EXPORT],
            "path_pattern": (
                r"/recordings/continuous/(?P<camera_identifier>[A-Za-z0-9_]+)/download"
            ),
            "supported_methods": ["GET"],
            "method": "download_continuous_recording",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Required("start_timestamp"): vol.Coerce(int),
                    vol.Required("end_timestamp"): vol.Coerce(int),
                    vol.Optional("format", default=DEFAULT_DOWNLOAD_FORMAT): vol.In(
                        VALID_DOWNLOAD_FORMATS
                    ),
                    vol.Optional(
                        "container", default=DEFAULT_DOWNLOAD_CONTAINER
                    ): vol.In(VALID_DOWNLOAD_CONTAINERS),
                    vol.Optional("failed", default=False): request_argument_bool,
                    vol.Optional("download_id", default=None): vol.Maybe(
                        vol.Match(DOWNLOAD_ID_PATTERN)
                    ),
                    vol.Optional("proof", default=False): request_argument_bool,
                },
            ),
        },
        {
            "requires_permission": [PLAYBACK_EXPORT],
            "path_pattern": (
                r"/recordings/continuous/(?P<camera_identifier>[A-Za-z0-9_]+)/formats"
            ),
            "supported_methods": ["GET"],
            "method": "get_continuous_formats",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Required("start_timestamp"): vol.Coerce(int),
                    vol.Required("end_timestamp"): vol.Coerce(int),
                    vol.Optional("failed", default=False): request_argument_bool,
                },
            ),
        },
        {
            "requires_permission": [PLAYBACK_EXPORT],
            # POST, so the password never shows in an address, a log or the history
            "path_pattern": (
                r"/recordings/continuous/(?P<camera_identifier>[A-Za-z0-9_]+)/export"
            ),
            "supported_methods": ["POST"],
            "method": "export_tns_video",
            "json_body_schema": vol.Schema(
                {
                    vol.Required("start_timestamp"): vol.Coerce(int),
                    vol.Required("end_timestamp"): vol.Coerce(int),
                    vol.Optional("format", default=DEFAULT_DOWNLOAD_FORMAT): vol.In(
                        VALID_DOWNLOAD_FORMATS
                    ),
                    vol.Optional("password", default=None): vol.Maybe(
                        vol.All(str, vol.Length(max=MAX_EXPORT_PASSWORD))
                    ),
                    vol.Optional("include_player", default=True): bool,
                    vol.Optional("failed", default=False): bool,
                    vol.Optional("download_id", default=None): vol.Maybe(
                        vol.Match(DOWNLOAD_ID_PATTERN)
                    ),
                },
            ),
        },
        {
            "requires_permission": [PLAYBACK_EXPORT],
            # Every kind of recording (motion, AI, trespassing, ...) as TNS Video
            "path_pattern": (
                r"/recordings/(?P<camera_identifier>[A-Za-z0-9_]+)"
                r"/(?P<recording_id>[0-9]+)/export"
            ),
            "supported_methods": ["POST"],
            "method": "export_recording_tns_video",
            "json_body_schema": vol.Schema(
                {
                    vol.Optional("password", default=None): vol.Maybe(
                        vol.All(str, vol.Length(max=MAX_EXPORT_PASSWORD))
                    ),
                    vol.Optional("include_player", default=True): bool,
                    vol.Optional("failed", default=False): bool,
                    vol.Optional("download_id", default=None): vol.Maybe(
                        vol.Match(DOWNLOAD_ID_PATTERN)
                    ),
                },
            ),
        },
        {
            "requires_permission": [PLAYBACK_EXPORT],
            "path_pattern": (
                r"/recordings/continuous/(?P<camera_identifier>[A-Za-z0-9_]+)"
                r"/download/progress"
            ),
            "supported_methods": ["GET"],
            "method": "get_continuous_download_progress",
            "request_arguments_schema": vol.Schema(
                {vol.Required("download_id"): vol.Match(DOWNLOAD_ID_PATTERN)},
            ),
        },
        {
            "requires_permission": [PLAYBACK_VIEW],
            # Loaded by <img> tags: camera-token/cookie auth like /camera/<id>/snapshot.
            "requires_auth": False,
            "requires_camera_token": True,
            "path_pattern": (
                r"/recordings/continuous/(?P<camera_identifier>[A-Za-z0-9_]+)/thumbnail"
            ),
            "supported_methods": ["GET"],
            "method": "get_continuous_thumbnail",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Required("timestamp"): vol.Coerce(int),
                    vol.Optional("access_token", default=None): vol.Maybe(str),
                },
            ),
        },
        {
            "requires_permission": [PLAYBACK_VIEW],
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
            "requires_permission": [PLAYBACK_VIEW],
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
            "requires_role": [Role.ADMIN],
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
            "requires_role": [Role.ADMIN],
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
            "requires_permission": [PLAYBACK_VIEW],
            "path_pattern": (
                r"/recordings/(?P<camera_identifier>[A-Za-z0-9_]+)"
                r"/analytics-snapshots"
            ),
            "supported_methods": ["GET"],
            "method": "get_analytics_snapshots",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Required("kind"): vol.All(
                        str,
                        _validate_snapshot_kind,
                    ),
                    vol.Optional("failed", default=False): request_argument_bool,
                    vol.Optional("limit", default=None): vol.Maybe(
                        vol.All(
                            vol.Coerce(int),
                            vol.Range(min=1),
                        )
                    ),
                    vol.Optional("date", default=None): vol.Maybe(_valid_date_str),
                    vol.Optional(
                        "include_all_detections", default=False
                    ): request_argument_bool,
                },
            ),
        },
        {
            "requires_permission": [LIVE_PEOPLE_COUNT],
            "path_pattern": (
                r"/recordings/(?P<camera_identifier>[A-Za-z0-9_]+)"
                r"/people-counter"
            ),
            "supported_methods": ["GET"],
            "method": "get_people_counter",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("failed", default=False): request_argument_bool,
                    vol.Optional("start_date", default=None): vol.Maybe(
                        _valid_date_str
                    ),
                    vol.Optional("end_date", default=None): vol.Maybe(_valid_date_str),
                    vol.Optional("direction", default="both"): vol.All(
                        str,
                        lambda v: v.strip().lower(),
                        vol.In(sorted(_PEOPLE_COUNTER_DIRECTIONS)),
                    ),
                },
            ),
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": (
                r"/recordings/(?P<camera_identifier>[A-Za-z0-9_]+)"
                r"/people-counter/reset"
            ),
            "supported_methods": ["POST"],
            "method": "reset_people_counter_api",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("failed", default=False): request_argument_bool,
                },
            ),
        },
        {
            "requires_permission": [PLAYBACK_VIEW],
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
            "requires_permission": [PLAYBACK_VIEW],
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
        {
            "requires_role": [Role.ADMIN],  # Delete a specific recording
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
        {
            "requires_role": [
                Role.ADMIN
            ],  # Delete all recordings for a specific camera and date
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
        {
            "requires_role": [
                Role.ADMIN
            ],  # Delete all recordings for a specific camera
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

    _left = False

    def on_connection_close(self) -> None:
        """Remember that nobody waits for the answer any more."""
        self._left = True
        super().on_connection_close()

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

    async def get_analytics_snapshots(self, camera_identifier: str) -> None:
        """List annotated HD analytics stills for a camera (Recordings Snapshots UI)."""
        camera = self._get_camera(
            camera_identifier, failed=cast(bool, self.request_arguments["failed"])
        )
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        kind = cast(str, self.request_arguments["kind"])
        raw_limit = self.request_arguments.get("limit")
        limit = (
            int(raw_limit)
            if isinstance(raw_limit, int) and not isinstance(raw_limit, bool)
            else get_max_analytics_snapshots(getattr(self, "_vis", None))
        )
        date_filter = cast("str | None", self.request_arguments.get("date"))
        include_all_detections = bool(
            self.request_arguments.get("include_all_detections", False)
        )
        folder_attr = _KIND_TO_FOLDER_ATTR.get(kind, f"snapshots_{kind}_folder")
        folder = getattr(camera, folder_attr, None)
        folders_to_scan: list[tuple[str, bool]] = []
        if isinstance(folder, str) and folder:
            folders_to_scan.append((folder, False))
        if kind == "trespass" and include_all_detections:
            od_folder = getattr(camera, "snapshots_object_folder", None)
            if isinstance(od_folder, str) and od_folder and od_folder != folder:
                folders_to_scan.append((od_folder, True))

        if not folders_to_scan:
            await self.response_success(response=[])
            return

        subpath = self.get_subpath()

        def _list_snapshots() -> list[dict[str, object]]:
            entries: list[tuple[float, dict[str, object]]] = []
            for scan_folder, is_od_folder in folders_to_scan:
                if not os.path.isdir(scan_folder):
                    continue
                try:
                    names = list_names(scan_folder)
                except OSError:
                    continue
                for name in names:
                    if not name.lower().endswith((".jpg", ".jpeg")):
                        continue
                    if is_od_folder and name == LATEST_SNAPSHOT_FILENAME:
                        continue
                    path = os.path.join(scan_folder, name)
                    try:
                        st = os.stat(path)
                    except OSError:
                        continue
                    if not os.path.isfile(path):
                        continue
                    recording_id: int | None = None
                    parsed_direction: str | None = None
                    captured_at: float | None = None
                    tw_match = (
                        None
                        if is_od_folder
                        else _TRIPWIRE_SNAPSHOT_FILENAME_RE.match(name)
                    )
                    if tw_match:
                        captured_at = int(tw_match.group("captured_ms")) / 1000.0
                        parsed_direction = tw_match.group("direction").lower()
                    snap_ts = captured_at if captured_at is not None else st.st_mtime
                    if date_filter is not None:
                        try:
                            snap_date = datetime.datetime.fromtimestamp(
                                snap_ts
                            ).strftime("%Y-%m-%d")
                        except (OSError, OverflowError, ValueError):
                            continue
                        if snap_date != date_filter:
                            continue
                    if not is_od_folder and tw_match is None:
                        match = _ANALYTICS_SNAPSHOT_FILENAME_RE.match(name)
                        if match:
                            try:
                                recording_id = int(match.group("recording_id"))
                            except (TypeError, ValueError):
                                recording_id = None
                            raw_parsed_dir = match.group("direction") or match.group(
                                "direction_short"
                            )
                            if raw_parsed_dir:
                                parsed_direction = raw_parsed_dir.lower()
                    entry: dict[str, object] = {
                        "path": path,
                        "url": to_picture_url(subpath, path),
                        "mtime": snap_ts,
                        "captured_at": captured_at,
                        "size": st.st_size,
                        "recording_id": recording_id,
                        "filename": name,
                        "kind": kind,
                        "direction": parsed_direction,
                    }
                    if is_od_folder:
                        entry["trigger_type"] = "object"
                        entry["initial_trigger_type"] = "object"
                    else:
                        entry["trigger_type"] = kind
                    entries.append((snap_ts, entry))
            entries.sort(
                key=lambda item: (item[0], str(item[1].get("filename", ""))),
                reverse=True,
            )
            results = [item[1] for item in entries[:limit]]
            _attach_recording_triggers(self._get_session, results)
            return results

        await self.response_success(
            response=await self.run_in_executor(_list_snapshots)
        )
        return

    async def get_people_counter(self, camera_identifier: str) -> None:
        """Return persistent tripwire_events people-counter counts for a camera."""
        camera = self._get_camera(
            camera_identifier, failed=cast(bool, self.request_arguments["failed"])
        )
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        start_date = cast("str | None", self.request_arguments.get("start_date"))
        end_date = cast("str | None", self.request_arguments.get("end_date"))
        direction = cast(str, self.request_arguments.get("direction") or "both")
        counts = await self.run_in_executor(
            partial(
                get_people_counter_counts,
                self._get_session,
                camera_identifier,
                self.utc_offset,
                start_date=start_date,
                end_date=end_date,
            )
        )
        await self.response_success(
            response={
                "camera_identifier": camera_identifier,
                "total": counts["total"],
                "in_count": counts["in_count"],
                "out_count": counts["out_count"],
                "direction": direction,
            }
        )
        return

    async def reset_people_counter_api(self, camera_identifier: str) -> None:
        """Reset the live people counter to 0 for one camera, instantly.

        The in-memory counter is zeroed synchronously so the UI sees the
        change at once, and the ``tripwire_events`` DB purge is submitted to
        the dedicated ``_PURGE_EXECUTOR`` as fire-and-forget. This keeps the
        Reset button snappy even when the backend is busy (YOLO contention
        on CPU-only hosts can otherwise make a blocking endpoint feel
        frozen for seconds).
        """
        if (
            self.current_user
            and self.current_user.assigned_cameras is not None
            and self.current_user.role != Role.ADMIN
            and camera_identifier not in self.current_user.assigned_cameras
        ):
            self.response_error(
                HTTPStatus.FORBIDDEN,
                reason="Insufficient permissions for requested camera",
            )
            return

        camera = self._get_camera(
            camera_identifier, failed=cast(bool, self.request_arguments["failed"])
        )
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        target_id = getattr(camera, "identifier", camera_identifier)
        # Zero the live counter in-memory synchronously — this is what the
        # user sees immediately in the chip.
        self._reset_in_memory_people_counters([target_id])
        # Purge persisted tripwire_events in the background on the serial
        # purge executor. Failure here is logged but does not fail the UI.
        get_session = self._get_session

        def _background_purge() -> None:
            try:
                reset_people_counter(get_session, target_id)
            except Exception:  # pylint: disable=broad-except
                LOGGER.exception(
                    "Background reset_people_counter DB purge failed for %s",
                    target_id,
                )

        try:
            _PURGE_EXECUTOR.submit(_background_purge)
        except RuntimeError:
            # Executor shutting down — fall back to inline best-effort.
            _background_purge()

        await self.response_success(
            response={
                "camera_identifier": target_id,
                "deleted_events": 0,
                "total": 0,
                "in_count": 0,
                "out_count": 0,
            }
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
            )
        )
        return

    async def get_continuous_thumbnail(self, camera_identifier: str) -> None:
        """Return the HD thumbnail of a continuous block from its recorded segment."""
        camera = self._get_camera(camera_identifier)
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        segments_folder = str(getattr(camera, "segments_folder", "") or "") or None
        jpg = await asyncio.get_running_loop().run_in_executor(
            _CONTINUOUS_THUMBNAIL_EXECUTOR,
            partial(
                get_continuous_thumbnail,
                self._get_session,
                camera.identifier,
                cast("int", self.request_arguments["timestamp"]),
                segments_folder,
            ),
        )
        if jpg is None:
            # No readable segment (e.g. just rotated out): show the live still.
            self.redirect(
                f"{self.get_subpath()}/api/v1/camera/{camera.identifier}/snapshot"
            )
            return
        await self.response_success(
            response=jpg,
            headers={
                "Content-Type": "image/jpeg",
                "Cache-Control": "private, max-age=86400",
            },
        )

    async def get_continuous_formats(self, camera_identifier: str) -> None:
        """Return the formats in a period, so the page knows what it can offer."""
        camera = self._export_camera(
            camera_identifier, cast("bool", self.request_arguments["failed"])
        )
        if camera is None:
            return
        parts = await self.run_in_executor(
            recorded_parts,
            self._get_session,
            camera.identifier,
            cast("int", self.request_arguments["start_timestamp"]),
            cast("int", self.request_arguments["end_timestamp"]),
        )
        await self.response_success(
            response={
                "parts": parts,
                # File types that can not hold the original
                "not_original": [
                    container
                    for container in VALID_DOWNLOAD_CONTAINERS
                    if not all(can_hold(container, part["codec"]) for part in parts)
                ],
            }
        )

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
        container = cast("str", self.request_arguments["container"])
        segments_folder = str(getattr(camera, "segments_folder", "") or "")
        download_id = cast("str | None", self.request_arguments.get("download_id"))

        def on_progress(percent: float) -> None:
            if self._left:
                raise DownloadCancelled
            if download_id:
                _DOWNLOAD_PROGRESS[camera.identifier, download_id] = percent

        try:
            files = await self.run_in_executor(
                partial(
                    prepare_download_files,
                    self._get_session,
                    camera.identifier,
                    start_timestamp,
                    end_timestamp,
                    requested_format=requested_format,
                    utc_offset=self.utc_offset,
                    segments_folder=segments_folder,
                    container=container,
                    on_progress=on_progress,
                )
            )
        except DownloadCancelled:
            LOGGER.debug("Nobody waits for the download of %s", camera_identifier)
            return
        except ValueError as err:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(err))
            return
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
        finally:
            _DOWNLOAD_PROGRESS.pop((camera.identifier, download_id), None)

        if not files or not all(os.path.isfile(file.file_path) for file in files):
            await self.run_in_executor(discard_download, files)
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason="No continuous recording found for the requested time range",
            )
            return

        artifact = files[0]
        try:
            if self.request_arguments["proof"]:
                self.audit_as(description="Downloaded a recording with proof")
                artifact = await self.run_in_executor(
                    self._add_proof, camera, files, start_timestamp, end_timestamp
                )
            elif len(files) > 1:
                artifact = await self.run_in_executor(
                    zip_download, files, TEMP_DIR
                )
        except (OSError, TNSError) as err:
            LOGGER.error("Could not pack a download: %s", err)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="The proof could not be made"
                if self.request_arguments["proof"]
                else "The files could not be packed",
            )
            return

        try:
            file_size = os.path.getsize(artifact.file_path)
            self.set_header("Content-Type", artifact.content_type)
            self.set_header("Content-Length", str(file_size))
            self.set_header(
                "Content-Disposition",
                f'attachment; filename="{artifact.download_filename}"',
            )
            self.set_header("Access-Control-Expose-Headers", "Content-Disposition")

            if await send_file(self, artifact.file_path, 0, file_size):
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
                await self.run_in_executor(_safe_unlink, artifact.file_path)
        return

    def _add_proof(
        self,
        camera: AbstractCamera | FailedCamera,
        files: list[ContinuousDownloadArtifact],
        start: float,
        end: float,
    ) -> ContinuousDownloadArtifact:
        """Return a ZIP file with the videos and their proof instead of the videos."""
        user = self.current_user
        os.makedirs(TEMP_DIR, exist_ok=True)
        zip_path = os.path.join(TEMP_DIR, f"tns_download_{uuid.uuid4().hex}.zip")
        try:
            write_with_proof(
                self._vis,
                self._get_session,
                [
                    Video(file.file_path, file.download_filename, file.period)
                    for file in files
                ],
                zip_path,
                Export(
                    camera_identifier=camera.identifier,
                    camera_name=camera.name,
                    start=start,
                    end=end,
                    exported_by=user.username if user else None,
                    converted=files[0].converted,
                ),
            )
        finally:
            discard_download(files)
        return ContinuousDownloadArtifact(
            file_path=zip_path,
            download_filename=zip_filename(files),
            delete_after_send=True,
            content_type=ZIP_TYPE,
        )

    def _export_camera(
        self, camera_identifier: str, failed: bool
    ) -> AbstractCamera | FailedCamera | None:
        """Return the camera to export from, or answer why not."""
        camera = self._get_camera(camera_identifier, failed=failed)
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return None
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
            return None
        return camera

    async def export_tns_video(self, camera_identifier: str) -> None:
        """Export a period as a signed TNS Video file, with TNS Player if asked."""
        body = self.json_body
        start_timestamp = cast("int", body["start_timestamp"])
        end_timestamp = cast("int", body["end_timestamp"])
        if start_timestamp > end_timestamp:
            self.response_error(
                HTTPStatus.BAD_REQUEST,
                reason="start_timestamp must be less than or equal to end_timestamp",
            )
            return
        if not self._password_ok():
            return
        camera = self._export_camera(camera_identifier, cast("bool", body["failed"]))
        if camera is None:
            return
        await self._send_tns_video(
            camera, start_timestamp, end_timestamp, cast("str", body["format"])
        )

    async def export_recording_tns_video(
        self, camera_identifier: str, recording_id: str
    ) -> None:
        """Export one recording, with its lookback, as a signed TNS Video file."""
        body = self.json_body
        if not self._password_ok():
            return
        camera = self._export_camera(camera_identifier, cast("bool", body["failed"]))
        if camera is None:
            return

        def find() -> tuple[float, float] | None:
            with self._get_session() as session:
                recording = session.execute(
                    select(Recordings)
                    .where(Recordings.id == int(recording_id))
                    .where(Recordings.camera_identifier == camera.identifier)
                ).scalar_one_or_none()
                if recording is None:
                    return None
                # Saved with the recording, so a later lookback change does not move it
                start = recording.adjusted_start_time or recording.start_time
                end = recording.end_time.timestamp() if recording.end_time else None
                return (start.timestamp(), time.time() if end is None else end)

        period = await self.run_in_executor(find)
        if period is None:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Recording {recording_id} not found",
            )
            return
        await self._send_tns_video(
            camera,
            int(period[0]),
            int(period[1]) + 1,
            DEFAULT_DOWNLOAD_FORMAT,
        )

    def _password_ok(self) -> bool:
        """Answer why the password cannot be used, or return True."""
        password = cast("str | None", self.json_body["password"]) or None
        if password is not None and len(password) < MIN_PASSWORD_LENGTH:
            self.response_error(
                HTTPStatus.BAD_REQUEST,
                reason=f"The password needs at least {MIN_PASSWORD_LENGTH} characters",
            )
            return False
        return True

    async def _send_tns_video(
        self,
        camera: AbstractCamera | FailedCamera,
        start_timestamp: int,
        end_timestamp: int,
        requested_format: str,
    ) -> None:
        """Make the TNS Video file of a period and send it."""
        body = self.json_body
        camera_identifier = camera.identifier
        password = cast("str | None", body["password"]) or None
        player_dir = None
        if body["include_player"]:
            player_dir = await self.run_in_executor(find_player_bundle)
            if player_dir is None:
                self.response_error(
                    HTTPStatus.BAD_REQUEST,
                    reason=(
                        "TNS Player is not installed on this TNS. Export without it, "
                        "or install it first"
                    ),
                )
                return
        self.audit_as(
            description="Exported a recording as TNS Video"
            + (" (locked with a password)" if password else "")
        )

        download_id = cast("str | None", body["download_id"])
        inner = str(DOWNLOAD_CONTAINER_PRESETS[TNS_VIDEO_CONTAINER]["inner"])

        def report(percent: float) -> None:
            if self._left:
                raise DownloadCancelled
            if download_id:
                _DOWNLOAD_PROGRESS[camera.identifier, download_id] = percent

        try:
            files = await self.run_in_executor(
                partial(
                    prepare_download_files,
                    self._get_session,
                    camera.identifier,
                    start_timestamp,
                    end_timestamp,
                    requested_format=requested_format,
                    utc_offset=self.utc_offset,
                    segments_folder=str(getattr(camera, "segments_folder", "") or ""),
                    container=inner,
                    on_progress=lambda percent: report(percent * _VIDEO_SHARE / 100),
                )
            )
            if not files or not all(os.path.isfile(file.file_path) for file in files):
                await self.run_in_executor(discard_download, files)
                self.response_error(
                    HTTPStatus.NOT_FOUND,
                    reason="No recording found for the requested time range",
                )
                return
            artifact = await self.run_in_executor(
                partial(
                    self._make_tns_videos,
                    camera,
                    files,
                    start_timestamp,
                    end_timestamp,
                    password=password,
                    player_dir=player_dir,
                    on_progress=lambda done, total: report(
                        _VIDEO_SHARE + (100 - _VIDEO_SHARE) * done / (total or 1)
                    ),
                )
            )
        except DownloadCancelled:
            LOGGER.debug("Nobody waits for the export of %s", camera_identifier)
            return
        except ValueError as err:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(err))
            return
        except (RuntimeError, OSError, TNSError, TnsvError) as err:
            LOGGER.error("TNS Video export failed for %s: %s", camera_identifier, err)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason=str(err)
                if isinstance(err, NoVideoEncoderError)
                else "The TNS Video file could not be made",
            )
            return
        finally:
            password = None
            _DOWNLOAD_PROGRESS.pop((camera.identifier, download_id), None)

        try:
            file_size = os.path.getsize(artifact.file_path)
            self.set_header("Content-Type", artifact.content_type)
            self.set_header("Content-Length", str(file_size))
            self.set_header(
                "Content-Disposition",
                f'attachment; filename="{artifact.download_filename}"',
            )
            self.set_header("Access-Control-Expose-Headers", "Content-Disposition")
            if await send_file(self, artifact.file_path, 0, file_size):
                self.finish()
        except Exception as err:  # pylint: disable=broad-except
            LOGGER.error("Sending a TNS Video export failed for %s: %s",
                         camera_identifier, err)
            if not self._finished:
                self.response_error(
                    HTTPStatus.INTERNAL_SERVER_ERROR, reason="Download failed"
                )
        finally:
            await self.run_in_executor(_safe_unlink, artifact.file_path)

    def _make_tns_videos(  # noqa: PLR0913
        self,
        camera: AbstractCamera | FailedCamera,
        files: list[ContinuousDownloadArtifact],
        start: float,
        end: float,
        *,
        password: str | None,
        player_dir: str | None,
        on_progress: Callable[[int, int], None],
    ) -> ContinuousDownloadArtifact:
        """Return the TNS Video file, or a ZIP file if there are several or a player."""
        user = self.current_user
        os.makedirs(TEMP_DIR, exist_ok=True)
        total = sum(os.path.getsize(file.file_path) for file in files)
        before = 0
        manifest: dict[str, Any] = {}
        videos: list[ContinuousDownloadArtifact] = []

        def report(done: int, _total: int) -> None:
            on_progress(before + done, total)

        def export_of(file: ContinuousDownloadArtifact) -> Export:
            period = file.period or (start, end)
            return Export(
                camera_identifier=camera.identifier,
                camera_name=camera.name,
                start=period[0],
                end=period[1],
                exported_by=user.username if user else None,
                converted=file.converted,
            )

        try:
            for file in files:
                stem = os.path.splitext(file.download_filename)[0]
                video = ContinuousDownloadArtifact(
                    file_path=os.path.join(
                        TEMP_DIR, f"tns_download_{uuid.uuid4().hex}.tnsv"
                    ),
                    download_filename=f"{stem}.{TNS_VIDEO_CONTAINER}",
                    delete_after_send=True,
                    content_type=TNS_VIDEO_TYPE,
                )
                manifest = write_tns_video(
                    self._vis,
                    self._get_session,
                    file.file_path,
                    video.file_path,
                    export_of(file),
                    password=password,
                    utc_offset_minutes=int(self.utc_offset.total_seconds() // 60),
                    video_info=probe_video_info(file.file_path),
                    progress=report,
                )
                videos.append(video)
                before += os.path.getsize(file.file_path)
        except BaseException:
            discard_download(videos)
            raise
        finally:
            discard_download(files)
        if player_dir is None:
            return videos[0] if len(videos) == 1 else zip_download(videos, TEMP_DIR)

        zip_path = os.path.join(TEMP_DIR, f"tns_download_{uuid.uuid4().hex}.zip")
        try:
            write_player_zip(
                [Video(video.file_path, video.download_filename) for video in videos],
                zip_path,
                player_dir,
                tns_video_readme(
                    manifest,
                    [video.download_filename for video in videos],
                    own_key_code(self._vis),
                    player_program_name(),
                    replace(export_of(files[0]), start=start, end=end),
                ),
            )
        finally:
            discard_download(videos)
        return ContinuousDownloadArtifact(
            file_path=zip_path,
            download_filename=zip_filename(files),
            delete_after_send=True,
            content_type=ZIP_TYPE,
        )

    async def get_continuous_download_progress(self, camera_identifier: str) -> None:
        """Return how much of a download is converted, None if nothing is known."""
        key = (camera_identifier, cast("str", self.request_arguments["download_id"]))
        await self.response_success(response={"percent": _DOWNLOAD_PROGRESS.get(key)})

    def _resolve_purge_camera_ids(
        self, camera_identifiers: list[str] | None
    ) -> list[str]:
        """Resolve which cameras should pause writers for a purge."""
        if camera_identifiers:
            return list(camera_identifiers)
        cameras = self._get_cameras() or {}
        failed = self._get_failed_cameras() or {}
        return list({*cameras.keys(), *failed.keys()})

    def _begin_recording_purge(self, camera_identifiers: list[str]) -> list:
        """Close in-progress event clips and hold new ones until the purge ends.

        Camera pipelines (live, analysis, continuous segment writers) are never
        stopped: like a production VMS, a purge only removes closed media.
        Stopping and restarting every camera turned a delete into a fleet-wide
        restart and is what exposed the Windows hang this replaced.
        """
        paused_nvrs: list = []
        for camera_id in camera_identifiers:
            try:
                nvr = self._vis.get_registered_domain(Domain.NVR, camera_id)
            except DomainNotRegisteredError:
                continue
            try:
                nvr.begin_recording_purge()
                paused_nvrs.append(nvr)
            except Exception:  # pylint: disable=broad-except
                LOGGER.exception(
                    "Failed to begin recording purge for NVR %s", camera_id
                )
        return paused_nvrs

    def _end_recording_purge(self, paused_nvrs: list) -> None:
        """Allow event recorders to start again after a purge."""
        for nvr in paused_nvrs:
            try:
                nvr.end_recording_purge()
            except Exception:  # pylint: disable=broad-except
                LOGGER.exception(
                    "Failed to end recording purge for NVR %s",
                    getattr(getattr(nvr, "camera", None), "identifier", nvr),
                )

    def _reset_in_memory_people_counters(self, camera_identifiers: list[str]) -> None:
        """Reset in-memory TripwireTracker people counters for purged cameras."""
        for camera_id in camera_identifiers:
            try:
                detector = self._vis.get_registered_domain(
                    Domain.OBJECT_DETECTOR, camera_id
                )
            except DomainNotRegisteredError:
                continue
            tripwire = getattr(detector, "tripwire", None)
            people = getattr(tripwire, "people", None)
            if people is not None:
                people.in_count = 0
                people.out_count = 0

    def _notify_recordings_purged(self, camera_identifiers: list[str]) -> None:
        """Tell open UIs a purge finished so lists and counters re-fetch.

        Delete All answers before its background purge ends; without this the
        UI's last refresh can land before the rows are gone and stay stale.
        """
        for camera_id in camera_identifiers:
            announce_recordings_changed(self._vis, camera_id, "purged")

    def _sweep_camera_media_dirs(
        self, camera_identifiers: list[str], before: float | None = None
    ) -> int:
        """Remove leftover closed media even when DB rows are already gone.

        Live writer working folders are left alone and only files last written
        before ``before`` are removed, so segments the running pipelines write
        during the purge survive with their rows.
        """
        removed = 0
        with self._get_session() as session:
            locked = LockedFiles.read(session)
        for camera_id in camera_identifiers:
            camera = self._get_camera(camera_id) or self._get_camera(
                camera_id, failed=True
            )
            if camera is None:
                continue
            try:
                removed += wipe_camera_media_directories(
                    camera,
                    before=before,
                    include_live_writer_dirs=False,
                    keep=locked,
                )
            except Exception:  # pylint: disable=broad-except
                LOGGER.exception(
                    "Failed to wipe media directories for camera %s", camera_id
                )
        return removed

    async def _run_recording_purge(
        self,
        camera_identifiers: list[str] | None,
        delete_callable,
        *,
        include_snapshots: bool = True,
        wipe_leftover_dirs: bool = False,
    ) -> dict:
        """Delete recordings/snapshots while every camera keeps running.

        Only in-progress event clips are closed (and new ones held) for the
        duration; continuous writers, live and analysis are untouched. Rows go
        first, then leftover closed files older than the purge cutoff, so media
        written during the purge stays consistent with its rows.
        """
        loop = asyncio.get_running_loop()
        purge_ids = self._resolve_purge_camera_ids(camera_identifiers)
        paused_nvrs = await loop.run_in_executor(
            _PURGE_EXECUTOR, self._begin_recording_purge, purge_ids
        )
        if paused_nvrs:
            await asyncio.sleep(_PURGE_SETTLE_SECONDS)
        try:
            cutoff = time.time()
            result = await loop.run_in_executor(_PURGE_EXECUTOR, delete_callable)
            if not isinstance(result, dict):
                result = {"deleted": bool(result)}
            # delete_all_recordings already clears snapshots when asked; only run
            # the dedicated helper when the primary delete did not.
            if include_snapshots and "deleted_snapshots" not in result:
                snapshot_result = await loop.run_in_executor(
                    _PURGE_EXECUTOR,
                    delete_camera_snapshots,
                    self._get_session,
                    camera_identifiers,
                )
                result["deleted_snapshots"] = snapshot_result.get(
                    "deleted_snapshots", 0
                )
                result["deleted_files_on_disk"] = int(
                    result.get("deleted_files_on_disk", 0)
                ) + int(snapshot_result.get("deleted_files_on_disk", 0))
            if "deleted_tripwire_events" in result:
                self._reset_in_memory_people_counters(purge_ids)
            if wipe_leftover_dirs:
                swept = await loop.run_in_executor(
                    _PURGE_EXECUTOR,
                    self._sweep_camera_media_dirs,
                    purge_ids,
                    cutoff,
                )
                result["wiped_leftover_files"] = swept
                result["deleted_files_on_disk"] = int(
                    result.get("deleted_files_on_disk", 0)
                ) + int(swept)
            self._notify_recordings_purged(purge_ids)
            pending = pending_file_removals()
            if pending:
                result["pending_locked_files"] = pending
                _schedule_pending_removal_retries(loop)
            return result
        finally:
            await loop.run_in_executor(
                _PURGE_EXECUTOR, self._end_recording_purge, paused_nvrs
            )

    async def _refuse_if_locked(
        self,
        camera_identifier: str,
        *,
        start: float | None = None,
        end: float | None = None,
        recording_id: str | None = None,
    ) -> bool:
        """Answer the request if what should be deleted is locked."""

        def find() -> RecordingLocks | None:
            start_time = None if start is None else utc_from_timestamp(start)
            end_time = None if end is None else utc_from_timestamp(end)
            with self._get_session() as session:
                if recording_id is not None:
                    recording = session.scalar(
                        select(Recordings)
                        .where(Recordings.id == int(recording_id))
                        .where(Recordings.camera_identifier == camera_identifier)
                    )
                    if recording is None:
                        return None
                    start_time = recording.start_time
                    end_time = recording.end_time
                found = active_locks(
                    session, [camera_identifier], start=start_time, end=end_time
                )
                return found[0] if found else None

        lock = await self.run_in_executor(find)
        if lock is None:
            return False
        self.audit_as(description="Tried to delete locked recordings")
        self.response_error(
            HTTPStatus.CONFLICT,
            reason=f"This recording of {lock.camera_name} is {describe_lock(lock)}",
        )
        return True

    async def _with_locks(self, result: dict, cameras: list[str] | None) -> dict:
        """Add the names of cameras of which something stays, because it is locked."""

        def read() -> list[str]:
            with self._get_session() as session:
                locks = active_locks(session, cameras)
                return sorted({lock.camera_name for lock in locks}, key=str.casefold)

        return {**result, "locked_cameras": await self.run_in_executor(read)}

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

        start_timestamp = cast("int | None", self.request_arguments["start_timestamp"])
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

        # One recording, unlike a day of which the rest can go
        if start_timestamp is not None and end_timestamp is not None:
            if await self._refuse_if_locked(
                camera.identifier, start=start_timestamp + 1, end=end_timestamp - 1
            ):
                return

        result = await self._run_recording_purge(
            [camera.identifier],
            partial(
                delete_continuous_segments,
                self._get_session,
                camera.identifier,
                self.utc_offset,
                date,
                start_timestamp,
                end_timestamp,
            ),
            include_snapshots=False,
        )
        result = await self._with_locks(result, [camera.identifier])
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

        include_continuous = cast("bool", self.request_arguments["include_continuous"])
        # Fire-and-forget: pausing writers, deleting GBs of fragments, and
        # staggered-resuming 16 cameras can take 20-60s on a busy install.
        # Keeping the HTTP response open that long makes the UI feel frozen
        # even though work is progressing. Schedule the purge as a
        # background task on the event loop and respond immediately with
        # ``accepted: true``; the frontend invalidates its queries and the
        # recordings list will refresh once the backend task completes.
        purge_coro = self._run_recording_purge(
            target_cams,
            partial(
                delete_all_recordings,
                self._get_session,
                self.utc_offset,
                target_cams,
                include_continuous,
                True,  # include_snapshots
                True,  # include_detection_rows
            ),
            include_snapshots=True,
            wipe_leftover_dirs=True,
        )

        async def _run_background_purge() -> None:
            try:
                await purge_coro
            except Exception:  # pylint: disable=broad-except
                LOGGER.exception(
                    "Background delete_all_recordings purge failed for %s",
                    target_cams,
                )

        # Local import avoids a webserver package import cycle at module load.
        from tns.components.webserver import run_background  # noqa: PLC0415

        run_background(_run_background_purge(), _PENDING_BACKGROUND_PURGES)
        await self.response_success(
            response=await self._with_locks(
                {
                    "accepted": True,
                    "camera_identifiers": target_cams,
                    "include_continuous": include_continuous,
                },
                target_cams,
            )
        )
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

            # Full camera purge (no date): same thorough cleanup as Delete All.
            if date is None:
                result = await self._run_recording_purge(
                    [camera.identifier],
                    partial(
                        delete_all_recordings,
                        self._get_session,
                        self.utc_offset,
                        [camera.identifier],
                        True,
                        True,
                        True,
                    ),
                    include_snapshots=True,
                    wipe_leftover_dirs=True,
                )
                result = await self._with_locks(result, [camera.identifier])
                await self.response_success(response=result)
                return

            result = await self._run_recording_purge(
                [camera.identifier],
                partial(
                    delete_camera_recordings_with_counts,
                    self._get_session,
                    camera.identifier,
                    self.utc_offset,
                    date,
                ),
                include_snapshots=False,
                wipe_leftover_dirs=False,
            )
            result = await self._with_locks(result, [camera.identifier])
            await self.response_success(response=result)
            return

        if recording_id is not None and await self._refuse_if_locked(
            camera.identifier, recording_id=recording_id
        ):
            return

        # Single recording delete does not need a full writer pause.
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
