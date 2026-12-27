"""Set up and administer the cameras themselves: password, address and clock.

Everything here writes to a device, so each operation checks the current state
first and confirms the result by using it (a login, a playing stream, a clock
reading). Callers save to the TNS configuration only after that confirmation.

The vendor's own API is tried first because brands such as Hikvision and Dahua
keep ONVIF accounts separate from the login their video streams use.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from tns.helpers import onvif_discovery as onvif
from tns.helpers.camera_control import (
    ADAPTERS,
    NetworkSettings,
    hikvision_activation,
    resolve_adapter,
)
from tns.helpers.camera_control.vendor_discovery import (
    VENDOR_SEARCH_BRANDS,
    search_vendor_devices,
)
from tns.helpers.direct_cameras import (
    find_reachable_hosts,
    is_on_local_subnet,
    lookup_neighbor_mac,
)
from tns.helpers.item_jobs import ItemError, NeedsAttentionError
from tns.helpers.nvr_presets import probe_camera_stream
from tns.helpers.onvif_admin import OnvifAdmin, local_posix_timezone

if TYPE_CHECKING:
    from collections.abc import Callable

    from tns.helpers.camera_control import CameraControlAdapter

LOGGER = logging.getLogger(__name__)

ADMIN_USERNAME = "admin"
# The range every supported brand accepts; Hikvision stops at 16.
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 16
_PASSWORD_RE = re.compile(r"^[A-Za-z0-9!#$%()*+,\-./<=>?@\[\]^_{|}~]+$")

_ADAPTER_TIMEOUT_SECONDS = 6.0
_SETTLE_ATTEMPTS = 4
_SETTLE_SECONDS = 3.0
_MOVE_TIMEOUT_SECONDS = 90.0
_MOVE_POLL_SECONDS = 3.0
_CLOCK_TOLERANCE_SECONDS = 10.0
_VENDOR_LISTEN_SECONDS = 3.0
_MIN_SERIAL_LENGTH = 6


class ProvisionError(ItemError):
    """An operation did not succeed; the text is shown to the operator."""


@dataclass(slots=True)
class CameraDevice:
    """One physical camera and how TNS currently logs in to it."""

    host: str
    port: int
    path: str
    username: str
    password: str
    brand: str = ""
    mac: str | None = None
    onvif_enabled: bool = False
    onvif_port: int | str | None = "auto"
    onvif_username: str = ""
    onvif_password: str = ""
    onvif_https: bool = False


@dataclass(slots=True)
class PasswordChange:
    """What to save after a password was changed on a camera."""

    onvif_changed: bool
    note: str = ""


@dataclass(slots=True)
class ScannedCamera:
    """One device found on the network, and whether it still needs a password."""

    host: str
    brand: str = ""
    model: str = ""
    serial: str = ""
    mac: str = ""
    onvif_uuid: str = ""
    firmware: str = ""
    netmask: str = ""
    gateway: str = ""
    dhcp: bool = False
    http_port: int = 80
    state: str = "unknown"
    reachable: bool = False
    address_conflict: bool = False
    #: False when the brand's first password can only be set by the operator.
    can_activate: bool = True


def password_problem(password: str) -> str | None:
    """Return why a camera password is not acceptable, or None when it is."""
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return (
            f"Use {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters: "
            "that is what all supported cameras accept"
        )
    if not _PASSWORD_RE.match(password):
        return "Use only letters, digits and common symbols (no spaces or quotes)"
    if not (re.search(r"[A-Za-z]", password) and re.search(r"\d", password)):
        return "Use both letters and digits"
    return None


def _native_adapter(
    host: str, username: str, password: str, brand: str, http_port: int = 80
) -> CameraControlAdapter | None:
    try:
        return resolve_adapter(
            host=host,
            username=username,
            password=password,
            brand=brand or None,
            http_port=http_port,
            timeout=_ADAPTER_TIMEOUT_SECONDS,
        )
    except Exception as err:  # noqa: BLE001 - one odd device must not end a batch
        LOGGER.debug("No native API on %s: %s", host, type(err).__name__)
        return None


def _stream_status(device: CameraDevice, host: str, password: str) -> str:
    return str(
        probe_camera_stream(host, device.port, device.path, device.username, password)[
            "status"
        ]
    )


def _require_working_login(device: CameraDevice) -> None:
    """Stop before writing when TNS itself cannot get in."""
    status = _stream_status(device, device.host, device.password)
    if status == "auth_error":
        raise ProvisionError(
            "The camera refuses the password saved in TNS. "
            "Correct it in Edit connection first"
        )
    if status != "online":
        raise ProvisionError("The camera is not answering")


def _connect_onvif(device: CameraDevice, password: str | None = None) -> OnvifAdmin:
    return OnvifAdmin.connect(
        device.host,
        device.onvif_port,
        device.onvif_username or device.username,
        (device.onvif_password or device.password) if password is None else password,
        device.onvif_https,
    )


def _change_onvif_password(device: CameraDevice, new_password: str) -> bool:
    try:
        admin = _connect_onvif(device)
        admin.set_password(device.onvif_username or device.username, new_password)
    except Exception as err:  # noqa: BLE001 - never log the text: it can quote it
        LOGGER.debug(
            "ONVIF password change failed on %s: %s", device.host, type(err).__name__
        )
        return False
    return True


def _onvif_accepts(device: CameraDevice, password: str) -> bool:
    try:
        _connect_onvif(device, password)
    except onvif.OnvifDiscoveryError:
        return False
    return True


def _wait_for_login(device: CameraDevice, password: str) -> str:
    """Retry a new password while the camera restarts its services."""
    status = "offline"
    for attempt in range(_SETTLE_ATTEMPTS):
        if attempt:
            time.sleep(_SETTLE_SECONDS)
        status = _stream_status(device, device.host, password)
        # Repeating a refused password can lock the account.
        if status == "online" or (status == "auth_error" and attempt):
            break
    return status


def change_password(device: CameraDevice, new_password: str) -> PasswordChange:
    """Change a camera's password and prove that the new one plays video.

    Raises:
        ProvisionError: With the state the camera was left in.
    """
    if device.password == new_password:
        raise ProvisionError("This is already the camera's password")
    _require_working_login(device)

    adapter = _native_adapter(
        device.host, device.username, device.password, device.brand
    )
    written = bool(adapter and adapter.change_password(device.username, new_password))
    same_account = (device.onvif_username or device.username) == device.username
    if not written and same_account:
        written = _change_onvif_password(device, new_password)

    status = _wait_for_login(device, new_password)
    if status != "online":
        if _stream_status(device, device.host, device.password) == "online":
            raise ProvisionError(
                "The camera did not accept the change. Its old password still works"
            )
        raise ProvisionError(
            "The camera did not confirm the new password"
            + (
                ". It may have changed: try the new one in Edit connection"
                if written
                else ""
            )
        )

    if not device.onvif_enabled or _onvif_accepts(device, new_password):
        return PasswordChange(onvif_changed=device.onvif_enabled)
    # The camera keeps a separate ONVIF account that still has the old password.
    if _change_onvif_password(device, new_password) and _onvif_accepts(
        device, new_password
    ):
        return PasswordChange(onvif_changed=True)
    return PasswordChange(
        onvif_changed=False,
        note="The camera's separate ONVIF account keeps its old password",
    )


def network_problem(settings: NetworkSettings) -> str | None:
    """Return why an address cannot be used, or None when it can."""
    try:
        address = ipaddress.IPv4Address(settings.ip)
        gateway = ipaddress.IPv4Address(settings.gateway)
        network = ipaddress.IPv4Network(
            f"{settings.ip}/{settings.prefix}", strict=False
        )
        if settings.dns:
            ipaddress.IPv4Address(settings.dns)
    except ValueError:
        return "Enter valid IPv4 addresses"
    if address in (network.network_address, network.broadcast_address):
        return f"{settings.ip} is reserved in this network"
    if address.is_multicast or address.is_loopback or address.is_unspecified:
        return f"{settings.ip} cannot be given to a camera"
    if gateway not in network:
        return "The gateway is not in the same network as the camera"
    if gateway == address:
        return "The camera cannot use the gateway's address"
    return None


def address_in_use(host: str) -> bool:
    """Return True when something already answers at an address."""
    # The connection attempt also makes the OS ask the network who has it.
    return bool(find_reachable_hosts([host])) or lookup_neighbor_mac(host) is not None


def _apply_network(device: CameraDevice, settings: NetworkSettings) -> None:
    adapter = _native_adapter(
        device.host, device.username, device.password, device.brand
    )
    if adapter and adapter.set_network(settings):
        return
    try:
        admin = _connect_onvif(device)
    except onvif.OnvifDiscoveryError as err:
        raise ProvisionError(
            "The camera does not accept address changes from TNS"
        ) from err
    try:
        admin.set_network(settings)
    except Exception as err:  # noqa: BLE001
        # The camera often moves before it can answer, so this is not final.
        LOGGER.debug("ONVIF address change on %s ended with: %s", device.host, err)


def _wait_at(device: CameraDevice, host: str) -> bool:
    deadline = time.monotonic() + _MOVE_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(_MOVE_POLL_SECONDS)
        if (
            find_reachable_hosts([host])
            and _stream_status(device, host, device.password) == "online"
        ):
            return True
    return False


def change_address(
    device: CameraDevice, settings: NetworkSettings, allow_other_network: bool = False
) -> None:
    """Move a camera to a static address and prove that it plays there.

    Raises:
        ProvisionError: With the state the camera was left in.
    """
    if problem := network_problem(settings):
        raise ProvisionError(problem)
    if settings.ip == device.host:
        raise ProvisionError("The camera already has this address")
    if not allow_other_network and not is_on_local_subnet(settings.ip):
        raise ProvisionError(
            f"This computer has no connection to {settings.ip}'s network, "
            "so TNS would lose the camera"
        )
    if address_in_use(settings.ip):
        raise ProvisionError(f"{settings.ip} is already used by another device")
    _require_working_login(device)
    mac = device.mac or lookup_neighbor_mac(device.host)

    _apply_network(device, settings)
    if not _wait_at(device, settings.ip):
        if find_reachable_hosts([device.host]):
            raise ProvisionError("The camera kept its old address")
        raise ProvisionError(
            f"The camera is not answering at {settings.ip} or at its old address. "
            "Try Find moved cameras in a minute"
        )
    new_mac = lookup_neighbor_mac(settings.ip)
    if mac and new_mac and mac != new_mac:
        raise ProvisionError(f"A different device is answering at {settings.ip}")


def confirm_moved(device: CameraDevice, host: str) -> None:
    """Check that a camera plays at a new address with its saved login.

    Raises:
        ProvisionError: When it does not.
    """
    status = _stream_status(device, host, device.password)
    if status == "auth_error":
        raise ProvisionError(f"The device at {host} refuses this camera's login")
    if status != "online":
        raise ProvisionError(f"The camera does not play at {host}")


def sync_clock(device: CameraDevice, ntp_server: str | None, set_timezone: bool) -> str:
    """Set a camera's clock and describe the result.

    Raises:
        ProvisionError: When the camera did not take the new time.
    """
    timezone = local_posix_timezone() if set_timezone else None
    try:
        admin = _connect_onvif(device)
        before = admin.clock()
        admin.set_clock(ntp_server, timezone)
        after = admin.clock()
    except Exception as err:  # noqa: BLE001
        LOGGER.debug("ONVIF clock change failed on %s: %s", device.host, err)
        adapter = _native_adapter(
            device.host, device.username, device.password, device.brand
        )
        if ntp_server and adapter and adapter.set_ntp_server(ntp_server):
            return f"Follows {ntp_server}"
        raise ProvisionError(
            "The camera does not accept clock changes from TNS"
        ) from err

    if ntp_server:
        if after.mode.upper() != "NTP":
            raise ProvisionError("The camera did not switch to the time server")
        return f"Follows {ntp_server}"
    if (
        after.offset_seconds is None
        or abs(after.offset_seconds) > _CLOCK_TOLERANCE_SECONDS
    ):
        raise ProvisionError("The camera did not keep the new time")
    if before.offset_seconds is None:
        return "Clock set"
    return f"Clock set (it was off by {_describe_offset(before.offset_seconds)})"


def _describe_offset(seconds: float) -> str:
    total = abs(round(seconds))
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if total >= size:
            count = round(total / size)
            return f"{count} {unit}{'' if count == 1 else 's'}"
    return f"{total} second{'' if total == 1 else 's'}"


def _brand_from_name(text: str) -> str:
    """Guess the firmware of a camera only ONVIF found.

    Hikvision and Dahua firmware answers its own vendor search, so a camera that
    did not is something else, whatever its label says (CP Plus sells several).
    """
    adapter = next((cls for cls in ADAPTERS if cls.matches_brand(text)), None)
    if adapter is None or adapter.adapter_id in VENDOR_SEARCH_BRANDS:
        return ""
    return adapter.adapter_id


def _can_activate(brand: str) -> bool:
    if brand == "hikvision":
        return hikvision_activation.is_available()
    return brand != "dahua"


def scan_cameras(timeout: float = 4.0) -> list[ScannedCamera]:
    """Find cameras on the local network, including ones not set up yet."""
    interfaces = onvif._get_discovery_interfaces(None)
    with ThreadPoolExecutor(max_workers=2) as pool:
        vendor_search = pool.submit(
            search_vendor_devices, interfaces, _VENDOR_LISTEN_SECONDS
        )
        onvif_search = pool.submit(onvif.discover_onvif_devices, timeout)
        vendor_devices = vendor_search.result()
        try:
            onvif_devices = onvif_search.result()
        except Exception as err:  # noqa: BLE001 - vendor results still count
            LOGGER.debug("ONVIF search failed: %s", err)
            onvif_devices = []

    cameras = [
        ScannedCamera(
            host=found.host,
            brand=found.brand,
            model=found.model,
            serial=found.serial,
            mac=found.mac,
            firmware=found.firmware,
            netmask=found.netmask,
            gateway=found.gateway,
            dhcp=found.dhcp,
            http_port=found.http_port,
            state=found.state,
            can_activate=_can_activate(found.brand),
        )
        for found in vendor_devices
    ]
    by_host: dict[str, list[ScannedCamera]] = {}
    for camera in cameras:
        by_host.setdefault(camera.host, []).append(camera)
    for item in onvif_devices:
        uuid = str(item.get("onvif_uuid") or "")
        known = by_host.get(item["host"])
        if known:
            if len(known) == 1:
                known[0].onvif_uuid = uuid
            continue
        text = f"{item.get('name') or ''} {item.get('hardware') or ''}"
        camera = ScannedCamera(
            host=item["host"],
            brand=_brand_from_name(text),
            model=str(item.get("hardware") or item.get("name") or ""),
            mac=lookup_neighbor_mac(item["host"]) or "",
            onvif_uuid=uuid,
        )
        camera.can_activate = _can_activate(camera.brand)
        cameras.append(camera)
        by_host[camera.host] = [camera]

    reachable = find_reachable_hosts(by_host)
    for host, sharing in by_host.items():
        for camera in sharing:
            camera.reachable = host in reachable
            camera.address_conflict = len(sharing) > 1
    return sorted(cameras, key=_scan_order)


def _scan_order(camera: ScannedCamera) -> tuple[bool, int, str]:
    try:
        number = int(ipaddress.IPv4Address(camera.host))
    except ValueError:  # ONVIF can report a host name.
        number = 0
    return camera.state != "new", number, camera.mac


def _login_works(host: str, brand: str, password: str, http_port: int) -> bool:
    if _native_adapter(host, ADMIN_USERNAME, password, brand, http_port):
        return True
    try:
        OnvifAdmin.connect(host, "auto", ADMIN_USERNAME, password)
    except onvif.OnvifDiscoveryError:
        return False
    return True


def _activate_with_factory_login(
    host: str, brand: str, password: str, http_port: int
) -> bool:
    """Replace a published factory password, trying each one once."""
    for adapter_cls in ADAPTERS:
        if adapter_cls.factory_login is None or brand not in (
            "",
            adapter_cls.adapter_id,
        ):
            continue
        username, factory_password = adapter_cls.factory_login
        adapter = _native_adapter(host, username, factory_password, brand, http_port)
        if adapter and adapter.change_password(username, password):
            return True
        try:
            OnvifAdmin.connect(host, "auto", username, factory_password).set_password(
                username, password
            )
        except Exception as err:  # noqa: BLE001 - text can quote the password
            LOGGER.debug("Factory login failed on %s: %s", host, type(err).__name__)
            continue
        return True
    return False


def _activate_without_users(host: str, password: str) -> bool:
    """Create the first ONVIF account on a camera that has none."""
    try:
        admin = OnvifAdmin.connect(host, "auto", "", "")
        if admin.users():
            return False
        admin.create_admin(ADMIN_USERNAME, password)
    except Exception as err:  # noqa: BLE001 - text can quote the password
        LOGGER.debug("ONVIF first user failed on %s: %s", host, type(err).__name__)
        return False
    return True


def activate_camera(host: str, brand: str, password: str, http_port: int = 80) -> str:
    """Set the first password on a new camera and prove it works.

    Raises:
        NeedsAttentionError: The brand's own page has to be used.
        ProvisionError: The camera did not accept the password.
    """
    if not find_reachable_hosts([host]):
        raise ProvisionError(
            f"This computer cannot reach {host}. Give the computer an extra address "
            "in the same network as the camera, then try again"
            if not is_on_local_subnet(host)
            else f"{host} is not answering"
        )
    if not _can_activate(brand):
        raise NeedsAttentionError(
            "Set the first password on the camera's own page, then continue here"
        )
    adapter_cls = next((cls for cls in ADAPTERS if cls.adapter_id == brand), None)
    written = False
    if adapter_cls is not None:
        # Not resolve_adapter(): a new camera refuses every login probe.
        written = bool(
            adapter_cls(
                host=host, http_port=http_port, timeout=_ADAPTER_TIMEOUT_SECONDS
            ).activate(password)
        )
    if not written and brand != "hikvision":
        written = _activate_with_factory_login(
            host, brand, password, http_port
        ) or _activate_without_users(host, password)
    if not written:
        raise NeedsAttentionError(
            "The camera did not take a first password from TNS. It may already have "
            "one, or it must be set on the camera's own page"
        )
    for attempt in range(_SETTLE_ATTEMPTS):
        if attempt:
            time.sleep(_SETTLE_SECONDS)
        if _login_works(host, brand, password, http_port):
            break
    else:
        raise ProvisionError(
            "The password was sent, but the camera does not accept it yet. "
            "Wait a minute, then add the camera with this password"
        )
    adapter = _native_adapter(host, ADMIN_USERNAME, password, brand, http_port)
    if adapter and adapter.enable_onvif(ADMIN_USERNAME, password) is False:
        return "Password set. Turn ONVIF on in the camera's page if it is needed"
    return "Password set"


def _same_serial(first: str, second: str) -> bool:
    """Compare serials; ONVIF often reports only the end of the full one."""
    first, second = first.strip().lower(), second.strip().lower()
    shortest = min(len(first), len(second))
    return shortest >= _MIN_SERIAL_LENGTH and (
        first.endswith(second) or second.endswith(first)
    )


def match_device(
    stored: dict[str, Any], scanned: list[ScannedCamera]
) -> ScannedCamera | None:
    """Find a known camera among scan results by what never changes about it."""
    checks: tuple[Callable[[ScannedCamera], bool], ...] = (
        lambda cam: bool(cam.mac) and cam.mac == stored.get("mac"),
        lambda cam: bool(cam.onvif_uuid) and cam.onvif_uuid == stored.get("onvif_uuid"),
        lambda cam: _same_serial(cam.serial, str(stored.get("serial") or "")),
    )
    for check in checks:
        matches = [camera for camera in scanned if check(camera)]
        if len(matches) == 1:
            return matches[0]
    return None
