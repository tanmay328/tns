"""Constants."""

import os
from typing import Final

import cv2

from tns.helpers.platform import get_default_config_dir, get_default_temp_dir

DEFAULT_PORT = 8888
CONFIG_DIR = get_default_config_dir()
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.yaml")
SECRETS_PATH = os.path.join(CONFIG_DIR, "secrets.yaml")
STORAGE_PATH = os.path.join(CONFIG_DIR, ".tns")
TNS_LOG_PATH = os.path.join(CONFIG_DIR, "tns.log")
TEMP_DIR = get_default_temp_dir()
DEFAULT_CONFIG = """# TNS Surveillance configuration.
#
# Cameras, NVRs/DVRs, recording and users are managed from the TNS web UI
# (open http://<this computer>:8888). You do not need to edit this file.
#
# On first start TNS asks you to create the Super Admin account.
"""

CAMERA_INPUT_ARGS = [
    "-avoid_negative_ts",
    "make_zero",
    "-fflags",
    "nobuffer",
    "-flags",
    "low_delay",
    "-strict",
    "experimental",
    "-fflags",
    "+genpts",
    "-use_wallclock_as_timestamps",
    "1",
]
CAMERA_SEGMENT_DURATION = 5
# CAN-SKIP-UNTIL must be at least six target durations per the specs
HLS_SKIP_BOUNDARY_TARGET_DURATIONS = 6


# Environment variables
ENV_CUDA_SUPPORTED = "TNS_CUDA_SUPPORTED"
ENV_VAAPI_SUPPORTED = "TNS_VAAPI_SUPPORTED"
ENV_OPENCL_SUPPORTED = "TNS_OPENCL_SUPPORTED"
ENV_RASPBERRYPI3 = "TNS_RASPBERRYPI3"
ENV_RASPBERRYPI4 = "TNS_RASPBERRYPI4"
ENV_RASPBERRYPI5 = "TNS_RASPBERRYPI5"
ENV_JETSON_NANO = "TNS_JETSON_NANO"
ENV_FFMPEG_BACKEND = "TNS_FFMPEG_BACKEND"
ENV_PROFILE_MEMORY = "TNS_PROFILE_MEMORY"
ENV_LOG_FD = "TNS_LOG_FD"
ENV_LOG_MAX_BYTES = "TNS_LOG_MAX_BYTES"
ENV_LOG_BACKUP_COUNT = "TNS_LOG_BACKUP_COUNT"
ENV_DEV_WARNINGS = "TNS_DEV_WARNINGS"


ULIMIT_WARNING_THRESHOLD = 85


FONT = cv2.FONT_HERSHEY_SIMPLEX
FONT_SIZE = 0.6
FONT_THICKNESS = 1

MIN_LABEL_Y_POSITION = 10

TOPIC_STATIC_MJPEG_STREAMS = "static_mjepg_streams"

# TNS.data constants
LOADING: Final = "loading"
LOADED: Final = "loaded"
FAILED: Final = "failed"

# Signal constants
TNS_SIGNAL_SHUTDOWN: Final = "shutdown"
TNS_SIGNAL_LAST_WRITE: Final = "last_write"
TNS_SIGNAL_STOPPING: Final = "stopping"

# State constants
STATE_ON = "on"
STATE_OFF = "off"
STATE_UNKNOWN = "unknown"

# Event topic constants
EVENT_STATE_CHANGED = "state_changed"
EVENT_ENTITY_ADDED = "entity_added"
EVENT_DOMAIN_REGISTERED = "domain/registered/{domain}"
EVENT_DOMAIN_UNREGISTERED = "domain/unregistered/{domain}"
EVENT_DOMAIN_SETUP_STATUS = "domain/setup/{status}/{domain}/{identifier}"
EVENT_COMPONENT_SETUP_STATUS = "component/setup/{status}/{component}"

# Setup constants
COMPONENT_RETRY_INTERVAL = 10
COMPONENT_RETRY_INTERVAL_MAX = 300
DOMAIN_RETRY_INTERVAL = 10
DOMAIN_RETRY_INTERVAL_MAX = 300
SLOW_SETUP_WARNING = 20
SLOW_DEPENDENCY_WARNING = 60
LOGGING_COMPONENTS = {"logger"}
# Core components are always loaded even if they are not present in config
CORE_COMPONENTS = {"data_stream"}
# Default components are always loaded even if they are not present in config
DEFAULT_COMPONENTS = {"webserver", "storage"}
# Critical components are required for TNS to function properly
# If one of these components fail to load, TNS will activate safe mode
CRITICAL_COMPONENTS = LOGGING_COMPONENTS | CORE_COMPONENTS | DEFAULT_COMPONENTS


RESTART_EXIT_CODE = 100

# Database constants
INSERT: Final = "insert"
UPDATE: Final = "update"
DELETE: Final = "delete"
