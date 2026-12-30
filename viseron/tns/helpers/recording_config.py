"""Recording mode presets, storage tiers, schedule, and playback settings engine."""

from __future__ import annotations

import copy
import logging
import os
import shutil
import tempfile
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq, TaggedScalar

from tns.components.background_subtractor import CAMERA_SCHEMA as BS_CAMERA_SCHEMA
from tns.components.ffmpeg.camera import RECORDER_SCHEMA as FFMPEG_RECORDER_SCHEMA
from tns.components.ffmpeg.const import (
    ANALYSIS_STREAMS,
    CONFIG_ANALYSIS_STREAM,
    DEFAULT_ANALYSIS_STREAM,
)
from tns.components.mog2 import CAMERA_SCHEMA as MOG2_CAMERA_SCHEMA
from tns.components.onvif.const import DEFAULT_FALLBACK_TO_MOG2
from tns.components.onvif.motion_detector import (
    CAMERA_SCHEMA as ONVIF_MOTION_CAMERA_SCHEMA,
)
from tns.components.storage.config import (
    StorageRoot,
    _is_reserved_path,
    normalize_tier_path,
)
from tns.components.storage.const import (
    COMPONENT as STORAGE_COMPONENT,
    DEFAULT_TIER_PATH,
)
from tns.components.detr import CONFIG_SCHEMA as DETR_CONFIG_SCHEMA
from tns.components.yolo import CONFIG_SCHEMA as YOLO_CONFIG_SCHEMA
from tns.components.yolo.const import (
    DEFAULT_CPU_THREADS,
    DEFAULT_INFERENCE_CONCURRENCY,
    DEFAULT_IOU,
    DEFAULT_MIN_CONFIDENCE,
)
from tns.config import load_secrets
from tns.const import DEFAULT_CONFIG_TEMPLATES
from tns.domains.camera.config import RECORDING_SCHEDULE_SCHEMA
from tns.domains.camera.const import (
    DEFAULT_CREATE_EVENT_CLIP,
    DEFAULT_IDLE_TIMEOUT,
    DEFAULT_LOOKBACK,
    DEFAULT_MAX_RECORDING_TIME,
    DEFAULT_SAVE_TO_DISK,
)
from tns.helpers import utcnow
from tns.helpers.ai_models import DEFAULT_MODEL, YOLO_UNLOCKED, is_free_model
from tns.domains.object_detector.const import CONFIG_LABEL_TRIGGER_RECORDER
from tns.domains.object_detector.tripwire import (
    DEFAULT_TRIPWIRE_JITTER_SENSITIVITY,
    DEFAULT_TRIPWIRE_LINE_MODE,
    MAX_JITTER_SENSITIVITY,
    MIN_JITTER_SENSITIVITY,
    VALID_LINE_MODES,
    normalize_jitter_sensitivity,
    normalize_line_mode,
)
from tns.domains.motion_detector.const import (
    DEFAULT_AREA as DEFAULT_MOTION_AREA,
    DEFAULT_FPS as DEFAULT_MOTION_FPS,
    DEFAULT_MAX_RECORDER_KEEPALIVE,
    DEFAULT_RECORDER_KEEPALIVE,
)
from tns.helpers.camera_sources import resolve_camera_source_types
from tns.helpers.compute_config import (
    apply_compute_to_config_data,
    build_compute_inventory,
    default_compute_config,
    normalize_compute_payload,
    read_compute_from_data,
    recommend_compute,
)
from tns.helpers.config_validation import format_validation_error
from tns.helpers.filesystem_browser import (
    _find_existing_ancestor,
    _normalize_browse_path,
    get_disk_metrics,
    is_directory_writable,
)
from tns.helpers.motion_in_use import motion_in_use
from tns.helpers.storage import Storage

if TYPE_CHECKING:
    from tns import TNS

LOGGER = logging.getLogger(__name__)

RECORDING_SETTINGS_STORAGE_KEY = "recording_settings"
VALID_MOTION_ENGINES = ("onvif", "mog2", "background_subtractor")
ALL_MOTION_ENGINES = ("onvif", "mog2", "background_subtractor", "none")
EDGE_MOTION_ENGINE = "onvif"
PC_MOTION_ENGINE = "mog2"
TNS_MOTION_ENGINES = ("mog2", "background_subtractor")
DEFAULT_TNS_MOTION_ENGINE = "mog2"
# Operator-facing view over (motion engine, fallback_to_mog2). Never stored on its
# own, so global, per-camera and mode-preset writes cannot disagree with it.
DETECTION_SOURCES = ("camera_first", "camera_only", "tns")
DEFAULT_DETECTION_SOURCE = "camera_first"
# "sub_stream" records the sub stream until the network has recovered.
SLOW_NETWORK_ACTIONS = ("warn", "sub_stream")
DEFAULT_SLOW_NETWORK_ACTION = "warn"
DEFAULT_YOLO_MODEL_PATH = DEFAULT_MODEL
# The free models first, YOLO only for whoever has it from before
AI_COMPONENTS = ("detr", "yolo")
_AI_SCHEMAS = {"detr": DETR_CONFIG_SCHEMA, "yolo": YOLO_CONFIG_SCHEMA}
_ONLY_FOR_YOLO = ("iou", "inference_concurrency", "half_precision")
DEFAULT_RETENTION_DAYS = 7
ALLOWED_PLAYBACK_TABS = ("events", "timeline")
ALLOWED_PLAYBACK_SPEEDS = (0.5, 1, 2, 5, 10)
DEFAULT_YOLO_LABEL_CONFIDENCE = 0.75
_VALID_SCHEDULE_SECTION_KEYS = ("events", "continuous")

VALID_RECORDING_FORMATS: tuple[str, ...] = ("copy", "mp4", "h265", "h265_plus")
DEFAULT_RECORDING_FORMAT = "copy"

RECORDING_FORMAT_PRESETS: dict[str, dict[str, Any]] = {
    "copy": {
        "id": "copy",
        "label": "Stream Copy (Original)",
        "description": (
            "Recommended: remux the main (HD) camera stream with zero re-encoding. "
            "Does not change resolution. Live multi-grid stays on the SD substream."
        ),
        "codec": None,
        "output_args": [],
    },
    "mp4": {
        "id": "mp4",
        "label": "MP4 (H.264)",
        "description": (
            "Re-encode the main stream to H.264 MP4 for browser compatibility. "
            "Cameras that already send H.264 are copied as they are. Every other "
            "camera is encoded on the CPU, so use it for a few cameras only."
        ),
        "codec": "libx264",
        "output_args": ["-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p"],
    },
    "h265": {
        "id": "h265",
        "label": "H.265 (HEVC)",
        "description": (
            "Re-encode the main stream to H.265/HEVC for smaller files. "
            "Cameras that already send H.265 are copied as they are. Every other "
            "camera is encoded on the CPU; with many cameras, recordings lose video."
        ),
        "codec": "libx265",
        "output_args": ["-preset", "veryfast", "-crf", "26", "-tag:v", "hvc1"],
    },
    "h265_plus": {
        "id": "h265_plus",
        "label": "H.265+ (High Compression)",
        "description": (
            "Long-GOP H.265 re-encode of the main stream for maximum storage savings. "
            "Cameras that already send H.265 are copied as they are. Every other "
            "camera has the highest CPU cost; with many cameras, recordings lose "
            "video. Turning on H.265 in the camera itself costs nothing."
        ),
        "codec": "libx265",
        "output_args": [
            "-preset",
            "faster",
            "-crf",
            "28",
            "-tag:v",
            "hvc1",
            "-x265-params",
            "keyint=150:min-keyint=25:scenecut=40:bframes=4",
        ],
    },
}

DEFAULT_DOWNLOAD_CONTAINER = "mp4"

DOWNLOAD_CONTAINER_PRESETS: dict[str, dict[str, Any]] = {
    "mp4": {
        "id": "mp4",
        "label": "MP4",
        "muxer": "mp4",
        "extension": "mp4",
        "content_type": "video/mp4",
        "output_args": ["-movflags", "+faststart"],
        "supports_hevc": True,
    },
    "mkv": {
        "id": "mkv",
        "label": "MKV",
        "muxer": "matroska",
        "extension": "mkv",
        "content_type": "video/x-matroska",
        "output_args": [],
        "supports_hevc": True,
    },
    "ts": {
        "id": "ts",
        "label": "MPEG-TS",
        "muxer": "mpegts",
        "extension": "ts",
        "content_type": "video/mp2t",
        "output_args": [],
        "supports_hevc": True,
    },
    # HEVC-in-AVI is non-standard and unplayable in most players.
    "avi": {
        "id": "avi",
        "label": "AVI",
        "muxer": "avi",
        "extension": "avi",
        "content_type": "video/x-msvideo",
        "output_args": [],
        "supports_hevc": False,
    },
    # Signed (and optionally locked) file for TNS Player: an MKV inside a .tnsv
    "tnsv": {
        "id": "tnsv",
        "label": "TNS",
        "muxer": "matroska",
        "extension": "tnsv",
        "content_type": "application/x-tns-video",
        "output_args": [],
        "supports_hevc": True,
        "wrapper": "tnsv",
        "inner": "mkv",
    },
}

TNS_VIDEO_CONTAINER = "tnsv"
# A wrapped file type is made by its own export route, not by the plain download
VALID_DOWNLOAD_CONTAINERS: tuple[str, ...] = tuple(
    name
    for name, preset in DOWNLOAD_CONTAINER_PRESETS.items()
    if not preset.get("wrapper")
)

_MANAGED_FORMAT_CODECS = frozenset(
    {"copy", "libx264", "h264", "libx265", "hevc", "h265"}
)
_MANAGED_FORMAT_ARG_PAIRS: frozenset[tuple[str, str]] = frozenset(
    (args[idx], args[idx + 1])
    for preset in RECORDING_FORMAT_PRESETS.values()
    for args in (preset["output_args"],)
    for idx in range(0, len(args) - 1, 2)
)

RECORDING_MODES: tuple[dict[str, Any], ...] = (
    {
        "id": "off",
        "label": "Off (Live View Only)",
        "description": (
            "Live view only; continuous and event-triggered recording are disabled."
        ),
        "continuous_recording": False,
        "motion_trigger": False,
        "yolo_enabled": False,
    },
    {
        "id": "motion_only",
        "label": "Motion Only",
        "description": (
            "Record motion event MP4s under event_clips/ when pixel motion is detected."
        ),
        "continuous_recording": False,
        "motion_trigger": True,
        "yolo_enabled": False,
    },
    {
        "id": "continuous_only",
        "label": "24/7 Continuous Only",
        "description": (
            "Record 24/7 continuous footage without motion or AI event triggers."
        ),
        "continuous_recording": True,
        "motion_trigger": False,
        "yolo_enabled": False,
    },
    {
        "id": "continuous_motion",
        "label": "24/7 Continuous + Motion Events",
        "description": (
            "Record 24/7 footage in segments/ and write motion event MP4s under "
            "event_clips/ (stream-copy from the main camera stream)."
        ),
        "continuous_recording": True,
        "motion_trigger": True,
        "yolo_enabled": False,
    },
    {
        "id": "ai_yolo",
        "label": "AI Object Detection",
        "description": (
            "Record events only when tracked AI objects (e.g. person) are detected."
        ),
        "continuous_recording": False,
        "motion_trigger": False,
        "yolo_enabled": True,
    },
    {
        "id": "continuous_ai",
        "label": "24/7 Continuous + AI",
        "description": "Record 24/7 footage and tag AI object events.",
        "continuous_recording": True,
        "motion_trigger": False,
        "yolo_enabled": True,
    },
    {
        "id": "motion_ai_hybrid",
        "label": "Motion + AI Hybrid",
        "description": (
            "Trigger recording on either pixel motion or AI object detection."
        ),
        "continuous_recording": False,
        "motion_trigger": True,
        "yolo_enabled": True,
    },
)

RECORDING_MODES_BY_ID: dict[str, dict[str, Any]] = {
    mode["id"]: mode for mode in RECORDING_MODES
}

MODE_LABELS: dict[str, str] = {
    **{mode["id"]: mode["label"] for mode in RECORDING_MODES},
    "custom": "Custom",
}

DEFAULT_MAX_ANALYTICS_SNAPSHOTS = 500

DEFAULT_PLAYBACK_SETTINGS: dict[str, Any] = {
    "default_tab": "events",
    "default_playback_speed": 1,
    "lookback_adjust": True,
    "group_cameras": False,
    "show_mode_banner": True,
    "max_analytics_snapshots": DEFAULT_MAX_ANALYTICS_SNAPSHOTS,
}

DEFAULT_YOLO_LABELS: list[dict[str, Any]] = [
    {
        "label": "person",
        "confidence": DEFAULT_YOLO_LABEL_CONFIDENCE,
        "trigger_event_recording": True,
        "require_motion": False,
        "store": True,
    }
]


def _default_global_profile() -> dict[str, Any]:
    """Return baseline defaults for recording, motion, YOLO, and schedule."""
    return {
        "mode": "off",
        "recording_format": DEFAULT_RECORDING_FORMAT,
        "continuous_recording": False,
        "lookback": DEFAULT_LOOKBACK,
        "idle_timeout": DEFAULT_IDLE_TIMEOUT,
        "max_recording_time": DEFAULT_MAX_RECORDING_TIME,
        "create_event_clip": False,
        "save_thumbnail": DEFAULT_SAVE_TO_DISK,
        "motion_detector": {
            "engine": "none",
            "fps": float(DEFAULT_MOTION_FPS),
            "area": float(DEFAULT_MOTION_AREA),
            "trigger_event_recording": False,
            "recorder_keepalive": DEFAULT_RECORDER_KEEPALIVE,
            "max_recorder_keepalive": DEFAULT_MAX_RECORDER_KEEPALIVE,
            "fallback_to_mog2": DEFAULT_FALLBACK_TO_MOG2,
        },
        "yolo": {
            "enabled": False,
            "model_path": DEFAULT_YOLO_MODEL_PATH,
            "min_confidence": DEFAULT_MIN_CONFIDENCE,
            "iou": DEFAULT_IOU,
            "device": None,
            "inference_concurrency": DEFAULT_INFERENCE_CONCURRENCY,
            "cpu_threads": DEFAULT_CPU_THREADS,
            "fps": 1.0,
            "stream": DEFAULT_ANALYSIS_STREAM,
            # Motion-gated by default (production VMS do not run the detector on
            # every frame of every channel). Safe as a default: when no motion
            # detector is configured the object_detector self-heals this back to
            # False, and existing saved configs are never rewritten.
            "scan_on_motion_only": True,
            "labels": copy.deepcopy(DEFAULT_YOLO_LABELS),
        },
        "analytics": {
            "trespass": {
                "enabled": False,
                "line": [],
                "label": "person",
                "direction": "both",
                "trigger_event_recording": True,
                "line_mode": DEFAULT_TRIPWIRE_LINE_MODE,
                "jitter_sensitivity": DEFAULT_TRIPWIRE_JITTER_SENSITIVITY,
            },
            "people_counter": {
                "enabled": False,
                "trigger_event_recording": True,
            },
            "lpr": {
                "enabled": False,
                "trigger_event_recording": True,
            },
        },
        "schedule": {
            "enabled": False,
            "timezone": None,
            "events": [],
            "continuous": [],
        },
    }


def _default_analytics() -> dict[str, Any]:
    """Return default analytics block (all features off)."""
    return {
        "trespass": {
            "enabled": False,
            "line": [],
            "label": "person",
            "direction": "both",
            "trigger_event_recording": True,
            "line_mode": DEFAULT_TRIPWIRE_LINE_MODE,
            "jitter_sensitivity": DEFAULT_TRIPWIRE_JITTER_SENSITIVITY,
        },
        "people_counter": {
            "enabled": False,
            "trigger_event_recording": True,
        },
        "lpr": {
            "enabled": False,
            "trigger_event_recording": True,
        },
    }


def detect_recording_format(recorder_cfg: dict[str, Any] | None) -> str:
    """Detect the active recording_format preset from camera recorder config."""
    rec = _as_dict(recorder_cfg)
    raw_codec = rec.get("codec")
    codec = str(raw_codec).strip().lower() if isinstance(raw_codec, str) else ""
    raw_args = rec.get("output_args")
    args_list = (
        [str(item).strip() for item in raw_args] if isinstance(raw_args, list) else []
    )

    if not codec or codec == "copy":
        return "copy"
    if codec in ("libx265", "hevc", "h265"):
        args_joined = " ".join(args_list).lower()
        if "-x265-params" in args_list or "keyint=150" in args_joined:
            return "h265_plus"
        return "h265"
    if codec in ("libx264", "h264"):
        return "mp4"
    return "copy"


def _normalize_recording_format_value(raw_value: Any) -> str:
    """Validate and normalize a recording_format value."""
    if not isinstance(raw_value, str):
        raise TypeError(
            f"recording_format must be one of {VALID_RECORDING_FORMATS}"
        )
    fmt = raw_value.strip().lower()
    if fmt not in VALID_RECORDING_FORMATS:
        raise ValueError(
            f"recording_format must be one of {VALID_RECORDING_FORMATS}, got '{fmt}'"
        )
    return fmt


def _strip_managed_format_output_args(raw_args: Any) -> list[str]:
    """Remove preset-managed FFmpeg output_args pairs while preserving user args."""
    if not isinstance(raw_args, list):
        return []
    args = [str(item) for item in raw_args]
    preserved: list[str] = []
    idx = 0
    while idx < len(args):
        if (
            idx + 1 < len(args)
            and (args[idx], args[idx + 1]) in _MANAGED_FORMAT_ARG_PAIRS
        ):
            idx += 2
            continue
        preserved.append(args[idx])
        idx += 1
    return preserved


def _apply_recording_format_to_recorder_map(
    rec_map: CommentedMap,
    recording_format: str,
    *,
    explicit: bool = False,
) -> None:
    """Apply codec and output_args for recording_format without clobbering user args."""
    fmt = _normalize_recording_format_value(recording_format)
    user_args = _strip_managed_format_output_args(rec_map.get("output_args"))

    if fmt == "copy":
        raw_codec = rec_map.get("codec")
        existing_codec = (
            str(raw_codec).strip().lower() if isinstance(raw_codec, str) else ""
        )
        if explicit or existing_codec in _MANAGED_FORMAT_CODECS:
            rec_map.pop("codec", None)
        if user_args:
            rec_map["output_args"] = CommentedSeq(user_args)
        elif explicit or (
            "output_args" in rec_map and existing_codec in _MANAGED_FORMAT_CODECS
        ):
            rec_map.pop("output_args", None)
        return

    preset = RECORDING_FORMAT_PRESETS[fmt]
    rec_map["codec"] = preset["codec"]
    rec_map["output_args"] = CommentedSeq([*user_args, *preset["output_args"]])


def _as_dict(value: Any) -> dict[str, Any]:
    """Return value if it is a dict, otherwise an empty dict."""
    return value if isinstance(value, dict) else {}


def _ensure_map(parent: CommentedMap, key: str) -> CommentedMap:
    """Ensure parent[key] is a CommentedMap and return it."""
    existing = parent.get(key)
    if not isinstance(existing, dict):
        new_map = CommentedMap()
        parent[key] = new_map
        return new_map
    return existing


def _is_number(value: Any) -> bool:
    """Return True if value is int/float and not a bool."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _to_int(value: Any, default: int = 0) -> int:
    """Convert non-bool numeric value to int cleanly."""
    if value is None or isinstance(value, bool):
        return default
    return int(value)


def _to_float(value: Any, default: float = 0.0) -> float:
    """Convert non-bool numeric value to float cleanly."""
    if value is None or isinstance(value, bool):
        return default
    return float(value)


def _load_yaml_rt(config_path: str) -> tuple[YAML, CommentedMap, bool]:
    """Load config.yaml in round-trip mode, returning (yaml, data, is_default)."""
    yaml_rt = YAML(typ="rt")
    yaml_rt.preserve_quotes = True
    if not os.path.isfile(config_path):
        return yaml_rt, CommentedMap(), False

    with open(config_path, encoding="utf-8") as cfg_file:
        raw_text = cfg_file.read()

    if raw_text in DEFAULT_CONFIG_TEMPLATES:
        return yaml_rt, CommentedMap(), True

    loaded = yaml_rt.load(raw_text)
    data = loaded if isinstance(loaded, CommentedMap) else CommentedMap(loaded or {})
    return yaml_rt, data, False


def _atomic_dump_yaml(yaml_rt: YAML, data: CommentedMap, config_path: str) -> None:
    """Atomically write config.yaml using a temporary file and os.replace."""
    parent_dir = os.path.dirname(os.path.abspath(config_path))
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    temp_path = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=parent_dir or None,
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            yaml_rt.dump(data, tmp_file)
            temp_path = tmp_file.name
        os.replace(temp_path, config_path)
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


def _load_secrets_for_config(config_path: str) -> dict[str, Any] | None:
    """Load secrets.yaml from config directory sibling or configured SECRETS_PATH."""
    sibling = os.path.join(
        os.path.dirname(os.path.abspath(config_path)), "secrets.yaml"
    )
    if os.path.isfile(sibling):
        yaml_safe = YAML(typ="safe", pure=True)
        with open(sibling, encoding="utf-8") as secrets_file:
            loaded = yaml_safe.load(secrets_file)
            return loaded if isinstance(loaded, dict) else {}
    return load_secrets()


def _resolve_secrets_for_validation(node: Any, secrets: dict[str, Any] | None) -> Any:
    """Convert ruamel.yaml trees into plain dicts/lists and resolve !secret tags."""
    if isinstance(node, TaggedScalar):
        tag_val = getattr(node.tag, "value", None)
        if tag_val == "!secret":
            if secrets is None:
                raise ValueError(
                    "!secret tag found in config.yaml, but secrets.yaml does not exist"
                )
            key = str(node.value)
            if key not in secrets:
                raise ValueError(f"Secret '{key}' does not exist in secrets.yaml")
            return secrets[key]
        return node.value
    if isinstance(node, dict):
        return {
            str(k): _resolve_secrets_for_validation(v, secrets) for k, v in node.items()
        }
    if isinstance(node, (list, CommentedSeq)):
        return [_resolve_secrets_for_validation(item, secrets) for item in node]
    return node


def _infer_mode(
    *,
    continuous_recording: bool,
    motion_engine: str,
    motion_trigger: bool,
    yolo_enabled: bool,
    yolo_has_trigger_label: bool = True,
) -> str:
    """Infer one of the 7 recording mode IDs or 'custom'."""
    eff_motion = (motion_engine in VALID_MOTION_ENGINES) and bool(motion_trigger)
    if yolo_enabled and not yolo_has_trigger_label:
        return "custom"
    eff_yolo = bool(yolo_enabled) and bool(yolo_has_trigger_label)
    for preset in RECORDING_MODES:
        if (
            preset["continuous_recording"] == bool(continuous_recording)
            and preset["motion_trigger"] == eff_motion
            and preset["yolo_enabled"] == eff_yolo
        ):
            return str(preset["id"])
    return "custom"


def _load_recording_store(vis: TNS | None) -> dict[str, Any]:
    """Load the .tns/recording_settings store safely."""
    store = Storage(vis, RECORDING_SETTINGS_STORAGE_KEY)  # type: ignore[arg-type]
    raw = store.load()
    return raw if isinstance(raw, dict) else {}


def _save_recording_store(vis: TNS | None, data: dict[str, Any]) -> None:
    """Persist the .tns/recording_settings store safely."""
    store = Storage(vis, RECORDING_SETTINGS_STORAGE_KEY)  # type: ignore[arg-type]
    store.save(data)


DISK_ACTIONS: tuple[str, ...] = ("warn", "delete_oldest")
DEFAULT_DISK_ACTION = "warn"
MAX_DISK_RESERVE_GB = 100_000
# 0 is as soon as TNS notices it
OFFLINE_SECONDS = (0, 3600)
DEFAULT_OFFLINE_SECONDS = 60


def get_slow_network_settings(vis: TNS | None) -> dict[str, Any]:
    """Return what to do when the network is too slow for the main streams.

    ``full_quality`` lists the cameras that always record their main stream.
    """
    stored = _as_dict(_load_recording_store(vis).get("slow_network"))
    action = stored.get("action")
    full_quality = stored.get("full_quality")
    return {
        "action": (
            action if action in SLOW_NETWORK_ACTIONS else DEFAULT_SLOW_NETWORK_ACTION
        ),
        "full_quality": (
            [str(identifier) for identifier in full_quality]
            if isinstance(full_quality, list)
            else []
        ),
    }


def save_slow_network_settings(
    vis: TNS | None, payload: dict[str, Any]
) -> dict[str, Any]:
    """Save what to do when the network is too slow for the main streams."""
    updated = {**get_slow_network_settings(vis), **payload}
    if updated["action"] not in SLOW_NETWORK_ACTIONS:
        raise ValueError(f"action must be one of {SLOW_NETWORK_ACTIONS}")
    updated["full_quality"] = sorted(set(updated["full_quality"]))
    _save_recording_store(vis, {**_load_recording_store(vis), "slow_network": updated})
    return updated


# 0 keeps the entries of the activity log forever
AUDIT_KEEP_DAYS: tuple[int, ...] = (90, 365, 0)
DEFAULT_AUDIT_KEEP_DAYS = 365


def get_audit_settings(vis: TNS | None) -> dict[str, int]:
    """Return how many days the activity log is kept."""
    days = _as_dict(_load_recording_store(vis).get("audit")).get("keep_days")
    return {"keep_days": days if days in AUDIT_KEEP_DAYS else DEFAULT_AUDIT_KEEP_DAYS}


def save_audit_settings(vis: TNS | None, payload: dict[str, Any]) -> dict[str, int]:
    """Save how many days the activity log is kept."""
    updated = {**get_audit_settings(vis), **payload}
    _save_recording_store(vis, {**_load_recording_store(vis), "audit": updated})
    return get_audit_settings(vis)


def get_alert_settings(vis: TNS | None) -> dict[str, Any]:
    """Return when and where alerts are sent, and what happens on a full drive.

    ``disk_reserve_gb`` is None when TNS chooses how much space should stay free.
    """
    stored = _as_dict(_load_recording_store(vis).get("alerts"))
    offline = stored.get("offline_after_seconds")
    channels = stored.get("channels")
    action = stored.get("disk_action")
    reserve = stored.get("disk_reserve_gb")
    return {
        "offline_after_seconds": (
            min(max(int(offline), OFFLINE_SECONDS[0]), OFFLINE_SECONDS[1])
            if _is_number(offline)
            else DEFAULT_OFFLINE_SECONDS
        ),
        "channels": (
            sorted({str(channel) for channel in channels})
            if isinstance(channels, list)
            else []
        ),
        "disk_action": action if action in DISK_ACTIONS else DEFAULT_DISK_ACTION,
        "disk_reserve_gb": (
            min(max(reserve, 1), MAX_DISK_RESERVE_GB) if _is_number(reserve) else None
        ),
    }


def save_alert_settings(vis: TNS | None, payload: dict[str, Any]) -> dict[str, Any]:
    """Save when and where alerts are sent."""
    updated = {**get_alert_settings(vis), **payload}
    _save_recording_store(vis, {**_load_recording_store(vis), "alerts": updated})
    return get_alert_settings(vis)


def _normalize_playback_payload(
    payload: dict[str, Any],
    base: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate and normalize playback window preferences."""
    merged = {
        **DEFAULT_PLAYBACK_SETTINGS,
        **(_as_dict(base)),
    }
    if "default_tab" in payload:
        tab = str(payload["default_tab"]).strip().lower()
        if tab not in ALLOWED_PLAYBACK_TABS:
            raise ValueError(
                f"default_tab must be one of {ALLOWED_PLAYBACK_TABS}, got '{tab}'"
            )
        merged["default_tab"] = tab

    if "default_playback_speed" in payload:
        raw_speed = payload["default_playback_speed"]
        if isinstance(raw_speed, bool) or not _is_number(raw_speed):
            raise ValueError(
                f"default_playback_speed must be one of {ALLOWED_PLAYBACK_SPEEDS}"
            )
        speed_float = float(raw_speed)
        matched_speed: int | float | None = None
        for allowed in ALLOWED_PLAYBACK_SPEEDS:
            if speed_float == float(allowed):
                matched_speed = allowed
                break
        if matched_speed is None:
            raise ValueError(
                f"default_playback_speed must be one of {ALLOWED_PLAYBACK_SPEEDS}"
            )
        merged["default_playback_speed"] = matched_speed

    for bool_key in ("lookback_adjust", "group_cameras", "show_mode_banner"):
        if bool_key in payload:
            val = payload[bool_key]
            if not isinstance(val, bool):
                raise ValueError(f"{bool_key} must be a boolean")
            merged[bool_key] = val

    if "max_analytics_snapshots" in payload:
        raw_limit = payload["max_analytics_snapshots"]
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int):
            raise ValueError("max_analytics_snapshots must be a positive integer")
        if raw_limit < 1:
            raise ValueError("max_analytics_snapshots must be at least 1")
        merged["max_analytics_snapshots"] = raw_limit

    return merged


def get_max_analytics_snapshots(vis: TNS | None) -> int:
    """Return user-configured max analytics snapshots limit (no hardcoded cap)."""
    playback = get_playback_settings(vis)
    raw = playback.get("max_analytics_snapshots")
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 1:
        return raw
    return DEFAULT_MAX_ANALYTICS_SNAPSHOTS


def get_playback_settings(vis: TNS | None) -> dict[str, Any]:
    """Return persisted playback window preferences merged with defaults."""
    stored = _load_recording_store(vis)
    raw_playback = _as_dict(stored.get("playback"))
    try:
        return _normalize_playback_payload(raw_playback)
    except ValueError:
        return dict(DEFAULT_PLAYBACK_SETTINGS)


def save_playback_settings(vis: TNS | None, payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and save playback window preferences in .tns/recording_settings."""
    if not isinstance(payload, dict):
        raise TypeError("Playback settings payload must be an object")
    stored = _load_recording_store(vis)
    current = _normalize_playback_payload(_as_dict(stored.get("playback")))
    updated = _normalize_playback_payload(payload, base=current)
    new_store = dict(stored)
    new_store["playback"] = updated
    _save_recording_store(vis, new_store)
    return updated


def _read_retention_rule(raw_rule: Any) -> dict[str, Any]:
    """Extract normalized days/hours/gb from a storage retention dict."""
    rule = _as_dict(raw_rule)
    max_age = _as_dict(rule.get("max_age"))
    max_size = _as_dict(rule.get("max_size"))
    days = _to_int(max_age.get("days"), 0)
    hours = _to_int(max_age.get("hours"), 0)
    minutes = _to_int(max_age.get("minutes"), 0)
    gb = _to_float(max_size.get("gb"), 0.0)
    mb = _to_float(max_size.get("mb"), 0.0)
    combined_gb = round(gb + (mb / 1024.0), 2) if mb else round(gb, 2)
    enabled = bool(
        days > 0
        or hours > 0
        or minutes > 0
        or combined_gb > 0
        or _as_dict(rule.get("min_age"))
        or _as_dict(rule.get("min_size"))
    )
    return {
        "enabled": enabled,
        "max_age_days": days,
        "max_age_hours": hours,
        "max_size_gb": combined_gb,
    }


def _extract_storage_state(data: CommentedMap) -> dict[str, Any]:
    """Read current storage tier configuration and disk status from config.yaml."""
    storage_cfg = _as_dict(data.get("storage"))
    recorder_cfg = _as_dict(storage_cfg.get("recorder"))
    recorder_tiers = recorder_cfg.get("tiers")
    if isinstance(recorder_tiers, list) and recorder_tiers:
        rec_tier0 = _as_dict(recorder_tiers[0])
        raw_rec_path = str(rec_tier0.get("path") or DEFAULT_TIER_PATH)
        recorder_path = normalize_tier_path(raw_rec_path)
        cont_info = _read_retention_rule(rec_tier0.get("continuous"))
        events_raw = rec_tier0.get("events")
        events_info = (
            _read_retention_rule(events_raw)
            if isinstance(events_raw, dict)
            else {
                "enabled": True,
                "max_age_days": DEFAULT_RETENTION_DAYS,
                "max_age_hours": 0,
                "max_size_gb": 0.0,
            }
        )
        tier_count = len(recorder_tiers)
    else:
        recorder_path = normalize_tier_path(DEFAULT_TIER_PATH)
        cont_info = {
            "enabled": False,
            "max_age_days": 0,
            "max_age_hours": 0,
            "max_size_gb": 0.0,
        }
        events_info = {
            "enabled": True,
            "max_age_days": DEFAULT_RETENTION_DAYS,
            "max_age_hours": 0,
            "max_size_gb": 0.0,
        }
        tier_count = 1

    snapshots_cfg = _as_dict(storage_cfg.get("snapshots"))
    snapshots_tiers = snapshots_cfg.get("tiers")
    if isinstance(snapshots_tiers, list) and snapshots_tiers:
        snap_tier0 = _as_dict(snapshots_tiers[0])
        snapshots_path = normalize_tier_path(
            str(snap_tier0.get("path") or recorder_path)
        )
        snap_info = _read_retention_rule(snap_tier0)
    else:
        snapshots_path = recorder_path
        snap_info = {
            "enabled": True,
            "max_age_days": DEFAULT_RETENTION_DAYS,
            "max_age_hours": 0,
            "max_size_gb": 0.0,
        }

    sync_snapshots_path = os.path.normcase(
        os.path.normpath(snapshots_path)
    ) == os.path.normcase(os.path.normpath(recorder_path))

    exists = os.path.isdir(recorder_path)
    writable = is_directory_writable(recorder_path) if exists else False
    disk_target = (
        recorder_path
        if exists
        else (_find_existing_ancestor(recorder_path) or recorder_path)
    )
    disk = get_disk_metrics(disk_target)

    return {
        "recorder_path": recorder_path,
        "snapshots_path": snapshots_path,
        "sync_snapshots_path": sync_snapshots_path,
        "snapshots_same_as_recorder": sync_snapshots_path,
        "continuous": {
            "enabled": bool(cont_info["enabled"]),
            "max_age_days": cont_info["max_age_days"],
            "max_age_hours": cont_info["max_age_hours"],
            "max_size_gb": cont_info["max_size_gb"],
        },
        "events": {
            "max_age_days": events_info["max_age_days"],
            "max_age_hours": events_info["max_age_hours"],
            "max_size_gb": events_info["max_size_gb"],
        },
        "snapshots": {
            "max_age_days": snap_info["max_age_days"],
            "max_size_gb": snap_info["max_size_gb"],
        },
        "tier_count": tier_count,
        "exists": exists,
        "writable": writable,
        "disk": disk,
    }


def _storage_comparison_key(storage_state: dict[str, Any]) -> dict[str, Any]:
    """Return canonical subset of storage fields used to detect config changes."""
    return {
        "recorder_path": os.path.normcase(
            os.path.normpath(storage_state["recorder_path"])
        ),
        "snapshots_path": os.path.normcase(
            os.path.normpath(storage_state["snapshots_path"])
        ),
        "continuous": {
            "enabled": bool(storage_state["continuous"]["enabled"]),
            "max_age_days": int(storage_state["continuous"]["max_age_days"]),
            "max_age_hours": int(storage_state["continuous"]["max_age_hours"]),
            "max_size_gb": float(storage_state["continuous"]["max_size_gb"]),
        },
        "events": {
            "max_age_days": int(storage_state["events"]["max_age_days"]),
            "max_age_hours": int(storage_state["events"]["max_age_hours"]),
            "max_size_gb": float(storage_state["events"]["max_size_gb"]),
        },
        "snapshots": {
            "max_age_days": int(storage_state["snapshots"]["max_age_days"]),
            "max_size_gb": float(storage_state["snapshots"]["max_size_gb"]),
        },
    }


def _read_schedule(raw_schedule: Any) -> dict[str, Any]:
    """Extract normalized schedule object from camera recorder config."""
    sched = _as_dict(raw_schedule)
    events = [
        {"start": str(entry.get("start", "")), "end": str(entry.get("end", ""))}
        for entry in (sched.get("events") or [])
        if isinstance(entry, dict) and entry.get("start") and entry.get("end")
    ]
    continuous = [
        {"start": str(entry.get("start", "")), "end": str(entry.get("end", ""))}
        for entry in (sched.get("continuous") or [])
        if isinstance(entry, dict) and entry.get("start") and entry.get("end")
    ]
    tz = sched.get("timezone")
    tz_str = str(tz).strip() if isinstance(tz, str) and tz.strip() else None
    return {
        "enabled": bool(events or continuous),
        "timezone": tz_str,
        "events": events,
        "continuous": continuous,
    }


def _read_camera_recording(
    data: CommentedMap,
    camera_id: str,
    cam_cfg: dict[str, Any],
    *,
    storage_continuous_enabled: bool,
) -> dict[str, Any]:
    """Extract recording, motion, YOLO, and schedule state for a single camera."""
    rec_cfg = _as_dict(cam_cfg.get("recorder"))
    thumb_cfg = _as_dict(rec_cfg.get("thumbnail"))
    if "continuous_recording" in rec_cfg and isinstance(
        rec_cfg["continuous_recording"], bool
    ):
        continuous_recording = rec_cfg["continuous_recording"]
    else:
        continuous_recording = storage_continuous_enabled

    lookback = _to_int(rec_cfg.get("lookback"), DEFAULT_LOOKBACK)
    idle_timeout = _to_int(rec_cfg.get("idle_timeout"), DEFAULT_IDLE_TIMEOUT)
    max_recording_time = _to_int(
        rec_cfg.get("max_recording_time"), DEFAULT_MAX_RECORDING_TIME
    )
    create_event_clip = bool(
        rec_cfg.get("create_event_clip", DEFAULT_CREATE_EVENT_CLIP)
    )
    save_thumbnail = bool(thumb_cfg.get("save_to_disk", DEFAULT_SAVE_TO_DISK))
    recording_format = detect_recording_format(rec_cfg)
    schedule = _read_schedule(rec_cfg.get("schedule"))

    motion_engine = "none"
    motion_cam_cfg: dict[str, Any] = {}
    for engine in VALID_MOTION_ENGINES:
        md_domain = _as_dict(_as_dict(data.get(engine)).get("motion_detector"))
        cams = _as_dict(md_domain.get("cameras"))
        if camera_id in cams:
            motion_engine = engine
            motion_cam_cfg = _as_dict(cams[camera_id])
            break

    motion_trigger = False
    if motion_engine != "none":
        if "trigger_event_recording" in motion_cam_cfg:
            motion_trigger = bool(motion_cam_cfg["trigger_event_recording"])
        elif "trigger_recorder" in motion_cam_cfg:
            motion_trigger = bool(motion_cam_cfg["trigger_recorder"])

    motion_info = {
        "engine": motion_engine,
        "fps": _to_float(motion_cam_cfg.get("fps"), float(DEFAULT_MOTION_FPS)),
        "area": _to_float(motion_cam_cfg.get("area"), float(DEFAULT_MOTION_AREA)),
        "trigger_event_recording": motion_trigger,
        "recorder_keepalive": bool(
            motion_cam_cfg.get("recorder_keepalive", DEFAULT_RECORDER_KEEPALIVE)
        ),
        "max_recorder_keepalive": _to_int(
            motion_cam_cfg.get("max_recorder_keepalive"),
            DEFAULT_MAX_RECORDER_KEEPALIVE,
        ),
        "fallback_to_mog2": bool(
            motion_cam_cfg.get("fallback_to_mog2", DEFAULT_FALLBACK_TO_MOG2)
        ),
    }

    yolo_domain = _ai_domain(data)
    yolo_cams = _as_dict(yolo_domain.get("cameras"))
    yolo_enabled = camera_id in yolo_cams
    yolo_cam_cfg = _as_dict(yolo_cams.get(camera_id))
    raw_labels = yolo_cam_cfg.get("labels")
    labels: list[dict[str, Any]] = []
    if isinstance(raw_labels, list):
        for item in raw_labels:
            if not isinstance(item, dict) or not item.get("label"):
                continue
            trig = item.get(
                "trigger_event_recording",
                item.get("trigger_recorder", True),
            )
            labels.append(
                {
                    "label": str(item["label"]),
                    "confidence": _to_float(item.get("confidence"), 0.8),
                    "trigger_event_recording": bool(trig),
                    "require_motion": bool(item.get("require_motion", False)),
                    "store": bool(item.get("store", True)),
                }
            )
    if not labels:
        labels = copy.deepcopy(DEFAULT_YOLO_LABELS)

    yolo_has_trigger = any(lbl["trigger_event_recording"] for lbl in labels)
    yolo_info = {
        "enabled": yolo_enabled,
        "model_path": str(yolo_domain.get("model_path") or DEFAULT_YOLO_MODEL_PATH),
        "min_confidence": _to_float(yolo_domain.get("min_confidence"), 0.25),
        "iou": _to_float(yolo_domain.get("iou"), 0.7),
        "device": (
            str(yolo_domain["device"])
            if isinstance(yolo_domain.get("device"), str)
            and yolo_domain["device"].strip()
            else None
        ),
        "inference_concurrency": max(
            1,
            _to_int(
                yolo_domain.get("inference_concurrency"),
                DEFAULT_INFERENCE_CONCURRENCY,
            ),
        ),
        "cpu_threads": (
            yolo_domain["cpu_threads"]
            if isinstance(yolo_domain.get("cpu_threads"), int)
            and not isinstance(yolo_domain.get("cpu_threads"), bool)
            and yolo_domain["cpu_threads"] >= 1
            else DEFAULT_CPU_THREADS
        ),
        "fps": _to_float(yolo_cam_cfg.get("fps"), 1.0),
        "stream": (
            cam_cfg.get(CONFIG_ANALYSIS_STREAM)
            if cam_cfg.get(CONFIG_ANALYSIS_STREAM) in ANALYSIS_STREAMS
            else DEFAULT_ANALYSIS_STREAM
        ),
        "scan_on_motion_only": bool(yolo_cam_cfg.get("scan_on_motion_only", True)),
        "labels": labels,
    }

    analytics = _default_analytics()
    trip = _as_dict(yolo_cam_cfg.get("tripwire"))
    trespass_cfg = _as_dict(trip.get("trespass"))
    people_cfg = _as_dict(trip.get("people_counter"))
    raw_line = trip.get("line")
    line_pts: list[dict[str, float]] = []
    if isinstance(raw_line, list):
        for pt in raw_line[:2]:
            if isinstance(pt, dict) and "x" in pt and "y" in pt:
                try:
                    line_pts.append({"x": float(pt["x"]), "y": float(pt["y"])})
                except (TypeError, ValueError):
                    continue
    # Always capture both directions; per-crossing direction is tagged on events/clips.
    analytics["trespass"] = {
        "enabled": bool(trespass_cfg.get("enabled", False)),
        "line": line_pts,
        "label": str(trip.get("label") or "person"),
        "direction": "both",
        "trigger_event_recording": bool(
            trespass_cfg.get("trigger_event_recording", True)
        ),
        "line_mode": normalize_line_mode(trip.get("line_mode")),
        "jitter_sensitivity": normalize_jitter_sensitivity(
            trip.get("jitter_sensitivity", DEFAULT_TRIPWIRE_JITTER_SENSITIVITY)
        ),
    }
    analytics["people_counter"] = {
        "enabled": bool(people_cfg.get("enabled", False)),
        "trigger_event_recording": bool(
            people_cfg.get("trigger_event_recording", True)
        ),
    }
    falpr_cams = _as_dict(
        _as_dict(_as_dict(data.get("fastalpr")).get("license_plate_recognition")).get(
            "cameras"
        )
    )
    falpr_cam = _as_dict(falpr_cams.get(camera_id))
    analytics["lpr"] = {
        "enabled": camera_id in falpr_cams,
        "trigger_event_recording": bool(
            falpr_cam.get("trigger_event_recording", True)
        ),
    }

    mode = _infer_mode(
        continuous_recording=continuous_recording,
        motion_engine=motion_engine,
        motion_trigger=motion_trigger,
        yolo_enabled=yolo_enabled,
        yolo_has_trigger_label=yolo_has_trigger,
    )
    nvr_cfg = _as_dict(data.get("nvr"))
    edge_available = _camera_has_edge_events(data, camera_id)
    detection_source = derive_detection_source(motion_info)
    return {
        "identifier": camera_id,
        "name": str(cam_cfg.get("name") or camera_id),
        "mode": mode,
        "mode_label": MODE_LABELS.get(mode, "Custom"),
        "detection_source": detection_source,
        "detection_source_available": edge_available,
        "effective_detection_source": effective_detection_source(
            detection_source, edge_available=edge_available
        ),
        "continuous_recording": continuous_recording,
        "effective_continuous_recording": bool(
            continuous_recording and storage_continuous_enabled
        ),
        "lookback": lookback,
        "idle_timeout": idle_timeout,
        "max_recording_time": max_recording_time,
        "create_event_clip": create_event_clip,
        "save_thumbnail": save_thumbnail,
        "recording_format": recording_format,
        "nvr_enabled": camera_id in nvr_cfg,
        "motion_detector": motion_info,
        "yolo": yolo_info,
        "analytics": analytics,
        "schedule": schedule,
    }


def _apply_mode_preset_to_profile(profile: dict[str, Any], mode_arg: Any) -> None:
    """Apply preset defaults for one of the 7 named recording modes."""
    if not isinstance(mode_arg, str) or not mode_arg.strip():
        return
    mode_id = mode_arg.strip()
    if mode_id == "custom":
        return
    if mode_id not in RECORDING_MODES_BY_ID:
        raise ValueError(f"Unknown recording mode '{mode_id}'")
    preset = RECORDING_MODES_BY_ID[mode_id]
    profile["continuous_recording"] = preset["continuous_recording"]
    profile["motion_detector"]["trigger_event_recording"] = preset["motion_trigger"]
    if preset["motion_trigger"]:
        if profile["motion_detector"]["engine"] not in VALID_MOTION_ENGINES:
            profile["motion_detector"]["engine"] = "onvif"
            profile["motion_detector"].setdefault(
                "fallback_to_mog2", DEFAULT_FALLBACK_TO_MOG2
            )
    else:
        profile["motion_detector"]["engine"] = "none"
        profile["yolo"]["scan_on_motion_only"] = False
    profile["yolo"]["enabled"] = preset["yolo_enabled"]
    if mode_id == "motion_ai_hybrid":
        profile["yolo"]["scan_on_motion_only"] = True
    if preset["yolo_enabled"] and not profile["yolo"].get("labels"):
        profile["yolo"]["labels"] = copy.deepcopy(DEFAULT_YOLO_LABELS)
    if not preset["motion_trigger"] and not preset["yolo_enabled"]:
        profile["create_event_clip"] = False
    else:
        # Event-trigger modes write concatenated MP4s under event_clips/.
        profile["create_event_clip"] = True


def _normalize_recorder_fields(
    payload: dict[str, Any], profile: dict[str, Any]
) -> None:
    """Validate and apply top-level or nested recorder settings onto profile."""
    rec_in = _as_dict(payload.get("recorder"))
    storage_in = _as_dict(payload.get("storage"))

    for src in (storage_in, rec_in, payload):
        if "recording_format" in src and src["recording_format"] is not None:
            profile["recording_format"] = _normalize_recording_format_value(
                src["recording_format"]
            )

    for src in (rec_in, payload):
        if "continuous_recording" in src and src["continuous_recording"] is not None:
            if not isinstance(src["continuous_recording"], bool):
                raise TypeError("continuous_recording must be a boolean")
            profile["continuous_recording"] = src["continuous_recording"]

        for int_key, min_val in (
            ("lookback", 0),
            ("idle_timeout", 0),
            ("max_recording_time", 0),
        ):
            if int_key in src and src[int_key] is not None:
                val = src[int_key]
                if isinstance(val, bool) or not _is_number(val):
                    raise TypeError(f"{int_key} must be an integer")
                int_val = int(val)
                if int_val < min_val:
                    raise ValueError(f"{int_key} must be >= {min_val}")
                profile[int_key] = int_val

        for bool_key in ("create_event_clip", "save_thumbnail"):
            if bool_key in src and src[bool_key] is not None:
                if not isinstance(src[bool_key], bool):
                    raise TypeError(f"{bool_key} must be a boolean")
                profile[bool_key] = src[bool_key]


def _camera_has_edge_events(data: dict[str, Any], camera_id: str) -> bool:
    """Whether the camera has ONVIF configured, i.e. can supply edge motion."""
    return camera_id in _as_dict(_as_dict(data.get("onvif")).get("cameras"))


def derive_detection_source(motion: dict[str, Any]) -> str | None:
    """Return the detection source implied by a motion profile (None when off)."""
    engine = str(motion.get("engine") or "none")
    if engine == EDGE_MOTION_ENGINE:
        fallback = motion.get("fallback_to_mog2", DEFAULT_FALLBACK_TO_MOG2)
        return "camera_first" if fallback else "camera_only"
    if engine in TNS_MOTION_ENGINES:
        return "tns"
    return None


def apply_detection_source(motion: dict[str, Any], source: str) -> None:
    """Translate a detection source onto the stored engine/fallback keys."""
    if source not in DETECTION_SOURCES:
        raise ValueError(
            f"motion_detector.detection_source must be one of {DETECTION_SOURCES}"
        )
    if source == "tns":
        if motion.get("engine") not in TNS_MOTION_ENGINES:
            motion["engine"] = DEFAULT_TNS_MOTION_ENGINE
        return
    motion["engine"] = EDGE_MOTION_ENGINE
    motion["fallback_to_mog2"] = source == "camera_first"


def effective_detection_source(
    requested: str | None, *, edge_available: bool
) -> str | None:
    """Return what actually runs: camera sources degrade to TNS without edge events."""
    if requested in ("camera_first", "camera_only") and not edge_available:
        return "tns"
    return requested


def _apply_detection_source_field(
    md_in: dict[str, Any], md: dict[str, Any]
) -> None:
    source = md_in.get("detection_source")
    if source is None:
        return
    if md.get("engine") not in VALID_MOTION_ENGINES:
        raise ValueError(
            "motion_detector.detection_source needs motion detection enabled"
        )
    apply_detection_source(md, str(source))
    explicit_engine = md_in.get("engine")
    explicit_fallback = md_in.get("fallback_to_mog2")
    if (explicit_engine is not None and explicit_engine != md["engine"]) or (
        explicit_fallback is not None
        and md["engine"] == EDGE_MOTION_ENGINE
        and explicit_fallback != md["fallback_to_mog2"]
    ):
        raise ValueError(
            "motion_detector.detection_source conflicts with engine/fallback_to_mog2"
        )


def _normalize_motion_fields(payload: dict[str, Any], profile: dict[str, Any]) -> None:
    """Validate and apply motion_detector fields onto profile."""
    if "motion_detector" not in payload:
        return
    md_in = payload["motion_detector"]
    if not isinstance(md_in, dict):
        raise TypeError("motion_detector must be an object")
    md = profile["motion_detector"]
    _apply_motion_scalar_fields(md_in, md)
    _apply_detection_source_field(md_in, md)


def _apply_motion_scalar_fields(md_in: dict[str, Any], md: dict[str, Any]) -> None:
    if "engine" in md_in and md_in["engine"] is not None:
        engine = str(md_in["engine"]).strip()
        if engine not in ALL_MOTION_ENGINES:
            raise ValueError(
                f"motion_detector.engine must be one of {ALL_MOTION_ENGINES}"
            )
        md["engine"] = engine
    if "fps" in md_in and md_in["fps"] is not None:
        if isinstance(md_in["fps"], bool) or not _is_number(md_in["fps"]):
            raise TypeError("motion_detector.fps must be a positive number")
        fps_val = float(md_in["fps"])
        if fps_val <= 0:
            raise ValueError("motion_detector.fps must be > 0")
        md["fps"] = fps_val
    if "area" in md_in and md_in["area"] is not None:
        if isinstance(md_in["area"], bool) or not _is_number(md_in["area"]):
            raise TypeError("motion_detector.area must be a number")
        area_val = float(md_in["area"])
        if not (0.0 <= area_val <= 1.0):
            raise ValueError("motion_detector.area must be between 0 and 1")
        md["area"] = area_val
    for bool_key in (
        "trigger_event_recording",
        "recorder_keepalive",
        "fallback_to_mog2",
    ):
        if bool_key in md_in and md_in[bool_key] is not None:
            if not isinstance(md_in[bool_key], bool):
                raise TypeError(f"motion_detector.{bool_key} must be a boolean")
            md[bool_key] = md_in[bool_key]
    if (
        "max_recorder_keepalive" in md_in
        and md_in["max_recorder_keepalive"] is not None
    ):
        val = md_in["max_recorder_keepalive"]
        if isinstance(val, bool) or not _is_number(val):
            raise TypeError("motion_detector.max_recorder_keepalive must be an integer")
        if int(val) < 0:
            raise ValueError("motion_detector.max_recorder_keepalive must be >= 0")
        md["max_recorder_keepalive"] = int(val)


def _normalize_yolo_labels(raw_labels: Any) -> list[dict[str, Any]]:
    """Validate and normalize a YOLO tracked-labels list."""
    if not isinstance(raw_labels, list):
        raise TypeError("yolo.labels must be a list")
    cleaned_labels: list[dict[str, Any]] = []
    for item in raw_labels:
        if not isinstance(item, dict):
            raise TypeError("Each AI label entry must be an object")
        label_name = str(item.get("label") or "").strip()
        if not label_name:
            raise ValueError("AI label name cannot be empty")
        conf = item.get("confidence", DEFAULT_YOLO_LABEL_CONFIDENCE)
        if (
            isinstance(conf, bool)
            or not _is_number(conf)
            or not (0.0 <= float(conf) <= 1.0)
        ):
            raise ValueError("AI label confidence must be between 0 and 1")
        cleaned_labels.append(
            {
                "label": label_name,
                "confidence": float(conf),
                "trigger_event_recording": bool(
                    item.get("trigger_event_recording", True)
                ),
                "require_motion": bool(item.get("require_motion", False)),
                "store": bool(item.get("store", True)),
            }
        )
    return cleaned_labels


def _normalize_analytics_line(raw_line: Any) -> list[dict[str, float]]:
    """Validate a 2-point normalized tripwire line."""
    if raw_line is None:
        return []
    if not isinstance(raw_line, list):
        raise TypeError("analytics.trespass.line must be a list of points")
    points: list[dict[str, float]] = []
    for item in raw_line[:2]:
        if not isinstance(item, dict):
            raise TypeError("Each tripwire point must be an object with x and y")
        if "x" not in item or "y" not in item:
            raise ValueError("Tripwire points require x and y")
        x = float(item["x"])
        y = float(item["y"])
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise ValueError("Tripwire coordinates must be between 0 and 1")
        points.append({"x": x, "y": y})
    return points


def _apply_tripwire_tuning(tres_in: dict[str, Any], tres: dict[str, Any]) -> None:
    """Validate and apply tripwire line_mode / jitter_sensitivity."""
    if tres_in.get("line_mode") is not None:
        mode = str(tres_in["line_mode"]).strip().lower()
        if mode not in VALID_LINE_MODES:
            raise ValueError(
                "analytics.trespass.line_mode must be one of "
                f"{sorted(VALID_LINE_MODES)}"
            )
        tres["line_mode"] = mode
    raw_sens = tres_in.get("jitter_sensitivity")
    if raw_sens is None:
        return
    if (
        isinstance(raw_sens, bool)
        or not isinstance(raw_sens, (int, float))
        or int(raw_sens) != raw_sens
        or not MIN_JITTER_SENSITIVITY <= raw_sens <= MAX_JITTER_SENSITIVITY
    ):
        raise ValueError(
            "analytics.trespass.jitter_sensitivity must be an integer "
            f"from {MIN_JITTER_SENSITIVITY} to {MAX_JITTER_SENSITIVITY}"
        )
    tres["jitter_sensitivity"] = int(raw_sens)


def _apply_analytics_switches(
    analytics_in: dict[str, Any], analytics: dict[str, Any], key: str
) -> dict[str, Any] | None:
    """Apply the on/off settings of one kind of analytics and return its payload."""
    section = analytics_in.get(key)
    if section is None:
        return None
    if not isinstance(section, dict):
        raise TypeError(f"analytics.{key} must be an object")
    for switch in ("enabled", "trigger_event_recording"):
        value = section.get(switch)
        if value is None:
            continue
        if not isinstance(value, bool):
            raise TypeError(f"analytics.{key}.{switch} must be a boolean")
        analytics[key][switch] = value
    return section


def _normalize_analytics_fields(
    payload: dict[str, Any], profile: dict[str, Any]
) -> None:
    """Validate and apply analytics (trespass / people_counter / lpr) onto profile."""
    if "analytics" not in profile or not isinstance(profile.get("analytics"), dict):
        profile["analytics"] = _default_analytics()
    if "analytics" not in payload:
        return
    analytics_in = payload["analytics"]
    if not isinstance(analytics_in, dict):
        raise TypeError("analytics must be an object")
    analytics = profile["analytics"]

    tres_in = _apply_analytics_switches(analytics_in, analytics, "trespass")
    if tres_in is not None:
        tres = analytics["trespass"]
        if "label" in tres_in and tres_in["label"] is not None:
            label = str(tres_in["label"]).strip() or "person"
            tres["label"] = label
        if "direction" in tres_in and tres_in["direction"] is not None:
            direction = str(tres_in["direction"]).strip().lower() or "both"
            if direction not in ("both", "in", "out"):
                raise ValueError(
                    "analytics.trespass.direction must be both, in, or out"
                )
        # Always store "both" so every crossing is captured and tagged in/out.
        tres["direction"] = "both"
        if "line" in tres_in:
            tres["line"] = _normalize_analytics_line(tres_in["line"])
        _apply_tripwire_tuning(tres_in, tres)

    _apply_analytics_switches(analytics_in, analytics, "people_counter")
    _apply_analytics_switches(analytics_in, analytics, "lpr")

    # Arm YOLO when tripwire/LPR analytics are enabled.
    # Tripwire runs independently of motion detection (scan_on_motion_only=False).
    needs_yolo = bool(
        analytics["trespass"]["enabled"] or analytics["people_counter"]["enabled"]
    )
    needs_lpr_od = bool(analytics["lpr"]["enabled"])
    if needs_yolo or needs_lpr_od:
        profile["yolo"]["enabled"] = True
        if needs_yolo:
            profile["yolo"]["scan_on_motion_only"] = False
        labels = profile["yolo"].get("labels") or []
        label_names = {
            str(lbl.get("label")) for lbl in labels if isinstance(lbl, dict)
        }
        if needs_yolo and "person" not in label_names:
            labels = list(labels) + [
                {
                    "label": "person",
                    "confidence": 0.75,
                    "trigger_event_recording": False,
                    "require_motion": False,
                    "store": True,
                }
            ]
        if needs_lpr_od:
            for vehicle in ("car", "truck", "bus", "motorcycle"):
                if vehicle not in label_names:
                    labels = list(labels) + [
                        {
                            "label": vehicle,
                            "confidence": 0.5,
                            "trigger_event_recording": False,
                            "require_motion": False,
                            "store": True,
                        }
                    ]
                    label_names.add(vehicle)
        profile["yolo"]["labels"] = labels
        profile["create_event_clip"] = True


def _normalize_yolo_fields(payload: dict[str, Any], profile: dict[str, Any]) -> None:
    """Validate and apply yolo settings onto profile."""
    if "yolo" in payload:
        yolo_in = payload["yolo"]
        if not isinstance(yolo_in, dict):
            raise TypeError("yolo must be an object")
        yolo = profile["yolo"]
        for bool_key in ("enabled", "scan_on_motion_only"):
            if bool_key in yolo_in and yolo_in[bool_key] is not None:
                if not isinstance(yolo_in[bool_key], bool):
                    raise TypeError(f"yolo.{bool_key} must be a boolean")
                yolo[bool_key] = yolo_in[bool_key]
        if "model_path" in yolo_in and yolo_in["model_path"] is not None:
            model_path = str(yolo_in["model_path"]).strip()
            if not model_path:
                raise ValueError("yolo.model_path cannot be empty")
            if (
                model_path != yolo.get("model_path")
                and not is_free_model(model_path)
                and not YOLO_UNLOCKED
            ):
                raise ValueError(
                    "YOLO is locked, because it needs a licence. Choose one of the"
                    " free models."
                )
            yolo["model_path"] = model_path
        if "device" in yolo_in:
            raw_dev = yolo_in["device"]
            yolo["device"] = (
                str(raw_dev).strip()
                if isinstance(raw_dev, str) and raw_dev.strip()
                else None
            )
        if (
            "inference_concurrency" in yolo_in
            and yolo_in["inference_concurrency"] is not None
        ):
            raw_conc = yolo_in["inference_concurrency"]
            if isinstance(raw_conc, bool) or not isinstance(raw_conc, int):
                raise TypeError("yolo.inference_concurrency must be an integer >= 1")
            if raw_conc < 1:
                raise ValueError("yolo.inference_concurrency must be >= 1")
            yolo["inference_concurrency"] = int(raw_conc)
        if "cpu_threads" in yolo_in and yolo_in["cpu_threads"] is not None:
            raw_threads = yolo_in["cpu_threads"]
            if isinstance(raw_threads, str):
                cleaned = raw_threads.strip().lower()
                if cleaned != "auto":
                    raise ValueError(
                        "yolo.cpu_threads must be 'auto' or an integer >= 1"
                    )
                yolo["cpu_threads"] = "auto"
            elif (
                isinstance(raw_threads, bool)
                or not isinstance(raw_threads, int)
                or raw_threads < 1
            ):
                raise ValueError(
                    "yolo.cpu_threads must be 'auto' or an integer >= 1"
                )
            else:
                yolo["cpu_threads"] = int(raw_threads)
        if "fps" in yolo_in and yolo_in["fps"] is not None:
            if isinstance(yolo_in["fps"], bool) or not _is_number(yolo_in["fps"]):
                raise TypeError("yolo.fps must be > 0")
            fps_val = float(yolo_in["fps"])
            if fps_val <= 0:
                raise ValueError("yolo.fps must be > 0")
            yolo["fps"] = fps_val
        if "stream" in yolo_in and yolo_in["stream"] is not None:
            if yolo_in["stream"] not in ANALYSIS_STREAMS:
                raise ValueError(
                    f"yolo.stream must be one of {', '.join(ANALYSIS_STREAMS)}"
                )
            yolo["stream"] = yolo_in["stream"]
        for ratio_key in ("min_confidence", "iou"):
            if ratio_key in yolo_in and yolo_in[ratio_key] is not None:
                val = yolo_in[ratio_key]
                if (
                    isinstance(val, bool)
                    or not _is_number(val)
                    or not (0.0 <= float(val) <= 1.0)
                ):
                    raise ValueError(f"yolo.{ratio_key} must be between 0 and 1")
                yolo[ratio_key] = float(val)
        if "labels" in yolo_in and yolo_in["labels"] is not None:
            yolo["labels"] = _normalize_yolo_labels(yolo_in["labels"])

    if not profile["yolo"].get("model_path"):
        profile["yolo"]["model_path"] = DEFAULT_YOLO_MODEL_PATH
    if not profile["yolo"].get("labels"):
        profile["yolo"]["labels"] = copy.deepcopy(DEFAULT_YOLO_LABELS)


def _normalize_schedule_entries(entries_in: Any) -> list[dict[str, str]]:
    """Validate schedule entry objects and extract start/end cron strings."""
    if not isinstance(entries_in, list):
        raise TypeError("Schedule window list must be a list")
    cleaned: list[dict[str, str]] = []
    for entry in entries_in:
        if not isinstance(entry, dict):
            raise TypeError("Schedule entries must be objects")
        cleaned.append(
            {
                "start": str(entry.get("start") or "").strip(),
                "end": str(entry.get("end") or "").strip(),
            }
        )
    return cleaned


def _normalize_schedule_fields(
    payload: dict[str, Any], profile: dict[str, Any]
) -> None:
    """Validate cron schedule windows and timezone onto profile."""
    if "schedule" not in payload:
        return
    sched_in = payload["schedule"]
    if not isinstance(sched_in, dict):
        raise TypeError("schedule must be an object")

    events_in = sched_in.get("events", profile["schedule"]["events"])
    cont_in = sched_in.get("continuous", profile["schedule"]["continuous"])
    cleaned_events = _normalize_schedule_entries(events_in)
    cleaned_cont = _normalize_schedule_entries(cont_in)

    tz_raw = sched_in.get("timezone")
    tz_val = str(tz_raw).strip() if isinstance(tz_raw, str) and tz_raw.strip() else None
    enabled_val = bool(sched_in.get("enabled", bool(cleaned_events or cleaned_cont)))

    if enabled_val:
        schema_probe: dict[str, Any] = {}
        if cleaned_events:
            schema_probe["events"] = cleaned_events
        if cleaned_cont:
            schema_probe["continuous"] = cleaned_cont
        if tz_val:
            schema_probe["timezone"] = tz_val
        if schema_probe:
            try:
                RECORDING_SCHEDULE_SCHEMA(schema_probe)
            except vol.Invalid as error:
                raise ValueError(f"Invalid recording schedule: {error}") from error

    has_windows = bool(cleaned_events or cleaned_cont)
    profile["schedule"] = {
        "enabled": enabled_val and has_windows,
        "timezone": tz_val if (enabled_val and has_windows) else None,
        "events": cleaned_events if enabled_val else [],
        "continuous": cleaned_cont if enabled_val else [],
    }


def _normalize_profile_fields(
    payload: dict[str, Any],
    base_profile: dict[str, Any],
    *,
    allow_mode_preset: bool = True,
) -> dict[str, Any]:
    """Validate and merge recording, motion, YOLO, and schedule fields."""
    profile = copy.deepcopy(base_profile)
    if allow_mode_preset:
        _apply_mode_preset_to_profile(profile, payload.get("mode"))

    _normalize_recorder_fields(payload, profile)
    _normalize_motion_fields(payload, profile)
    _normalize_yolo_fields(payload, profile)
    _normalize_analytics_fields(payload, profile)
    _normalize_schedule_fields(payload, profile)

    yolo_has_trigger = any(
        lbl.get("trigger_event_recording", True) for lbl in profile["yolo"]["labels"]
    )
    inferred = _infer_mode(
        continuous_recording=bool(profile["continuous_recording"]),
        motion_engine=str(profile["motion_detector"]["engine"]),
        motion_trigger=bool(profile["motion_detector"]["trigger_event_recording"]),
        yolo_enabled=bool(profile["yolo"]["enabled"]),
        yolo_has_trigger_label=yolo_has_trigger,
    )
    profile["mode"] = inferred
    profile["mode_label"] = MODE_LABELS.get(inferred, "Custom")

    # Event-trigger modes always write concatenated MP4s under event_clips/.
    # Re-assert after payload normalize so create_event_clip:false cannot stick
    # when motion/AI recording is on (UI presets do not flip the switch).
    if bool(profile["motion_detector"]["trigger_event_recording"]) or bool(
        profile["yolo"]["enabled"]
    ):
        profile["create_event_clip"] = True
    else:
        profile["create_event_clip"] = False

    return profile


def _normalize_storage_payload(
    payload: dict[str, Any],
    current_storage: dict[str, Any],
    *,
    force_enable_continuous: bool = False,
) -> dict[str, Any]:
    """Validate and compute desired storage tier state from request payload."""
    storage_in = copy.deepcopy(_as_dict(payload.get("storage")))
    for alias in (
        "recorder_path",
        "snapshots_path",
        "sync_snapshots_path",
        "snapshots_same_as_recorder",
    ):
        if alias in payload and alias not in storage_in:
            storage_in[alias] = payload[alias]

    has_rec_in = (
        "recorder_path" in storage_in and storage_in["recorder_path"] is not None
    )
    raw_rec_path = str(
        storage_in.get("recorder_path", current_storage["recorder_path"])
    ).strip()
    if not raw_rec_path:
        raise ValueError("recorder_path cannot be empty")
    if _is_reserved_path(raw_rec_path):
        raise ValueError(f"Storage path '{raw_rec_path}' is a reserved temporary path")
    recorder_path = normalize_tier_path(_normalize_browse_path(raw_rec_path))

    explicit_sync: bool | None = None
    if (
        "snapshots_same_as_recorder" in storage_in
        and storage_in["snapshots_same_as_recorder"] is not None
    ):
        explicit_sync = bool(storage_in["snapshots_same_as_recorder"])
    elif (
        "sync_snapshots_path" in storage_in
        and storage_in["sync_snapshots_path"] is not None
    ):
        explicit_sync = bool(storage_in["sync_snapshots_path"])

    raw_snap_in = storage_in.get("snapshots_path")
    has_snap_in = isinstance(raw_snap_in, str) and bool(raw_snap_in.strip())

    if explicit_sync is True:
        sync_snapshots = True
        snapshots_path = recorder_path
    elif explicit_sync is False:
        sync_snapshots = False
        raw_snap_path = str(
            storage_in.get("snapshots_path", current_storage["snapshots_path"])
        ).strip()
        if not raw_snap_path:
            snapshots_path = recorder_path
        elif _is_reserved_path(raw_snap_path):
            raise ValueError(
                f"Storage path '{raw_snap_path}' is a reserved temporary path"
            )
        else:
            snapshots_path = normalize_tier_path(_normalize_browse_path(raw_snap_path))
    elif not has_rec_in and not has_snap_in:
        sync_snapshots = bool(current_storage["sync_snapshots_path"])
        snapshots_path = current_storage["snapshots_path"]
    elif has_snap_in:
        raw_snap_str = str(raw_snap_in).strip()
        if _is_reserved_path(raw_snap_str):
            raise ValueError(
                f"Storage path '{raw_snap_str}' is a reserved temporary path"
            )
        cand_snap = normalize_tier_path(_normalize_browse_path(raw_snap_str))
        cur_snap_norm = os.path.normcase(
            os.path.normpath(current_storage["snapshots_path"])
        )
        cand_snap_norm = os.path.normcase(os.path.normpath(cand_snap))
        rec_norm = os.path.normcase(os.path.normpath(recorder_path))
        if cand_snap_norm != cur_snap_norm or not has_rec_in:
            snapshots_path = cand_snap
            sync_snapshots = cand_snap_norm == rec_norm
        else:
            snapshots_path = recorder_path
            sync_snapshots = True
    else:
        snapshots_path = recorder_path
        sync_snapshots = True

    cur_cont = _as_dict(current_storage.get("continuous"))
    cont_in = _as_dict(storage_in.get("continuous"))
    cont_days = _to_int(cont_in.get("max_age_days", cur_cont.get("max_age_days", 0)), 0)
    cont_hours = _to_int(
        cont_in.get("max_age_hours", cur_cont.get("max_age_hours", 0)), 0
    )
    cont_gb = _to_float(
        cont_in.get("max_size_gb", cur_cont.get("max_size_gb", 0.0)), 0.0
    )
    if cont_days < 0 or cont_hours < 0 or cont_gb < 0:
        raise ValueError("Continuous retention values must be >= 0")

    if "enabled" in cont_in and cont_in["enabled"] is not None:
        cont_enabled = bool(cont_in["enabled"])
    elif any(k in cont_in for k in ("max_age_days", "max_age_hours", "max_size_gb")):
        cont_enabled = bool(cont_days > 0 or cont_hours > 0 or cont_gb > 0)
    else:
        cont_enabled = bool(cur_cont.get("enabled", False))

    if (
        force_enable_continuous
        and not cont_enabled
        and cont_in.get("enabled") is not False
    ):
        cont_enabled = True

    if cont_enabled and cont_days == 0 and cont_hours == 0 and cont_gb == 0:
        cont_days = DEFAULT_RETENTION_DAYS
    if not cont_enabled:
        cont_days = 0
        cont_hours = 0
        cont_gb = 0.0

    cur_events = _as_dict(current_storage.get("events"))
    events_in = _as_dict(storage_in.get("events"))
    ev_days = _to_int(
        events_in.get(
            "max_age_days", cur_events.get("max_age_days", DEFAULT_RETENTION_DAYS)
        ),
        DEFAULT_RETENTION_DAYS,
    )
    ev_hours = _to_int(
        events_in.get("max_age_hours", cur_events.get("max_age_hours", 0)), 0
    )
    ev_gb = _to_float(
        events_in.get("max_size_gb", cur_events.get("max_size_gb", 0.0)), 0.0
    )
    if ev_days < 0 or ev_hours < 0 or ev_gb < 0:
        raise ValueError("Event retention values must be >= 0")
    if ev_days == 0 and ev_hours == 0 and ev_gb == 0:
        # Prevent SegmentsTierHandler indefinite-accumulation warning.
        ev_days = DEFAULT_RETENTION_DAYS

    cur_snap = _as_dict(current_storage.get("snapshots"))
    snap_in = _as_dict(storage_in.get("snapshots"))
    snap_days = _to_int(
        snap_in.get(
            "max_age_days", cur_snap.get("max_age_days", DEFAULT_RETENTION_DAYS)
        ),
        DEFAULT_RETENTION_DAYS,
    )
    snap_gb = _to_float(
        snap_in.get("max_size_gb", cur_snap.get("max_size_gb", 0.0)), 0.0
    )
    if snap_days < 0 or snap_gb < 0:
        raise ValueError("Snapshot retention values must be >= 0")
    if snap_days == 0 and snap_gb == 0:
        snap_days = DEFAULT_RETENTION_DAYS

    return {
        "recorder_path": recorder_path,
        "snapshots_path": snapshots_path,
        "sync_snapshots_path": sync_snapshots,
        "snapshots_same_as_recorder": sync_snapshots,
        "continuous": {
            "enabled": cont_enabled,
            "max_age_days": cont_days,
            "max_age_hours": cont_hours,
            "max_size_gb": round(cont_gb, 2),
        },
        "events": {
            "max_age_days": ev_days,
            "max_age_hours": ev_hours,
            "max_size_gb": round(ev_gb, 2),
        },
        "snapshots": {
            "max_age_days": snap_days,
            "max_size_gb": round(snap_gb, 2),
        },
    }


def _build_retention_map(days: int, hours: int, size_gb: float) -> CommentedMap:
    """Build a CommentedMap containing max_age and/or max_size."""
    rule = CommentedMap()
    if days > 0 or hours > 0:
        max_age = CommentedMap()
        if days > 0:
            max_age["days"] = days
        if hours > 0:
            max_age["hours"] = hours
        rule["max_age"] = max_age
    if size_gb > 0:
        max_size = CommentedMap()
        max_size["gb"] = round(size_gb, 2)
        rule["max_size"] = max_size
    return rule


def _ensure_storage_dir_writable(path: str) -> None:
    """Validate path is not reserved, create it if needed, and verify writability."""
    if _is_reserved_path(path):
        raise ValueError(
            f"Storage path '{path}' is a reserved temporary path and cannot be used"
        )
    if os.path.exists(path) and not os.path.isdir(path):
        raise ValueError(f"Storage path '{path}' exists and is not a directory")
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as error:
        raise ValueError(
            f"Cannot create storage directory '{path}': {error}"
        ) from error
    if not is_directory_writable(path):
        raise ValueError(f"Storage directory '{path}' is not writable")


def _apply_storage_to_config(
    data: CommentedMap,
    desired_storage: dict[str, Any],
    secrets: dict[str, Any] | None,
) -> None:
    """Validate and apply storage.recorder and storage.snapshots tiers onto data."""
    recorder_path = desired_storage["recorder_path"]
    snapshots_path = desired_storage["snapshots_path"]
    _ensure_storage_dir_writable(recorder_path)
    if os.path.normcase(os.path.normpath(snapshots_path)) != os.path.normcase(
        os.path.normpath(recorder_path)
    ):
        _ensure_storage_dir_writable(snapshots_path)

    storage_root = _ensure_map(data, "storage")
    rec_root = _ensure_map(storage_root, "recorder")
    rec_tiers = rec_root.get("tiers")
    if not isinstance(rec_tiers, list) or not rec_tiers:
        rec_tiers = CommentedSeq([CommentedMap()])
        rec_root["tiers"] = rec_tiers
    rec_tier0 = rec_tiers[0] if isinstance(rec_tiers[0], dict) else CommentedMap()
    rec_tiers[0] = rec_tier0
    rec_tier0["path"] = recorder_path

    events_rule = _build_retention_map(
        desired_storage["events"]["max_age_days"],
        desired_storage["events"]["max_age_hours"],
        desired_storage["events"]["max_size_gb"],
    )
    if not events_rule:
        events_rule["max_age"] = CommentedMap({"days": DEFAULT_RETENTION_DAYS})
    rec_tier0["events"] = events_rule

    if desired_storage["continuous"]["enabled"]:
        cont_rule = _build_retention_map(
            desired_storage["continuous"]["max_age_days"],
            desired_storage["continuous"]["max_age_hours"],
            desired_storage["continuous"]["max_size_gb"],
        )
        if not cont_rule:
            cont_rule["max_age"] = CommentedMap({"days": DEFAULT_RETENTION_DAYS})
        rec_tier0["continuous"] = cont_rule
    else:
        rec_tier0.pop("continuous", None)

    snap_root = _ensure_map(storage_root, "snapshots")
    snap_tiers = snap_root.get("tiers")
    if not isinstance(snap_tiers, list) or not snap_tiers:
        snap_tiers = CommentedSeq([CommentedMap()])
        snap_root["tiers"] = snap_tiers
    snap_tier0 = snap_tiers[0] if isinstance(snap_tiers[0], dict) else CommentedMap()
    snap_tiers[0] = snap_tier0
    snap_tier0["path"] = snapshots_path
    snap_tier0.pop("max_age", None)
    snap_tier0.pop("max_size", None)
    snap_rule = _build_retention_map(
        desired_storage["snapshots"]["max_age_days"],
        0,
        desired_storage["snapshots"]["max_size_gb"],
    )
    if not snap_rule:
        snap_rule["max_age"] = CommentedMap({"days": DEFAULT_RETENTION_DAYS})
    for key, val in snap_rule.items():
        snap_tier0[key] = val

    resolved_storage = _resolve_secrets_for_validation(storage_root, secrets)
    try:
        StorageRoot.model_validate({"storage": resolved_storage})
    except ValidationError as error:
        raise ValueError(
            f"Invalid storage configuration: {format_validation_error(error)}"
        ) from error


def _prune_empty_motion_root(data: CommentedMap, engine: str) -> None:
    """Remove empty motion detector cameras/domain/root from config.yaml."""
    comp = data.get(engine)
    if not isinstance(comp, dict):
        return
    domain = comp.get("motion_detector")
    if not isinstance(domain, dict):
        if len(comp) == 0:
            data.pop(engine, None)
        return
    cams = domain.get("cameras")
    if not isinstance(cams, dict) or len(cams) == 0:
        domain.pop("cameras", None)
        if len(domain) == 0:
            comp.pop("motion_detector", None)
        if len(comp) == 0:
            data.pop(engine, None)


def _ai_component_of(model: str | None) -> str:
    """Return the component that runs a model."""
    return "detr" if is_free_model(model) else "yolo"


def _ai_domain(data: Any) -> dict[str, Any]:
    """Return the settings of the AI that is in use, or nothing."""
    domains = [
        _as_dict(_as_dict(data.get(name)).get("object_detector"))
        for name in AI_COMPONENTS
    ]
    return next((one for one in domains if one.get("cameras")), {})


def ai_model_in_use(data: Any) -> str | None:
    """Return the AI model of this PC, None if no camera uses AI."""
    domain = _ai_domain(data)
    return str(domain.get("model_path") or DEFAULT_MODEL) if domain else None


def ai_domain_for_new_cameras(
    vis: TNS | None, data: CommentedMap
) -> tuple[CommentedMap, CommentedMap]:
    """Return the settings of the AI and its cameras, to add a camera to them."""
    model = ai_model_in_use(data)
    if model is None:
        saved = _as_dict(_load_recording_store(vis).get("defaults"))
        model = str(_as_dict(saved.get("yolo")).get("model_path") or DEFAULT_MODEL)
        if not is_free_model(model) and not YOLO_UNLOCKED:
            model = DEFAULT_MODEL
    root = _ensure_map(data, _ai_component_of(model))
    domain = _ensure_map(root, "object_detector")
    domain.setdefault("model_path", model)
    return domain, _ensure_map(domain, "cameras")


def _wanted_ai_device(vis: TNS | None, data: Any) -> str | None:
    """Return the chip that the user chose for the AI, None for the best one."""
    if device := _ai_domain(data).get("device"):
        return str(device)
    compute = _as_dict(_load_recording_store(vis).get("compute"))
    for name in AI_COMPONENTS:
        own = _as_dict(_as_dict(compute.get("components")).get(name)).get("device")
        if own and own not in ("inherit", "auto"):
            return str(own)
    chosen = compute.get("global_ai_device")
    return str(chosen) if chosen and chosen != "auto" else None


def ai_models_for_page(vis: TNS | None, config_path: str) -> dict[str, Any]:
    """Return the AI models with what the user has to know to choose one."""
    from tns.components.detr.measure import overview  # noqa: PLC0415

    _, data, _ = _load_yaml_rt(config_path)
    cameras = _as_dict(_ai_domain(data).get("cameras"))
    needed = sum(
        _to_float(_as_dict(camera).get("fps"), 1.0) for camera in cameras.values()
    )
    page = overview(
        _wanted_ai_device(vis, data),
        _as_dict(_load_recording_store(vis).get("ai_speed")),
        needed,
    )
    return {**page, "in_use": ai_model_in_use(data)}


def measure_ai_models(vis: TNS | None, config_path: str) -> bool:
    """Measure the AI models in the background and remember the result."""
    from tns.components.detr.measure import start_measuring  # noqa: PLC0415

    _, data, _ = _load_yaml_rt(config_path)

    def save(speed: dict[str, Any]) -> None:
        store = _load_recording_store(vis)
        _save_recording_store(vis, {**store, "ai_speed": speed})

    return start_measuring(_wanted_ai_device(vis, data), save)


def _use_ai_model(data: CommentedMap, model: str) -> None:
    """Change the AI model of this PC. All cameras keep everything else."""
    target = _ai_component_of(model)
    for name in AI_COMPONENTS:
        domain = _as_dict(_as_dict(data.get(name)).get("object_detector"))
        if not domain.get("cameras"):
            continue
        if name != target:
            new = _ensure_map(_ensure_map(data, target), "object_detector")
            for key, value in domain.items():
                if key == "cameras":
                    _ensure_map(new, "cameras").update(value)
                elif key not in _ONLY_FOR_YOLO:
                    new[key] = value
            data.pop(name)
            domain = new
        domain["model_path"] = model
        return


def _keep_settings_before_ai_change(
    config_path: str, before: CommentedMap, after: CommentedMap
) -> None:
    """Save a copy of the settings when the cameras move to another kind of AI."""
    used = [
        next((name for name in AI_COMPONENTS if name in data), None)
        for data in (before, after)
    ]
    if None in used or used[0] == used[1]:
        return
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    try:
        shutil.copyfile(config_path, f"{config_path}.before-{used[1]}-{stamp}")
    except OSError as error:
        raise ValueError(
            f"The settings could not be copied first, so nothing was changed: {error}"
        ) from error


def _prune_empty_yolo_root(data: CommentedMap) -> None:
    """Remove the AI from config.yaml if no camera uses it."""
    for name in AI_COMPONENTS:
        if name not in data:
            continue
        domain = _as_dict(_as_dict(data.get(name)).get("object_detector"))
        if not domain.get("cameras"):
            data.pop(name, None)


def _camera_has_tripwire_analytics(data: CommentedMap, camera_id: str) -> bool:
    """Return True when camera has active per-camera tripwire analytics in YAML."""
    cams = _ai_domain(data).get("cameras")
    if not isinstance(cams, dict):
        return False
    cam_cfg = cams.get(camera_id)
    if not isinstance(cam_cfg, dict):
        return False
    trip = cam_cfg.get("tripwire")
    if not isinstance(trip, dict):
        return False
    tres = trip.get("trespass")
    pc = trip.get("people_counter")
    tres_on = isinstance(tres, dict) and bool(tres.get("enabled"))
    pc_on = isinstance(pc, dict) and bool(pc.get("enabled"))
    return tres_on or pc_on


def _camera_has_lpr_analytics(data: CommentedMap, camera_id: str) -> bool:
    """Return True when camera is enabled under fastALPR license-plate analytics."""
    falpr_comp = data.get("fastalpr")
    if not isinstance(falpr_comp, dict):
        return False
    falpr_dom = falpr_comp.get("license_plate_recognition")
    if not isinstance(falpr_dom, dict):
        return False
    cams = falpr_dom.get("cameras")
    return isinstance(cams, dict) and camera_id in cams


def _apply_motion_to_camera_in_data(
    data: CommentedMap,
    camera_id: str,
    md: dict[str, Any],
    secrets: dict[str, Any] | None,
) -> str:
    """Write the motion settings of one camera and return the engine it uses."""
    requested_engine = str(md["engine"])
    effective_engine = requested_engine
    if requested_engine == "onvif":
        onvif_cameras = _as_dict(_as_dict(data.get("onvif")).get("cameras"))
        if camera_id not in onvif_cameras:
            effective_engine = "mog2"

    for other_engine in VALID_MOTION_ENGINES:
        if other_engine == effective_engine:
            continue
        other_comp = data.get(other_engine)
        if isinstance(other_comp, dict):
            other_dom = other_comp.get("motion_detector")
            if isinstance(other_dom, dict) and isinstance(
                other_dom.get("cameras"), dict
            ):
                other_dom["cameras"].pop(camera_id, None)
            _prune_empty_motion_root(data, other_engine)

    if effective_engine in VALID_MOTION_ENGINES:
        md_root = _ensure_map(data, effective_engine)
        md_dom = _ensure_map(md_root, "motion_detector")
        md_cams = _ensure_map(md_dom, "cameras")
        md_cam = _ensure_map(md_cams, camera_id)
        md_cam.pop("trigger_recorder", None)
        md_cam["fps"] = float(md["fps"])
        md_cam["area"] = float(md["area"])
        md_cam["trigger_event_recording"] = bool(md["trigger_event_recording"])
        md_cam["recorder_keepalive"] = bool(md["recorder_keepalive"])
        md_cam["max_recorder_keepalive"] = int(md["max_recorder_keepalive"])
        if effective_engine == "onvif":
            md_cam["fallback_to_mog2"] = bool(
                md.get("fallback_to_mog2", DEFAULT_FALLBACK_TO_MOG2)
            )
        else:
            md_cam.pop("fallback_to_mog2", None)

        resolved_md_cam = _resolve_secrets_for_validation(md_cam, secrets)
        if effective_engine == "onvif":
            md_schema = ONVIF_MOTION_CAMERA_SCHEMA
        elif effective_engine == "background_subtractor":
            md_schema = BS_CAMERA_SCHEMA
        else:
            md_schema = MOG2_CAMERA_SCHEMA
        try:
            md_schema(resolved_md_cam)
        except vol.Invalid as error:
            raise ValueError(
                f"Invalid motion detector configuration: {error}"
            ) from error
    return effective_engine


def _apply_lpr_to_camera_in_data(
    data: CommentedMap, camera_id: str, lpr: dict[str, Any], *, keep: bool
) -> None:
    """Turn license-plate reading of one camera on or off, or keep it as it is."""
    if lpr.get("enabled"):
        falpr_root = _ensure_map(data, "fastalpr")
        falpr_dom = _ensure_map(falpr_root, "license_plate_recognition")
        falpr_cams = _ensure_map(falpr_dom, "cameras")
        falpr_cam = _ensure_map(falpr_cams, camera_id)
        falpr_cam["trigger_event_recording"] = bool(
            lpr.get("trigger_event_recording", True)
        )
        if "labels" not in falpr_cam:
            falpr_cam["labels"] = CommentedSeq(["car", "truck", "bus", "motorcycle"])
    elif not keep:
        falpr_comp = data.get("fastalpr")
        if isinstance(falpr_comp, dict):
            falpr_dom = falpr_comp.get("license_plate_recognition")
            if isinstance(falpr_dom, dict) and isinstance(
                falpr_dom.get("cameras"), dict
            ):
                falpr_dom["cameras"].pop(camera_id, None)
                if not falpr_dom["cameras"]:
                    falpr_comp.pop("license_plate_recognition", None)
            if not falpr_comp:
                data.pop("fastalpr", None)


def _apply_profile_to_camera_in_data(
    data: CommentedMap,
    camera_id: str,
    profile: dict[str, Any],
    secrets: dict[str, Any] | None,
    *,
    explicit_recording_format: bool = False,
    preserve_existing_analytics: bool = False,
) -> None:
    """Write and validate recorder, nvr, motion, and YOLO settings for one camera."""
    ffmpeg_cfg = _ensure_map(data, "ffmpeg")
    cameras_cfg = _ensure_map(ffmpeg_cfg, "camera")
    cam_cfg = cameras_cfg.get(camera_id)
    if not isinstance(cam_cfg, dict):
        raise KeyError(camera_id)

    nvr_cfg = _ensure_map(data, "nvr")
    if camera_id not in nvr_cfg or nvr_cfg[camera_id] is None:
        nvr_cfg[camera_id] = CommentedMap()

    rec_map = _ensure_map(cam_cfg, "recorder")
    rec_map["continuous_recording"] = bool(profile["continuous_recording"])
    rec_map["lookback"] = int(profile["lookback"])
    rec_map["idle_timeout"] = int(profile["idle_timeout"])
    rec_map["max_recording_time"] = int(profile["max_recording_time"])
    rec_map["create_event_clip"] = bool(profile["create_event_clip"])
    _apply_recording_format_to_recorder_map(
        rec_map,
        str(profile.get("recording_format") or DEFAULT_RECORDING_FORMAT),
        explicit=explicit_recording_format,
    )

    thumb_map = _ensure_map(rec_map, "thumbnail")
    thumb_map["save_to_disk"] = bool(profile["save_thumbnail"])

    sched = profile["schedule"]
    if sched["enabled"] and (sched["events"] or sched["continuous"]):
        sched_map = CommentedMap()
        if sched.get("timezone"):
            sched_map["timezone"] = sched["timezone"]
        if sched["events"]:
            sched_map["events"] = CommentedSeq(
                [
                    CommentedMap({"start": item["start"], "end": item["end"]})
                    for item in sched["events"]
                ]
            )
        if sched["continuous"]:
            sched_map["continuous"] = CommentedSeq(
                [
                    CommentedMap({"start": item["start"], "end": item["end"]})
                    for item in sched["continuous"]
                ]
            )
        rec_map["schedule"] = sched_map
    else:
        rec_map.pop("schedule", None)

    resolved_rec = _resolve_secrets_for_validation(rec_map, secrets)
    try:
        FFMPEG_RECORDER_SCHEMA(resolved_rec)
    except vol.Invalid as error:
        raise ValueError(f"Invalid recorder configuration: {error}") from error

    # Only what differs from the default is written down
    stream = profile["yolo"].get("stream", DEFAULT_ANALYSIS_STREAM)
    if stream != DEFAULT_ANALYSIS_STREAM:
        cam_cfg[CONFIG_ANALYSIS_STREAM] = stream
    else:
        cam_cfg.pop(CONFIG_ANALYSIS_STREAM, None)

    effective_engine = _apply_motion_to_camera_in_data(
        data, camera_id, profile["motion_detector"], secrets
    )

    # Update YOLO object detector or remove camera & prune empty root.
    existing_tripwire_active = (
        preserve_existing_analytics and _camera_has_tripwire_analytics(data, camera_id)
    )
    existing_lpr_active = (
        preserve_existing_analytics and _camera_has_lpr_analytics(data, camera_id)
    )

    yolo = profile["yolo"]
    analytics = _as_dict(profile.get("analytics")) or _default_analytics()
    trespass = _as_dict(analytics.get("trespass"))
    people_counter = _as_dict(analytics.get("people_counter"))
    lpr = _as_dict(analytics.get("lpr"))
    analytics_need_yolo = bool(
        trespass.get("enabled") or people_counter.get("enabled") or lpr.get("enabled")
    )
    if analytics_need_yolo:
        yolo["enabled"] = True

    if yolo["enabled"]:
        model = str(yolo.get("model_path") or DEFAULT_YOLO_MODEL_PATH)
        _use_ai_model(data, model)
        component = _ai_component_of(model)
        yolo_root = _ensure_map(data, component)
        yolo_dom = _ensure_map(yolo_root, "object_detector")
        yolo_dom["model_path"] = model
        yolo_dom["min_confidence"] = float(yolo.get("min_confidence", 0.25))
        if component == "yolo":
            yolo_dom["iou"] = float(yolo.get("iou", 0.7))
        if yolo.get("device"):
            yolo_dom["device"] = str(yolo["device"])
        else:
            yolo_dom.pop("device", None)

        conc_val = yolo.get("inference_concurrency")
        if component != "yolo":
            pass
        elif (
            isinstance(conc_val, int)
            and not isinstance(conc_val, bool)
            and conc_val > DEFAULT_INFERENCE_CONCURRENCY
        ):
            yolo_dom["inference_concurrency"] = int(conc_val)
        elif (
            "inference_concurrency" in yolo
            and conc_val == DEFAULT_INFERENCE_CONCURRENCY
        ):
            yolo_dom.pop("inference_concurrency", None)

        threads_val = yolo.get("cpu_threads")
        if (
            isinstance(threads_val, int)
            and not isinstance(threads_val, bool)
            and threads_val >= 1
        ):
            yolo_dom["cpu_threads"] = int(threads_val)
        elif "cpu_threads" in yolo and threads_val == DEFAULT_CPU_THREADS:
            yolo_dom.pop("cpu_threads", None)

        yolo_cams = _ensure_map(yolo_dom, "cameras")
        yolo_cam = _ensure_map(yolo_cams, camera_id)
        # Never silently bump YOLO fps on tripwire activation — on CPU / iGPU
        # hosts a bumped fps can spiral into multi-second infer stalls, choke
        # the backend and make the UI feel frozen. Tracker loosening +
        # inferred-crossing recovery already catch sparse-FPS crossings.
        yolo_cam["fps"] = float(yolo.get("fps", 1.0))
        tripwire_active = bool(
            trespass.get("enabled")
            or people_counter.get("enabled")
            or existing_tripwire_active
        )
        yolo_cam["scan_on_motion_only"] = (
            False
            if tripwire_active
            else bool(
                yolo.get("scan_on_motion_only", True) and (effective_engine != "none")
            )
        )
        label_seq = CommentedSeq()
        saved_labels = {
            str(saved.get("label")): saved for saved in yolo_cam.get("labels") or []
        }
        for lbl in yolo["labels"]:
            lbl_map = CommentedMap()
            lbl_map["label"] = str(lbl["label"])
            lbl_map["confidence"] = float(lbl.get("confidence", 0.75))
            lbl_map["trigger_event_recording"] = bool(
                lbl.get("trigger_event_recording", True)
            )
            lbl_map["require_motion"] = bool(lbl.get("require_motion", False))
            lbl_map["store"] = bool(lbl.get("store", True))
            # Size limits and others that this page does not show
            for key, value in _as_dict(saved_labels.get(lbl_map["label"])).items():
                if key != CONFIG_LABEL_TRIGGER_RECORDER:
                    lbl_map.setdefault(key, value)
            label_seq.append(lbl_map)
        yolo_cam["labels"] = label_seq

        # Persist tripwire analytics under the YOLO camera entry.
        if trespass.get("enabled") or people_counter.get("enabled"):
            trip_map = CommentedMap()
            line_seq = CommentedSeq()
            for pt in trespass.get("line") or []:
                if isinstance(pt, dict) and "x" in pt and "y" in pt:
                    pt_map = CommentedMap()
                    pt_map["x"] = float(pt["x"])
                    pt_map["y"] = float(pt["y"])
                    line_seq.append(pt_map)
            trip_map["line"] = line_seq
            trip_map["label"] = str(trespass.get("label") or "person")
            trip_map["direction"] = "both"
            trip_map["line_mode"] = normalize_line_mode(trespass.get("line_mode"))
            trip_map["jitter_sensitivity"] = normalize_jitter_sensitivity(
                trespass.get(
                    "jitter_sensitivity", DEFAULT_TRIPWIRE_JITTER_SENSITIVITY
                )
            )
            tres_map = CommentedMap()
            tres_map["enabled"] = bool(trespass.get("enabled", False))
            tres_map["trigger_event_recording"] = bool(
                trespass.get("trigger_event_recording", True)
            )
            trip_map["trespass"] = tres_map
            pc_map = CommentedMap()
            pc_map["enabled"] = bool(people_counter.get("enabled", False))
            pc_map["trigger_event_recording"] = bool(
                people_counter.get("trigger_event_recording", True)
            )
            trip_map["people_counter"] = pc_map
            yolo_cam["tripwire"] = trip_map
        elif existing_tripwire_active:
            # Preserve existing per-camera tripwire line and flags on global save.
            pass
        else:
            yolo_cam.pop("tripwire", None)

        resolved_yolo = _resolve_secrets_for_validation(yolo_root, secrets)
        try:
            _AI_SCHEMAS[component]({component: resolved_yolo})
        except vol.Invalid as error:
            raise ValueError(f"Invalid AI settings: {error}") from error
    elif existing_tripwire_active:
        # Global profile disabled YOLO (e.g., switching motion engine across all
        # cameras), but this camera has an active per-camera tripwire override.
        # Keep its YOLO camera entry and tripwire intact.
        existing_yolo_cam = _as_dict(_ai_domain(data).get("cameras")).get(camera_id)
        if isinstance(existing_yolo_cam, dict):
            existing_yolo_cam["scan_on_motion_only"] = False
    else:
        for name in AI_COMPONENTS:
            domain = _as_dict(_as_dict(data.get(name)).get("object_detector"))
            _as_dict(domain.get("cameras")).pop(camera_id, None)
        _prune_empty_yolo_root(data)

    _apply_lpr_to_camera_in_data(data, camera_id, lpr, keep=existing_lpr_active)


def get_recording_settings(vis: TNS | None, config_path: str) -> dict[str, Any]:
    """Read active recording modes, storage tiers, per-camera configs, and playback."""
    _, data, _ = _load_yaml_rt(config_path)
    storage_state = _extract_storage_state(data)
    storage_cont_enabled = bool(storage_state["continuous"]["enabled"])

    raw_cameras = _as_dict(_as_dict(data.get("ffmpeg")).get("camera"))
    cameras: dict[str, dict[str, Any]] = {}
    for cam_id, cam_cfg in raw_cameras.items():
        cameras[str(cam_id)] = _read_camera_recording(
            data,
            str(cam_id),
            _as_dict(cam_cfg),
            storage_continuous_enabled=storage_cont_enabled,
        )
    source_types = resolve_camera_source_types(vis, raw_cameras)
    for cam_id, camera in cameras.items():
        camera["source_type"] = source_types.get(cam_id, "camera")
        camera["motion_in_use"] = motion_in_use(vis, cam_id)

    stored = _load_recording_store(vis)
    saved_defaults = _as_dict(stored.get("defaults"))

    if saved_defaults:
        global_profile = copy.deepcopy(_default_global_profile())
        global_profile.update(
            {
                k: copy.deepcopy(v)
                for k, v in saved_defaults.items()
                if k in global_profile
            }
        )
        # Re-infer mode accurately from stored fields.
        yolo_has_trig = any(
            lbl.get("trigger_event_recording", True)
            for lbl in _as_dict(global_profile.get("yolo")).get("labels", [])
        )
        mode_id = _infer_mode(
            continuous_recording=bool(global_profile["continuous_recording"]),
            motion_engine=str(
                _as_dict(global_profile.get("motion_detector")).get(
                    "engine", "onvif"
                )
            ),
            motion_trigger=bool(
                _as_dict(global_profile.get("motion_detector")).get(
                    "trigger_event_recording", True
                )
            ),
            yolo_enabled=bool(
                _as_dict(global_profile.get("yolo")).get("enabled", False)
            ),
            yolo_has_trigger_label=yolo_has_trig,
        )
        global_profile["mode"] = mode_id
        global_profile["mode_label"] = MODE_LABELS.get(mode_id, "Custom")
        if global_profile.get("recording_format") not in VALID_RECORDING_FORMATS:
            global_profile["recording_format"] = DEFAULT_RECORDING_FORMAT
    elif cameras:
        first_cam = next(iter(cameras.values()))
        global_profile = {
            "mode": first_cam["mode"],
            "mode_label": first_cam["mode_label"],
            "recording_format": first_cam["recording_format"],
            "continuous_recording": first_cam["continuous_recording"],
            "lookback": first_cam["lookback"],
            "idle_timeout": first_cam["idle_timeout"],
            "max_recording_time": first_cam["max_recording_time"],
            "create_event_clip": first_cam["create_event_clip"],
            "save_thumbnail": first_cam["save_thumbnail"],
            "motion_detector": copy.deepcopy(first_cam["motion_detector"]),
            "yolo": copy.deepcopy(first_cam["yolo"]),
            "analytics": _default_analytics(),
            "schedule": copy.deepcopy(first_cam["schedule"]),
        }
    else:
        global_profile = _default_global_profile()
        global_profile["mode_label"] = MODE_LABELS[global_profile["mode"]]

    if "analytics" not in global_profile or not isinstance(
        global_profile.get("analytics"), dict
    ):
        global_profile["analytics"] = _default_analytics()
    ai = global_profile["yolo"]
    # There is one model for the whole PC
    if in_use := ai_model_in_use(data):
        ai["model_path"] = in_use
    elif not is_free_model(ai.get("model_path")) and not YOLO_UNLOCKED:
        ai["model_path"] = DEFAULT_MODEL
    # Not the saved one: the page does not show it, and it can be outdated
    ai["device"] = _wanted_ai_device(vis, data)

    stored_for_compute = _load_recording_store(vis)
    compute_prefs = _as_dict(stored_for_compute.get("compute"))
    if compute_prefs.get("components") or compute_prefs.get("global_ai_device"):
        compute_prefs = normalize_compute_payload(
            compute_prefs, default_compute_config()
        )
    else:
        # Legacy: top-level compute: in config.yaml (migrated away on next save)
        compute_prefs = read_compute_from_data(data)

    result = {
        "modes": list(RECORDING_MODES),
        "mode": global_profile["mode"],
        "mode_label": global_profile["mode_label"],
        "recording_format": global_profile["recording_format"],
        "recording_formats": [
            {
                "id": preset["id"],
                "label": preset["label"],
                "description": preset["description"],
                "codec": preset["codec"],
            }
            for preset in RECORDING_FORMAT_PRESETS.values()
        ],
        "storage": storage_state,
        "recorder": {
            "recording_format": global_profile["recording_format"],
            "continuous_recording": global_profile["continuous_recording"],
            "lookback": global_profile["lookback"],
            "idle_timeout": global_profile["idle_timeout"],
            "max_recording_time": global_profile["max_recording_time"],
            "create_event_clip": global_profile["create_event_clip"],
            "save_thumbnail": global_profile["save_thumbnail"],
        },
        "motion_detector": global_profile["motion_detector"],
        "detection_source": derive_detection_source(
            _as_dict(global_profile["motion_detector"])
        ),
        "detection_sources": list(DETECTION_SOURCES),
        "default_detection_source": DEFAULT_DETECTION_SOURCE,
        "detection_source_available": any(
            cam["detection_source_available"] for cam in cameras.values()
        ),
        "yolo": global_profile["yolo"],
        "analytics": global_profile["analytics"],
        "schedule": global_profile["schedule"],
        "playback": get_playback_settings(vis),
        "cameras": cameras,
    }
    compute_inventory = _build_recording_compute_inventory(
        vis,
        compute_prefs,
        settings_without_compute=result,
    )
    result["compute"] = compute_inventory
    try:
        from tns.helpers.ai_info import ai_status  # noqa: PLC0415

        result["yolo_status"] = ai_status(vis)
    except Exception:  # noqa: BLE001
        result["yolo_status"] = {"status": "idle", "active_models": []}
    return result


def _apply_ffmpeg_hwaccel_env(ffmpeg_hwaccel: Any) -> None:
    """Apply durable FFmpeg hwaccel preference to process env for probe/runtime."""
    from tns.components.ffmpeg.const import ENV_HWACCEL_BACKEND  # noqa: PLC0415

    value = str(ffmpeg_hwaccel or "auto").strip().lower()
    if value in ("", "auto", "inherit"):
        os.environ.pop(ENV_HWACCEL_BACKEND, None)
    elif value in ("none", "cpu"):
        os.environ[ENV_HWACCEL_BACKEND] = "none"
    else:
        os.environ[ENV_HWACCEL_BACKEND] = value


def _probe_compute_health_bits(vis: TNS | None) -> dict[str, Any]:
    """Best-effort CUDA/OpenVINO/hwaccel bits for compute inventory."""
    health: dict[str, Any] = {
        "cuda_available": False,
        "openvino_available": False,
        "hwaccel_backend": "cpu",
        "ffmpeg_hwaccel_candidates": [],
    }
    try:
        from tns.helpers.ai_info import ai_accelerator_info  # noqa: PLC0415

        info = ai_accelerator_info()
        health["cuda_available"] = bool(info.get("cuda_available"))
        health["openvino_available"] = bool(info.get("openvino_available"))
        health["ai_accelerator"] = info.get("ai_accelerator")
        health["cuda_device_name"] = info.get("cuda_device_name")
        health["cuda_device_count"] = info.get("cuda_device_count")
        health["yolo_warmup_status"] = info.get("warmup_status", "idle")
    except Exception:  # noqa: BLE001
        LOGGER.debug("The chips for AI are not known", exc_info=True)

    try:
        from tns.components.ffmpeg.const import HWACCEL_PROFILES  # noqa: PLC0415
        from tns.components.ffmpeg.hwaccel_probe import (  # noqa: PLC0415
            probe_host_hwaccel_backend,
        )
        from tns.helpers.platform import find_ffmpeg_binary, is_windows  # noqa: PLC0415

        ffmpeg_bin = find_ffmpeg_binary()
        backend = probe_host_hwaccel_backend(ffmpeg_bin) if ffmpeg_bin else "cpu"
        health["hwaccel_backend"] = backend or "cpu"
        candidates: list[str] = []
        if is_windows():
            for name in ("cuda", "d3d11va", "dxva2", "qsv"):
                if name in HWACCEL_PROFILES:
                    candidates.append(name)
        else:
            for name in ("cuda", "vaapi", "qsv"):
                if name in HWACCEL_PROFILES:
                    candidates.append(name)
        health["ffmpeg_hwaccel_candidates"] = candidates
    except Exception:  # noqa: BLE001
        LOGGER.debug("FFmpeg hwaccel probe unavailable", exc_info=True)

    _ = vis
    return health


def _build_recording_compute_inventory(
    vis: TNS | None,
    compute_prefs: dict[str, Any],
    *,
    settings_without_compute: dict[str, Any] | None,
) -> dict[str, Any]:
    """Merge component live status + recording intent into compute inventory."""
    components_by_name: dict[str, dict[str, Any]] = {}
    if vis is not None:
        try:
            from tns.components.registry import list_components  # noqa: PLC0415

            for entry in list_components(vis, include_internal=False):
                name = entry.get("name")
                if isinstance(name, str):
                    components_by_name[name] = entry
        except Exception:  # noqa: BLE001
            LOGGER.debug("list_components failed for compute inventory", exc_info=True)

    health = _probe_compute_health_bits(vis)
    inventory = build_compute_inventory(
        compute_prefs=compute_prefs,
        components_by_name=components_by_name,
        recording_settings=settings_without_compute,
        health=health,
    )
    inventory["recommended"] = recommend_compute(
        cuda_available=bool(health.get("cuda_available")),
        openvino_available=bool(health.get("openvino_available")),
        ffmpeg_candidates=list(health.get("ffmpeg_hwaccel_candidates") or []),
    )
    inventory["hardware"] = {
        "cuda_available": bool(health.get("cuda_available")),
        "openvino_available": bool(health.get("openvino_available")),
        "ai_accelerator": health.get("ai_accelerator"),
        "hwaccel_backend": health.get("hwaccel_backend"),
        "ffmpeg_hwaccel_candidates": health.get("ffmpeg_hwaccel_candidates") or [],
        "cuda_device_name": health.get("cuda_device_name"),
        "cuda_device_count": health.get("cuda_device_count"),
    }
    return inventory


def update_recording_settings(
    vis: TNS | None,
    config_path: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Validate and persist global recording, storage, and playback settings."""
    if not isinstance(payload, dict):
        raise TypeError("Recording settings payload must be an object")

    current_settings = get_recording_settings(vis, config_path)
    base_profile = {
        "mode": current_settings["mode"],
        **current_settings["recorder"],
        "motion_detector": current_settings["motion_detector"],
        "yolo": current_settings["yolo"],
        "analytics": current_settings.get("analytics") or _default_analytics(),
        "schedule": current_settings["schedule"],
    }

    profile_keys = {
        "mode",
        "recording_format",
        "recorder",
        "motion_detector",
        "yolo",
        "analytics",
        "schedule",
        "continuous_recording",
        "lookback",
        "idle_timeout",
        "max_recording_time",
        "create_event_clip",
        "save_thumbnail",
    }
    non_format_profile_keys = profile_keys - {"recording_format"}
    storage_in = _as_dict(payload.get("storage"))
    rec_in = _as_dict(payload.get("recorder"))
    explicit_recording_format = any(
        src.get("recording_format") is not None
        for src in (payload, rec_in, storage_in)
    )
    has_non_format_profile_updates = any(
        key in payload for key in non_format_profile_keys
    )
    has_profile_updates = (
        has_non_format_profile_updates or explicit_recording_format
    )
    new_profile = (
        _normalize_profile_fields(payload, base_profile, allow_mode_preset=True)
        if has_profile_updates
        else copy.deepcopy(base_profile)
    )

    desired_storage = _normalize_storage_payload(
        payload,
        current_settings["storage"],
        force_enable_continuous=bool(
            has_non_format_profile_updates
            and new_profile["continuous_recording"]
        ),
    )
    storage_changed = _storage_comparison_key(
        desired_storage
    ) != _storage_comparison_key(current_settings["storage"])

    playback_to_save = None
    if "playback" in payload and payload["playback"] is not None:
        if not isinstance(payload["playback"], dict):
            raise TypeError("playback must be an object")
        playback_to_save = _normalize_playback_payload(
            payload["playback"], base=current_settings["playback"]
        )

    compute_to_save = None
    if "compute" in payload and payload["compute"] is not None:
        if not isinstance(payload["compute"], dict):
            raise TypeError("compute must be an object")
        health_bits = _probe_compute_health_bits(vis)
        # Allow apply_recommended shortcut
        compute_body = payload["compute"]
        if compute_body.get("apply_recommended"):
            compute_to_save = recommend_compute(
                cuda_available=bool(health_bits.get("cuda_available")),
                openvino_available=bool(health_bits.get("openvino_available")),
                ffmpeg_candidates=list(
                    health_bits.get("ffmpeg_hwaccel_candidates") or []
                ),
            )
        else:
            # Accept either full inventory-shaped {prefs: {...}} or flat prefs
            prefs_in = compute_body.get("prefs")
            flat = prefs_in if isinstance(prefs_in, dict) else compute_body
            current_compute = _as_dict(
                _as_dict(current_settings.get("compute")).get("prefs")
            ) or default_compute_config()
            if not current_compute.get("components"):
                current_compute = read_compute_from_data(
                    _load_yaml_rt(config_path)[1]
                )
            compute_to_save = normalize_compute_payload(
                flat,
                current_compute,
                cuda_available=bool(health_bits.get("cuda_available")),
            )

    yaml_rt, data, _ = _load_yaml_rt(config_path)
    working_data = copy.deepcopy(data)
    secrets = _load_secrets_for_config(config_path)

    config_modified = False
    if storage_changed:
        _apply_storage_to_config(working_data, desired_storage, secrets)
        config_modified = True

    apply_to_all = bool(payload.get("apply_to_all_cameras", True))
    preserve_camera_analytics = bool(payload.get("preserve_camera_analytics", True))
    raw_cameras = _as_dict(_as_dict(working_data.get("ffmpeg")).get("camera"))
    if has_non_format_profile_updates and apply_to_all and raw_cameras:
        for cam_id in list(raw_cameras.keys()):
            _apply_profile_to_camera_in_data(
                working_data,
                str(cam_id),
                new_profile,
                secrets,
                explicit_recording_format=explicit_recording_format,
                preserve_existing_analytics=preserve_camera_analytics,
            )
        config_modified = True
    elif explicit_recording_format and apply_to_all and raw_cameras:
        fmt_value = str(
            new_profile.get("recording_format") or DEFAULT_RECORDING_FORMAT
        )
        for cam_id in list(raw_cameras.keys()):
            cam_cfg = raw_cameras.get(cam_id)
            if not isinstance(cam_cfg, dict):
                continue
            rec_map = _ensure_map(cam_cfg, "recorder")
            _apply_recording_format_to_recorder_map(
                rec_map,
                fmt_value,
                explicit=True,
            )
            if new_profile.get("create_event_clip") and not rec_map.get(
                "create_event_clip"
            ):
                rec_map["create_event_clip"] = True
            resolved_rec = _resolve_secrets_for_validation(rec_map, secrets)
            try:
                FFMPEG_RECORDER_SCHEMA(resolved_rec)
            except vol.Invalid as error:
                raise ValueError(
                    f"Invalid recorder configuration: {error}"
                ) from error
        config_modified = True

    model = str(new_profile["yolo"].get("model_path") or DEFAULT_MODEL)
    if ai_model_in_use(working_data) not in (None, model):
        _use_ai_model(working_data, model)
        config_modified = True

    if compute_to_save is not None:
        health_bits = _probe_compute_health_bits(vis)
        apply_compute_to_config_data(
            working_data,
            compute_to_save,
            cuda_available=bool(health_bits.get("cuda_available")),
            openvino_available=bool(health_bits.get("openvino_available")),
        )
        _apply_ffmpeg_hwaccel_env(compute_to_save.get("ffmpeg_hwaccel"))
        # Sync YOLO device into recording store defaults for UI consistency
        yolo_dom = _ai_domain(working_data)
        if isinstance(new_profile.get("yolo"), dict):
            new_profile["yolo"]["device"] = yolo_dom.get("device")
        config_modified = True

    if config_modified:
        _keep_settings_before_ai_change(config_path, data, working_data)
        _atomic_dump_yaml(yaml_rt, working_data, config_path)

    stored = _load_recording_store(vis)
    new_store = dict(stored)
    new_store["defaults"] = new_profile
    if playback_to_save is not None:
        new_store["playback"] = playback_to_save
    if compute_to_save is not None:
        new_store["compute"] = compute_to_save
    _save_recording_store(vis, new_store)

    return {
        "storage_changed": storage_changed,
        "config_changed": config_modified,
        "settings": get_recording_settings(vis, config_path),
    }


def update_camera_recording_override(
    vis: TNS | None,
    config_path: str,
    camera_identifier: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Update recording, motion, YOLO, or schedule overrides for a single camera."""
    if not isinstance(payload, dict):
        raise TypeError("Camera recording payload must be an object")

    current_settings = get_recording_settings(vis, config_path)
    if camera_identifier not in current_settings["cameras"]:
        raise KeyError(camera_identifier)

    if payload.get("reset_to_defaults"):
        new_profile = {
            "mode": current_settings["mode"],
            **current_settings["recorder"],
            "motion_detector": copy.deepcopy(current_settings["motion_detector"]),
            "yolo": copy.deepcopy(current_settings["yolo"]),
            "analytics": copy.deepcopy(
                current_settings.get("analytics") or _default_analytics()
            ),
            "schedule": copy.deepcopy(current_settings["schedule"]),
        }
    else:
        cam_current = current_settings["cameras"][camera_identifier]
        base_profile = {
            "mode": cam_current["mode"],
            "recording_format": cam_current["recording_format"],
            "continuous_recording": cam_current["continuous_recording"],
            "lookback": cam_current["lookback"],
            "idle_timeout": cam_current["idle_timeout"],
            "max_recording_time": cam_current["max_recording_time"],
            "create_event_clip": cam_current["create_event_clip"],
            "save_thumbnail": cam_current["save_thumbnail"],
            "motion_detector": copy.deepcopy(cam_current["motion_detector"]),
            "yolo": copy.deepcopy(cam_current["yolo"]),
            "analytics": copy.deepcopy(
                cam_current.get("analytics") or _default_analytics()
            ),
            "schedule": copy.deepcopy(cam_current["schedule"]),
        }
        new_profile = _normalize_profile_fields(
            payload, base_profile, allow_mode_preset=True
        )

    explicit_recording_format = bool(
        payload.get("reset_to_defaults")
        or payload.get("recording_format") is not None
        or _as_dict(payload.get("recorder")).get("recording_format") is not None
    )

    yaml_rt, data, _ = _load_yaml_rt(config_path)
    working_data = copy.deepcopy(data)
    secrets = _load_secrets_for_config(config_path)
    _apply_profile_to_camera_in_data(
        working_data,
        camera_identifier,
        new_profile,
        secrets,
        explicit_recording_format=explicit_recording_format,
    )
    _keep_settings_before_ai_change(config_path, data, working_data)
    _atomic_dump_yaml(yaml_rt, working_data, config_path)

    updated_settings = get_recording_settings(vis, config_path)
    return {
        "camera_identifier": camera_identifier,
        "camera": updated_settings["cameras"][camera_identifier],
        "restart_required": False,
        "storage_continuous_enabled": bool(
            updated_settings["storage"]["continuous"]["enabled"]
        ),
        "settings": updated_settings,
    }


def _format_retention_label(days: int, hours: int, size_gb: float) -> str:
    """Format human-friendly retention summary chip label."""
    parts: list[str] = []
    if days > 0:
        parts.append(f"{days}d")
    if hours > 0:
        parts.append(f"{hours}h")
    if size_gb > 0:
        parts.append(f"{size_gb:g} GB")
    return " / ".join(parts) if parts else "Off"


def get_playback_summary(vis: TNS | None, config_path: str) -> dict[str, Any]:
    """Return playback preferences and sanitized active recording/retention summary."""
    playback = get_playback_settings(vis)
    settings = get_recording_settings(vis, config_path)
    cameras = settings["cameras"]
    storage = settings["storage"]

    if cameras:
        continuous_enabled = any(
            cam["effective_continuous_recording"] for cam in cameras.values()
        )
        events_enabled = any(
            (
                cam["motion_detector"]["engine"] in VALID_MOTION_ENGINES
                and cam["motion_detector"]["trigger_event_recording"]
            )
            or (
                cam["yolo"]["enabled"]
                and any(
                    lbl.get("trigger_event_recording", True)
                    for lbl in cam["yolo"]["labels"]
                )
            )
            for cam in cameras.values()
        )
    else:
        continuous_enabled = bool(
            settings["recorder"]["continuous_recording"]
            and storage["continuous"]["enabled"]
        )
        events_enabled = bool(
            (
                settings["motion_detector"]["engine"] in VALID_MOTION_ENGINES
                and settings["motion_detector"]["trigger_event_recording"]
            )
            or (
                settings["yolo"]["enabled"]
                and any(
                    lbl.get("trigger_event_recording", True)
                    for lbl in settings["yolo"]["labels"]
                )
            )
        )

    events_label = _format_retention_label(
        storage["events"]["max_age_days"],
        storage["events"]["max_age_hours"],
        storage["events"]["max_size_gb"],
    )
    cont_enabled_tier = bool(storage["continuous"]["enabled"])
    cont_label = (
        _format_retention_label(
            storage["continuous"]["max_age_days"],
            storage["continuous"]["max_age_hours"],
            storage["continuous"]["max_size_gb"],
        )
        if cont_enabled_tier
        else "Off"
    )

    camera_modes = {
        cam_id: {
            "name": cam["name"],
            "mode": cam["mode"],
            "mode_label": cam["mode_label"],
            "continuous_recording": cam["effective_continuous_recording"],
        }
        for cam_id, cam in cameras.items()
    }

    return {
        "playback": playback,
        "summary": {
            "mode": settings["mode"],
            "mode_label": settings["mode_label"],
            "continuous_enabled": continuous_enabled,
            "events_enabled": events_enabled,
            "events_retention_days": storage["events"]["max_age_days"],
            "events_retention_label": events_label,
            "continuous_retention_days": (
                storage["continuous"]["max_age_days"] if cont_enabled_tier else 0
            ),
            "continuous_retention_label": cont_label,
            "camera_count": len(cameras),
            "camera_modes": camera_modes,
        },
    }


def _coerce_fps_value(raw_fps: Any) -> int | float:
    """Return int when whole number, float when fractional, or 1 by default."""
    if isinstance(raw_fps, (int, float)) and not isinstance(raw_fps, bool):
        return int(raw_fps) if float(raw_fps).is_integer() else float(raw_fps)
    return 1


def _apply_motion_defaults(
    *,
    md_cam: CommentedMap,
    motion_detector: str,
    enable_yolo: bool,
    payload: dict[str, Any],
    saved_defaults: dict[str, Any],
    has_saved: bool,
) -> None:
    """Populate motion detector camera defaults while preserving test parity."""
    if motion_detector not in VALID_MOTION_ENGINES:
        return
    saved_mode = str(saved_defaults.get("mode") or "") if has_saved else ""
    saved_md = _as_dict(saved_defaults.get("motion_detector"))
    md_cam["fps"] = _coerce_fps_value(saved_md.get("fps") if has_saved else None)

    if has_saved and _is_number(saved_md.get("area")):
        area_val = float(saved_md["area"])
        if area_val != float(DEFAULT_MOTION_AREA):
            md_cam["area"] = area_val
    if has_saved and saved_md.get("recorder_keepalive") is False:
        md_cam["recorder_keepalive"] = False
    if has_saved and _is_number(saved_md.get("max_recorder_keepalive")):
        max_ka = int(saved_md["max_recorder_keepalive"])
        if max_ka != DEFAULT_MAX_RECORDER_KEEPALIVE:
            md_cam["max_recorder_keepalive"] = max_ka

    explicit_trigger = payload.get("trigger_motion_recording")
    if explicit_trigger is not None:
        md_cam["trigger_event_recording"] = bool(explicit_trigger)
    elif not enable_yolo:
        if has_saved and saved_mode in ("off", "continuous_only"):
            if saved_md.get("trigger_event_recording") is True:
                md_cam["trigger_event_recording"] = True
        elif has_saved and "trigger_event_recording" in saved_md:
            md_cam["trigger_event_recording"] = bool(
                saved_md["trigger_event_recording"]
            )
        else:
            md_cam["trigger_event_recording"] = True
    elif has_saved and saved_md.get("trigger_event_recording") is True:
        md_cam["trigger_event_recording"] = True


def _apply_yolo_defaults(
    *,
    yolo_domain: CommentedMap | None,
    yolo_cam: CommentedMap | None,
    motion_detector: str,
    saved_yolo: dict[str, Any],
    has_saved: bool,
) -> None:
    """Populate YOLO domain and camera defaults when YOLO is enabled."""
    if yolo_domain is not None:
        if "model_path" not in yolo_domain:
            yolo_domain["model_path"] = (
                str(saved_yolo.get("model_path") or DEFAULT_YOLO_MODEL_PATH)
                if has_saved
                else DEFAULT_YOLO_MODEL_PATH
            )
        if (
            has_saved
            and _is_number(saved_yolo.get("min_confidence"))
            and float(saved_yolo["min_confidence"]) != DEFAULT_MIN_CONFIDENCE
            and "min_confidence" not in yolo_domain
        ):
            yolo_domain["min_confidence"] = float(saved_yolo["min_confidence"])
        if (
            has_saved
            and _is_number(saved_yolo.get("iou"))
            and float(saved_yolo["iou"]) != DEFAULT_IOU
            and "iou" not in yolo_domain
            and not is_free_model(yolo_domain.get("model_path"))
        ):
            yolo_domain["iou"] = float(saved_yolo["iou"])
        if (
            has_saved
            and isinstance(saved_yolo.get("device"), str)
            and saved_yolo["device"].strip()
            and "device" not in yolo_domain
        ):
            yolo_domain["device"] = saved_yolo["device"].strip()

    if yolo_cam is None:
        return
    yolo_cam["fps"] = _coerce_fps_value(saved_yolo.get("fps") if has_saved else None)
    scan_motion = (
        bool(saved_yolo.get("scan_on_motion_only", True)) if has_saved else True
    )
    yolo_cam["scan_on_motion_only"] = scan_motion and (motion_detector != "none")

    labels_src = (
        saved_yolo.get("labels")
        if has_saved and isinstance(saved_yolo.get("labels"), list)
        else None
    )
    if labels_src:
        lbl_seq = CommentedSeq()
        for lbl in labels_src:
            if not isinstance(lbl, dict) or not lbl.get("label"):
                continue
            lbl_map = CommentedMap()
            lbl_map["label"] = str(lbl["label"])
            lbl_map["confidence"] = _to_float(
                lbl.get("confidence"), DEFAULT_YOLO_LABEL_CONFIDENCE
            )
            lbl_map["trigger_event_recording"] = bool(
                lbl.get("trigger_event_recording", True)
            )
            if lbl.get("require_motion"):
                lbl_map["require_motion"] = True
            if lbl.get("store") is False:
                lbl_map["store"] = False
            lbl_seq.append(lbl_map)
        if lbl_seq:
            yolo_cam["labels"] = lbl_seq
    if "labels" not in yolo_cam:
        lbl_entry = CommentedMap()
        lbl_entry["label"] = "person"
        lbl_entry["confidence"] = DEFAULT_YOLO_LABEL_CONFIDENCE
        lbl_entry["trigger_event_recording"] = True
        yolo_cam["labels"] = [lbl_entry]


def _apply_camera_recorder_defaults(
    *,
    cam_entry: CommentedMap,
    payload: dict[str, Any],
    saved_defaults: dict[str, Any],
    has_saved: bool,
) -> CommentedMap:
    """Populate camera recorder block when values are explicit or non-default."""
    rec_map = CommentedMap()
    if payload.get("continuous_recording") is not None:
        rec_map["continuous_recording"] = bool(payload["continuous_recording"])
    elif has_saved and "continuous_recording" in saved_defaults:
        rec_map["continuous_recording"] = bool(saved_defaults["continuous_recording"])

    for key, framework_default in (
        ("lookback", DEFAULT_LOOKBACK),
        ("idle_timeout", DEFAULT_IDLE_TIMEOUT),
        ("max_recording_time", DEFAULT_MAX_RECORDING_TIME),
    ):
        if payload.get(key) is not None:
            rec_map[key] = int(payload[key])
        elif (
            has_saved
            and _is_number(saved_defaults.get(key))
            and int(saved_defaults[key]) != framework_default
        ):
            rec_map[key] = int(saved_defaults[key])

    if payload.get("create_event_clip") is not None:
        rec_map["create_event_clip"] = bool(payload["create_event_clip"])
    elif has_saved and saved_defaults.get("create_event_clip") is True:
        rec_map["create_event_clip"] = True

    rec_format = DEFAULT_RECORDING_FORMAT
    if payload.get("recording_format") is not None:
        rec_format = _normalize_recording_format_value(payload["recording_format"])
    elif (
        has_saved
        and saved_defaults.get("recording_format") in VALID_RECORDING_FORMATS
    ):
        rec_format = str(saved_defaults["recording_format"])

    if rec_format != "copy":
        _apply_recording_format_to_recorder_map(rec_map, rec_format, explicit=True)

    if has_saved and saved_defaults.get("save_thumbnail") is False:
        rec_map["thumbnail"] = CommentedMap({"save_to_disk": False})

    saved_sched = _as_dict(saved_defaults.get("schedule"))
    if (
        has_saved
        and saved_sched.get("enabled")
        and (saved_sched.get("events") or saved_sched.get("continuous"))
    ):
        sched_map = CommentedMap()
        if saved_sched.get("timezone"):
            sched_map["timezone"] = str(saved_sched["timezone"])
        if saved_sched.get("events"):
            sched_map["events"] = CommentedSeq(
                [
                    CommentedMap({"start": item["start"], "end": item["end"]})
                    for item in saved_sched["events"]
                ]
            )
        if saved_sched.get("continuous"):
            sched_map["continuous"] = CommentedSeq(
                [
                    CommentedMap({"start": item["start"], "end": item["end"]})
                    for item in saved_sched["continuous"]
                ]
            )
        rec_map["schedule"] = sched_map

    if len(rec_map) > 0:
        cam_entry["recorder"] = rec_map
    return rec_map


def ensure_continuous_storage(
    vis: TNS | None, data: CommentedMap, cam_entry: dict[str, Any]
) -> None:
    """Keep the 24/7 recordings of a new camera, also when no other camera has any.

    Without a rule for them, TNS records around the clock and deletes it at once.
    """
    if _as_dict(cam_entry.get("recorder")).get("continuous_recording") is not True:
        return
    state = _extract_storage_state(data)
    if state["continuous"]["enabled"]:
        return
    days = DEFAULT_RETENTION_DAYS
    state["continuous"].update(enabled=True, max_age_days=days)
    try:
        _apply_storage_to_config(data, state, load_secrets())
    except ValueError as error:
        LOGGER.warning("24/7 recordings are not kept: %s", error)
        return
    for other in _as_dict(_as_dict(data.get("ffmpeg")).get("camera")).values():
        if isinstance(other, dict) and other is not cam_entry:
            # The other cameras would start to record around the clock as well
            _ensure_map(other, "recorder").setdefault("continuous_recording", False)
    storage = vis.data.get(STORAGE_COMPONENT) if vis is not None else None
    if storage is not None:
        storage.keep_continuous({"days": days})


def apply_recording_defaults_to_camera(
    *,
    vis: TNS | None = None,
    payload: dict[str, Any],
    cam_entry: CommentedMap,
    motion_detector: str,
    enable_yolo: bool,
    md_cam: CommentedMap | None = None,
    yolo_domain: CommentedMap | None = None,
    yolo_cam: CommentedMap | None = None,
) -> dict[str, Any]:
    """Apply saved recording defaults and explicit overrides to a newly added camera.

    Preserves exact compatibility with existing add-camera behavior when no saved
    defaults exist and ``enable_yolo=True`` (leaving ``md_cam`` as ``{"fps": 1}``).
    """
    stored = _load_recording_store(vis)
    saved_defaults = _as_dict(stored.get("defaults"))
    has_saved = bool(saved_defaults)

    if md_cam is not None:
        _apply_motion_defaults(
            md_cam=md_cam,
            motion_detector=motion_detector,
            enable_yolo=enable_yolo,
            payload=payload,
            saved_defaults=saved_defaults,
            has_saved=has_saved,
        )

    if enable_yolo:
        _apply_yolo_defaults(
            yolo_domain=yolo_domain,
            yolo_cam=yolo_cam,
            motion_detector=motion_detector,
            saved_yolo={
                **_as_dict(saved_defaults.get("yolo")),
                "device": _wanted_ai_device(vis, {}),
            },
            has_saved=has_saved,
        )
        stream = _as_dict(saved_defaults.get("yolo")).get("stream")
        if stream in ANALYSIS_STREAMS and stream != DEFAULT_ANALYSIS_STREAM:
            cam_entry[CONFIG_ANALYSIS_STREAM] = stream

    rec_map = _apply_camera_recorder_defaults(
        cam_entry=cam_entry,
        payload=payload,
        saved_defaults=saved_defaults,
        has_saved=has_saved,
    )
    return {
        "has_saved_defaults": has_saved,
        "recorder": dict(rec_map) if len(rec_map) > 0 else {},
    }
