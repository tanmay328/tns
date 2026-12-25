"""YOLO component."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import voluptuous as vol

from tns.domains import RequireDomain, setup_domain
from tns.domains.object_detector import (
    BASE_CONFIG_SCHEMA as OBJECT_DETECTOR_BASE_CONFIG_SCHEMA,
)
from tns.domains.object_detector.const import CONFIG_CAMERAS
from tns.helpers.schemas import FLOAT_MIN_ZERO_MAX_ONE
from tns.helpers.validators import Maybe

from .const import (
    COMPONENT,
    CONFIG_CPU_THREADS,
    CONFIG_DEVICE,
    CONFIG_HALF_PRECISION,
    CONFIG_INFERENCE_CONCURRENCY,
    CONFIG_IOU,
    CONFIG_MIN_CONFIDENCE,
    CONFIG_MODEL_PATH,
    CONFIG_OBJECT_DETECTOR,
    DEFAULT_CPU_THREADS,
    DEFAULT_DEVICE,
    DEFAULT_HALF_PRECISION,
    DEFAULT_INFERENCE_CONCURRENCY,
    DEFAULT_IOU,
    DEFAULT_MIN_CONFIDENCE,
    DEFAULT_MODEL_PATH,
    DESC_COMPONENT,
    DESC_CPU_THREADS,
    DESC_DEVICE,
    DESC_HALF_PRECISION,
    DESC_INFERENCE_CONCURRENCY,
    DESC_IOU,
    DESC_MIN_CONFIDENCE,
    DESC_MODEL_PATH,
    DESC_OBJECT_DETECTOR,
)

if TYPE_CHECKING:
    from tns import TNS


def _validate_inference_concurrency(value: Any) -> int:
    """Validate optional inference_concurrency as an integer >= 1."""
    if isinstance(value, bool):
        raise vol.Invalid("inference_concurrency must be an integer >= 1")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as err:
        raise vol.Invalid("inference_concurrency must be an integer >= 1") from err
    if parsed < 1:
        raise vol.Invalid("inference_concurrency must be >= 1")
    return parsed


def _validate_cpu_threads(value: Any) -> int | str:
    """Validate optional cpu_threads as 'auto' or an integer >= 1."""
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned == "auto":
            return "auto"
        raise vol.Invalid(
            f"cpu_threads must be 'auto' or an integer >= 1, got {value!r}"
        )
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise vol.Invalid(
            f"cpu_threads must be 'auto' or an integer >= 1, got {value!r}"
        )
    return int(value)


OBJECT_DETECTOR_SCHEMA = OBJECT_DETECTOR_BASE_CONFIG_SCHEMA.extend(
    {
        vol.Required(
            CONFIG_MODEL_PATH,
            default=DEFAULT_MODEL_PATH,
            description=DESC_MODEL_PATH,
        ): str,
        vol.Optional(
            CONFIG_MIN_CONFIDENCE,
            default=DEFAULT_MIN_CONFIDENCE,
            description=DESC_MIN_CONFIDENCE,
        ): FLOAT_MIN_ZERO_MAX_ONE,
        vol.Optional(
            CONFIG_IOU,
            default=DEFAULT_IOU,
            description=DESC_IOU,
        ): FLOAT_MIN_ZERO_MAX_ONE,
        vol.Optional(
            CONFIG_HALF_PRECISION,
            default=DEFAULT_HALF_PRECISION,
            description=DESC_HALF_PRECISION,
        ): bool,
        vol.Optional(
            CONFIG_DEVICE,
            default=DEFAULT_DEVICE,
            description=DESC_DEVICE,
        ): Maybe(str),
        vol.Optional(
            CONFIG_INFERENCE_CONCURRENCY,
            default=DEFAULT_INFERENCE_CONCURRENCY,
            description=DESC_INFERENCE_CONCURRENCY,
        ): _validate_inference_concurrency,
        vol.Optional(
            CONFIG_CPU_THREADS,
            default=DEFAULT_CPU_THREADS,
            description=DESC_CPU_THREADS,
        ): _validate_cpu_threads,
    }
)

CONFIG_SCHEMA = vol.Schema(
    {
        vol.Required(COMPONENT, description=DESC_COMPONENT): vol.Schema(
            {
                vol.Required(
                    CONFIG_OBJECT_DETECTOR, description=DESC_OBJECT_DETECTOR
                ): OBJECT_DETECTOR_SCHEMA,
            }
        )
    },
    extra=vol.ALLOW_EXTRA,
)


def setup(vis: TNS, _config: dict[str, Any]) -> bool:
    """Set up YOLO component shared state container."""
    vis.data.setdefault(COMPONENT, {})
    return True


def setup_domains(vis: TNS, config: dict[str, Any]) -> None:
    """Set up YOLO domains."""
    config = config[COMPONENT]

    if config.get(CONFIG_OBJECT_DETECTOR, None):
        for camera_identifier in config[CONFIG_OBJECT_DETECTOR][CONFIG_CAMERAS]:
            setup_domain(
                vis,
                COMPONENT,
                CONFIG_OBJECT_DETECTOR,
                config,
                identifier=camera_identifier,
                require_domains=[
                    RequireDomain(
                        domain="camera",
                        identifier=camera_identifier,
                    )
                ],
            )
