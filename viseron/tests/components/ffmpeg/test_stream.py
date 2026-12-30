"""FFmpeg stream tests."""

from __future__ import annotations

import shutil
import subprocess
import time
from contextlib import nullcontext
from itertools import pairwise
from typing import Any
from unittest.mock import ANY, MagicMock, patch

import pytest

from tns.components.ffmpeg.const import (
    CONFIG_AUDIO_CODEC,
    CONFIG_CODEC,
    CONFIG_FFMPEG_LOGLEVEL,
    CONFIG_FFMPEG_RECOVERABLE_ERRORS,
    CONFIG_FFPROBE_LOGLEVEL,
    CONFIG_FPS,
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
    CONFIG_RECORDER,
    CONFIG_RECORDER_AUDIO_CODEC,
    CONFIG_RECORDER_AUDIO_FILTERS,
    CONFIG_RECORDER_CODEC,
    CONFIG_RECORDER_OUPTUT_ARGS,
    CONFIG_RECORDER_TIMESTAMPS,
    CONFIG_RECORDER_VIDEO_FILTERS,
    CONFIG_RTSP_TRANSPORT,
    CONFIG_STREAM_FORMAT,
    CONFIG_SUBSTREAM,
    CONFIG_USERNAME,
    CONFIG_WIDTH,
    DEFAULT_AUDIO_CODEC,
    DEFAULT_CODEC,
    DEFAULT_FPS,
    DEFAULT_HEIGHT,
    DEFAULT_PASSWORD,
    DEFAULT_PROTOCOL,
    DEFAULT_RECORDER_AUDIO_CODEC,
    DEFAULT_RTSP_TRANSPORT,
    DEFAULT_STREAM_FORMAT,
    DEFAULT_USERNAME,
    DEFAULT_WIDTH,
)
from tns.components.ffmpeg.stream import (
    FFprobe,
    Stream,
    _camera_clock,
    _smoothing,
    ffmpeg_lacks_encoder,
    ffmpeg_supports_setts,
)
from tns.const import (
    CAMERA_SEGMENT_DURATION,
    ENV_CUDA_SUPPORTED,
    ENV_JETSON_NANO,
    ENV_RASPBERRYPI3,
    ENV_RASPBERRYPI4,
)
from tns.exceptions import (
    DeviceUnreachable,
    FFprobeError,
    FFprobeTimeout,
    StreamInformationError,
)
from tns.helpers.go2rtc_streams import CAMERA_SILENCE_SECONDS
from tns.helpers.validators import UNDEFINED
from tns.helpers.video_encoder import VideoEncoder

from tests.common import MockCamera

CONFIG: dict[str, Any] = {
    CONFIG_HOST: "test_host",
    CONFIG_PORT: 1234,
    CONFIG_PATH: "/",
    CONFIG_USERNAME: "test_username",
    CONFIG_PASSWORD: "test_password",
    CONFIG_PROTOCOL: DEFAULT_PROTOCOL,
    CONFIG_STREAM_FORMAT: DEFAULT_STREAM_FORMAT,
    CONFIG_FFMPEG_RECOVERABLE_ERRORS: [],
    CONFIG_FFMPEG_LOGLEVEL: "info",
    CONFIG_FFPROBE_LOGLEVEL: "info",
    CONFIG_WIDTH: DEFAULT_WIDTH,
    CONFIG_HEIGHT: DEFAULT_HEIGHT,
    CONFIG_FPS: DEFAULT_FPS,
    CONFIG_CODEC: DEFAULT_CODEC,
    CONFIG_AUDIO_CODEC: DEFAULT_AUDIO_CODEC,
    CONFIG_PIX_FMT: "yuv420p",
    CONFIG_RECORDER: {},
}

CONFIG_WITH_SUBSTREAM: dict[str, Any] = {
    **CONFIG,
    CONFIG_SUBSTREAM: {
        CONFIG_PROTOCOL: DEFAULT_PROTOCOL,
        CONFIG_STREAM_FORMAT: DEFAULT_STREAM_FORMAT,
        CONFIG_PORT: 1234,
        CONFIG_PATH: "/",
        CONFIG_WIDTH: 1921,
        CONFIG_HEIGHT: 1081,
        CONFIG_FPS: 31,
        CONFIG_CODEC: "h265",
        CONFIG_AUDIO_CODEC: DEFAULT_AUDIO_CODEC,
        CONFIG_PIX_FMT: "yuv420p",
    },
}

MODULE = "tns.components.ffmpeg.stream"
KEYFRAMES = (
    "expr:if(isnan(prev_forced_t),1,"
    f"gte(t,prev_forced_t+{CAMERA_SEGMENT_DURATION}))"
)
CHIP = VideoEncoder(
    "chip",
    ("-q", "23"),
    ("format=nv12", "hwupload"),
    ("-device", "0"),
    ("-idr", "1"),
)
OTHER = VideoEncoder("other", ("-q", "25"))


class TestStream:
    """Test the Stream class."""

    @pytest.mark.parametrize(
        "config, stream_information, expected_width, expected_height, "
        "expected_fps, raises",
        [
            (
                CONFIG,
                (1920, 1080, 30, "h264", "aac"),
                1920,
                1080,
                30,
                nullcontext(),
            ),
            (
                CONFIG_WITH_SUBSTREAM,
                (1920, 1080, 30, "h264", "aac"),
                1921,
                1081,
                31,
                nullcontext(),
            ),
            (
                CONFIG,
                (1920, 1080, 30, "h264", "pcm_alaw"),
                1920,
                1080,
                30,
                nullcontext(),
            ),
            (
                CONFIG,
                (None, 1080, 30, "h264", "mp4"),
                1920,
                1080,
                30,
                pytest.raises(StreamInformationError),
            ),
        ],
    )
    def test_init(
        self,
        config,
        stream_information,
        expected_width,
        expected_height,
        expected_fps,
        raises,
    ) -> None:
        """Test that the stream is correctly initialized."""
        mocked_camera = MockCamera(identifier="test_camera_identifier")
        with (
            raises,
            patch.object(
                FFprobe,
                "stream_information",
                MagicMock(return_value=stream_information),
            ) as mock_stream_information,
            patch.object(Stream, "create_symlink", MagicMock()),
        ):
            stream = Stream(config, mocked_camera, "test_camera_identifier")
            assert mock_stream_information.call_count == (
                2 if config.get(CONFIG_SUBSTREAM) else 1
            )
            assert stream._camera == mocked_camera
            assert stream.width == expected_width
            assert stream.height == expected_height
            assert stream.fps == expected_fps

    @pytest.mark.parametrize(
        "config_codec, stream_codec, device_env, expected_cmd",
        [
            ("test_codec", "hevc", None, ["-c:v", "test_codec"]),
            (DEFAULT_CODEC, "h264", ENV_RASPBERRYPI3, ["-c:v", "h264_mmal"]),
            (DEFAULT_CODEC, "h264", ENV_RASPBERRYPI4, ["-c:v", "h264_v4l2m2m"]),
            (DEFAULT_CODEC, "h264", ENV_JETSON_NANO, ["-c:v", "h264_nvv4l2dec"]),
            (DEFAULT_CODEC, "h264", ENV_CUDA_SUPPORTED, ["-c:v", "h264_cuvid"]),
            (DEFAULT_CODEC, "dummy", ENV_CUDA_SUPPORTED, []),
        ],
    )
    def test_get_decoder_codec(
        self, monkeypatch, config_codec, stream_codec, device_env, expected_cmd
    ) -> None:
        """Test that the correct codec is returned."""
        mocked_camera = MockCamera(identifier="test_camera_identifier")
        config = CONFIG
        config[CONFIG_CODEC] = config_codec

        if device_env:
            monkeypatch.setenv(device_env, "true")

        with patch.object(
            Stream, "__init__", MagicMock(spec=Stream, return_value=None)
        ):
            stream = Stream(config, mocked_camera, "test_camera_identifier")
            stream._logger = MagicMock()
            stream._ffmpeg_backend = None
            assert stream.get_decoder_codec(config, stream_codec) == expected_cmd

    @pytest.mark.parametrize(
        "config_audio_codec, stream_audio_codec, expected_audio_cmd",
        [
            (DEFAULT_RECORDER_AUDIO_CODEC, "aac", ["-c:a", "copy"]),
            (DEFAULT_RECORDER_AUDIO_CODEC, "pcm_alaw", ["-c:a", "aac"]),
            ("test_codec", "pcm_alaw", ["-c:a", "test_codec"]),
            (DEFAULT_RECORDER_AUDIO_CODEC, None, ["-an"]),
            (None, None, ["-an"]),
            (None, "aac", ["-an"]),
        ],
    )
    def test_get_encoder_audio_codec(
        self, config_audio_codec, stream_audio_codec, expected_audio_cmd
    ) -> None:
        """Test that the correct audio codec is returned."""
        mocked_camera = MockCamera(identifier="test_camera_identifier")
        config = CONFIG
        config[CONFIG_RECORDER][CONFIG_RECORDER_AUDIO_CODEC] = config_audio_codec

        with patch.object(
            Stream, "__init__", MagicMock(spec=Stream, return_value=None)
        ):
            stream = Stream(config, mocked_camera, "test_camera_identifier")
            stream._logger = MagicMock()
            stream._config = config
            assert (
                stream.get_encoder_audio_codec(stream_audio_codec) == expected_audio_cmd
            )

    @pytest.mark.parametrize(
        "username, password, expected_url",
        [
            (
                "test_username",
                "test_password",
                "rtsp://test_username:test_password@test_host:1234/",
            ),
            ("admin", "", "rtsp://admin:@test_host:1234/"),
            (DEFAULT_USERNAME, DEFAULT_PASSWORD, "rtsp://test_host:1234/"),
        ],
    )
    def test_get_stream_url(self, username, password, expected_url) -> None:
        """Test that the correct stream url is returned."""
        mocked_camera = MockCamera(identifier="test_camera_identifier")
        config = dict(CONFIG)
        config[CONFIG_USERNAME] = username
        config[CONFIG_PASSWORD] = password

        with patch.object(
            Stream, "__init__", MagicMock(spec=Stream, return_value=None)
        ):
            stream = Stream(CONFIG, mocked_camera, "test_camera_identifier")
            stream._config = config
            assert stream.get_stream_url(config) == expected_url

    @pytest.mark.parametrize(
        "stream_format, jetson_nano, expected_timeout_option",
        [
            ("rtsp", True, ["-stimeout", "15000000"]),
            ("mjpeg", True, ["-timeout", "5000000"]),
            ("rtmp", True, ["-rw_timeout", "5000000"]),
            ("rtsp", False, ["-timeout", "15000000"]),
        ],
    )
    def test_stream_command_jetson_nano_timeout_option(
        self, monkeypatch, stream_format, jetson_nano, expected_timeout_option
    ) -> None:
        """Test stream-format timeout options on Jetson Nano."""
        config = {
            **CONFIG,
            CONFIG_STREAM_FORMAT: stream_format,
            CONFIG_INPUT_ARGS: None,
            CONFIG_HWACCEL_ARGS: [],
            CONFIG_RTSP_TRANSPORT: DEFAULT_RTSP_TRANSPORT,
        }

        if jetson_nano:
            monkeypatch.setenv(ENV_JETSON_NANO, "true")
        else:
            monkeypatch.delenv(ENV_JETSON_NANO, raising=False)

        with (
            patch.object(Stream, "__init__", MagicMock(spec=Stream, return_value=None)),
            patch.object(Stream, "get_decoder_codec", MagicMock(return_value=[])),
            patch.object(Stream, "copies_video", new=True),
        ):
            stream = Stream(
                config, MockCamera(identifier="test_camera_identifier"), "test_camera"
            )
            stream._config = {**config, CONFIG_RAW_COMMAND: None}
            stream._substream = None
            result = stream.stream_command(config, "h264", "test_stream_url")

        timeout_option_index = result.index(expected_timeout_option[0])
        assert (
            result[timeout_option_index : timeout_option_index + 2]
            == expected_timeout_option
        )

        if jetson_nano and stream_format == "rtsp":
            assert "-timeout" not in result
        if stream_format == "mjpeg":
            assert "-stimeout" not in result
        if stream_format == "rtmp":
            assert "-stimeout" not in result
            assert "-timeout" not in result

    def test_get_stream_information(self):
        """Test that the correct stream information is returned."""
        mocked_camera = MockCamera(identifier="test_camera_identifier")
        config = CONFIG
        config[CONFIG_CODEC] = DEFAULT_CODEC
        config[CONFIG_AUDIO_CODEC] = DEFAULT_AUDIO_CODEC

        with (
            patch.object(Stream, "__init__", MagicMock(spec=Stream, return_value=None)),
            patch.object(
                Stream, "get_stream_url", MagicMock(return_value="test_stream_url")
            ),
        ):
            stream = Stream(config, mocked_camera, "test_camera_identifier")
            mock_ffprobe = MagicMock(spec=FFprobe)
            mock_ffprobe.stream_information.return_value = (
                1920,
                1080,
                30,
                "h264",
                "aac",
            )
            stream._ffprobe = mock_ffprobe
            mock_logger = MagicMock()
            stream._vis = None
            stream._camera_identifier = "test_camera_identifier"
            stream._config = config
            stream._logger = mock_logger

            result = stream.get_stream_information(config)

            assert result.width == 1920
            assert result.height == 1080
            assert result.fps == 30
            assert result.codec == "h264"
            assert result.audio_codec == "aac"

            mock_ffprobe.stream_information.assert_called_once_with(
                "test_stream_url", ANY
            )

    @pytest.mark.parametrize(
        ("serves", "answers", "urls"),
        [
            pytest.param(
                True,
                [(1920, 1080, 25, "h264", None)],
                ["rtsp://127.0.0.1:1/cam"],
                id="shared",
            ),
            pytest.param(
                False,
                [(1920, 1080, 25, "h264", None)],
                ["rtsp://camera/1"],
                id="old_settings",
            ),
            pytest.param(
                True,
                [FFprobeError(b""), (1920, 1080, 25, "h264", None)],
                ["rtsp://127.0.0.1:1/cam", "rtsp://camera/1"],
                id="shared_fails",
            ),
            pytest.param(
                True,
                [FFprobeTimeout(15), (1920, 1080, 25, "h264", None)],
                ["rtsp://127.0.0.1:1/cam", "rtsp://camera/1"],
                id="shared_does_not_answer",
            ),
            pytest.param(
                True,
                [(1920, 1080, 0, "h264", None), (1920, 1080, 25, "h264", None)],
                ["rtsp://127.0.0.1:1/cam", "rtsp://camera/1"],
                id="shared_incomplete",
            ),
        ],
    )
    def test_probe_shares_the_go2rtc_connection(self, serves, answers, urls):
        """The camera is only contacted directly when go2rtc can not answer."""
        config = {
            **CONFIG,
            CONFIG_CODEC: DEFAULT_CODEC,
            CONFIG_AUDIO_CODEC: DEFAULT_AUDIO_CODEC,
        }
        go2rtc = MagicMock(is_running=True)
        go2rtc.serves_source.return_value = serves
        go2rtc.get_restream_rtsp_url.return_value = "rtsp://127.0.0.1:1/cam"
        with (
            patch.object(Stream, "__init__", MagicMock(spec=Stream, return_value=None)),
            patch.object(Stream, "get_stream_url", return_value="rtsp://camera/1"),
        ):
            stream = Stream(config, MockCamera(identifier="cam"), "cam")
            stream._vis = MagicMock(data={"go2rtc": go2rtc})
            stream._camera_identifier = "cam"
            stream._config = config
            stream._logger = MagicMock()
            stream._ffprobe = MagicMock(spec=FFprobe)
            stream._ffprobe.stream_information.side_effect = answers
            result = stream.get_stream_information(config)
        calls = stream._ffprobe.stream_information.call_args_list
        assert [call.args[0] for call in calls] == urls
        assert result.fps == 25
        # Everything else keeps using the address of the camera
        assert result.url == "rtsp://camera/1"

    def test_get_stream_information_missing_parameters(self):
        """Test that StreamInformationError is raised when parameters are missing."""
        mocked_camera = MockCamera(identifier="test_camera_identifier")
        config = CONFIG
        config[CONFIG_CODEC] = DEFAULT_CODEC
        config[CONFIG_AUDIO_CODEC] = DEFAULT_AUDIO_CODEC

        with (
            patch.object(Stream, "__init__", MagicMock(spec=Stream, return_value=None)),
            patch.object(
                Stream, "get_stream_url", MagicMock(return_value="test_stream_url")
            ),
        ):
            stream = Stream(config, mocked_camera, "test_camera_identifier")
            mock_ffprobe = MagicMock(spec=FFprobe)
            mock_ffprobe.stream_information.return_value = (
                None,
                1080,
                30,
                "h264",
                "mp4",
            )
            stream._ffprobe = mock_ffprobe
            mock_logger = MagicMock()
            stream._vis = None
            stream._camera_identifier = "test_camera_identifier"
            stream._config = config
            stream._logger = mock_logger

            with pytest.raises(StreamInformationError) as excinfo:
                stream.get_stream_information(config)

            assert "Width: None Height: 1080 FPS: 30 Codec: h264" in str(excinfo.value)

            mock_ffprobe.stream_information.assert_called_once_with(
                "test_stream_url", ANY
            )

    @pytest.mark.parametrize(
        ("guessed", "expected"), [("25/1", 25), ("60/1", 60), ("100/1", 25)]
    )
    def test_ffprobe_stream_information_r_frame_rate_fallback(self, guessed, expected):
        """Without an average there is only a guess, and it can be far too high."""
        ffprobe = FFprobe(CONFIG, "test_camera_identifier", attempt=1)
        mock_output = {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 1280,
                    "height": 720,
                    "avg_frame_rate": "0/1",
                    "r_frame_rate": guessed,
                }
            ]
        }
        with patch.object(
            FFprobe, "run_ffprobe", MagicMock(return_value=mock_output)
        ):
            width, height, fps, codec, audio_codec = ffprobe.stream_information(
                "rtsp://test_host:554/unicast/c13/s0/live", CONFIG
            )

        assert (width, height, fps, codec, audio_codec) == (
            1280,
            720,
            expected,
            "h264",
            None,
        )

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            *((codec, "copy") for codec in ("h264", "hevc", "av1", "vp9")),
            # The name of a decoder, which a camera can have in its settings
            ("hevc_cuvid", "copy"),
            # Browsers do not play them, or nobody knows
            *((codec, "chip") for codec in ("mjpeg", "mpeg4", "mp4v", "h263", "vp8")),
        ],
    )
    @pytest.mark.parametrize("saved", [UNDEFINED, "libx264", "libx265", "h264", "hevc"])
    def test_tns_copies_whatever_plays(self, source, expected, saved) -> None:
        """What older versions saved does not matter any more."""
        old_args = ["-preset", "veryfast", "-crf", "26", "-tag:v", "hvc1"]
        stream = _recording_stream(source, saved, output_args=["-movflags", "x"])
        stream._config[CONFIG_RECORDER][CONFIG_RECORDER_OUPTUT_ARGS] += old_args
        with patch(f"{MODULE}.h264_encoder", return_value=CHIP) as find:
            args = stream.encoder_codec_args()
            filters = stream.recorder_video_filter_args()
            keyframes = stream.force_keyframe_args()
            assert stream.copies_video is (expected == "copy")
            assert stream.recorder_output_args() == ["-movflags", "x"]
        if expected == "copy":
            assert args == ["-c:v", "copy"]
            assert filters == keyframes == []
            # Trying the encoders takes time, and most cameras do not need one
            find.assert_not_called()
        else:
            assert args == ["-device", "0", "-c:v", "chip", "-q", "23"]
            assert filters[1].endswith("format=nv12,hwupload")
            assert keyframes == ["-force_key_frames", KEYFRAMES, "-idr", "1"]

    @pytest.mark.parametrize(
        ("codec", "restreamed"),
        [("h264", True), ("mjpeg", True), ("mpeg4", False), ("mp4v", False)],
    )
    def test_go2rtc_does_not_pass_mpeg4_on(self, codec, restreamed) -> None:
        """It offers the sound alone, so a recorder would wait forever."""
        stream = _recording_stream(codec, UNDEFINED)
        url = "rtsp://127.0.0.1:8554/gate"
        with patch.object(stream, "_resolve_go2rtc_restream_url", return_value=url):
            found = stream._restream_url_of(stream._mainstream)
        assert found == (url if restreamed else None)

    def test_mjpeg_transport_is_converted(self) -> None:
        """Whatever the probe says about it."""
        stream = _recording_stream("h264", UNDEFINED)
        stream._config[CONFIG_STREAM_FORMAT] = "mjpeg"
        with patch(f"{MODULE}.h264_encoder", return_value=CHIP):
            assert stream.encoder_codec == "chip"

    def test_filters_of_the_user_need_an_encoder(self) -> None:
        """FFmpeg does not start with a filter for video that is copied."""
        stream = _recording_stream("h264", "libx264", filters=["hflip"])
        with patch(f"{MODULE}.h264_encoder", return_value=CHIP):
            assert stream.encoder_codec == "chip"
            filters = stream.recorder_video_filter_args()[1]
        assert filters.startswith("hflip,")
        assert filters.endswith(",format=nv12,hwupload")
        with patch(f"{MODULE}.h264_encoder", return_value=None):
            assert stream.encoder_codec == "copy"
            assert stream.recorder_video_filter_args() == []

    def test_pc_without_an_encoder_still_records(self) -> None:
        """The warning names the camera, and comes once."""
        stream = _recording_stream("mjpeg", UNDEFINED)
        with patch(f"{MODULE}.h264_encoder", return_value=None):
            for _ in range(3):
                assert stream.encoder_codec_args() == ["-c:v", "copy"]
                assert stream.copies_video
                assert stream.force_keyframe_args() == []
        warning = stream._logger.warning  # type: ignore[attr-defined]
        warning.assert_called_once()
        assert stream._camera_identifier in warning.call_args.args

    @pytest.mark.parametrize("source", ["h264", "mjpeg"])
    def test_encoder_of_the_user(self, source) -> None:
        """It stays, unless this FFmpeg does not have it."""
        stream = _recording_stream(source, "h264_nvenc", output_args=["-crf", "23"])
        with (
            patch(f"{MODULE}.h264_encoder", return_value=CHIP),
            patch(f"{MODULE}.ffmpeg_lacks_encoder", return_value=False),
        ):
            assert stream.encoder_codec_args() == ["-c:v", "h264_nvenc"]
            assert stream.recorder_output_args() == ["-crf", "23"]
        with (
            patch(f"{MODULE}.h264_encoder", return_value=CHIP),
            patch(f"{MODULE}.ffmpeg_lacks_encoder", return_value=True),
        ):
            assert stream.encoder_codec == ("copy" if source == "h264" else "chip")
        warning = stream._logger.warning  # type: ignore[attr-defined]
        assert stream._camera_identifier in warning.call_args.args

    def test_ffmpeg_tells_which_encoders_it_lacks(self) -> None:
        """An FFmpeg that does not answer is not a reason to change anything."""
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            pytest.skip("FFmpeg is not installed")
        assert ffmpeg_lacks_encoder(ffmpeg, "libnever264")
        assert not ffmpeg_lacks_encoder(ffmpeg, "mjpeg")
        assert not ffmpeg_lacks_encoder("/does/not/exist/ffmpeg", "mjpeg")

    @pytest.mark.parametrize(
        ("source", "codec", "raw_command", "copies"),
        [
            ("h264", UNDEFINED, None, True),
            ("mpeg4", "copy", None, True),
            # Nobody knows what somebody's own command does
            ("h264", "copy", "ffmpeg -i rtsp://cam -c copy out.mp4", False),
        ],
    )
    def test_copies_video(self, source, codec, raw_command, copies) -> None:
        """Asking whether the recording is a copy does not fill the log."""
        stream = _recording_stream(source, codec)
        stream._config[CONFIG_RAW_COMMAND] = raw_command
        assert stream.copies_video is copies
        stream._logger.warning.assert_not_called()  # type: ignore[attr-defined]

    def _probed_again(self, stream, codec, audio=None, ran_for=100.0) -> bool:
        now = MagicMock(codec=codec, audio_codec=audio)
        with (
            patch(
                f"{MODULE}.h264_encoder",
                side_effect=lambda _path, index=0: [CHIP, OTHER, None][index],
            ),
            patch.object(stream, "get_stream_information", return_value=now),
        ):
            return stream.check_format_again(ran_for)

    def test_camera_changes_its_format(self) -> None:
        """Somebody changed its settings while TNS was recording."""
        stream = _recording_stream("h264", UNDEFINED)
        stream._mainstream.audio_codec = None
        # Both are copied, so the recorder can go on
        assert not self._probed_again(stream, "hevc")
        assert self._probed_again(stream, "mjpeg")
        assert not stream.copies_video
        assert not self._probed_again(stream, "mjpeg")
        # MP4 does not take this sound, so the recorder would fail
        assert self._probed_again(stream, "mjpeg", "pcm_mulaw")
        assert self._probed_again(stream, "h264", "pcm_mulaw")
        assert stream.copies_video

    @pytest.mark.parametrize(
        "error", [FFprobeError("cam"), FFprobeTimeout(5), DeviceUnreachable("cam", 1, bool)]
    )
    def test_camera_that_does_not_answer_changes_nothing(self, error) -> None:
        """It is just away, which happens all the time."""
        stream = _recording_stream("mjpeg", UNDEFINED)
        with (
            patch(f"{MODULE}.h264_encoder", return_value=CHIP),
            patch.object(stream, "get_stream_information", side_effect=error),
        ):
            for _ in range(5):
                assert not stream.check_format_again(1.0)
        assert stream._encoder_index == 0

    def test_encoder_that_fails_with_a_camera(self) -> None:
        """The camera answers, but the recorder ends at once each time."""
        stream = _recording_stream("mjpeg", UNDEFINED)
        stream._mainstream.audio_codec = None
        assert not self._probed_again(stream, "mjpeg", ran_for=2)
        # That one worked for a while, so it was something else
        assert not self._probed_again(stream, "mjpeg", ran_for=60)
        assert not self._probed_again(stream, "mjpeg", ran_for=2)
        assert self._probed_again(stream, "mjpeg", ran_for=2)
        assert stream._encoder_index == 1
        # No other one is left, and a copy is better than nothing
        assert not self._probed_again(stream, "mjpeg", ran_for=2)
        assert self._probed_again(stream, "mjpeg", ran_for=2)
        with patch(f"{MODULE}.h264_encoder", return_value=None):
            assert stream.copies_video

    @pytest.mark.parametrize(
        ("has_sub_stream", "raw_command", "sub_raw_command", "possible"),
        [
            (True, None, None, True),
            (False, None, None, False),
            (True, "ffmpeg -i rtsp://cam -c copy out.mp4", None, False),
            (True, None, "ffmpeg -i rtsp://cam/sub -f rawvideo -", False),
        ],
    )
    def test_can_record_sub_stream(
        self, has_sub_stream, raw_command, sub_raw_command, possible
    ) -> None:
        """Somebody's own command can not be pointed to another stream."""
        stream = _recording_stream("h264", UNDEFINED)
        stream._substream = MagicMock() if has_sub_stream else None
        stream._config[CONFIG_RAW_COMMAND] = raw_command
        stream._config[CONFIG_SUBSTREAM] = {CONFIG_RAW_COMMAND: sub_raw_command}
        assert stream.can_record_sub_stream is possible

    def test_recorded_stream_decides_how_it_is_saved(self) -> None:
        """The two streams of a camera often differ in codec and frame rate."""
        stream = _recording_stream("hevc", UNDEFINED)
        stream._substream = MagicMock(
            codec="mpeg4", fps=7, config={CONFIG_STREAM_FORMAT: "rtsp"}
        )
        assert stream.recorded_stream is stream._mainstream
        assert stream.encoder_codec == "copy"
        stream.records_sub_stream = True
        assert stream.recorded_stream is stream._substream
        with patch(f"{MODULE}.h264_encoder", return_value=CHIP):
            assert stream.encoder_codec == "chip"
            assert not stream.copies_video

        stream._config[CONFIG_RECORDER][CONFIG_RECORDER_CODEC] = "copy"
        stream._config[CONFIG_RECORDER][CONFIG_RECORDER_TIMESTAMPS] = "arrival"
        with patch(f"{MODULE}.ffmpeg_supports_setts", return_value=True):
            assert "(1/(7*TB))" in stream.timestamp_smoothing_args()[1]
        assert not stream.is_mjpeg_stream
        stream._substream.config[CONFIG_STREAM_FORMAT] = "mjpeg"
        assert stream.is_mjpeg_stream

    def test_timestamp_smoothing_only_for_copied_rtsp(self) -> None:
        """The filter is used for copied streams with a known frame rate."""
        with patch(f"{MODULE}.ffmpeg_supports_setts", return_value=True):
            args = _recording_stream("h264", UNDEFINED).timestamp_smoothing_args()
            assert args[0] == "-bsf:v"
            assert args[1].startswith("setts=ts=")
            for stream in (
                _recording_stream("h264", "h264_nvenc"),
                _recording_stream("h264", UNDEFINED, fps=0),
                _recording_stream("h264", UNDEFINED, input_args=["-re"]),
            ):
                assert stream.timestamp_smoothing_args() == []
        with patch(f"{MODULE}.ffmpeg_supports_setts", return_value=False):
            stream = _recording_stream("h264", UNDEFINED)
            assert stream.timestamp_smoothing_args() == []

    @pytest.mark.parametrize(
        ("changes", "expected"),
        [
            ({}, True),
            ({"timestamps": None}, True),
            ({"timestamps": "auto"}, True),
            ({"timestamps": "arrival"}, False),
            ({"codec": "h264_nvenc"}, False),
            ({"input_args": ["-re"]}, False),
            ({"has_sub_stream": False}, False),
            ({"gave_up": True}, False),
            ({"supported": False}, False),
        ],
    )
    def test_when_recordings_get_camera_times(self, changes, expected) -> None:
        """Everywhere else the arrival times stay."""
        stream = _recording_stream(
            "h264",
            changes.get("codec", UNDEFINED),
            input_args=changes.get("input_args"),
        )
        recorder = stream._config[CONFIG_RECORDER]
        if timestamps := changes.get("timestamps", "camera"):
            recorder[CONFIG_RECORDER_TIMESTAMPS] = timestamps
        stream._substream = MagicMock() if changes.get("has_sub_stream", True) else None
        stream.gave_up_camera_times = changes.get("gave_up", False)
        supported = changes.get("supported", True)
        with (
            patch(f"{MODULE}.ffmpeg_supports_setts", return_value=supported),
            patch(f"{MODULE}.ffmpeg_knows_arrival_times", return_value=supported),
            patch.object(Stream, "get_decoder_codec", return_value=[]),
        ):
            assert stream.records_camera_times is expected
            uses_arrival = "-use_wallclock_as_timestamps" in stream.stream_command(
                {**stream._config, CONFIG_RTSP_TRANSPORT: "tcp"},
                "h264",
                "url",
                from_go2rtc=True,
            )
            assert uses_arrival is not (expected or "input_args" in changes)
            assert ("frag_discont" in " ".join(stream.recorder_time_args())) is (
                expected or (supported and "codec" in changes)
            )

    def test_recorder_outlasts_go2rtc(self) -> None:
        """Otherwise both would connect again, and more would be lost."""
        stream = _recording_stream("h264", UNDEFINED)
        config = {**stream._config, CONFIG_RTSP_TRANSPORT: "tcp"}
        for from_go2rtc, seconds in ((False, 15), (True, 20)):
            with patch.object(Stream, "get_decoder_codec", return_value=[]):
                command = stream.stream_command(
                    config, "h264", "url", from_go2rtc=from_go2rtc
                )
            timeout = command[command.index("-timeout") + 1]
            assert timeout == str(seconds * 10**6)
        assert seconds > CAMERA_SILENCE_SECONDS

    @pytest.mark.parametrize(
        ("codec", "expected"),
        [("aac", ["-c:a", "copy", "-bsf:a"]), ("pcm_alaw", ["-c:a", "aac", "-af"])],
    )
    def test_sound_follows_the_clock_of_the_camera_too(self, codec, expected) -> None:
        """Otherwise it would drift away from the picture."""
        stream = _recording_stream("h264", UNDEFINED)
        stream._mainstream.audio_codec = codec
        stream._substream = MagicMock()
        stream._config[CONFIG_RECORDER] |= {
            CONFIG_RECORDER_TIMESTAMPS: "camera",
            CONFIG_RECORDER_AUDIO_CODEC: DEFAULT_RECORDER_AUDIO_CODEC,
            CONFIG_RECORDER_AUDIO_FILTERS: [],
        }
        with (
            patch(f"{MODULE}.ffmpeg_supports_setts", return_value=True),
            patch(f"{MODULE}.ffmpeg_knows_arrival_times", return_value=True),
        ):
            assert stream.recorder_audio_args()[:3] == expected

    def test_camera_clock_repairs_only_what_can_not_be_true(self, tmp_path) -> None:
        """A camera that connects again counts from another number."""
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg or not ffmpeg_supports_setts(ffmpeg):
            pytest.skip("FFmpeg with setts is not installed")
        # 0.6 s, a jump by four hours, 0.6 s, back to the start, one time twice
        broken = (
            "N*0.04/TB+if(between(N,15,29),14400/TB,0)"
            "-if(gte(N,30),1/TB,0)-if(eq(N,40),0.04/TB,0)"
        )
        times = _filtered_times(
            ffmpeg,
            ["setts=ts=" + broken.replace(",", "\\,")]
            + [f"setts=ts={_camera_clock('DTS', 'PREV_INDTS', 'PREV_OUTDTS')}"],
            seconds=1.8,
        )
        assert len(times) == 45
        steps = [later - earlier for earlier, later in pairwise(times)]
        assert min(steps) > 0
        assert max(steps) < 1
        usual = [step for step in steps if step == pytest.approx(0.04, abs=0.002)]
        assert len(usual) >= 41

    def test_picture_without_a_time_does_not_spoil_the_others(self) -> None:
        """Without a time for the first one, a converted recorder failed."""
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            pytest.skip("FFmpeg is not installed")
        stream = _recording_stream("h264", "h264_nvenc")
        stream._config[CONFIG_RECORDER][CONFIG_RECORDER_VIDEO_FILTERS] = []
        with patch(f"{MODULE}.ffmpeg_knows_arrival_times", return_value=True):
            own_filter = stream.recorder_video_filter_args()[1]
        now = time.time()
        result = subprocess.run(
            [ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x64:r=25:d=1"]
            + ["-vf", f"setpts=if(eq(N\\,0)\\,NAN\\,PTS+{now}/TB),{own_filter}"]
            + ["-fps_mode", "passthrough", "-enc_time_base", "1:1000", "-copyts"]
            + ["-c:v", "rawvideo", "-f", "framecrc", "-"],
            check=True,
            capture_output=True,
            text=True,
        )
        times = [
            int(line.split(",")[2]) / 1000
            for line in result.stdout.splitlines()
            if line[0] != "#"
        ]
        assert len(times) == 25
        assert min(times) > now - 5

    def test_missing_ffmpeg_has_no_smoothing(self) -> None:
        """An unusable FFmpeg disables the filter instead of failing."""
        assert ffmpeg_supports_setts("/does/not/exist/ffmpeg") is False

    def test_smoothing_spreads_bunched_frames(self, tmp_path) -> None:
        """Frames that arrive in bunches are recorded evenly, real gaps are kept."""
        ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ffmpeg or not ffprobe or not ffmpeg_supports_setts(ffmpeg):
            pytest.skip("FFmpeg with setts is not installed")
        source, output = str(tmp_path / "in.mkv"), str(tmp_path / "out.mkv")
        # 25 fps delivered in bunches of 25 frames, then a 20 second outage.
        arrival = "(floor(N/25)+if(gte(N,250),20,0))/TB+mod(N,25)"
        make = [ffmpeg, "-v", "error", "-f", "lavfi", "-i"]
        make += ["testsrc=s=64x64:r=25:d=20", "-c:v", "mpeg4"]
        make += ["-enc_time_base", "1/1000", "-bsf:v"]
        make += ["setts=ts=" + arrival.replace(",", "\\,"), source]
        subprocess.run(make, check=True)
        smooth = _recording_stream("h264", UNDEFINED).timestamp_smoothing_args()
        copy = [ffmpeg, "-v", "error", "-i", source, "-c", "copy"]
        subprocess.run([*copy, *smooth, output], check=True)

        def gaps(path: str) -> list[float]:
            probe = [ffprobe, "-v", "error", "-show_entries", "packet=pts_time"]
            out = subprocess.run(
                [*probe, "-of", "csv=p=0", path],
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            times = [float(line.strip(",")) for line in out.split()]
            assert len(times) == 500
            return sorted(b - a for a, b in pairwise(times))

        assert gaps(source)[-2] > 0.9
        smoothed = gaps(output)
        assert smoothed[-2] < 0.15
        assert 18 < smoothed[-1] < 22


@pytest.mark.parametrize("claimed", [10, 25, 60, 100])
def test_smoothing_follows_a_camera_that_claims_too_much(claimed: int) -> None:
    """A recorder channel sends 20 frames per second unevenly and claims 100."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not ffmpeg_supports_setts(ffmpeg):
        pytest.skip("FFmpeg with setts is not installed")
    # Steps of 80, 40, 40 and 40 ms, as measured
    arrival = "(floor(N/4)*0.2+if(eq(mod(N,4),0),0,0.04+mod(N,4)*0.04))/TB"
    times = _filtered_times(
        ffmpeg,
        [
            "setts=ts=" + arrival.replace(",", "\\,"),
            f"setts=ts={_smoothing(claimed, 'DTS', 'PREV_OUTDTS')}",
        ],
        24,
    )
    steps = [later - earlier for earlier, later in pairwise(times)]
    assert max(steps) < 0.12
    # No faster and no slower than the camera, apart from getting in step
    assert times[-1] - times[len(times) // 2] == pytest.approx(
        (len(times) - 1 - len(times) // 2) / 20, rel=0.1
    )


def _filtered_times(ffmpeg: str, filters: list[str], seconds: float) -> list[float]:
    """Return the times of a video after bitstream filters, one after the other."""
    result = subprocess.run(
        [ffmpeg, "-v", "error", "-f", "lavfi", "-i"]
        + [f"testsrc=s=64x64:r=25:d={seconds}", "-c:v", "mpeg4", "-g", "1"]
        + ["-bsf:v", ",".join(filters), "-f", "framecrc", "-"],
        check=True,
        capture_output=True,
        text=True,
    )
    lines = result.stdout.splitlines()
    timebase = next(line for line in lines if line.startswith("#tb"))
    numerator, denominator = timebase.split(":")[1].strip().split("/")
    return [
        int(line.split(",")[1]) * int(numerator) / int(denominator)
        for line in lines
        if line[0] != "#"
    ]


def _recording_stream(
    source, codec, filters=(), output_args=(), *, fps=25, input_args=None
) -> Stream:
    stream = Stream.__new__(Stream)
    stream._logger = MagicMock()
    stream._camera_identifier = "gate"
    stream._substream = None
    stream._mainstream = MagicMock(codec=source, fps=fps, audio_codec=None)
    stream._config = {
        CONFIG_STREAM_FORMAT: "rtsp",
        CONFIG_INPUT_ARGS: input_args,
        CONFIG_RAW_COMMAND: None,
        CONFIG_RECORDER: {
            CONFIG_RECORDER_CODEC: codec,
            CONFIG_RECORDER_AUDIO_CODEC: DEFAULT_RECORDER_AUDIO_CODEC,
            CONFIG_RECORDER_AUDIO_FILTERS: [],
            CONFIG_RECORDER_VIDEO_FILTERS: list(filters),
            CONFIG_RECORDER_OUPTUT_ARGS: list(output_args),
        },
    }
    return stream
