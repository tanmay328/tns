"""ONVIF discovery, profile probing, and bulk enablement API handler."""

from __future__ import annotations

import json
import logging
import os
import threading
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Literal

import voluptuous as vol
from voluptuous.humanize import humanize_error

from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.auth import Role
from tns.const import CONFIG_DIR, CONFIG_PATH
from tns.helpers.camera_control import apply_short_gop_native, detect_topology
from tns.helpers.onvif_discovery import (
    OnvifAuthError,
    OnvifConnectionError,
    OnvifDiscoveryError,
    collect_configured_camera_hosts,
    discover_onvif_devices,
    load_remembered_discovery_subnets,
    enable_onvif_for_existing_cameras,
    find_rtsp_only_hosts,
    parse_discovery_subnets,
    remember_discovery_subnets,
    parse_onvif_port,
    probe_onvif_profiles,
)
from tns.helpers.onvif_encoder import (
    apply_onvif_encoder_updates,
    get_onvif_encoder_configs,
    optimize_onvif_substreams,
    resolve_device_credentials_from_config,
)
from tns.reload import reload_config

if TYPE_CHECKING:
    from collections.abc import Callable

LOGGER = logging.getLogger(__name__)

_MIN_TIMEOUT = 1.0
_MAX_DISCOVER_TIMEOUT = 15.0
_MAX_PROFILES_TIMEOUT = 30.0
_DEFAULT_DISCOVER_TIMEOUT = 4.0
_DISCOVERY_SUBNETS_PATH = os.path.join(CONFIG_DIR, "onvif_discovery_subnets.json")
_DEFAULT_PROFILES_TIMEOUT = 5.0
_CONFIG_WRITE_LOCK = threading.Lock()


def _timeout_validator(min_value: float, max_value: float) -> Callable[[Any], float]:
    """Build a Voluptuous validator for float/int timeouts."""

    def _validate(value: Any) -> float:
        if isinstance(value, bool):
            raise vol.Invalid("Timeout must be a number")
        try:
            numeric = float(value)
        except (TypeError, ValueError) as err:
            raise vol.Invalid("Timeout must be a number") from err
        if numeric < min_value or numeric > max_value:
            raise vol.Invalid(
                f"Timeout must be between {min_value:g} and {max_value:g} seconds"
            )
        return numeric

    return _validate


DISCOVER_ONVIF_SCHEMA = vol.Schema(
    {
        vol.Optional("timeout", default=_DEFAULT_DISCOVER_TIMEOUT): _timeout_validator(
            _MIN_TIMEOUT, _MAX_DISCOVER_TIMEOUT
        ),
        vol.Optional("search"): vol.Maybe(str),
        vol.Optional("interface"): vol.Maybe(str),
        vol.Optional("subnets"): vol.Maybe(vol.Any([str], str)),
        vol.Optional("hint_hosts"): vol.Maybe(vol.Any([str], str)),
        # Also list hosts with an open RTSP port that did not answer ONVIF.
        vol.Optional("include_rtsp_hosts", default=False): bool,
    }
)

ONVIF_PROFILES_SCHEMA = vol.Schema(
    {
        vol.Required("host"): vol.All(str, str.strip, vol.Length(min=1, max=255)),
        vol.Optional("port", default="auto"): vol.Any(int, str, None),
        vol.Optional("username", default=""): vol.Maybe(str),
        vol.Optional("password", default=""): vol.Maybe(str),
        vol.Optional("use_https", default=False): bool,
        vol.Optional("timeout", default=_DEFAULT_PROFILES_TIMEOUT): _timeout_validator(
            _MIN_TIMEOUT, _MAX_PROFILES_TIMEOUT
        ),
    }
)

ENABLE_ALL_ONVIF_SCHEMA = vol.Schema(
    {
        vol.Optional("probe_ports", default=True): bool,
    }
)

ONVIF_ENCODERS_GET_SCHEMA = vol.Schema(
    {
        vol.Required("host"): vol.All(str, str.strip, vol.Length(min=1, max=255)),
        vol.Optional("port", default="auto"): vol.Any(int, str, None),
        vol.Optional("username", default=""): vol.Maybe(str),
        vol.Optional("password", default=""): vol.Maybe(str),
        vol.Optional("use_https"): vol.Maybe(bool),
        vol.Optional("include_options", default=True): bool,
        vol.Optional("timeout", default=10.0): _timeout_validator(
            _MIN_TIMEOUT, _MAX_PROFILES_TIMEOUT
        ),
    }
)

ONVIF_ENCODER_UPDATE_ITEM_SCHEMA = vol.Schema(
    {
        vol.Required("encoder_token"): vol.All(
            str, str.strip, vol.Length(min=1, max=128)
        ),
        vol.Optional("gov_length"): vol.Maybe(vol.All(int, vol.Range(min=1, max=1000))),
        vol.Optional("bitrate_kbps"): vol.Maybe(
            vol.All(int, vol.Range(min=16, max=65536))
        ),
        vol.Optional("fps"): vol.Maybe(vol.All(int, vol.Range(min=1, max=120))),
        vol.Optional("width"): vol.Maybe(vol.All(int, vol.Range(min=64, max=7680))),
        vol.Optional("height"): vol.Maybe(vol.All(int, vol.Range(min=64, max=4320))),
    }
)

ONVIF_ENCODERS_UPDATE_SCHEMA = vol.Schema(
    {
        vol.Required("host"): vol.All(str, str.strip, vol.Length(min=1, max=255)),
        vol.Optional("port", default="auto"): vol.Any(int, str, None),
        vol.Optional("username", default=""): vol.Maybe(str),
        vol.Optional("password", default=""): vol.Maybe(str),
        vol.Optional("use_https"): vol.Maybe(bool),
        vol.Optional("timeout", default=15.0): _timeout_validator(
            _MIN_TIMEOUT, _MAX_PROFILES_TIMEOUT
        ),
        vol.Required("updates"): vol.All(
            [ONVIF_ENCODER_UPDATE_ITEM_SCHEMA], vol.Length(min=1, max=128)
        ),
    }
)

ONVIF_OPTIMIZE_SUBSTREAMS_SCHEMA = vol.Schema(
    {
        vol.Required("host"): vol.All(str, str.strip, vol.Length(min=1, max=255)),
        vol.Optional("port", default="auto"): vol.Any(int, str, None),
        vol.Optional("username", default=""): vol.Maybe(str),
        vol.Optional("password", default=""): vol.Maybe(str),
        vol.Optional("use_https"): vol.Maybe(bool),
        vol.Optional("timeout", default=15.0): _timeout_validator(
            _MIN_TIMEOUT, _MAX_PROFILES_TIMEOUT
        ),
        vol.Optional("target_gop_seconds", default=1.0): _timeout_validator(0.5, 5.0),
        vol.Optional("max_bitrate_kbps", default=384): vol.All(
            int, vol.Range(min=64, max=4096)
        ),
        vol.Optional("max_width", default=720): vol.All(
            int, vol.Range(min=176, max=1920)
        ),
        vol.Optional("encoder_tokens"): vol.Maybe([str]),
    }
)

NATIVE_OPTIMIZE_SUBSTREAMS_SCHEMA = vol.Schema(
    {
        vol.Required("host"): vol.All(str, str.strip, vol.Length(min=1, max=255)),
        # Omit to cover every channel the device reports.
        vol.Optional("channels"): vol.Maybe(
            vol.All(
                [vol.All(int, vol.Range(min=1, max=1024))],
                vol.Length(min=1, max=1024),
            )
        ),
        # Native vendor APIs live on the device HTTP port, not RTSP/ONVIF.
        vol.Optional("http_port", default=80): vol.All(
            int, vol.Range(min=1, max=65535)
        ),
        vol.Optional("username", default=""): vol.Maybe(str),
        vol.Optional("password", default=""): vol.Maybe(str),
        vol.Optional("use_https"): vol.Maybe(bool),
        vol.Optional("brand"): vol.Maybe(str),
        vol.Optional("timeout", default=8.0): _timeout_validator(
            _MIN_TIMEOUT, _MAX_PROFILES_TIMEOUT
        ),
        vol.Optional("target_gop_seconds", default=1.0): _timeout_validator(0.5, 5.0),
        vol.Optional("include_bitrate", default=False): bool,
        vol.Optional("max_bitrate_kbps", default=384): vol.All(
            int, vol.Range(min=64, max=4096)
        ),
    }
)


class OnvifAPIHandler(BaseAPIHandler):
    """Handler for ONVIF LAN discovery, profile probing, and bulk enablement."""

    routes = [
        {
            "path_pattern": r"/onvif/discover",
            "supported_methods": ["POST"],
            "method": "discover",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/onvif/profiles",
            "supported_methods": ["POST"],
            "method": "get_profiles",
            "requires_role": [Role.ADMIN],
            "json_body_schema": ONVIF_PROFILES_SCHEMA,
        },
        {
            "path_pattern": r"/onvif/enable-all",
            "supported_methods": ["POST"],
            "method": "enable_all",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/onvif/devices",
            "supported_methods": ["GET"],
            "method": "list_devices",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/onvif/encoders",
            "supported_methods": ["POST"],
            "method": "get_encoders",
            "requires_role": [Role.ADMIN],
            "json_body_schema": ONVIF_ENCODERS_GET_SCHEMA,
        },
        {
            "path_pattern": r"/onvif/encoders/update",
            "supported_methods": ["POST"],
            "method": "update_encoders",
            "requires_role": [Role.ADMIN],
            "json_body_schema": ONVIF_ENCODERS_UPDATE_SCHEMA,
        },
        {
            "path_pattern": r"/onvif/encoders/optimize-substreams",
            "supported_methods": ["POST"],
            "method": "optimize_substreams",
            "requires_role": [Role.ADMIN],
            "json_body_schema": ONVIF_OPTIMIZE_SUBSTREAMS_SCHEMA,
        },
        {
            "path_pattern": r"/onvif/encoders/optimize-substreams-native",
            "supported_methods": ["POST"],
            "method": "optimize_substreams_native",
            "requires_role": [Role.ADMIN],
            "json_body_schema": NATIVE_OPTIMIZE_SUBSTREAMS_SCHEMA,
        },
    ]

    def _parse_optional_json_body(
        self, schema: vol.Schema
    ) -> tuple[bool, dict[str, Any], str | None]:
        """Parse and validate an optional JSON body, treating empty body as {}."""
        raw_body = (self.request.body or b"").strip()
        if not raw_body:
            parsed: Any = {}
        else:
            try:
                parsed = json.loads(raw_body)
            except json.JSONDecodeError:
                return (
                    False,
                    {},
                    f"Invalid JSON in body: {raw_body.decode(errors='replace')}",
                )
            if parsed is None:
                parsed = {}

        if not isinstance(parsed, dict):
            return False, {}, "Invalid JSON body: expected a JSON object"

        try:
            validated = schema(parsed)
        except vol.Invalid as err:
            return False, {}, f"Invalid body: {humanize_error(parsed, err)}"
        return True, validated, None

    async def _send_error_payload(
        self,
        status: HTTPStatus,
        error_code: str,
        message: str,
    ) -> None:
        """Send a structured JSON error payload without exposing secrets."""
        await self.response_success(
            status=status,
            response={
                "status": int(status),
                "error": error_code,
                "message": message,
            },
        )

    async def discover(self) -> None:
        """Discover ONVIF devices via multicast WS-Discovery and subnet scan."""
        ok, body, reason = self._parse_optional_json_body(DISCOVER_ONVIF_SCHEMA)
        if not ok:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=reason or "Invalid body")
            return

        timeout = float(body.get("timeout", _DEFAULT_DISCOVER_TIMEOUT))
        search = (body.get("search") or "").strip() or None
        interface = (body.get("interface") or "").strip() or None
        raw_subnets = body.get("subnets")
        raw_hint_hosts = body.get("hint_hosts")

        if raw_subnets is not None:
            try:
                parse_discovery_subnets(raw_subnets)
            except ValueError as error:
                self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
                return

        merged_hints: list[str] = []
        if raw_hint_hosts:
            raw_list = (
                [raw_hint_hosts]
                if isinstance(raw_hint_hosts, str)
                else list(raw_hint_hosts)
            )
            for item in raw_list:
                cleaned = str(item or "").strip()
                if cleaned and cleaned not in merged_hints:
                    merged_hints.append(cleaned)
        for cfg_host in collect_configured_camera_hosts(CONFIG_PATH):
            if cfg_host not in merged_hints:
                merged_hints.append(cfg_host)

        extra_kwargs: dict[str, Any] = {}
        if raw_subnets:
            extra_kwargs["subnets"] = raw_subnets
        if merged_hints:
            extra_kwargs["hint_hosts"] = merged_hints
        include_rtsp_hosts = bool(body.get("include_rtsp_hosts"))
        scanned: list[str] = []
        if include_rtsp_hosts:
            extra_kwargs["scanned_subnets_out"] = scanned

        def _discover() -> list[dict[str, Any]]:
            if not raw_subnets:
                known = load_remembered_discovery_subnets(_DISCOVERY_SUBNETS_PATH)
                if known:
                    extra_kwargs["known_subnets"] = known
            found = discover_onvif_devices(
                timeout=timeout,
                interface=interface,
                search=search,
                **extra_kwargs,
            )
            remember_discovery_subnets(
                _DISCOVERY_SUBNETS_PATH,
                [str(dev.get("host") or "") for dev in found],
            )
            if include_rtsp_hosts and scanned:
                found = found + find_rtsp_only_hosts(
                    scanned, {str(dev["host"]) for dev in found}
                )
            return found

        try:
            devices = await self.run_in_executor(_discover)
        except ValueError as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except OnvifDiscoveryError as error:
            LOGGER.warning("ONVIF discovery unavailable or failed: %s", error)
            await self._send_error_payload(
                HTTPStatus.BAD_GATEWAY,
                "onvif_discovery_failed",
                str(error),
            )
            return
        except OSError as error:
            LOGGER.warning("ONVIF discovery network error: %s", error)
            await self._send_error_payload(
                HTTPStatus.BAD_GATEWAY,
                "onvif_discovery_failed",
                f"ONVIF network discovery failed: {error}",
            )
            return

        await self.response_success(
            response={"devices": devices, "count": len(devices)}
        )

    async def get_profiles(self) -> None:
        """Probe ONVIF Media profiles and RTSP stream paths for a device."""
        body = self.json_body
        host = body["host"]
        raw_port = body.get("port", "auto")

        try:
            parsed_port = parse_onvif_port(raw_port)
        except (ValueError, TypeError) as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return

        port_arg: int | str = parsed_port if parsed_port is not None else "auto"
        username = (body.get("username") or "").strip()
        password = body.get("password") or ""
        use_https = bool(body.get("use_https", False))
        timeout = float(body.get("timeout", _DEFAULT_PROFILES_TIMEOUT))

        try:
            payload = await self.run_in_executor(
                lambda: probe_onvif_profiles(
                    host=host,
                    port=port_arg,
                    username=username,
                    password=password,
                    use_https=use_https,
                    timeout=timeout,
                )
            )
        except OnvifAuthError:
            await self._send_error_payload(
                HTTPStatus.UNAUTHORIZED,
                "onvif_auth_failed",
                "ONVIF authentication failed. Verify the ONVIF username and password.",
            )
            return
        except OnvifConnectionError as error:
            await self._send_error_payload(
                HTTPStatus.BAD_GATEWAY,
                "onvif_connection_failed",
                str(error),
            )
            return
        except OnvifDiscoveryError as error:
            await self._send_error_payload(
                HTTPStatus.BAD_GATEWAY,
                "onvif_discovery_failed",
                str(error),
            )
            return

        await self.response_success(response=payload)

    async def enable_all(self) -> None:
        """Enable ONVIF in config.yaml for all configured cameras lacking it."""
        ok, body, reason = self._parse_optional_json_body(ENABLE_ALL_ONVIF_SCHEMA)
        if not ok:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=reason or "Invalid body")
            return

        probe_ports = bool(body.get("probe_ports", True))

        def _enable_all_locked() -> dict[str, Any]:
            with _CONFIG_WRITE_LOCK:
                return enable_onvif_for_existing_cameras(
                    CONFIG_PATH, probe_ports=probe_ports
                )

        try:
            result = await self.run_in_executor(_enable_all_locked)
        except OSError as error:
            LOGGER.error(
                "Failed enabling ONVIF in config.yaml: %s", error, exc_info=True
            )
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed updating ONVIF configuration",
            )
            return

        reloaded = False
        if result["added"]:
            try:
                reload_result = await self.run_in_executor(reload_config, self._vis)
                reloaded = getattr(reload_result, "success", True) is not False
            except Exception as error:  # pylint: disable=broad-except
                LOGGER.warning(
                    "ONVIF enabled in config, but config reload failed: %s", error
                )

        await self.response_success(
            response={
                "added": result["added"],
                "skipped": result["skipped"],
                "failed": result["failed"],
                "total_configured": result["total_configured"],
                "reloaded": reloaded,
            }
        )

    def _resolve_encoder_connection_args(
        self, body: dict[str, Any], login: Literal["device", "onvif"] = "onvif"
    ) -> tuple[str, int | str, str, str, bool]:
        """Resolve host/port/credentials from request body or config.yaml."""
        host = str(body["host"]).strip()
        raw_port = body.get("port", "auto")
        parsed_port = parse_onvif_port(raw_port)

        username = (body.get("username") or "").strip()
        password = body.get("password") or ""
        use_https_arg = body.get("use_https")

        cfg_user, cfg_pass, cfg_port, cfg_https = (
            resolve_device_credentials_from_config(
                CONFIG_PATH, host, target_port=parsed_port, login=login
            )
        )
        if not username and not password:
            username = cfg_user
            password = cfg_pass
        if parsed_port is None and cfg_port is not None:
            parsed_port = cfg_port
        use_https = bool(cfg_https if use_https_arg is None else use_https_arg)
        port_arg: int | str = parsed_port if parsed_port is not None else "auto"
        return host, port_arg, username, password, use_https

    async def list_devices(self) -> None:
        """Return configured devices grouped by host, each tagged with its role.

        ``role`` is ``nvr`` for a host serving several channels and
        ``standalone`` for a lone camera (topology auto-detect).
        """
        devices = await self.run_in_executor(detect_topology, CONFIG_PATH)
        await self.response_success(
            response={"devices": devices, "count": len(devices)}
        )

    async def get_encoders(self) -> None:
        """Inspect ONVIF Media video encoder settings and ranges for a device."""
        body = self.json_body
        try:
            host, port_arg, username, password, use_https = await self.run_in_executor(
                self._resolve_encoder_connection_args, body
            )
        except (ValueError, TypeError) as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return

        include_options = bool(body.get("include_options", True))
        timeout = float(body.get("timeout", 10.0))

        try:
            payload = await self.run_in_executor(
                lambda: get_onvif_encoder_configs(
                    host=host,
                    port=port_arg,
                    username=username,
                    password=password,
                    use_https=use_https,
                    timeout=timeout,
                    include_options=include_options,
                )
            )
        except OnvifAuthError:
            await self._send_error_payload(
                HTTPStatus.UNAUTHORIZED,
                "onvif_auth_failed",
                "ONVIF authentication failed. Verify the ONVIF username and password.",
            )
            return
        except OnvifConnectionError as error:
            await self._send_error_payload(
                HTTPStatus.BAD_GATEWAY,
                "onvif_connection_failed",
                str(error),
            )
            return
        except OnvifDiscoveryError as error:
            await self._send_error_payload(
                HTTPStatus.BAD_GATEWAY,
                "onvif_encoder_failed",
                str(error),
            )
            return

        await self.response_success(response=payload)

    async def update_encoders(self) -> None:
        """Apply explicit ONVIF SetVideoEncoderConfiguration updates."""
        body = self.json_body
        try:
            host, port_arg, username, password, use_https = await self.run_in_executor(
                self._resolve_encoder_connection_args, body
            )
        except (ValueError, TypeError) as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return

        updates = list(body.get("updates") or [])
        timeout = float(body.get("timeout", 15.0))

        try:
            payload = await self.run_in_executor(
                lambda: apply_onvif_encoder_updates(
                    host=host,
                    updates=updates,
                    port=port_arg,
                    username=username,
                    password=password,
                    use_https=use_https,
                    timeout=timeout,
                )
            )
        except OnvifAuthError:
            await self._send_error_payload(
                HTTPStatus.UNAUTHORIZED,
                "onvif_auth_failed",
                "ONVIF authentication failed. Verify the ONVIF username and password.",
            )
            return
        except OnvifConnectionError as error:
            await self._send_error_payload(
                HTTPStatus.BAD_GATEWAY,
                "onvif_connection_failed",
                str(error),
            )
            return
        except OnvifDiscoveryError as error:
            await self._send_error_payload(
                HTTPStatus.BAD_GATEWAY,
                "onvif_encoder_failed",
                str(error),
            )
            return

        await self.response_success(response=payload)

    async def optimize_substreams(self) -> None:
        """One-click optimize ONVIF substreams for fast multi-camera Live View."""
        body = self.json_body
        try:
            host, port_arg, username, password, use_https = await self.run_in_executor(
                self._resolve_encoder_connection_args, body
            )
        except (ValueError, TypeError) as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return

        timeout = float(body.get("timeout", 15.0))
        target_gop_seconds = float(body.get("target_gop_seconds", 1.0))
        max_bitrate_kbps = int(body.get("max_bitrate_kbps", 384))
        max_width = int(body.get("max_width", 720))
        encoder_tokens = body.get("encoder_tokens")

        try:
            payload = await self.run_in_executor(
                lambda: optimize_onvif_substreams(
                    host=host,
                    port=port_arg,
                    username=username,
                    password=password,
                    use_https=use_https,
                    timeout=timeout,
                    target_gop_seconds=target_gop_seconds,
                    max_bitrate_kbps=max_bitrate_kbps,
                    max_width=max_width,
                    encoder_tokens=encoder_tokens,
                )
            )
        except OnvifAuthError:
            await self._send_error_payload(
                HTTPStatus.UNAUTHORIZED,
                "onvif_auth_failed",
                "ONVIF authentication failed. Verify the ONVIF username and password.",
            )
            return
        except OnvifConnectionError as error:
            await self._send_error_payload(
                HTTPStatus.BAD_GATEWAY,
                "onvif_connection_failed",
                str(error),
            )
            return
        except OnvifDiscoveryError as error:
            await self._send_error_payload(
                HTTPStatus.BAD_GATEWAY,
                "onvif_encoder_failed",
                str(error),
            )
            return

        await self.response_success(response=payload)

    async def optimize_substreams_native(self) -> None:
        """Set a short substream GOP through the device's native vendor API.

        For NVRs whose ONVIF encoder surface is read-only. Reuses the username
        and password already stored for the device; nothing new is asked of the
        operator. Unsupported devices get ``supported: false`` plus the one-time
        menu guidance instead of an error.
        """
        body = self.json_body
        try:
            # Vendor HTTP APIs need the device's own login, not an ONVIF user.
            host, _port, username, password, use_https = await self.run_in_executor(
                self._resolve_encoder_connection_args, body, "device"
            )
        except (ValueError, TypeError) as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return

        try:
            payload = await self.run_in_executor(
                lambda: apply_short_gop_native(
                    host=host,
                    channels=body.get("channels"),
                    username=username,
                    password=password,
                    http_port=int(body.get("http_port", 80)),
                    use_https=use_https,
                    brand=body.get("brand"),
                    target_gop_seconds=float(body.get("target_gop_seconds", 1.0)),
                    include_bitrate=bool(body.get("include_bitrate", False)),
                    max_bitrate_kbps=int(body.get("max_bitrate_kbps", 384)),
                    timeout=float(body.get("timeout", 8.0)),
                )
            )
        except Exception as error:  # noqa: BLE001 - never 500 on a device fault
            LOGGER.warning("Native substream optimize failed for %s: %s", host, error)
            await self._send_error_payload(
                HTTPStatus.BAD_GATEWAY,
                "native_control_failed",
                str(error),
            )
            return

        await self.response_success(response=payload)
