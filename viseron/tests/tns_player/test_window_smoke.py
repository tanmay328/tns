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
