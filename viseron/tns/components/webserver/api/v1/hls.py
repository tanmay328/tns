"""API handler for vod."""

from __future__ import annotations

import datetime
import hashlib
import logging
import os
from dataclasses import dataclass
from http import HTTPStatus
from itertools import pairwise
from math import ceil
from typing import TYPE_CHECKING

import voluptuous as vol
from sqlalchemy import func, select

from tns.components.storage.const import (
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.models import Files, Recordings
from tns.components.storage.queries import get_time_period_fragments
from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.permissions import PLAYBACK_VIEW
from tns.components.webserver.file_key_handler import MAX_FILE_KEY
from tns.const import CAMERA_SEGMENT_DURATION, HLS_SKIP_BOUNDARY_TARGET_DURATIONS
from tns.domains.camera import AbstractCamera
from tns.domains.camera.const import CHUNKS_DIR_NAME
from tns.domains.camera.fragmenter import (
    Fragment,
    gap_in_fragments,
    generate_playlist,
    get_available_timespans,
)
from tns.domains.camera.mp4_fmp4 import (
    get_hourly_fmp4_index,
    is_damaged,
    read_init_segment,
    render_virtual_segment,
)
from tns.helpers import client_current_datetime, daterange_to_utc, utcnow
from tns.helpers.fixed_size_dict import FixedSizeDict
from tns.helpers.platform import to_files_url
from tns.helpers.recording_files import (
    INIT_FILENAME,
    SUB_STREAM_INIT_FILENAME,
    is_hourly_file,
    is_sub_stream_file,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.orm import Session

    from tns.domains.camera import FailedCamera

LOGGER = logging.getLogger(__name__)


# Pieces of the same start of a recorder follow each other this closely
_SAME_RECORDER_SECONDS = 0.2
# Header of a piece by the camera and the key of its file. None if it has none, and an
# empty text if the piece is damaged.
_PIECE_HEADERS: FixedSizeDict[tuple[str, int], str | None] = FixedSizeDict(maxlen=5000)
_HEADERS: FixedSizeDict[tuple[str, str], bytes] = FixedSizeDict(maxlen=200)
_DAMAGED = ""


def count_files_removed(
    previous_list: list[Fragment], current_list: list[Fragment]
) -> int:
    """Count the number of Fragments removed from the previous playlist."""
    if not previous_list:
        return 0
    if not current_list:
        return len(previous_list)

    index = 0
    for index, file in enumerate(previous_list):
        if file.filename == current_list[0].filename:
            return index
    return index + 1


def count_discontinuities(fragments: list[Fragment]) -> int:
    """Count the discontinuities between consecutive Fragments."""
    return sum(
        1
        for previous, fragment in pairwise(fragments)
        if gap_in_fragments(previous, fragment)
        or previous.init_uri != fragment.init_uri
    )


def count_matching_fragments(
    previous_list: list[Fragment], current_list: list[Fragment]
) -> int:
    """Count the leading Fragments that are the same in both lists."""
    count = 0
    for previous, current in zip(previous_list, current_list):
        if previous.filename != current.filename:
            break
        count += 1
    return count


@dataclass
class HlsClient:
    """Dataclass for HLS client to keep track of removed files in live playlists."""

    client_id: str
    fragments: list[Fragment]
    media_sequence: int
    discontinuity_sequence: int
    target_duration: int


class HlsAPIHandler(BaseAPIHandler):
    """API handler for HLS."""

    hls_client_ids: FixedSizeDict[str, HlsClient] = FixedSizeDict(maxlen=500)

    routes = [
        {
            "requires_permission": [PLAYBACK_VIEW],
            "path_pattern": (
                r"/hls/(?P<camera_identifier>[A-Za-z0-9_]+)/"
                r"(?P<recording_id>[0-9]+)/index.m3u8"
            ),
            "supported_methods": ["GET"],
            "method": "get_recording_hls_playlist",
            "allow_token_parameter": True,
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("_HLS_skip", default=None): vol.Maybe(
                        vol.In(["YES", "v2"])
                    ),
                }
            ),
        },
        {
            "requires_permission": [PLAYBACK_VIEW],
            "path_pattern": (r"/hls/(?P<camera_identifier>[A-Za-z0-9_]+)/index.m3u8"),
            "supported_methods": ["GET"],
            "method": "get_hls_playlist_time_period",
            "allow_token_parameter": True,
            "request_arguments_schema": vol.Schema(
                {
                    vol.Required("start_timestamp"): vol.Coerce(int),
                    vol.Optional("end_timestamp", default=None): vol.Maybe(
                        vol.Coerce(int)
                    ),
                    vol.Optional("date", default=None): vol.Maybe(str),
                    vol.Optional("_HLS_skip", default=None): vol.Maybe(
                        vol.In(["YES", "v2"])
                    ),
                }
            ),
        },
        {
            "requires_permission": [PLAYBACK_VIEW],
            "path_pattern": (
                r"/hls/(?P<camera_identifier>[A-Za-z0-9_]+)/available_timespans"
            ),
            "supported_methods": ["GET"],
            "method": "get_available_timespans",
            "request_arguments_schema": vol.Schema(
                vol.Any(
                    {
                        vol.Required("time_from"): vol.Coerce(int),
                        vol.Optional("time_to", default=None): vol.Maybe(
                            vol.Coerce(int)
                        ),
                    },
                    {
                        vol.Required("date"): str,
                    },
                )
            ),
        },
        {
            "requires_permission": [PLAYBACK_VIEW],
            "path_pattern": (
                r"/hls/(?P<camera_identifier>[A-Za-z0-9_]+)/compact/"
                r"(?P<file_key>[0-9a-f]+)/init\.mp4"
            ),
            "supported_methods": ["GET"],
            "method": "get_compact_init",
            "allow_token_parameter": True,
        },
        {
            "requires_permission": [PLAYBACK_VIEW],
            "path_pattern": (
                r"/hls/(?P<camera_identifier>[A-Za-z0-9_]+)/header/"
                r"(?P<digest>[0-9a-f]+)/init\.mp4"
            ),
            "supported_methods": ["GET"],
            "method": "get_piece_header",
            "allow_token_parameter": True,
        },
        {
            "requires_permission": [PLAYBACK_VIEW],
            "path_pattern": (
                r"/hls/(?P<camera_identifier>[A-Za-z0-9_]+)/compact/"
                r"(?P<file_key>[0-9a-f]+)/(?P<segment_index>[0-9]+)\.m4s"
            ),
            "supported_methods": ["GET"],
            "method": "get_compact_segment",
            "allow_token_parameter": True,
        },
    ]

    async def get_recording_hls_playlist(
        self, camera_identifier: str, recording_id: int
    ):
        """Get the HLS playlist for a recording."""
        camera = self._get_camera(camera_identifier, failed=True)

        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        hls_client_id = self.request.headers.get("Hls-Client-Id", None)
        subpath = self.get_subpath()
        playlist = await self.run_in_executor(
            _generate_playlist,
            self._get_session,
            hls_client_id,
            camera,
            recording_id,
            subpath,
            self.request_arguments["_HLS_skip"] is not None,
            pool="hls_live",
        )
        if not playlist:
            self.response_error(
                HTTPStatus.NOT_FOUND, f"Recording with id {recording_id} not found"
            )
            return

        self.set_header("Content-Type", "application/x-mpegURL")
        self.set_header("Cache-Control", "no-cache")
        await self.response_success(response=playlist)

    async def get_hls_playlist_time_period(
        self,
        camera_identifier: str,
    ):
        """Get the HLS playlist for a time period."""
        camera = self._get_camera(camera_identifier, failed=True)

        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        hls_client_id = self.request.headers.get("Hls-Client-Id", None)
        subpath = self.get_subpath()
        playlist = await self.run_in_executor(
            _generate_playlist_time_period,
            self._get_session,
            camera,
            hls_client_id,
            self.utc_offset,
            self.request_arguments["start_timestamp"],
            self.request_arguments["end_timestamp"],
            self.request_arguments["date"],
            subpath,
            self.request_arguments["_HLS_skip"] is not None,
            pool="hls_live",
        )
        if not playlist:
            self.response_error(
                HTTPStatus.NOT_FOUND, "HLS playlist could not be generated"
            )
            return

        self.set_header("Content-Type", "application/x-mpegURL")
        self.set_header("Cache-control", "no-cache, must-revalidate, max-age=0")
        await self.response_success(response=playlist)

    async def get_available_timespans(
        self,
        camera_identifier: str,
    ):
        """Get the available timespans of HLS fragments for a time period."""
        camera = self._get_camera(camera_identifier, failed=True)

        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        # Convert local start of day to UTC
        if "date" in self.request_arguments:
            _time_from, _time_to = daterange_to_utc(
                self.request_arguments["date"], self.utc_offset
            )
            time_from = _time_from.timestamp()
            time_to = _time_to.timestamp()
        else:
            time_from = self.request_arguments["time_from"]
            time_to = self.request_arguments["time_to"]

        timespans = await self.run_in_executor(
            get_available_timespans,
            self._get_session,
            [camera.identifier],
            time_from,
            time_to,
            pool="hls_live",
        )
        await self.response_success(response={"timespans": timespans})

    async def get_compact_init(self, camera_identifier: str, file_key: str):
        """Serve virtual fMP4 init.mp4 synthesized from a compacted hourly MP4."""
        camera = self._get_camera(camera_identifier, failed=True)
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        init_bytes = await self.run_in_executor(
            _load_compact_init,
            self._get_session,
            camera.identifier,
            file_key,
            pool="hls_live",
        )
        if init_bytes is None:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason="Compacted init segment not found",
            )
            return

        await self.response_success(
            response=init_bytes,
            headers={
                "Content-Type": "video/mp4",
                "Cache-Control": "private, max-age=3600",
            },
        )

    async def get_piece_header(self, camera_identifier: str, digest: str):
        """Serve the header that pieces of a playlist were recorded with."""
        camera = self._get_camera(camera_identifier, failed=True)
        header = _HEADERS.get((camera.identifier, digest)) if camera else None
        if header is None:
            self.response_error(HTTPStatus.NOT_FOUND, reason="Header not found")
            return
        await self.response_success(
            response=header,
            headers={
                "Content-Type": "video/mp4",
                "Cache-Control": "private, max-age=3600",
            },
        )

    async def get_compact_segment(
        self, camera_identifier: str, file_key: str, segment_index: str
    ):
        """Serve one GOP-aligned virtual fMP4 segment from a compacted hourly MP4."""
        camera = self._get_camera(camera_identifier, failed=True)
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        segment_bytes = await self.run_in_executor(
            _load_compact_segment,
            self._get_session,
            camera.identifier,
            file_key,
            int(segment_index),
            pool="hls_live",
        )
        if segment_bytes is None:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason="Compacted segment not found",
            )
            return

        await self.response_success(
            response=segment_bytes,
            headers={
                "Content-Type": "video/iso.segment",
                "Cache-Control": "private, max-age=3600",
            },
        )


def _get_init_file(
    get_session: Callable[[], Session],
    camera: AbstractCamera | FailedCamera,
    filename: str = INIT_FILENAME,
) -> str | None:
    """Get the init file for a camera."""
    # Normally in the first tier, so avoid querying every tier on each playlist poll
    if isinstance(camera, AbstractCamera):
        for init_file in (
            os.path.join(camera.segments_folder, CHUNKS_DIR_NAME, filename),
            os.path.join(camera.segments_folder, filename),
        ):
            if os.path.exists(init_file):
                return init_file

    with get_session() as session:
        stmt = (
            select(Files.directory)
            .where(Files.camera_identifier == camera.identifier)
            .where(Files.category == TIER_CATEGORY_RECORDER)
            .where(Files.subcategory == TIER_SUBCATEGORY_SEGMENTS)
            .group_by(Files.directory)
            .order_by(func.min(Files.tier_id), func.max(Files.created_at).desc())
        )
        directories = session.execute(stmt).scalars().all()

    for directory in directories:
        init_file = os.path.join(directory, filename)
        if os.path.exists(init_file):
            return init_file
    LOGGER.error(f"Could not find {filename} file for camera {camera.identifier}")
    return None


def _resolve_init_uris(
    get_session: Callable[[], Session],
    camera: AbstractCamera | FailedCamera,
    subpath: str,
    fragments: list[Fragment],
) -> str | None:
    """Return the init URI of the playlist.

    Pieces of the sub stream have another picture size than the rest and get an init
    file of their own.
    """
    sub_stream_pieces = [
        fragment
        for fragment in fragments
        if fragment.init_uri is None and is_sub_stream_file(fragment.filename)
    ]
    if sub_stream_pieces and (
        init_file := _get_init_file(get_session, camera, SUB_STREAM_INIT_FILENAME)
    ):
        init_uri = to_files_url(subpath, init_file)
        for fragment in sub_stream_pieces:
            fragment.init_uri = init_uri

    if init_file := _get_init_file(get_session, camera):
        return to_files_url(subpath, init_file)
    if fragments and all(fragment.init_uri for fragment in fragments):
        return fragments[0].init_uri
    return None


def _read_piece_header(camera_identifier: str, file: Files) -> str | None:
    """Return which header a piece was recorded with, see _PIECE_HEADERS."""
    key = (camera_identifier, file.file_key)
    if key in _PIECE_HEADERS:
        return _PIECE_HEADERS[key]
    if is_damaged(file.path):
        LOGGER.warning("%s is damaged and left out of playback", file.path)
        digest: str | None = _DAMAGED
    elif (header := read_init_segment(file.path)) is not None:
        digest = hashlib.sha256(header).hexdigest()[:32]
        _HEADERS[(camera_identifier, digest)] = header
    elif not os.path.exists(file.path):
        # It is just being moved to another tier
        return None
    else:
        digest = None
    _PIECE_HEADERS[key] = digest
    return digest


def _header_uri(camera_identifier: str, subpath: str, digest: str) -> str:
    return f"{subpath}/api/v1/hls/{camera_identifier}/header/{digest}/init.mp4"


def use_own_headers(
    subpath: str, pieces: list[tuple[Fragment, Files]]
) -> list[Fragment]:
    """Point pieces to the header they were recorded with, and drop damaged ones.

    The header changes with the settings of the camera and of its recording, and the
    file with the current one does not fit older pieces. A recorder has only one header
    from start to end, and only its last piece can be cut off. So not every file must
    be opened.
    """
    kept: list[Fragment] = []
    run_digest: str | None = None
    for index, (fragment, file) in enumerate(pieces):
        following = pieces[index + 1][0] if index + 1 < len(pieces) else None
        starts_run = index == 0 or not _follows(pieces[index - 1][0], fragment)
        ends_run = following is not None and not _follows(fragment, following)
        digest = run_digest
        if starts_run or ends_run:
            digest = _read_piece_header(file.camera_identifier, file)
        if digest == _DAMAGED:
            continue
        if starts_run or digest is not None:
            run_digest = digest
        if digest is not None:
            if (file.camera_identifier, digest) not in _HEADERS:
                # Pushed out by others in the meantime
                _PIECE_HEADERS.pop((file.camera_identifier, file.file_key), None)
                digest = _read_piece_header(file.camera_identifier, file)
            if digest:
                fragment.init_uri = _header_uri(file.camera_identifier, subpath, digest)
        kept.append(fragment)
    return kept


def _follows(previous: Fragment, fragment: Fragment) -> bool:
    """Return if a piece comes from the same start of the recorder."""
    gap = (fragment.creation_time - previous.creation_time).total_seconds()
    return (
        abs(gap - previous.duration) <= _SAME_RECORDER_SECONDS
        and is_sub_stream_file(previous.filename)
        == is_sub_stream_file(fragment.filename)
    )


def get_target_duration(fragments: list[Fragment]) -> int:
    """Get the target duration for HLS playlist."""
    target_duration = 0
    if fragments:
        target_duration = ceil(max(f.duration for f in fragments))
    target_duration = max(target_duration, CAMERA_SEGMENT_DURATION)
    return target_duration


def update_hls_client(
    hls_client_id: str,
    fragments: list[Fragment],
) -> tuple[HlsClient, int]:
    """Keep track of HLS client media and discontinuity sequence.

    Only call this for playlists that are returned to the client, since the fragments
    are stored as the client's previous playlist.
    Returns the client and the number of leading fragments it already received.
    """
    hls_client = HlsAPIHandler.hls_client_ids.get(hls_client_id, None)
    if hls_client:
        removed = count_files_removed(hls_client.fragments, fragments)
        received = count_matching_fragments(hls_client.fragments[removed:], fragments)
        # The new first fragment loses its discontinuity too, since a playlist never
        # starts with one
        hls_client.discontinuity_sequence += count_discontinuities(
            hls_client.fragments[:removed] + fragments[:1]
        )
        hls_client.fragments = fragments
        hls_client.media_sequence += removed
        return hls_client, received

    hls_client = HlsClient(
        client_id=hls_client_id,
        fragments=fragments,
        media_sequence=0,
        discontinuity_sequence=0,
        target_duration=get_target_duration(fragments),
    )
    HlsAPIHandler.hls_client_ids[hls_client_id] = hls_client
    return hls_client, 0


def _resolve_file_key_path(
    get_session: Callable[[], Session],
    camera_identifier: str,
    file_key_int: int,
) -> str | None:
    """Resolve the lowest-tier existing disk path for a persisted file key."""
    if file_key_int < 0 or file_key_int > MAX_FILE_KEY:
        return None
    with get_session() as session:
        stmt = (
            select(Files.path)
            .where(Files.camera_identifier == camera_identifier)
            .where(Files.file_key == file_key_int)
            .order_by(Files.tier_id)
        )
        paths = session.execute(stmt).scalars().all()
    for path in paths:
        if os.path.exists(path):
            return path
    return None


def _load_compact_init(
    get_session: Callable[[], Session],
    camera_identifier: str,
    encoded_file_key: str,
) -> bytes | None:
    """Resolve a compacted hourly MP4 and return its synthesized fMP4 init segment."""
    try:
        file_key_int = int(encoded_file_key, 16)
    except ValueError:
        return None
    path = _resolve_file_key_path(get_session, camera_identifier, file_key_int)
    if path is None:
        return None
    index = get_hourly_fmp4_index(path)
    return index.init_segment if index is not None else None


def _load_compact_segment(
    get_session: Callable[[], Session],
    camera_identifier: str,
    encoded_file_key: str,
    segment_index: int,
) -> bytes | None:
    """Resolve compacted hourly MP4 and render virtual fMP4 segment."""
    try:
        file_key_int = int(encoded_file_key, 16)
    except ValueError:
        return None
    path = _resolve_file_key_path(get_session, camera_identifier, file_key_int)
    if path is None:
        return None
    index = get_hourly_fmp4_index(path)
    if index is None:
        return None
    return render_virtual_segment(index, segment_index)


def files_to_fragments(
    subpath: str,
    files: list,
    *,
    get_session: Callable[[], Session] | None = None,
    window_start: float | None = None,
    window_end: float | None = None,
) -> list[Fragment]:
    """Create fragments for HLS playback, virtualizing compacted hourly MP4s.

    Segment URIs must not change between updates of a playlist, and the file key
    stays the same when a segment moves to another tier. Compacted progressive
    hourly MP4s (``is_hourly_file``) are expanded into ~5-second virtual
    fMP4 segments backed by their own ``init.mp4`` endpoint so HLS.js can seek
    instantly without probing non-fragmented MP4 bytes as audio.
    """
    fragments: list[Fragment] = []
    pieces: list[tuple[Fragment, Files]] = []
    for file in files:
        if is_hourly_file(file.filename):
            resolved_path: str | None = (
                file.path
                if getattr(file, "path", None) and os.path.exists(file.path)
                else None
            )
            if resolved_path is None and get_session is not None:
                resolved_path = _resolve_file_key_path(
                    get_session, file.camera_identifier, file.file_key
                )
            index = get_hourly_fmp4_index(resolved_path) if resolved_path else None
            if index is not None:
                base_ctime = file.orig_ctime
                if base_ctime.tzinfo is None:
                    base_ctime = base_ctime.replace(tzinfo=datetime.timezone.utc)
                base_ts = base_ctime.timestamp()
                encoded_key = f"{file.file_key:x}"
                init_uri = (
                    f"{subpath}/api/v1/hls/{file.camera_identifier}"
                    f"/compact/{encoded_key}/init.mp4"
                )
                for seg in index.segments:
                    seg_start_ts = base_ts + seg.start_offset_seconds
                    seg_end_ts = seg_start_ts + seg.duration_seconds
                    if window_start is not None and seg_end_ts < window_start - 5.0:
                        continue
                    if window_end is not None and seg_start_ts > window_end + 5.0:
                        continue
                    fragments.append(
                        Fragment(
                            filename=f"{file.filename}#seg{seg.seq:04d}",
                            path=(
                                f"{subpath}/api/v1/hls/{file.camera_identifier}"
                                f"/compact/{encoded_key}/{seg.seq}.m4s"
                            ),
                            duration=seg.duration_seconds,
                            creation_time=base_ctime
                            + datetime.timedelta(seconds=seg.start_offset_seconds),
                            init_uri=init_uri,
                        )
                    )
                continue

        fragment = Fragment(
            file.filename,
            # file_key is converted to a hexadecimal string in the URL
            f"{subpath}/file/{file.camera_identifier}/{file.file_key:x}",
            file.duration,
            file.orig_ctime,
        )
        fragments.append(fragment)
        if not is_hourly_file(file.filename):
            pieces.append((fragment, file))

    kept = {id(fragment) for fragment in use_own_headers(subpath, pieces)}
    left_out = {id(fragment) for fragment, _file in pieces} - kept
    return [fragment for fragment in fragments if id(fragment) not in left_out]


def _render_client_playlist(
    fragments: list[Fragment],
    init_file: str,
    hls_client_id: str | None,
    *,
    skip_requested: bool,
    end: bool,
) -> str:
    """Render the playlist with the sequence numbers and delta updates of a client."""
    if hls_client_id is None:
        return generate_playlist(fragments, init_file, end=end, file_directive=False)

    hls_client, received = update_hls_client(hls_client_id, fragments)
    return generate_playlist(
        fragments,
        init_file,
        media_sequence=hls_client.media_sequence,
        target_duration=hls_client.target_duration,
        discontinuity_sequence=hls_client.discontinuity_sequence,
        end=end,
        file_directive=False,
        can_skip_until=hls_client.target_duration * HLS_SKIP_BOUNDARY_TARGET_DURATIONS,
        # The client restores skipped segments from its previous playlist, which
        # new or evicted clients lack and stale clients only partially have
        max_skipped_segments=received if skip_requested else 0,
    )


def _generate_playlist(
    get_session: Callable[[], Session],
    hls_client_id: str | None,
    camera: AbstractCamera | FailedCamera,
    recording_id: int,
    subpath: str,
    skip_requested: bool = False,
) -> str | None:
    """Generate the HLS playlist for a recording."""
    now = utcnow()

    with get_session() as session:
        stmt = (
            select(Recordings)
            .where(Recordings.id == recording_id)
            .where(Recordings.camera_identifier == camera.identifier)
        )
        recording = session.execute(stmt).scalar()
        if recording is None:
            return None

    files = recording.get_fragments(
        camera.recorder.lookback,
        get_session,
        now=now,
    )
    clip_start = (
        recording.start_time - datetime.timedelta(seconds=camera.recorder.lookback)
    ).timestamp()
    clip_end = recording.end_time.timestamp() if recording.end_time else None
    fragments = files_to_fragments(
        subpath,
        files,
        get_session=get_session,
        window_start=clip_start,
        window_end=clip_end,
    )

    end: bool = True
    # Recording has not ended yet
    if recording.end_time is None:
        LOGGER.debug("Recording has not ended yet")
        end = False
    # End the playlist if the recording ended more than a minute ago
    # Prevents infinitely waiting for the last file to finish if it is missing
    # for some reason
    elif recording.end_time < now - datetime.timedelta(minutes=1):
        LOGGER.debug("Recording ended more than a minute ago")
        end = True
    # Recording has ended but the last file is not finished yet
    elif len(files) > 0 and recording.end_time.timestamp() > files[
        -1
    ].orig_ctime.timestamp() + float(files[-1].duration or 0):
        LOGGER.debug("Recording has ended but the last file is not finished yet")
        end = False

    default_init_uri = _resolve_init_uris(get_session, camera, subpath, fragments)
    if not default_init_uri or not fragments:
        return None

    return _render_client_playlist(
        fragments,
        default_init_uri,
        hls_client_id,
        skip_requested=skip_requested,
        end=end,
    )


def _generate_playlist_time_period(
    get_session: Callable[[], Session],
    camera: AbstractCamera | FailedCamera,
    hls_client_id: str | None,
    utc_offset: datetime.timedelta,
    start_timestamp: int,
    end_timestamp: int | None = None,
    date: str | None = None,
    subpath: str = "",
    skip_requested: bool = False,
) -> str | None:
    """Generate the HLS playlist for a time period."""
    end_playlist = False
    if date and end_timestamp is None:
        # If a date is provided, convert to timestamp range
        _, time_to = daterange_to_utc(date, utc_offset)
        end_timestamp = int(time_to.timestamp())
        # If the date is not today, playlist should end
        if date != client_current_datetime(utc_offset).date().isoformat():
            end_playlist = True
    elif end_timestamp is not None:
        end_playlist = True

    files = get_time_period_fragments(
        [camera.identifier], start_timestamp, end_timestamp, get_session
    )
    fragments = files_to_fragments(
        subpath,
        files,
        get_session=get_session,
        window_start=float(start_timestamp),
        window_end=float(end_timestamp) if end_timestamp is not None else None,
    )

    default_init_uri = _resolve_init_uris(get_session, camera, subpath, fragments)
    if not default_init_uri:
        return None

    return _render_client_playlist(
        fragments,
        default_init_uri,
        hls_client_id,
        skip_requested=skip_requested,
        end=end_playlist,
    )
