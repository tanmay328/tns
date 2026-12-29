"""Compute & accelerator preferences for Viseron AI / decode components.

Stores a top-level ``compute:`` block in config.yaml, resolves global+per-component
device prefs, and builds UI inventory rows from live component status + recording
feature intent + hardware probe.
"""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass
from typing import Any, Literal

from tns.helpers.ai_models import is_free_model

LOGGER = logging.getLogger(__name__)

INHERIT = "inherit"
AUTO = "auto"

ComputeBadge = Literal[
    "on",
    "starting",
    "failed",
    "missing_deps",
    "off_needs_config",
    "remote",
]

DOMAIN_FEATURE_LABELS: dict[str, str] = {
    "object_detector": "Object detection",
    "motion_detector": "Motion",
    "face_recognition": "Face recognition",
    "license_plate_recognition": "License plates",
    "camera": "Camera decode / capture",
    "nvr": "NVR",
}


@dataclass(frozen=True)
class ComputeComponentSpec:
    """Static catalog entry for one accelerator-capable component."""

    name: str
    title: str
    domains: tuple[str, ...]
    remote: bool = False
    # Primary device field key in compute.components.<name>
    device_key: str | None = "device"
    # Allowed explicit values (None = free-form string like Ultralytics device)
    options: tuple[str, ...] | None = None
    # Extra keys stored alongside device (darknet)
    extra_keys: tuple[str, ...] = ()


COMPUTE_CAPABLE_COMPONENTS: tuple[ComputeComponentSpec, ...] = (
    ComputeComponentSpec(
        name="detr",
        title="AI object detection",
        domains=("object_detector",),
        options=None,
    ),
    ComputeComponentSpec(
        name="yolo",
        title="YOLO",
        domains=("object_detector",),
        options=None,  # cpu, cuda:0, openvino, custom
    ),
    ComputeComponentSpec(
        name="darknet",
        title="Darknet",
        domains=("object_detector",),
        device_key=None,
        extra_keys=("dnn_backend", "dnn_target"),
        options=None,
    ),
    ComputeComponentSpec(
        name="edgetpu",
        title="EdgeTPU",
        domains=("object_detector",),
        options=(":0", "cpu"),
    ),
    ComputeComponentSpec(
        name="hailo",
        title="Hailo",
        domains=("object_detector",),
        device_key=None,  # auto VDevice — status only
    ),
    ComputeComponentSpec(
        name="fastalpr",
        title="fastALPR",
        domains=("license_plate_recognition",),
        options=("auto", "cpu", "cuda"),
    ),
    ComputeComponentSpec(
        name="dlib",
        title="dlib",
        domains=("face_recognition",),
        device_key="model",
        options=("hog", "cnn"),
    ),
    ComputeComponentSpec(
        name="ffmpeg",
        title="FFmpeg",
        domains=("camera",),
        device_key="hwaccel",
        options=("auto", "cuda", "d3d11va", "dxva2", "vaapi", "qsv", "none"),
    ),
    ComputeComponentSpec(
        name="gstreamer",
        title="GStreamer",
        domains=("camera",),
        device_key="hwaccel",
        options=("auto", "inherit", "cuda", "d3d11va", "vaapi", "none"),
    ),
    ComputeComponentSpec(
        name="deepstack",
        title="DeepStack",
        domains=("object_detector", "face_recognition", "license_plate_recognition"),
        remote=True,
        device_key=None,
    ),
    ComputeComponentSpec(
        name="codeprojectai",
        title="CodeProject.AI",
        domains=("object_detector", "face_recognition", "license_plate_recognition"),
        remote=True,
        device_key=None,
    ),
    ComputeComponentSpec(
        name="compreface",
        title="CompreFace",
        domains=("face_recognition",),
        remote=True,
        device_key=None,
    ),
)

_CATALOG_BY_NAME = {spec.name: spec for spec in COMPUTE_CAPABLE_COMPONENTS}


def default_compute_config() -> dict[str, Any]:
    """Return default compute preferences."""
    components: dict[str, Any] = {}
    for spec in COMPUTE_CAPABLE_COMPONENTS:
        if spec.remote or spec.device_key is None and not spec.extra_keys:
            continue
        entry: dict[str, Any] = {}
        if spec.device_key:
            entry[spec.device_key] = INHERIT
        for key in spec.extra_keys:
            entry[key] = INHERIT
        components[spec.name] = entry
    return {
        "global_ai_device": AUTO,
        "ffmpeg_hwaccel": AUTO,
        "components": components,
    }


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def read_compute_from_data(data: dict[str, Any]) -> dict[str, Any]:
    """Read and normalize compute block from config.yaml data."""
    base = default_compute_config()
    raw = _as_dict(data.get("compute"))
    if not raw:
        return base

    global_ai = raw.get("global_ai_device", AUTO)
    if not isinstance(global_ai, str) or not global_ai.strip():
        global_ai = AUTO
    else:
        global_ai = global_ai.strip()

    ffmpeg_hw = raw.get("ffmpeg_hwaccel", AUTO)
    if not isinstance(ffmpeg_hw, str) or not ffmpeg_hw.strip():
        ffmpeg_hw = AUTO
    else:
        ffmpeg_hw = ffmpeg_hw.strip().lower()

    components = copy.deepcopy(base["components"])
    raw_comps = _as_dict(raw.get("components"))
    for name, entry in raw_comps.items():
        if name not in _CATALOG_BY_NAME:
            continue
        if not isinstance(entry, dict):
            continue
        spec = _CATALOG_BY_NAME[name]
        cleaned: dict[str, Any] = {}
        if spec.device_key and spec.device_key in entry:
            val = entry[spec.device_key]
            cleaned[spec.device_key] = (
                str(val).strip() if isinstance(val, str) and val.strip() else INHERIT
            )
        elif spec.device_key:
            cleaned[spec.device_key] = INHERIT
        for key in spec.extra_keys:
            if key in entry and isinstance(entry[key], str) and entry[key].strip():
                cleaned[key] = entry[key].strip()
            else:
                cleaned[key] = INHERIT
        if cleaned:
            components[name] = cleaned

    # FFmpeg also mirrored under components.ffmpeg.hwaccel for UI consistency
    if "ffmpeg" in components:
        components["ffmpeg"]["hwaccel"] = ffmpeg_hw

    return {
        "global_ai_device": global_ai,
        "ffmpeg_hwaccel": ffmpeg_hw,
        "components": components,
    }


def normalize_compute_payload(
    payload: dict[str, Any],
    base: dict[str, Any] | None = None,
    *,
    cuda_available: bool = False,
) -> dict[str, Any]:
    """Validate and merge a compute PUT payload onto base prefs."""
    current = copy.deepcopy(base or default_compute_config())
    if not isinstance(payload, dict):
        raise TypeError("compute must be an object")

    if "global_ai_device" in payload:
        raw = payload["global_ai_device"]
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            current["global_ai_device"] = AUTO
        elif isinstance(raw, str):
            current["global_ai_device"] = raw.strip()
        else:
            raise TypeError("global_ai_device must be a string")

    if "ffmpeg_hwaccel" in payload:
        raw = payload["ffmpeg_hwaccel"]
        if not isinstance(raw, str) or not raw.strip():
            current["ffmpeg_hwaccel"] = AUTO
        else:
            current["ffmpeg_hwaccel"] = raw.strip().lower()

    comps_in = payload.get("components")
    if comps_in is not None:
        if not isinstance(comps_in, dict):
            raise TypeError("compute.components must be an object")
        for name, entry in comps_in.items():
            if name not in _CATALOG_BY_NAME:
                continue
            if not isinstance(entry, dict):
                raise TypeError(f"compute.components.{name} must be an object")
            spec = _CATALOG_BY_NAME[name]
            if spec.remote:
                continue
            dest = dict(current["components"].get(name) or {})
            if spec.device_key and spec.device_key in entry:
                val = entry[spec.device_key]
                if val is None or (isinstance(val, str) and not str(val).strip()):
                    dest[spec.device_key] = INHERIT
                else:
                    dest[spec.device_key] = str(val).strip()
            for key in spec.extra_keys:
                if key in entry:
                    val = entry[key]
                    if val is None or (isinstance(val, str) and not str(val).strip()):
                        dest[key] = INHERIT
                    else:
                        dest[key] = str(val).strip()
            current["components"][name] = dest

    # Keep ffmpeg top-level and component mirror in sync
    ff = current["components"].get("ffmpeg")
    if isinstance(ff, dict) and "hwaccel" in ff:
        current["ffmpeg_hwaccel"] = str(ff["hwaccel"]).strip().lower() or AUTO
    current.setdefault("components", {})
    current["components"].setdefault("ffmpeg", {})
    current["components"]["ffmpeg"]["hwaccel"] = current["ffmpeg_hwaccel"]

    # Soft validation: warn if CUDA requested but unavailable (still allow custom)
    _ = cuda_available  # reserved for stricter validation later
    return current


def resolve_global_ai_device(
    global_ai_device: str,
    *,
    cuda_available: bool,
    openvino_available: bool = False,
) -> str:
    """Resolve auto/inherit global preference to a concrete YOLO-style device."""
    explicit = (global_ai_device or AUTO).strip()
    lowered = explicit.lower()
    if lowered in (AUTO, INHERIT, ""):
        if cuda_available:
            return "cuda:0"
        if openvino_available:
            return "openvino"
        return "cpu"
    return explicit


def resolve_component_device(
    spec: ComputeComponentSpec,
    component_prefs: dict[str, Any],
    global_ai_device: str,
    *,
    cuda_available: bool,
    openvino_available: bool = False,
) -> dict[str, str | None]:
    """Resolve inherit prefs for one component into concrete config values."""
    resolved_global = resolve_global_ai_device(
        global_ai_device,
        cuda_available=cuda_available,
        openvino_available=openvino_available,
    )
    out: dict[str, str | None] = {}

    if spec.name == "detr":
        raw = str(component_prefs.get("device") or INHERIT).strip()
        if raw.lower() in (INHERIT, ""):
            raw = (global_ai_device or AUTO).strip()
        # The best chip is found when the AI starts, so it may change with the PC
        out["device"] = None if raw.lower() in (AUTO, "") else raw
        return out

    if spec.name == "yolo":
        raw = str(component_prefs.get("device") or INHERIT).strip()
        if raw.lower() in (INHERIT, AUTO, ""):
            out["device"] = None if resolved_global.lower() == "cpu" else resolved_global
            if resolved_global.lower() == "cpu":
                out["device"] = "cpu"
        else:
            out["device"] = raw
        return out

    if spec.name == "fastalpr":
        raw = str(component_prefs.get("device") or INHERIT).strip().lower()
        if raw in (INHERIT, ""):
            if resolved_global.lower().startswith("cuda"):
                out["device"] = "cuda"
            elif resolved_global.lower() == "cpu":
                out["device"] = "cpu"
            else:
                out["device"] = "auto"
        else:
            out["device"] = raw
        return out

    if spec.name == "dlib":
        raw = str(component_prefs.get("model") or INHERIT).strip().lower()
        if raw in (INHERIT, AUTO, ""):
            out["model"] = "cnn" if cuda_available else "hog"
        else:
            out["model"] = raw
        return out

    if spec.name == "edgetpu":
        raw = str(component_prefs.get("device") or INHERIT).strip()
        if raw.lower() in (INHERIT, AUTO, ""):
            out["device"] = ":0"
        else:
            out["device"] = raw
        return out

    if spec.name == "darknet":
        backend = str(component_prefs.get("dnn_backend") or INHERIT).strip().lower()
        target = str(component_prefs.get("dnn_target") or INHERIT).strip().lower()
        if backend in (INHERIT, AUTO, ""):
            out["dnn_backend"] = "openvino" if openvino_available else "default"
        else:
            out["dnn_backend"] = backend
        if target in (INHERIT, AUTO, ""):
            out["dnn_target"] = "cpu"
        else:
            out["dnn_target"] = target
        return out

    if spec.name in ("ffmpeg", "gstreamer"):
        raw = str(component_prefs.get("hwaccel") or INHERIT).strip().lower()
        if raw in (INHERIT, ""):
            out["hwaccel"] = "auto"
        else:
            out["hwaccel"] = raw
        return out

    return out


def recommend_compute(
    *,
    cuda_available: bool,
    openvino_available: bool = False,
    ffmpeg_candidates: list[str] | None = None,
) -> dict[str, Any]:
    """Build recommended compute prefs from host probe."""
    cfg = default_compute_config()
    if cuda_available:
        cfg["global_ai_device"] = "cuda:0"
        preferred_ff = "cuda"
    elif openvino_available:
        cfg["global_ai_device"] = "openvino"
        preferred_ff = "auto"
    else:
        cfg["global_ai_device"] = "cpu"
        preferred_ff = "auto"

    candidates = [c.lower() for c in (ffmpeg_candidates or [])]
    if preferred_ff == "cuda" and "cuda" not in candidates and candidates:
        # Prefer first available OS decode backend when CUDA decode unavailable
        if "d3d11va" in candidates:
            preferred_ff = "d3d11va"
        else:
            preferred_ff = candidates[0]

    cfg["ffmpeg_hwaccel"] = preferred_ff
    cfg["components"]["ffmpeg"] = {"hwaccel": preferred_ff}
    return cfg


def _badge_from_component_info(
    info: dict[str, Any] | None,
    *,
    remote: bool,
) -> ComputeBadge:
    """Map live component status to a Compute tab badge."""
    if remote:
        return "remote"
    if not info:
        return "off_needs_config"

    raw_state = info.get("raw_state")
    state = info.get("state")
    if raw_state in ("loading", "retrying"):
        return "starting"
    if state == "failed":
        return "failed"
    if state == "missing_dependency":
        return "missing_deps"
    if state == "loaded" or (
        info.get("configured") and raw_state == "loaded"
    ):
        return "on"
    if state == "loaded":
        return "on"
    return "off_needs_config"


def _feature_labels_for_spec(
    spec: ComputeComponentSpec,
    recording_settings: dict[str, Any] | None,
) -> list[str]:
    """Humanized feature chips for a catalog row."""
    labels = [
        DOMAIN_FEATURE_LABELS.get(d, d.replace("_", " ").title()) for d in spec.domains
    ]
    rec = recording_settings or {}
    yolo = _as_dict(rec.get("yolo"))
    analytics = _as_dict(rec.get("analytics"))

    if spec.name == _ai_component(yolo):
        if yolo.get("enabled"):
            labels.append("Used by Recording")
        trespass = _as_dict(analytics.get("trespass"))
        people = _as_dict(analytics.get("people_counter"))
        if trespass.get("enabled"):
            labels.append("Tripwire")
        if people.get("enabled"):
            labels.append("People counter")
    if spec.name == "fastalpr":
        lpr = _as_dict(analytics.get("lpr"))
        if lpr.get("enabled"):
            labels.append("LPR (Recording)")
    if spec.name == "ffmpeg":
        labels.append("Video decode")
    return labels


def _ai_component(yolo: dict[str, Any]) -> str:
    """Return the component that runs the chosen AI model."""
    return "detr" if is_free_model(yolo.get("model_path")) else "yolo"


def _runtime_summary(info: dict[str, Any] | None) -> str | None:
    """Compact domain_entries summary."""
    if not info:
        return None
    entries = info.get("domain_entries") or []
    if not isinstance(entries, list) or not entries:
        return None
    by_domain: dict[str, list[str]] = {}
    failed: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        domain = str(entry.get("domain") or "")
        ident = str(entry.get("identifier") or "")
        state = str(entry.get("state") or "")
        by_domain.setdefault(domain, []).append(ident)
        if state in ("failed", "retrying"):
            failed.append(ident or domain)
    parts: list[str] = []
    for domain, ids in by_domain.items():
        label = DOMAIN_FEATURE_LABELS.get(domain, domain)
        parts.append(f"{label} · {len(ids)} camera{'s' if len(ids) != 1 else ''} loaded")
    if failed:
        parts.append(f"{len(failed)} failed ({', '.join(failed[:3])})")
    return " · ".join(parts) if parts else None


def _recording_enabled_but_off_warning(
    spec: ComputeComponentSpec,
    badge: ComputeBadge,
    recording_settings: dict[str, Any] | None,
) -> str | None:
    """Warn when Recording intends to use a component that is not loaded."""
    if badge == "on" or badge == "starting" or badge == "remote":
        return None
    rec = recording_settings or {}
    yolo = _as_dict(rec.get("yolo"))
    analytics = _as_dict(rec.get("analytics"))
    if spec.name == _ai_component(yolo) and yolo.get("enabled"):
        return "Enabled in Recording but not running, see the log"
    if spec.name == "fastalpr" and _as_dict(analytics.get("lpr")).get("enabled"):
        return (
            "LPR enabled in Recording but fastALPR is not loaded — "
            "enable fastALPR on Components"
        )
    return None


def build_compute_row(
    spec: ComputeComponentSpec,
    component_info: dict[str, Any] | None,
    recording_settings: dict[str, Any] | None,
    compute_prefs: dict[str, Any],
    health: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build one inventory row for the Compute tab."""
    badge = _badge_from_component_info(component_info, remote=spec.remote)
    hw = _as_dict(health)
    if (
        spec.name in ("yolo", "detr")
        and hw.get("yolo_warmup_status") == "warming_up"
        and badge not in ("failed", "missing_deps")
    ):
        badge = "starting"
    features = _feature_labels_for_spec(spec, recording_settings)
    warning = _recording_enabled_but_off_warning(spec, badge, recording_settings)

    prefs = _as_dict(_as_dict(compute_prefs.get("components")).get(spec.name))
    device_options: list[dict[str, str]] = []
    if not spec.remote and (spec.device_key or spec.extra_keys):
        device_options.append({"value": INHERIT, "label": "Inherit global"})
        if spec.options:
            for opt in spec.options:
                if opt == INHERIT:
                    continue
                device_options.append({"value": opt, "label": opt})
        elif spec.name == "detr":
            device_options.extend(
                [
                    {"value": "cpu", "label": "Processor"},
                    {"value": "openvino", "label": "Intel graphics"},
                    {"value": "cuda:0", "label": "NVIDIA or AMD (not tested yet)"},
                ]
            )
        elif spec.name == "yolo":
            device_options.extend(
                [
                    {"value": "cpu", "label": "CPU"},
                    {"value": "cuda:0", "label": "NVIDIA CUDA (cuda:0)"},
                    {"value": "openvino", "label": "OpenVINO"},
                ]
            )

    current_device = None
    if spec.device_key:
        current_device = prefs.get(spec.device_key, INHERIT)
    if spec.name == "ffmpeg":
        current_device = compute_prefs.get("ffmpeg_hwaccel", AUTO)
        if hw.get("hwaccel_backend"):
            features = list(features) + [f"hwaccel: {hw['hwaccel_backend']}"]

    return {
        "name": spec.name,
        "title": spec.title,
        "remote": spec.remote,
        "badge": badge,
        "features": features,
        "domains": list(spec.domains),
        "runtime": _runtime_summary(component_info),
        "warning": warning,
        "configured": bool(component_info.get("configured")) if component_info else False,
        "state": (component_info or {}).get("state"),
        "raw_state": (component_info or {}).get("raw_state"),
        "device_key": spec.device_key,
        "extra_keys": list(spec.extra_keys),
        "current_device": current_device,
        "prefs": prefs,
        "options": device_options,
        "configure_path": "/components",
    }


def build_compute_inventory(
    *,
    compute_prefs: dict[str, Any],
    components_by_name: dict[str, dict[str, Any]],
    recording_settings: dict[str, Any] | None,
    health: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build full compute inventory + summary for the UI."""
    rows: list[dict[str, Any]] = []
    summary = {
        "on": 0,
        "starting": 0,
        "failed": 0,
        "missing_deps": 0,
        "off_needs_config": 0,
        "remote": 0,
        "needs_attention": 0,
    }
    for spec in COMPUTE_CAPABLE_COMPONENTS:
        info = components_by_name.get(spec.name)
        row = build_compute_row(
            spec, info, recording_settings, compute_prefs, health=health
        )
        rows.append(row)
        badge = row["badge"]
        if badge in summary:
            summary[badge] += 1
        if badge in ("failed", "missing_deps") or row.get("warning"):
            summary["needs_attention"] += 1

    return {
        "prefs": compute_prefs,
        "rows": rows,
        "summary": summary,
        "catalog": [
            {
                "name": s.name,
                "title": s.title,
                "remote": s.remote,
                "domains": list(s.domains),
                "device_key": s.device_key,
                "extra_keys": list(s.extra_keys),
            }
            for s in COMPUTE_CAPABLE_COMPONENTS
        ],
    }


def apply_compute_to_config_data(
    data: dict[str, Any],
    compute_prefs: dict[str, Any],
    *,
    cuda_available: bool = False,
    openvino_available: bool = False,
) -> bool:
    """Write resolved device settings into existing component YAML sections.

    Does **not** write a top-level ``compute:`` key — that would be treated as a
    Viseron component on reload (``tns.components.compute``). Prefs are stored
    in the recording settings store instead. Removes a legacy ``compute:`` block
    if present.
    """
    changed = False
    if "compute" in data:
        data.pop("compute", None)
        changed = True

    global_ai = str(compute_prefs.get("global_ai_device") or AUTO)
    comps = _as_dict(compute_prefs.get("components"))

    if isinstance(data.get("detr"), dict):
        resolved = resolve_component_device(
            _CATALOG_BY_NAME["detr"],
            _as_dict(comps.get("detr")),
            global_ai,
            cuda_available=cuda_available,
            openvino_available=openvino_available,
        )
        od = data["detr"].setdefault("object_detector", {})
        if isinstance(od, dict) and od.get("device") != resolved["device"]:
            changed = True
            if resolved["device"]:
                od["device"] = resolved["device"]
            else:
                od.pop("device", None)

    # YOLO
    if isinstance(data.get("yolo"), dict):
        spec = _CATALOG_BY_NAME["yolo"]
        resolved = resolve_component_device(
            spec,
            _as_dict(comps.get("yolo")),
            global_ai,
            cuda_available=cuda_available,
            openvino_available=openvino_available,
        )
        od = data["yolo"].setdefault("object_detector", {})
        if not isinstance(od, dict):
            data["yolo"]["object_detector"] = {}
            od = data["yolo"]["object_detector"]
        device = resolved.get("device")
        if device and str(device).lower() not in ("auto",):
            if od.get("device") != device:
                od["device"] = device
                changed = True
        elif "device" in od:
            od.pop("device", None)
            changed = True

    # fastALPR
    if isinstance(data.get("fastalpr"), dict):
        spec = _CATALOG_BY_NAME["fastalpr"]
        resolved = resolve_component_device(
            spec,
            _as_dict(comps.get("fastalpr")),
            global_ai,
            cuda_available=cuda_available,
            openvino_available=openvino_available,
        )
        lpr = data["fastalpr"].setdefault("license_plate_recognition", {})
        if isinstance(lpr, dict) and resolved.get("device"):
            if lpr.get("device") != resolved["device"]:
                lpr["device"] = resolved["device"]
                changed = True

    # dlib
    if isinstance(data.get("dlib"), dict):
        spec = _CATALOG_BY_NAME["dlib"]
        resolved = resolve_component_device(
            spec,
            _as_dict(comps.get("dlib")),
            global_ai,
            cuda_available=cuda_available,
            openvino_available=openvino_available,
        )
        fr = data["dlib"].setdefault("face_recognition", {})
        if isinstance(fr, dict) and resolved.get("model"):
            if fr.get("model") != resolved["model"]:
                fr["model"] = resolved["model"]
                changed = True

    # edgetpu
    if isinstance(data.get("edgetpu"), dict):
        spec = _CATALOG_BY_NAME["edgetpu"]
        resolved = resolve_component_device(
            spec,
            _as_dict(comps.get("edgetpu")),
            global_ai,
            cuda_available=cuda_available,
            openvino_available=openvino_available,
        )
        od = data["edgetpu"].setdefault("object_detector", {})
        if isinstance(od, dict) and resolved.get("device"):
            if od.get("device") != resolved["device"]:
                od["device"] = resolved["device"]
                changed = True

    # darknet
    if isinstance(data.get("darknet"), dict):
        spec = _CATALOG_BY_NAME["darknet"]
        resolved = resolve_component_device(
            spec,
            _as_dict(comps.get("darknet")),
            global_ai,
            cuda_available=cuda_available,
            openvino_available=openvino_available,
        )
        od = data["darknet"].setdefault("object_detector", {})
        if isinstance(od, dict):
            if resolved.get("dnn_backend") and od.get("dnn_backend") != resolved[
                "dnn_backend"
            ]:
                od["dnn_backend"] = resolved["dnn_backend"]
                changed = True
            if resolved.get("dnn_target") and od.get("dnn_target") != resolved[
                "dnn_target"
            ]:
                od["dnn_target"] = resolved["dnn_target"]
                changed = True

    return changed


def inject_compute_prefs_into_component_config(
    component_name: str,
    component_config: dict[str, Any],
    compute_prefs: dict[str, Any],
    *,
    cuda_available: bool = False,
    openvino_available: bool = False,
) -> dict[str, Any]:
    """Apply stashed compute prefs when enabling a component (mutate copy)."""
    spec = _CATALOG_BY_NAME.get(component_name)
    if spec is None or spec.remote:
        return component_config
    result = copy.deepcopy(component_config)
    prefs = _as_dict(_as_dict(compute_prefs.get("components")).get(component_name))
    global_ai = str(compute_prefs.get("global_ai_device") or AUTO)
    resolved = resolve_component_device(
        spec,
        prefs,
        global_ai,
        cuda_available=cuda_available,
        openvino_available=openvino_available,
    )

    if component_name in ("yolo", "detr"):
        od = result.setdefault("object_detector", {})
        if isinstance(od, dict) and resolved.get("device"):
            od["device"] = resolved["device"]
    elif component_name == "fastalpr":
        lpr = result.setdefault("license_plate_recognition", {})
        if isinstance(lpr, dict) and resolved.get("device"):
            lpr["device"] = resolved["device"]
    elif component_name == "dlib":
        fr = result.setdefault("face_recognition", {})
        if isinstance(fr, dict) and resolved.get("model"):
            fr["model"] = resolved["model"]
    elif component_name == "edgetpu":
        od = result.setdefault("object_detector", {})
        if isinstance(od, dict) and resolved.get("device"):
            od["device"] = resolved["device"]
    elif component_name == "darknet":
        od = result.setdefault("object_detector", {})
        if isinstance(od, dict):
            if resolved.get("dnn_backend"):
                od["dnn_backend"] = resolved["dnn_backend"]
            if resolved.get("dnn_target"):
                od["dnn_target"] = resolved["dnn_target"]

    return result
