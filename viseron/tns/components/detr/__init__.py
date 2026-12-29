"""Object detection with D-FINE and RF-DETR, which TNS can be sold with."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import voluptuous as vol

from tns.domains import RequireDomain, setup_domain
from tns.domains.object_detector import (
    BASE_CONFIG_SCHEMA as OBJECT_DETECTOR_BASE_CONFIG_SCHEMA,
)
from tns.domains.object_detector.const import CONFIG_CAMERAS
from tns.helpers.ai_models import DEFAULT_MODEL, MODELS
from tns.helpers.schemas import FLOAT_MIN_ZERO_MAX_ONE
from tns.helpers.validators import Maybe

from .const import (
    COMPONENT,
    CONFIG_CPU_THREADS,
    CONFIG_DEVICE,
    CONFIG_MIN_CONFIDENCE,
    CONFIG_MODEL_PATH,
    CONFIG_OBJECT_DETECTOR,
    DEFAULT_CPU_THREADS,
    DEFAULT_DEVICE,
    DEFAULT_MIN_CONFIDENCE,
    DESC_COMPONENT,
    DESC_CPU_THREADS,
    DESC_DEVICE,
    DESC_MIN_CONFIDENCE,
    DESC_MODEL_PATH,
    DESC_OBJECT_DETECTOR,
)

if TYPE_CHECKING:
    from tns import TNS

OBJECT_DETECTOR_SCHEMA = OBJECT_DETECTOR_BASE_CONFIG_SCHEMA.extend(
    {
        vol.Optional(
            CONFIG_MODEL_PATH, default=DEFAULT_MODEL, description=DESC_MODEL_PATH
        ): vol.In([model.id for model in MODELS]),
        vol.Optional(
            CONFIG_MIN_CONFIDENCE,
            default=DEFAULT_MIN_CONFIDENCE,
            description=DESC_MIN_CONFIDENCE,
        ): FLOAT_MIN_ZERO_MAX_ONE,
        vol.Optional(
            CONFIG_DEVICE, default=DEFAULT_DEVICE, description=DESC_DEVICE
        ): Maybe(str),
        vol.Optional(
            CONFIG_CPU_THREADS,
            default=DEFAULT_CPU_THREADS,
            description=DESC_CPU_THREADS,
        ): vol.Any("auto", vol.All(int, vol.Range(min=1))),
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
    """Set up the component."""
    vis.data.setdefault(COMPONENT, {})
    return True


def setup_domains(vis: TNS, config: dict[str, Any]) -> None:
    """Set up object detection for every camera that uses it."""
    config = config[COMPONENT]
    for camera_identifier in config[CONFIG_OBJECT_DETECTOR][CONFIG_CAMERAS]:
        setup_domain(
            vis,
            COMPONENT,
            CONFIG_OBJECT_DETECTOR,
            config,
            identifier=camera_identifier,
            require_domains=[
                RequireDomain(domain="camera", identifier=camera_identifier)
            ],
        )
