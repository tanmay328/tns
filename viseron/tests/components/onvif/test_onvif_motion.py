"""Tests for shared per-host ONVIF PullPoint motion detection and demand gating."""

from __future__ import annotations

import os
import threading
import time
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from ruamel.yaml import YAML

import tns.config as tns_config_module
import tns.helpers.storage as storage_module
from tns.components.ffmpeg.camera import (
    CAMERA_SCHEMA as FFMPEG_CAMERA_SCHEMA,
    Camera,
    camera_requires_ffmpeg_pipeline,
    camera_requires_frame_reader,
)
from tns.components.go2rtc.const import COMPONENT as GO2RTC_COMPONENT
from tns.components.nvr.const import OBJECT_DETECTOR
from tns.components.nvr.nvr import NVR
from tns.components.onvif import (
    COMPONENT as ONVIF_COMPONENT,
    CONFIG_SCHEMA as ONVIF_CONFIG_SCHEMA,
    ONVIF,
    setup_domains as onvif_setup_domains,
    unload as onvif_unload,
)
from tns.components.onvif.motion_detector import ONVIFMotionDetector
from tns.components.registry import COMPONENT_REGISTRY
from tns.components.storage.const import COMPONENT as STORAGE_COMPONENT
from tns.components.storage.models import TriggerTypes
from tns.domain_registry import DomainState
from tns.domains.camera import EventFrameBytesData
from tns.domains.camera.const import (
    CONFIG_CONTINUOUS_RECORDING,
    CONFIG_RECORDER,
    DOMAIN as CAMERA_DOMAIN,
)
from tns.domains.camera.shared_frames import SharedFrame
from tns.domains.motion_detector.const import EVENT_MOTION_DETECTED
from tns.events import Event
from tns.helpers.config_validation import validate_config
from tns.helpers.recording_config import (
    get_recording_settings,
    update_recording_settings,
)
from tns.watchdog.thread_watchdog import RestartableThread, ThreadWatchDog

from tests.common import MockCamera, MockObjectDetector

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.conftest import MockTNS


def _wait_until(predicate: Any, timeout: float = 2.0, interval: float = 0.01) -> bool:
    """Poll predicate until truthy or timeout expires."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


def _make_zeep_motion_message(
    *,
    topic: str,
    source_name: str,
    source_value: str,
    data_name: str,
    data_value: str,
) -> SimpleNamespace:
    """Build a Zeep-shaped NotificationMessage payload."""
    return SimpleNamespace(
        Topic=SimpleNamespace(_value_1=topic),
        Message=SimpleNamespace(
            _value_1=SimpleNamespace(
                Source=SimpleNamespace(
                    SimpleItem=[SimpleNamespace(Name=source_name, Value=source_value)]
                ),
                Data=SimpleNamespace(
                    SimpleItem=[SimpleNamespace(Name=data_name, Value=data_value)]
                ),
            )
        ),
    )


def _make_xml_motion_message(
    *,
    topic: str,
    source_name: str,
    source_value: str,
    data_name: str,
    data_value: str,
) -> SimpleNamespace:
    """Build an ElementTree XML-backed NotificationMessage (xsd:any unparsed style)."""
    tt_ns = "http://www.onvif.org/ver10/schema"
    msg_el = ET.Element(f"{{{tt_ns}}}Message")
    src_el = ET.SubElement(msg_el, f"{{{tt_ns}}}Source")
    ET.SubElement(
        src_el,
        f"{{{tt_ns}}}SimpleItem",
        attrib={"Name": source_name, "Value": source_value},
    )
    data_el = ET.SubElement(msg_el, f"{{{tt_ns}}}Data")
    ET.SubElement(
        data_el,
        f"{{{tt_ns}}}SimpleItem",
        attrib={"Name": data_name, "Value": data_value},
    )
    return SimpleNamespace(
        Topic=SimpleNamespace(_value_1=topic),
        Message=SimpleNamespace(_value_1=msg_el),
    )


def _setup_mock_storage(vis: MockTNS, tmp_path: Any) -> None:
    """Point MockTNS storage paths at tmp_path and attach stub go2rtc."""
    storage = vis.data[STORAGE_COMPONENT]
    storage.get_event_clips_path.return_value = os.path.join(str(tmp_path), "clips")
    storage.get_segments_path.return_value = os.path.join(str(tmp_path), "segments")
    storage.get_thumbnails_path.return_value = os.path.join(str(tmp_path), "thumbs")
    storage.get_snapshots_path.return_value = os.path.join(
        str(tmp_path), "snapshots", "object"
    )
    storage.get_timelapse_path.return_value = None

    go2rtc = MagicMock()
    go2rtc.get_restream_rtsp_url.return_value = None
    vis.data[GO2RTC_COMPONENT] = go2rtc


@pytest.fixture(autouse=True)
def _isolate_env(tmp_path: Any, monkeypatch: Any) -> Iterator[None]:
    """Isolate storage, secrets, TEMP_DIR, and ThreadWatchDog across tests."""
    saved_items = ThreadWatchDog.registered_items[:]
    ThreadWatchDog.registered_items.clear()
    tns_dir = tmp_path / ".tns"
    tns_dir.mkdir(exist_ok=True)
    secrets_file = tmp_path / "secrets.yaml"
    temp_dir = os.path.join(str(tmp_path), "temp")
    monkeypatch.setattr(storage_module, "STORAGE_PATH", str(tns_dir))
    monkeypatch.setattr(tns_config_module, "SECRETS_PATH", str(secrets_file))
    with (
        patch("tns.domains.camera.TEMP_DIR", temp_dir),
        patch("tns.domains.camera.fragmenter.TEMP_DIR", temp_dir),
    ):
        try:
            yield
        finally:
            ThreadWatchDog.registered_items[:] = saved_items


def test_registry_and_setup_domains_register_onvif_motion_detector(
    vis: MockTNS,
) -> None:
    """Component registry exposes motion_detector domain and setup_domains wires it."""
    meta = COMPONENT_REGISTRY["onvif"]
    assert "motion_detector" in meta.domains
    assert "motion_detector" in meta.tags

    raw_cfg = {
        "onvif": {
            "cameras": {"front_cam": {"port": 80}},
            "motion_detector": {
                "cameras": {
                    "front_cam": {"trigger_event_recording": True, "fps": 1}
                }
            },
        }
    }
    validated = validate_config(ONVIF_CONFIG_SCHEMA, raw_cfg)

    with patch("tns.components.onvif.setup_domain") as mock_setup_domain:
        onvif_setup_domains(vis, validated)

    mock_setup_domain.assert_called_once()
    call_args = mock_setup_domain.call_args
    assert call_args.args[1] == ONVIF_COMPONENT
    assert call_args.args[2] == "motion_detector"
    assert call_args.kwargs["identifier"] == "front_cam"


def test_16_channel_nvr_shares_one_pullpoint_and_routes_channel_events(
    vis: MockTNS,
) -> None:
    """16 NVR channels share ONE PullPoint subscription and route ch 3 cleanly."""
    cameras_cfg: dict[str, Any] = {}
    motion_cams_cfg: dict[str, Any] = {}
    for ch in range(1, 17):
        cam_id = f"nvr_ch{ch}"
        MockCamera(
            vis=vis,
            identifier=cam_id,
            config={
                "host": "192.168.11.75",
                "port": 554,
                "path": f"/Streaming/Channels/{ch}01",
            },
        )
        cameras_cfg[cam_id] = {"port": 80, "username": "admin", "password": "pw"}
        motion_cams_cfg[cam_id] = {"trigger_event_recording": True}

    config = validate_config(
        ONVIF_CONFIG_SCHEMA,
        {
            "onvif": {
                "cameras": cameras_cfg,
                "motion_detector": {"cameras": motion_cams_cfg},
            }
        },
    )

    create_calls = 0
    unsubscribe_calls = 0
    pull_batches: list[list[Any]] = [
        [
            _make_zeep_motion_message(
                topic="tns1:RuleEngine/CellMotionDetector/Motion",
                source_name="VideoSourceConfigurationToken",
                source_value="00300",
                data_name="IsMotion",
                data_value="true",
            )
        ],
        [
            _make_xml_motion_message(
                topic="tns1:VideoSource/MotionAlarm",
                source_name="VideoSourceToken",
                source_value="VideoSource_7",
                data_name="State",
                data_value="1",
            ),
            _make_zeep_motion_message(
                topic="tns1:RuleEngine/CellMotionDetector/Motion",
                source_name="VideoSourceConfigurationToken",
                source_value="00300",
                data_name="IsMotion",
                data_value="false",
            ),
        ],
    ]
    batch_lock = threading.Lock()
    all_registered = threading.Event()
    batch_done = threading.Event()

    def _pull_messages(Timeout: Any = None, MessageLimit: Any = None) -> Any:  # noqa: N803, ARG001
        all_registered.wait(timeout=2.0)
        with batch_lock:
            if pull_batches:
                msgs = pull_batches.pop(0)
                if not pull_batches:
                    batch_done.set()
                return SimpleNamespace(NotificationMessage=msgs)
        time.sleep(0.02)
        return SimpleNamespace(NotificationMessage=[])

    def _unsubscribe() -> None:
        nonlocal unsubscribe_calls
        unsubscribe_calls += 1

    pullpoint_svc = MagicMock()
    pullpoint_svc.PullMessages.side_effect = _pull_messages
    pullpoint_svc.Unsubscribe.side_effect = _unsubscribe

    events_svc = MagicMock()
    events_svc.GetServiceCapabilities.return_value = SimpleNamespace(
        PullPointSupport=True
    )

    def _create_pullpoint(**_kwargs: Any) -> dict[str, Any]:
        nonlocal create_calls
        create_calls += 1
        return {
            "SubscriptionReference": {
                "Address": {"_value_1": "http://192.168.11.75:80/onvif/pullpoint"}
            }
        }

    events_svc.CreatePullPointSubscription.side_effect = _create_pullpoint

    fake_client = MagicMock()
    fake_client.events.return_value = events_svc
    fake_client.pullpoint.return_value = pullpoint_svc
    fake_client.subscription.return_value = MagicMock()

    with patch("onvif.ONVIFClient", return_value=fake_client):
        controller = ONVIF(vis, config["onvif"])
        detectors: dict[str, ONVIFMotionDetector] = {}
        for ch in range(1, 17):
            cam_id = f"nvr_ch{ch}"
            detectors[cam_id] = ONVIFMotionDetector(
                vis,
                config["onvif"]["motion_detector"],
                cam_id,
            )
        all_registered.set()

        assert len(controller._event_subscribers) == 1
        assert _wait_until(batch_done.is_set, timeout=3.0)
        assert _wait_until(
            lambda: (
                detectors["nvr_ch7"].motion_detected is True
                and detectors["nvr_ch3"].motion_detected is False
            ),
            timeout=2.0,
        )

        # Also test direct ch 3 pulse on the shared subscriber without touching others.
        subscriber = next(iter(controller._event_subscribers.values()))
        subscriber.process_messages(
            [
                _make_zeep_motion_message(
                    topic="tns1:RuleEngine/CellMotionDetector/Motion",
                    source_name="VideoSourceConfigurationToken",
                    source_value="00300",
                    data_name="IsMotion",
                    data_value="true",
                )
            ]
        )

        assert create_calls == 1
        assert detectors["nvr_ch3"].motion_detected is True
        for ch in range(1, 17):
            if ch in (3, 7):
                continue
            assert detectors[f"nvr_ch{ch}"].motion_detected is False
            assert detectors[f"nvr_ch{ch}"].active_motion_backend == "onvif"

        # Unrecognized token on multi-channel NVR must not fan out to all channels.
        subscriber.process_messages(
            [
                _make_zeep_motion_message(
                    topic="tns1:RuleEngine/CellMotionDetector/Motion",
                    source_name="VideoSourceConfigurationToken",
                    source_value="unknown_token",
                    data_name="IsMotion",
                    data_value="true",
                )
            ]
        )
        assert detectors["nvr_ch1"].motion_detected is False

        for det in detectors.values():
            det.unload()
        onvif_unload(vis)

    assert unsubscribe_calls >= 1


def test_pullpoint_rejection_falls_back_to_local_mog2_and_detects_motion(
    vis: MockTNS,
) -> None:
    """PullPoint fault/reset triggers mog2_fallback across channels."""
    frame_callbacks: dict[str, Any] = {}

    def _capture_listen(topic: str, callback: Any, **_kwargs: Any) -> Any:
        frame_callbacks[topic] = callback
        return lambda: frame_callbacks.pop(topic, None)

    vis.listen_event.side_effect = _capture_listen

    cam1 = MockCamera(
        vis=vis,
        identifier="nvr_ch1",
        config={"host": "192.168.11.75", "port": 554, "path": "/ch1/0"},
    )
    cam2 = MockCamera(
        vis=vis,
        identifier="nvr_ch2",
        config={"host": "192.168.11.75", "port": 554, "path": "/ch2/0"},
    )
    cam1.shared_frames = MagicMock()
    cam2.shared_frames = MagicMock()

    config = validate_config(
        ONVIF_CONFIG_SCHEMA,
        {
            "onvif": {
                "cameras": {
                    "nvr_ch1": {"port": 80, "username": "admin", "password": "pw"},
                    "nvr_ch2": {"port": 80, "username": "admin", "password": "pw"},
                },
                "motion_detector": {
                    "cameras": {
                        "nvr_ch1": {"trigger_event_recording": True},
                        "nvr_ch2": {"trigger_event_recording": True},
                    }
                },
            }
        },
    )

    events_svc = MagicMock()
    events_svc.GetServiceCapabilities.return_value = None
    events_svc.GetEventProperties.return_value = None
    events_svc.CreatePullPointSubscription.side_effect = ConnectionResetError(
        "WinError 10054 connection reset"
    )
    fake_client = MagicMock()
    fake_client.events.return_value = events_svc

    with patch("onvif.ONVIFClient", return_value=fake_client):
        ONVIF(vis, config["onvif"])
        det1 = ONVIFMotionDetector(vis, config["onvif"]["motion_detector"], "nvr_ch1")
        det2 = ONVIFMotionDetector(vis, config["onvif"]["motion_detector"], "nvr_ch2")

        assert _wait_until(
            lambda: (
                det1.active_motion_backend == "mog2_fallback"
                and det2.active_motion_backend == "mog2_fallback"
            ),
            timeout=2.0,
        )

        cam1.acquire_frame_reader.assert_called_once_with("onvif_mog2_fallback")
        cam2.acquire_frame_reader.assert_called_once_with("onvif_mog2_fallback")

        # Exercise in-process MOG2 fallback frame processing on cam1.
        blank_gray = np.zeros((300, 300), dtype=np.uint8)
        motion_gray = np.zeros((300, 300), dtype=np.uint8)
        motion_gray[40:260, 40:260] = 255  # > 8% area

        shared_1 = MagicMock(spec=SharedFrame)
        shared_2 = MagicMock(spec=SharedFrame)
        cam1.shared_frames.get_decoded_frame_gray.side_effect = [
            blank_gray,
            motion_gray,
        ]
        cb = frame_callbacks[cam1.frame_bytes_topic]
        cb(Event(cam1.frame_bytes_topic, EventFrameBytesData("nvr_ch1", shared_1), 1.0))
        assert det1.motion_detected is False

        det1._last_fallback_ts = 0.0  # bypass 1fps throttle for deterministic test
        cb(Event(cam1.frame_bytes_topic, EventFrameBytesData("nvr_ch1", shared_2), 2.0))
        assert det1.motion_detected is True

        det1.unload()
        det2.unload()
        cam1.release_frame_reader.assert_called_once_with(
            "onvif_mog2_fallback", cooldown_sec=0.0
        )
        cam2.release_frame_reader.assert_called_once_with(
            "onvif_mog2_fallback", cooldown_sec=0.0
        )
        onvif_unload(vis)


def test_soap_fault_handles_fallback_true_and_false(vis: MockTNS) -> None:
    """SOAP Fault triggers mog2_fallback when enabled and onvif_unsupported when off."""
    from zeep.exceptions import Fault  # noqa: PLC0415

    cam_on = MockCamera(
        vis=vis,
        identifier="cam_fb_on",
        config={"host": "192.168.11.76", "port": 554, "path": "/ch1/0"},
    )
    cam_off = MockCamera(
        vis=vis,
        identifier="cam_fb_off",
        config={"host": "192.168.11.76", "port": 554, "path": "/ch2/0"},
    )
    config = validate_config(
        ONVIF_CONFIG_SCHEMA,
        {
            "onvif": {
                "cameras": {
                    "cam_fb_on": {"port": 80},
                    "cam_fb_off": {"port": 80},
                },
                "motion_detector": {
                    "cameras": {
                        "cam_fb_on": {"fallback_to_mog2": True},
                        "cam_fb_off": {"fallback_to_mog2": False},
                    }
                },
            }
        },
    )

    events_svc = MagicMock()
    events_svc.CreatePullPointSubscription.side_effect = Fault("ActionNotSupported")
    fake_client = MagicMock()
    fake_client.events.return_value = events_svc

    with patch("onvif.ONVIFClient", return_value=fake_client):
        ONVIF(vis, config["onvif"])
        det_on = ONVIFMotionDetector(
            vis, config["onvif"]["motion_detector"], "cam_fb_on"
        )
        det_off = ONVIFMotionDetector(
            vis, config["onvif"]["motion_detector"], "cam_fb_off"
        )

        assert _wait_until(
            lambda: (
                det_on.active_motion_backend == "mog2_fallback"
                and det_off.active_motion_backend == "onvif_unsupported"
            ),
            timeout=2.0,
        )
        cam_on.acquire_frame_reader.assert_called_once_with("onvif_mog2_fallback")
        cam_off.acquire_frame_reader.assert_not_called()

        det_on.unload()
        det_off.unload()
        onvif_unload(vis)


def test_event_only_onvif_wakes_segmenter_without_frame_reader(
    vis: MockTNS, tmp_path: Any
) -> None:
    """Event-only ONVIF camera wakes segmenter on motion with 0 frame_readers."""
    _setup_mock_storage(vis, tmp_path)
    cam_id = "event_only_onvif"
    cam_cfg = validate_config(
        FFMPEG_CAMERA_SCHEMA,
        {
            "name": "Event Only ONVIF",
            "host": "192.168.11.91",
            "port": 554,
            "path": "/live",
            CONFIG_RECORDER: {CONFIG_CONTINUOUS_RECORDING: False},
        },
    )
    vis.domain_registry.register(
        component_name="ffmpeg",
        component_path="tns.components.ffmpeg",
        domain=CAMERA_DOMAIN,
        identifier=cam_id,
        config={},
    )
    vis.domain_registry.register(
        component_name="onvif",
        component_path="tns.components.onvif",
        domain="motion_detector",
        identifier=cam_id,
        config={},
    )

    with patch("tns.components.ffmpeg.stream.FFprobe.run_ffprobe"):
        camera = Camera(vis, cam_cfg, cam_id, attempt=1)
        vis.domain_registry.set_state(
            CAMERA_DOMAIN, cam_id, DomainState.LOADED, instance=camera
        )

    events_svc = MagicMock()
    events_svc.CreatePullPointSubscription.return_value = {
        "SubscriptionReference": {
            "Address": {"_value_1": "http://192.168.11.91:80/onvif/pullpoint"}
        }
    }
    pullpoint_svc = MagicMock()
    pullpoint_svc.PullMessages.side_effect = lambda **_kw: (
        time.sleep(0.05) or SimpleNamespace(NotificationMessage=[])
    )
    fake_client = MagicMock()
    fake_client.events.return_value = events_svc
    fake_client.pullpoint.return_value = pullpoint_svc

    onvif_cfg = validate_config(
        ONVIF_CONFIG_SCHEMA,
        {
            "onvif": {
                "cameras": {cam_id: {"port": 80}},
                "motion_detector": {
                    "cameras": {cam_id: {"trigger_event_recording": True}}
                },
            }
        },
    )
    probe_payload = {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1280,
                "height": 720,
                "avg_frame_rate": "25/1",
            }
        ]
    }
    with (
        patch("onvif.ONVIFClient", return_value=fake_client),
        patch("tns.components.nvr.nvr.OperationStateSensor", return_value=MagicMock()),
        patch(
            "tns.components.nvr.nvr.RestartableThread",
            return_value=MagicMock(spec=RestartableThread),
        ),
        patch(
            "tns.components.ffmpeg.stream.FFprobe.run_ffprobe",
            return_value=probe_payload,
        ),
        patch("tns.domains.camera.fragmenter.Fragmenter.start") as mock_frag_start,
        patch("tns.domains.camera.fragmenter.Fragmenter.stop") as mock_frag_stop,
        patch.object(camera, "_start_recording_only") as mock_rec_only,
        patch.object(camera, "_create_frame_reader") as mock_create_reader,
    ):
        ONVIF(vis, onvif_cfg["onvif"])
        detector = ONVIFMotionDetector(
            vis, onvif_cfg["onvif"]["motion_detector"], cam_id
        )
        nvr = NVR(
            vis=vis,
            config={},
            camera_identifier=cam_id,
            object_detector=False,
            motion_detector=detector,
        )
        try:
            assert camera.view_first_idle is True
            detector.set_motion_detected(True)
            nvr.process_motion_event()
            mock_frag_start.assert_called_once()
            mock_rec_only.assert_called_once()
            mock_create_reader.assert_not_called()
            assert camera.view_first_idle is False
            assert nvr._start_recorder is True

            detector.set_motion_detected(False)
            nvr._start_recorder = False
            nvr.process_motion_event()
            mock_frag_stop.assert_called_once()
            assert camera.view_first_idle is True
        finally:
            nvr.unload()
            detector.unload()
            onvif_unload(vis)


def test_empty_frame_queue_nvr_wakes_within_100ms_on_external_motion(
    vis: MockTNS,
) -> None:
    """NVR._run() wakes immediately (<100ms) with empty _frame_queue on ONVIF motion."""
    camera = MockCamera(
        vis=vis,
        identifier="onvif_wake_cam",
        config={
            "host": "192.168.11.80",
            CONFIG_RECORDER: {
                CONFIG_CONTINUOUS_RECORDING: True,
                "schedule": None,
            },
        },
        output_fps=1,
    )
    camera.is_recording = False
    camera.recorder.idle_timeout = 5
    camera.recorder.max_recording_time_exceeded = False
    camera.recorder.active_recording = None

    def _start_rec(shared_frame: Any, _objs: Any, trigger_type: Any) -> None:
        assert shared_frame is None
        camera.is_recording = True
        camera.recorder.active_recording = SimpleNamespace(
            start_time=time.time(),
            trigger_type=trigger_type,
        )

    def _stop_rec() -> None:
        camera.is_recording = False
        camera.recorder.active_recording = None

    camera.start_recorder.side_effect = _start_rec
    camera.stop_recorder.side_effect = _stop_rec

    events_svc = MagicMock()
    events_svc.GetServiceCapabilities.return_value = SimpleNamespace(
        PullPointSupport=True
    )
    events_svc.CreatePullPointSubscription.return_value = {
        "SubscriptionReference": {
            "Address": {"_value_1": "http://192.168.11.80:80/onvif/pullpoint"}
        }
    }
    pullpoint_svc = MagicMock()
    pullpoint_svc.PullMessages.side_effect = lambda **_kw: (
        time.sleep(0.05) or SimpleNamespace(NotificationMessage=[])
    )
    fake_client = MagicMock()
    fake_client.events.return_value = events_svc
    fake_client.pullpoint.return_value = pullpoint_svc

    onvif_cfg = validate_config(
        ONVIF_CONFIG_SCHEMA,
        {
            "onvif": {
                "cameras": {"onvif_wake_cam": {"port": 80}},
                "motion_detector": {
                    "cameras": {"onvif_wake_cam": {"trigger_event_recording": True}}
                },
            }
        },
    )

    with (
        patch("onvif.ONVIFClient", return_value=fake_client),
        patch("tns.components.nvr.nvr.OperationStateSensor", return_value=MagicMock()),
    ):
        ONVIF(vis, onvif_cfg["onvif"])
        detector = ONVIFMotionDetector(
            vis, onvif_cfg["onvif"]["motion_detector"], "onvif_wake_cam"
        )
        nvr = NVR(
            vis=vis,
            config={},
            camera_identifier="onvif_wake_cam",
            object_detector=False,
            motion_detector=detector,
        )
        try:
            # Let NVR._run enter _wake_event.wait(timeout=0.5) on empty _frame_queue.
            time.sleep(0.05)
            assert nvr._frame_queue.empty()

            started_at = time.monotonic()
            detector.set_motion_detected(True)
            assert _wait_until(lambda: camera.is_recording is True, timeout=0.5)
            elapsed_ms = (time.monotonic() - started_at) * 1000.0
            assert elapsed_ms < 100.0, f"Wake latency too high: {elapsed_ms:.1f}ms"

            camera.start_recorder.assert_called_once()
            assert camera.start_recorder.call_args.args[0] is None
            assert camera.start_recorder.call_args.args[2] == TriggerTypes.MOTION
            assert vis.dispatch_event.called
            assert any(
                call.args[0]
                == EVENT_MOTION_DETECTED.format(camera_identifier="onvif_wake_cam")
                for call in vis.dispatch_event.call_args_list
            )
        finally:
            nvr.unload()
            detector.unload()
            onvif_unload(vis)


def test_demand_gated_frame_reader_sleeps_idle_wakes_on_motion_and_cools_down(
    vis: MockTNS, tmp_path: Any
) -> None:
    """ONVIF + yolo(scan_on_motion_only=True) keeps 0 frame_readers until motion."""
    _setup_mock_storage(vis, tmp_path)
    cam_id = "hybrid_cam"
    cam_cfg = validate_config(
        FFMPEG_CAMERA_SCHEMA,
        {
            "name": "Hybrid Cam",
            "host": "192.168.11.90",
            "port": 554,
            "path": "/Streaming/Channels/101",
            "username": "admin",
            "password": "secret",
            CONFIG_RECORDER: {CONFIG_CONTINUOUS_RECORDING: False},
        },
    )

    vis.domain_registry.register(
        component_name="ffmpeg",
        component_path="tns.components.ffmpeg",
        domain=CAMERA_DOMAIN,
        identifier=cam_id,
        config={},
    )
    vis.domain_registry.register(
        component_name="onvif",
        component_path="tns.components.onvif",
        domain="motion_detector",
        identifier=cam_id,
        config={},
    )
    vis.domain_registry.register(
        component_name="yolo",
        component_path="tns.components.yolo",
        domain="object_detector",
        identifier=cam_id,
        config={
            "object_detector": {"cameras": {cam_id: {"scan_on_motion_only": True}}}
        },
    )

    assert camera_requires_frame_reader(vis, cam_id, cam_cfg) is False
    assert camera_requires_ffmpeg_pipeline(vis, cam_id, cam_cfg) is False

    probe_payload = {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "avg_frame_rate": "25/1",
            }
        ]
    }
    reader_thread = MagicMock(spec=RestartableThread)
    reader_thread.is_alive.return_value = True
    relay_thread = MagicMock(spec=RestartableThread)
    relay_thread.is_alive.return_value = True

    with patch("tns.components.ffmpeg.stream.FFprobe.run_ffprobe") as mock_ffprobe:
        camera = Camera(vis, cam_cfg, cam_id, attempt=1)
        vis.domain_registry.set_state(
            CAMERA_DOMAIN, cam_id, DomainState.LOADED, instance=camera
        )
        assert mock_ffprobe.call_count == 0
        assert camera.view_first_idle is True
        assert camera._frame_reader is None

    events_svc = MagicMock()
    events_svc.GetServiceCapabilities.return_value = SimpleNamespace(
        PullPointSupport=True
    )
    events_svc.CreatePullPointSubscription.return_value = {
        "SubscriptionReference": {
            "Address": {"_value_1": "http://192.168.11.90:80/onvif/pullpoint"}
        }
    }
    pullpoint_svc = MagicMock()
    pullpoint_svc.PullMessages.side_effect = lambda **_kw: (
        time.sleep(0.05) or SimpleNamespace(NotificationMessage=[])
    )
    fake_client = MagicMock()
    fake_client.events.return_value = events_svc
    fake_client.pullpoint.return_value = pullpoint_svc

    onvif_cfg = validate_config(
        ONVIF_CONFIG_SCHEMA,
        {
            "onvif": {
                "cameras": {cam_id: {"port": 80}},
                "motion_detector": {
                    "cameras": {cam_id: {"trigger_event_recording": False}}
                },
            }
        },
    )
    obj_det = MockObjectDetector(fps=1, scan_on_motion_only=True)

    with (
        patch("onvif.ONVIFClient", return_value=fake_client),
        patch("tns.components.nvr.nvr.OperationStateSensor", return_value=MagicMock()),
        patch(
            "tns.components.nvr.nvr.RestartableThread",
            return_value=MagicMock(spec=RestartableThread),
        ),
        patch(
            "tns.components.ffmpeg.stream.FFprobe.run_ffprobe",
            return_value=probe_payload,
        ),
        patch("tns.domains.camera.fragmenter.Fragmenter.start"),
        patch("tns.domains.camera.fragmenter.Fragmenter.stop"),
        patch.object(
            camera,
            "_create_frame_reader",
            return_value=(reader_thread, relay_thread),
        ),
        patch("tns.components.nvr.nvr._FRAME_READER_COOLDOWN_SECONDS", 0.05),
    ):
        ONVIF(vis, onvif_cfg["onvif"])
        detector = ONVIFMotionDetector(
            vis, onvif_cfg["onvif"]["motion_detector"], cam_id
        )
        vis.domain_registry.set_state(
            "motion_detector", cam_id, DomainState.LOADED, instance=detector
        )
        vis.domain_registry.set_state(
            "object_detector", cam_id, DomainState.LOADED, instance=obj_det
        )
        nvr = NVR(
            vis=vis,
            config={},
            camera_identifier=cam_id,
            object_detector=obj_det,
            motion_detector=detector,
        )
        try:
            # Idle boot: zero frame_readers, object detector paused, View-First idle.
            assert camera.view_first_idle is True
            assert camera._frame_reader is None
            assert nvr._frame_scanners[OBJECT_DETECTOR].scan is False

            # ONVIF motion wakes frame_reader & YOLO object scanning on demand.
            detector.set_motion_detected(True)
            nvr.process_motion_event()
            assert nvr._frame_scanners[OBJECT_DETECTOR].scan is True
            assert "nvr_motion_object_scan" in camera._frame_reader_leases
            assert camera.view_first_idle is False
            reader_thread.start.assert_called_once_with()
            relay_thread.start.assert_called_once_with()
            assert camera_requires_frame_reader(vis, cam_id, cam_cfg) is True

            # Motion ends -> frame_reader pauses and returns to idle after cooldown.
            detector.set_motion_detected(False)
            nvr.process_motion_event()
            assert nvr._frame_scanners[OBJECT_DETECTOR].scan is False
            assert _wait_until(
                lambda: camera._frame_reader is None and camera.view_first_idle is True,
                timeout=1.5,
            )
            assert camera.view_first_idle is True
            assert camera_requires_frame_reader(vis, cam_id, cam_cfg) is False
        finally:
            nvr.unload()
            detector.unload()
            onvif_unload(vis)


def test_recording_config_defaults_onvif_first_with_mog2_for_non_onvif(
    tmp_path: Any,
) -> None:
    """ONVIF cameras write onvif.motion_detector and RTSP cameras fall back to mog2."""
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(
        "ffmpeg:\n"
        "  camera:\n"
        "    cam_onvif:\n"
        "      name: ONVIF Cam\n"
        "      host: 192.168.1.50\n"
        "      port: 554\n"
        "      path: /ch1/0\n"
        "    cam_rtsp:\n"
        "      name: Manual RTSP Cam\n"
        "      host: 192.168.1.51\n"
        "      port: 554\n"
        "      path: /live\n"
        "onvif:\n"
        "  cameras:\n"
        "    cam_onvif:\n"
        "      port: 80\n"
        "      username: admin\n"
        "      password: secret\n"
        "nvr:\n"
        "  cam_onvif: {}\n"
        "  cam_rtsp: {}\n",
        encoding="utf-8",
    )
    fake_vis = SimpleNamespace(data={})

    initial = get_recording_settings(fake_vis, str(cfg_path))
    assert initial["mode"] == "off"

    res_motion = update_recording_settings(
        fake_vis, str(cfg_path), {"mode": "motion_only"}
    )
    parsed_motion = YAML(typ="safe").load(cfg_path.read_text(encoding="utf-8"))
    assert (
        "cam_onvif" in parsed_motion["onvif"]["motion_detector"]["cameras"]
    )
    assert (
        parsed_motion["onvif"]["motion_detector"]["cameras"]["cam_onvif"][
            "fallback_to_mog2"
        ]
        is True
    )
    assert "cam_rtsp" not in parsed_motion["onvif"]["motion_detector"]["cameras"]
    assert "cam_rtsp" in parsed_motion["mog2"]["motion_detector"]["cameras"]
    assert (
        res_motion["settings"]["cameras"]["cam_onvif"]["motion_detector"]["engine"]
        == "onvif"
    )
    assert (
        res_motion["settings"]["cameras"]["cam_rtsp"]["motion_detector"]["engine"]
        == "mog2"
    )

    # Switching back to off prunes onvif.motion_detector & mog2, keeping onvif.cameras.
    update_recording_settings(fake_vis, str(cfg_path), {"mode": "off"})
    parsed_off = YAML(typ="safe").load(cfg_path.read_text(encoding="utf-8"))
    assert "mog2" not in parsed_off
    assert "motion_detector" not in parsed_off["onvif"]
    assert "cam_onvif" in parsed_off["onvif"]["cameras"]
    assert parsed_off["onvif"]["cameras"]["cam_onvif"]["password"] == "secret"
