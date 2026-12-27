"""Tests for ONVIF stream encoder inspection and substream optimization."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

from tns.helpers.onvif_encoder import (
    apply_onvif_encoder_updates,
    compute_recommended_substream_target,
    get_onvif_encoder_configs,
    list_onvif_devices_from_config,
    optimize_onvif_substreams,
    resolve_device_credentials_from_config,
)

if TYPE_CHECKING:
    from pathlib import Path


def _make_vec(
    token: str,
    width: int,
    height: int,
    fps: int,
    bitrate: int,
    gov: int,
    encoding: str = "H264",
) -> SimpleNamespace:
    """Create a Zeep-like VideoEncoderConfiguration stub."""
    return SimpleNamespace(
        token=token,
        Name=f"vec_{token}",
        Encoding=encoding,
        Resolution=SimpleNamespace(Width=width, Height=height),
        RateControl=SimpleNamespace(
            FrameRateLimit=fps, BitrateLimit=bitrate, EncodingInterval=1
        ),
        H264=SimpleNamespace(GovLength=gov, H264Profile="Main"),
        Quality=4.0,
    )


def _make_profile(
    token: str, name: str, source_token: str, vec: SimpleNamespace
) -> SimpleNamespace:
    """Create a Zeep-like ONVIF Media profile stub."""
    return SimpleNamespace(
        token=token,
        Name=name,
        VideoSourceConfiguration=SimpleNamespace(
            SourceToken=source_token, Name=f"Channel {source_token}"
        ),
        VideoEncoderConfiguration=vec,
    )


def test_compute_recommended_substream_target_clamps_ranges() -> None:
    """Target GOP, bitrate, and resolution respect device-reported bounds."""
    enc = {
        "fps": 15,
        "bitrate_kbps": 1024,
        "gov_length": 50,
        "width": 1280,
        "height": 720,
        "options": {
            "gov_min": 25,
            "gov_max": 150,
            "fps_min": 1,
            "fps_max": 30,
            "bitrate_min": 64,
            "bitrate_max": 4096,
            "resolutions": [
                {"width": 352, "height": 288},
                {"width": 704, "height": 576},
                {"width": 1280, "height": 720},
            ],
        },
    }
    target = compute_recommended_substream_target(
        enc, target_gop_seconds=1.0, max_bitrate_kbps=384, max_width=720
    )
    assert target["gov_length"] == 25  # clamped to gov_min=25
    assert target["bitrate_kbps"] == 384
    assert target["width"] == 704
    assert target["height"] == 576
    assert target["changed"] is True

    # Already optimal substream reports changed=False
    optimal = {
        "fps": 25,
        "bitrate_kbps": 256,
        "gov_length": 25,
        "width": 352,
        "height": 288,
        "options": {
            "gov_min": 25,
            "gov_max": 150,
            "bitrate_min": 64,
            "bitrate_max": 2048,
        },
    }
    res = compute_recommended_substream_target(optimal)
    assert res["gov_length"] == 25
    assert res["bitrate_kbps"] == 256
    assert res["changed"] is False


NVR_HOST = "192.0.2.10"
CAM_HOST = "192.0.2.20"


def _write_config(tmp_path: Path, text: str) -> str:
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(text, encoding="utf-8")
    return str(cfg_file)


def test_list_devices_and_resolve_credentials_from_config(tmp_path: Path) -> None:
    """Saved ONVIF entries (onvif.cameras, no host) give the port and login."""
    cfg = _write_config(
        tmp_path,
        "ffmpeg:\n"
        "  camera:\n"
        "    nvr_ch1:\n"
        "      name: Entry\n"
        f"      host: {NVR_HOST}\n"
        "      username: admin\n"
        "      password: secret123\n"
        "    nvr_ch2:\n"
        "      name: Hall\n"
        f"      host: {NVR_HOST}\n"
        "      username: admin\n"
        "      password: secret123\n"
        "onvif:\n"
        "  cameras:\n"
        "    nvr_ch1:\n"
        "      port: 80\n"
        "      username: admin\n"
        "      password: secret123\n",
    )

    devices = list_onvif_devices_from_config(cfg)
    assert len(devices) == 1
    nvr = devices[0]
    assert nvr["host"] == NVR_HOST
    assert nvr["port"] == 80
    assert nvr["camera_count"] == 2
    assert nvr["has_onvif_config"] is True
    assert nvr["has_credentials"] is True
    assert "password" not in nvr

    user, pwd, port, use_https = resolve_device_credentials_from_config(cfg, NVR_HOST)
    assert (user, pwd, port, use_https) == ("admin", "secret123", 80, False)


def test_separate_onvif_login_and_port(tmp_path: Path) -> None:
    """A camera with its own ONVIF user and port: each caller gets the right one."""
    (tmp_path / "secrets.yaml").write_text("onvif_pw: onvif-secret\n", encoding="utf-8")
    cfg = _write_config(
        tmp_path,
        "ffmpeg:\n"
        "  camera:\n"
        "    lobby:\n"
        f"      host: {CAM_HOST}\n"
        "      username: webadmin\n"
        "      password: web-secret\n"
        "onvif:\n"
        "  cameras:\n"
        "    lobby:\n"
        "      port: 8899\n"
        "      username: onvifuser\n"
        "      password: !secret onvif_pw\n",
    )

    devices = list_onvif_devices_from_config(cfg)
    assert [(d["host"], d["port"]) for d in devices] == [(CAM_HOST, 8899)]

    assert resolve_device_credentials_from_config(cfg, CAM_HOST, login="onvif") == (
        "onvifuser",
        "onvif-secret",
        8899,
        False,
    )
    assert resolve_device_credentials_from_config(cfg, CAM_HOST) == (
        "webadmin",
        "web-secret",
        8899,
        False,
    )


def test_login_falls_back_when_preferred_one_is_empty(tmp_path: Path) -> None:
    """No ONVIF entry: ONVIF callers still get the camera login; no port guessed."""
    cfg = _write_config(
        tmp_path,
        "ffmpeg:\n"
        "  camera:\n"
        "    gate:\n"
        f"      host: {CAM_HOST}\n"
        "      username: admin\n"
        "      password: cam-secret\n",
    )
    assert resolve_device_credentials_from_config(cfg, CAM_HOST, login="onvif") == (
        "admin",
        "cam-secret",
        None,
        False,
    )
    assert resolve_device_credentials_from_config(cfg, "192.0.2.99") == (
        "",
        "",
        None,
        False,
    )


def test_nvr_with_onvif_on_some_channels_stays_one_device(tmp_path: Path) -> None:
    """Channels without their own ONVIF entry join the host's device."""
    cams = "".join(
        f"    ch{n}:\n      host: {NVR_HOST}\n      username: admin\n"
        for n in range(1, 4)
    )
    cfg = _write_config(
        tmp_path,
        "ffmpeg:\n  camera:\n"
        + cams
        + "onvif:\n  cameras:\n    ch1:\n      port: 80\n    ch2:\n      port: 80\n",
    )
    devices = list_onvif_devices_from_config(cfg)
    assert len(devices) == 1
    assert devices[0]["port"] == 80
    assert devices[0]["camera_count"] == 3


def test_get_update_and_optimize_substreams_via_onvif_media() -> None:
    """Encoder read, update, and 1-click optimize call ONVIF Media methods."""
    vec_main = _make_vec("00100", 1920, 1080, 25, 4096, 50)
    vec_sub1 = _make_vec("00101", 704, 576, 15, 1024, 50)
    vec_sub2 = _make_vec("00102", 352, 288, 15, 128, 30)

    profiles = [
        _make_profile("p1_s0", "MediaProfile_Channel1_MainStream", "1", vec_main),
        _make_profile("p1_s1", "MediaProfile_Channel1_SubStream1", "1", vec_sub1),
        _make_profile("p1_s2", "MediaProfile_Channel1_SubStream2", "1", vec_sub2),
    ]
    opts_stub = SimpleNamespace(
        H264=SimpleNamespace(
            GovLengthRange=SimpleNamespace(Min=25, Max=150),
            FrameRateRange=SimpleNamespace(Min=1, Max=30),
            ResolutionsAvailable=SimpleNamespace(Width=704, Height=576),
        ),
        Extension=SimpleNamespace(
            H264=SimpleNamespace(BitrateRange=SimpleNamespace(Min=64, Max=4096))
        ),
    )

    media = MagicMock()
    media.GetProfiles.return_value = profiles
    media.GetVideoEncoderConfigurations.return_value = [vec_main, vec_sub1, vec_sub2]
    media.GetVideoEncoderConfigurationOptions.return_value = opts_stub

    client = MagicMock()
    with (
        patch(
            "tns.helpers.onvif_encoder._connect_onvif_media",
            return_value=(client, media, 80),
        ),
        patch(
            "tns.helpers.onvif_encoder._read_device_info",
            return_value={"manufacturer": "CPPLUS", "model": "CP-VNR-3216"},
        ),
    ):
        snap = get_onvif_encoder_configs(host="192.168.11.75", port=80)
        assert snap["substream_count"] == 1
        assert snap["optimizable_count"] == 1
        sub_entry = next(e for e in snap["encoders"] if e["encoder_token"] == "00101")
        assert sub_entry["channel_index"] == 1
        assert isinstance(sub_entry["channel_index"], int)
        assert sub_entry["stream_role"] == "sub"
        assert sub_entry["gov_length"] == 50
        assert sub_entry["bitrate_kbps"] == 1024
        assert sub_entry["options"]["gov_min"] == 25

        opt_res = optimize_onvif_substreams(
            host="192.168.11.75",
            port=80,
            target_gop_seconds=1.0,
            max_bitrate_kbps=384,
        )
        assert opt_res["optimized_count"] == 1
        assert opt_res["failed_count"] == 0
        assert vec_sub1.H264.GovLength == 25
        assert vec_sub1.RateControl.BitrateLimit == 384
        media.SetVideoEncoderConfiguration.assert_called_once_with(
            Configuration=vec_sub1,
            ForcePersistence=True,
        )

        # Explicit update of unknown token reports failure gracefully
        upd_res: dict[str, Any] = apply_onvif_encoder_updates(
            host="192.168.11.75",
            port=80,
            updates=[{"encoder_token": "missing_tok", "gov_length": 25}],
        )
        assert upd_res["updated_count"] == 0
        assert upd_res["failed_count"] == 1


def test_resolution_ranking_and_transport_abort_circuit_breaker() -> None:
    """Profiles without main/sub names rank by resolution, and drops abort batch."""
    vec_4k = _make_vec("v1", 2560, 1440, 20, 4096, 40)
    vec_sd = _make_vec("v2", 640, 360, 15, 1024, 50)
    # Hikvision-style generic names without 'Main'/'Sub'
    profiles = [
        _make_profile("Profile_1", "Profile_1", "VideoSource_1", vec_4k),
        _make_profile("Profile_2", "Profile_2", "VideoSource_1", vec_sd),
    ]
    media = MagicMock()
    media.GetProfiles.return_value = profiles
    media.GetVideoEncoderConfigurations.return_value = [vec_4k, vec_sd]
    media.GetVideoEncoderConfigurationOptions.return_value = None
    media.SetVideoEncoderConfiguration.side_effect = RuntimeError(
        "Protocol Error: ('Connection aborted.', RemoteDisconnected('closed'))"
    )
    client = MagicMock()

    with (
        patch(
            "tns.helpers.onvif_encoder._connect_onvif_media",
            return_value=(client, media, 80),
        ),
        patch("tns.helpers.onvif_encoder._read_device_info", return_value={}),
    ):
        snap = get_onvif_encoder_configs(host="192.168.1.50", port=80)
        roles = {e["encoder_token"]: e["stream_role"] for e in snap["encoders"]}
        assert roles == {"v1": "main", "v2": "sub"}
        assert snap["substream_count"] == 1

        # Circuit breaker stops immediately after the first dropped write
        res = apply_onvif_encoder_updates(
            host="192.168.1.50",
            port=80,
            updates=[
                {"encoder_token": "v2", "gov_length": 25},
                {"encoder_token": "v1", "gov_length": 25},
            ],
        )
        assert res["aborted"] is True
        assert res["updated_count"] == 0
        assert res["failed_count"] == 2
        assert "read-only" in (res["abort_reason"] or "").lower()
        assert media.SetVideoEncoderConfiguration.call_count == 1


def test_secret_tag_resolution_and_media2_fallback(tmp_path: Path) -> None:
    """!secret tags resolve via secrets.yaml and Media2 handles H.265 GovLength."""
    (tmp_path / "secrets.yaml").write_text("nvr_pass: topsecret\n", encoding="utf-8")
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "onvif:\n"
        "  camera:\n"
        "    cam1:\n"
        "      host: 192.168.1.60\n"
        "      port: 2020\n"
        "      username: admin\n"
        "      password: !secret nvr_pass\n",
        encoding="utf-8",
    )
    user, pwd, port, _ = resolve_device_credentials_from_config(
        str(cfg), "192.168.1.60", target_port=2020
    )
    assert user == "admin"
    assert pwd == "topsecret"
    assert port == 2020

    # Media2 fallback when Media v1 returns empty profiles
    vec_h265 = SimpleNamespace(
        token="m2_sub",
        Name="H265_Sub",
        Encoding="H265",
        Resolution=SimpleNamespace(Width=640, Height=360),
        RateControl=SimpleNamespace(FrameRateLimit=15, BitrateLimit=768),
        GovLength=60,
        Quality=4.0,
    )
    m2_profile = SimpleNamespace(
        token="p_sub",
        Name="SubStream",
        Configurations=SimpleNamespace(
            VideoEncoder=vec_h265,
            VideoSource=SimpleNamespace(SourceToken="vs1", Name="Channel 1"),
        ),
    )
    media1 = MagicMock()
    media1.GetProfiles.return_value = []
    media1.GetVideoEncoderConfigurations.return_value = []
    media2 = MagicMock()
    media2.GetProfiles.return_value = [m2_profile]
    media2.GetVideoEncoderConfigurations.return_value = [vec_h265]
    media2.GetVideoEncoderConfigurationOptions.return_value = [
        SimpleNamespace(
            Encoding="H265",
            GovLengthRange=SimpleNamespace(Min=15, Max=150),
            BitrateRange=SimpleNamespace(Min=64, Max=4096),
            FrameRatesSupported=[15, 25],
            ResolutionsAvailable=[SimpleNamespace(Width=640, Height=360)],
        )
    ]
    client = MagicMock()
    client.media2.return_value = media2

    with (
        patch(
            "tns.helpers.onvif_encoder._connect_onvif_media",
            return_value=(client, media1, 80),
        ),
        patch("tns.helpers.onvif_encoder._read_device_info", return_value={}),
    ):
        snap = get_onvif_encoder_configs(host="192.168.1.60", port=80)
        assert snap["media_version"] == "v2"
        assert snap["encoders"][0]["encoding"] == "H265"
        assert snap["encoders"][0]["gov_length"] == 60

        opt = optimize_onvif_substreams(host="192.168.1.60", port=80)
        assert opt["optimized_count"] == 1
        assert vec_h265.GovLength == 15
        assert vec_h265.RateControl.BitrateLimit == 384
        media2.SetVideoEncoderConfiguration.assert_called_once_with(
            Configuration=vec_h265
        )
