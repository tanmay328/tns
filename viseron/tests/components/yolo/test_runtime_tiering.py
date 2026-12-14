"""Unit tests for YOLO offline model lookup and 3-tier runtime selection."""

from __future__ import annotations

import importlib.util
import os
import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest

import tns.components.yolo.object_detector as od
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
    """Tier 2 selects openvino when CUDA is absent and exported model exists."""
    fake_torch = _make_fake_torch(cuda_available=False)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    pt_path = tmp_path / "yolov8n.pt"
    pt_path.write_bytes(b"pt")
    ov_dir = tmp_path / "yolov8n_openvino_model"
    ov_dir.mkdir()

    orig_find_spec = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name: object() if name == "openvino" else orig_find_spec(name),
    )

    tier, device, use_half = od.resolve_yolo_runtime_tier("auto", str(pt_path))
    assert (tier, device, use_half) == ("openvino", "cpu", False)
    fake_torch.set_num_threads.assert_not_called()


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
    orig_find_spec = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name: object() if name == "openvino" else orig_find_spec(name),
    )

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
    assert info["cuda_available"] is False
    assert info["openvino_available"] is True
    assert info["model_path"] == str(ov_dir)

    detector.unload()
    info_after = od.get_yolo_accelerator_info()
    assert info_after["model_path"] is None
