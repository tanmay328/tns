"""FFmpeg camera."""

from __future__ import annotations

import logging
import math
import os
import queue
import threading
import time
from queue import Empty
from typing import TYPE_CHECKING, Any

import cv2
import voluptuous as vol

from tns.components.storage.const import COMPONENT as STORAGE_COMPONENT
from tns.const import ENV_CUDA_SUPPORTED, ENV_VAAPI_SUPPORTED
from tns.domain_registry import DomainEntry, DomainRegistry
from tns.domains.camera import AbstractCamera, EventFrameBytesData
from tns.domains.camera.config import (
    BASE_CONFIG_SCHEMA as BASE_CAMERA_CONFIG_SCHEMA,
    DEFAULT_RECORDER,
    RECORDER_SCHEMA as BASE_RECORDER_SCHEMA,
)
from tns.domains.camera.const import (
    CONFIG_CONTINUOUS_RECORDING,
    CONFIG_SCHEDULE,
    CONFIG_SCHEDULE_CONTINUOUS,
    CONFIG_SCHEDULE_EVENTS,
    CONFIG_STORAGE,
    DOMAIN as CAMERA_DOMAIN,
)
from tns.domains.camera.shared_frames import SharedFrame
from tns.domains.object_detector.const import DEFAULT_SCAN_ON_MOTION_ONLY
from tns.exceptions import DomainNotReady, FFprobeError, FFprobeTimeout
from tns.domains.camera.stream_health import get_stream_health_monitor
from tns.helpers import escape_string, utcnow
from tns.helpers.logs import SensitiveInformationFilter
from tns.helpers.platform import is_windows
from tns.helpers.stream_health import SILENT_AFTER_SECONDS
from tns.helpers.validators import (
    UNDEFINED,
    CameraIdentifier,
    CoerceNoneToDict,
    Deprecated,
    Maybe,
)
from tns.watchdog.thread_watchdog import RestartableThread, ThreadWatchDog

from .const import (
    ANALYSIS_STREAMS,
    CONFIG_ANALYSIS_STREAM,
    DEFAULT_ANALYSIS_STREAM,
    DESC_ANALYSIS_STREAM,
    COMPONENT,
    CONFIG_AUDIO_CODEC,
    CONFIG_CODEC,
    CONFIG_FFMPEG_LOGLEVEL,
    CONFIG_FFMPEG_RECOVERABLE_ERRORS,
    CONFIG_FFPROBE_LOGLEVEL,
    CONFIG_FPS,
    CONFIG_FRAME_TIMEOUT,
    CONFIG_GLOBAL_ARGS,
    CONFIG_HEIGHT,
    CONFIG_HOST,
    CONFIG_HWACCEL_ARGS,
    CONFIG_INPUT_ARGS,
    CONFIG_PASSWORD,
    CONFIG_PATH,
    CONFIG_PIX_FMT,
    CONFIG_PORT,
    CONFIG_PROTOCOL,
    CONFIG_RAW_COMMAND,
    CONFIG_RECORD_ONLY,
    CONFIG_RECORDER,
    CONFIG_RECORDER_AUDIO_CODEC,
    CONFIG_RECORDER_AUDIO_FILTERS,
    CONFIG_RECORDER_CODEC,
    CONFIG_RECORDER_HWACCEL_ARGS,
    CONFIG_RECORDER_OUPTUT_ARGS,
    CONFIG_RECORDER_TIMESTAMPS,
    CONFIG_RECORDER_VIDEO_FILTERS,
    CONFIG_RTSP_TRANSPORT,
    CONFIG_SEGMENTS_FOLDER,
    CONFIG_SKIP_NON_KEYFRAMES,
    CONFIG_STREAM_FORMAT,
    CONFIG_SUBSTREAM,
    CONFIG_USERNAME,
    CONFIG_VIDEO_FILTERS,
    CONFIG_WIDTH,
    DEFAULT_AUDIO_CODEC,
    DEFAULT_CODEC,
    DEFAULT_FFMPEG_LOGLEVEL,
    DEFAULT_FFMPEG_RECOVERABLE_ERRORS,
    DEFAULT_FFPROBE_LOGLEVEL,
    DEFAULT_FPS,
    DEFAULT_FRAME_TIMEOUT,
    DEFAULT_GLOBAL_ARGS,
    DEFAULT_HEIGHT,
    DEFAULT_HWACCEL_ARGS,
    DEFAULT_INPUT_ARGS,
    DEFAULT_PASSWORD,
    DEFAULT_PIX_FMT,
    DEFAULT_PROTOCOL,
    DEFAULT_RAW_COMMAND,
    DEFAULT_RECORD_ONLY,
    DEFAULT_RECORDER_AUDIO_CODEC,
    DEFAULT_RECORDER_TIMESTAMPS,
    DESC_RECORDER_TIMESTAMPS,
    RECORDER_TIMESTAMPS,
    RECORDER_TIMESTAMPS_CAMERA,
    DEFAULT_RECORDER_AUDIO_FILTERS,
    DEFAULT_RECORDER_HWACCEL_ARGS,
    DEFAULT_RECORDER_OUTPUT_ARGS,
    DEFAULT_RECORDER_VIDEO_FILTERS,
    DEFAULT_RTSP_TRANSPORT,
    DEFAULT_SKIP_NON_KEYFRAMES,
    DEFAULT_STREAM_FORMAT,
    DEFAULT_SUBSTREAM,
    DEFAULT_USERNAME,
    DEFAULT_VIDEO_FILTERS,
    DEFAULT_WIDTH,
    DESC_AUDIO_CODEC,
    DESC_CODEC,
    DESC_FFMPEG_LOGLEVEL,
    DESC_FFMPEG_RECOVERABLE_ERRORS,
    DESC_FFPROBE_LOGLEVEL,
    DESC_FPS,
    DESC_FRAME_TIMEOUT,
    DESC_GLOBAL_ARGS,
    DESC_HEIGHT,
    DESC_HOST,
    DESC_HWACCEL_ARGS,
    DESC_INPUT_ARGS,
    DESC_PASSWORD,
    DESC_PATH,
    DESC_PIX_FMT,
    DESC_PORT,
    DESC_PROTOCOL,
    DESC_RAW_COMMAND,
    DESC_RECORD_ONLY,
    DESC_RECORDER,
    DESC_RECORDER_AUDIO_CODEC,
    DESC_RECORDER_AUDIO_FILTERS,
    DESC_RECORDER_CODEC,
    DESC_RECORDER_FFMPEG_LOGLEVEL,
    DESC_RECORDER_HWACCEL_ARGS,
    DESC_RECORDER_OUTPUT_ARGS,
    DESC_RECORDER_VIDEO_FILTERS,
    DESC_RTSP_TRANSPORT,
    DESC_SEGMENTS_FOLDER,
    DESC_SKIP_NON_KEYFRAMES,
    DESC_STREAM_FORMAT,
    DESC_SUBSTREAM,
    DESC_USERNAME,
    DESC_VIDEO_FILTERS,
    DESC_WIDTH,
    ENV_HWACCEL_BACKEND,
    FFMPEG_LOGLEVELS,
    HWACCEL_PROFILES,
    HWACCEL_VAAPI,
    STREAM_FORMAT_MAP,
    MAX_RESTART_DELAY,
)
from .frame_reader import (
    FrameReaderConfig,
    run_frame_reader_thread,
)
from .hwaccel_probe import forget_hwaccel_failure, hwaccel_failure
from .recorder import Recorder
from .stream import Stream

if TYPE_CHECKING:
    from tns import TNS
    from tns.components.ffmpeg.pipe import FFmpegPipe
    from tns.components.nvr.nvr import FrameIntervalCalculator
    from tns.components.storage.models import TriggerTypes
    from tns.domains.object_detector.detected_object import DetectedObject


LOGGER = logging.getLogger(__name__)

# Longer than the decoder waits before it tries again
_DECODER_RETRIES_SECONDS = MAX_RESTART_DELAY + 30
# A camera that comes back needs a moment before it tells its format
RECHECK_DELAY_SECONDS = 5

_EXTERNAL_MOTION_COMPONENTS: tuple[str, ...] = ("onvif", "mqtt")

_FFMPEG_PIPELINE_DOMAINS: tuple[str, ...] = (
    "motion_detector",
    "object_detector",
    "face_recognition",
    "license_plate_recognition",
    "image_classification",
)

_CONTINUOUS_POST_PROCESSOR_DOMAINS: tuple[str, ...] = (
    "face_recognition",
    "license_plate_recognition",
    "image_classification",
)

_AI_DOMAINS = (
    "object_detector",
    "face_recognition",
    "license_plate_recognition",
    "image_classification",
)
_HIGH_RES_POST_PROCESSOR_DOMAINS: tuple[str, ...] = (
    "face_recognition",
    "license_plate_recognition",
)


def _get_domain_entry(
    vis: TNS | None, domain_name: str, identifier: str
) -> DomainEntry | None:
    """Look up a registered DomainEntry if DomainRegistry supports .get()."""
    if vis is None:
        return None
    registry = getattr(vis, "domain_registry", None)
    if isinstance(registry, DomainRegistry):
        return registry.get(domain_name, identifier)
    getter = getattr(registry, "get", None)
    if callable(getter):
        entry = getter(domain_name, identifier)
        if isinstance(entry, DomainEntry):
            return entry
    return None


def _find_config_domain_entries(
    vis: TNS | None, domain_name: str, identifier: str
) -> list[tuple[str, dict[str, Any]]]:
    """Return (component_name, camera_domain_cfg) entries from vis.config."""
    if vis is None:
        return []
    vis_config = getattr(vis, "config", None)
    if not isinstance(vis_config, dict):
        return []
    matches: list[tuple[str, dict[str, Any]]] = []
    for comp_name, component_cfg in vis_config.items():
        if not isinstance(component_cfg, dict):
            continue
        domain_cfg = component_cfg.get(domain_name)
        if not isinstance(domain_cfg, dict):
            continue
        cameras_cfg = domain_cfg.get("cameras")
        if isinstance(cameras_cfg, dict) and identifier in cameras_cfg:
            cam_cfg = cameras_cfg[identifier]
            matches.append(
                (str(comp_name), cam_cfg if isinstance(cam_cfg, dict) else {})
            )
    return matches


def _camera_has_any_domain(
    vis: TNS | None, identifier: str, domains: tuple[str, ...]
) -> bool:
    """Return True if any listed domain is configured for camera identifier."""
    if vis is None:
        return False
    registry = getattr(vis, "domain_registry", None)
    for domain_name in domains:
        if isinstance(registry, DomainRegistry):
            if registry.is_configured(domain_name, identifier):
                return True
        elif registry is not None:
            is_configured = getattr(registry, "is_configured", None)
            if (
                callable(is_configured)
                and is_configured(domain_name, identifier) is True
            ):
                return True

    for domain_name in domains:
        if _find_config_domain_entries(vis, domain_name, identifier):
            return True
    return False


def _camera_has_motion_detector_domain(vis: TNS | None, identifier: str) -> bool:
    """Return True if any motion_detector (internal or external) is configured."""
    return _camera_has_any_domain(vis, identifier, ("motion_detector",))


def _camera_has_active_frame_reader_lease(vis: TNS | None, identifier: str) -> bool:
    """Return True if a loaded Camera instance holds an active frame_reader lease."""
    entry = _get_domain_entry(vis, CAMERA_DOMAIN, identifier)
    if entry is None or entry.instance is None:
        return False
    leases = getattr(entry.instance, "_frame_reader_leases", None)
    return isinstance(leases, set) and len(leases) > 0


def _camera_has_frame_scanner_domain(vis: TNS | None, identifier: str) -> bool:
    """Return True if a camera needs continuous raw decoded frames at boot."""
    if _camera_has_any_domain(vis, identifier, _CONTINUOUS_POST_PROCESSOR_DOMAINS):
        return True

    # 1. Motion detector: external (onvif/mqtt) needs no continuous reader unless in
    # local mog2 fallback; mog2/background_subtractor always require frame_reader.
    md_entry = _get_domain_entry(vis, "motion_detector", identifier)
    if md_entry is not None:
        if md_entry.component_name not in _EXTERNAL_MOTION_COMPONENTS:
            return True
        if (
            md_entry.instance is not None
            and getattr(md_entry.instance, "active_motion_backend", None)
            == "mog2_fallback"
        ):
            return True
    else:
        md_cfg_entries = _find_config_domain_entries(vis, "motion_detector", identifier)
        if md_cfg_entries:
            if any(
                comp_name not in _EXTERNAL_MOTION_COMPONENTS
                for comp_name, _ in md_cfg_entries
            ):
                return True
        elif _camera_has_motion_detector_domain(vis, identifier):
            # Mocked registry without entry/config metadata: treat as local scanner.
            return True

    # 2. Object detector: requires continuous reader if scan_on_motion_only is False
    # or when no motion detector exists to wake it.
    if _camera_has_any_domain(vis, identifier, ("object_detector",)):
        if not _camera_has_motion_detector_domain(vis, identifier):
            return True
        od_entry = _get_domain_entry(vis, "object_detector", identifier)
        if od_entry is not None:
            inst = od_entry.instance
            if inst is not None and isinstance(
                getattr(inst, "scan_on_motion_only", None), bool
            ):
                if not inst.scan_on_motion_only:
                    return True
            else:
                entry_cfg = od_entry.config if isinstance(od_entry.config, dict) else {}
                cam_od_cfg = (
                    entry_cfg.get("object_detector", {})
                    .get("cameras", {})
                    .get(identifier, {})
                )
                if (
                    isinstance(cam_od_cfg, dict)
                    and cam_od_cfg.get(
                        "scan_on_motion_only", DEFAULT_SCAN_ON_MOTION_ONLY
                    )
                    is False
                ):
                    return True
        else:
            for _, cam_od_cfg in _find_config_domain_entries(
                vis, "object_detector", identifier
            ):
                if (
                    cam_od_cfg.get("scan_on_motion_only", DEFAULT_SCAN_ON_MOTION_ONLY)
                    is False
                ):
                    return True

    return False


def _camera_has_high_res_post_processor(vis: TNS | None, identifier: str) -> bool:
    """Return True if face or license plate recognition is configured."""
    return _camera_has_any_domain(vis, identifier, _HIGH_RES_POST_PROCESSOR_DOMAINS)


def camera_uses_ai(vis: TNS | None, identifier: str) -> bool:
    """Return True if something looks for objects, and not only for motion."""
    return _camera_has_any_domain(vis, identifier, _AI_DOMAINS)


def camera_requires_frame_reader(
    vis: TNS, identifier: str, config: dict[str, Any]
) -> bool:
    """Return True if the camera needs raw decoded frames from FFmpeg."""
    if config.get(CONFIG_RECORD_ONLY):
        return False
    if _camera_has_active_frame_reader_lease(vis, identifier):
        return True
    return _camera_has_frame_scanner_domain(vis, identifier)


def camera_requires_ffmpeg_pipeline(
    vis: TNS, identifier: str, config: dict[str, Any]
) -> bool:
    """Return True if a camera requires an active FFmpeg/fragmenter pipeline."""
    if _camera_has_active_frame_reader_lease(vis, identifier):
        return True
    recorder = config.get(CONFIG_RECORDER)
    if isinstance(recorder, dict):
        if recorder.get(CONFIG_CONTINUOUS_RECORDING):
            return True
        timelapse = recorder.get("timelapse")
        if timelapse and timelapse is not UNDEFINED:
            return True
        schedule = recorder.get(CONFIG_SCHEDULE)
        if isinstance(schedule, dict):
            for sched_key in (CONFIG_SCHEDULE_EVENTS, CONFIG_SCHEDULE_CONTINUOUS):
                entries = schedule.get(sched_key)
                if (
                    entries
                    and entries is not UNDEFINED
                    and isinstance(entries, (list, tuple))
                    and len(entries) > 0
                ):
                    return True

    if config.get(CONFIG_RECORD_ONLY):
        return True

    cam_storage = config.get(CONFIG_STORAGE)
    if isinstance(cam_storage, dict):
        cam_timelapse = cam_storage.get("timelapse")
        if cam_timelapse and cam_timelapse is not UNDEFINED:
            return True

    vis_data = getattr(vis, "data", None)
    storage = vis_data.get(STORAGE_COMPONENT) if isinstance(vis_data, dict) else None
    timelapse_tiers = getattr(storage, "_timelapse_tiers", None)
    if isinstance(timelapse_tiers, (list, tuple)) and len(timelapse_tiers) > 0:
        return True

    if _camera_has_frame_scanner_domain(vis, identifier):
        return True

    vis_config = getattr(vis, "config", None)
    if isinstance(vis_config, dict):
        storage_cfg = vis_config.get(STORAGE_COMPONENT)
        if isinstance(storage_cfg, dict):
            storage_timelapse = storage_cfg.get("timelapse")
            if storage_timelapse and storage_timelapse is not UNDEFINED:
                return True

    return False


def get_default_hwaccel_args() -> list[str]:
    """Return hardware acceleration args for FFmpeg."""
    backend = os.getenv(ENV_HWACCEL_BACKEND, "").strip().lower()
    if backend in ("cpu", "none"):
        return DEFAULT_HWACCEL_ARGS
    if backend == "vaapi":
        if is_windows() or not os.path.exists("/dev/dri/renderD128"):
            LOGGER.warning(
                "VA-API hardware acceleration requested via %s, but "
                "/dev/dri/renderD128 is unavailable on this host; falling back to CPU",
                ENV_HWACCEL_BACKEND,
            )
            return DEFAULT_HWACCEL_ARGS
        return HWACCEL_VAAPI
    if backend in HWACCEL_PROFILES:
        return HWACCEL_PROFILES[backend]
    if backend:
        LOGGER.warning(
            "Unknown %s=%r; falling back to CPU decoding",
            ENV_HWACCEL_BACKEND,
            backend,
        )
        return DEFAULT_HWACCEL_ARGS

    # CUDA decoding uses -c:v *_cuvid in Stream.get_decoder_codec().
    if os.getenv(ENV_CUDA_SUPPORTED) == "true":
        return DEFAULT_HWACCEL_ARGS

    if (
        not is_windows()
        and os.getenv(ENV_VAAPI_SUPPORTED) == "true"
        and os.path.exists("/dev/dri/renderD128")
    ):
        return HWACCEL_VAAPI

    return DEFAULT_HWACCEL_ARGS


STREAM_SCEHMA_DICT = {
    vol.Required(CONFIG_PATH, description=DESC_PATH): vol.All(str, vol.Length(min=1)),
    vol.Required(CONFIG_PORT, description=DESC_PORT): vol.All(int, vol.Range(min=1)),
    vol.Optional(
        CONFIG_STREAM_FORMAT,
        default=DEFAULT_STREAM_FORMAT,
        description=DESC_STREAM_FORMAT,
    ): vol.In(STREAM_FORMAT_MAP.keys()),
    vol.Optional(
        CONFIG_PROTOCOL, default=DEFAULT_PROTOCOL, description=DESC_PROTOCOL
    ): Maybe(vol.Any("rtsp", "rtsps", "rtmp", "http", "https")),
    vol.Optional(CONFIG_WIDTH, default=DEFAULT_WIDTH, description=DESC_WIDTH): Maybe(
        int
    ),
    vol.Optional(CONFIG_HEIGHT, default=DEFAULT_HEIGHT, description=DESC_HEIGHT): Maybe(
        int
    ),
    vol.Optional(CONFIG_FPS, default=DEFAULT_FPS, description=DESC_FPS): Maybe(
        vol.All(int, vol.Range(min=1))
    ),
    vol.Optional(
        CONFIG_INPUT_ARGS, default=DEFAULT_INPUT_ARGS, description=DESC_INPUT_ARGS
    ): Maybe(list),
    vol.Optional(
        CONFIG_HWACCEL_ARGS,
        default=DEFAULT_HWACCEL_ARGS,
        description=DESC_HWACCEL_ARGS,
    ): Maybe(list),
    vol.Optional(
        CONFIG_SKIP_NON_KEYFRAMES,
        default=DEFAULT_SKIP_NON_KEYFRAMES,
        description=DESC_SKIP_NON_KEYFRAMES,
    ): vol.Any("auto", bool),
    vol.Optional(CONFIG_CODEC, default=DEFAULT_CODEC, description=DESC_CODEC): str,
    vol.Optional(
        CONFIG_AUDIO_CODEC, default=DEFAULT_AUDIO_CODEC, description=DESC_AUDIO_CODEC
    ): Maybe(str),
    vol.Optional(
        CONFIG_RTSP_TRANSPORT,
        default=DEFAULT_RTSP_TRANSPORT,
        description=DESC_RTSP_TRANSPORT,
    ): vol.Any("tcp", "udp", "udp_multicast", "http"),
    vol.Optional(
        CONFIG_VIDEO_FILTERS,
        default=DEFAULT_VIDEO_FILTERS,
        description=DESC_VIDEO_FILTERS,
    ): list,
    vol.Optional(
        CONFIG_PIX_FMT, default=DEFAULT_PIX_FMT, description=DESC_PIX_FMT
    ): vol.Any("nv12", "yuv420p"),
    vol.Optional(
        CONFIG_FRAME_TIMEOUT,
        default=DEFAULT_FRAME_TIMEOUT,
        description=DESC_FRAME_TIMEOUT,
    ): vol.All(int, vol.Range(1, 60)),
    vol.Optional(
        CONFIG_RAW_COMMAND,
        default=DEFAULT_RAW_COMMAND,
        description=DESC_RAW_COMMAND,
    ): Maybe(str),
}

FFMPEG_LOGLEVEL_SCEHMA = vol.Schema(vol.In(FFMPEG_LOGLEVELS.keys()))

RECORDER_SCHEMA = BASE_RECORDER_SCHEMA.extend(
    {
        vol.Optional(
            CONFIG_RECORDER_HWACCEL_ARGS,
            default=DEFAULT_RECORDER_HWACCEL_ARGS,
            description=DESC_RECORDER_HWACCEL_ARGS,
        ): [str],
        vol.Optional(
            CONFIG_RECORDER_CODEC,
            default=UNDEFINED,
            description=DESC_RECORDER_CODEC,
        ): Maybe(str),
        vol.Optional(
            CONFIG_RECORDER_AUDIO_CODEC,
            default=DEFAULT_RECORDER_AUDIO_CODEC,
            description=DESC_RECORDER_AUDIO_CODEC,
        ): Maybe(str),
        vol.Optional(
            CONFIG_RECORDER_VIDEO_FILTERS,
            default=DEFAULT_RECORDER_VIDEO_FILTERS,
            description=DESC_RECORDER_VIDEO_FILTERS,
        ): [str],
        vol.Optional(
            CONFIG_RECORDER_AUDIO_FILTERS,
            default=DEFAULT_RECORDER_AUDIO_FILTERS,
            description=DESC_RECORDER_AUDIO_FILTERS,
        ): [str],
        vol.Optional(
            CONFIG_RECORDER_OUPTUT_ARGS,
            default=DEFAULT_RECORDER_OUTPUT_ARGS,
            description=DESC_RECORDER_OUTPUT_ARGS,
        ): [str],
        vol.Optional(
            CONFIG_RECORDER_TIMESTAMPS,
            default=DEFAULT_RECORDER_TIMESTAMPS,
            description=DESC_RECORDER_TIMESTAMPS,
        ): vol.In(RECORDER_TIMESTAMPS),
        Deprecated(
            CONFIG_SEGMENTS_FOLDER,
            description=DESC_SEGMENTS_FOLDER,
        ): str,
        vol.Optional(
            CONFIG_FFMPEG_LOGLEVEL,
            default=DEFAULT_FFMPEG_LOGLEVEL,
            description=DESC_RECORDER_FFMPEG_LOGLEVEL,
        ): FFMPEG_LOGLEVEL_SCEHMA,
    }
)

_camera_schema_with_stream = BASE_CAMERA_CONFIG_SCHEMA.extend(STREAM_SCEHMA_DICT)

CAMERA_SCHEMA = _camera_schema_with_stream.extend(
    {
        vol.Required(CONFIG_HOST, description=DESC_HOST): str,
        vol.Optional(
            CONFIG_USERNAME, default=DEFAULT_USERNAME, description=DESC_USERNAME
        ): Maybe(str),
        vol.Optional(
            CONFIG_PASSWORD, default=DEFAULT_PASSWORD, description=DESC_PASSWORD
        ): Maybe(str),
        vol.Optional(
            CONFIG_GLOBAL_ARGS,
            default=DEFAULT_GLOBAL_ARGS,
            description=DESC_GLOBAL_ARGS,
        ): list,
        vol.Optional(
            CONFIG_SUBSTREAM, default=DEFAULT_SUBSTREAM, description=DESC_SUBSTREAM
        ): Maybe(vol.Schema(STREAM_SCEHMA_DICT)),
        vol.Optional(
            CONFIG_ANALYSIS_STREAM,
            default=DEFAULT_ANALYSIS_STREAM,
            description=DESC_ANALYSIS_STREAM,
        ): vol.In(ANALYSIS_STREAMS),
        vol.Optional(
            CONFIG_FFMPEG_LOGLEVEL,
            default=DEFAULT_FFMPEG_LOGLEVEL,
            description=DESC_FFMPEG_LOGLEVEL,
        ): FFMPEG_LOGLEVEL_SCEHMA,
        vol.Optional(
            CONFIG_FFMPEG_RECOVERABLE_ERRORS,
            default=DEFAULT_FFMPEG_RECOVERABLE_ERRORS,
            description=DESC_FFMPEG_RECOVERABLE_ERRORS,
        ): [str],
        vol.Optional(
            CONFIG_FFPROBE_LOGLEVEL,
            default=DEFAULT_FFPROBE_LOGLEVEL,
            description=DESC_FFPROBE_LOGLEVEL,
        ): FFMPEG_LOGLEVEL_SCEHMA,
        vol.Optional(
            CONFIG_RECORDER, default=DEFAULT_RECORDER, description=DESC_RECORDER
        ): vol.All(CoerceNoneToDict(), RECORDER_SCHEMA),
        vol.Optional(
            CONFIG_RECORD_ONLY,
            default=DEFAULT_RECORD_ONLY,
            description=DESC_RECORD_ONLY,
        ): bool,
    }
)

CONFIG_SCHEMA = vol.Schema(
    {
        CameraIdentifier(): CAMERA_SCHEMA,
    }
)


def setup(vis: TNS, config: dict[str, Any], identifier: str, attempt: int) -> bool:
    """Set up the ffmpeg camera domain."""
    try:
        Camera(vis, config[identifier], identifier, attempt)
    except (FFprobeError, FFprobeTimeout) as error:
        raise DomainNotReady from error
    return True


class Camera(AbstractCamera):
    """Represents a camera which is consumed via FFmpeg."""

    def __init__(
        self, vis: TNS, config: dict[str, Any], identifier: str, attempt: int
    ) -> None:
        # Add password to SensitiveInformationFilter.
        # It is done in AbstractCamera but since we are calling Stream before
        # super().__init__ we need to do it here as well.
        # For this reason we dont have to clear the SensitiveInformationFilter
        # on unload since AbstractCamera will do it in its unload method
        if config[CONFIG_PASSWORD]:
            SensitiveInformationFilter.add_sensitive_string(config[CONFIG_PASSWORD])
            SensitiveInformationFilter.add_sensitive_string(
                escape_string(config[CONFIG_PASSWORD])
            )

        self._poll_timer = utcnow().timestamp()
        self._frame_reader: RestartableThread | None = None
        self._frame_relay: RestartableThread | None = None
        requires_pipeline = camera_requires_ffmpeg_pipeline(vis, identifier, config)
        # Stream must be initialized before super().__init__ is called as it raises
        # FFprobeError/FFprobeTimeout which is caught in setup() and re-raised as
        # DomainNotReady
        self.stream = Stream(
            config,
            self,
            identifier,
            attempt,
            lazy_probe=not requires_pipeline,
            vis=vis,
        )

        self._format_check = threading.Lock()
        # The decoder has to record in another way, if there is no sub stream
        self._recorder_changed = threading.Event()

        super().__init__(vis, COMPONENT, config, identifier)
        self._view_first_idle = not requires_pipeline
        self._woke_from_idle = False
        self._woke_for_event_recording = False
        self._frame_reader_lock = threading.RLock()
        self._frame_reader_leases: set[str] = set()
        self._frame_reader_cooldown_timer: threading.Timer | None = None
        self._decode_mode_lock = threading.Lock()
        self._decode_mode: str = "idle"
        self._frame_queue: queue.Queue[bytes] = queue.Queue(maxsize=2)
        self._capture_frames = threading.Event()
        self._frame_reader_stop_event = threading.Event()
        self.resolution = self.stream.width, self.stream.height
        self.decode_error = threading.Event()
        self._pictures_arrive = False
        self._decoder_failed_at = -math.inf

        if cv2.ocl.haveOpenCL():
            cv2.ocl.setUseOpenCL(True)
        self._recorder = Recorder(vis, config, self)

        self._check_segment_process_thread: RestartableThread | None = None
        self._active_frame_pipe: FFmpegPipe | None = None
        self._recording_writers_paused = False
        self._purge_resume_recording_only = False
        self._purge_resume_frame_reader = False

        self._logger.debug(
            f"Resolution: {self.resolution[0]}x{self.resolution[1]} "
            f"@ {self.stream.fps} FPS"
        )
        self._logger.debug(f"Camera {self.name} initialized")

    @property
    def _frame_reader_name(self) -> str:
        """Return the name of the frame reader thread."""
        return "tns.camera." + self.identifier

    def _stop_frame_reader(self) -> bool:
        """Signal the frame reader thread to stop and unblock any pipe read."""
        self._capture_frames.clear()
        self._frame_reader_stop_event.set()
        active_pipe = getattr(self, "_active_frame_pipe", None)
        if active_pipe is not None:
            active_pipe.close()
        return True

    def _create_frame_reader(self) -> tuple[RestartableThread, RestartableThread]:
        """Return an in-process frame reader thread and its relay thread."""
        self._frame_queue = queue.Queue(maxsize=2)
        self._frame_reader_stop_event.clear()

        if isinstance(self.stream, Stream):
            self.stream._update_stream_geometry()
            if isinstance(self.stream.width, int) and isinstance(
                self.stream.height, int
            ):
                self.resolution = self.stream.width, self.stream.height

        self._recorder_changed = threading.Event()
        return RestartableThread(
            name=self._frame_reader_name,
            args=(
                self._make_frame_reader_config(),
                self._frame_queue,
                self._capture_frames,
                self.decode_error,
                self._frame_reader_stop_event,
            ),
            target=run_frame_reader_thread,
            daemon=True,
            register=True,
            stop_target=self._stop_frame_reader,
        ), RestartableThread(
            name=self._frame_reader_name + ".relay_frame",
            target=self.relay_frame,
            poll_method=self.poll_method,
            poll_target=self.poll_target,
            daemon=True,
            register=True,
            restart_method=self.start_camera,
        )

    def _renewed_frame_reader_config(self) -> FrameReaderConfig | None:
        """Return new settings if the decoder has to record in another way, once."""
        if not self._recorder_changed.is_set():
            return None
        self._recorder_changed.clear()
        return self._make_frame_reader_config()

    def _make_frame_reader_config(self) -> FrameReaderConfig:
        """Return how frames are read, and recorded if there is no sub stream."""
        is_raw_command = bool(
            self._config.get(CONFIG_RAW_COMMAND)
            or (
                isinstance(self._config.get(CONFIG_SUBSTREAM), dict)
                and self._config[CONFIG_SUBSTREAM].get(CONFIG_RAW_COMMAND)
            )
        )
        raw_fps = getattr(self.stream, "output_fps", 1.0)
        target_fps = float(raw_fps) if isinstance(raw_fps, (int, float)) else 1.0
        # Low-fps analysis does not need d3d11va; leaving those GPU decoder
        # sessions free prevents Chrome Live MSE from freezing under 16-grid.
        prefer_software_analysis = (
            not is_raw_command
            and isinstance(self.stream, Stream)
            and target_fps <= 2.0
            and not self.stream.has_explicit_hwaccel()
        )

        decoder_command = self.stream.build_command(
            force_software=prefer_software_analysis
        )
        if is_raw_command or not isinstance(self.stream, Stream):
            fallback_decoder_command = None
            non_nokey_decoder_command = None
            software_non_nokey_decoder_command = None
            hwaccel_backend = "cpu"
            auto_hwaccel = False
            nokey_enabled = False
        elif prefer_software_analysis:
            hwaccel_backend = "cpu"
            auto_hwaccel = False
            nokey_enabled = self.stream.uses_skip_non_keyframes()
            fallback_decoder_command = decoder_command
            non_nokey_decoder_command = self.stream.build_command(
                force_software=True, allow_skip_keyframes=False
            )
            software_non_nokey_decoder_command = non_nokey_decoder_command
            self._logger.info(
                "Analysis decode for %s uses software (%.1f fps) so Live can "
                "keep GPU H.264 decoder sessions",
                self.identifier,
                target_fps,
            )
        else:
            hw_res = self.stream.resolve_analysis_hwaccel()
            hwaccel_backend = hw_res.backend
            auto_hwaccel = hw_res.auto_probed or (
                hwaccel_failure(self.identifier) is not None
                and not self.stream.has_explicit_hwaccel()
            )
            nokey_enabled = self.stream.uses_skip_non_keyframes()
            fallback_decoder_command = self.stream.build_command(force_software=True)
            non_nokey_decoder_command = self.stream.build_command(
                allow_skip_keyframes=False
            )
            software_non_nokey_decoder_command = self.stream.build_command(
                force_software=True, allow_skip_keyframes=False
            )

        return FrameReaderConfig(
            camera_identifier=self.identifier,
            decoder_command=decoder_command,
            dedicated_rawvideo_fd=self.stream.use_rawvideo_fd,
            segment_command=(
                self.stream.build_segment_command
                if self._config.get(CONFIG_SUBSTREAM, None)
                else None
            ),
            frame_bytes_size=self.stream.frame_bytes_size,
            ffmpeg_loglevel=self._config[CONFIG_FFMPEG_LOGLEVEL],
            recoverable_errors=list(
                set(self._config[CONFIG_FFMPEG_RECOVERABLE_ERRORS])
                | set(DEFAULT_FFMPEG_RECOVERABLE_ERRORS)
            ),
            sensitive_strings=tuple(SensitiveInformationFilter.sensitive_strings),
            log_level=logging.getLogger().level,
            fallback_decoder_command=fallback_decoder_command,
            non_nokey_decoder_command=non_nokey_decoder_command,
            software_non_nokey_decoder_command=software_non_nokey_decoder_command,
            hwaccel_backend=hwaccel_backend,
            auto_hwaccel=auto_hwaccel,
            nokey_enabled=nokey_enabled,
            target_fps=target_fps,
            on_decode_mode_change=self._set_decode_mode,
            on_pipe_change=self._set_active_frame_pipe,
            on_recorder_restart=self.recorder_was_restarted,
            renewed=self._renewed_frame_reader_config,
        )

    def _start_recording_only(self) -> None:
        """Record segments only.

        Used when output_frames is False which means we are only using the camera for
        storing recordings and not for image processing.
        """
        self._logger.debug("Starting recording only mode")
        self._set_decode_mode("recording_only")

        def check_segment_process() -> None:
            started_at = time.monotonic()
            health = get_stream_health_monitor(self._vis)
            while self._capture_frames.is_set():
                time.sleep(1)
                is_running = bool(
                    self.stream.segment_process
                    and self.stream.segment_process.subprocess
                    and self.stream.segment_process.subprocess.poll() is None
                )
                # FFmpeg also runs while it waits for a camera that is gone
                arrival = health.arrival(self.identifier)
                saved_at = max(arrival.saved_at or started_at, started_at)
                self.connected = (
                    is_running
                    and arrival.silent_since is None
                    and time.monotonic() - saved_at < SILENT_AFTER_SECONDS
                )
            self.connected = False

        self._check_segment_process_thread = RestartableThread(
            name="tns.camera." + self.identifier + ".segment_check",
            target=check_segment_process,
            daemon=True,
            register=True,
        )
        self._check_segment_process_thread.start()
        # There is one as soon as the first piece is saved, see cache_recorded_picture
        self.still_image_available = True
        self.stream.record_only()

    @property
    def is_recording_only(self) -> bool:
        """Return True when recording segments without raw frame decoding."""
        if self._config.get(CONFIG_RECORD_ONLY):
            return True
        if getattr(self, "_woke_from_idle", False):
            return False
        if getattr(self, "_frame_reader_leases", None):
            return False
        if getattr(self, "_woke_for_event_recording", False):
            return True
        vis = getattr(self, "_vis", None)
        if vis is None:
            return False
        return not camera_requires_frame_reader(vis, self._identifier, self._config)

    @property
    def saves_video_unchanged(self) -> bool:
        """Return if recordings hold exactly the frames the camera sends."""
        return self.stream.copies_video

    @property
    def records_camera_times(self) -> bool:
        """Return if the spacing of recorded frames comes from the camera."""
        return self.stream.records_camera_times

    @property
    def recording_epoch(self) -> int | None:
        """Return what the times inside recorded files count from, None if unknown."""
        return self.stream.recording_epoch

    def give_up_camera_times(self) -> None:
        """Record with arrival times, because those of the camera are useless."""
        if not self.stream.records_camera_times:
            return
        if self.stream.recorder_timestamps == RECORDER_TIMESTAMPS_CAMERA:
            self._logger.warning(
                "The clock of this camera runs at a wrong speed. Its recordings get "
                "the times when the pictures arrive if you set 'timestamps: auto'"
            )
            return
        self._logger.warning(
            "The clock of this camera runs at a wrong speed. Its recordings get the "
            "times when the pictures arrive from now on"
        )
        self.stream.gave_up_camera_times = True
        self.restart_recorder()

    @property
    def can_record_sub_stream(self) -> bool:
        """Return if the sub stream can be recorded in place of the main stream."""
        return self.stream.can_record_sub_stream

    @property
    def records_sub_stream(self) -> bool:
        """Return if the sub stream is recorded in place of the main stream."""
        return self.stream.records_sub_stream

    def record_sub_stream(self, enabled: bool) -> None:
        """Record the sub stream in place of the main stream, or the main one again.

        Only the recorder is started again, so object detection notices nothing.
        """
        if enabled == self.stream.records_sub_stream:
            return
        self.stream.records_sub_stream = enabled
        self.restart_recorder()

    def recorder_was_restarted(self, ran_for: float) -> None:
        """Look soon if the camera sends another format than before.

        ``ran_for`` is how many seconds the last recorder worked. The caller may look
        after all cameras, and asking a camera can take a while.
        """
        if self._config[CONFIG_RAW_COMMAND] or not self._format_check.acquire(
            blocking=False
        ):
            return
        threading.Thread(
            target=self._check_format,
            args=(ran_for,),
            name=f"tns.camera.{self.identifier}.format_check",
            daemon=True,
        ).start()

    def _check_format(self, ran_for: float) -> None:
        try:
            if (
                self.stopped.wait(RECHECK_DELAY_SECONDS)
                or not self.stream.check_format_again(ran_for)
                or self.stopped.is_set()
            ):
                return
            if not self._config.get(CONFIG_SUBSTREAM):
                self._recorder_changed.set()
            self.restart_recorder()
        except Exception:  # pylint: disable=broad-except
            self._logger.exception("Could not look which format the camera sends")
        finally:
            self._format_check.release()

    def restart_recorder(self) -> None:
        """Start only the recorder again, object detection goes on."""
        for pipe in (self._active_frame_pipe, self.stream.recorder_pipe):
            if pipe is not None:
                pipe.restart_segment_process()

    @property
    def has_active_frame_reader_lease(self) -> bool:
        """Return True when one or more on-demand frame_reader leases are held."""
        return bool(self._frame_reader_leases)

    def _cancel_frame_reader_cooldown(self) -> None:
        """Cancel any pending demand-gated frame_reader cooldown timer."""
        timer = self._frame_reader_cooldown_timer
        if timer is not None:
            timer.cancel()
            self._frame_reader_cooldown_timer = None

    def _set_active_frame_pipe(self, pipe: FFmpegPipe | None) -> None:
        """Track the active in-process FFmpegPipe so shutdown can unblock read()."""
        self._active_frame_pipe = pipe

    def _stop_frame_reader_threads(self) -> None:
        """Stop frame_reader and relay threads without altering record-only."""
        self._forget_frame_reader_threads()
        self._capture_frames.clear()
        self._frame_reader_stop_event.set()
        active_pipe = getattr(self, "_active_frame_pipe", None)
        if active_pipe is not None:
            active_pipe.close()
        if self._frame_relay:
            self._logger.debug("Stopping capture thread")
            self._frame_relay.stop()
            self._frame_relay.join(timeout=5)
            self._frame_relay = None

        if self._frame_reader:
            self._logger.debug("Stopping frame reader thread")
            self._frame_reader.stop()
            self._frame_reader.join(timeout=5)
            self._frame_reader = None
            self._active_frame_pipe = None

    def _forget_frame_reader_threads(self) -> None:
        """Take the threads out of the watchdog before they end on purpose.

        Otherwise the watchdog can see them end first and start the camera again
        while it is being stopped, which leaves a second copy running.
        """
        for thread in (self._frame_relay, self._frame_reader):
            if thread is not None:
                ThreadWatchDog.unregister(thread)

    def _stop_recording_only_threads(self) -> None:
        """Stop record-only monitor thread and its FFmpegPipe."""
        self._capture_frames.clear()
        if self._check_segment_process_thread:
            self._logger.debug("Stopping record-only process")
            self._check_segment_process_thread.stop()
            self._check_segment_process_thread.join(timeout=2)
            self._check_segment_process_thread = None
            self.stream.close_pipe()

    def acquire_frame_reader(self, lease_owner: str) -> None:
        """Start frame_reader on demand for lease_owner and cancel any cooldown."""
        with self._frame_reader_lock:
            self._cancel_frame_reader_cooldown()
            shutdown_ev = getattr(self._vis, "shutdown_event", None)
            if shutdown_ev is not None and shutdown_ev.is_set():
                return

            self._frame_reader_leases.add(lease_owner)
            if (
                self._frame_reader is not None
                and self._frame_reader.is_alive()
                and self._frame_relay is not None
                and self._frame_relay.is_alive()
            ):
                return

            if self.view_first_idle:
                self.stream.ensure_probed()
                if isinstance(self.stream.width, int) and isinstance(
                    self.stream.height, int
                ):
                    self.resolution = self.stream.width, self.stream.height
                self._view_first_idle = False
                self.stopped.clear()

            self._woke_for_event_recording = False
            if self._check_segment_process_thread is not None:
                self._capture_frames.clear()
                self._stop_recording_only_threads()

            self.fragmenter.start()
            self._capture_frames.set()
            self._frame_reader_stop_event.clear()
            self._frame_reader, self._frame_relay = self._create_frame_reader()
            self._frame_reader.start()
            self._frame_relay.start()

    def _finish_frame_reader_release(self) -> None:
        """Stop demand-gated frame_reader when idle and restore prior idle mode."""
        with self._frame_reader_lock:
            self._frame_reader_cooldown_timer = None
            shutdown_ev = getattr(self._vis, "shutdown_event", None)
            if shutdown_ev is not None and shutdown_ev.is_set():
                return
            if self._frame_reader_leases or self.is_recording:
                return
            if _camera_has_frame_scanner_domain(self._vis, self._identifier):
                return

            self._capture_frames.clear()
            self._stop_frame_reader_threads()

            if camera_requires_ffmpeg_pipeline(
                self._vis, self._identifier, self._config
            ):
                self._capture_frames.set()
                self._frame_reader_stop_event.clear()
                self._start_recording_only()
            else:
                self.connected = False
                cached_snapshot = self.get_cached_snapshot_path()
                self.still_image_available = self.still_image_configured or bool(
                    cached_snapshot and os.path.isfile(cached_snapshot)
                )
                self.stopped.set()
                self.fragmenter.stop()
                self.enter_view_first_idle()

    def _on_frame_reader_cooldown(self, cooldown_sec: float) -> None:
        """Handle expiration of the demand-gated frame_reader cooldown timer."""
        with self._frame_reader_lock:
            self._frame_reader_cooldown_timer = None
            shutdown_ev = getattr(self._vis, "shutdown_event", None)
            if shutdown_ev is not None and shutdown_ev.is_set():
                return
            if self._frame_reader_leases:
                return
            if self.is_recording:
                timer = threading.Timer(
                    cooldown_sec,
                    self._on_frame_reader_cooldown,
                    args=(cooldown_sec,),
                )
                timer.daemon = True
                self._frame_reader_cooldown_timer = timer
                timer.start()
                return
        self._finish_frame_reader_release()

    def release_frame_reader(
        self, lease_owner: str, cooldown_sec: float = 15.0
    ) -> None:
        """Release lease_owner and sleep frame_reader after cooldown_sec if idle."""
        with self._frame_reader_lock:
            if lease_owner not in self._frame_reader_leases:
                return
            self._frame_reader_leases.discard(lease_owner)
            if self._frame_reader_leases:
                return
            self._cancel_frame_reader_cooldown()
            shutdown_ev = getattr(self._vis, "shutdown_event", None)
            if shutdown_ev is not None and shutdown_ev.is_set():
                return

            if cooldown_sec <= 0:
                self._finish_frame_reader_release()
                return

            timer = threading.Timer(
                cooldown_sec,
                self._on_frame_reader_cooldown,
                args=(cooldown_sec,),
            )
            timer.daemon = True
            self._frame_reader_cooldown_timer = timer
            timer.start()

    def wake_for_event_recording(self) -> None:
        """Wake a View-First camera into segment-only mode for external motion."""
        with self._frame_reader_lock:
            if not self.view_first_idle:
                return
            self.stream.ensure_probed()
            if isinstance(self.stream.width, int) and isinstance(
                self.stream.height, int
            ):
                self.resolution = self.stream.width, self.stream.height
            self._woke_for_event_recording = True
            self._view_first_idle = False
            self.stopped.clear()
            self.fragmenter.start()
            self._capture_frames.set()
            self._frame_reader_stop_event.clear()
            self._start_recording_only()

    def enter_view_first_idle(self) -> None:
        """Reset manual-wake state and enter View-First Smart Idle."""
        self._set_decode_mode("idle")
        self._woke_from_idle = False
        self._woke_for_event_recording = False
        super().enter_view_first_idle()

    def wake_from_view_first_idle(self) -> None:
        """Wake camera from View-First Smart Idle with frame reader for manual clips."""
        self._woke_from_idle = True
        self._woke_for_event_recording = False
        super().wake_from_view_first_idle()

    def relay_frame(self) -> None:
        """Read from the frame queue and create a SharedFrame."""
        self._logger.debug("Starting frame relay")
        self._poll_timer = utcnow().timestamp()
        health = get_stream_health_monitor(self._vis)
        while (
            self._capture_frames.is_set() and not self._frame_reader_stop_event.is_set()
        ):
            if self.decode_error.is_set():
                self._decoder_failed_at = time.monotonic()
                self._pictures_arrive = False
                self.connected = self._is_recorded()
                self.still_image_available = self.still_image_configured

            try:
                frame_bytes = self._frame_queue.get(timeout=0.5)
            except Empty:
                if health.arrival(self.identifier).silent_since is not None:
                    self._pictures_arrive = self.connected = False
                elif not self._pictures_arrive:
                    self.connected = self._is_recorded()
                continue

            self._pictures_arrive = self.connected = True
            self.still_image_available = True

            if len(frame_bytes) == self.stream.frame_bytes_size:
                shared_frame = SharedFrame(
                    frame_bytes,
                    self.stream.color_plane_width,
                    self.stream.color_plane_height,
                    self.stream.pixel_format,
                    (self.stream.width, self.stream.height),
                    self.identifier,
                )
            else:
                continue

            self._poll_timer = utcnow().timestamp()
            self.current_frame = shared_frame
            self._vis.dispatch_event(
                self.frame_bytes_topic,
                EventFrameBytesData(
                    camera_identifier=self.identifier,
                    shared_frame=self.current_frame,
                ),
                store=False,
            )

        if not self._capture_frames.is_set():
            self._pictures_arrive = self.connected = False
            self.still_image_available = self.still_image_configured
        self._logger.debug("Frame relay stopped")

    def _is_recorded(self) -> bool:
        """Return if the video of the camera arrives and is saved right now."""
        arrival = get_stream_health_monitor(self._vis).arrival(self.identifier)
        return (
            arrival.silent_since is None
            and arrival.saved_at is not None
            and time.monotonic() - arrival.saved_at < SILENT_AFTER_SECONDS
        )

    @property
    def receives_pictures(self) -> bool | None:
        """Return if detection gets pictures, None if it does not need any."""
        if self._frame_relay is None or not self._frame_relay.is_alive():
            return None
        return self._pictures_arrive

    def poll_target(self) -> None:
        """Close pipe when RestartableThread.poll_timeout has been reached."""
        self._logger.error("Timeout waiting for frame")
        self.stop_camera()

    def poll_method(self) -> bool:
        """Return true on frame timeout for RestartableThread to trigger a restart."""
        now = utcnow().timestamp()

        # The decoder is started again by its own thread. Starting the whole camera
        # again would only interrupt the recording.
        if (
            time.monotonic() - self._decoder_failed_at < _DECODER_RETRIES_SECONDS
            and self._is_recorded()
        ):
            return False

        # Make sure we timeout at some point if we never get the first frame.
        if now - self._poll_timer > (DEFAULT_FRAME_TIMEOUT * 2):
            return True

        if not self._pictures_arrive:
            return False

        return now - self._poll_timer > self._config[CONFIG_FRAME_TIMEOUT]

    def calculate_output_fps(self, scanners: list[FrameIntervalCalculator]) -> None:
        """Calculate the camera output fps based on registered frame scanners.

        Overrides AbstractCamera.calculate_output_fps since we can't use the default
        implementation if the user has entered a raw pipeline.
        """
        if self._config.get(CONFIG_RAW_COMMAND):
            self.output_fps = self.stream.fps
            return None

        return super().calculate_output_fps(scanners)

    def _start_camera(self) -> None:
        """Start capturing frames from camera."""
        self.stream.ensure_probed()
        if isinstance(self.stream.width, int) and isinstance(self.stream.height, int):
            self.resolution = self.stream.width, self.stream.height
        if self._config.get(CONFIG_RAW_COMMAND):
            self.output_fps = self.stream.fps
        if self.unloading:
            return
        self._capture_frames.set()
        self._frame_reader_stop_event.clear()
        if self.is_recording_only:
            self._start_recording_only()
            return

        self._logger.debug("Starting capture thread")
        if not self._frame_reader or not self._frame_reader.is_alive():
            self._logger.debug("Creating new frame reader")
            # A new driver or other settings may have helped
            forget_hwaccel_failure(self.identifier)
            self._forget_frame_reader_threads()
            self._frame_reader, self._frame_relay = self._create_frame_reader()
            self._frame_reader.start()
            self._frame_relay.start()

    def _stop_camera(self) -> None:
        """Release the connection to the camera."""
        lock = getattr(self, "_frame_reader_lock", None)
        if lock is not None:
            with lock:
                self._cancel_frame_reader_cooldown()
                self._frame_reader_leases.clear()
                self._woke_for_event_recording = False
        else:
            self._woke_for_event_recording = False
        self._capture_frames.clear()
        self._stop_frame_reader_threads()
        self._stop_recording_only_threads()

    def pause_recording_writers(self) -> bool:
        """Stop continuous segment writers so recordings can be deleted safely."""
        with self._frame_reader_lock:
            if self._recording_writers_paused:
                return True
            if self.view_first_idle and not self.is_recording:
                return False

            self._recording_writers_paused = True
            self._purge_resume_recording_only = (
                self._check_segment_process_thread is not None
            )
            self._purge_resume_frame_reader = bool(
                self._frame_reader is not None and self._frame_reader.is_alive()
            ) or bool(self._frame_reader_leases)

            self._logger.info(
                "Pausing recording writers for purge "
                "(recording_only=%s frame_reader=%s)",
                self._purge_resume_recording_only,
                self._purge_resume_frame_reader,
            )
            if self.is_recording:
                self.stop_recorder()

            self._cancel_frame_reader_cooldown()
            self._capture_frames.clear()
            self.stopped.set()
            # Unregister any watchdog-tracked threads for this camera (including
            # previously cloned ones) so ThreadWatchDog never restarts writers
            # mid-purge.
            watched_names = {
                self._frame_reader_name,
                f"{self._frame_reader_name}.relay_frame",
                f"tns.camera.{self.identifier}.segment_check",
            }
            for item in list(ThreadWatchDog.registered_items):
                if getattr(item, "name", None) in watched_names:
                    ThreadWatchDog.unregister(item)
            self.fragmenter.stop()
            self._stop_frame_reader_threads()
            self._stop_recording_only_threads()
            return True

    def resume_recording_writers(self) -> None:
        """Restart continuous segment writers after a purge."""
        with self._frame_reader_lock:
            if not self._recording_writers_paused:
                return
            self._recording_writers_paused = False

            shutdown_ev = getattr(self._vis, "shutdown_event", None)
            if shutdown_ev is not None and shutdown_ev.is_set():
                return

            needs_pipeline = (
                self._purge_resume_frame_reader
                or self._purge_resume_recording_only
                or bool(self._frame_reader_leases)
                or camera_requires_ffmpeg_pipeline(
                    self._vis, self._identifier, self._config
                )
            )
            self._purge_resume_recording_only = False
            self._purge_resume_frame_reader = False
            if not needs_pipeline:
                if not self.view_first_idle:
                    self.enter_view_first_idle()
                return

            self._logger.info("Resuming recording writers after purge")
            self._view_first_idle = False
            self.stopped.clear()
            self.fragmenter.start()
            self._capture_frames.set()
            self._frame_reader_stop_event.clear()

            if self._frame_reader_leases or not self.is_recording_only:
                if self._frame_reader is None or not self._frame_reader.is_alive():
                    self._frame_reader, self._frame_relay = self._create_frame_reader()
                    self._frame_reader.start()
                    self._frame_relay.start()
                return

            self._start_recording_only()

    def start_recorder(
        self,
        shared_frame: SharedFrame | None,
        objects_in_fov: list[DetectedObject] | None,
        trigger_type: TriggerTypes,
    ) -> None:
        """Start camera recorder."""
        self._recorder.start(shared_frame, objects_in_fov or [], trigger_type)

    def stop_recorder(self) -> None:
        """Stop camera recorder."""
        self._recorder.stop(self.recorder.active_recording)

    @property
    def output_fps(self) -> int:
        """Set stream output fps."""
        return self.stream.output_fps

    @output_fps.setter
    def output_fps(self, fps: int) -> None:
        self.stream.output_fps = fps

    @property
    def source_fps(self) -> float:
        """Return the decoded source stream fps (falls back to output fps)."""
        fps = getattr(self.stream, "fps", None)
        if isinstance(fps, (int, float)) and not isinstance(fps, bool) and fps > 0:
            return fps
        return self.output_fps

    @property
    def resolution(self) -> tuple[int, int]:
        """Return stream resolution."""
        return self._resolution

    @resolution.setter
    def resolution(self, resolution: tuple[int, int]) -> None:
        """Set stream resolution."""
        self._resolution = resolution

    @property
    def coordinate_resolution(self) -> tuple[int, int]:
        """Return the size of the picture that masks and zones were drawn on."""
        return self.stream.coordinate_resolution

    @property
    def analysis_is_outdated(self) -> bool:
        """Return True if another stream has to be analysed since the last start."""
        return self.stream.wants_main_for_analysis != self.stream.analyses_main

    @property
    def mainstream_resolution(self) -> tuple[int, int]:
        """Return mainstream resolution."""
        return self.stream.mainstream.width, self.stream.mainstream.height

    @property
    def recorder(self) -> Recorder:
        """Return recorder instance."""
        return self._recorder

    @property
    def decode_mode(self) -> str:
        """Return active decode mode for this camera."""
        return getattr(self, "_decode_mode", "idle")

    def _set_decode_mode(self, mode: str) -> None:
        """Update decode mode in a thread-safe manner."""
        lock = getattr(self, "_decode_mode_lock", None)
        if lock is not None:
            with lock:
                self._decode_mode = mode
        else:
            self._decode_mode = mode

    @property
    def is_recording(self) -> bool:
        """Return recording status."""
        return self._recorder.is_recording
