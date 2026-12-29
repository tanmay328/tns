"""Which chip the free AI models run on."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from tns.helpers import accelerators
from tns.helpers.accelerators import (
    BACKEND_OPENVINO,
    KIND_CPU,
    KIND_INTEGRATED_GPU,
    KIND_NPU,
    PROVIDER_CUDA,
    PROVIDER_DIRECTML,
    InferenceDevice,
    device_for_free_models,
    devices_for_free_models,
)

IRIS = InferenceDevice(
    BACKEND_OPENVINO, "xpu:0", KIND_INTEGRATED_GPU, "Iris", 20, "GPU"
)
NPU = InferenceDevice(BACKEND_OPENVINO, "npu", KIND_NPU, "NPU", 31, "NPU")
CPU = InferenceDevice(BACKEND_OPENVINO, "cpu", KIND_CPU, "CPU", 112, "CPU")


def _card(number: int, vendor: int, name: str, discrete: str = "1") -> SimpleNamespace:
    return SimpleNamespace(
        ep_name=PROVIDER_DIRECTML,
        ep_options={"device_id": str(number)},
        device=SimpleNamespace(
            vendor_id=vendor,
            vendor=name,
            metadata={"Description": name, "Discrete": discrete},
        ),
    )


@pytest.fixture(name="pc")
def fixture_pc(monkeypatch: pytest.MonkeyPatch):
    """Build a PC out of chips."""

    def build(*chips, providers=(), cards=()) -> None:
        monkeypatch.setattr(accelerators, "_probe_openvino", lambda: list(chips))
        runtime = SimpleNamespace(
            get_available_providers=lambda: [*providers, "CPUExecutionProvider"],
            get_ep_devices=lambda: list(cards),
        )
        monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
        accelerators.reset_probe_cache()

    yield build
    accelerators.reset_probe_cache()


def test_intel_is_used_over_openvino(pc) -> None:
    """DirectML knows the chip of Intel too, but gives wrong results there."""
    pc(IRIS, NPU, CPU, providers=[PROVIDER_DIRECTML], cards=[_card(0, 0x8086, "Iris")])
    assert [one.device for one in devices_for_free_models()] == ["xpu:0", "npu", "cpu"]
    assert device_for_free_models(None) == IRIS
    assert device_for_free_models("npu") == NPU
    assert not device_for_free_models(None).is_untested


@pytest.mark.parametrize(
    ("wanted", "name"),
    [
        (None, "GeForce"),
        ("auto", "GeForce"),
        # As it was saved for YOLO
        ("cuda:0", "GeForce"),
        ("0", "GeForce"),
        ("openvino", "Iris"),
        ("xpu:0", "Iris"),
        ("dml:2", "Radeon"),
        ("cpu", "Processor"),
        ("something", "GeForce"),
    ],
)
def test_a_pc_with_more_cards(pc, wanted, name) -> None:
    """The number of a card is the one of DirectX, also with others between them."""
    pc(
        IRIS,
        CPU,
        providers=[PROVIDER_DIRECTML],
        cards=[
            _card(0, 0x8086, "Iris"),
            _card(1, 0x10DE, "GeForce"),
            _card(2, 0x1002, "Radeon"),
        ],
    )
    chip = device_for_free_models(wanted)
    assert chip.name == name
    if name in ("GeForce", "Radeon"):
        assert chip.is_untested
        assert chip.number == (1 if name == "GeForce" else 2)


def test_nvidia_on_linux(pc) -> None:
    """ONNX Runtime with CUDA."""
    pc(CPU, providers=[PROVIDER_CUDA])
    chip = device_for_free_models("cuda:0")
    assert (chip.provider, chip.number) == (PROVIDER_CUDA, 0)


def test_a_pc_without_a_graphics_chip(pc) -> None:
    """Whatever was saved, the processor does it."""
    pc()
    for wanted in (None, "cuda:0", "openvino", "dml:0"):
        assert device_for_free_models(wanted).is_processor


def test_onnxruntime_is_not_installed(pc, monkeypatch) -> None:
    """Only the cards of others are missing then."""
    pc(IRIS)
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    accelerators.reset_probe_cache()
    assert device_for_free_models(None) == IRIS
