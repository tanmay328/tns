"""Class to interact with an FFmpeg stream."""

from __future__ import annotations

import json
import logging
import os
import subprocess as sp
import threading
import time
from dataclasses import dataclass
from functools import cache
from time import sleep
from typing import TYPE_CHECKING, Any

from tns.components.go2rtc.const import COMPONENT as GO2RTC_COMPONENT
from tns.const import (
    CAMERA_SEGMENT_DURATION,
    ENV_CUDA_SUPPORTED,
    ENV_FFMPEG_BACKEND,
    ENV_JETSON_NANO,
    ENV_RASPBERRYPI3,
    ENV_RASPBERRYPI4,
)
from tns.domains.camera.const import DEFAULT_OUTPUT_FPS
from tns.exceptions import (
    DeviceUnreachable,
    FFprobeError,
    FFprobeTimeout,
    StreamInformationError,
)
from tns.helpers import escape_string
from tns.helpers.go2rtc_streams import CAMERA_SILENCE_SECONDS, make_substream_id
from tns.helpers.logs import LogPipe, UnhelpfullLogFilter
from tns.helpers.platform import (
    find_ffmpeg_binary,
    find_ffprobe_binary,
    is_container,
    is_windows,
)
from tns.helpers.recording_files import (
    SUB_STREAM_SUFFIX,
    init_filename,
    playlist_filename,
)
from tns.helpers.camera_sources import load_camera_sources
from tns.helpers.device_reachability import (
    ASK_AGAIN_AFTER,
    SILENT_RETRY_AFTER,
    Device,
    get_device,
)
from tns.helpers.old_recording_formats import (
    OLD_FORMAT_CODECS,
    strip_old_format_args,
)
from tns.helpers.rtsp_throttle import acquire_host_slot, extract_rtsp_host
from tns.helpers.validators import UNDEFINED
from tns.helpers.video_encoder import VideoEncoder, h264_encoder
from tns.watchdog.subprocess_watchdog import RestartablePopen

from .const import (
    ANALYSIS_STREAM_MAIN,
    CONFIG_ANALYSIS_STREAM,
    DEFAULT_ANALYSIS_STREAM,
    CAMERA_INPUT_ARGS,
    CONFIG_AUDIO_CODEC,
    CONFIG_CODEC,
    CONFIG_FFMPEG_LOGLEVEL,
    CONFIG_FFMPEG_RECOVERABLE_ERRORS,
    CONFIG_FFPROBE_LOGLEVEL,
    CONFIG_FPS,
    CONFIG_GLOBAL_ARGS,
    CONFIG_HEIGHT,
    CONFIG_HOST,
    CONFIG_HWACCEL_ARGS,
    CONFIG_INPUT_ARGS,
    CONFIG_PASSWORD,
    CONFIG_PATH,
    CONFIG_PIX_FMT,
    CONFIG_PORT,
    CONFIG_PROTOCOL,
    CONFIG_RAW_COMMAND,
    CONFIG_RECORD_ONLY,
    CONFIG_RECORDER,
    CONFIG_RECORDER_AUDIO_CODEC,
    CONFIG_RECORDER_AUDIO_FILTERS,
    CONFIG_RECORDER_CODEC,
    CONFIG_RECORDER_OUPTUT_ARGS,
    CONFIG_RECORDER_TIMESTAMPS,
    CONFIG_RECORDER_VIDEO_FILTERS,
    CONFIG_RTSP_TRANSPORT,
    CONFIG_SKIP_NON_KEYFRAMES,
    CONFIG_STREAM_FORMAT,
    CONFIG_SUBSTREAM,
    CONFIG_USERNAME,
    CONFIG_VIDEO_FILTERS,
    CONFIG_WIDTH,
    DEFAULT_AUDIO_CODEC,
    DEFAULT_CODEC,
    DEFAULT_FFMPEG_RECOVERABLE_ERRORS,
    DEFAULT_RECORDER_AUDIO_CODEC,
    DEFAULT_RECORDER_TIMESTAMPS,
    DEFAULT_SKIP_NON_KEYFRAMES,
    ENV_FFMPEG_PATH,
    ENV_HWACCEL_BACKEND,
    FFMPEG_BACKEND_JETSON_ORIN_R39,
    FFMPEG_LOGLEVELS,
    FFPROBE_LOGLEVELS,
    FFPROBE_TIMEOUT,
    HWACCEL_CUDA_DECODER_CODEC_MAP,
    HWACCEL_JETSON_NANO_DECODER_CODEC_MAP,
    HWACCEL_JETSON_ORIN_R39_DECODER_CODEC_MAP,
    HWACCEL_RPI3_DECODER_CODEC_MAP,
    HWACCEL_RPI4_DECODER_CODEC_MAP,
    ORIN_RAWVIDEO_OUTPUT,
    RECORDER_TIMESTAMPS_ARRIVAL,
    STREAM_FORMAT_MAP,
)
from .hwaccel_probe import HwaccelResolution, resolve_effective_hwaccel
from .pipe import FFmpegPipe

_AUTO_NOKEY_MAX_OUTPUT_FPS = 1.5
# Looking for motion needs no detail
_MOTION_WIDTH_THRESHOLD = 1280
_MOTION_WIDTH = 640
# What detection sees is also the picture that is saved
_AI_WIDTH = 1920
# Frame spacing in copied recordings, see Stream.timestamp_smoothing_args().
_SMOOTHING_GAIN = 0.03
_SMOOTHING_MAX_GAP = 4
# Cameras may send fewer frames than they claim. Up to this many seconds per frame, the
# recording still follows them instead of running ahead and jumping back in line.
_SMOOTHING_SLOWEST = 0.1
# Without a rate from the camera, FFprobe guesses it from the shortest step between two
# frames. An uneven camera with 20 frames per second gets 100 that way.
_MAX_BELIEVABLE_FPS = 60
_USUAL_FPS = 25
# FFmpeg starts with what it received while it analysed the stream, so the clock of the
# camera may run this far ahead of the PC.
_CAMERA_CLOCK_LEAD_SECONDS = 3
# The times inside converted recordings count from here
_RECORDING_EPOCH = int(time.time())
# Longer than go2rtc waits for the camera. It would connect again, and the recorder
# would lose more by starting again as well.
_RESTREAM_SILENCE_SECONDS = CAMERA_SILENCE_SECONDS + 5
# Second input for recordings that need a silent track.
_SILENCE = ["-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=16000"]
_FFMPEG_CAPABILITY_TIMEOUT = 10
# Copied into the recording, because browsers play them. A part of the name is enough,
# so the name of a decoder is known as well
_COPIED_CODECS = ("264", "265", "hevc", "av1", "dav1d", "vp9")
# go2rtc leaves this video out without a word, and passes only the sound on
_NOT_RESTREAMED = ("mpeg4", "mp4v")
# A recorder that ends sooner than this did not work
_SHORT_RUN_SECONDS = 10
# So often in a row, although the camera answers, and the next encoder is tried
_SHORT_RUNS_BEFORE_NEXT_ENCODER = 2
_HARDWARE_DECODER_SUFFIXES = (
    "_cuvid",
    "_qsv",
    "_v4l2m2m",
    "_nvv4l2dec",
    "_mmal",
)

if TYPE_CHECKING:
    from tns import TNS
    from tns.components.ffmpeg.camera import Camera


@dataclass
class StreamInformation:
    """Stream information class."""

    width: int
    height: int
    fps: int
    codec: str
    audio_codec: str | None
    url: str
    config: dict[str, Any]


@cache
def ffmpeg_supports_setts(ffmpeg_path: str) -> bool:
    """Return True when this FFmpeg can rewrite timestamps while copying (4.4+)."""
    try:
        result = sp.run(
            [ffmpeg_path, "-hide_banner", "-bsfs"],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=_FFMPEG_CAPABILITY_TIMEOUT,
        )
    except (OSError, sp.SubprocessError):
        return False
    return "setts" in result.stdout.split()


def _ffmpeg_help(ffmpeg_path: str, topic: str) -> str:
    try:
        return sp.run(
            [ffmpeg_path, "-hide_banner", "-h", topic],
            stdout=sp.PIPE,
            stderr=sp.STDOUT,
            text=True,
            errors="replace",
            check=False,
            timeout=_FFMPEG_CAPABILITY_TIMEOUT,
        ).stdout
    except (OSError, sp.SubprocessError):
        return ""


@cache
def ffmpeg_knows_arrival_times(ffmpeg_path: str) -> bool:
    """Return True when converted recordings can keep the time of each frame (5.1+)."""
    return "-hls_segment_options" in _ffmpeg_help(
        ffmpeg_path, "muxer=hls"
    ) and "-fps_mode" in _ffmpeg_help(ffmpeg_path, "long")


def _even(length: float) -> int:
    """Return a length that YUV pictures can have."""
    return max(2, round(length / 2) * 2)


def _camera_clock(ts: str, previous_in: str, previous_out: str) -> str:
    """Return an FFmpeg expression that keeps the spacing of the camera.

    Steps that can not be true are replaced: a picture can not come from the future, and
    a camera that connects again counts from another number. Then the time that really
    passed is used. Register 0 holds the start, 1 the time since then, 2 the step, and 3
    how far the frames that were not late are ahead of 1.
    """
    lead = f"{_CAMERA_CLOCK_LEAD_SECONDS}/TB"
    expression = (
        f"if(eq(N,0),st(0,time(0)-{ts}*TB)*0+{ts},"
        f"st(1,(floor(time(0)*50)/50-ld(0))/TB);st(2,{ts}-{previous_in});"
        f"if(between(ld(2),-1/TB,0),{previous_out}+1,"
        f"if(gt(ld(2),0)*lte({previous_out}+ld(2),ld(1)+{lead}),"
        f"st(3,max(ld(3),{previous_out}+ld(2)-ld(1)))*0+{previous_out}+ld(2),"
        f"max({previous_out}+1,ld(1)+ld(3)))))"
    )
    return expression.replace(",", "\\,").replace(";", "\\;")


def _smoothing(fps: float, ts: str, previous_out: str) -> str:
    """Return an FFmpeg expression that spreads bunched frames evenly."""
    frame = f"(1/({fps}*TB))"
    step = (
        f"{frame}+clip(({ts}-{previous_out}-{frame})*{_SMOOTHING_GAIN}"
        f",-0.75*{frame},max(1.5*{frame},{_SMOOTHING_SLOWEST}/TB-{frame}))"
    )
    expression = (
        f"if(eq(N,0),{ts},if(gt(abs({ts}-{previous_out}),{_SMOOTHING_MAX_GAP}/TB)"
        f",max({ts},{previous_out}+1),{previous_out}+max(1,{step})))"
    )
    return expression.replace(",", "\\,")


@cache
def ffmpeg_lacks_encoder(ffmpeg_path: str, name: str) -> bool:
    """Return True if FFmpeg says that it does not know an encoder."""
    return "is not recognized" in _ffmpeg_help(ffmpeg_path, f"encoder={name}")


@cache
def validate_jetson_orin_r39_ffmpeg(ffmpeg_path: str) -> None:
    """Check the selected FFmpeg for NVIDIA decoders with NV12 output."""
    commands = [
        [ffmpeg_path, "-hide_banner", "-decoders"],
        [ffmpeg_path, "-hide_banner", "-h", "decoder=h264_nvv4l2dec"],
        [ffmpeg_path, "-hide_banner", "-h", "decoder=hevc_nvv4l2dec"],
    ]
    outputs = []
    for command in commands:
        try:
            result = sp.run(
                command, capture_output=True, check=False, text=True, timeout=10
            )
        except (OSError, sp.TimeoutExpired) as error:
            raise RuntimeError(
                "Unable to validate the jetson_orin_r39 FFmpeg backend"
            ) from error
        if result.returncode:
            raise RuntimeError(
                "jetson_orin_r39 FFmpeg capability check exited with "
                f"{result.returncode}: {' '.join(command)}"
            )
        outputs.append(result.stdout + result.stderr)

    for decoder in ("h264_nvv4l2dec", "hevc_nvv4l2dec"):
        if decoder not in outputs[0].split():
            raise RuntimeError(f"jetson_orin_r39 FFmpeg is missing {decoder}")
    for decoder, output in zip(
        ("h264_nvv4l2dec", "hevc_nvv4l2dec"), outputs[1:], strict=True
    ):
        if "Supported pixel formats:" not in output or "nv12" not in output:
            raise RuntimeError(
                f"jetson_orin_r39 FFmpeg decoder lacks NV12 output: {decoder}"
            )


class Stream:
    """Represents a stream of frames from a camera."""

    # Takes effect when the recorder is started the next time
    records_sub_stream = False
    # The clock of the camera proved useless
    gave_up_camera_times = False
    # Detection looks at the main stream although there is a sub stream
    analyses_main = False
    # Which of the encoders of this PC the recorder uses, if it has to convert
    _encoder_index = 0
    _short_runs = 0
    _warned_about: str | None = None

    def __init__(
        self,
        config: dict[str, Any],
        camera: Camera,
        camera_identifier: str,
        attempt: int = 1,
        lazy_probe: bool = False,
        vis: TNS | None = None,
    ) -> None:
        self._logger = logging.getLogger(__name__ + "." + camera_identifier)
        self._logger.addFilter(
            UnhelpfullLogFilter(
                list(  # Remove duplicates
                    set(config[CONFIG_FFMPEG_RECOVERABLE_ERRORS])
                    | set(DEFAULT_FFMPEG_RECOVERABLE_ERRORS)
                )
            )
        )
        self._config = config
        self._camera_identifier = camera_identifier

        self._camera: Camera = camera
        self._vis: TNS | None = vis

        self._ffmpeg_pipe: FFmpegPipe | None = None
        self._ffmpeg_backend = os.getenv(ENV_FFMPEG_BACKEND)
        if self._ffmpeg_backend == FFMPEG_BACKEND_JETSON_ORIN_R39:
            ffmpeg_path = os.getenv(ENV_FFMPEG_PATH)
            if not ffmpeg_path:
                raise RuntimeError("TNS_FFMPEG_PATH is required for jetson_orin_r39")
            validate_jetson_orin_r39_ffmpeg(ffmpeg_path)
        elif self._ffmpeg_backend:
            raise RuntimeError(f"Unsupported FFmpeg backend: {self._ffmpeg_backend}")
        self._ffprobe = FFprobe(config, camera_identifier, attempt)
        self._probe_lock = threading.Lock()
        self._probed = not lazy_probe
        self._output_fps_overridden = False

        if lazy_probe:
            self._mainstream = self._build_placeholder_stream_info(config)
            self._substream = (
                self._build_placeholder_stream_info(config[CONFIG_SUBSTREAM])
                if config.get(CONFIG_SUBSTREAM)
                else None
            )
        else:
            self._mainstream = self.get_stream_information(config)
            self._substream = None
            if config.get(CONFIG_SUBSTREAM):
                self._substream = self.get_stream_information(config[CONFIG_SUBSTREAM])

        self._output_fps = self.fps
        self._update_stream_geometry()

        self._ffmpeg_binary = self.resolve_ffmpeg_executable()
        self.create_symlink(self.alias)
        self.create_symlink(self.segments_alias)

    def _build_placeholder_stream_info(
        self, stream_config: dict[str, Any]
    ) -> StreamInformation:
        """Build fallback StreamInformation from config without invoking FFprobe."""
        width = int(stream_config.get(CONFIG_WIDTH) or 1920)
        height = int(stream_config.get(CONFIG_HEIGHT) or 1080)
        fps = int(stream_config.get(CONFIG_FPS) or DEFAULT_OUTPUT_FPS)
        configured_codec = stream_config.get(CONFIG_CODEC)
        codec = (
            configured_codec
            if configured_codec and configured_codec != DEFAULT_CODEC
            else "h264"
        )
        configured_audio = stream_config.get(CONFIG_AUDIO_CODEC)
        audio_codec = (
            configured_audio if configured_audio != DEFAULT_AUDIO_CODEC else None
        )
        return StreamInformation(
            width=width,
            height=height,
            fps=fps,
            codec=codec,
            audio_codec=audio_codec,
            url=self.get_stream_url(stream_config),
            config=stream_config,
        )

    @property
    def wants_main_for_analysis(self) -> bool:
        """Return True if detection has to look at the main stream.

        The picture that detection looks at is the one that is saved, so it decides how
        good proofs and thumbnails are. Looking for motion alone needs no detail.
        """
        if (
            self._vis is None
            or not self._config.get(CONFIG_SUBSTREAM)
            or self._config.get(CONFIG_ANALYSIS_STREAM, DEFAULT_ANALYSIS_STREAM)
            != ANALYSIS_STREAM_MAIN
            or self._config.get(CONFIG_RAW_COMMAND)
            or self._config[CONFIG_SUBSTREAM].get(CONFIG_RAW_COMMAND)
        ):
            return False
        from .camera import camera_uses_ai  # noqa: PLC0415

        return camera_uses_ai(self._vis, self._camera_identifier)

    @property
    def analysed_stream(self) -> StreamInformation:
        """Return the stream that motion and object detection look at."""
        if self._substream and not self.analyses_main:
            return self._substream
        return self._mainstream

    def _may_be_made_smaller(self, raw_width: int, config: dict[str, Any]) -> bool:
        """Return False if the user or a detector needs the pictures as they are."""
        if (
            raw_width <= _MOTION_WIDTH_THRESHOLD
            or self._config.get(CONFIG_RECORD_ONLY, False)
            or self._config.get(CONFIG_RAW_COMMAND)
            or config.get(CONFIG_RAW_COMMAND)
            or self._config.get(CONFIG_VIDEO_FILTERS)
            or config.get(CONFIG_VIDEO_FILTERS)
            or self._vis is None
        ):
            return False
        from .camera import (  # noqa: PLC0415
            _camera_has_high_res_post_processor,
            camera_requires_frame_reader,
        )

        return camera_requires_frame_reader(
            self._vis, self._camera_identifier, self._config
        ) and not _camera_has_high_res_post_processor(
            self._vis, self._camera_identifier
        )

    def _width_limit(self, raw_width: int, config: dict[str, Any]) -> int | None:
        """Return the width that pictures are made smaller to, None to keep it."""
        if not self._may_be_made_smaller(raw_width, config):
            return None
        from .camera import camera_uses_ai  # noqa: PLC0415

        if not camera_uses_ai(self._vis, self._camera_identifier):
            return _MOTION_WIDTH
        return _AI_WIDTH if raw_width > _AI_WIDTH else None

    @property
    def coordinate_resolution(self) -> tuple[int, int]:
        """Return the size that masks and zones in the settings refer to.

        They are saved in pixels, and there is no size next to them. It has always been
        the sub stream, or the main stream, which was never wider than 640 if it was
        made smaller. That stays, whatever is analysed now.
        """
        if self._substream:
            return self._substream.width, self._substream.height
        width, height = self._mainstream.width, self._mainstream.height
        if self._may_be_made_smaller(width, self._mainstream.config):
            return _MOTION_WIDTH, _even(height * _MOTION_WIDTH / width)
        return width, height

    def _update_stream_geometry(self) -> None:
        """Update pixel format, color plane geometry, and frame buffer size."""
        self.analyses_main = self.wants_main_for_analysis
        stream = self.analysed_stream
        self._scaled_width: int | None = None
        self._scaled_height: int | None = None
        if stream.height > 0 and (
            limit := self._width_limit(stream.width, stream.config)
        ):
            self._scaled_width = limit
            self._scaled_height = _even(stream.height * limit / stream.width)
        self._scale_cap_active = self._scaled_width is not None

        self.pixel_format = stream.config.get(CONFIG_PIX_FMT) or "yuv420p"
        self.color_plane_width = self.width
        self.color_plane_height = int(self.height * 1.5)
        self.frame_bytes_size = int(self.width * self.height * 1.5)

    def ensure_probed(self) -> None:
        """Probe stream metadata with FFprobe if startup probing was deferred."""
        if self._probed:
            return
        with self._probe_lock:
            if self._probed:
                return
            self._mainstream = self.get_stream_information(self._config)
            self._substream = None
            if self._config.get(CONFIG_SUBSTREAM):
                self._substream = self.get_stream_information(
                    self._config[CONFIG_SUBSTREAM]
                )
            if not self._output_fps_overridden:
                self._output_fps = self.fps
            self._update_stream_geometry()
            if hasattr(self._camera, "resolution"):
                self._camera.resolution = (self.width, self.height)
            self._probed = True

    @property
    def output_args(self) -> list:
        """Return FFmpeg output args."""
        return [
            "-f",
            "rawvideo",
            "-pix_fmt",
            self.pixel_format,
            ORIN_RAWVIDEO_OUTPUT if self.use_rawvideo_fd else "pipe:1",
        ]

    @property
    def use_rawvideo_fd(self) -> bool:
        """Return whether this stream explicitly selected Orin rawvideo transport."""
        return self._ffmpeg_backend == FFMPEG_BACKEND_JETSON_ORIN_R39

    @property
    def alias(self) -> str:
        """Return FFmpeg executable alias."""
        return f"ffmpeg_{self._camera_identifier}"

    @property
    def segments_alias(self) -> str:
        """Return FFmpeg segments executable alias."""
        return f"ffmpeg_{self._camera_identifier}_seg"

    @staticmethod
    def resolve_ffmpeg_executable() -> str:
        """Resolve the native FFmpeg executable path."""
        return find_ffmpeg_binary() or "ffmpeg"

    def executable_for_command(self, alias: str) -> str:
        """Return the executable path for an FFmpeg subprocess command."""
        symlink_path = f"/home/abc/bin/{alias}"
        if is_container() and os.path.exists(symlink_path):
            return symlink_path
        ffmpeg_binary = getattr(self, "_ffmpeg_binary", None)
        if ffmpeg_binary:
            return ffmpeg_binary
        return self.resolve_ffmpeg_executable()

    @staticmethod
    def create_symlink(alias: str) -> None:
        """Create a symlink to FFmpeg executable inside containers.

        This is done to know which FFmpeg command belongs to which camera.
        """
        if not is_container() or not os.path.isdir("/home/abc/bin"):
            return

        path = os.getenv(ENV_FFMPEG_PATH) or find_ffmpeg_binary()
        if not path:
            return

        try:
            os.symlink(path, f"/home/abc/bin/{alias}")
        except FileExistsError:
            pass

    @property
    def mainstream(self) -> StreamInformation:
        """Return main stream information."""
        return self._mainstream

    @property
    def width(self) -> int:
        """Return stream width."""
        scaled = getattr(self, "_scaled_width", None)
        if scaled is not None:
            return scaled
        return self.analysed_stream.width

    @property
    def height(self) -> int:
        """Return stream height."""
        scaled = getattr(self, "_scaled_height", None)
        if scaled is not None:
            return scaled
        return self.analysed_stream.height

    @property
    def fps(self) -> int:
        """Return stream FPS."""
        return self.analysed_stream.fps

    @property
    def output_fps(self) -> int:
        """Return stream output FPS."""
        return self._output_fps

    @output_fps.setter
    def output_fps(self, fps: int) -> None:
        self._output_fps = fps
        self._output_fps_overridden = True

    def get_stream_url(self, stream_config: dict[str, Any]) -> str:
        """Return stream url."""
        username = self._config[CONFIG_USERNAME]
        password = self._config[CONFIG_PASSWORD]
        auth = ""
        if username is not None and password is not None:
            auth = f"{username}:{escape_string(password)}@"

        protocol = (
            stream_config[CONFIG_PROTOCOL]
            or STREAM_FORMAT_MAP[stream_config[CONFIG_STREAM_FORMAT]]["protocol"]
        )

        return (
            f"{protocol}://"
            f"{auth}"
            f"{self._config[CONFIG_HOST]}:{stream_config[CONFIG_PORT]}"
            f"{stream_config[CONFIG_PATH]}"
        )

    def _probe_restream(
        self, stream_config: dict[str, Any], stream_url: str
    ) -> tuple[int, int, int, str | None, str | None] | None:
        """Probe the stream go2rtc already receives, without another connection.

        Returns None when go2rtc does not offer this stream with the current settings
        or does not tell everything that is needed.
        """
        # GStreamer streams inherit this method but do not know the TNS instance
        vis_data = getattr(getattr(self, "_vis", None), "data", None)
        go2rtc = (
            vis_data.get(GO2RTC_COMPONENT) if isinstance(vis_data, dict) else None
        )
        serves_source = getattr(go2rtc, "serves_source", None)
        is_substream = stream_config is self._config.get(CONFIG_SUBSTREAM)
        name = (
            make_substream_id(self._camera_identifier)
            if is_substream
            else self._camera_identifier
        )
        if not callable(serves_source) or serves_source(name, stream_url) is not True:
            return None
        restream_url = self._resolve_go2rtc_restream_url(
            stream_config, is_substream=is_substream
        )
        if restream_url is None:
            return None
        try:
            information = self._ffprobe.stream_information(
                restream_url,
                {**stream_config, CONFIG_RTSP_TRANSPORT: "tcp"},
                source_url=stream_url,
            )
        except DeviceUnreachable:
            raise
        except (FFprobeError, FFprobeTimeout) as error:
            # On Windows FFprobe waits for its timeout when go2rtc is restarting and
            # refuses the connection, which says nothing about the camera.
            self._logger.debug("Could not probe the go2rtc restream: %s", error)
            return None
        return information if all(information[:4]) else None

    def _probe_stream(
        self, stream_config: dict[str, Any], stream_url: str
    ) -> tuple[int, int, int, str | None, str | None]:
        """Probe a stream through go2rtc, or directly when that is not possible."""
        return self._probe_restream(
            stream_config, stream_url
        ) or self._ffprobe.stream_information(stream_url, stream_config)

    def get_stream_information(
        self, stream_config: dict[str, Any]
    ) -> StreamInformation:
        """Return stream information."""
        # If any of the parameters are unset we need to fetch them using FFprobe
        stream_url = self.get_stream_url(stream_config)
        if (
            not stream_config[CONFIG_WIDTH]
            or not stream_config[CONFIG_HEIGHT]
            or not stream_config[CONFIG_FPS]
            or not stream_config[CONFIG_CODEC]
            or stream_config[CONFIG_CODEC] == DEFAULT_CODEC
            or stream_config[CONFIG_AUDIO_CODEC] == DEFAULT_AUDIO_CODEC
        ):
            self._logger.debug(f"Getting stream information for {stream_url}")
            width, height, fps, codec, audio_codec = self._probe_stream(
                stream_config, stream_url
            )

        width = (
            stream_config[CONFIG_WIDTH]  # noqa: FURB110
            if stream_config[CONFIG_WIDTH]
            else width
        )
        height = (
            stream_config[CONFIG_HEIGHT]  # noqa: FURB110
            if stream_config[CONFIG_HEIGHT]
            else height
        )
        fps = (
            stream_config[CONFIG_FPS]  # noqa: FURB110
            if stream_config[CONFIG_FPS]
            else fps
        )
        codec = (
            stream_config[CONFIG_CODEC]
            if stream_config[CONFIG_CODEC] != DEFAULT_CODEC
            else codec
        )
        audio_codec = (
            stream_config[CONFIG_AUDIO_CODEC]
            if stream_config[CONFIG_AUDIO_CODEC] != DEFAULT_AUDIO_CODEC
            else audio_codec
        )

        self._logger.debug(
            "Stream information from FFprobe: "
            f"Width: {width} "
            f"Height: {height} "
            f"FPS: {fps} "
            f"Video Codec: {codec} "
            f"Audio Codec: {audio_codec}"
        )
        if width and height and fps and codec:
            pass
        else:
            raise StreamInformationError(width, height, fps, codec)

        return StreamInformation(
            width, height, fps, codec, audio_codec, stream_url, stream_config
        )

    def get_decoder_codec(
        self,
        stream_config: dict[str, Any],
        stream_codec: str,
        *,
        force_software: bool = False,
        hwaccel_backend: str | None = None,
    ) -> list[str]:
        """Return decoder codec set in config or from predefined codec map."""
        configured_codec = stream_config.get(CONFIG_CODEC, DEFAULT_CODEC)
        if configured_codec and configured_codec != DEFAULT_CODEC:
            if force_software and configured_codec.endswith(_HARDWARE_DECODER_SUFFIXES):
                return []
            return ["-c:v", configured_codec]

        if force_software:
            return []

        codec = None
        codec_map = None
        if stream_codec and stream_config[CONFIG_STREAM_FORMAT] in ["rtsp", "rtmp"]:
            if self.use_rawvideo_fd:
                codec_map = HWACCEL_JETSON_ORIN_R39_DECODER_CODEC_MAP
            elif os.getenv(ENV_RASPBERRYPI3) == "true":
                codec_map = HWACCEL_RPI3_DECODER_CODEC_MAP
            elif os.getenv(ENV_RASPBERRYPI4) == "true":
                codec_map = HWACCEL_RPI4_DECODER_CODEC_MAP
            elif os.getenv(ENV_JETSON_NANO) == "true":
                codec_map = HWACCEL_JETSON_NANO_DECODER_CODEC_MAP
            elif (
                hwaccel_backend == "cuda" and os.getenv(ENV_CUDA_SUPPORTED) == "true"
            ) or (
                hwaccel_backend is None
                and (
                    os.getenv(ENV_CUDA_SUPPORTED) == "true"
                    or os.getenv(ENV_HWACCEL_BACKEND, "").strip().lower() == "cuda"
                )
            ):
                codec_map = HWACCEL_CUDA_DECODER_CODEC_MAP
            elif (
                hwaccel_backend == "cuda"
                and os.getenv(ENV_HWACCEL_BACKEND, "").strip().lower() == "cuda"
            ):
                codec_map = HWACCEL_CUDA_DECODER_CODEC_MAP
            if codec_map:
                codec = codec_map.get(stream_codec, None)

        if codec:
            return ["-c:v", codec]
        return []

    @property
    def can_record_sub_stream(self) -> bool:
        """Return if the sub stream can be recorded in place of the main stream."""
        return bool(
            self._substream
            and not self._config[CONFIG_RAW_COMMAND]
            and not self._config[CONFIG_SUBSTREAM][CONFIG_RAW_COMMAND]
        )

    @property
    def recorded_stream(self) -> StreamInformation:
        """Return the stream that recordings are made of."""
        if self.records_sub_stream and self._substream:
            return self._substream
        return self._mainstream

    @property
    def is_mjpeg_stream(self) -> bool:
        """Return whether the recorded stream contains MJPEG video."""
        stream = self.recorded_stream
        config = self._config if stream is self._mainstream else stream.config
        return (
            config[CONFIG_STREAM_FORMAT] == "mjpeg" or stream.codec.lower() == "mjpeg"
        )

    def _warn_once(self, about: str, message: str, *args: object) -> None:
        """Warn when something is new, not each time somebody asks."""
        if self._warned_about != about:
            self._warned_about = about
            self._logger.warning(message, *args)

    @property
    def _users_codec(self) -> str | None:
        """Return the encoder that somebody typed into config.yaml.

        It is None if TNS decides.

        What older versions of TNS wrote there does not count, recordings are always
        copied by now. An encoder that this FFmpeg does not have would stop the recorder.
        """
        codec = self._config[CONFIG_RECORDER][CONFIG_RECORDER_CODEC]
        if codec == UNDEFINED or str(codec).lower() in OLD_FORMAT_CODECS:
            return None
        if codec != "copy" and ffmpeg_lacks_encoder(
            self.resolve_ffmpeg_executable(), codec
        ):
            self._warn_once(
                codec,
                "Camera %s should be recorded with '%s', but this FFmpeg does not "
                "have it. TNS decides how it is recorded",
                self._camera_identifier,
                codec,
            )
            return None
        return codec

    @property
    def _needs_converting(self) -> bool:
        """Return if a copy would not play, or could not have the filters of the user."""
        return (
            self.is_mjpeg_stream
            or not any(
                name in self.recorded_stream.codec.lower() for name in _COPIED_CODECS
            )
            or bool(self._config[CONFIG_RECORDER][CONFIG_RECORDER_VIDEO_FILTERS])
        )

    @property
    def _own_encoder(self) -> VideoEncoder | None:
        """Return the encoder that TNS chose, None if it does not choose or convert."""
        if self._users_codec is not None or not self._needs_converting:
            return None
        encoder = h264_encoder(self.resolve_ffmpeg_executable(), self._encoder_index)
        if encoder is None:
            self._warn_once(
                "no encoder",
                "Camera %s sends %s, and this PC has no H.264 encoder to convert that. "
                "It is recorded as it is, and browsers may not play it. Set the camera "
                "to H.264 or H.265",
                self._camera_identifier,
                self.recorded_stream.codec,
            )
        return encoder

    @property
    def copies_video(self) -> bool:
        """Return if the recorder saves the frames exactly as the camera sends them."""
        if self._config[CONFIG_RAW_COMMAND]:
            return False
        return self.encoder_codec == "copy"

    @property
    def encoder_codec(self) -> str:
        """Return the name of the encoder that records, or that it copies."""
        if (codec := self._users_codec) is not None:
            return codec
        encoder = self._own_encoder
        return encoder.name if encoder else "copy"

    def encoder_codec_args(self) -> list[str]:
        """Return the encoder with its settings."""
        if encoder := self._own_encoder:
            return encoder.output_args
        return ["-c:v", self.encoder_codec]

    def recorder_output_args(self) -> list[str]:
        """Return the recorder output args that apply to the codec in use."""
        output_args = self._config[CONFIG_RECORDER][CONFIG_RECORDER_OUPTUT_ARGS]
        if self._users_codec is None:
            return strip_old_format_args(output_args)
        return output_args

    def _how_it_is_recorded(self) -> list[str]:
        return [*self.encoder_codec_args(), *self.recorder_audio_args()]

    def check_format_again(self, ran_for: float) -> bool:
        """Ask the camera for its format, and return if it is recorded differently now.

        Somebody may have changed the settings of the camera. ``ran_for`` is how many
        seconds the last recorder worked.
        """
        recorded = self.recorded_stream
        before = self._how_it_is_recorded()
        try:
            # Its size stays, because the pictures for detection depend on it
            now = self.get_stream_information(recorded.config)
        except (FFprobeError, FFprobeTimeout, DeviceUnreachable) as error:
            self._logger.debug("The camera does not tell its format: %s", error)
            return False
        except StreamInformationError as error:
            self._logger.debug("The camera does not tell its whole format: %s", error)
            return False
        if (now.codec, now.audio_codec) != (recorded.codec, recorded.audio_codec):
            self._logger.info(
                "Camera %s sends another format now: %s with %s, before %s with %s",
                self._camera_identifier,
                now.codec,
                now.audio_codec or "no sound",
                recorded.codec,
                recorded.audio_codec or "no sound",
            )
            recorded.codec, recorded.audio_codec = now.codec, now.audio_codec
            self._short_runs = 0
            self._warned_about = None
        elif self._own_encoder is None or ran_for >= _SHORT_RUN_SECONDS:
            self._short_runs = 0
        else:
            self._short_runs += 1
            if self._short_runs >= _SHORT_RUNS_BEFORE_NEXT_ENCODER:
                self._logger.warning(
                    "Camera %s can not be recorded with %s, the next encoder is tried",
                    self._camera_identifier,
                    self.encoder_codec,
                )
                self._short_runs = 0
                self._encoder_index += 1
        return self._how_it_is_recorded() != before

    @property
    def recorder_timestamps(self) -> str:
        """Return which times the user wants in the recordings of this camera."""
        return self._config[CONFIG_RECORDER].get(
            CONFIG_RECORDER_TIMESTAMPS, DEFAULT_RECORDER_TIMESTAMPS
        )

    @property
    def records_camera_times(self) -> bool:
        """Return if the spacing of recorded frames comes from the camera.

        An encoder hides how late its pictures are. And a recorder that also delivers
        the pictures for detection would fill every jump of the camera with copies.
        """
        return (
            self.recorder_timestamps != RECORDER_TIMESTAMPS_ARRIVAL
            and not self.gave_up_camera_times
            and self._substream is not None
            and self.copies_video
            and not self._config.get(CONFIG_INPUT_ARGS)
            and self._config[CONFIG_STREAM_FORMAT] == "rtsp"
            and ffmpeg_supports_setts(self.resolve_ffmpeg_executable())
            and ffmpeg_knows_arrival_times(self.resolve_ffmpeg_executable())
        )

    @property
    def recording_epoch(self) -> int | None:
        """Return what the times inside converted recordings count from.

        They tell when each picture arrived. None if the files do not know that.
        """
        if (
            self.copies_video
            or self._config[CONFIG_RAW_COMMAND]
            or self._config.get(CONFIG_INPUT_ARGS)
            or self._needs_silent_track
            # Such an expression counts from a start at zero
            or "n_forced" in " ".join(self.recorder_output_args())
            or not ffmpeg_knows_arrival_times(self.resolve_ffmpeg_executable())
        ):
            return None
        return _RECORDING_EPOCH

    def recorder_time_args(self) -> list[str]:
        """Return the args that keep the times of the recorder in its files.

        Otherwise the first picture is always at zero.
        """
        keep_times = ["-hls_segment_options", "movflags=+frag_discont"]
        if self.records_camera_times:
            return keep_times
        if (epoch := self.recording_epoch) is None:
            return []
        return [
            *keep_times,
            "-output_ts_offset",
            str(-epoch),
            # A fixed frame rate would drop frames that arrive late, all at once
            "-fps_mode",
            "vfr",
            "-enc_time_base",
            "1:1000",
        ]

    def timestamp_smoothing_args(self) -> list[str]:
        """Return a filter that spreads bunched frames evenly in copied recordings.

        Frames are stamped with their arrival time, which keeps the timeline right
        when a camera reconnects. On a busy PC they arrive in bunches though, and
        the recording then plays as freeze, jump, freeze. Each frame is placed one
        frame interval after the previous one and pulled gently towards its arrival
        time. A real interruption is kept as a gap.

        With the times of the camera, there is nothing to spread.
        """
        if self.records_camera_times:
            clock = _camera_clock("DTS", "PREV_INDTS", "PREV_OUTDTS")
            return ["-bsf:v", f"setts=dts={clock}:pts={clock}+PTS-DTS"]
        if (
            self.encoder_codec != "copy"
            or self._config.get(CONFIG_INPUT_ARGS)
            or self._config[CONFIG_STREAM_FORMAT] != "rtsp"
        ):
            return []
        fps = self.recorded_stream.fps
        if not isinstance(fps, (int, float)) or fps <= 0:
            return []
        if not ffmpeg_supports_setts(self.resolve_ffmpeg_executable()):
            return []
        return ["-bsf:v", f"setts=ts={_smoothing(fps, 'DTS', 'PREV_OUTDTS')}"]

    def should_skip_non_keyframes(
        self,
        stream_config: dict[str, Any],
        stream_codec: str,
        *,
        has_attached_segments: bool,
    ) -> bool:
        """Return True when -skip_frame nokey should be prepended before -i."""
        if has_attached_segments:
            return False

        is_mjpeg = (
            stream_config.get(CONFIG_STREAM_FORMAT) == "mjpeg"
            or (stream_codec or "").lower() == "mjpeg"
            or (
                getattr(self, "_config", None) is not None
                and getattr(self, "_mainstream", None) is not None
                and self.is_mjpeg_stream
            )
        )
        if is_mjpeg:
            return False

        skip_cfg = stream_config.get(
            CONFIG_SKIP_NON_KEYFRAMES, DEFAULT_SKIP_NON_KEYFRAMES
        )
        if skip_cfg == "auto" and getattr(self, "_config", None) is not None:
            parent_skip = self._config.get(CONFIG_SKIP_NON_KEYFRAMES)
            if isinstance(parent_skip, bool):
                skip_cfg = parent_skip

        if skip_cfg is False:
            return False
        if skip_cfg is True:
            return True
        if skip_cfg == "auto":
            codec_norm = (stream_codec or "").lower()
            if codec_norm not in ("h264", "hevc", "h265"):
                return False
            output_fps = getattr(self, "_output_fps", 0)
            return 0 < output_fps <= _AUTO_NOKEY_MAX_OUTPUT_FPS
        return False

    def resolve_analysis_hwaccel(self) -> HwaccelResolution:
        """Resolve effective hardware decode metadata for the analysis stream."""
        active_config = self.analysed_stream.config
        ffmpeg_binary = (
            getattr(self, "_ffmpeg_binary", None) or self.resolve_ffmpeg_executable()
        )
        return resolve_effective_hwaccel(
            ffmpeg_binary,
            active_config.get(CONFIG_HWACCEL_ARGS),
            self._camera_identifier,
        )

    def has_explicit_hwaccel(self) -> bool:
        """Return True if user explicitly configured hwaccel args or env backend."""
        active_config = self.analysed_stream.config
        return bool(
            active_config.get(CONFIG_HWACCEL_ARGS)
            or os.getenv(ENV_HWACCEL_BACKEND, "").strip()
        )

    def uses_skip_non_keyframes(self) -> bool:
        """Return True when the active analysis command uses -skip_frame nokey."""
        active_info = self.analysed_stream
        return self.should_skip_non_keyframes(
            active_info.config,
            active_info.codec,
            has_attached_segments=(self._substream is None),
        )

    def stream_command(
        self,
        stream_config: dict[str, Any],
        stream_codec: str,
        stream_url: str,
        *,
        force_software: bool = False,
        allow_skip_keyframes: bool = True,
        for_frame_reader: bool = False,
        has_attached_segments: bool = False,
        from_go2rtc: bool = False,
    ) -> list[str]:
        """Return FFmpeg input stream."""
        if stream_config[CONFIG_INPUT_ARGS]:
            input_args = stream_config[CONFIG_INPUT_ARGS]
        else:
            timeout_option = list(
                STREAM_FORMAT_MAP[stream_config[CONFIG_STREAM_FORMAT]]["timeout_option"]
            )
            # Issue #617: Jetson Nano uses ffmpeg 4.x, where the RTSP-specific
            # timeout option is -stimeout. Other images use ffmpeg 5.x and -timeout.
            if (
                os.getenv(ENV_JETSON_NANO) == "true"
                and stream_config[CONFIG_STREAM_FORMAT] == "rtsp"
                and timeout_option
                and timeout_option[0] == "-timeout"
            ):
                timeout_option[0] = "-stimeout"
            if from_go2rtc and timeout_option[:1] == ["-timeout"]:
                timeout_option = ["-timeout", str(_RESTREAM_SILENCE_SECONDS * 10**6)]
            input_args = CAMERA_INPUT_ARGS + timeout_option
            is_recorder = has_attached_segments or not for_frame_reader
            if is_recorder and self.recording_epoch is not None:
                input_args = ["-copyts", *input_args]
            if not for_frame_reader and self.records_camera_times:
                wallclock = input_args.index("-use_wallclock_as_timestamps")
                input_args = input_args[:wallclock] + input_args[wallclock + 2 :]
            if is_recorder and (
                self.copies_video or self.recording_epoch is not None
            ):
                # With nobuffer, FFmpeg throws away what it reads to analyse the
                # stream. Every start of a recorder would lose some seconds of video.
                input_args = [arg.replace("+nobuffer", "") for arg in input_args]

        if for_frame_reader:
            if force_software or self.use_rawvideo_fd:
                hwaccel_args: list[str] = []
                hwaccel_backend: str | None = "cpu" if force_software else None
            else:
                ffmpeg_binary = (
                    getattr(self, "_ffmpeg_binary", None)
                    or self.resolve_ffmpeg_executable()
                )
                hwaccel_res = resolve_effective_hwaccel(
                    ffmpeg_binary,
                    stream_config.get(CONFIG_HWACCEL_ARGS),
                    self._camera_identifier,
                )
                hwaccel_args = hwaccel_res.hwaccel_args
                hwaccel_backend = hwaccel_res.backend
        else:
            hwaccel_args = list(stream_config.get(CONFIG_HWACCEL_ARGS) or [])
            hwaccel_backend = None

        decoder_codec_args = self.get_decoder_codec(
            stream_config,
            stream_codec,
            force_software=force_software
            or (for_frame_reader and hwaccel_backend == "cpu"),
            hwaccel_backend=hwaccel_backend,
        )

        nokey_args = (
            ["-skip_frame", "nokey"]
            if (
                for_frame_reader
                and allow_skip_keyframes
                and self.should_skip_non_keyframes(
                    stream_config,
                    stream_codec,
                    has_attached_segments=has_attached_segments,
                )
            )
            else []
        )

        return (
            input_args
            + hwaccel_args
            + decoder_codec_args
            + (
                ["-rtsp_transport", stream_config[CONFIG_RTSP_TRANSPORT]]
                if stream_config[CONFIG_STREAM_FORMAT] == "rtsp"
                else []
            )
            + nokey_args
            + ["-i", stream_url]
        )

    def get_encoder_audio_codec(
        self,
        stream_audio_codec: str | None,
    ) -> list[str]:
        """Return audio codec used for saving segments."""
        if (
            self._config[CONFIG_RECORDER][CONFIG_RECORDER_AUDIO_CODEC]
            and self._config[CONFIG_RECORDER][CONFIG_RECORDER_AUDIO_CODEC]
            != DEFAULT_RECORDER_AUDIO_CODEC
        ):
            return [
                "-c:a",
                self._config[CONFIG_RECORDER][CONFIG_RECORDER_AUDIO_CODEC],
            ]

        if self._config[CONFIG_RECORDER][CONFIG_RECORDER_AUDIO_CODEC] is None:
            return ["-an"]

        if stream_audio_codec in [
            "pcm_alaw",
            "pcm_mulaw",
            "pcm_s16be",
        ]:
            self._logger.warning(
                f"Container mp4 does not support {stream_audio_codec} audio "
                "codec. Audio will be transcoded as aac"
            )
            return ["-c:a", "aac"]

        if stream_audio_codec:
            return ["-c:a", "copy"]

        return ["-an"]

    @property
    def _needs_silent_track(self) -> bool:
        """Return if the recorded stream lacks the sound that recordings normally have.

        Browsers stop playing where the sound of a recording begins or ends. A sub
        stream is therefore saved with the same tracks as the main stream.
        """
        return bool(
            self._mainstream.audio_codec
            and not self.recorded_stream.audio_codec
            and self._config[CONFIG_RECORDER][CONFIG_RECORDER_AUDIO_CODEC] is not None
        )

    def recorder_map_args(self) -> list[str]:
        """Return which streams are recorded.

        Without this FFmpeg takes what it finds. When a camera connects again, that can
        be the sound alone, and it would go on without a picture. Now it stops instead,
        and is started again.
        """
        if "-map" in self.recorder_output_args():
            return []
        if self._needs_silent_track:
            return ["-map", "0:v:0", "-map", "1:a:0"]
        return ["-map", "0:v:0", "-map", "0:a:0?"]

    def recorder_audio_args(self) -> list[str]:
        """Return the args for the sound of the recording."""
        if self._needs_silent_track:
            # Silence never ends, so FFmpeg has to stop together with the video
            return ["-c:a", "aac", "-shortest"]
        if not self._mainstream.audio_codec and self.recorded_stream.audio_codec:
            return ["-an"]
        codec_args = self.get_encoder_audio_codec(self.recorded_stream.audio_codec)
        filter_args = self.recorder_audio_filter_args()
        if self.records_camera_times and codec_args[0] == "-c:a":
            if codec_args[1] == "copy":
                clock = _camera_clock("DTS", "PREV_INDTS", "PREV_OUTDTS")
                return [*codec_args, "-bsf:a", f"setts=ts={clock}"]
            clock = _camera_clock("PTS", "PREV_INPTS", "PREV_OUTPTS")
            filters = ",".join([f"asetpts={clock}", *filter_args[1:]])
            return [*codec_args, "-af", filters]
        return codec_args + filter_args

    def recorder_video_filter_args(self) -> list[str] | list:
        """Return video filter arguments."""
        if self.copies_video:
            return []
        filters = list(self._config[CONFIG_RECORDER][CONFIG_RECORDER_VIDEO_FILTERS])
        fps = self.recorded_stream.fps
        if self.recording_epoch and isinstance(fps, (int, float)) and fps > 0:
            # A frame can come out of the decoder without a time. It has just arrived
            arrival = "if(isnan(PTS),time(0)/TB,PTS)"
            filters.append(f"setpts={_smoothing(fps, arrival, 'PREV_OUTPTS')}")
        if encoder := self._own_encoder:
            filters += encoder.filters
        if filters:
            return [
                "-vf",
                ",".join(filters),
            ]
        return []

    def recorder_audio_filter_args(self) -> list[str] | list:
        """Return audio filter arguments."""
        if filters := self._config[CONFIG_RECORDER][CONFIG_RECORDER_AUDIO_FILTERS]:
            return [
                "-af",
                ",".join(filters),
            ]
        return []

    def force_keyframe_args(self) -> list[str]:
        """Return the args that make an encoder begin every piece with a keyframe.

        Pieces only end at keyframes. Encoders make one after another number of frames,
        and some never do with an MJPEG stream.
        """
        encoder = self._own_encoder
        if encoder is None and (self.copies_video or not self.is_mjpeg_stream):
            return []
        return [
            "-force_key_frames",
            # Counted from the last one, because the time need not start at zero
            (
                "expr:if(isnan(prev_forced_t),1,"
                f"gte(t,prev_forced_t+{CAMERA_SEGMENT_DURATION}))"
            ),
            *(encoder.keyframes if encoder else ()),
        ]

    def segment_args(self) -> list[str]:
        """Generate FFmpeg segment args."""
        suffix = (
            "" if self.recorded_stream is self._mainstream else SUB_STREAM_SUFFIX
        )
        # Late video comes all at once, and then several files begin in one second
        segment_pattern = (
            f"{'%Y%m%d%H%M%S' if is_windows() else '%s'}_%%04d{suffix}.m4s"
        )
        init_name = init_filename(segment_pattern)
        init_path = (
            os.path.join(self._camera.temp_segments_folder, init_name)
            if is_windows()
            else init_name
        )
        return (
            [
                "-f",
                "hls",
                "-hls_time",
                str(CAMERA_SEGMENT_DURATION),
                "-hls_segment_type",
                "fmp4",
                "-hls_list_size",
                "10",
                "-hls_flags",
                "program_date_time+delete_segments+second_level_segment_index",
                "-hls_fmp4_init_filename",
                init_path,
                "-strftime",
                "1",
                "-hls_segment_filename",
                os.path.join(
                    self._camera.temp_segments_folder,
                    segment_pattern,
                ),
            ]
            + self.recorder_map_args()
            + self.encoder_codec_args()
            + self.force_keyframe_args()
            + self.recorder_video_filter_args()
            + self.timestamp_smoothing_args()
            + self.recorder_audio_args()
            + self.recorder_time_args()
            + self.recorder_output_args()
            + [
                os.path.join(
                    self._camera.temp_segments_folder,
                    playlist_filename(segment_pattern),
                ),
            ]
        )

    def filter_args(self) -> list[str]:
        """Return filter arguments."""
        filters = list(self._config.get(CONFIG_VIDEO_FILTERS) or [])
        if self.output_fps < self.fps:
            filters.append(f"fps={self.output_fps}")
        if getattr(self, "_scale_cap_active", False):
            filters.append(f"scale={self.width}:{self.height}")

        if filters:
            return [
                "-vf",
                ",".join(filters),
            ]
        return []

    def _resolve_go2rtc_restream_url(
        self, stream_config: dict[str, Any], *, is_substream: bool = False
    ) -> str | None:
        """Return local go2rtc RTSP restream URL when available for this stream.

        Retries briefly so FFmpeg started during go2rtc boot does not fall back
        to a direct NVR URL (which doubles RTSP sessions alongside Live).
        """
        if stream_config.get(CONFIG_STREAM_FORMAT) != "rtsp":
            return None
        vis = self._vis or getattr(self._camera, "_vis", None)
        vis_data = getattr(vis, "data", None)
        if not isinstance(vis_data, dict):
            return None
        go2rtc = vis_data.get(GO2RTC_COMPONENT)
        getter = getattr(go2rtc, "get_restream_rtsp_url", None)
        if not callable(getter):
            return None
        stream_name = (
            make_substream_id(self._camera_identifier)
            if is_substream
            else self._camera_identifier
        )
        restream_url: str | None = None
        # Only poll while go2rtc is still starting; avoid delaying when the
        # stream key is simply missing from config.
        go2rtc_ready = bool(getattr(go2rtc, "is_running", False))
        attempts = 1 if go2rtc_ready else 6
        for attempt in range(attempts):
            candidate = getter(stream_name)
            if isinstance(candidate, str) and candidate:
                restream_url = candidate
                break
            if attempt + 1 < attempts:
                sleep(0.25)
        if restream_url:
            self._logger.info(
                "Using local go2rtc RTSP restream for %s: %s",
                stream_name,
                restream_url,
            )
            return restream_url
        self._logger.warning(
            "go2rtc restream unavailable for %s; falling back to direct camera URL "
            "(may open an extra NVR RTSP session)",
            stream_name,
        )
        return None

    def _restream_url_of(self, stream: StreamInformation) -> str | None:
        """Return where go2rtc offers a stream, None to read it from the camera."""
        if any(name in stream.codec.lower() for name in _NOT_RESTREAMED):
            return None
        return self._resolve_go2rtc_restream_url(
            stream.config, is_substream=stream is self._substream
        )

    def build_segment_command(self) -> list[str]:
        """Return command for writing continuous segments.

        Segments record from the **mainstream** (via go2rtc restream when
        available), matching stock Viseron and keeping HD Stream Copy recordings.
        Substream remains for Live SD grids and motion/frame analysis, unless
        ``records_sub_stream`` is set because the network is too slow for the rest.
        """
        if self._config[CONFIG_RAW_COMMAND]:
            return self._config[CONFIG_RAW_COMMAND].split(" ")

        recorded = self.recorded_stream
        is_substream = recorded is not self._mainstream
        seg_config = recorded.config if is_substream else self._config
        seg_codec = recorded.codec
        restream_url = self._restream_url_of(recorded)
        seg_url = restream_url or recorded.url
        self._logger.info(
            "Continuous segments for %s use %s: %s",
            self._camera_identifier,
            "substream" if is_substream else "mainstream",
            seg_url,
        )
        stream_input_command = self.stream_command(
            seg_config,
            seg_codec,
            seg_url,
            for_frame_reader=False,
            allow_skip_keyframes=False,
            from_go2rtc=restream_url is not None,
        )
        return (
            [self.executable_for_command(self.segments_alias)]
            + self._config[CONFIG_GLOBAL_ARGS]
            + ["-loglevel"]
            + [self._config[CONFIG_FFMPEG_LOGLEVEL]]
            + stream_input_command
            + (_SILENCE if self._needs_silent_track else [])
            + self.segment_args()
        )

    def build_command(
        self,
        *,
        force_software: bool = False,
        allow_skip_keyframes: bool = True,
        for_frame_reader: bool = True,
    ) -> list[str]:
        """Return full FFmpeg command."""
        if self._substream:
            if self._config[CONFIG_SUBSTREAM][CONFIG_RAW_COMMAND]:
                if self.use_rawvideo_fd:
                    raise RuntimeError(
                        "raw_command is unsupported with jetson_orin_r39"
                    )
                return self._config[CONFIG_SUBSTREAM][CONFIG_RAW_COMMAND].split(" ")
            # The recorder is a process of its own, whichever stream is analysed
            stream = self.analysed_stream
            restream_url = self._restream_url_of(stream)
            stream_input_command = self.stream_command(
                stream.config,
                stream.codec,
                restream_url or stream.url,
                force_software=force_software,
                allow_skip_keyframes=allow_skip_keyframes,
                for_frame_reader=for_frame_reader,
                has_attached_segments=False,
                from_go2rtc=restream_url is not None,
            )
            camera_segment_args = []
        else:
            if self._config[CONFIG_RAW_COMMAND]:
                if self.use_rawvideo_fd:
                    raise RuntimeError(
                        "raw_command is unsupported with jetson_orin_r39"
                    )
                return self._config[CONFIG_RAW_COMMAND].split(" ")
            restream_url = self._restream_url_of(self._mainstream)
            stream_input_command = self.stream_command(
                self._mainstream.config,
                self._mainstream.codec,
                restream_url or self._mainstream.url,
                force_software=force_software,
                allow_skip_keyframes=allow_skip_keyframes,
                for_frame_reader=for_frame_reader,
                has_attached_segments=True,
                from_go2rtc=restream_url is not None,
            )
            camera_segment_args = self.segment_args()

        return (
            [self.executable_for_command(self.alias)]
            + self._config[CONFIG_GLOBAL_ARGS]
            + ["-loglevel"]
            + [self._config[CONFIG_FFMPEG_LOGLEVEL]]
            + stream_input_command
            + camera_segment_args
            + self.filter_args()
            + self.output_args
        )

    @property
    def recorder_pipe(self) -> FFmpegPipe | None:
        """Return the pipe that only records, if there was one."""
        return self._ffmpeg_pipe

    @property
    def segment_process(self) -> RestartablePopen | None:
        """Return the segment subprocess."""
        if self._ffmpeg_pipe:
            return self._ffmpeg_pipe.segment_process
        return None

    def close_pipe(self) -> None:
        """Close FFmpeg pipe."""
        if self._ffmpeg_pipe:
            self._ffmpeg_pipe.close()

    def record_only(self) -> None:
        """Record only the stream."""
        self._ffmpeg_pipe = FFmpegPipe(
            self._camera_identifier,
            self._logger,
            FFMPEG_LOGLEVELS[self._config[CONFIG_FFMPEG_LOGLEVEL]],
            segment_command=self.build_segment_command,
            on_recorder_restart=self._camera.recorder_was_restarted,
        )
        self._ffmpeg_pipe.start()


class FFprobe:
    """FFprobe wrapper class."""

    def __init__(
        self, config: dict[str, Any], camera_identifier: str, attempt: int
    ) -> None:
        self._logger = logging.getLogger(__name__ + "." + camera_identifier)
        self._config = config
        self._camera_identifier = camera_identifier
        self._ffprobe_timeout = FFPROBE_TIMEOUT * attempt

    @staticmethod
    def _parse_frame_rate(raw_rate: Any) -> int:
        """Parse an FFprobe 'num/den' frame rate string into an integer FPS."""
        if not isinstance(raw_rate, str) or "/" not in raw_rate:
            return 0
        try:
            numerator_str, denominator_str = raw_rate.split("/", 1)
            numerator = int(numerator_str)
            denominator = int(denominator_str)
            if denominator <= 0:
                return 0
            return int(numerator / denominator)
        except (ValueError, ZeroDivisionError):
            return 0

    def stream_information(
        self,
        stream_url: str,
        stream_config: dict[str, Any],
        source_url: str | None = None,
    ) -> tuple[int, int, int, str | None, str | None]:
        """Return stream information using FFprobe.

        ``source_url`` is the camera behind a restream, whose connections are limited.
        """
        width, height, fps, codec, audio_codec = 0, 0, 0, None, None
        streams = (
            self.run_ffprobe(stream_url, stream_config, source_url)
            if source_url
            else self.run_ffprobe(stream_url, stream_config)
        )

        video_stream: dict[str, Any] | None = None
        audio_stream: dict[str, Any] | None = None
        for stream in streams["streams"]:
            if video_stream and audio_stream:
                break
            if stream["codec_type"] == "video":
                video_stream = stream
            elif stream["codec_type"] == "audio":
                audio_stream = stream

        if audio_stream:
            audio_codec = audio_stream.get("codec_name", None)

        if video_stream is None:
            return (width, height, fps, codec, audio_codec)

        if "avg_frame_rate" not in video_stream and "r_frame_rate" not in video_stream:
            return (width, height, fps, codec, audio_codec)

        fps = self._parse_frame_rate(video_stream.get("avg_frame_rate"))
        if fps <= 0:
            # Some IP cameras / NVRs report avg_frame_rate="0/1" on VFR RTSP streams
            # while providing the real nominal rate in r_frame_rate (e.g. "25/1").
            fps = self._parse_frame_rate(video_stream.get("r_frame_rate"))
            if fps > _MAX_BELIEVABLE_FPS:
                fps = _USUAL_FPS

        width = video_stream.get("width", 0)
        height = video_stream.get("height", 0)
        codec = video_stream.get("codec_name", None)

        return (width, height, fps, codec, audio_codec)

    def _extract_probe_host(self, stream_url: str) -> str:
        """Extract normalized host key from stream URL or camera config."""
        host = extract_rtsp_host(stream_url)
        if host != "default":
            return host
        return extract_rtsp_host(str(self._config.get(CONFIG_HOST) or ""))

    def _device_name(self) -> str:
        """Return what the user calls the device, without its address."""
        source = load_camera_sources().get(self._camera_identifier, {})
        if source.get("source_type") != "nvr":
            return "Camera"
        return f"Recorder {source.get('nvr_name') or ''}".strip()

    def run_ffprobe(
        self,
        stream_url: str,
        stream_config: dict[str, Any],
        source_url: str | None = None,
    ) -> dict[str, Any]:
        """Run FFprobe command, if the camera or recorder is there."""
        device = get_device(source_url or stream_url)
        if device is None:
            with acquire_host_slot(self._extract_probe_host(source_url or stream_url)):
                return self._run_ffprobe(stream_url, stream_config)

        if not device.answers():
            raise DeviceUnreachable(
                f"{self._device_name()} does not answer",
                ASK_AGAIN_AFTER,
                device.answers,
            )
        # Asked again with a place, as much can happen while waiting for one
        self._step_back_if_silent(device)
        with acquire_host_slot(self._extract_probe_host(source_url or stream_url)):
            self._step_back_if_silent(device)
            with device.checking(self._camera_identifier):
                return self._run_ffprobe(stream_url, stream_config)

    def _step_back_if_silent(self, device: Device) -> None:
        """Let other channels go first if the device delivers nothing."""
        if device.turns_down(self._camera_identifier):
            raise DeviceUnreachable(
                f"{self._device_name()} answers but sends no video",
                SILENT_RETRY_AFTER,
                lambda: True,
            )

    def _run_ffprobe(
        self, stream_url: str, stream_config: dict[str, Any]
    ) -> dict[str, Any]:
        """Run FFprobe command."""
        ffprobe_command = (
            [
                find_ffprobe_binary() or "ffprobe",
                "-hide_banner",
                "-loglevel",
            ]
            + [self._config[CONFIG_FFPROBE_LOGLEVEL]]
            + [
                "-print_format",
                "json",
                "-show_error",
                "-show_entries",
                "stream=codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate",
            ]
            + (
                ["-rtsp_transport", stream_config[CONFIG_RTSP_TRANSPORT]]
                if stream_config[CONFIG_STREAM_FORMAT] == "rtsp"
                else []
            )
            + [stream_url]
        )
        self._logger.debug(f"FFprobe command: {' '.join(ffprobe_command)}")

        log_pipe = LogPipe(
            self._logger,
            FFPROBE_LOGLEVELS[self._config[CONFIG_FFPROBE_LOGLEVEL]],
        )
        win_flags = (
            getattr(sp, "CREATE_NO_WINDOW", 0)
            | getattr(sp, "CREATE_NEW_PROCESS_GROUP", 0)
            if is_windows()
            else 0
        )
        pipe_kwargs: dict[str, Any] = (
            {"creationflags": win_flags} if win_flags else {}
        )
        pipe = RestartablePopen(
            ffprobe_command,
            name=f"tns.camera.{self._camera_identifier}.ffprobe",
            register=False,
            stdin=sp.DEVNULL,
            stdout=sp.PIPE,
            stderr=log_pipe,
            **pipe_kwargs,
        )
        try:
            stdout, _ = pipe.communicate(timeout=self._ffprobe_timeout)
            pipe.wait(timeout=FFPROBE_TIMEOUT)
        except sp.TimeoutExpired as error:
            pipe.terminate()
            pipe.wait(timeout=FFPROBE_TIMEOUT)
            raise FFprobeTimeout(self._ffprobe_timeout) from error
        finally:
            log_pipe.close()

        try:
            # Trim away any text before start of JSON object
            trimmed_stdout = stdout[stdout.find(b"{") :]
            output: dict = json.loads(trimmed_stdout)
        except json.decoder.JSONDecodeError as error:
            raise FFprobeError(
                stdout,
            ) from error

        if output.get("error"):
            raise FFprobeError(
                output,
            )

        return output
