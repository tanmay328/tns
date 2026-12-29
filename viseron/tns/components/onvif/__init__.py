"""ONVIF component."""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import logging
import threading
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import voluptuous as vol

from tns.const import EVENT_DOMAIN_REGISTERED, TNS_SIGNAL_STOPPING
from tns.domains import RequireDomain, setup_domain
from tns.domains.camera import AbstractCamera
from tns.domains.camera.const import DOMAIN as CAMERA_DOMAIN
from tns.exceptions import ComponentNotReady, DomainNotRegisteredError
from tns.helpers import escape_string
from tns.helpers.logs import SensitiveInformationFilter
from tns.helpers.validators import CameraIdentifier, Maybe
from tns.watchdog.thread_watchdog import RestartableThread

from .const import (
    AUDIO_ENCODING_MAP,
    COMPONENT,
    CONFIG_AUDIO_BITRATE,
    CONFIG_AUDIO_ENCODER,
    CONFIG_AUDIO_ENCODING,
    CONFIG_AUDIO_FORCE_PERSISTENCE,
    CONFIG_AUDIO_SAMPLE_RATE,
    CONFIG_CAMERAS,
    CONFIG_DEVICE,
    CONFIG_DEVICE_DATETIME_TYPE,
    CONFIG_DEVICE_DAYLIGHT_SAVINGS,
    CONFIG_DEVICE_DISCOVERABLE,
    CONFIG_DEVICE_HOSTNAME,
    CONFIG_DEVICE_NTP_FROM_DHCP,
    CONFIG_DEVICE_NTP_MANUAL,
    CONFIG_DEVICE_NTP_SERVER,
    CONFIG_DEVICE_NTP_TYPE,
    CONFIG_DEVICE_TIMEZONE,
    CONFIG_HOST,
    CONFIG_IMAGING,
    CONFIG_IMAGING_BACKLIGHT_COMPENSATION,
    CONFIG_IMAGING_BRIGHTNESS,
    CONFIG_IMAGING_COLOR_SATURATION,
    CONFIG_IMAGING_CONTRAST,
    CONFIG_IMAGING_DEFOGGING,
    CONFIG_IMAGING_EXPOSURE,
    CONFIG_IMAGING_FOCUS,
    CONFIG_IMAGING_FORCE_PERSISTENCE,
    CONFIG_IMAGING_IMAGE_STABILIZATION,
    CONFIG_IMAGING_IRCUT_FILTER,
    CONFIG_IMAGING_IRCUT_FILTER_AUTO_ADJUSTMENT,
    CONFIG_IMAGING_NOISE_REDUCTION,
    CONFIG_IMAGING_SHARPNESS,
    CONFIG_IMAGING_TONE_COMPENSATION,
    CONFIG_IMAGING_WHITE_BALANCE,
    CONFIG_IMAGING_WIDE_DYNAMIC_RANGE,
    CONFIG_MEDIA,
    CONFIG_MOTION_DETECTOR,
    CONFIG_ONVIF_AUTO_CONFIG,
    CONFIG_ONVIF_PASSWORD,
    CONFIG_ONVIF_PORT,
    CONFIG_ONVIF_TIMEOUT,
    CONFIG_ONVIF_USE_HTTPS,
    CONFIG_ONVIF_USERNAME,
    CONFIG_ONVIF_VERIFY_SSL,
    CONFIG_ONVIF_WSDL_DIR,
    CONFIG_PTZ,
    CONFIG_PTZ_HOME_POSITION,
    CONFIG_PTZ_MAX_PAN,
    CONFIG_PTZ_MAX_TILT,
    CONFIG_PTZ_MAX_ZOOM,
    CONFIG_PTZ_MIN_PAN,
    CONFIG_PTZ_MIN_TILT,
    CONFIG_PTZ_MIN_ZOOM,
    CONFIG_PTZ_PRESET_NAME,
    CONFIG_PTZ_PRESET_ON_STARTUP,
    CONFIG_PTZ_PRESET_PAN,
    CONFIG_PTZ_PRESET_TILT,
    CONFIG_PTZ_PRESET_ZOOM,
    CONFIG_PTZ_PRESETS,
    CONFIG_PTZ_REVERSE_PAN,
    CONFIG_PTZ_REVERSE_TILT,
    CONFIG_VIDEO_BITRATE,
    CONFIG_VIDEO_ENCODER,
    CONFIG_VIDEO_ENCODING,
    CONFIG_VIDEO_ENCODING_INTERVAL,
    CONFIG_VIDEO_FORCE_PERSISTENCE,
    CONFIG_VIDEO_FRAME_RATE,
    CONFIG_VIDEO_GOV_LENGTH,
    CONFIG_VIDEO_H264,
    CONFIG_VIDEO_MPEG4,
    CONFIG_VIDEO_QUALITY,
    CONFIG_VIDEO_RESOLUTION,
    CONFIG_VIDEO_RESOLUTION_HEIGHT,
    CONFIG_VIDEO_RESOLUTION_WIDTH,
    DEFAULT_AUDIO_FORCE_PERSISTENCE,
    DEFAULT_IMAGING_FORCE_PERSISTENCE,
    DEFAULT_ONVIF_AUTO_CONFIG,
    DEFAULT_ONVIF_TIMEOUT,
    DEFAULT_ONVIF_USE_HTTPS,
    DEFAULT_ONVIF_VERIFY_SSL,
    DEFAULT_PTZ_HOME_POSITION,
    DEFAULT_PTZ_PRESET_ON_STARTUP,
    DEFAULT_PTZ_REVERSE_PAN,
    DEFAULT_PTZ_REVERSE_TILT,
    DEFAULT_VIDEO_FORCE_PERSISTENCE,
    DESC_AUDIO_BITRATE,
    DESC_AUDIO_ENCODER,
    DESC_AUDIO_ENCODING,
    DESC_AUDIO_FORCE_PERSISTENCE,
    DESC_AUDIO_SAMPLE_RATE,
    DESC_CAMERAS,
    DESC_COMPONENT,
    DESC_DEVICE,
    DESC_DEVICE_DATETIME_TYPE,
    DESC_DEVICE_DAYLIGHT_SAVINGS,
    DESC_DEVICE_DISCOVERABLE,
    DESC_DEVICE_HOSTNAME,
    DESC_DEVICE_NTP_FROM_DHCP,
    DESC_DEVICE_NTP_MANUAL,
    DESC_DEVICE_NTP_SERVER,
    DESC_DEVICE_NTP_TYPE,
    DESC_DEVICE_TIMEZONE,
    DESC_IMAGING,
    DESC_IMAGING_BACKLIGHT_COMPENSATION,
    DESC_IMAGING_BRIGHTNESS,
    DESC_IMAGING_COLOR_SATURATION,
    DESC_IMAGING_CONTRAST,
    DESC_IMAGING_DEFOGGING,
    DESC_IMAGING_EXPOSURE,
    DESC_IMAGING_FOCUS,
    DESC_IMAGING_FORCE_PERSISTENCE,
    DESC_IMAGING_IMAGE_STABILIZATION,
    DESC_IMAGING_IRCUT_FILTER,
    DESC_IMAGING_IRCUT_FILTER_AUTO_ADJUSTMENT,
    DESC_IMAGING_NOISE_REDUCTION,
    DESC_IMAGING_SHARPNESS,
    DESC_IMAGING_TONE_COMPENSATION,
    DESC_IMAGING_WHITE_BALANCE,
    DESC_IMAGING_WIDE_DYNAMIC_RANGE,
    DESC_MEDIA,
    DESC_MOTION_DETECTOR,
    DESC_ONVIF_AUTO_CONFIG,
    DESC_ONVIF_PASSWORD,
    DESC_ONVIF_PORT,
    DESC_ONVIF_TIMEOUT,
    DESC_ONVIF_USE_HTTPS,
    DESC_ONVIF_USERNAME,
    DESC_ONVIF_VERIFY_SSL,
    DESC_ONVIF_WSDL_DIR,
    DESC_PTZ,
    DESC_PTZ_HOME_POSITION,
    DESC_PTZ_MAX_PAN,
    DESC_PTZ_MAX_TILT,
    DESC_PTZ_MAX_ZOOM,
    DESC_PTZ_MIN_PAN,
    DESC_PTZ_MIN_TILT,
    DESC_PTZ_MIN_ZOOM,
    DESC_PTZ_PRESET_NAME,
    DESC_PTZ_PRESET_ON_STARTUP,
    DESC_PTZ_PRESET_PAN,
    DESC_PTZ_PRESET_TILT,
    DESC_PTZ_PRESET_ZOOM,
    DESC_PTZ_PRESETS,
    DESC_PTZ_REVERSE_PAN,
    DESC_PTZ_REVERSE_TILT,
    DESC_VIDEO_BITRATE,
    DESC_VIDEO_ENCODER,
    DESC_VIDEO_ENCODING,
    DESC_VIDEO_ENCODING_INTERVAL,
    DESC_VIDEO_FORCE_PERSISTENCE,
    DESC_VIDEO_FRAME_RATE,
    DESC_VIDEO_GOV_LENGTH,
    DESC_VIDEO_H264,
    DESC_VIDEO_MPEG4,
    DESC_VIDEO_QUALITY,
    DESC_VIDEO_RESOLUTION,
    DESC_VIDEO_RESOLUTION_HEIGHT,
    DESC_VIDEO_RESOLUTION_WIDTH,
    DEVICE_DATETIME_TYPE_MAP,
    DEVICE_NTP_TYPE_MAP,
    IMAGING_BACKLIGHT_COMPENSATION_MAP,
    IMAGING_IRCUT_FILTER_MAP,
    VIDEO_ENCODING_MAP,
    VIDEO_H264_MAP,
    VIDEO_MPEG4_MAP,
)
from .events import (
    HostPullPointSubscriber,
    TopicTextPlugin,
    extract_channel_index_from_rtsp_path,
    extract_channel_index_from_token,
)
from .motion_detector import MOTION_DETECTOR_SCHEMA

if TYPE_CHECKING:
    from collections.abc import Callable

    from onvif import ONVIFClient  # type: ignore[attr-defined]

    from tns import Event, TNS
    from tns.domain_registry import EventDomainRegisteredData

    from .device import Device
    from .imaging import Imaging
    from .media import Media
    from .ptz import PTZ

LOGGER = logging.getLogger(__name__)

# NTP Server Schema
NTP_SERVER_SCHEMA = vol.Schema(
    {
        vol.Optional(
            CONFIG_DEVICE_NTP_TYPE,
            description=DESC_DEVICE_NTP_TYPE,
        ): vol.In(DEVICE_NTP_TYPE_MAP),
        vol.Optional(
            CONFIG_DEVICE_NTP_SERVER,
            description=DESC_DEVICE_NTP_SERVER,
        ): str,
    }
)

# Device Service Schema
DEVICE_SCHEMA = vol.Schema(
    {
        vol.Optional(
            CONFIG_DEVICE_HOSTNAME,
            description=DESC_DEVICE_HOSTNAME,
        ): str,
        vol.Optional(
            CONFIG_DEVICE_DISCOVERABLE,
            description=DESC_DEVICE_DISCOVERABLE,
        ): bool,
        vol.Optional(
            CONFIG_DEVICE_DATETIME_TYPE,
            description=DESC_DEVICE_DATETIME_TYPE,
        ): vol.In(DEVICE_DATETIME_TYPE_MAP),
        vol.Optional(
            CONFIG_DEVICE_DAYLIGHT_SAVINGS,
            description=DESC_DEVICE_DAYLIGHT_SAVINGS,
        ): bool,
        vol.Optional(
            CONFIG_DEVICE_TIMEZONE,
            description=DESC_DEVICE_TIMEZONE,
        ): str,
        vol.Optional(
            CONFIG_DEVICE_NTP_FROM_DHCP,
            description=DESC_DEVICE_NTP_FROM_DHCP,
        ): bool,
        vol.Optional(CONFIG_DEVICE_NTP_MANUAL, description=DESC_DEVICE_NTP_MANUAL): [
            NTP_SERVER_SCHEMA
        ],
    }
)

# Video Encoder for Media Schema
VIDEO_SCHEMA = vol.Schema(
    {
        vol.Optional(
            CONFIG_VIDEO_FORCE_PERSISTENCE,
            description=DESC_VIDEO_FORCE_PERSISTENCE,
            default=DEFAULT_VIDEO_FORCE_PERSISTENCE,
        ): bool,
        vol.Required(
            CONFIG_VIDEO_ENCODING,
            description=DESC_VIDEO_ENCODING,
        ): vol.In(VIDEO_ENCODING_MAP),
        vol.Optional(
            CONFIG_VIDEO_MPEG4,
            description=DESC_VIDEO_MPEG4,
        ): vol.In(VIDEO_MPEG4_MAP),
        vol.Optional(
            CONFIG_VIDEO_H264,
            description=DESC_VIDEO_H264,
        ): vol.In(VIDEO_H264_MAP),
        vol.Required(
            CONFIG_VIDEO_RESOLUTION,
            description=DESC_VIDEO_RESOLUTION,
        ): vol.Schema(
            {
                vol.Required(
                    CONFIG_VIDEO_RESOLUTION_WIDTH,
                    description=DESC_VIDEO_RESOLUTION_WIDTH,
                ): int,
                vol.Required(
                    CONFIG_VIDEO_RESOLUTION_HEIGHT,
                    description=DESC_VIDEO_RESOLUTION_HEIGHT,
                ): int,
            }
        ),
        vol.Optional(
            CONFIG_VIDEO_QUALITY,
            description=DESC_VIDEO_QUALITY,
        ): vol.Coerce(float),
        vol.Optional(
            CONFIG_VIDEO_FRAME_RATE,
            description=DESC_VIDEO_FRAME_RATE,
        ): int,
        vol.Optional(
            CONFIG_VIDEO_ENCODING_INTERVAL,
            description=DESC_VIDEO_ENCODING_INTERVAL,
        ): int,
        vol.Optional(
            CONFIG_VIDEO_BITRATE,
            description=DESC_VIDEO_BITRATE,
        ): int,
        vol.Optional(
            CONFIG_VIDEO_GOV_LENGTH,
            description=DESC_VIDEO_GOV_LENGTH,
        ): int,
    }
)

# Audio Encoder for Media Schema
AUDIO_SCHEMA = vol.Schema(
    {
        vol.Optional(
            CONFIG_AUDIO_FORCE_PERSISTENCE,
            description=DESC_AUDIO_FORCE_PERSISTENCE,
            default=DEFAULT_AUDIO_FORCE_PERSISTENCE,
        ): bool,
        vol.Required(
            CONFIG_AUDIO_ENCODING,
            description=DESC_AUDIO_ENCODING,
        ): vol.In(AUDIO_ENCODING_MAP),
        vol.Optional(
            CONFIG_AUDIO_BITRATE,
            description=DESC_AUDIO_BITRATE,
        ): int,
        vol.Optional(
            CONFIG_AUDIO_SAMPLE_RATE,
            description=DESC_AUDIO_SAMPLE_RATE,
        ): int,
    }
)

# Media Service Schema
MEDIA_SCHEMA = vol.Schema(
    {
        vol.Optional(
            CONFIG_VIDEO_ENCODER, description=DESC_VIDEO_ENCODER
        ): VIDEO_SCHEMA,
        vol.Optional(
            CONFIG_AUDIO_ENCODER, description=DESC_AUDIO_ENCODER
        ): AUDIO_SCHEMA,
    }
)

# Imaging Service Schema
IMAGING_SCHEMA = vol.Schema(
    {
        vol.Optional(
            CONFIG_IMAGING_FORCE_PERSISTENCE,
            description=DESC_IMAGING_FORCE_PERSISTENCE,
            default=DEFAULT_IMAGING_FORCE_PERSISTENCE,
        ): bool,
        vol.Optional(
            CONFIG_IMAGING_BRIGHTNESS,
            description=DESC_IMAGING_BRIGHTNESS,
        ): vol.Coerce(float),
        vol.Optional(
            CONFIG_IMAGING_COLOR_SATURATION,
            description=DESC_IMAGING_COLOR_SATURATION,
        ): vol.Coerce(float),
        vol.Optional(
            CONFIG_IMAGING_CONTRAST,
            description=DESC_IMAGING_CONTRAST,
        ): vol.Coerce(float),
        vol.Optional(
            CONFIG_IMAGING_SHARPNESS,
            description=DESC_IMAGING_SHARPNESS,
        ): vol.Coerce(float),
        vol.Optional(
            CONFIG_IMAGING_IRCUT_FILTER,
            description=DESC_IMAGING_IRCUT_FILTER,
        ): vol.In(IMAGING_IRCUT_FILTER_MAP),
        vol.Optional(
            CONFIG_IMAGING_BACKLIGHT_COMPENSATION,
            description=DESC_IMAGING_BACKLIGHT_COMPENSATION,
        ): vol.In(IMAGING_BACKLIGHT_COMPENSATION_MAP),
        vol.Optional(
            CONFIG_IMAGING_EXPOSURE,
            description=DESC_IMAGING_EXPOSURE,
        ): dict,
        vol.Optional(
            CONFIG_IMAGING_FOCUS,
            description=DESC_IMAGING_FOCUS,
        ): dict,
        vol.Optional(
            CONFIG_IMAGING_WIDE_DYNAMIC_RANGE,
            description=DESC_IMAGING_WIDE_DYNAMIC_RANGE,
        ): dict,
        vol.Optional(
            CONFIG_IMAGING_WHITE_BALANCE,
            description=DESC_IMAGING_WHITE_BALANCE,
        ): dict,
        vol.Optional(
            CONFIG_IMAGING_IMAGE_STABILIZATION,
            description=DESC_IMAGING_IMAGE_STABILIZATION,
        ): dict,
        vol.Optional(
            CONFIG_IMAGING_IRCUT_FILTER_AUTO_ADJUSTMENT,
            description=DESC_IMAGING_IRCUT_FILTER_AUTO_ADJUSTMENT,
        ): dict,
        vol.Optional(
            CONFIG_IMAGING_TONE_COMPENSATION,
            description=DESC_IMAGING_TONE_COMPENSATION,
        ): dict,
        vol.Optional(
            CONFIG_IMAGING_DEFOGGING,
            description=DESC_IMAGING_DEFOGGING,
        ): dict,
        vol.Optional(
            CONFIG_IMAGING_NOISE_REDUCTION,
            description=DESC_IMAGING_NOISE_REDUCTION,
        ): dict,
    }
)

# PTZ Preset Schema
PRESET_SCHEMA = vol.Schema(
    {
        vol.Required(CONFIG_PTZ_PRESET_NAME, description=DESC_PTZ_PRESET_NAME): str,
        vol.Required(
            CONFIG_PTZ_PRESET_PAN, description=DESC_PTZ_PRESET_PAN
        ): vol.Coerce(float),
        vol.Required(
            CONFIG_PTZ_PRESET_TILT, description=DESC_PTZ_PRESET_TILT
        ): vol.Coerce(float),
        vol.Optional(
            CONFIG_PTZ_PRESET_ZOOM, description=DESC_PTZ_PRESET_ZOOM
        ): vol.Coerce(float),
        vol.Optional(
            CONFIG_PTZ_PRESET_ON_STARTUP,
            description=DESC_PTZ_PRESET_ON_STARTUP,
            default=DEFAULT_PTZ_PRESET_ON_STARTUP,
        ): bool,
    }
)

# PTZ Service Schema
PTZ_SCHEMA = vol.Schema(
    {
        vol.Optional(
            CONFIG_PTZ_HOME_POSITION,
            description=DESC_PTZ_HOME_POSITION,
            default=DEFAULT_PTZ_HOME_POSITION,
        ): bool,
        vol.Optional(
            CONFIG_PTZ_REVERSE_PAN,
            description=DESC_PTZ_REVERSE_PAN,
            default=DEFAULT_PTZ_REVERSE_PAN,
        ): bool,
        vol.Optional(
            CONFIG_PTZ_REVERSE_TILT,
            description=DESC_PTZ_REVERSE_TILT,
            default=DEFAULT_PTZ_REVERSE_TILT,
        ): bool,
        vol.Optional(
            CONFIG_PTZ_MIN_PAN,
            description=DESC_PTZ_MIN_PAN,
        ): vol.Coerce(float),
        vol.Optional(
            CONFIG_PTZ_MAX_PAN,
            description=DESC_PTZ_MAX_PAN,
        ): vol.Coerce(float),
        vol.Optional(
            CONFIG_PTZ_MIN_TILT,
            description=DESC_PTZ_MIN_TILT,
        ): vol.Coerce(float),
        vol.Optional(
            CONFIG_PTZ_MAX_TILT,
            description=DESC_PTZ_MAX_TILT,
        ): vol.Coerce(float),
        vol.Optional(
            CONFIG_PTZ_MIN_ZOOM,
            description=DESC_PTZ_MIN_ZOOM,
        ): vol.Coerce(float),
        vol.Optional(
            CONFIG_PTZ_MAX_ZOOM,
            description=DESC_PTZ_MAX_ZOOM,
        ): vol.Coerce(float),
        vol.Optional(CONFIG_PTZ_PRESETS, description=DESC_PTZ_PRESETS): [PRESET_SCHEMA],
    }
)

# Camera Schema with all service configurations
CAMERA_SCHEMA = vol.Schema(
    {
        vol.Optional(
            CONFIG_ONVIF_PORT,
            description=DESC_ONVIF_PORT,
            default=80,
        ): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
        vol.Optional(
            CONFIG_ONVIF_USERNAME,
            description=DESC_ONVIF_USERNAME,
            default="",
        ): Maybe(str),
        vol.Optional(
            CONFIG_ONVIF_PASSWORD,
            description=DESC_ONVIF_PASSWORD,
            default="",
        ): Maybe(str),
        vol.Optional(
            CONFIG_ONVIF_TIMEOUT,
            description=DESC_ONVIF_TIMEOUT,
            default=DEFAULT_ONVIF_TIMEOUT,
        ): int,
        vol.Optional(
            CONFIG_ONVIF_USE_HTTPS,
            description=DESC_ONVIF_USE_HTTPS,
            default=DEFAULT_ONVIF_USE_HTTPS,
        ): bool,
        vol.Optional(
            CONFIG_ONVIF_VERIFY_SSL,
            description=DESC_ONVIF_VERIFY_SSL,
            default=DEFAULT_ONVIF_VERIFY_SSL,
        ): bool,
        vol.Optional(
            CONFIG_ONVIF_WSDL_DIR,
            description=DESC_ONVIF_WSDL_DIR,
        ): str,
        vol.Optional(
            CONFIG_ONVIF_AUTO_CONFIG,
            description=DESC_ONVIF_AUTO_CONFIG,
            default=DEFAULT_ONVIF_AUTO_CONFIG,
        ): bool,
        vol.Optional(CONFIG_DEVICE, description=DESC_DEVICE): DEVICE_SCHEMA,
        vol.Optional(CONFIG_MEDIA, description=DESC_MEDIA): MEDIA_SCHEMA,
        vol.Optional(CONFIG_IMAGING, description=DESC_IMAGING): IMAGING_SCHEMA,
        vol.Optional(CONFIG_PTZ, description=DESC_PTZ): PTZ_SCHEMA,
    }
)

COMPONENT_SCHEMA = vol.Schema(
    {
        vol.Required(CONFIG_CAMERAS, description=DESC_CAMERAS): {
            CameraIdentifier(): CAMERA_SCHEMA
        },
        vol.Optional(
            CONFIG_MOTION_DETECTOR,
            description=DESC_MOTION_DETECTOR,
        ): MOTION_DETECTOR_SCHEMA,
    }
)

CONFIG_SCHEMA = vol.Schema(
    {vol.Required(COMPONENT, description=DESC_COMPONENT): COMPONENT_SCHEMA},
    extra=vol.ALLOW_EXTRA,
)


def setup(vis: TNS, config: dict) -> bool:
    """Set up the ONVIF component."""
    onvif = ONVIF(vis, config[COMPONENT])
    onvif._run_thread = RestartableThread(  # noqa: SLF001
        target=onvif.run,
        stop_target=onvif.shutdown,
        name="tns.onvif",
        daemon=True,
        register=True,
    )
    onvif._run_thread.start()  # noqa: SLF001
    return True


def setup_domains(vis: TNS, config: dict[str, Any]) -> None:
    """Set up ONVIF domains (motion_detector)."""
    onvif_config = config[COMPONENT]
    motion_detector_config = onvif_config.get(CONFIG_MOTION_DETECTOR)
    if motion_detector_config:
        for camera_identifier in motion_detector_config.get(CONFIG_CAMERAS, {}):
            setup_domain(
                vis,
                COMPONENT,
                CONFIG_MOTION_DETECTOR,
                onvif_config,
                identifier=camera_identifier,
                require_domains=[
                    RequireDomain(domain="camera", identifier=camera_identifier)
                ],
            )


def unload(vis: TNS) -> None:
    """Unload the ONVIF component."""
    onvif: ONVIF | None = vis.data.get(COMPONENT)

    if onvif is not None:
        onvif.unload()

    vis.data.pop(COMPONENT, None)


class ONVIF:
    """ONVIF Controller manages ONVIF services for cameras."""

    def __init__(self, vis: TNS, config) -> None:
        try:
            from onvif import ONVIFClient as _onvif_client  # noqa: F401, PLC0415
        except ImportError as err:
            raise ComponentNotReady(
                f"Optional dependency 'onvif-python' missing: {err}"
            ) from err

        self._vis = vis
        self._config = config
        for cam_name in self._config.get(CONFIG_CAMERAS, {}):
            camera = self._config[CONFIG_CAMERAS][cam_name]
            if isinstance(camera, dict) and camera.get(CONFIG_ONVIF_PASSWORD):
                SensitiveInformationFilter.add_sensitive_string(
                    camera[CONFIG_ONVIF_PASSWORD]
                )
                SensitiveInformationFilter.add_sensitive_string(
                    escape_string(camera[CONFIG_ONVIF_PASSWORD])
                )
        self._cameras: dict[str, AbstractCamera] = {}
        self._onvif_clients: dict[str, ONVIFClient] = {}
        self._shared_clients: dict[tuple[str, int, str, str], ONVIFClient] = {}
        self._shared_wsdls: dict[tuple[str, int, str, str], dict[str, Any]] = {}
        self._shared_client_lock = threading.Lock()
        self._shared_client_locks: dict[tuple[str, int, str, str], threading.Lock] = {}
        self._cached_client_ids: set[int] = set()
        self._event_subscribers: dict[
            tuple[str, int, str, str], HostPullPointSubscriber
        ] = {}
        self._event_subscribers_lock = threading.Lock()
        self._run_thread: RestartableThread | None = None
        self._device_services: dict[str, Device] = {}
        self._imaging_services: dict[str, Imaging] = {}
        self._media_services: dict[str, Media] = {}
        self._ptz_services: dict[str, PTZ] = {}
        self._event_listeners: list[Callable[[], None]] = []
        self._camera_lock: threading.Lock = threading.Lock()
        self._pending_cameras: set[str] = set()
        self._register_lock: asyncio.Lock = asyncio.Lock()
        self._stop_event: asyncio.Event = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        vis.data[COMPONENT] = self

    def initialize(self) -> None:
        """Initialize ONVIF Controller and attach to registered cameras."""
        self._event_listeners.append(
            self._vis.register_signal_handler(TNS_SIGNAL_STOPPING, self.shutdown)
        )
        self._event_listeners.append(
            self._vis.listen_event(
                EVENT_DOMAIN_REGISTERED.format(domain=CAMERA_DOMAIN),
                self._camera_registered,
            )
        )

        try:
            existing_cameras = self._vis.domain_registry.get_all_instances(
                CAMERA_DOMAIN
            )
        except DomainNotRegisteredError:
            existing_cameras = {}

        for camera in existing_cameras.values():
            self._setup_camera(camera)

    def run(self):
        """Run ONVIF Controller."""
        self.initialize()
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        loop.run_until_complete(self._run())
        LOGGER.info("ONVIF Controller done")

    async def _run(self):
        """Async Run ONVIF Controller."""
        self._loop = asyncio.get_event_loop()
        while not self._stop_event.is_set():
            await asyncio.sleep(0.1)

    def _stop_event_subscribers(self) -> None:
        """Stop and clear all shared ONVIF PullPoint event subscribers."""
        with self._event_subscribers_lock:
            subscribers = list(self._event_subscribers.values())
            self._event_subscribers.clear()
        for subscriber in subscribers:
            subscriber.stop()

    def shutdown(self) -> None:
        """Shutdown ONVIF Controller."""
        # For now the implementation only to stop any patrol events
        LOGGER.info("Stopping ONVIF Controller")
        for ptz_service in list(self._ptz_services.values()):
            ptz_service.stop_patrol()
        self._stop_event_subscribers()
        if self._loop is not None and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._stop_event.set)
        else:
            self._stop_event.set()

    def unload(self) -> None:
        """Unload ONVIF Controller, unsubscribe listeners, and clear services."""
        self.shutdown()
        self._stop_event_subscribers()
        if self._run_thread is not None:
            self._run_thread.stop()
            self._run_thread.join(timeout=5)
            self._run_thread = None
        for unsub in self._event_listeners:
            if callable(unsub):
                unsub()
        self._event_listeners.clear()
        self._ptz_services.clear()
        self._imaging_services.clear()
        self._media_services.clear()
        self._device_services.clear()
        self._onvif_clients.clear()
        with self._shared_client_lock:
            self._shared_wsdls.clear()
            self._shared_clients.clear()
            self._shared_client_locks.clear()
            self._cached_client_ids.clear()
        for cam in self._cameras.values():
            cam.ptz_support = None
        self._cameras.clear()

    def _camera_registered(
        self, event: Event[EventDomainRegisteredData[AbstractCamera]]
    ) -> None:
        """Handle camera registration event."""
        camera = event.data.instance
        LOGGER.debug(f"Camera registered event received for {camera.identifier}")
        self._setup_camera(camera)

    def _bind_cached_wsdl_proxies(
        self, client_key: tuple[str, int, str, str], client: ONVIFClient
    ) -> None:
        """Cache WSDL service proxy creation per (host, port, username, password)."""
        client_id = id(client)
        with self._shared_client_lock:
            if client_id in self._cached_client_ids:
                return
            self._cached_client_ids.add(client_id)
            cache_bucket = self._shared_wsdls.setdefault(client_key, {})

        for service_name in ("devicemgmt", "media", "ptz", "imaging"):
            orig_factory = getattr(client, service_name, None)
            if not callable(orig_factory):
                continue

            def _cached_factory(
                _name: str = service_name,
                _factory: Callable[[], Any] = orig_factory,
                _bucket: dict[str, Any] = cache_bucket,
            ) -> Any:
                with self._shared_client_lock:
                    if _name not in _bucket:
                        _bucket[_name] = _factory()
                    return _bucket[_name]

            try:
                setattr(client, service_name, _cached_factory)
            except (AttributeError, TypeError):
                pass

    def _get_or_create_client(
        self,
        onvif_client_cls: Any,
        onvif_host: str,
        onvif_port: int,
        username: str,
        password: str,
        config: dict[str, Any],
    ) -> ONVIFClient:
        """Return a shared ONVIFClient for (host, port, username, password)."""
        password_digest = hashlib.sha256((password or "").encode("utf-8")).hexdigest()
        client_key = (onvif_host, int(onvif_port), username, password_digest)
        with self._shared_client_lock:
            key_lock = self._shared_client_locks.setdefault(
                client_key, threading.Lock()
            )

        with key_lock:
            with self._shared_client_lock:
                existing = self._shared_clients.get(client_key)
            if existing is not None:
                return existing

            client = onvif_client_cls(
                onvif_host,
                onvif_port,
                username,
                password,
                timeout=config.get(CONFIG_ONVIF_TIMEOUT, DEFAULT_ONVIF_TIMEOUT),
                use_https=config.get(
                    CONFIG_ONVIF_USE_HTTPS, DEFAULT_ONVIF_USE_HTTPS
                ),
                verify_ssl=config.get(
                    CONFIG_ONVIF_VERIFY_SSL, DEFAULT_ONVIF_VERIFY_SSL
                ),
                wsdl_dir=config.get(CONFIG_ONVIF_WSDL_DIR),
                plugins=[TopicTextPlugin()],
            )
            self._bind_cached_wsdl_proxies(client_key, client)
            with self._shared_client_lock:
                self._shared_clients[client_key] = client
            return client

    def _resolve_camera_connection(
        self, camera_identifier: str, camera: AbstractCamera | None
    ) -> tuple[str, int, str, str, dict[str, Any], str | None]:
        """Resolve ONVIF connection tuple and RTSP URL for a camera."""
        from .utils import extract_rtsp_from_go2rtc  # noqa: PLC0415

        cameras_cfg = self._config.get(CONFIG_CAMERAS, {})
        raw_cfg = cameras_cfg.get(camera_identifier)
        cam_onvif_cfg: dict[str, Any] = raw_cfg if isinstance(raw_cfg, dict) else {}

        cam_cfg = getattr(camera, "config", None) if camera is not None else None
        onvif_host = (
            str(cam_cfg.get(CONFIG_HOST) or "")
            if isinstance(cam_cfg, dict)
            else ""
        )
        rtsp_url = extract_rtsp_from_go2rtc(camera) if camera is not None else None
        if rtsp_url:
            try:
                parsed_url = urlparse(rtsp_url)
                if parsed_url.hostname:
                    onvif_host = parsed_url.hostname
            except (ValueError, AttributeError) as error:
                LOGGER.warning(
                    "Could not parse host from go2rtc RTSP URL: %s. "
                    "Using camera config host instead.",
                    error,
                )

        onvif_port = int(cam_onvif_cfg.get(CONFIG_ONVIF_PORT) or 80)
        username = str(cam_onvif_cfg.get(CONFIG_ONVIF_USERNAME) or "")
        password = str(cam_onvif_cfg.get(CONFIG_ONVIF_PASSWORD) or "")
        return onvif_host, onvif_port, username, password, cam_onvif_cfg, rtsp_url

    @staticmethod
    def _collect_media_source_tokens(media_service: Media | None) -> list[str]:
        """Extract VideoSource/Profile tokens from an initialized Media service."""
        if media_service is None:
            return []
        tokens: list[str] = []
        getter = getattr(media_service, "get_selected_profile", None)
        profile = getter() if callable(getter) else None
        if profile is None:
            return tokens
        prof_token = getattr(profile, "token", None)
        if isinstance(prof_token, str) and prof_token.strip():
            tokens.append(prof_token.strip())
        vsc = getattr(profile, "VideoSourceConfiguration", None)
        if vsc is not None:
            for attr in ("SourceToken", "token"):
                tok = getattr(vsc, attr, None)
                if isinstance(tok, str) and tok.strip() and tok.strip() not in tokens:
                    tokens.append(tok.strip())
        return tokens

    def _update_subscriber_tokens_for_camera(
        self, camera_identifier: str, media_service: Media | None
    ) -> None:
        """Push discovered Media VideoSource tokens into any active subscriber."""
        tokens = self._collect_media_source_tokens(media_service)
        if not tokens:
            return
        with self._event_subscribers_lock:
            subscribers = list(self._event_subscribers.values())
        for subscriber in subscribers:
            subscriber.update_camera_tokens(camera_identifier, source_tokens=tokens)

    def subscribe_motion_detector(
        self,
        *,
        camera_identifier: str,
        camera: AbstractCamera,
        callback: Callable[[bool], None],
        on_unsupported: Callable[[str], None],
        channel_token: str | None = None,
    ) -> HostPullPointSubscriber | None:
        """Attach a camera motion detector to its shared per-host PullPoint loop."""
        onvif_host, onvif_port, username, password, cam_cfg, rtsp_url = (
            self._resolve_camera_connection(camera_identifier, camera)
        )
        if not onvif_host:
            on_unsupported("missing ONVIF host")
            return None

        password_digest = hashlib.sha256((password or "").encode("utf-8")).hexdigest()
        client_key = (onvif_host, int(onvif_port), username, password_digest)

        cam_cfg_dict = getattr(camera, "config", None)
        rtsp_path = (
            str(cam_cfg_dict.get("path") or "")
            if isinstance(cam_cfg_dict, dict)
            else ""
        )
        if not rtsp_path and rtsp_url:
            parsed = urlparse(rtsp_url)
            rtsp_path = parsed.path or ""
            if parsed.query:
                rtsp_path = f"{rtsp_path}?{parsed.query}"

        channel_index = extract_channel_index_from_rtsp_path(rtsp_path)
        if channel_index is None and channel_token:
            channel_index = extract_channel_index_from_token(channel_token)

        source_tokens = self._collect_media_source_tokens(
            self._media_services.get(camera_identifier)
        )

        def _client_factory() -> ONVIFClient:
            from onvif import ONVIFClient  # type: ignore[attr-defined]  # noqa: PLC0415

            return self._get_or_create_client(
                ONVIFClient,
                onvif_host,
                onvif_port,
                username,
                password,
                cam_cfg,
            )

        with self._event_subscribers_lock:
            subscriber = self._event_subscribers.get(client_key)
            if subscriber is None:
                subscriber = HostPullPointSubscriber(
                    host=onvif_host,
                    port=onvif_port,
                    username=username,
                    password_digest=password_digest,
                    client_factory=_client_factory,
                )
                self._event_subscribers[client_key] = subscriber

        subscriber.register_camera(
            camera_identifier,
            callback,
            on_unsupported,
            channel_token=channel_token,
            source_tokens=source_tokens,
            channel_index=channel_index,
        )
        subscriber.start()
        return subscriber

    def unsubscribe_motion_detector(self, camera_identifier: str) -> None:
        """Detach a camera from its shared PullPoint subscriber and stop if unused."""
        to_stop: list[HostPullPointSubscriber] = []
        with self._event_subscribers_lock:
            for key in list(self._event_subscribers):
                subscriber = self._event_subscribers[key]
                if subscriber.unregister_camera(camera_identifier):
                    to_stop.append(self._event_subscribers.pop(key))
        for subscriber in to_stop:
            subscriber.stop()

    def _setup_camera(self, camera: AbstractCamera) -> None:
        """Initialize ONVIF client and services for a single camera safely."""
        cameras_cfg = self._config.get(CONFIG_CAMERAS, {})
        if camera.identifier not in cameras_cfg:
            return

        with self._camera_lock:
            if (
                camera.identifier in self._onvif_clients
                or camera.identifier in self._pending_cameras
            ):
                LOGGER.debug(
                    "ONVIF already initialized or pending for camera %s; skipping",
                    camera.identifier,
                )
                return
            self._pending_cameras.add(camera.identifier)

        try:
            from onvif import ONVIFClient  # type: ignore[attr-defined]  # noqa: PLC0415

            LOGGER.debug(f"Processing ONVIF setup for camera {camera.identifier}")
            onvif_host, onvif_port, username, password, config, _ = (
                self._resolve_camera_connection(camera.identifier, camera)
            )
            LOGGER.debug(f"Initial ONVIF host for {camera.identifier}: {onvif_host}")

            if not onvif_host:
                LOGGER.warning(
                    "Skipping ONVIF setup for camera %s: missing host",
                    camera.identifier,
                )
                return

            try:
                onvif_client = self._get_or_create_client(
                    ONVIFClient,
                    onvif_host,
                    onvif_port,
                    username,
                    password,
                    config,
                )
                self._cameras[camera.identifier] = camera
                self._onvif_clients[camera.identifier] = onvif_client
                self._initialize_camera_services(camera, onvif_client, config)
            except Exception as err:  # pylint: disable=broad-exception-caught
                self._cameras.pop(camera.identifier, None)
                self._onvif_clients.pop(camera.identifier, None)
                camera.ptz_support = None
                LOGGER.warning(
                    "Failed to initialize ONVIF for camera %s (%s:%s): %s",
                    camera.identifier,
                    onvif_host,
                    onvif_port,
                    err,
                )
        finally:
            with self._camera_lock:
                self._pending_cameras.discard(camera.identifier)

    def _initialize_camera_services(
        self, camera: AbstractCamera, client: ONVIFClient, config: dict[str, Any]
    ):
        """
        Initialize ONVIF services for a camera.

        All services share the same ONVIFClient instance to avoid redundant connections.
        And will use asyncio to initialize services concurrently.
        """
        try:
            prev_loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            prev_loop = None

        from .device import Device  # noqa: PLC0415
        from .imaging import Imaging  # noqa: PLC0415
        from .media import Media  # noqa: PLC0415
        from .ptz import PTZ, PTZNotSupportedError  # noqa: PLC0415

        auto_config = config.get(CONFIG_ONVIF_AUTO_CONFIG, True)

        async def init_device():
            try:
                device_config = config.get(CONFIG_DEVICE, {})
                device_service = Device(
                    camera,
                    client,
                    device_config,
                    auto_config,
                )
                await device_service.initialize()
                self._device_services[camera.identifier] = device_service
                LOGGER.debug(f"Initialized Device service for {camera.identifier}")
            except Exception as error:  # pylint: disable=broad-exception-caught
                LOGGER.error(
                    f"Failed to initialize Device service for "
                    f"{camera.identifier}: {error}"
                )

        async def init_media():
            try:
                media_config = config.get(CONFIG_MEDIA, {})
                media_service = Media(
                    camera,
                    client,
                    media_config,
                    auto_config,
                )
                await media_service.initialize()
                self._media_services[camera.identifier] = media_service
                self._update_subscriber_tokens_for_camera(
                    camera.identifier, media_service
                )
                LOGGER.debug(f"Initialized Media service for {camera.identifier}")
            except Exception as error:  # pylint: disable=broad-exception-caught
                LOGGER.error(
                    f"Failed to initialize Media service for "
                    f"{camera.identifier}: {error}"
                )

        async def init_imaging():
            try:
                imaging_config = config.get(CONFIG_IMAGING, {})
                imaging_service = Imaging(
                    camera,
                    client,
                    imaging_config,
                    auto_config,
                    self._media_services.get(camera.identifier),
                )
                await imaging_service.initialize()
                self._imaging_services[camera.identifier] = imaging_service
                LOGGER.debug(f"Initialized Imaging service for {camera.identifier}")
            except Exception as error:  # pylint: disable=broad-exception-caught
                LOGGER.warning(
                    f"Failed to initialize Imaging service for "
                    f"{camera.identifier}: {error}"
                )

        async def init_ptz():
            try:
                ptz_config = config.get(CONFIG_PTZ, {})

                ptz_service = PTZ(
                    camera,
                    client,
                    ptz_config,
                    auto_config,
                    self._media_services.get(camera.identifier),
                )
                await ptz_service.initialize()
                self._ptz_services[camera.identifier] = ptz_service
                camera.ptz_support = (
                    COMPONENT
                    + ("+auto" if auto_config else "+manual")
                    + ("+zoom_only" if ptz_service.zoom_only else "")
                )
                LOGGER.debug(f"Initialized PTZ service for {camera.identifier}")
            except PTZNotSupportedError as error:
                camera.ptz_support = None
                LOGGER.debug(
                    f"Skipping PTZ service for non-PTZ camera {camera.identifier}: "
                    f"{error}"
                )
            except Exception as error:  # pylint: disable=broad-exception-caught
                camera.ptz_support = None
                LOGGER.error(
                    f"Failed to initialize PTZ service for {camera.identifier}: {error}"
                )

        async def initialize_services():
            await asyncio.gather(
                init_device(),
                init_media(),
            )

            await asyncio.gather(
                init_imaging(),
                init_ptz(),
            )

        def _run_services_loop() -> None:
            new_loop = asyncio.new_event_loop()
            asyncio.set_event_loop(new_loop)
            try:
                new_loop.run_until_complete(initialize_services())
            finally:
                new_loop.close()
                asyncio.set_event_loop(None)

        # If already inside a running event loop (e.g. during reload), execute on
        # a worker thread so asyncio.new_event_loop().run_until_complete() never fails.
        if prev_loop is not None:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                executor.submit(_run_services_loop).result()
            return

        _run_services_loop()
        asyncio.set_event_loop(prev_loop)

    # ONVIF Client accessor -> use this to access the ONVIF client in other components

    def get_onvif_client(self, camera_identifier: str) -> ONVIFClient | None:
        """Get the ONVIF client for a camera."""
        return self._onvif_clients.get(camera_identifier)

    # Service accessors -> use these to access ONVIF services in other components

    def get_device_service(self, camera_identifier: str) -> Device | None:
        """Get the Device service for a camera."""
        return self._device_services.get(camera_identifier)

    def get_media_service(self, camera_identifier: str) -> Media | None:
        """Get the Media service for a camera."""
        return self._media_services.get(camera_identifier)

    def get_imaging_service(self, camera_identifier: str) -> Imaging | None:
        """Get the Imaging service for a camera."""
        return self._imaging_services.get(camera_identifier)

    def get_ptz_service(self, camera_identifier: str) -> PTZ | None:
        """Get the PTZ service for a camera."""
        return self._ptz_services.get(camera_identifier)
