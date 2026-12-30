"""TNS Player opens and plays synthetic H.264 and H.265 TNS Video files.

Needs PySide6 (requirements-player.txt) and FFmpeg; skipped without them. The server
test environment has no Qt, so run it with the player environment:
``pytest --noconftest tests/tns_player/test_window_smoke.py``.
"""

from __future__ import annotations

import os
import shutil
import subprocess

import pytest

pytest.importorskip("PySide6.QtMultimedia")
FFMPEG = shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="FFmpeg is not installed")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_MEDIA_BACKEND", "ffmpeg")

from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: E402
    Ed25519PrivateKey,
)
from PySide6.QtCore import QCoreApplication, QElapsedTimer  # noqa: E402
from PySide6.QtMultimedia import QMediaPlayer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tns_player.session import Verdict  # noqa: E402
from tns_player.window import PlayerWindow  # noqa: E402
from tnsv import write_tnsv  # noqa: E402

PASSWORD = "correct horse"


@pytest.fixture(scope="module", name="app")
def fixture_app():
    return QApplication.instance() or QApplication([])


def _clip(tmp_path, encoder: str) -> str:
    path = str(tmp_path / f"{encoder}.mkv")
    subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
         "testsrc=size=640x360:rate=15:duration=2", "-c:v", encoder,
         "-pix_fmt", "yuv420p", "-y", path],
        check=True,
    )
    return path


def _wait(condition, milliseconds: int = 10_000) -> bool:
    timer = QElapsedTimer()
    timer.start()
    while not condition() and timer.elapsed() < milliseconds:
        QCoreApplication.processEvents()
    return condition()


@pytest.mark.parametrize("encoder", ["libx264", "libx265"])
@pytest.mark.parametrize("password", [None, PASSWORD])
@pytest.mark.usefixtures("app")
def test_plays_tnsv(tmp_path, monkeypatch, encoder, password) -> None:
    source = _clip(tmp_path, encoder)
    target = str(tmp_path / "clip.tnsv")
    write_tnsv(source, target, {"camera": {"name": "Synthetic"},
                                "from": "2026-01-01T00:00:00+00:00", "gaps": []},
               Ed25519PrivateKey.generate(), password, scrypt_n=2**10)
    from PySide6.QtWidgets import QInputDialog  # noqa: PLC0415

    monkeypatch.setattr(
        QInputDialog, "getText", lambda *_args, **_kwargs: (PASSWORD, True)
    )
    window = PlayerWindow()
    window.open_file(target)
    loaded = (
        QMediaPlayer.MediaStatus.LoadedMedia,
        QMediaPlayer.MediaStatus.BufferedMedia,
        QMediaPlayer.MediaStatus.BufferingMedia,
        QMediaPlayer.MediaStatus.EndOfMedia,
    )
    assert _wait(lambda: window.player.mediaStatus() in loaded)
    assert _wait(lambda: window.player.duration() > 0)
    assert window.session.verdict is Verdict.VERIFIED
    folder = os.path.dirname(window.session.video_path)
    window.close_file()
    assert not os.path.exists(folder)
    window.deleteLater()


@pytest.mark.usefixtures("app")
def test_seeks_skips_and_steps(tmp_path) -> None:
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtTest import QTest  # noqa: PLC0415

    source = str(tmp_path / "long.mkv")
    subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
         "testsrc=size=640x360:rate=15:duration=30", "-c:v", "libx264",
         "-g", "30", "-pix_fmt", "yuv420p", "-y", source],
        check=True,
    )
    target = str(tmp_path / "long.tnsv")
    write_tnsv(source, target, {"camera": {"name": "Synthetic"},
                                "from": "2026-01-01T00:00:00+00:00", "gaps": [],
                                "video": {"fps": 15}},
               Ed25519PrivateKey.generate(), None, scrypt_n=2**10)
    window = PlayerWindow()
    window.show()
    window.activateWindow()
    window.open_file(target)
    player = window.player
    assert _wait(lambda: player.duration() > 25_000 and player.isSeekable())
    window.toggle_play()
    assert _wait(
        lambda: player.playbackState() == QMediaPlayer.PlaybackState.PausedState
    )

    def near(expected: int, slack: int = 600) -> bool:
        """The position and the picture shown both moved there."""

        def shown() -> int:
            return window.video.videoSink().videoFrame().startTime() // 1000

        return _wait(
            lambda: abs(player.position() - expected) <= slack
            and abs(shown() - expected) <= slack,
            5_000,
        )

    slider = window.slider
    QTest.mouseClick(
        slider, Qt.MouseButton.LeftButton, pos=QPoint(slider.width() * 3 // 4,
                                                      slider.height() // 2)
    )
    expected = slider.value()
    assert abs(expected - player.duration() * 3 // 4) < player.duration() // 10
    assert near(expected), (player.position(), expected)

    # A button that was clicked last must not take the keys of the player
    QTest.mouseClick(window.skip_back_button, Qt.MouseButton.LeftButton)
    assert near(expected - 10_000)
    QTest.keyClick(window, Qt.Key.Key_Right)
    assert near(expected), player.position()
    QTest.keyClick(slider, Qt.Key.Key_Left)
    assert near(expected - 10_000), player.position()
    QTest.mouseClick(window.skip_forward_button, Qt.MouseButton.LeftButton)
    assert near(expected)

    before = player.position()
    QTest.keyClick(window, Qt.Key.Key_Period)
    assert _wait(lambda: player.position() > before, 5_000)
    assert player.position() - before < 200
    assert player.playbackState() == QMediaPlayer.PlaybackState.PausedState
    QTest.mouseClick(window.back_button, Qt.MouseButton.LeftButton)
    assert near(before, 100)

    QTest.mouseClick(slider, Qt.MouseButton.LeftButton, pos=QPoint(1, 1))
    assert near(0)
    QTest.keyClick(window, Qt.Key.Key_Left)
    assert near(0)
    window.close_file()
    window.deleteLater()
