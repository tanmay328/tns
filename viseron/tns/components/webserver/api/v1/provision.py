"""Camera administration API: first password, password, address and clock.

Every write runs as a background job, because a camera can take minutes to
restart. A change is saved to the config as soon as that camera confirmed it, so
a crash halfway never leaves TNS with outdated logins.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from dataclasses import asdict
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

import voluptuous as vol

from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.api.v1.cameras import (
    _apply_camera_credentials,
    _load_config,
    refresh_saved_streams,
)
from tns.components.webserver.api.v1.direct import (
    _CONFIG_WRITE_LOCK,
    _camera_map,
    _node,
)
from tns.components.webserver.auth import Role
from tns.const import CONFIG_PATH
from tns.helpers.camera_control import NetworkSettings, usable_ipv4
from tns.helpers.camera_provisioning import (
    CameraDevice,
    ProvisionError,
    activate_camera,
    change_address,
    change_password,
    confirm_moved,
    match_device,
    network_problem,
    password_problem,
    scan_cameras,
    sync_clock,
)
from tns.helpers.camera_sources import (
    load_camera_sources,
    resolve_camera_source_types,
)
from tns.helpers.item_jobs import ItemJobs, JobBusyError
from tns.helpers.nvr_presets import MAX_BULK_CAMERAS
from tns.helpers.onvif_discovery import _atomic_write_yaml
from tns.helpers.onvif_encoder import _load_secrets_map, _resolve_secret_value
from tns.reload import reload_config

if TYPE_CHECKING:
    from collections.abc import Callable

    from tns import TNS

LOGGER = logging.getLogger(__name__)

JOBS = ItemJobs()

_DEFAULT_RTSP_PORT = 554
_MIN_PREFIX = 8
_MAX_PREFIX = 30


def _ipv4(value: Any) -> str:
    address = usable_ipv4(value)
    if address is None:
        raise vol.Invalid("Enter a valid IPv4 address")
    return address


def _optional_ipv4(value: Any) -> str:
    return "" if value in (None, "") else _ipv4(value)


_IDENTIFIER = vol.Match(r"^[A-Za-z0-9_]{1,64}$")
_IDENTIFIERS = vol.All([_IDENTIFIER], vol.Length(min=1, max=MAX_BULK_CAMERAS))
_PORT = vol.All(vol.Coerce(int), vol.Range(min=1, max=65535))
_SERVER = vol.All(str, str.strip, vol.Match(r"^[A-Za-z0-9.\-]{1,253}$"))

ACTIVATE_SCHEMA = vol.Schema(
    {
        vol.Required("cameras"): vol.All(
            [
                vol.Schema(
                    {
                        vol.Required("host"): _ipv4,
                        vol.Optional("name", default=""): vol.All(
                            str, vol.Length(max=128)
                        ),
                        vol.Optional("brand", default=""): vol.All(
                            str, vol.Length(max=32)
                        ),
                        vol.Optional("http_port", default=80): _PORT,
                    }
                )
            ],
            vol.Length(min=1, max=MAX_BULK_CAMERAS),
        ),
        vol.Required("password"): str,
    }
)

PASSWORD_SCHEMA = vol.Schema(
    {
        vol.Required("identifiers"): _IDENTIFIERS,
        vol.Required("new_password"): str,
    }
)

NETWORK_SCHEMA = vol.Schema(
    {
        vol.Required("cameras"): vol.All(
            [vol.Schema({vol.Required("identifier"): _IDENTIFIER, "ip": _ipv4})],
            vol.Length(min=1, max=MAX_BULK_CAMERAS),
        ),
        vol.Required("prefix"): vol.All(
            vol.Coerce(int), vol.Range(min=_MIN_PREFIX, max=_MAX_PREFIX)
        ),
        vol.Required("gateway"): _ipv4,
        vol.Optional("dns", default=""): _optional_ipv4,
        vol.Optional("allow_other_network", default=False): bool,
    }
)

TIME_SCHEMA = vol.Schema(
    {
        vol.Required("identifiers"): _IDENTIFIERS,
        # Without a server the cameras take this computer's time once.
        vol.Optional("ntp_server"): vol.Maybe(_SERVER),
        vol.Optional("set_timezone", default=True): bool,
    }
)

ADOPT_SCHEMA = vol.Schema(
    {
        vol.Required("cameras"): vol.All(
            [vol.Schema({vol.Required("identifier"): _IDENTIFIER, "host": _ipv4})],
            vol.Length(min=1, max=MAX_BULK_CAMERAS),
        ),
    }
)


def _is_same_host(camera: Any, host: str) -> bool:
    return (
        isinstance(camera, dict)
        and str(camera.get("host") or "").strip().lower() == host
    )


def _direct_cameras(config_path: str, vis: TNS | None) -> dict[str, dict[str, Any]]:
    """Return configured cameras that are not behind a recorder."""
    _, data = _load_config(config_path)
    cameras = {
        str(cam_id): cam
        for cam_id, cam in _camera_map(data).items()
        if isinstance(cam, dict)
    }
    types = resolve_camera_source_types(
        vis,
        {
            cam_id: {
                "name": str(cam.get("name") or ""),
                "host": str(cam.get("host") or ""),
            }
            for cam_id, cam in cameras.items()
        },
    )
    return {
        cam_id: cam for cam_id, cam in cameras.items() if types.get(cam_id) == "camera"
    }


def _load_device(config_path: str, vis: TNS | None, identifier: str) -> CameraDevice:
    """Collect everything needed to log in to one configured camera."""
    camera = _direct_cameras(config_path, vis).get(identifier)
    if camera is None:
        raise ProvisionError(
            "Only cameras connected directly can be changed here. "
            "Change a recorder's channels on the recorder"
        )
    if camera.get("stream_format", "rtsp") != "rtsp":
        raise ProvisionError("Only RTSP cameras can be changed here")
    _, data = _load_config(config_path)
    secrets = _load_secrets_map(config_path)
    entry = _node(data, ("onvif", "cameras")) or {}
    onvif_entry = entry.get(identifier)
    onvif_config = onvif_entry if isinstance(onvif_entry, dict) else {}
    device = (load_camera_sources(vis).get(identifier) or {}).get("device") or {}
    return CameraDevice(
        host=str(camera.get("host") or "").strip(),
        port=int(camera.get("port") or _DEFAULT_RTSP_PORT),
        path=str(camera.get("path") or ""),
        username=_resolve_secret_value(camera.get("username"), secrets),
        password=_resolve_secret_value(camera.get("password"), secrets),
        brand=str(device.get("manufacturer") or ""),
        mac=device.get("mac"),
        onvif_enabled=identifier in entry,
        onvif_port=onvif_config.get("port") or "auto",
        onvif_username=_resolve_secret_value(onvif_config.get("username"), secrets),
        onvif_password=_resolve_secret_value(onvif_config.get("password"), secrets),
        onvif_https=bool(onvif_config.get("use_https", False)),
    )


def _save_connection(
    config_path: str,
    vis: TNS,
    device: CameraDevice,
    *,
    host: str | None = None,
    password: str | None = None,
    onvif_changed: bool = False,
) -> None:
    """Save a confirmed change for every TNS camera that uses this device."""
    payload = {
        key: value
        for key, value in (("host", host), ("password", password))
        if value is not None
    }
    results: list[dict[str, Any]] = []
    try:
        with _CONFIG_WRITE_LOCK:
            yaml_rt, data = _load_config(config_path)
            onvif_cameras = _node(data, ("onvif", "cameras")) or {}
            for cam_id, camera in _camera_map(data).items():
                if not _is_same_host(camera, device.host.lower()):
                    continue
                results.append(_apply_camera_credentials(data, str(cam_id), payload))
                entry = onvif_cameras.get(cam_id)
                if (
                    password is not None
                    and onvif_changed
                    and isinstance(entry, dict)
                    and entry.get("password") is not None
                ):
                    entry["password"] = password
            _atomic_write_yaml(yaml_rt, data, config_path)
    except OSError as error:
        LOGGER.error("Camera changed but config not saved: %s", error)
        raise ProvisionError(
            "The camera was changed, but TNS could not save it. "
            "Enter the new value in Edit connection"
        ) from error
    try:
        refresh_saved_streams(vis, results)
    except Exception as error:  # pylint: disable=broad-except
        LOGGER.warning("Camera saved, but go2rtc update failed: %s", error)
    # Reload now, not after the batch: until then TNS keeps retrying the old
    # login, and cameras lock an account after a few wrong ones.
    try:
        reload_config(vis)
    except Exception as error:  # pylint: disable=broad-except
        LOGGER.warning("Camera saved, but config reload failed: %s", error)


def _device_items(config_path: str, identifiers: list[str]) -> list[dict[str, Any]]:
    """Build one job item per physical device, not per TNS camera."""
    _, data = _load_config(config_path)
    cameras = _camera_map(data)
    items: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for identifier in dict.fromkeys(identifiers):
        camera = cameras.get(identifier)
        if not isinstance(camera, dict):
            continue
        host = str(camera.get("host") or "").strip()
        items.setdefault(
            host.lower() or identifier,
            {
                "key": identifier,
                "name": str(camera.get("name") or identifier),
                "host": host,
            },
        )
    return list(items.values())


def _find_moved(config_path: str, vis: TNS | None) -> dict[str, Any]:
    """Look for known cameras that now answer at another address."""
    cameras = _direct_cameras(config_path, vis)
    stored = load_camera_sources(vis)
    scanned = scan_cameras()
    moved = []
    for cam_id, camera in cameras.items():
        host = str(camera.get("host") or "").strip()
        found = match_device((stored.get(cam_id) or {}).get("device") or {}, scanned)
        if found is not None and found.host != host:
            moved.append(
                {
                    "identifier": cam_id,
                    "name": str(camera.get("name") or cam_id),
                    "old_host": host,
                    "new_host": found.host,
                    "model": found.model,
                }
            )
    return {
        "moved": moved,
        "unidentified": [
            str(camera.get("name") or cam_id)
            for cam_id, camera in cameras.items()
            if not (stored.get(cam_id) or {}).get("device")
        ],
    }


class ProvisionAPIHandler(BaseAPIHandler):
    """Handler for setting up and administering directly connected cameras."""

    routes = [
        {
            "path_pattern": r"/provision/scan",
            "supported_methods": ["POST"],
            "method": "post_scan_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/provision/find-moved",
            "supported_methods": ["POST"],
            "method": "post_find_moved_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/provision/activate",
            "supported_methods": ["POST"],
            "method": "post_activate_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": ACTIVATE_SCHEMA,
        },
        {
            "path_pattern": r"/provision/password",
            "supported_methods": ["POST"],
            "method": "post_password_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": PASSWORD_SCHEMA,
        },
        {
            "path_pattern": r"/provision/network",
            "supported_methods": ["POST"],
            "method": "post_network_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": NETWORK_SCHEMA,
        },
        {
            "path_pattern": r"/provision/time",
            "supported_methods": ["POST"],
            "method": "post_time_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": TIME_SCHEMA,
        },
        {
            "path_pattern": r"/provision/adopt",
            "supported_methods": ["POST"],
            "method": "post_adopt_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": ADOPT_SCHEMA,
        },
        {
            "path_pattern": r"/provision/jobs/(?P<job_id>[a-f0-9]{32})",
            "supported_methods": ["GET"],
            "method": "get_job_endpoint",
            "requires_role": [Role.ADMIN],
        },
    ]

    async def _start_job(
        self,
        kind: str,
        items: list[dict[str, Any]],
        work: Callable[[dict[str, Any]], str],
    ) -> None:
        if not items:
            self.response_error(
                HTTPStatus.NOT_FOUND, reason="These cameras are not configured"
            )
            return
        try:
            job_id = JOBS.start(kind, items, work)
        except JobBusyError:
            self.response_error(
                HTTPStatus.CONFLICT,
                reason="Another camera task is still running. Try again when it ends",
            )
            return
        await self.response_success(
            status=HTTPStatus.ACCEPTED, response={"job_id": job_id}
        )

    def _password_accepted(self, password: str) -> bool:
        if problem := password_problem(password):
            self.response_error(HTTPStatus.BAD_REQUEST, reason=problem)
            return False
        return True

    async def get_job_endpoint(self, job_id: str) -> None:
        """Return the progress of a job."""
        job = JOBS.get(job_id)
        if job is None:
            self.response_error(HTTPStatus.NOT_FOUND, reason="Unknown task")
            return
        await self.response_success(response=job)

    async def post_scan_endpoint(self) -> None:
        """List cameras on the network, including ones without a password."""
        cameras = await self.run_in_executor(scan_cameras)
        await self.response_success(
            response={"cameras": [asdict(camera) for camera in cameras]}
        )

    async def post_find_moved_endpoint(self) -> None:
        """List known cameras that answer at a different address."""
        result = await self.run_in_executor(_find_moved, CONFIG_PATH, self._vis)
        await self.response_success(response=result)

    async def post_activate_endpoint(self) -> None:
        """Set the first password on new cameras."""
        password = self.json_body["password"]
        if not self._password_accepted(password):
            return
        cameras = {cam["host"]: cam for cam in self.json_body["cameras"]}

        def _work(item: dict[str, Any]) -> str:
            camera = cameras[item["host"]]
            return activate_camera(
                camera["host"], camera["brand"], password, camera["http_port"]
            )

        await self._start_job(
            "activate",
            [
                {"key": host, "name": cam["name"] or host, "host": host}
                for host, cam in cameras.items()
            ],
            _work,
        )

    async def post_password_endpoint(self) -> None:
        """Change the password on cameras and in TNS."""
        vis = self._vis
        new_password = self.json_body["new_password"]
        if not self._password_accepted(new_password):
            return

        def _work(item: dict[str, Any]) -> str:
            device = _load_device(CONFIG_PATH, vis, item["key"])
            result = change_password(device, new_password)
            _save_connection(
                CONFIG_PATH,
                vis,
                device,
                password=new_password,
                onvif_changed=result.onvif_changed,
            )
            return result.note or "Password changed"

        items = await self.run_in_executor(
            _device_items, CONFIG_PATH, self.json_body["identifiers"]
        )
        await self._start_job("password", items, _work)

    async def post_network_endpoint(self) -> None:
        """Give cameras static addresses and follow them in TNS."""
        vis = self._vis
        body = self.json_body
        targets = {cam["identifier"]: cam["ip"] for cam in body["cameras"]}
        if len(set(targets.values())) != len(body["cameras"]):
            self.response_error(
                HTTPStatus.BAD_REQUEST, reason="Give every camera its own address"
            )
            return
        settings = {
            cam_id: NetworkSettings(
                ip=ip,
                prefix=body["prefix"],
                gateway=body["gateway"],
                dns=body["dns"],
            )
            for cam_id, ip in targets.items()
        }
        for item in settings.values():
            if problem := network_problem(item):
                self.response_error(HTTPStatus.BAD_REQUEST, reason=problem)
                return

        def _work(item: dict[str, Any]) -> str:
            device = _load_device(CONFIG_PATH, vis, item["key"])
            target = settings[item["key"]]
            change_address(device, target, body["allow_other_network"])
            _save_connection(CONFIG_PATH, vis, device, host=target.ip)
            return f"Now at {target.ip}"

        items = await self.run_in_executor(_device_items, CONFIG_PATH, list(targets))
        await self._start_job("network", items, _work)

    async def post_time_endpoint(self) -> None:
        """Set the clock of cameras."""
        vis = self._vis
        ntp_server = self.json_body.get("ntp_server") or None
        set_timezone = self.json_body["set_timezone"]

        def _work(item: dict[str, Any]) -> str:
            device = _load_device(CONFIG_PATH, vis, item["key"])
            return sync_clock(device, ntp_server, set_timezone)

        items = await self.run_in_executor(
            _device_items, CONFIG_PATH, self.json_body["identifiers"]
        )
        await self._start_job("time", items, _work)

    async def post_adopt_endpoint(self) -> None:
        """Follow cameras to the addresses they were found at."""
        vis = self._vis
        hosts = {cam["identifier"]: cam["host"] for cam in self.json_body["cameras"]}

        def _work(item: dict[str, Any]) -> str:
            device = _load_device(CONFIG_PATH, vis, item["key"])
            host = hosts[item["key"]]
            confirm_moved(device, host)
            _save_connection(CONFIG_PATH, vis, device, host=host)
            return f"Now at {host}"

        items = await self.run_in_executor(_device_items, CONFIG_PATH, list(hosts))
        await self._start_job("adopt", items, _work)
