"""Tests for the search for an H.264 encoder."""

from __future__ import annotations

import subprocess as sp
from typing import TYPE_CHECKING

import pytest

from tns.helpers import video_encoder
from tns.helpers.platform import find_ffmpeg_binary
from tns.helpers.video_encoder import (
    NoVideoEncoderError,
    VideoEncoder,
    encode,
    h264_encoder,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

FFMPEG = find_ffmpeg_binary() or "ffmpeg"


@pytest.fixture(autouse=True)
def fresh_search() -> Iterator[None]:
    """Forget what earlier tests found."""
    video_encoder._encoders.cache_clear()
    yield
    video_encoder._encoders.cache_clear()


@pytest.fixture
def working(monkeypatch: pytest.MonkeyPatch) -> tuple[set[str], list[str]]:
    """Choose which encoders work, and see which were tried."""
    names: set[str] = set()
    tried: list[str] = []

    def works(_ffmpeg: str, encoder: VideoEncoder) -> bool:
        tried.append(encoder.name)
        return encoder.name in names

    monkeypatch.setattr(video_encoder, "_works", works)
    return names, tried


def _candidate_names() -> list[str]:
    return [encoder.name for encoder in video_encoder._candidates()]


def test_never_a_gpl_encoder() -> None:
    """The names of the GPL encoders are not among those that are tried."""
    assert not {"libx264", "libx265", "h264"} & set(_candidate_names())


def test_no_encoder(working: tuple[set[str], list[str]]) -> None:
    """A PC that can not encode says so, and nothing is run."""
    ran: list[str] = []
    assert h264_encoder("ffmpeg") is None
    with pytest.raises(NoVideoEncoderError, match="downloaded as Original"):
        encode("ffmpeg", lambda encoder: bool(ran.append(encoder.name)))
    assert not ran
    # Every one was tried once, not again with each video
    assert working[1] == _candidate_names()


def test_one_encoder(working: tuple[set[str], list[str]]) -> None:
    """The only one is used, and a video it can not convert is a failure."""
    names, _tried = working
    names.add("libopenh264")
    ran: list[str] = []
    assert encode("ffmpeg", lambda encoder: ran.append(encoder.name) is None)
    assert not encode("ffmpeg", lambda encoder: bool(ran.append(encoder.name)))
    assert ran == ["libopenh264", "libopenh264"]


def test_the_next_encoder_takes_over(working: tuple[set[str], list[str]]) -> None:
    """One that fails with a video is followed by the next one, until none is left."""
    names, tried = working
    names.update({"h264_nvenc", "h264_qsv", "libopenh264"})
    ran: list[str] = []

    def run(encoder: VideoEncoder) -> bool:
        ran.append(encoder.name)
        return encoder.name == "h264_qsv"

    assert encode("ffmpeg", run)
    assert ran == ["h264_nvenc", "h264_qsv"]
    # The rest is not tried as long as nobody needs it
    assert tried == ["h264_nvenc", "h264_qsv"]
    ran.clear()
    assert not encode("ffmpeg", lambda encoder: bool(ran.append(encoder.name)))
    assert ran == ["h264_nvenc", "h264_qsv", "libopenh264"]


def test_another_ffmpeg_is_searched_again(
    working: tuple[set[str], list[str]],
) -> None:
    """What one FFmpeg can do says nothing about another."""
    working[0].add("h264_nvenc")
    h264_encoder("ffmpeg")
    h264_encoder("ffmpeg")
    h264_encoder("other")
    assert working[1] == ["h264_nvenc", "h264_nvenc"]


@pytest.mark.parametrize("answer", ["error", "timeout", "nothing", "wrong picture"])
def test_a_driver_that_fails(monkeypatch: pytest.MonkeyPatch, answer: str) -> None:
    """Drivers can fail with an error, hang, or give a wrong picture without one."""
    size = 320 * 240 * 3 // 2 * 10

    def run(command: list[str], **_kwargs: object) -> sp.CompletedProcess[bytes]:
        if answer == "timeout":
            raise sp.TimeoutExpired(command, 1)
        code = int(answer == "error")
        output = b"" if answer in ("error", "nothing") else b"\x50" * size
        return sp.CompletedProcess(command, code, output, b"no such device")

    monkeypatch.setattr(video_encoder.sp, "run", run)
    assert h264_encoder("ffmpeg") is None


def test_this_pc_encodes_a_real_video(tmp_path) -> None:
    """With the FFmpeg of this PC, a converted video has all its pictures."""
    if h264_encoder(FFMPEG) is None:
        pytest.skip("This PC has no H.264 encoder")
    path = str(tmp_path / "out.mp4")

    def run(encoder: VideoEncoder) -> bool:
        command = [FFMPEG, "-v", "error", "-f", "lavfi"]
        command += ["-i", "testsrc2=s=704x576:r=10:d=3", *encoder.args, "-y", path]
        return sp.run(command, check=False).returncode == 0

    assert encode(FFMPEG, run)
    checked = sp.run(
        [FFMPEG, "-v", "info", "-i", path, "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "frame=   30" in checked.stderr
    assert "Video: h264" in checked.stderr
