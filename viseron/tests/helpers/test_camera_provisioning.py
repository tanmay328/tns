"""Tests for camera setup and administration, using simulated cameras only."""

from __future__ import annotations

import base64
import json
import re
import struct
import threading
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest

from tns.helpers import camera_provisioning as prov
from tns.helpers import onvif_admin
from tns.helpers import onvif_discovery as onvif
from tns.helpers.camera_control import (
    HttpResponse,
    NetworkSettings,
    hikvision_activation,
)
from tns.helpers.camera_control.dahua import DahuaControlAdapter
from tns.helpers.camera_control.hikvision import HikvisionControlAdapter
from tns.helpers.camera_control.vendor_discovery import (
    FoundDevice,
    build_dhip_probe,
    build_sadp_probe,
    parse_dhip_reply,
    parse_sadp_reply,
)
from tns.helpers.item_jobs import (
    ItemError,
    ItemJobs,
    JobBusyError,
    NeedsAttentionError,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

HOST = "192.0.2.20"
NEW_HOST = "192.0.2.30"
OLD = "oldpass123"
NEW = "newpass456"
MODULE = "tns.helpers.camera_provisioning"


class FakeCamera:
    """A camera whose stream, vendor account and ONVIF account can differ."""

    def __init__(self, **state: Any) -> None:
        self.host = HOST
        self.password = OLD
        self.onvif_password = OLD
        self.native = True
        self.native_accepts = True
        self.onvif_available = True
        self.moves = True
        self.online = True
        self.mac = "02:00:00:00:00:01"
        self.other_hosts: set[str] = set()
        for key, value in state.items():
            setattr(self, key, value)

    def probe_stream(
        self, host: str, _port: int, _path: str, _user: str, password: str
    ) -> dict[str, Any]:
        """Answer an RTSP check."""
        if host != self.host or not self.online:
            return {"status": "offline"}
        return {"status": "online" if password == self.password else "auth_error"}

    def adapter(self, host: str, _user: str, password: str, *_args: Any) -> Any:
        """Answer a vendor API login."""
        if not self.native or host != self.host or password != self.password:
            return None
        return SimpleNamespace(
            change_password=self._native_password,
            set_network=self._native_network,
            set_ntp_server=lambda _server: self.native_accepts,
            enable_onvif=lambda *_args: None,
        )

    def _native_password(self, _username: str, password: str) -> bool:
        if self.native_accepts:
            self.password = password
        return self.native_accepts

    def _native_network(self, settings: NetworkSettings) -> bool:
        if self.moves:
            self.host = settings.ip
        return True

    def connect(
        self, host: str, _port: Any, _user: str, password: str, *_args: Any
    ) -> Any:
        """Answer an ONVIF login."""
        if not self.onvif_available or host != self.host:
            raise onvif.OnvifConnectionError("no ONVIF")
        if password != self.onvif_password:
            raise onvif.OnvifAuthError("refused")

        def _set_password(_username: str, new_password: str) -> None:
            self.onvif_password = new_password
            if not self.native:
                self.password = new_password

        return SimpleNamespace(
            set_password=_set_password, set_network=self._native_network
        )

    def reachable(self, hosts: Any) -> set[str]:
        """Say which hosts answer."""
        return {host for host in hosts if host in {self.host, *self.other_hosts}}

    def neighbor(self, host: str) -> str | None:
        """Return the camera's MAC."""
        return self.mac if host == self.host else None


@pytest.fixture(name="simulate")
def fixture_simulate() -> Iterator[Any]:
    """Route every network call of the module to one simulated camera."""
    patches: list[Any] = []

    def _simulate(**state: Any) -> FakeCamera:
        camera = FakeCamera(**state)
        for name, target in (
            ("probe_camera_stream", camera.probe_stream),
            ("_native_adapter", camera.adapter),
            ("find_reachable_hosts", camera.reachable),
            ("lookup_neighbor_mac", camera.neighbor),
            ("is_on_local_subnet", lambda host: host.startswith("192.0.2.")),
        ):
            patches.append(patch(f"{MODULE}.{name}", side_effect=target))
        patches.append(
            patch(f"{MODULE}.OnvifAdmin", SimpleNamespace(connect=camera.connect))
        )
        patches.append(patch(f"{MODULE}._SETTLE_SECONDS", 0))
        patches.append(patch(f"{MODULE}._MOVE_POLL_SECONDS", 0.01))
        patches.append(patch(f"{MODULE}._MOVE_TIMEOUT_SECONDS", 0.1))
        for item in patches:
            item.start()
        return camera

    yield _simulate
    for item in patches:
        item.stop()


def _device(**overrides: Any) -> prov.CameraDevice:
    return prov.CameraDevice(
        **{
            "host": HOST,
            "port": 554,
            "path": "/main",
            "username": "admin",
            "password": OLD,
            "onvif_enabled": True,
            "onvif_username": "admin",
            "onvif_password": OLD,
            **overrides,
        }
    )


def _settings(ip: str = NEW_HOST, **overrides: Any) -> NetworkSettings:
    return NetworkSettings(
        **{"ip": ip, "prefix": 24, "gateway": "192.0.2.1", **overrides}
    )


# --- passwords -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("password", "accepted"),
    [
        ("abc12345", True),
        ("Abc@1234!", True),
        ("abc1234", False),
        ("a1" * 9, False),
        ("abcdefgh", False),
        ("12345678", False),
        ("abc 12345", False),
        ("abc'12345", False),
    ],
)
def test_password_rules(password: str, accepted: bool) -> None:
    """Only passwords every supported brand takes are accepted."""
    assert (prov.password_problem(password) is None) is accepted


def test_change_password_updates_separate_onvif_account(simulate: Any) -> None:
    """A brand with its own ONVIF accounts gets both changed."""
    camera = simulate()
    result = prov.change_password(_device(), NEW)
    assert (camera.password, camera.onvif_password) == (NEW, NEW)
    assert result == prov.PasswordChange(onvif_changed=True)


def test_change_password_falls_back_to_onvif(simulate: Any) -> None:
    """Without a vendor API the ONVIF account is changed."""
    camera = simulate(native=False)
    assert prov.change_password(_device(), NEW).onvif_changed is True
    assert camera.password == NEW


def test_change_password_without_onvif(simulate: Any) -> None:
    """An RTSP-only camera does not need ONVIF at all."""
    simulate(onvif_available=False)
    result = prov.change_password(_device(onvif_enabled=False), NEW)
    assert result == prov.PasswordChange(onvif_changed=False)


def test_change_password_reports_refusal(simulate: Any) -> None:
    """A camera that refuses keeps its password, and the text says so."""
    camera = simulate(native_accepts=False, onvif_available=False)
    with pytest.raises(prov.ProvisionError, match="old password still works"):
        prov.change_password(_device(), NEW)
    assert camera.password == OLD


@pytest.mark.parametrize(
    ("state", "message"),
    [
        ({"password": "changed-elsewhere"}, "refuses the password saved in TNS"),
        ({"online": False}, "not answering"),
    ],
)
def test_change_password_writes_nothing_without_login(
    simulate: Any, state: dict[str, Any], message: str
) -> None:
    """TNS must be able to log in before it changes anything."""
    camera = simulate(**state)
    before = camera.password
    with pytest.raises(prov.ProvisionError, match=message):
        prov.change_password(_device(), NEW)
    assert camera.password == before


# --- addresses -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        (_settings("192.0.2.0"), "reserved"),
        (_settings("192.0.2.255"), "reserved"),
        (_settings(gateway="198.51.100.1"), "not in the same network"),
        (_settings("192.0.2.1"), "gateway's address"),
        (_settings("nonsense"), "valid IPv4"),
        (_settings(dns="nonsense"), "valid IPv4"),
        (_settings(), None),
    ],
)
def test_network_problem(settings: NetworkSettings, message: str | None) -> None:
    """Unusable addresses are named before anything is written."""
    problem = prov.network_problem(settings)
    assert problem is None if message is None else message in str(problem)


@pytest.mark.parametrize("native", [True, False])
def test_change_address(simulate: Any, native: bool) -> None:
    """The camera is confirmed at the new address, by vendor API or ONVIF."""
    camera = simulate(native=native)
    prov.change_address(_device(), _settings())
    assert camera.host == NEW_HOST


def test_change_address_refuses_used_address(simulate: Any) -> None:
    """An address that already answers is never handed out."""
    camera = simulate(other_hosts={NEW_HOST})
    with pytest.raises(prov.ProvisionError, match="already used"):
        prov.change_address(_device(), _settings())
    assert camera.host == HOST


def test_change_address_refuses_unreachable_network(simulate: Any) -> None:
    """Moving a camera out of reach needs an explicit choice."""
    camera = simulate()
    settings = _settings("198.51.100.5", gateway="198.51.100.1")
    with pytest.raises(prov.ProvisionError, match="would lose the camera"):
        prov.change_address(_device(), settings)
    assert camera.host == HOST
    prov.change_address(_device(), settings, allow_other_network=True)
    assert camera.host == "198.51.100.5"


def test_change_address_reports_camera_that_stayed(simulate: Any) -> None:
    """A write that did nothing is not reported as success."""
    simulate(moves=False)
    with pytest.raises(prov.ProvisionError, match="kept its old address"):
        prov.change_address(_device(), _settings())


def test_change_address_detects_other_device(simulate: Any) -> None:
    """A different device at the new address is not adopted."""
    simulate()
    with pytest.raises(prov.ProvisionError, match="different device"):
        prov.change_address(_device(mac="02:00:00:00:00:99"), _settings())


# --- clock ---------------------------------------------------------------------


class FakeDeviceService:
    """The ONVIF device service of a camera with a wrong clock."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.utc = {
            "Date": {"Year": 2020, "Month": 1, "Day": 1},
            "Time": {"Hour": 0, "Minute": 0, "Second": 0},
        }
        self.mode = "Manual"
        self.zone = "CST-8"

    def GetSystemDateAndTime(self) -> Any:  # noqa: N802
        """Report the clock."""
        return SimpleNamespace(
            DateTimeType=self.mode,
            DaylightSavings=False,
            TimeZone=SimpleNamespace(TZ=self.zone),
            UTCDateTime=SimpleNamespace(
                Date=SimpleNamespace(**self.utc["Date"]),
                Time=SimpleNamespace(**self.utc["Time"]),
            ),
        )

    def SetSystemDateAndTime(self, **kwargs: Any) -> None:  # noqa: N802
        """Store the clock."""
        self.calls.append(("time", kwargs))
        self.mode = kwargs["DateTimeType"]
        self.zone = kwargs["TimeZone"]["TZ"]
        self.utc = kwargs.get("UTCDateTime") or self.utc

    def SetNTP(self, **kwargs: Any) -> None:  # noqa: N802
        """Store the time server."""
        self.calls.append(("ntp", kwargs))


def _admin(service: Any) -> onvif_admin.OnvifAdmin:
    client = MagicMock()
    client.devicemgmt.return_value = service
    return onvif_admin.OnvifAdmin(client, 80)


def test_sync_clock_from_this_computer() -> None:
    """The clock is written in UTC, read back, and the old error is reported."""
    service = FakeDeviceService()
    with (
        patch(f"{MODULE}._connect_onvif", return_value=_admin(service)),
        patch(f"{MODULE}.local_posix_timezone", return_value="IST-5:30"),
    ):
        text = prov.sync_clock(_device(), None, set_timezone=True)
    assert text.startswith("Clock set (it was off by")
    assert service.zone == "IST-5:30"
    assert service.mode == "Manual"


def test_sync_clock_keeps_timezone_and_sets_ntp() -> None:
    """An NTP server given by name is sent as a DNS name."""
    service = FakeDeviceService()
    with patch(f"{MODULE}._connect_onvif", return_value=_admin(service)):
        text = prov.sync_clock(_device(), "time.example.org", set_timezone=False)
    assert text == "Follows time.example.org"
    assert service.zone == "CST-8"
    assert service.calls[0][1]["NTPManual"] == [
        {"Type": "DNS", "DNSname": "time.example.org"}
    ]


def test_sync_clock_reports_ignored_write() -> None:
    """A camera that ignores the new time is reported as failed."""
    service = FakeDeviceService()
    service.SetSystemDateAndTime = lambda **_kwargs: None  # type: ignore[method-assign]
    with (
        patch(f"{MODULE}._connect_onvif", return_value=_admin(service)),
        pytest.raises(prov.ProvisionError, match="did not keep"),
    ):
        prov.sync_clock(_device(), None, set_timezone=False)


def test_local_posix_timezone_reads_rule() -> None:
    """The computer's zone becomes the POSIX rule cameras understand."""
    with patch.object(
        onvif_admin.tzlocal, "get_localzone_name", return_value="Asia/Kolkata"
    ):
        assert onvif_admin.local_posix_timezone() == "IST-5:30"
    with patch.object(
        onvif_admin.tzlocal, "get_localzone_name", return_value="Asia/Dubai"
    ):
        assert onvif_admin.local_posix_timezone() == "UTC-4"


def test_onvif_set_network_reboots_when_asked() -> None:
    """Gateway goes first, and a requested reboot is done."""
    service = MagicMock()
    service.GetNetworkInterfaces.return_value = [
        SimpleNamespace(token="eth0", Enabled=True)
    ]
    service.SetNetworkInterfaces.return_value = True
    _admin(service).set_network(_settings(dns="192.0.2.53"))
    names = [call[0] for call in service.method_calls]
    assert names == [
        "GetNetworkInterfaces",
        "SetNetworkDefaultGateway",
        "SetDNS",
        "SetNetworkInterfaces",
        "SystemReboot",
    ]


# --- vendor calls ----------------------------------------------------------------


class Recorder:
    """Transport that answers from a table and remembers every request."""

    def __init__(self, answers: dict[tuple[str, str], Any]) -> None:
        self.answers = answers
        self.requests: list[tuple[str, str, str | None]] = []

    def __call__(
        self, method: str, url: str, *, data: str | None = None, **_kwargs: Any
    ) -> HttpResponse:
        """Look the request up."""
        path = url.split(HOST, 1)[1].split("/", 1)[1]
        self.requests.append((method, f"/{path}", data))
        for (want_method, prefix), answer in self.answers.items():
            if method == want_method and f"/{path}".startswith(prefix):
                return answer(data) if callable(answer) else answer
        return HttpResponse(404)


def _adapter(cls: Any, answers: dict[tuple[str, str], Any]) -> tuple[Any, Recorder]:
    transport = Recorder(answers)
    return (
        cls(host=HOST, username="admin", password=OLD, transport=transport),
        transport,
    )


ISAPI_OK = HttpResponse(200, "<ResponseStatus><statusCode>1</statusCode>")
ISAPI_REBOOT = HttpResponse(200, "<ResponseStatus><statusCode>7</statusCode>")
ISAPI_BAD = HttpResponse(200, "<ResponseStatus><statusCode>6</statusCode>")


def test_dahua_change_password_escapes_values() -> None:
    """Special characters survive the query string."""
    adapter, transport = _adapter(
        DahuaControlAdapter,
        {("GET", "/cgi-bin/userManager.cgi"): HttpResponse(200, "OK")},
    )
    assert adapter.change_password("admin", "a&b=1234") is True
    assert "&pwd=a%26b%3D1234&pwdOld=oldpass123" in transport.requests[0][1]


def test_dahua_password_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    """Transport errors quote the URL, which holds both passwords."""

    def _fail(_method: str, url: str, **_kwargs: Any) -> HttpResponse:
        raise ConnectionError(f"failed: {url}")

    adapter = DahuaControlAdapter(
        host=HOST, username="admin", password=OLD, transport=_fail
    )
    with caplog.at_level("DEBUG"):
        assert adapter.change_password("admin", NEW) is False
    assert NEW not in caplog.text
    assert OLD not in caplog.text


def test_dahua_set_network_uses_reported_interface() -> None:
    """The interface name comes from the device."""
    adapter, transport = _adapter(
        DahuaControlAdapter,
        {
            ("GET", "/cgi-bin/configManager.cgi?action=getConfig"): HttpResponse(
                200,
                "table.Network.DefaultInterface=eth2\n"
                "table.Network.eth2.IPAddress=192.0.2.20\n",
            ),
            ("GET", "/cgi-bin/configManager.cgi?action=setConfig"): HttpResponse(
                200, "OK"
            ),
        },
    )
    assert adapter.set_network(_settings()) is True
    assert (
        "Network.eth2.DhcpEnable=false&Network.eth2.IPAddress=192.0.2.30"
        "&Network.eth2.SubnetMask=255.255.255.0" in transport.requests[1][1]
    )


def test_hikvision_change_password_keeps_other_fields() -> None:
    """The matching account is sent back with only the password added."""
    users = (
        "<UserList><User><id>1</id><userName>admin</userName>"
        "<userLevel>Administrator</userLevel></User>"
        "<User><id>2</id><userName>guest</userName></User></UserList>"
    )
    adapter, transport = _adapter(
        HikvisionControlAdapter,
        {
            ("GET", "/ISAPI/Security/users"): HttpResponse(200, users),
            ("PUT", "/ISAPI/Security/users/1"): lambda body: (
                ISAPI_OK if "<loginPassword>" in body else ISAPI_BAD
            ),
        },
    )
    assert adapter.change_password("admin", "a<b12345") is True
    body = str(transport.requests[-1][2])
    assert "<userLevel>Administrator</userLevel>" in body
    assert "<password>a&lt;b12345</password>" in body


def test_hikvision_set_network_reboots_when_required() -> None:
    """Address, mask and gateway change; the reboot follows."""
    xml = (
        "<IPAddress><ipVersion>v4</ipVersion><addressingType>dynamic</addressingType>"
        "<ipAddress>192.0.2.20</ipAddress><subnetMask>255.255.0.0</subnetMask>"
        "<DefaultGateway><ipAddress>192.0.2.9</ipAddress></DefaultGateway></IPAddress>"
    )
    path = "/ISAPI/System/Network/interfaces/1/ipAddress"
    adapter, transport = _adapter(
        HikvisionControlAdapter,
        {
            ("GET", path): HttpResponse(200, xml),
            ("PUT", path): ISAPI_REBOOT,
            ("PUT", "/ISAPI/System/reboot"): ISAPI_OK,
        },
    )
    assert adapter.set_network(_settings(dns="192.0.2.53")) is True
    body = str(transport.requests[1][2])
    assert "<addressingType>static</addressingType>" in body
    assert "<ipAddress>192.0.2.30</ipAddress><subnetMask>255.255.255.0<" in body
    assert "<DefaultGateway><ipAddress>192.0.2.1</ipAddress></DefaultGateway>" in body
    assert "<PrimaryDNS><ipAddress>192.0.2.53</ipAddress></PrimaryDNS>" in body
    assert transport.requests[-1][1] == "/ISAPI/System/reboot"


class FactoryHikvision:
    """The camera's side of the activation key exchange."""

    def __init__(self, cipher_mode: str) -> None:
        self.cipher_mode = cipher_mode
        self.challenge = "0123456789abcdef0123456789abcdef"
        self.password: str | None = None

    def send_challenge(self, body: str) -> HttpResponse:
        """Encrypt the random text for the client."""
        from cryptography.hazmat.primitives.asymmetric import (  # noqa: PLC0415
            padding,
            rsa,
        )

        modulus = int(base64.b64decode(re.findall("<key>(.*)</key>", body)[0]), 16)
        encrypted = (
            rsa.RSAPublicNumbers(65537, modulus)
            .public_key()
            .encrypt(self.challenge.encode(), padding.PKCS1v15())
        )
        key = base64.b64encode(encrypted.hex().encode()).decode()
        return HttpResponse(200, f"<Challenge><key>{key}</key></Challenge>")

    def activate(self, body: str) -> HttpResponse:
        """Decrypt and store the first password."""
        """Decrypt and store the first password."""
        from cryptography.hazmat.primitives.ciphers import (  # noqa: PLC0415
            Cipher,
            algorithms,
            modes,
        )

        raw = bytes.fromhex(
            base64.b64decode(re.findall("<password>(.*)</password>", body)[0]).decode()
        )
        use_ecb = self.cipher_mode == "ecb"
        mode = modes.ECB() if use_ecb else modes.CBC(bytes(16))  # noqa: S305
        decryptor = Cipher(
            algorithms.AES(bytes.fromhex(self.challenge)), mode
        ).decryptor()
        text = decryptor.update(raw) + decryptor.finalize()
        password = text[16:].rstrip(b"\0")
        if text[:16] != self.challenge[:16].encode() or not re.fullmatch(
            rb"[!-~]{8,16}", password
        ):
            return ISAPI_BAD
        self.password = password.decode()
        return ISAPI_OK


@pytest.mark.parametrize("cipher_mode", hikvision_activation.CIPHER_MODES)
def test_hikvision_activation_key_exchange(cipher_mode: str) -> None:
    """The camera can decrypt the first password in either documented mode."""
    camera = FactoryHikvision(cipher_mode)
    adapter, _ = _adapter(
        HikvisionControlAdapter,
        {
            ("POST", "/ISAPI/Security/challenge"): camera.send_challenge,
            ("PUT", "/ISAPI/System/activate"): camera.activate,
        },
    )
    assert adapter.activate(NEW) is True
    assert camera.password == NEW


def test_hikvision_activation_without_crypto_library() -> None:
    """A missing optional package disables the feature instead of crashing."""
    adapter, transport = _adapter(HikvisionControlAdapter, {})
    with patch.object(hikvision_activation, "padding", None):
        assert adapter.activate(NEW) is False
    assert transport.requests == []


# --- vendor searches ---------------------------------------------------------------


@pytest.mark.parametrize("address_tag", ["IPv4Address", "Ipv4Address"])
def test_parse_sadp_reply(address_tag: str) -> None:
    """Both spellings seen in the field are read."""
    reply = (
        "<?xml version='1.0'?><ProbeMatch><Uuid>x</Uuid>"
        "<DeviceDescription>DS-TEST</DeviceDescription>"
        "<DeviceSN>DS-TEST20260101AA123456789</DeviceSN><HttpPort>8080</HttpPort>"
        f"<MAC>02-00-00-00-00-0a</MAC><{address_tag}>192.0.2.64</{address_tag}>"
        "<DHCP>false</DHCP><Activated>false</Activated></ProbeMatch>"
    ).encode()
    device = parse_sadp_reply(reply)
    assert device is not None
    assert (device.host, device.mac) == ("192.0.2.64", "02:00:00:00:00:0a")
    assert (device.state, device.http_port) == ("new", 8080)
    assert device.serial == "20260101AA123456789"
    assert parse_sadp_reply(build_sadp_probe()) is None


def _dhip(payload: Any) -> bytes:
    body = json.dumps(payload).encode()
    header = struct.pack("<I4sQIIII", 0x20, b"DHIP", 0, len(body), 0, len(body), 0)
    return header + body + b"\n\0"


@pytest.mark.parametrize(
    ("init", "state"), [(1, "new"), (2, "ready"), (22, "ready"), (0, "unknown")]
)
def test_parse_dhip_reply(init: int, state: str) -> None:
    """The low bits of Init say whether a password was set."""
    device = parse_dhip_reply(
        _dhip(
            {
                "mac": "02:00:00:00:00:0b",
                "params": {
                    "deviceInfo": {
                        "DeviceType": "IPC-TEST",
                        "Init": init,
                        "IPv4Address": {"IPAddress": "192.0.2.108"},
                    }
                },
            }
        )
    )
    assert device is not None
    assert (device.host, device.state) == ("192.0.2.108", state)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"short",
        _dhip([]),
        _dhip({"params": None}),
        _dhip({"params": {"deviceInfo": {"IPv4Address": "text"}}}),
        build_dhip_probe(),
        b"\x20\0\0\0DHIP" + b"\xff" * 40,
    ],
)
def test_malformed_replies_are_ignored(data: bytes) -> None:
    """Anything can arrive on a UDP port."""
    assert parse_dhip_reply(data) is None
    assert parse_sadp_reply(data) is None


def test_scan_merges_searches_and_flags_shared_address() -> None:
    """Vendor results win, and two cameras on one address are flagged."""
    vendor = [
        FoundDevice("hikvision", "192.0.2.64", "02:00:00:00:00:01", "new"),
        FoundDevice("hikvision", "192.0.2.64", "02:00:00:00:00:02", "new"),
        FoundDevice("dahua", "192.0.2.10", "02:00:00:00:00:03", "ready"),
    ]
    by_onvif = [
        {"host": "192.0.2.10", "name": "IPC", "hardware": None, "onvif_uuid": "u-1"},
        {"host": "192.0.2.11", "name": "CP PLUS", "hardware": "X", "onvif_uuid": None},
        {"host": "192.0.2.12", "name": "UNV", "hardware": "IPC1", "onvif_uuid": None},
    ]
    with (
        patch(f"{MODULE}.search_vendor_devices", return_value=vendor),
        patch(f"{MODULE}.onvif.discover_onvif_devices", return_value=by_onvif),
        patch(f"{MODULE}.onvif._get_discovery_interfaces", return_value=[""]),
        patch(f"{MODULE}.lookup_neighbor_mac", return_value=None),
        patch(f"{MODULE}.find_reachable_hosts", return_value={"192.0.2.10"}),
    ):
        cameras = prov.scan_cameras()
    assert [cam.host for cam in cameras] == [
        "192.0.2.64",
        "192.0.2.64",
        "192.0.2.10",
        "192.0.2.11",
        "192.0.2.12",
    ]
    assert [cam.address_conflict for cam in cameras] == [
        True,
        True,
        False,
        False,
        False,
    ]
    known = cameras[2]
    assert (known.onvif_uuid, known.reachable, known.can_activate) == (
        "u-1",
        True,
        False,
    )
    # CP Plus did not answer the Dahua search, so its label is not trusted.
    assert [cam.brand for cam in cameras[3:]] == ["", "uniview"]


def test_scan_survives_missing_onvif() -> None:
    """The vendor searches still work without the ONVIF package."""
    with (
        patch(f"{MODULE}.search_vendor_devices", return_value=[]),
        patch(
            f"{MODULE}.onvif.discover_onvif_devices",
            side_effect=onvif.OnvifDiscoveryError("missing"),
        ),
    ):
        assert prov.scan_cameras() == []


# --- first password ------------------------------------------------------------------


def test_activate_dahua_needs_operator(simulate: Any) -> None:
    """TNS never guesses at an undocumented activation."""
    simulate()
    with pytest.raises(NeedsAttentionError, match="own page"):
        prov.activate_camera(HOST, "dahua", NEW)


def test_activate_unreachable_explains_network(simulate: Any) -> None:
    """A factory address outside this computer's network gets an instruction."""
    simulate()
    with pytest.raises(prov.ProvisionError, match="extra address"):
        prov.activate_camera("198.51.100.64", "hikvision", NEW)


def test_activate_replaces_factory_login(simulate: Any) -> None:
    """A Uniview camera leaves its published login behind."""
    camera = simulate(password="123456", onvif_password="123456", native=False)
    assert prov.activate_camera(HOST, "uniview", NEW) == "Password set"
    assert camera.onvif_password == NEW


def test_activate_hikvision_is_confirmed_by_login(simulate: Any) -> None:
    """An accepted write alone is not success."""
    camera = simulate(password="", onvif_available=False)

    def _activate(_self: Any, password: str) -> bool:
        camera.password = password
        return True

    with patch.object(HikvisionControlAdapter, "activate", _activate):
        assert prov.activate_camera(HOST, "hikvision", NEW) == "Password set"
    with (
        patch.object(HikvisionControlAdapter, "activate", return_value=True),
        pytest.raises(prov.ProvisionError, match="does not accept it yet"),
    ):
        prov.activate_camera(HOST, "hikvision", "other12345")


def test_activate_configured_camera_is_left_alone(simulate: Any) -> None:
    """A camera that already has a password is reported, not changed."""
    camera = simulate()
    with pytest.raises(NeedsAttentionError, match="already have one"):
        prov.activate_camera(HOST, "", NEW)
    assert (camera.password, camera.onvif_password) == (OLD, OLD)


# --- finding moved cameras -------------------------------------------------------


def test_match_device_by_identity() -> None:
    """MAC first, then ONVIF UUID, then a serial that ends the same."""
    first = prov.ScannedCamera(host="192.0.2.1", mac="02:00:00:00:00:01")
    second = prov.ScannedCamera(host="192.0.2.2", serial="20260101AACH123456789")
    third = prov.ScannedCamera(host="192.0.2.3", onvif_uuid="u-3")
    cameras = [first, second, third]
    assert prov.match_device({"mac": "02:00:00:00:00:01"}, cameras) is first
    assert prov.match_device({"serial": "123456789"}, cameras) is second
    assert prov.match_device({"onvif_uuid": "u-3"}, cameras) is third
    assert prov.match_device({"serial": "789"}, cameras) is None
    assert prov.match_device({}, cameras) is None


# --- background jobs --------------------------------------------------------------


def _wait(jobs: ItemJobs, job_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job = jobs.get(job_id)
        assert job is not None
        if job["done"]:
            return job
        time.sleep(0.01)
    raise AssertionError("job did not finish")


def test_job_isolates_items_and_hides_unknown_errors() -> None:
    """One bad item never stops the rest, and raw errors are not shown."""

    def _work(item: dict[str, Any]) -> str:
        if item["key"] == "known":
            raise ItemError("clear reason")
        if item["key"] == "person":
            raise NeedsAttentionError("do this")
        if item["key"] == "crash":
            raise ValueError("http://x/?pwd=secret")
        return "fine"

    jobs = ItemJobs()
    job = _wait(
        jobs,
        jobs.start(
            "test",
            [{"key": key} for key in ("known", "person", "crash", "good")],
            _work,
        ),
    )
    assert [(item["status"], item["message"]) for item in job["items"]] == [
        ("failed", "clear reason"),
        ("attention", "do this"),
        ("failed", "Unexpected error; see the TNS log"),
        ("ok", "fine"),
    ]


def test_only_one_job_runs_at_a_time() -> None:
    """A second job is refused until the first ends."""
    release = threading.Event()
    jobs = ItemJobs()

    def _work(_item: dict[str, Any]) -> str:
        release.wait(5)
        return ""

    first = jobs.start("test", [{"key": "a"}], _work)
    with pytest.raises(JobBusyError):
        jobs.start("test", [{"key": "b"}], _work)
    release.set()
    _wait(jobs, first)
    _wait(jobs, jobs.start("test", [{"key": "b"}], _work))
    assert jobs.get("missing") is None
