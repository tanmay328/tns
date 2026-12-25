"""Tests for the native camera control plane (topology + vendor adapters).

Every device here is synthetic: transports are in-memory fakes, so no real
camera or NVR is ever contacted.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, unquote, urlsplit

import pytest

from tns.helpers.camera_control import (
    DeviceRole,
    HttpResponse,
    apply_short_gop_native,
    classify_device_role,
    detect_topology,
    resolve_adapter,
)
from tns.helpers.camera_control.dahua import DahuaControlAdapter
from tns.helpers.camera_control.hikvision import HikvisionControlAdapter
from tns.helpers.camera_control.uniview import UniviewControlAdapter

if TYPE_CHECKING:
    from pathlib import Path

# --------------------------------------------------------------------------
# Synthetic devices
# --------------------------------------------------------------------------


class FakeDahuaNvr:
    """In-memory Dahua/CP-Plus CGI device with N channels."""

    def __init__(
        self,
        channels: int,
        *,
        fps: int = 15,
        gop: int = 300,
        bitrate: int = 512,
        read_only: bool = False,
        persists: bool = True,
        broken_channels: frozenset[int] = frozenset(),
    ) -> None:
        self.read_only = read_only
        self.persists = persists
        self.broken_channels = broken_channels
        self.set_calls: list[dict[str, str]] = []
        self.table: dict[str, str] = {}
        for idx in range(channels):
            pre = f"table.Encode[{idx}].ExtraFormat[0].Video"
            self.table[f"{pre}.FPS"] = str(fps)
            self.table[f"{pre}.GOP"] = str(gop)
            self.table[f"{pre}.BitRate"] = str(bitrate)
            self.table[f"{pre}.Width"] = "704"
            self.table[f"{pre}.Height"] = "576"
            self.table[f"{pre}.Compression"] = "H.264"
            main = f"table.Encode[{idx}].MainFormat[0].Video"
            self.table[f"{main}.GOP"] = "50"

    def __call__(self, _method: str, url: str, **_kwargs: Any) -> HttpResponse:
        """Answer one CGI request."""
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        action = query.get("action")
        if parts.path.endswith("configManager.cgi") and action == "getConfig":
            lines = []
            for key, value in self.table.items():
                match = re.match(r"table\.Encode\[(\d+)\]", key)
                if match and int(match.group(1)) + 1 in self.broken_channels:
                    continue
                lines.append(f"{key}={value}")
            return HttpResponse(200, "\n".join(lines))
        if parts.path.endswith("configManager.cgi") and action == "setConfig":
            writes = {unquote(k): v for k, v in query.items() if k != "action"}
            self.set_calls.append(writes)
            if self.read_only:
                return HttpResponse(200, "Error")
            if self.persists:
                for key, value in writes.items():
                    self.table[f"table.{key}"] = value
            return HttpResponse(200, "OK")
        return HttpResponse(404, "Not Found")


class FakeHikvisionCamera:
    """In-memory Hikvision ISAPI device."""

    _TEMPLATE = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<StreamingChannel xmlns="http://www.hikvision.com/ver20/XMLSchema">'
        "<id>{cid}</id><Video><videoCodecType>H.264</videoCodecType>"
        "<videoResolutionWidth>640</videoResolutionWidth>"
        "<videoResolutionHeight>360</videoResolutionHeight>"
        "<constantBitRate>512</constantBitRate>"
        "<maxFrameRate>{fps}</maxFrameRate>"
        "<GovLength>{gop}</GovLength></Video></StreamingChannel>"
    )

    def __init__(self, channels: int = 1, *, fps: int = 20, gop: int = 200) -> None:
        self.docs = {
            f"{ch}02": self._TEMPLATE.format(cid=f"{ch}02", fps=fps * 100, gop=gop)
            for ch in range(1, channels + 1)
        }
        self.put_bodies: list[str] = []

    def __call__(
        self, method: str, url: str, *, data: str | None = None, **_kwargs: Any
    ) -> HttpResponse:
        """Answer one ISAPI request."""
        path = urlsplit(url).path
        if path == "/ISAPI/System/deviceInfo":
            return HttpResponse(200, "<DeviceInfo><model>X</model></DeviceInfo>")
        if path == "/ISAPI/Streaming/channels" and method == "GET":
            ids = []
            for sub_id in self.docs:
                ids.extend([f"<id>{int(sub_id) - 1}</id>", f"<id>{sub_id}</id>"])
            return HttpResponse(
                200, f"<StreamingChannelList>{''.join(ids)}</StreamingChannelList>"
            )
        match = re.match(r"/ISAPI/Streaming/channels/(\d+)$", path)
        if match and match.group(1) in self.docs:
            cid = match.group(1)
            if method == "GET":
                return HttpResponse(200, self.docs[cid])
            if method == "PUT" and data is not None:
                self.put_bodies.append(data)
                self.docs[cid] = data
                return HttpResponse(200, "<ResponseStatus>OK</ResponseStatus>")
        return HttpResponse(404, "")


class FakeUniviewNvr:
    """In-memory Uniview LAPI device (recorder with N channels or one camera)."""

    def __init__(
        self,
        channels: int,
        *,
        fps: int = 15,
        gop: int = 300,
        standalone: bool = False,
        persists: bool = True,
        reject_writes: bool = False,
    ) -> None:
        self.standalone = standalone
        self.persists = persists
        self.reject_writes = reject_writes
        self.puts: list[dict[str, Any]] = []
        ids = [0] if standalone else list(range(1, channels + 1))
        self.streams: dict[int, dict[str, Any]] = {
            ch: {
                "Nums": 2,
                "VideoStreamInfos": [
                    {
                        "ID": 1,
                        "StreamType": 0,
                        "Enabled": 1,
                        "VideoEncodeInfo": {
                            "FrameRate": 25,
                            "IFrameInterval": 50,
                            "BitRate": 2048,
                            "Resolution": {"Width": 1920, "Height": 1080},
                        },
                    },
                    {
                        "ID": 2,
                        "StreamType": 1,
                        "Enabled": 1,
                        "VideoEncodeInfo": {
                            "FrameRate": fps,
                            "IFrameInterval": gop,
                            "BitRate": 512,
                            "ImageQuality": 0,
                            "Resolution": {"Width": 704, "Height": 576},
                        },
                    },
                ],
            }
            for ch in ids
        }

    @staticmethod
    def _reply(url: str, data: dict[str, Any] | None) -> HttpResponse:
        status = 0 if data is not None else 65535
        body = {
            "Response": {
                "ResponseURL": urlsplit(url).path,
                "StatusCode": status,
                "StatusString": "Succeed" if data is not None else "Failure",
                "Data": data or {},
            }
        }
        return HttpResponse(200 if data is not None else 599, json.dumps(body))

    def __call__(
        self, method: str, url: str, *, data: str | None = None, **_kwargs: Any
    ) -> HttpResponse:
        """Answer one LAPI request."""
        path = urlsplit(url).path
        if path == "/LAPI/V1.0/System/DeviceInfo":
            return self._reply(url, {"DeviceModel": "SYNTHETIC-UNV"})
        if path == "/LAPI/V1.0/Channels/System/ChannelDetailInfos":
            if self.standalone:
                return self._reply(url, None)
            infos = [{"ID": ch, "StreamNums": 2} for ch in self.streams]
            return self._reply(url, {"Nums": len(infos), "DetailInfos": infos})
        match = re.fullmatch(r"/LAPI/V1\.0/Channels/(\d+)/Media/Video/Streams", path)
        if match and int(match.group(1)) in self.streams:
            channel = int(match.group(1))
            if method == "GET":
                return self._reply(url, self.streams[channel])
            if method == "PUT" and data is not None:
                self.puts.append(json.loads(data))
                if self.reject_writes:
                    return self._reply(url, None)
                if self.persists:
                    self.streams[channel] = json.loads(data)
                return self._reply(url, {})
        return self._reply(url, None)


def _offline_transport(_method: str, _url: str, **_kwargs: Any) -> HttpResponse:
    raise ConnectionError("connection refused")


def _unknown_device(_method: str, _url: str, **_kwargs: Any) -> HttpResponse:
    return HttpResponse(404, "Not Found")


# --------------------------------------------------------------------------
# Topology (Track 2.4)
# --------------------------------------------------------------------------


def _write_config(path: Path, cameras: dict[str, dict[str, Any]]) -> str:
    lines = ["ffmpeg:", "  camera:"]
    if not cameras:
        lines = ["ffmpeg:", "  camera: {}"]
    for cam_id, cfg in cameras.items():
        lines.append(f"    {cam_id}:")
        lines.extend(f"      {key}: {value}" for key, value in cfg.items())
    cfg_file = path / "config.yaml"
    cfg_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(cfg_file)


def test_classify_device_role_counts() -> None:
    """Several channels on one host is an NVR; anything else is standalone."""
    assert classify_device_role({"camera_count": 16}) is DeviceRole.NVR
    assert classify_device_role({"camera_count": 2}) is DeviceRole.NVR
    assert classify_device_role({"camera_count": 1}) is DeviceRole.STANDALONE
    assert classify_device_role({"camera_count": 0}) is DeviceRole.STANDALONE
    assert classify_device_role({"camera_count": "bad"}) is DeviceRole.STANDALONE
    assert classify_device_role({}) is DeviceRole.STANDALONE


def test_detect_topology_zero_cameras(tmp_path: Path) -> None:
    """A fresh install (or a missing config) yields no devices."""
    assert detect_topology(_write_config(tmp_path, {})) == []
    assert detect_topology(str(tmp_path / "missing.yaml")) == []


def test_detect_topology_mixed_nvr_and_standalone(tmp_path: Path) -> None:
    """An NVR's channels group into one device next to a lone camera."""
    cameras: dict[str, dict[str, Any]] = {
        f"nvr_ch{ch}": {"host": "10.20.30.40", "port": 554, "path": f"/c/{ch}/sub"}
        for ch in range(1, 5)
    }
    cameras["lone_cam"] = {"host": "10.20.30.99", "port": 554, "path": "/live"}

    devices = detect_topology(_write_config(tmp_path, cameras))
    by_host = {d["host"]: d for d in devices}
    assert by_host["10.20.30.40"]["role"] == "nvr"
    assert by_host["10.20.30.40"]["camera_count"] == 4
    assert by_host["10.20.30.99"]["role"] == "standalone"
    assert by_host["10.20.30.99"]["camera_count"] == 1


# --------------------------------------------------------------------------
# Adapter selection
# --------------------------------------------------------------------------


def test_brand_hint_orders_probes_but_device_must_answer() -> None:
    """A hint is tried first, but an unreachable device never gets an adapter."""
    assert (
        resolve_adapter(
            host="h", brand="CP PLUS International", transport=_offline_transport
        )
        is None
    )
    assert isinstance(
        resolve_adapter(host="h", brand="HIKVISION", transport=FakeHikvisionCamera()),
        HikvisionControlAdapter,
    )


def test_oem_brand_hint_falls_through_to_real_dialect() -> None:
    """A CP Plus recorder on Uniview firmware resolves to Uniview, not Dahua."""
    adapter = resolve_adapter(host="h", brand="CPPLUS", transport=FakeUniviewNvr(3))
    assert isinstance(adapter, UniviewControlAdapter)
    adapter = resolve_adapter(host="h", brand="CPPLUS", transport=FakeDahuaNvr(2))
    assert isinstance(adapter, DahuaControlAdapter)


def test_resolve_adapter_by_probe() -> None:
    """Without a hint, the first adapter whose native API answers wins."""
    assert isinstance(
        resolve_adapter(host="h", transport=FakeDahuaNvr(2)), DahuaControlAdapter
    )
    assert isinstance(
        resolve_adapter(host="h", transport=FakeHikvisionCamera()),
        HikvisionControlAdapter,
    )


def test_resolve_adapter_unsupported_or_offline() -> None:
    """Unknown or unreachable devices resolve to no adapter, never raise."""
    assert resolve_adapter(host="h", transport=_unknown_device) is None
    assert resolve_adapter(host="h", transport=_offline_transport) is None


def test_adapter_uses_http_port_not_rtsp() -> None:
    """Native APIs go to the HTTP port (default 80, overridable)."""
    seen: list[str] = []

    def spy(_method: str, url: str, **_kwargs: Any) -> HttpResponse:
        seen.append(url)
        return HttpResponse(404, "")

    DahuaControlAdapter(host="h", transport=spy).probe()
    DahuaControlAdapter(host="h", http_port=8080, transport=spy).probe()
    assert seen[0].startswith("http://h:80/")
    assert seen[1].startswith("http://h:8080/")


# --------------------------------------------------------------------------
# Native short-GOP orchestration (Track 2.5)
# --------------------------------------------------------------------------


def test_dahua_long_gop_is_shortened_and_verified() -> None:
    """A 20s substream GOP becomes ~1s, verified by read-back, GOP only."""
    nvr = FakeDahuaNvr(4, fps=15, gop=300)
    result = apply_short_gop_native(host="h", channels=[1, 2, 3, 4], transport=nvr)

    assert result["supported"] is True
    assert result["adapter"] == "dahua"
    assert result["updated_count"] == 4
    assert result["failed_count"] == 0
    for entry in result["results"]:
        assert entry["outcome"] == "applied"
        assert entry["verified"] is True
        assert entry["applied"] == {"gop": 15}
        assert entry["before"]["gov_length"] == 300
        assert entry["after"]["gov_length"] == 15
    for call in nvr.set_calls:
        assert all(key.endswith(".GOP") for key in call)
    assert nvr.table["table.Encode[0].MainFormat[0].Video.GOP"] == "50"


def test_already_optimal_channel_is_not_rewritten() -> None:
    """Reconcile never rewrites a channel that is already short-GOP."""
    nvr = FakeDahuaNvr(2, fps=15, gop=15)
    result = apply_short_gop_native(host="h", channels=[1, 2], transport=nvr)
    assert result["skipped_count"] == 2
    assert result["updated_count"] == 0
    assert nvr.set_calls == []


def test_shorter_than_target_gop_is_left_alone() -> None:
    """A GOP already below the target is never lengthened."""
    nvr = FakeDahuaNvr(1, fps=25, gop=10)
    result = apply_short_gop_native(host="h", channels=[1], transport=nvr)
    assert result["results"][0]["outcome"] == "already_optimal"
    assert nvr.set_calls == []


def test_read_only_device_reports_rejection_with_guidance() -> None:
    """A device that refuses the write gets the one-time menu guidance."""
    nvr = FakeDahuaNvr(2, read_only=True)
    result = apply_short_gop_native(host="h", channels=[1, 2], transport=nvr)
    assert result["failed_count"] == 2
    for entry in result["results"]:
        assert entry["outcome"] == "write_rejected"
        assert "GOP" in entry["error"]


def test_accepted_but_not_persisted_is_flagged() -> None:
    """Read-back catches a device that says OK but keeps the old value."""
    nvr = FakeDahuaNvr(1, persists=False)
    result = apply_short_gop_native(host="h", channels=[1], transport=nvr)
    entry = result["results"][0]
    assert entry["ok"] is False
    assert entry["outcome"] == "not_persisted"
    assert entry["verified"] is False


def test_unknown_fps_refuses_to_guess() -> None:
    """With no known frame rate there is no safe GOP, so nothing is written."""
    nvr = FakeDahuaNvr(1)
    nvr.table["table.Encode[0].ExtraFormat[0].Video.FPS"] = "0"
    result = apply_short_gop_native(host="h", channels=[1], transport=nvr)
    assert result["results"][0]["outcome"] == "insufficient_state"
    assert nvr.set_calls == []


def test_one_bad_channel_does_not_block_others() -> None:
    """Per-channel fault isolation."""
    nvr = FakeDahuaNvr(3, broken_channels=frozenset({2}))
    result = apply_short_gop_native(host="h", channels=[1, 2, 3], transport=nvr)
    outcomes = {e["channel"]: e["outcome"] for e in result["results"]}
    assert outcomes == {1: "applied", 2: "read_failed", 3: "applied"}


def test_include_bitrate_is_opt_in() -> None:
    """Bitrate is only lowered when explicitly requested."""
    nvr = FakeDahuaNvr(1, fps=15, gop=300, bitrate=1024)
    result = apply_short_gop_native(
        host="h", channels=[1], transport=nvr, include_bitrate=True
    )
    assert result["results"][0]["applied"] == {"gop": 15, "bitrate_kbps": 384}


def test_unsupported_device_returns_operator_guide() -> None:
    """No native adapter: supported is False with guidance, not an error."""
    result = apply_short_gop_native(host="h", channels=[1], transport=_unknown_device)
    assert result["supported"] is False
    assert result["adapter"] is None
    assert "GOP" in result["guidance"]
    assert result["results"] == []


def test_dahua_list_channels_reads_device_truth() -> None:
    """Channels come from the device's own Encode table, 1-based."""
    nvr = FakeDahuaNvr(16)
    assert DahuaControlAdapter(host="h", transport=nvr).list_channels() == list(
        range(1, 17)
    )
    offline = DahuaControlAdapter(host="h", transport=_unknown_device)
    assert offline.list_channels() == []


def test_hikvision_list_channels_keeps_substreams_only() -> None:
    """Only ``<ch>02`` ids count; ``<ch>01`` main streams are ignored."""
    cam = FakeHikvisionCamera(channels=3)
    adapter = HikvisionControlAdapter(host="h", transport=cam)
    assert adapter.list_channels() == [1, 2, 3]


def test_omitted_channels_covers_every_device_channel() -> None:
    """One click optimizes all channels the NVR reports, whatever N is."""
    nvr = FakeDahuaNvr(6, fps=12, gop=240)
    result = apply_short_gop_native(host="h", transport=nvr)
    assert [e["channel"] for e in result["results"]] == [1, 2, 3, 4, 5, 6]
    assert result["updated_count"] == 6
    assert all(e["applied"] == {"gop": 12} for e in result["results"])


def test_zero_channels_is_a_clean_noop() -> None:
    """An empty channel list touches nothing."""
    nvr = FakeDahuaNvr(2)
    result = apply_short_gop_native(host="h", channels=[], transport=nvr)
    assert result["results"] == []
    assert nvr.set_calls == []


def test_hikvision_gop_write_preserves_other_fields() -> None:
    """ISAPI write edits GovLength and leaves every other field untouched."""
    cam = FakeHikvisionCamera(fps=20, gop=200)
    result = apply_short_gop_native(host="h", channels=[1], transport=cam)
    entry = result["results"][0]
    assert result["adapter"] == "hikvision"
    assert entry["outcome"] == "applied"
    assert entry["applied"] == {"gop": 20}
    body = cam.put_bodies[0]
    assert "<GovLength>20</GovLength>" in body
    assert "<maxFrameRate>2000</maxFrameRate>" in body
    assert "<constantBitRate>512</constantBitRate>" in body
    assert "<videoResolutionWidth>640</videoResolutionWidth>" in body


@pytest.mark.parametrize("channel", [1, 12])
def test_hikvision_substream_channel_id(channel: int) -> None:
    """Channel N's substream is ISAPI streaming channel N02."""
    seen: list[str] = []

    def spy(_method: str, url: str, **_kwargs: Any) -> HttpResponse:
        seen.append(urlsplit(url).path)
        return HttpResponse(404, "")

    HikvisionControlAdapter(host="h", transport=spy).get_substream_encoding(channel)
    assert seen == [f"/ISAPI/Streaming/channels/{channel}02"]


# --------------------------------------------------------------------------
# Uniview LAPI
# --------------------------------------------------------------------------


def test_uniview_reads_channels_and_substream() -> None:
    """Channels come from the recorder; reads pick the StreamType-1 substream."""
    adapter = resolve_adapter(host="h", transport=FakeUniviewNvr(16, fps=25, gop=50))
    assert isinstance(adapter, UniviewControlAdapter)
    assert adapter.list_channels() == list(range(1, 17))
    enc = adapter.get_substream_encoding(7)
    assert enc is not None
    assert (enc.fps, enc.gop, enc.width, enc.height) == (25, 50, 704, 576)
    assert enc.keyframe_interval_sec() == 2.0
    assert adapter.get_substream_encoding(99) is None


def test_uniview_standalone_camera_uses_channel_zero() -> None:
    """A single Uniview camera (no channel list) exposes channel 0."""
    adapter = resolve_adapter(host="h", transport=FakeUniviewNvr(1, standalone=True))
    assert isinstance(adapter, UniviewControlAdapter)
    assert adapter.list_channels() == [0]


def test_uniview_long_gop_shortened_main_stream_untouched() -> None:
    """GOP-only write via PUT, verified by read-back; main stream preserved."""
    nvr = FakeUniviewNvr(2, fps=15, gop=300)
    result = apply_short_gop_native(host="h", transport=nvr)
    assert result["adapter"] == "uniview"
    assert result["updated_count"] == 2
    assert all(entry["verified"] for entry in result["results"])
    for body in nvr.puts:
        main, sub = body["VideoStreamInfos"]
        assert main["VideoEncodeInfo"]["IFrameInterval"] == 50
        assert main["VideoEncodeInfo"]["BitRate"] == 2048
        assert sub["VideoEncodeInfo"]["IFrameInterval"] == 15
        assert sub["VideoEncodeInfo"]["BitRate"] == 512
        assert sub["VideoEncodeInfo"]["ImageQuality"] == 0


def test_uniview_rejected_or_ignored_write_is_reported() -> None:
    """A LAPI failure or a silently ignored write is never reported as applied."""
    rejected = apply_short_gop_native(
        host="h", channels=[1], transport=FakeUniviewNvr(1, reject_writes=True)
    )
    assert rejected["results"][0]["outcome"] == "write_rejected"
    ignored = apply_short_gop_native(
        host="h", channels=[1], transport=FakeUniviewNvr(1, persists=False)
    )
    assert ignored["results"][0]["outcome"] == "not_persisted"
