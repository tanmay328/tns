"""Tests for host inference-device discovery and ranking."""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from tns.helpers import accelerators


class _FakeCore:
    def __init__(self, devices: list[str], props: dict[tuple[str, str], Any]):
        self.available_devices = devices
        self._props = props

    def get_property(self, device: str, prop: str) -> Any:
        if (device, prop) not in self._props:
            raise RuntimeError("unsupported property")
        return self._props[(device, prop)]


def _install_openvino(
    monkeypatch: pytest.MonkeyPatch,
    devices: list[str],
    props: dict[tuple[str, str], Any] | None = None,
) -> None:
    module = types.ModuleType("openvino")
    module.Core = lambda: _FakeCore(devices, props or {})  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "openvino", module)


def _install_torch(monkeypatch: pytest.MonkeyPatch, cuda_names: list[str]) -> None:
    cuda = types.SimpleNamespace(
        is_available=lambda: bool(cuda_names),
        device_count=lambda: len(cuda_names),
        get_device_name=lambda idx: cuda_names[idx],
    )
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(cuda=cuda))


_REAL_PROBE_OPENVINO = accelerators._probe_openvino


@pytest.fixture(autouse=True)
def _fresh_cache(monkeypatch: pytest.MonkeyPatch) -> Any:
    # conftest hides the host's OpenVINO; these tests drive a fake module instead.
    monkeypatch.setattr(accelerators, "_probe_openvino", _REAL_PROBE_OPENVINO)
    accelerators.reset_probe_cache()
    yield
    accelerators.reset_probe_cache()


def test_cpu_only_host_falls_back_to_torch_cpu(monkeypatch: pytest.MonkeyPatch):
    """No CUDA and no OpenVINO package -> the bounded PyTorch CPU tier."""
    _install_torch(monkeypatch, [])
    monkeypatch.setitem(sys.modules, "openvino", None)

    devices = accelerators.probe_inference_devices()
    assert [d.backend for d in devices] == ["cpu"]
    assert accelerators.best_inference_device().device == "cpu"


def test_ranking_discrete_over_integrated_over_npu(monkeypatch: pytest.MonkeyPatch):
    """dGPU > iGPU > NPU > torch CPU > OpenVINO CPU, regardless of enumeration order."""
    _install_torch(monkeypatch, [])
    _install_openvino(
        monkeypatch,
        ["CPU", "NPU", "GPU.0", "GPU.1"],
        {
            ("GPU.0", "GPU_DEVICE_TYPE"): "Type.INTEGRATED",
            ("GPU.0", "FULL_DEVICE_NAME"): "Example iGPU",
            ("GPU.1", "GPU_DEVICE_TYPE"): "Type.DISCRETE",
            ("GPU.1", "FULL_DEVICE_NAME"): "Example dGPU",
        },
    )

    devices = accelerators.probe_inference_devices()
    assert [(d.kind, d.device) for d in devices] == [
        (accelerators.KIND_DISCRETE_GPU, "xpu:1"),
        (accelerators.KIND_INTEGRATED_GPU, "xpu:0"),
        (accelerators.KIND_NPU, "npu"),
        (accelerators.KIND_CPU, "cpu"),
        (accelerators.KIND_CPU, "cpu"),
    ]
    assert devices[3].backend == accelerators.BACKEND_CPU
    assert devices[4].backend == accelerators.BACKEND_OPENVINO
    best = accelerators.best_inference_device()
    assert best.name == "Example dGPU"
    assert "discrete GPU" in best.label


def test_cuda_ranks_first(monkeypatch: pytest.MonkeyPatch):
    """Any CUDA device outranks every OpenVINO device."""
    _install_torch(monkeypatch, ["Example CUDA"])
    _install_openvino(
        monkeypatch, ["GPU"], {("GPU", "GPU_DEVICE_TYPE"): "Type.DISCRETE"}
    )

    best = accelerators.best_inference_device()
    assert (best.backend, best.device, best.name) == ("cuda", "cuda:0", "Example CUDA")


def test_single_unindexed_gpu_maps_to_xpu0(monkeypatch: pytest.MonkeyPatch):
    """OpenVINO's plain 'GPU' id maps to Ultralytics 'xpu:0' (integrated default)."""
    _install_torch(monkeypatch, [])
    _install_openvino(monkeypatch, ["CPU", "GPU"])

    best = accelerators.best_inference_device()
    assert (best.backend, best.device, best.kind) == (
        "openvino",
        "xpu:0",
        accelerators.KIND_INTEGRATED_GPU,
    )
    assert accelerators.find_openvino_device("xpu") == best


def test_openvino_core_failure_is_isolated(monkeypatch: pytest.MonkeyPatch):
    """A broken OpenVINO driver only removes OpenVINO candidates."""
    _install_torch(monkeypatch, [])
    module = types.ModuleType("openvino")

    def _boom() -> Any:
        raise RuntimeError("driver crashed")

    module.Core = _boom  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "openvino", module)

    assert [d.backend for d in accelerators.probe_inference_devices()] == ["cpu"]


def test_probe_is_cached_until_refresh(monkeypatch: pytest.MonkeyPatch):
    """The scan runs once; refresh=True re-scans."""
    _install_torch(monkeypatch, [])
    monkeypatch.setitem(sys.modules, "openvino", None)
    first = accelerators.probe_inference_devices()

    _install_openvino(monkeypatch, ["GPU"])
    assert accelerators.probe_inference_devices() == first
    refreshed = accelerators.probe_inference_devices(refresh=True)
    assert refreshed[0].device == "xpu:0"


@pytest.mark.parametrize(
    ("native", "expected"),
    [("GPU", "xpu:0"), ("GPU.2", "xpu:2"), ("NPU", "npu"), ("CPU", "cpu")],
)
def test_openvino_to_ultralytics_device(native: str, expected: str):
    """OpenVINO ids map to the PyTorch-style names Ultralytics expects."""
    assert accelerators.openvino_to_ultralytics_device(native) == expected
