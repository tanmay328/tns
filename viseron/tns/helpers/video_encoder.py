"""Find an H.264 encoder that this PC has and that may be shipped with TNS.

The usual software encoder of FFmpeg is under the GPL, so TNS never asks for it
(DECISION-028). It uses the graphics chip, then the encoder of Windows, then OpenH264.
"""

from __future__ import annotations

import functools
import glob
import itertools
import logging
import os
import subprocess as sp
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

import numpy as np

from tns.helpers.platform import is_windows

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

LOGGER = logging.getLogger(__name__)

# Some graphics chips refuse very small pictures
_TEST_WIDTH: Final = 320
_TEST_HEIGHT: Final = 240
_TEST_FRAMES: Final = 10
_TEST_TIMEOUT_SECONDS: Final = 15
_DARK: Final = 16
_BRIGHT: Final = 235
_MAX_ERROR: Final = 30


class NoVideoEncoderError(RuntimeError):
    """Raised when a video has to be converted, but this PC can not do that."""

    def __init__(self) -> None:
        super().__init__(
            "This PC has no H.264 encoder that TNS can use, so video can not be "
            "converted. Recordings can still be downloaded as Original"
        )


@dataclass(frozen=True)
class VideoEncoder:
    """An encoder of FFmpeg with settings for good pictures.

    ``filters`` come last in the filter chain and bring the pictures where the encoder
    wants them.
    """

    name: str
    quality: tuple[str, ...]
    filters: tuple[str, ...] = ("format=nv12",)
    device: tuple[str, ...] = ()
    # Lets a forced keyframe be one that a player can start at
    keyframes: tuple[str, ...] = ()

    @property
    def output_args(self) -> list[str]:
        """Return the arguments for a command that has filters of its own."""
        return [*self.device, "-c:v", self.name, *self.quality]

    @property
    def args(self) -> list[str]:
        """Return the arguments for a command without filters."""
        return ["-vf", ",".join(self.filters), *self.output_args]


def _candidates() -> Iterator[VideoEncoder]:
    """Return what is worth a try, the best first.

    The qualities were chosen to look the same as the earlier encoder did. Chips that
    reorder pictures put the first ones at a wrong time if the rate is not known.
    """
    idr = ("-forced_idr", "1")
    yield VideoEncoder(
        "h264_nvenc",
        ("-rc", "vbr", "-cq", "23", "-b:v", "0", "-bf", "0"),
        ("format=yuv420p",),
        keyframes=("-forced-idr", "1"),
    )
    yield VideoEncoder(
        "h264_qsv",
        ("-preset", "veryfast", "-global_quality", "23", "-bf", "0"),
        keyframes=idr,
    )
    if is_windows():
        yield VideoEncoder(
            "h264_amf",
            ("-rc", "cqp", "-qp_i", "23", "-qp_p", "23", "-bf", "0"),
            keyframes=idr,
        )
        # Its default settings give bad pictures
        yield VideoEncoder(
            "h264_mf", ("-rate_control", "quality", "-quality", "70")
        )
    else:
        for device in sorted(glob.glob("/dev/dri/renderD*")):
            yield VideoEncoder(
                "h264_vaapi",
                ("-qp", "23"),
                ("format=nv12", "hwupload"),
                ("-vaapi_device", device),
            )
    yield VideoEncoder(
        "libopenh264",
        ("-rc_mode", "off", "-qmin", "25", "-qmax", "25"),
        ("format=yuv420p",),
    )


def _run(command: list[str], data: bytes) -> bytes | None:
    try:
        result = sp.run(  # noqa: S603
            command,
            input=data,
            capture_output=True,
            timeout=_TEST_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, sp.SubprocessError) as error:
        LOGGER.debug("Could not try an encoder: %s", error)
        return None
    if result.returncode or not result.stdout:
        LOGGER.debug(
            "An encoder does not work: %s",
            result.stderr.decode("utf-8", errors="replace").strip()[-300:],
        )
        return None
    return result.stdout


def _works(ffmpeg: str, encoder: VideoEncoder) -> bool:
    """Encode a picture that is dark on the left, and look at what comes out.

    Drivers can fail without an error, so the exit code is not enough.
    """
    luma = np.full((_TEST_HEIGHT, _TEST_WIDTH), _DARK, np.uint8)
    luma[:, _TEST_WIDTH // 2 :] = _BRIGHT
    frame = luma.tobytes() + b"\x80" * (_TEST_WIDTH * _TEST_HEIGHT // 2)
    quiet = [ffmpeg, "-hide_banner", "-loglevel", "error"]
    video = _run(
        [
            *quiet,
            *("-f", "rawvideo", "-pix_fmt", "yuv420p", "-r", "10"),
            *("-s", f"{_TEST_WIDTH}x{_TEST_HEIGHT}", "-i", "pipe:0"),
            *encoder.args,
            *("-f", "h264", "pipe:1"),
        ],
        frame * _TEST_FRAMES,
    )
    if video is None:
        return False
    # One plane of the picture is enough, and never converted on the way
    shown = _run(
        [
            *quiet,
            *("-f", "h264", "-i", "pipe:0", "-vf", "format=yuv420p"),
            *("-f", "rawvideo", "pipe:1"),
        ],
        video,
    )
    if shown is None or len(shown) != len(frame) * _TEST_FRAMES:
        return False
    last = np.frombuffer(shown[-len(frame) :], np.uint8)[: luma.size]
    error = np.abs(last.reshape(luma.shape).astype(int) - luma).mean()
    return bool(error < _MAX_ERROR)


class _Encoders:
    """The encoders that work with one FFmpeg. Each is tried once, when it is needed."""

    def __init__(self, ffmpeg: str) -> None:
        self._ffmpeg = ffmpeg
        self._left = _candidates()
        self._found: list[VideoEncoder] = []
        self._lock = threading.Lock()

    def get(self, index: int) -> VideoEncoder | None:
        with self._lock:
            while len(self._found) <= index:
                encoder = next(self._left, None)
                if encoder is None:
                    return None
                if _works(self._ffmpeg, encoder):
                    LOGGER.info("Video can be converted with %s", encoder.name)
                    self._found.append(encoder)
            return self._found[index]


@functools.lru_cache(maxsize=4)
def _encoders(ffmpeg: str, _changed: float) -> _Encoders:
    return _Encoders(ffmpeg)


def h264_encoder(ffmpeg: str, index: int = 0) -> VideoEncoder | None:
    """Return the best encoder, or with ``index`` 1 the next one. None if there is none.

    The first call takes up to some seconds, so never call this on the event loop.
    """
    try:
        changed = os.path.getmtime(ffmpeg)
    except OSError:
        changed = 0.0
    return _encoders(ffmpeg, changed).get(index)


def encode(ffmpeg: str, run: Callable[[VideoEncoder], bool]) -> bool:
    """Convert a video, with the next encoder if a better one fails with it.

    Raises:
        NoVideoEncoderError: If this PC can not encode at all.
    """
    for index in itertools.count():
        encoder = h264_encoder(ffmpeg, index)
        if encoder is None:
            if index == 0:
                raise NoVideoEncoderError
            return False
        if run(encoder):
            return True
        LOGGER.warning("A video could not be converted with %s", encoder.name)
    return False
