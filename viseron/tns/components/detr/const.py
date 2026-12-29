"""Constants for the free AI models."""

from typing import Final

COMPONENT: Final = "detr"

CONFIG_OBJECT_DETECTOR: Final = "object_detector"
CONFIG_MODEL_PATH: Final = "model_path"
CONFIG_MIN_CONFIDENCE: Final = "min_confidence"
CONFIG_DEVICE: Final = "device"
CONFIG_CPU_THREADS: Final = "cpu_threads"

DEFAULT_MIN_CONFIDENCE: Final = 0.25
DEFAULT_DEVICE: Final = None
DEFAULT_CPU_THREADS: Final = "auto"

DESC_COMPONENT: Final = "Object detection with free AI models."
DESC_OBJECT_DETECTOR: Final = "Object detector domain config."
DESC_MODEL_PATH: Final = "Which model is used, the same for all cameras."
DESC_MIN_CONFIDENCE: Final = (
    "Minimum confidence to consider a detection, before it is filtered by the values "
    "in <code>labels</code>. It means the same for every model."
)
DESC_DEVICE: Final = (
    "What the AI runs on, such as <code>cpu</code>, <code>openvino</code>, "
    "<code>cuda:0</code> or <code>dml:0</code>. The best one if left out."
)
DESC_CPU_THREADS: Final = (
    "How many threads the AI may use if it runs on the processor. <code>auto</code> "
    "leaves enough for live view and recording."
)
