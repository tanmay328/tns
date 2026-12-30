"""Join recorded files into one.

Pieces are copied one after the other, as long as the recorder was not restarted in
between and did not change its format.

- With every start, the clock of the recorder begins at zero again. FFmpeg marks frames
  that go back in time, and players do not show them. So every run is joined on its own.
- One file can not hold two formats: whatever does not fit its header gets lost or
  damaged. The format changes when the recording switches between main and sub stream,
  and when the settings of the camera or of its recording are changed. Such files are
  encoded in the size of the largest picture, so nothing of the better one is lost.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess as sp
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol, TypeAlias, TypeVar

from tns.const import CAMERA_SEGMENT_DURATION
from tns.domains.camera.mp4_fmp4 import (
    is_damaged,
    read_init_segment,
    read_piece_clock,
    read_track_formats,
)
from tns.helpers.ffmpeg_progress import run_ffmpeg
from tns.helpers.platform import find_ffmpeg_binary, find_ffprobe_binary
from tns.helpers.video_encoder import NoVideoEncoderError, encode

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

    from tns.helpers.video_encoder import VideoEncoder

LOGGER = logging.getLogger(__name__)

_PROBE_TIMEOUT_SECONDS: Final = 15
_MIN_TIMEOUT_SECONDS: Final = 600
# Encoding is allowed to take this many times as long as the video plays.
_TIMEOUT_PER_SECOND: Final = 3
# A longer pause is not filled with a picture that stands still.
_MAX_PAUSE_SECONDS: Final = 10
# FFmpeg would cut out longer pauses, and move sound and picture against each other.
_KEEP_PAUSES: Final = ("-dts_delta_threshold", "1000000")
_AUDIO_RATE: Final = 48000
# Parts with different frame rates have none together. Then an encoder takes the step of
# the times for the rate, and chips refuse more than about 200 pictures per second
_TIME_STEP: Final = ("-enc_time_base", "1:150")
_DEFAULT_OUTPUT_ARGS: Final = ("-movflags", "+faststart", "-f", "mp4")
_COPY_VIDEO: Final = ("-c:v", "copy")


class _File(Protocol):
    path: str


_FileT = TypeVar("_FileT", bound=_File)
# Path and seconds of a file. The seconds are missing if nobody knows them.
Piece: TypeAlias = "tuple[str, float | None]"


def _run_ffmpeg(
    command: Sequence[str],
    output_path: str,
    *,
    stdin: str | None = None,
    timeout: float = _MIN_TIMEOUT_SECONDS,
) -> str | None:
    """Run FFmpeg and return what went wrong. Nothing is left behind in that case."""
    try:
        text = None if stdin is None else stdin.encode("utf-8")
        result = run_ffmpeg(command, output_path, stdin=text, timeout=timeout)
        if result is None:
            result = sp.run(  # noqa: S603
                command, input=text, capture_output=True, timeout=timeout, check=False
            )
        result.check_returncode()
        if os.path.getsize(output_path):
            return None
        error = "The new file is empty"
    except sp.CalledProcessError as err:
        output = (err.stderr or b"").decode("utf-8", errors="replace").strip()
        error = output[-500:] or str(err)
    except (OSError, sp.SubprocessError) as err:
        error = str(err)
    try:
        os.remove(output_path)
    except OSError:
        pass
    return error


def split_by_format(files: Iterable[_FileT]) -> list[list[_FileT]]:
    """Group neighbouring files that fit into one file. The order stays the same.

    Damaged files are left out, because FFmpeg drops all that comes after them.
    """
    groups: list[list[_FileT]] = []
    last_format = None
    for file in files:
        if is_damaged(file.path):
            LOGGER.warning("%s is damaged and left out", file.path)
            continue
        file_format = read_track_formats(file.path)
        # A file that can not be read is not a reason to encode all the others
        if groups and (file_format is None or last_format in (None, file_format)):
            groups[-1].append(file)
        else:
            groups.append([file])
        last_format = file_format or last_format
    return groups


def split_into_runs(pieces: Iterable[_FileT]) -> list[list[_FileT]]:
    """Group neighbouring pieces that ``join_pieces`` can join."""
    runs: list[list[_FileT]] = []
    for group in split_by_format(pieces):
        previous = None
        for index, piece in enumerate(group):
            clock = read_piece_clock(piece.path)
            if clock is None or previous is None:
                goes_on = clock is previous
            else:
                goes_on = 0 < clock.first - previous.last <= _MAX_PAUSE_SECONDS
            if index and goes_on:
                runs[-1].append(piece)
            else:
                runs.append([piece])
            previous = clock
    return runs


@contextmanager
def _init_file_of(piece: str, folder: str) -> Iterator[str | None]:
    """Provide the header of a piece as a file, None if the piece has none.

    ``folder`` must not be one that is searched for recordings.
    """
    header = read_init_segment(piece)
    if header is None:
        yield None
        return
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"tns_init_{uuid.uuid4().hex}.mp4")
    try:
        with open(path, "wb") as init_file:
            init_file.write(header)
        yield path
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def join_pieces(
    pieces: Sequence[Piece],
    output_path: str,
    *,
    temp_dir: str,
    init_path: str | None = None,
    video_args: Sequence[str] = _COPY_VIDEO,
    audio_codecs: Sequence[str] = ("copy",),
    output_args: Sequence[str] = _DEFAULT_OUTPUT_ARGS,
) -> bool:
    """Join the pieces of one run of the recorder and return if that worked.

    Every frame stays at its place, also after a pause.

    Args:
        pieces: The pieces, as ``split_into_runs`` groups them.
        output_path: File to write.
        temp_dir: Folder for a temporary file.
        init_path: Header for pieces that do not have their own.
        video_args: Video encoder and its options.
        audio_codecs: Audio encoders, the next one is tried if one does not work.
        output_args: Options for the type of the file.
    """
    with _init_file_of(pieces[0][0], temp_dir) as own_init:
        header = own_init or init_path
        if header is None:
            return False
        lines = ["#EXTM3U", "#EXT-X-VERSION:7", f'#EXT-X-MAP:URI="{_file_url(header)}"']
        for path, seconds in pieces:
            lines.append(f"#EXTINF:{seconds or CAMERA_SEGMENT_DURATION},")
            lines.append(_file_url(path))
        lines.append("#EXT-X-ENDLIST\n")
        error = None
        for audio_codec in audio_codecs:
            command = [
                find_ffmpeg_binary() or "ffmpeg",
                *("-hide_banner", "-loglevel", "error", *_KEEP_PAUSES),
                *("-f", "hls", "-protocol_whitelist", "file,pipe,fd", "-i", "-"),
                *(*video_args, "-c:a", audio_codec, *output_args),
                *("-y", output_path),
            ]
            error = _run_ffmpeg(command, output_path, stdin="\n".join(lines))
            if error is None:
                return True
    LOGGER.warning("Could not join %d pieces: %s", len(pieces), error)
    return False


def _file_url(path: str) -> str:
    """Return a path for a playlist. FFmpeg does not find it with backslashes."""
    return "file:" + path.replace("\\", "/")


def concat_list(files: Iterable[Piece]) -> str:
    """Return the input for the concat demuxer of FFmpeg.

    A piece carries the time since its recorder was started. FFmpeg would take that for
    its length, and the picture would freeze for so long after each piece. Files that
    are already joined know their length better than the database does.
    """
    lines = []
    for path, seconds in files:
        escaped = path.replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{escaped}'\n")
        if read_init_segment(path) is not None:
            lines.append(f"duration {seconds or CAMERA_SEGMENT_DURATION:.6f}\n")
    return "".join(lines)


@dataclass(frozen=True)
class _Part:
    path: str
    width: int
    height: int
    seconds: float
    has_audio: bool
    picture_seconds: float


def _picture_seconds(rate: str | None) -> float:
    """Return how long a picture is shown, by a rate like ``25/1``."""
    pictures, _, seconds = (rate or "").partition("/")
    try:
        return min(1.0, int(seconds) / int(pictures))
    except (ValueError, ZeroDivisionError):
        return 1 / 25


def _probe(path: str) -> _Part:
    """Read what the joined video depends on. Raises ValueError without a picture."""
    result = sp.run(  # noqa: S603
        [
            find_ffprobe_binary() or "ffprobe",
            *("-v", "error"),
            *(
                "-show_entries",
                "stream=codec_type,width,height,avg_frame_rate:format=duration",
            ),
            *("-of", "json"),
            path,
        ],
        capture_output=True,
        timeout=_PROBE_TIMEOUT_SECONDS,
        check=True,
    )
    probed = json.loads(result.stdout)
    streams = probed.get("streams", [])
    for stream in streams:
        if stream.get("codec_type") == "video":
            return _Part(
                path,
                int(stream["width"]),
                int(stream["height"]),
                float(probed["format"]["duration"]),
                any(other.get("codec_type") == "audio" for other in streams),
                _picture_seconds(stream.get("avg_frame_rate")),
            )
    raise ValueError(f"No video in {path}")


def _filter_graph(parts: Sequence[_Part]) -> tuple[str, bool]:
    """Return the FFmpeg filter that joins the parts, and if the result has sound.

    It ends in ``[joined]`` and ``[a]``. The picture is stretched to the size of the largest part. Many cameras squeeze a
    wide picture into a narrow sub stream, and both streams show the same view.
    """
    largest = max(parts, key=lambda part: part.width * part.height)
    # Encoders only accept even sizes
    size = f"{largest.width // 2 * 2}:{largest.height // 2 * 2}"
    has_audio = any(part.has_audio for part in parts)
    chains: list[str] = []
    inputs = ""
    for index, part in enumerate(parts):
        chains.append(f"[{index}:v:0]scale={size},setsar=1,format=yuv420p[v{index}]")
        inputs += f"[v{index}]"
        if not has_audio:
            continue
        source = (
            f"[{index}:a:0]aresample={_AUDIO_RATE},"
            if part.has_audio
            else f"anullsrc=r={_AUDIO_RATE}:cl=mono:d={part.seconds:.3f},"
        )
        chains.append(
            f"{source}aformat=sample_fmts=fltp:channel_layouts=mono[a{index}]"
        )
        inputs += f"[a{index}]"
    outputs = "[joined][a]" if has_audio else "[joined]"
    chains.append(f"{inputs}concat=n={len(parts)}:v=1:a={int(has_audio)}{outputs}")
    return ";".join(chains), has_audio


def join_in_one_size(
    paths: Sequence[str],
    output_path: str,
    *,
    output_args: Sequence[str] = _DEFAULT_OUTPUT_ARGS,
) -> bool:
    """Convert videos one after the other into one H.264 file, return if that worked."""
    try:
        parts = [_probe(path) for path in paths]
        graph, has_audio = _filter_graph(parts)
    except (OSError, ValueError, KeyError, sp.SubprocessError) as err:
        LOGGER.warning("Could not join recordings of different formats: %s", err)
        return False
    ffmpeg = find_ffmpeg_binary() or "ffmpeg"
    seconds = sum(part.seconds for part in parts)
    length = parts[-1].picture_seconds

    def run(encoder: VideoEncoder) -> bool:
        command = [
            ffmpeg,
            *("-hide_banner", "-nostdin", "-loglevel", "error"),
            *(arg for part in parts for arg in ("-i", part.path)),
            *("-filter_complex", f"{graph};[joined]{','.join(encoder.filters)}[v]"),
            *("-map", "[v]"),
            *(("-map", "[a]", "-c:a", "aac") if has_audio else ()),
            *encoder.output_args,
            *_TIME_STEP,
            # Some encoders give the last picture no length, and players skip it then
            *("-bsf:v", f"setts=duration=max(DURATION\\,{length:.6f}/TB)"),
            *output_args,
            *("-y", output_path),
        ]
        error = _run_ffmpeg(
            command,
            output_path,
            timeout=max(_MIN_TIMEOUT_SECONDS, seconds * _TIMEOUT_PER_SECOND),
        )
        if error is not None:
            LOGGER.warning("Could not join recordings of different formats: %s", error)
        return error is None

    try:
        return encode(ffmpeg, run)
    except NoVideoEncoderError as err:
        LOGGER.warning("Could not join recordings of different formats: %s", err)
        return False
