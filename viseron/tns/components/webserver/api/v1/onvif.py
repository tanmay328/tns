"""ONVIF discovery, profile probing, and bulk enablement API handler."""

from __future__ import annotations

import json
import logging
import threading
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from voluptuous.humanize import humanize_error

from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.auth import Role
from tns.const import CONFIG_PATH
from tns.helpers.onvif_discovery import (
    OnvifAuthError,
    OnvifConnectionError,
    OnvifDiscoveryError,
    collect_configured_camera_hosts,
    discover_onvif_devices,
    enable_onvif_for_existing_cameras,
    parse_discovery_subnets,
    parse_onvif_port,
    probe_onvif_profiles,
)
from tns.reload import reload_config

if TYPE_CHECKING:
    from collections.abc import Callable

LOGGER = logging.getLogger(__name__)

_MIN_TIMEOUT = 1.0
_MAX_DISCOVER_TIMEOUT = 15.0
_MAX_PROFILES_TIMEOUT = 30.0
_DEFAULT_DISCOVER_TIMEOUT = 4.0
_DEFAULT_PROFILES_TIMEOUT = 5.0
_CONFIG_WRITE_LOCK = threading.Lock()


def _timeout_validator(
    min_value: float, max_value: float
) -> Callable[[Any], float]:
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

        try:
            devices = await self.run_in_executor(
                lambda: discover_onvif_devices(
                    timeout=timeout,
                    interface=interface,
                    search=search,
                    **extra_kwargs,
                )
            )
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
