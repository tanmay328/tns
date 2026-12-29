"""Host inference-device discovery: pick the best accelerator present.

Every backend import is optional and every probe is fault-isolated, so a missing
package, driver or device only removes that candidate from the ranking. The CPU
fallback is always present.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import logging
import threading
from typing import Any

LOGGER = logging.getLogger(__name__)

BACKEND_CUDA = "cuda"
BACKEND_OPENVINO = "openvino"
BACKEND_CPU = "cpu"
BACKEND_ONNX = "onnxruntime"

PROVIDER_CUDA = "CUDAExecutionProvider"
PROVIDER_DIRECTML = "DmlExecutionProvider"
# OpenVINO is faster on the chips of Intel
_VENDOR_INTEL = 0x8086

KIND_DISCRETE_GPU = "discrete_gpu"
KIND_INTEGRATED_GPU = "integrated_gpu"
KIND_NPU = "npu"
KIND_CPU = "cpu"

_RANK_CUDA = 0
_RANK_OV_DISCRETE_GPU = 10
_RANK_OV_INTEGRATED_GPU = 20
_RANK_OV_NPU = 30
# OpenVINO-on-CPU ranks below bounded PyTorch CPU: measured slower on a loaded
# host (it spreads over every core and contends with decode/Tornado), so auto
# mode never picks it; an explicit "openvino" request with no GPU/NPU still can.
_RANK_TORCH_CPU = 100
_RANK_OV_CPU = 110

_PROBE_LOCK = threading.Lock()
_PROBE_CACHE: list[InferenceDevice] | None = None
_FREE_CACHE: list[InferenceDevice] | None = None


@dataclass(frozen=True)
class InferenceDevice:
    """One usable inference target, ranked lower-is-better."""

    backend: str
    device: str
    kind: str
    name: str
    rank: int
    native_id: str | None = None
    # Of ONNX Runtime, and the number of the card there
    provider: str | None = None
    number: int = 0

    @property
    def key(self) -> str:
        """Tell this chip apart from the others."""
        return f"{self.provider or self.backend}:{self.native_id or self.device}"

    @property
    def is_processor(self) -> bool:
        """Return True if this is no graphics card or other extra chip."""
        return self.kind == KIND_CPU

    @property
    def is_untested(self) -> bool:
        """Return True for cards that nobody has tried TNS with yet."""
        return self.backend == BACKEND_ONNX

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly representation."""
        return asdict(self)

    @property
    def label(self) -> str:
        """Human-readable label for logs and health telemetry."""
        kind = {
            KIND_DISCRETE_GPU: "discrete GPU",
            KIND_INTEGRATED_GPU: "integrated GPU",
            KIND_NPU: "NPU",
            KIND_CPU: "CPU",
        }.get(self.kind, self.kind)
        backend = {
            BACKEND_CUDA: "CUDA",
            BACKEND_OPENVINO: "OpenVINO",
            BACKEND_CPU: "PyTorch",
            BACKEND_ONNX: (
                "CUDA" if self.provider == PROVIDER_CUDA else "DirectML"
            ),
        }.get(self.backend, self.backend)
        native = f" {self.native_id}" if self.native_id else ""
        return f"{backend}{native} ({self.name}, {kind})"


def openvino_to_ultralytics_device(native_id: str) -> str:
    """Map an OpenVINO device id (GPU, GPU.1, NPU, CPU) to the Ultralytics name.

    Ultralytics takes PyTorch-style names for OpenVINO models and maps ``xpu:N``
    to ``GPU.N`` and ``npu`` to ``NPU`` itself.
    """
    name, _, index = native_id.upper().partition(".")
    if name == "GPU":
        return f"xpu:{index or 0}"
    if name == "NPU":
        return "npu"
    return "cpu"


def _probe_cuda() -> list[InferenceDevice]:
    try:
        import torch  # noqa: PLC0415
    except ImportError:
        return []
    try:
        cuda_mod = getattr(torch, "cuda", None)
        is_avail = getattr(cuda_mod, "is_available", None)
        if not (callable(is_avail) and is_avail()):
            return []
        device_count = getattr(cuda_mod, "device_count", None)
        count = int(device_count()) if callable(device_count) else 1
    except Exception as err:  # noqa: BLE001
        LOGGER.debug("CUDA probe failed: %s", err)
        return []
    devices: list[InferenceDevice] = []
    for idx in range(max(count, 0)):
        try:
            name = str(cuda_mod.get_device_name(idx))
        except Exception:  # noqa: BLE001
            name = f"CUDA device {idx}"
        devices.append(
            InferenceDevice(
                backend=BACKEND_CUDA,
                device=f"cuda:{idx}",
                kind=KIND_DISCRETE_GPU,
                name=name,
                rank=_RANK_CUDA + idx,
                native_id=f"cuda:{idx}",
            )
        )
    return devices


def _ov_property(core: Any, device: str, prop: str) -> str | None:
    try:
        value = core.get_property(device, prop)
    except Exception:  # noqa: BLE001
        return None
    return str(value) if value is not None else None


def _probe_openvino() -> list[InferenceDevice]:
    try:
        import openvino as ov  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return []
    try:
        core = ov.Core()
        available = list(core.available_devices)
    except Exception as err:  # noqa: BLE001
        LOGGER.debug("OpenVINO device enumeration failed: %s", err)
        return []

    devices: list[InferenceDevice] = []
    for order, native_id in enumerate(available):
        family = str(native_id).upper().partition(".")[0]
        name = _ov_property(core, native_id, "FULL_DEVICE_NAME") or str(native_id)
        if family == "GPU":
            gpu_type = (_ov_property(core, native_id, "GPU_DEVICE_TYPE") or "").lower()
            discrete = "discrete" in gpu_type or gpu_type.endswith("dgpu")
            kind = KIND_DISCRETE_GPU if discrete else KIND_INTEGRATED_GPU
            rank = _RANK_OV_DISCRETE_GPU if discrete else _RANK_OV_INTEGRATED_GPU
        elif family == "NPU":
            kind, rank = KIND_NPU, _RANK_OV_NPU
        elif family == "CPU":
            kind, rank = KIND_CPU, _RANK_OV_CPU
        else:
            continue
        devices.append(
            InferenceDevice(
                backend=BACKEND_OPENVINO,
                device=openvino_to_ultralytics_device(str(native_id)),
                kind=kind,
                name=name.strip(),
                rank=rank + order,
                native_id=str(native_id),
            )
        )
    return devices


def _torch_cpu() -> InferenceDevice:
    return InferenceDevice(
        backend=BACKEND_CPU,
        device="cpu",
        kind=KIND_CPU,
        name="CPU",
        rank=_RANK_TORCH_CPU,
    )


def probe_inference_devices(*, refresh: bool = False) -> list[InferenceDevice]:
    """Return every usable inference device on this host, best first.

    The scan runs once per process (driver enumeration is slow) unless
    ``refresh`` is set. A PyTorch CPU entry is always present.
    """
    global _PROBE_CACHE  # noqa: PLW0603
    with _PROBE_LOCK:
        if _PROBE_CACHE is not None and not refresh:
            return list(_PROBE_CACHE)
        devices = [*_probe_cuda(), *_probe_openvino(), _torch_cpu()]
        devices.sort(key=lambda dev: dev.rank)
        _PROBE_CACHE = devices
        LOGGER.info(
            "Inference devices detected (best first): %s",
            ", ".join(dev.label for dev in devices),
        )
        return list(devices)


def best_inference_device(
    *, backends: tuple[str, ...] | None = None
) -> InferenceDevice:
    """Return the highest-ranked device, optionally limited to some backends."""
    for dev in probe_inference_devices():
        if backends is None or dev.backend in backends:
            return dev
    return _torch_cpu()


def find_openvino_device(ultralytics_device: str) -> InferenceDevice | None:
    """Return the probed OpenVINO device matching an Ultralytics name, if any."""
    wanted = (ultralytics_device or "").strip().lower()
    if wanted == "xpu":
        wanted = "xpu:0"
    for dev in probe_inference_devices():
        if dev.backend == BACKEND_OPENVINO and dev.device == wanted:
            return dev
    return None


def _directml_cards(ort: Any) -> list[InferenceDevice]:
    """Return the NVIDIA and AMD cards that DirectX 12 knows."""
    cards = []
    for entry in ort.get_ep_devices():
        if entry.ep_name != PROVIDER_DIRECTML:
            continue
        if entry.device.vendor_id == _VENDOR_INTEL:
            continue
        facts = dict(entry.device.metadata)
        number = int(dict(entry.ep_options).get("device_id", 0))
        discrete = str(facts.get("Discrete", "1")) == "1"
        cards.append(
            InferenceDevice(
                backend=BACKEND_ONNX,
                device=f"dml:{number}",
                kind=KIND_DISCRETE_GPU if discrete else KIND_INTEGRATED_GPU,
                name=str(facts.get("Description") or entry.device.vendor or "GPU"),
                rank=(_RANK_CUDA if discrete else _RANK_OV_NPU) + number,
                native_id=str(number),
                provider=PROVIDER_DIRECTML,
                number=number,
            )
        )
    return cards


def _probe_onnxruntime() -> list[InferenceDevice]:
    """Return the cards that the free AI models can use besides those of Intel."""
    try:
        import onnxruntime as ort  # noqa: PLC0415

        providers = ort.get_available_providers()
        if PROVIDER_CUDA in providers:
            return [
                InferenceDevice(
                    backend=BACKEND_ONNX,
                    device="cuda:0",
                    kind=KIND_DISCRETE_GPU,
                    name="NVIDIA GPU",
                    rank=_RANK_CUDA,
                    native_id="0",
                    provider=PROVIDER_CUDA,
                )
            ]
        return _directml_cards(ort) if PROVIDER_DIRECTML in providers else []
    except Exception as err:  # noqa: BLE001
        LOGGER.debug("ONNX Runtime can not be used: %s", err)
        return []


def processor() -> InferenceDevice:
    """Return the processor, which every PC has."""
    return InferenceDevice(
        backend=BACKEND_OPENVINO,
        device="cpu",
        kind=KIND_CPU,
        name="Processor",
        rank=_RANK_OV_CPU,
        native_id="CPU",
    )


def devices_for_free_models(*, refresh: bool = False) -> list[InferenceDevice]:
    """Return what the free AI models can run on, the best first."""
    global _FREE_CACHE  # noqa: PLW0603
    with _PROBE_LOCK:
        if _FREE_CACHE is None or refresh:
            graphics = [dev for dev in _probe_openvino() if dev.kind != KIND_CPU]
            found = [*_probe_onnxruntime(), *graphics]
            # An NPU does not run every model, so it is only used if somebody asks
            found.sort(key=lambda dev: (dev.kind == KIND_NPU, dev.rank))
            _FREE_CACHE = [*found, processor()]
            LOGGER.info(
                "AI can run on (best first): %s",
                ", ".join(dev.label for dev in _FREE_CACHE),
            )
        return list(_FREE_CACHE)


def device_for_free_models(wanted: str | None) -> InferenceDevice:
    """Return the chip that the user chose, or the best one.

    Settings that were made for YOLO keep their meaning: ``cuda:0`` is an NVIDIA card,
    ``openvino`` and ``xpu:0`` the graphics of Intel.
    """
    devices = devices_for_free_models()
    name = str(wanted or "").strip().lower()
    if name in ("cpu", "processor"):
        return devices[-1]
    if name in ("xpu", "openvino", "gpu", "intel"):
        name = "xpu:0"
    for device in devices:
        if device.device == name:
            return device
    if name.startswith("cuda") or name.isdigit():
        cards = [device for device in devices if device.backend == BACKEND_ONNX]
        if cards:
            return cards[0]
    if name not in ("", "auto", "inherit"):
        LOGGER.warning("The AI can not run on %s, using %s", wanted, devices[0].label)
    return next(device for device in devices if device.kind != KIND_NPU)


def reset_probe_cache() -> None:
    """Forget the cached scan (tests, or after a driver install)."""
    global _PROBE_CACHE, _FREE_CACHE  # noqa: PLW0603
    with _PROBE_LOCK:
        _PROBE_CACHE = _FREE_CACHE = None
