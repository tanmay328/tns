"""Unit tests for YOLO offline model lookup and 3-tier runtime selection."""

from __future__ import annotations

import importlib.util
import os
import sys
import threading
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import numpy as np
import pytest

import tns.components.yolo.object_detector as od
from tns.components.yolo import CONFIG_SCHEMA
from tns.components.yolo.const import (
    CONFIG_DEVICE,
    CONFIG_HALF_PRECISION,
    CONFIG_IOU,
    CONFIG_MIN_CONFIDENCE,
    CONFIG_MODEL_PATH,
    CONFIG_OBJECT_DETECTOR,
    DEFAULT_BUNDLED_MODEL_NAME,
)
from tns.domains.object_detector import AbstractObjectDetector
from tns.helpers import accelerators

from tests.common import MockCamera, MockComponent

if TYPE_CHECKING:
    from pathlib import Path

    from tests.conftest import MockTNS


def _make_fake_torch(
    *, cuda_available: bool, capability: tuple[int, int] = (8, 6)
) -> Any:
    """Create a minimal fake torch module for runtime tiering tests."""
    set_num_threads = MagicMock()
    cuda_ns = SimpleNamespace(
        is_available=lambda: cuda_available,
        get_device_capability=lambda _idx=0: capability,
    )
    return SimpleNamespace(
        cuda=cuda_ns,
        set_num_threads=set_num_threads,
    )


@pytest.fixture(autouse=True)
def _reset_yolo_runtime_globals(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reset module-level thread-cap and active-detector telemetry around tests."""
    monkeypatch.setattr(od, "_CPU_THREADS_CONFIGURED", False)
    monkeypatch.setattr(od, "_ACTIVE_RUNTIME_INFO", {})
    monkeypatch.setattr(od, "_OPENVINO_EXPORT_FAILED", set())


def _fake_openvino_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pretend the host has OpenVINO with one integrated GPU."""
    gpu = accelerators.InferenceDevice(
        backend=accelerators.BACKEND_OPENVINO,
        device="xpu:0",
        kind=accelerators.KIND_INTEGRATED_GPU,
        name="Example iGPU",
        rank=20,
        native_id="GPU",
    )
    monkeypatch.setattr(accelerators, "_probe_openvino", lambda: [gpu])
    accelerators.reset_probe_cache()
    orig_find_spec = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name: object() if name == "openvino" else orig_find_spec(name),
    )


def test_requirements_txt_includes_windows_amd64_markers() -> None:
    """Ensure ultralytics, torch, and torchvision markers include Windows AMD64."""
    req_path = os.path.abspath(
        os.path.join(
            os.path.dirname(__file__), "..", "..", "..", "requirements.txt"
        )
    )
    with open(req_path, encoding="utf-8") as fh:
        lines = [line.strip() for line in fh]

    for pkg in ("ultralytics==", "torch==", "torchvision=="):
        matching = [line for line in lines if line.startswith(pkg)]
        assert len(matching) == 1
        assert 'platform_machine == "AMD64"' in matching[0]
        assert 'platform_machine == "x86_64"' in matching[0]
        assert 'platform_machine == "aarch64"' in matching[0]


def test_resolve_yolo_model_path_priority_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Prefer TNS_MODELS_DIR/yolo -> TNS_MODELS_DIR -> CONFIG_DIR/models/yolo."""
    models_env_dir = tmp_path / "env_models"
    env_yolo_dir = models_env_dir / "yolo"
    env_yolo_dir.mkdir(parents=True)

    cfg_dir = tmp_path / "cfg"
    cfg_yolo_dir = cfg_dir / "models" / "yolo"
    cfg_yolo_dir.mkdir(parents=True)

    cfg_pt = cfg_yolo_dir / "yolov8n.pt"
    cfg_pt.write_bytes(b"cfg")
    env_direct_pt = models_env_dir / "yolov8n.pt"
    env_direct_pt.write_bytes(b"env-direct")
    env_yolo_pt = env_yolo_dir / "yolov8n.pt"
    env_yolo_pt.write_bytes(b"env-yolo")

    monkeypatch.setattr(od, "CONFIG_DIR", str(cfg_dir))
    monkeypatch.delenv("TNS_CONFIG_DIR", raising=False)
    monkeypatch.setenv("TNS_MODELS_DIR", str(models_env_dir))

    # 1. TNS_MODELS_DIR/yolo/<model> wins first
    assert od.resolve_yolo_model_path(None) == str(env_yolo_pt)

    # 2. TNS_MODELS_DIR/<model> wins over CONFIG_DIR/models/yolo/<model>
    env_yolo_pt.unlink()
    assert od.resolve_yolo_model_path("  yolov8n.pt  ") == str(env_direct_pt)

    # 3. CONFIG_DIR/models/yolo/<model> wins when TNS_MODELS_DIR is unset
    monkeypatch.delenv("TNS_MODELS_DIR", raising=False)
    assert od.resolve_yolo_model_path("yolov8n.pt") == str(cfg_pt)

    # 4. Existing absolute path is returned directly
    abs_custom = tmp_path / "custom.pt"
    abs_custom.write_bytes(b"custom")
    assert od.resolve_yolo_model_path(str(abs_custom)) == str(abs_custom)

    # 5. Missing bundle returns bare model name
    cfg_pt.unlink()
    assert od.resolve_yolo_model_path(None) == DEFAULT_BUNDLED_MODEL_NAME


def test_resolve_runtime_tier_auto_selects_cuda(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Tier 1 auto-selects cuda:0 with FP16 when torch.cuda.is_available() is True."""
    fake_torch = _make_fake_torch(cuda_available=True)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    pt_path = tmp_path / "yolov8n.pt"
    pt_path.write_bytes(b"pt")

    tier, device, use_half = od.resolve_yolo_runtime_tier(None, str(pt_path))
    assert (tier, device, use_half) == ("cuda", "cuda:0", True)
    fake_torch.set_num_threads.assert_not_called()


def test_resolve_runtime_tier_auto_selects_openvino(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With no CUDA, an OpenVINO GPU wins and runs on it (xpu:0), not on CPU."""
    fake_torch = _make_fake_torch(cuda_available=False)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    _fake_openvino_gpu(monkeypatch)

    pt_path = tmp_path / "yolov8n.pt"
    pt_path.write_bytes(b"pt")
    ov_dir = tmp_path / "yolov8n_openvino_model"
    ov_dir.mkdir()

    tier, device, use_half = od.resolve_yolo_runtime_tier("auto", str(pt_path))
    assert (tier, device, use_half) == ("openvino", "xpu:0", False)
    assert od.resolve_model_to_load(tier, str(pt_path)) == str(ov_dir)
    assert "Example iGPU" in od.describe_inference_device(tier, device)
    fake_torch.set_num_threads.assert_not_called()


def test_openvino_model_exported_once_when_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A missing IR is exported once into <config>/models/yolo and then reused."""
    monkeypatch.setitem(sys.modules, "torch", _make_fake_torch(cuda_available=False))
    _fake_openvino_gpu(monkeypatch)
    cfg_dir = tmp_path / "cfg"
    monkeypatch.setattr(od, "CONFIG_DIR", str(cfg_dir))
    monkeypatch.setattr(od, "set_ultralytics_settings", lambda: None)
    pt_path = tmp_path / "yolov8n.pt"
    pt_path.write_bytes(b"pt")
    exports: list[str] = []

    class _ExportingYOLO:
        def __init__(self, model_path: Any) -> None:
            self.model_path = str(model_path)

        def export(self, **kwargs: Any) -> str:
            assert kwargs["format"] == "openvino"
            exports.append(self.model_path)
            out = tmp_path / "yolov8n_openvino_model_tmp"
            out.mkdir()
            return str(out)

    monkeypatch.setattr(od, "YOLO", _ExportingYOLO)

    first = od.resolve_yolo_runtime_tier(None, str(pt_path))
    second = od.resolve_yolo_runtime_tier(None, str(pt_path))

    target = cfg_dir / "models" / "yolo" / "yolov8n_openvino_model"
    assert first == second == ("openvino", "xpu:0", False)
    assert exports == [str(pt_path)]
    assert target.is_dir()
    assert od.resolve_model_to_load("openvino", str(pt_path)) == str(target)


def test_openvino_export_failure_falls_back_to_cpu(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """If the IR can't be produced the camera still starts, on the CPU tier."""
    fake_torch = _make_fake_torch(cuda_available=False)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    _fake_openvino_gpu(monkeypatch)
    monkeypatch.setattr(od, "CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(od, "set_ultralytics_settings", lambda: None)
    pt_path = tmp_path / "yolov8n.pt"
    pt_path.write_bytes(b"pt")
    attempts: list[str] = []

    class _BrokenYOLO:
        def __init__(self, model_path: Any) -> None:
            attempts.append(str(model_path))

        def export(self, **_kwargs: Any) -> str:
            raise RuntimeError("export unsupported")

    monkeypatch.setattr(od, "YOLO", _BrokenYOLO)

    assert od.resolve_yolo_runtime_tier(None, str(pt_path)) == ("cpu", "cpu", False)
    assert od.resolve_yolo_runtime_tier(None, str(pt_path)) == ("cpu", "cpu", False)
    assert len(attempts) == 1


@pytest.mark.parametrize(
    ("configured", "expected_device"),
    [("intel:gpu", "xpu:0"), ("GPU.0", "xpu:0"), ("xpu:0", "xpu:0"), ("openvino", "xpu:0")],
)
def test_explicit_openvino_device_names_are_honored(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    configured: str,
    expected_device: str,
) -> None:
    """OpenVINO-style explicit devices map to the Ultralytics device name."""
    monkeypatch.setitem(sys.modules, "torch", _make_fake_torch(cuda_available=False))
    _fake_openvino_gpu(monkeypatch)
    pt_path = tmp_path / "yolov8n.pt"
    pt_path.write_bytes(b"pt")
    (tmp_path / "yolov8n_openvino_model").mkdir()

    tier, device, _half = od.resolve_yolo_runtime_tier(configured, str(pt_path))
    assert (tier, device) == ("openvino", expected_device)


def test_explicit_cpu_beats_openvino_gpu(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """device: cpu is honored even when an OpenVINO GPU is present."""
    monkeypatch.setitem(sys.modules, "torch", _make_fake_torch(cuda_available=False))
    _fake_openvino_gpu(monkeypatch)
    pt_path = tmp_path / "yolov8n.pt"
    pt_path.write_bytes(b"pt")
    (tmp_path / "yolov8n_openvino_model").mkdir()

    assert od.resolve_yolo_runtime_tier("cpu", str(pt_path)) == ("cpu", "cpu", False)


def test_resolve_runtime_tier_cpu_caps_threads_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Tier 3 bounds PyTorch CPU threads to <= 4 once on a 16-thread CPU."""
    fake_torch = _make_fake_torch(cuda_available=False)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setattr(os, "cpu_count", lambda: 16)
    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)

    pt_path = tmp_path / "yolov8n.pt"
    pt_path.write_bytes(b"pt")

    tier, device, use_half = od.resolve_yolo_runtime_tier(None, str(pt_path))
    assert (tier, device, use_half) == ("cpu", "cpu", False)
    fake_torch.set_num_threads.assert_called_once_with(4)

    # Repeated calls must not re-invoke set_num_threads once configured
    tier2, device2, use_half2 = od.resolve_yolo_runtime_tier(None, str(pt_path))
    assert (tier2, device2, use_half2) == ("cpu", "cpu", False)
    fake_torch.set_num_threads.assert_called_once_with(4)


def test_resolve_runtime_tier_explicit_cpu_bypasses_cuda(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Explicit device='cpu' must override CUDA auto-selection."""
    fake_torch = _make_fake_torch(cuda_available=True)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setattr(os, "cpu_count", lambda: 2)

    pt_path = tmp_path / "yolov8n.pt"
    pt_path.write_bytes(b"pt")

    tier, device, use_half = od.resolve_yolo_runtime_tier("cpu", str(pt_path))
    assert (tier, device, use_half) == ("cpu", "cpu", False)
    fake_torch.set_num_threads.assert_called_once_with(1)


def test_object_detector_uses_offline_openvino_bundle_and_reports_telemetry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, vis: MockTNS
) -> None:
    """ObjectDetector resolves bundled model, prefers OpenVINO dir, and updates info."""
    cfg_dir = tmp_path / "cfg"
    yolo_models = cfg_dir / "models" / "yolo"
    yolo_models.mkdir(parents=True)
    (yolo_models / "yolov8n.pt").write_bytes(b"pt")
    ov_dir = yolo_models / "yolov8n_openvino_model"
    ov_dir.mkdir()

    monkeypatch.setattr(od, "CONFIG_DIR", str(cfg_dir))
    monkeypatch.delenv("TNS_CONFIG_DIR", raising=False)
    monkeypatch.delenv("TNS_MODELS_DIR", raising=False)

    fake_torch = _make_fake_torch(cuda_available=False)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    _fake_openvino_gpu(monkeypatch)

    loaded_models: list[Any] = []

    class _RecorderYOLO:
        def __init__(self, model_path: Any) -> None:
            loaded_models.append(model_path)
            self.names = {0: "person"}

        def predict(self, *_args: Any, **_kwargs: Any) -> list[Any]:
            return []

    monkeypatch.setattr(od, "YOLO", _RecorderYOLO)
    monkeypatch.setattr(od, "set_ultralytics_settings", lambda: None)

    def _fake_base_init(
        self: AbstractObjectDetector,
        vis_arg: MockTNS,
        component: str,
        config: dict[Any, Any],
        camera_identifier: str,
    ) -> None:
        self._config = config
        self._vis = vis_arg
        self._camera_identifier = camera_identifier
        self._camera = vis_arg.get_registered_domain("camera", camera_identifier)
        self._listeners = []
        self._object_detection_thread = SimpleNamespace(
            stop=MagicMock(),
            join=MagicMock(),
            is_alive=MagicMock(return_value=False),
        )
        vis_arg._domain_registry.register(
            component_name=component,
            component_path=f"tns.components.{component}",
            domain="object_detector",
            identifier=camera_identifier,
            config=config,
            require_domains=None,
            optional_domains=None,
        )

    monkeypatch.setattr(AbstractObjectDetector, "__init__", _fake_base_init)

    _ = MockComponent(vis, "yolo")
    _ = MockCamera(vis, identifier="cam1", resolution=(640, 480))

    detector = od.ObjectDetector(
        vis,
        {
            CONFIG_OBJECT_DETECTOR: {
                CONFIG_MODEL_PATH: "yolov8n.pt",
                CONFIG_MIN_CONFIDENCE: 0.25,
                CONFIG_IOU: 0.7,
                CONFIG_HALF_PRECISION: False,
                CONFIG_DEVICE: None,
            }
        },
        "cam1",
    )

    assert loaded_models == [str(ov_dir)]
    info = od.get_yolo_accelerator_info()
    assert info["ai_accelerator"] == "openvino"
    assert info["device"] == "xpu:0"
    assert "Example iGPU" in info["device_name"]
    assert info["cuda_available"] is False
    assert info["openvino_available"] is True
    assert info["model_path"] == str(ov_dir)

    detector.unload()
    info_after = od.get_yolo_accelerator_info()
    assert info_after["model_path"] is None


def _patch_abstract_od_init(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub heavy AbstractObjectDetector.__init__ for unit tests."""

    def _fake_base_init(
        self: AbstractObjectDetector,
        vis_arg: MockTNS,
        component: str,
        config: dict[Any, Any],
        camera_identifier: str,
    ) -> None:
        self._config = config
        self._vis = vis_arg
        self._camera_identifier = camera_identifier
        self._camera = vis_arg.get_registered_domain("camera", camera_identifier)
        self._listeners = []
        self._object_detection_thread = SimpleNamespace(
            stop=MagicMock(),
            join=MagicMock(),
            is_alive=MagicMock(return_value=False),
        )
        vis_arg._domain_registry.register(
            component_name=component,
            component_path=f"tns.components.{component}",
            domain="object_detector",
            identifier=camera_identifier,
            config=config,
            require_domains=None,
            optional_domains=None,
        )

    monkeypatch.setattr(AbstractObjectDetector, "__init__", _fake_base_init)


def test_shared_yolo_pool_warms_once_and_refcounts_cameras(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, vis: MockTNS
) -> None:
    """Multiple cameras share one warmed model instance until the last one unloads."""
    model_pt = tmp_path / "yolov8n.pt"
    model_pt.write_bytes(b"pt")

    fake_torch = _make_fake_torch(cuda_available=False)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)
    monkeypatch.setattr(od, "set_ultralytics_settings", lambda: None)
    _patch_abstract_od_init(monkeypatch)

    load_calls: list[Any] = []
    predict_calls: list[tuple[int, tuple[int, ...]]] = []

    class _CountingYOLO:
        def __init__(self, model_path: Any) -> None:
            self.instance_id = len(load_calls) + 1
            load_calls.append(model_path)
            self.names = {0: "person"}

        def predict(self, frame: Any, **_kwargs: Any) -> list[Any]:
            predict_calls.append((self.instance_id, tuple(frame.shape)))
            return []

    monkeypatch.setattr(od, "YOLO", _CountingYOLO)

    _ = MockComponent(vis, "yolo")
    for cid in ("cam_a", "cam_b", "cam_c"):
        _ = MockCamera(vis, identifier=cid, resolution=(704, 576))

    cfg = {
        CONFIG_OBJECT_DETECTOR: {
            CONFIG_MODEL_PATH: str(model_pt),
            CONFIG_MIN_CONFIDENCE: 0.25,
            CONFIG_IOU: 0.7,
            CONFIG_HALF_PRECISION: False,
            CONFIG_DEVICE: "cpu",
        }
    }

    det_a = od.ObjectDetector(vis, cfg, "cam_a")
    det_b = od.ObjectDetector(vis, cfg, "cam_b")
    assert len(load_calls) == 1
    assert len(predict_calls) == 1
    assert predict_calls[0][1] == (576, 704, 3)
    assert det_a._detector is det_b._detector

    # Removing cam_a keeps shared runtime warm for cam_b and new cam_c
    det_a.unload()
    det_c = od.ObjectDetector(vis, cfg, "cam_c")
    assert len(load_calls) == 1
    assert len(predict_calls) == 1
    assert det_c._detector is det_b._detector

    # Last camera unload releases the pooled model; future add loads freshly once
    det_b.unload()
    det_c.unload()
    status_after = od.get_yolo_warmup_status(vis)
    assert status_after["status"] == "idle"
    assert status_after["active_models"] == []

    det_new = od.ObjectDetector(vis, cfg, "cam_a")
    assert len(load_calls) == 2
    assert len(predict_calls) == 2
    det_new.unload()


def test_shared_yolo_pool_concurrency_and_cpu_threads_knobs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, vis: MockTNS
) -> None:
    """inference_concurrency=1 serializes predict(), >1 scales, cpu_threads updates."""
    model_pt = tmp_path / "yolov8n.pt"
    model_pt.write_bytes(b"pt")

    fake_torch = _make_fake_torch(cuda_available=False)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)
    monkeypatch.setattr(od, "set_ultralytics_settings", lambda: None)
    _patch_abstract_od_init(monkeypatch)

    active_in_predict = 0
    max_observed = 0
    count_lock = threading.Lock()

    class _SlowYOLO:
        def __init__(self, _model_path: Any) -> None:
            self.names = {0: "person"}
            self.warmed = False

        def predict(self, *_args: Any, **_kwargs: Any) -> list[Any]:
            nonlocal active_in_predict, max_observed
            if not self.warmed:
                self.warmed = True
                return []
            with count_lock:
                active_in_predict += 1
                max_observed = max(max_observed, active_in_predict)
            time.sleep(0.05)
            with count_lock:
                active_in_predict -= 1
            return []

    monkeypatch.setattr(od, "YOLO", _SlowYOLO)

    _ = MockComponent(vis, "yolo")
    _ = MockCamera(vis, identifier="cam1", resolution=(640, 480))
    _ = MockCamera(vis, identifier="cam2", resolution=(640, 480))

    cfg_serial = {
        CONFIG_OBJECT_DETECTOR: {
            CONFIG_MODEL_PATH: str(model_pt),
            CONFIG_MIN_CONFIDENCE: 0.25,
            CONFIG_IOU: 0.7,
            CONFIG_HALF_PRECISION: False,
            CONFIG_DEVICE: "cpu",
            "inference_concurrency": 1,
            "cpu_threads": 6,
        }
    }
    det1 = od.ObjectDetector(vis, cfg_serial, "cam1")
    det2 = od.ObjectDetector(vis, cfg_serial, "cam2")
    fake_torch.set_num_threads.assert_called_with(6)

    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    t1 = threading.Thread(target=lambda: det1.return_objects(frame))
    t2 = threading.Thread(target=lambda: det2.return_objects(frame))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert max_observed == 1

    od.unload(vis)

    max_observed = 0
    cfg_parallel = {
        CONFIG_OBJECT_DETECTOR: {
            **cfg_serial[CONFIG_OBJECT_DETECTOR],
            "inference_concurrency": 2,
            "cpu_threads": "auto",
        }
    }
    det3 = od.ObjectDetector(vis, cfg_parallel, "cam1")
    det4 = od.ObjectDetector(vis, cfg_parallel, "cam2")
    t3 = threading.Thread(target=lambda: det3.return_objects(frame))
    t4 = threading.Thread(target=lambda: det4.return_objects(frame))
    t3.start()
    t4.start()
    t3.join()
    t4.join()
    assert max_observed == 2
    od.unload(vis)


def test_trigger_yolo_warmup_prewarms_and_reports_status(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, vis: MockTNS
) -> None:
    """trigger_yolo_warmup warms into the shared pool and reports ready status."""
    model_pt = tmp_path / "yolov8n.pt"
    model_pt.write_bytes(b"pt")

    fake_torch = _make_fake_torch(cuda_available=False)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)
    monkeypatch.setattr(od, "set_ultralytics_settings", lambda: None)

    load_count = 0

    class _PrewarmYOLO:
        def __init__(self, _model_path: Any) -> None:
            nonlocal load_count
            load_count += 1
            self.names = {0: "person"}

        def predict(self, *_args: Any, **_kwargs: Any) -> list[Any]:
            return []

    monkeypatch.setattr(od, "YOLO", _PrewarmYOLO)

    initial = od.trigger_yolo_warmup(vis, model_path=str(model_pt), device="cpu")
    assert initial["status"] in ("warming_up", "ready")

    deadline = time.monotonic() + 3.0
    status = od.get_yolo_warmup_status(vis)
    while status["status"] == "warming_up" and time.monotonic() < deadline:
        time.sleep(0.02)
        status = od.get_yolo_warmup_status(vis)

    assert status["status"] == "ready"
    assert load_count == 1

    # Attaching a real camera reuses the pre-warmed model without reloading
    _patch_abstract_od_init(monkeypatch)
    _ = MockComponent(vis, "yolo")
    _ = MockCamera(vis, identifier="cam_prewarm", resolution=(640, 480))
    det = od.ObjectDetector(
        vis,
        {
            CONFIG_OBJECT_DETECTOR: {
                CONFIG_MODEL_PATH: str(model_pt),
                CONFIG_MIN_CONFIDENCE: 0.25,
                CONFIG_IOU: 0.7,
                CONFIG_HALF_PRECISION: False,
                CONFIG_DEVICE: "cpu",
            }
        },
        "cam_prewarm",
    )
    assert load_count == 1
    det.unload()
    assert od.get_yolo_warmup_status(vis)["status"] == "idle"


def test_yolo_schema_accepts_optional_concurrency_and_cpu_threads() -> None:
    """YOLO CONFIG_SCHEMA validates inference_concurrency and cpu_threads cleanly."""
    base = {
        "yolo": {
            "object_detector": {
                "model_path": "yolov8n.pt",
                "cameras": {"cam1": {}},
            }
        }
    }
    parsed_default = CONFIG_SCHEMA(base)["yolo"]["object_detector"]
    assert parsed_default["inference_concurrency"] == 1
    assert parsed_default["cpu_threads"] == "auto"

    tuned = {
        "yolo": {
            "object_detector": {
                "model_path": "yolov8n.pt",
                "inference_concurrency": 3,
                "cpu_threads": 6,
                "cameras": {"cam1": {}},
            }
        }
    }
    parsed_tuned = CONFIG_SCHEMA(tuned)["yolo"]["object_detector"]
    assert parsed_tuned["inference_concurrency"] == 3
    assert parsed_tuned["cpu_threads"] == 6
