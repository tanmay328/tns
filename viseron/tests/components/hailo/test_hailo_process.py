"""Tests for tns.components.hailo.hailo_process."""

from __future__ import annotations

import pytest

# The Hailo SDK is an optional accelerator package, installed only where a Hailo
# device is used (and in CI), so skip instead of failing collection without it.
pytest.importorskip("hailo_platform")

# pylint: disable=wrong-import-position
from tns.components import hailo  # noqa: E402
from tns.components.hailo.hailo_process import Hailo8Work  # noqa: E402
from tns.helpers.child_process_context import get_child_process_context  # noqa: E402

from tests.common import pickle_for_child_process  # noqa: E402


def _work() -> Hailo8Work:
    mp_context = get_child_process_context()
    return Hailo8Work(
        "/model.hef",
        multi_process_service=True,
        initialization_done=mp_context.Event(),
        initialization_error=mp_context.Event(),
    )


def test_work_is_picklable() -> None:
    """The work crosses a forkserver boundary, so it must pickle.

    The Hailo device can't be pickled, so it must not be opened until the work is
    initialized inside the child process.
    """
    restored = pickle_for_child_process(_work())
    assert restored._model_path == "/model.hef"


def test_logger_names_belong_to_the_hailo_component() -> None:
    """Log levels configured for the hailo component must reach the child."""
    for logger_name in _work().logger_names:
        assert logger_name.startswith(f"{hailo.__name__}.")
