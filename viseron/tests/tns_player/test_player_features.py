"""Every control of TNS Player, used like a person uses it.

The list follows what the players of Milestone, Genetec and Dahua offer for
exported video (CLAUDE.md rule 6, DECISION-026). After every jump both the
position and the picture shown are compared, not only an internal value.

Needs PySide6 (requirements-player.txt) and FFmpeg. Run it with the player
environment: ``pytest --noconftest tests/tns_player/test_player_features.py``.
With ``TNS_PLAYER_REAL_FILE`` (and ``TNS_PLAYER_REAL_PASSWORD`` for a locked
file) the general tests also run on a file made from real recordings.
"""

from __future__ import annotations

import datetime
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
from PySide6.QtCore import (  # noqa: E402
    QCoreApplication,
    QElapsedTimer,
    QMimeData,
    QPoint,
    QPointF,
    Qt,
    QUrl,
)
from PySide6.QtGui import QDropEvent, QImage, QWheelEvent  # noqa: E402
from PySide6.QtMultimedia import QMediaPlayer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QFileDialog,
    QInputDialog,
    QMessageBox,
)

from tns_player import window as window_module  # noqa: E402
from tns_player.window import NO_SOUND, SPEEDS, PlayerWindow  # noqa: E402
from tnsv import write_tnsv  # noqa: E402

START = datetime.datetime(2026, 1, 1, 10, 0, tzinfo=datetime.timezone.utc)
INDIA = datetime.timezone(datetime.timedelta(minutes=330))
PASSWORD = "correct horse"
REAL_FILE = os.environ.get("TNS_PLAYER_REAL_FILE")
REAL_PASSWORD = os.environ.get("TNS_PLAYER_REAL_PASSWORD") or None
LEFT = Qt.MouseButton.LeftButton


@pytest.fixture(scope="module", name="app")
def fixture_app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def no_message_boxes(monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *_a, **_k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *_a, **_k: None)


def _wait(condition, milliseconds: int = 10_000) -> bool:
    timer = QElapsedTimer()
    timer.start()
    while not condition() and timer.elapsed() < milliseconds:
        QCoreApplication.processEvents()
    return condition()


def _pause_for(milliseconds: int) -> None:
    _wait(lambda: False, milliseconds)


def _clip(folder, name: str, *, seconds: int = 30, size: str = "640x360",
          audio: bool = False, encoder: str = "libx264") -> str:
    path = str(folder / f"{name}.mkv")
    command = [FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
               f"testsrc=size={size}:rate=15:duration={seconds}"]
    if audio:
        command += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                    "-c:a", "aac"]
    command += ["-c:v", encoder, "-g", "15", "-pix_fmt", "yuv420p", "-y", path]
    subprocess.run(command, check=True)
    return path


def _tnsv(folder, source: str, *, seconds: int = 30, gaps=(), password=None,
          size: str = "640x360") -> str:
    width, height = (int(part) for part in size.split("x"))
    missing = sum((end - start for start, end in gaps), datetime.timedelta())
    manifest = {
        "camera": {"identifier": "gate", "name": "Front Gate"},
        "from": START.isoformat(),
        "to": (START + datetime.timedelta(seconds=seconds) + missing).isoformat(),
        "utc_offset_minutes": 330,
        "video": {"codec": "h264", "width": width, "height": height, "fps": 15},
        "gaps": [{"from": s.isoformat(), "to": e.isoformat()} for s, e in gaps],
    }
    target = str(folder / f"{os.path.basename(source)}.tnsv")
    write_tnsv(source, target, manifest, Ed25519PrivateKey.generate(), password,
               scrypt_n=2**10)
    return target


def _open(path: str, password: str | None = None) -> PlayerWindow:
    window = PlayerWindow()
    window.resize(1280, 760)
    window.show()
    window.activateWindow()
    window.open_file(path, password)
    assert _wait(lambda: window.player.duration() > 0 and window.player.isSeekable())
    assert _wait(lambda: not window.picture().isNull())
    assert _wait(lambda: window.video.item.boundingRect().width() > 0)
    window.player.pause()
    assert _wait(
        lambda: window.player.playbackState() == QMediaPlayer.PlaybackState.PausedState
    )
    return window


def _shown(window: PlayerWindow) -> int:
    return window.video.videoSink().videoFrame().startTime() // 1000


def _near(window: PlayerWindow, expected: int, slack: int = 700) -> bool:
    """Both the position and the picture shown arrived there."""
    return _wait(
        lambda: abs(window.player.position() - expected) <= slack
        and abs(_shown(window) - expected) <= slack,
        6_000,
    )


def _close(window: PlayerWindow) -> None:
    folder = (
        os.path.dirname(window.session.video_path)
        if window.session is not None and window.session.video_path
        else None
    )
    window.close_file()
    if folder:
        assert not os.path.exists(folder), "the unpacked video was left behind"
    window.deleteLater()
    QCoreApplication.processEvents()


@pytest.fixture(scope="module", name="clips")
def fixture_clips(tmp_path_factory):
    folder = tmp_path_factory.mktemp("clips")
    long = _clip(folder, "long", seconds=120, size="320x240")
    gap_clip = _clip(folder, "gaps", seconds=30)
    one = START + datetime.timedelta(seconds=10)
    two = START + datetime.timedelta(seconds=80)
    return {
        "plain": _tnsv(folder, _clip(folder, "plain", audio=True)),
        "locked": _tnsv(folder, _clip(folder, "locked"), password=PASSWORD),
        "silent": _tnsv(folder, _clip(folder, "silent")),
        "long": _tnsv(folder, long, seconds=120, size="320x240"),
        "small": _tnsv(folder, _clip(folder, "small", size="176x144"),
                       size="176x144"),
        "hevc": _tnsv(folder, _clip(folder, "hevc", encoder="libx265")),
        # 10 s, then 1 minute missing, 10 s, then 30 s missing, 10 s
        "gaps": _tnsv(folder, gap_clip, gaps=[
            (one, one + datetime.timedelta(seconds=60)),
            (two, two + datetime.timedelta(seconds=30)),
        ]),
    }


GENERAL = ["plain", "hevc"] + (["real"] if REAL_FILE else [])


@pytest.fixture(name="general")
def fixture_general(request, clips):
    if request.param == "real":
        return REAL_FILE, REAL_PASSWORD
    return clips[request.param], None


def _general(argument):
    return pytest.mark.parametrize("general", GENERAL, indirect=True)(argument)


# Opening


@pytest.mark.usefixtures("app")
def test_open_from_menu_and_by_dropping(clips, monkeypatch) -> None:
    window = PlayerWindow()
    window.show()
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *_a, **_k: (clips["plain"], "")
    )
    menu = window.menuBar().actions()[0].menu()
    open_action = next(a for a in menu.actions() if a.text() == "&Open...")
    open_action.trigger()
    assert _wait(lambda: window.player.duration() > 0)
    assert "Verified" in window.badge.text()

    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(clips["silent"])])
    drop = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, data, LEFT,
                      Qt.KeyboardModifier.NoModifier)
    window.dropEvent(drop)
    same = os.path.normcase(os.path.normpath(clips["silent"]))
    assert _wait(lambda: os.path.normcase(os.path.normpath(window.session.path)) == same
                 and window.player.duration() > 0)
    assert "silent" in window.windowTitle()
    _close(window)


@pytest.mark.usefixtures("app")
def test_password_three_tries_then_locked(clips, monkeypatch) -> None:
    answers = iter(["wrong one", "wrong two", "wrong three"])
    monkeypatch.setattr(
        QInputDialog, "getText", lambda *_a, **_k: (next(answers), True)
    )
    window = PlayerWindow()
    window.show()
    window.open_file(clips["locked"])
    assert _wait(lambda: "too often" in window.badge.text())
    assert window.player.source().isEmpty()
    _close(window)

    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: (PASSWORD, True))
    window = _open(clips["locked"])
    assert "Verified" in window.badge.text()
    _close(window)


@pytest.mark.usefixtures("app")
def test_changed_file_is_not_played(clips, tmp_path) -> None:
    changed = str(tmp_path / "changed.tnsv")
    data = bytearray(open(clips["plain"], "rb").read())  # noqa: SIM115
    data[-5000] ^= 0xFF
    with open(changed, "wb") as file:
        file.write(data)
    window = PlayerWindow()
    window.show()
    window.open_file(changed)
    assert _wait(lambda: "Changed" in window.badge.text())
    assert window.player.source().isEmpty()
    assert not window.play_button.isEnabled()
    _close(window)


@pytest.mark.usefixtures("app")
def test_info_panel(clips) -> None:
    window = _open(clips["gaps"])
    form = window.info_form
    rows = {
        form.itemAt(row, form.ItemRole.LabelRole).widget().text(): (
            form.itemAt(row, form.ItemRole.FieldRole).widget().text()
        )
        for row in range(form.rowCount())
    }
    assert rows["Camera:"] == "Front Gate"
    assert "640x360" in rows["Video:"]
    assert "640x360" in rows["Zoom:"]
    assert rows["Missing:"] == "2 parts, cut out of the video"
    assert rows["Key code:"] == window.session.header.key
    _close(window)


# Playing and moving


@_general
@pytest.mark.usefixtures("app")
def test_play_and_pause(general) -> None:
    window = _open(*general)
    playing = QMediaPlayer.PlaybackState.PlayingState
    QTest.mouseClick(window.play_button, LEFT)
    assert _wait(lambda: window.player.playbackState() == playing)
    before = window.player.position()
    assert _wait(lambda: _shown(window) > before + 300), "the picture does not move"
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert _wait(lambda: window.player.playbackState() != playing)
    stopped = window.player.position()
    _pause_for(500)
    assert abs(window.player.position() - stopped) < 100
    _close(window)


@_general
@pytest.mark.usefixtures("app")
def test_time_bar_click_and_drag(general) -> None:
    window = _open(*general)
    slider = window.slider
    middle = QPoint(slider.width() // 2, slider.height() // 2)
    QTest.mouseClick(slider, LEFT, pos=middle)
    assert abs(slider.value() - window.player.duration() // 2) < (
        window.player.duration() // 10
    )
    assert _near(window, slider.value())

    QTest.mousePress(slider, LEFT, pos=middle)
    QTest.mouseMove(slider, QPoint(slider.width() // 4, slider.height() // 2))
    QTest.mouseRelease(slider, LEFT, pos=QPoint(slider.width() // 4,
                                                  slider.height() // 2))
    assert _near(window, slider.value())
    assert slider.value() < window.player.duration() // 2
    _close(window)


@_general
@pytest.mark.usefixtures("app")
def test_skip_and_step_with_buttons_and_keys(general) -> None:
    window = _open(*general)
    duration = window.player.duration()
    middle = duration // 2
    window.seek(middle)
    assert _near(window, middle)
    # The last clicked control must not take the keys
    QTest.mouseClick(window.zoom_in_button, LEFT)
    QTest.keyClick(window, Qt.Key.Key_Right)
    # A skip stops at the end and at the start of a short video
    forward = min(middle + 10_000, duration)
    assert _near(window, forward)
    QTest.keyClick(window, Qt.Key.Key_Left)
    back = max(0, forward - 10_000)
    assert _near(window, back)
    QTest.mouseClick(window.skip_back_button, LEFT)
    assert _near(window, max(0, back - 10_000))
    QTest.mouseClick(window.skip_forward_button, LEFT)
    assert _near(window, max(0, back - 10_000) + 10_000)
    window.seek(middle)
    assert _near(window, middle)

    frame = round(1000 / window._fps())
    before = window.player.position()
    QTest.keyClick(window, Qt.Key.Key_Period)
    assert _wait(lambda: window.player.position() > before)
    assert window.player.position() - before <= frame * 2
    QTest.mouseClick(window.back_button, LEFT)
    assert _near(window, before, frame)
    QTest.mouseClick(window.forward_button, LEFT)
    QTest.keyClick(window, Qt.Key.Key_Comma)
    assert _near(window, before, frame)
    assert window.player.playbackState() == QMediaPlayer.PlaybackState.PausedState

    window.seek(0)
    QTest.keyClick(window, Qt.Key.Key_Left)
    assert _near(window, 0)
    _close(window)


@pytest.mark.parametrize("speed", SPEEDS)
@pytest.mark.usefixtures("app")
def test_each_speed_is_held(clips, speed) -> None:
    window = _open(clips["long"])
    window.speed.setCurrentIndex(SPEEDS.index(speed))
    assert window.speed.currentText() == f"{speed:g}x"
    assert window.player.playbackRate() == speed
    window.seek(2_000)
    assert _near(window, 2_000)
    seconds = 4 if speed < 1 else 2
    window.player.play()
    assert _wait(lambda: window.player.position() > 2_000 + 10)
    start, timer = window.player.position(), QElapsedTimer()
    timer.start()
    _pause_for(seconds * 1000)
    moved, elapsed = window.player.position() - start, timer.elapsed()
    window.player.pause()
    assert 0.6 * speed <= moved / elapsed <= 1.4 * speed, (speed, moved, elapsed)
    _close(window)


# Picture


def _wheel(window: PlayerWindow, steps: int) -> None:
    viewport = window.video.viewport()
    center = QPointF(viewport.width() / 2, viewport.height() / 2)
    event = QWheelEvent(center, viewport.mapToGlobal(center), QPoint(0, 0),
                        QPoint(0, 120 * steps), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(viewport, event)


@pytest.mark.parametrize("name", ["plain", "small"])
@pytest.mark.usefixtures("app")
def test_digital_zoom_and_dragging(clips, name) -> None:
    window = _open(clips[name])
    video = window.video
    whole = video.item.boundingRect()
    assert _wait(lambda: video.visible_part().width() >= whole.width() - 2)

    _wheel(window, 2)
    assert video.zoom == pytest.approx(1.25**2)
    assert window.zoom_label.text() == "156 %"
    part = video.visible_part()
    assert part.width() * part.height() < whole.width() * whole.height() * 0.7

    QTest.mouseClick(window.zoom_in_button, LEFT)
    QTest.keyClick(window, Qt.Key.Key_Plus)
    assert video.zoom == pytest.approx(1.25**4)
    shown = video.visible_part()
    viewport = video.viewport()
    start = QPoint(viewport.width() // 2, viewport.height() // 2)
    QTest.mousePress(viewport, LEFT, pos=start)
    QTest.mouseMove(viewport, start + QPoint(120, 60))
    QTest.mouseRelease(viewport, LEFT, pos=start + QPoint(120, 60))
    moved = video.visible_part()
    assert moved.center().x() < shown.center().x()
    assert moved.center().y() < shown.center().y()
    assert whole.contains(moved), "dragged past the edge of the picture"

    for _ in range(20):
        QTest.keyClick(window, Qt.Key.Key_Plus)
    assert video.zoom == 8.0
    QTest.keyClick(window, Qt.Key.Key_Minus)
    assert video.zoom == pytest.approx(8.0 / 1.25)
    QTest.keyClick(window, Qt.Key.Key_0)
    assert video.zoom == 1.0
    assert video.visible_part().width() >= whole.width() - 2
    _wheel(window, 1)
    QTest.mouseClick(window.fit_button, LEFT)
    assert video.zoom == 1.0
    _wheel(window, -3)
    assert video.zoom == 1.0
    # The saved and copied picture is the whole recorded frame, not the zoomed part
    _wheel(window, 3)
    image = window.picture()
    assert (image.width(), image.height()) == (int(whole.width()), int(whole.height()))
    _close(window)


@_general
@pytest.mark.usefixtures("app")
def test_full_screen(general) -> None:
    window = _open(*general)
    QTest.keyClick(window, Qt.Key.Key_F11)
    assert _wait(window.isFullScreen)
    assert not window.menuBar().isVisible()
    assert not window.info_dock.isVisible()
    assert window.slider.isVisible() and window.play_button.isVisible()
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert _wait(lambda: not window.isFullScreen())
    assert window.menuBar().isVisible() and window.info_dock.isVisible()
    QTest.mouseDClick(window.video.viewport(), LEFT)
    assert _wait(window.isFullScreen)
    QTest.mouseClick(window.full_button, LEFT)
    assert _wait(lambda: not window.isFullScreen())
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert not window.isFullScreen()
    _close(window)


@pytest.mark.usefixtures("app")
def test_sound(clips) -> None:
    window = _open(clips["plain"])
    assert _wait(window.player.hasAudio)
    assert window.mute_button.isEnabled() and window.volume.isEnabled()
    QTest.mouseClick(window.mute_button, LEFT)
    assert window.audio.isMuted()
    QTest.keyClick(window, Qt.Key.Key_M)
    assert not window.audio.isMuted()
    window.volume.setValue(30)
    assert window.audio.volume() == pytest.approx(0.3, abs=0.01)
    _close(window)

    window = _open(clips["silent"])
    assert not window.player.hasAudio()
    assert not window.mute_button.isEnabled()
    assert not window.volume.isEnabled()
    assert window.mute_button.toolTip() == NO_SOUND
    _close(window)


@_general
@pytest.mark.usefixtures("app")
def test_copy_and_save_picture(general, tmp_path, monkeypatch) -> None:
    window = _open(*general)
    frame = window.picture()
    clipboard = QApplication.clipboard()
    clipboard.clear()
    QTest.mouseClick(window.copy_button, LEFT)
    copied = clipboard.image()
    assert (copied.width(), copied.height()) == (frame.width(), frame.height())
    clipboard.clear()
    QTest.keyClick(window, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert not clipboard.image().isNull()

    suggested = []

    def save_as(_parent, _title, start, _filter):
        suggested.append(os.path.basename(start))
        return str(tmp_path / "picture.png"), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", save_as)
    QTest.mouseClick(window.snapshot_button, LEFT)
    saved = QImage(str(tmp_path / "picture.png"))
    assert (saved.width(), saved.height()) == (frame.width(), frame.height())
    camera = window.session.snapshot_name(0).split("_20")[0]
    assert suggested[0].startswith(camera) and suggested[0].endswith(".png")
    _close(window)


# Time and gaps


@pytest.mark.usefixtures("app")
def test_gaps_are_marked_on_the_time_bar(clips) -> None:
    window = _open(clips["gaps"])
    slider = window.slider
    assert [value for value, _text in slider.marks] == [10_000, 20_000]
    first_x = slider.x_of(10_000)
    assert slider.mark_at(first_x) == (
        "No recording 2026-01-01 15:30:10 to 2026-01-01 15:31:10"
    )
    assert slider.mark_at(first_x + 30) is None
    # Just after the first mark the camera time is after the missing minute
    QTest.mouseClick(slider, LEFT, pos=QPoint(slider.x_of(11_000), slider.height() // 2))
    assert _near(window, slider.value())
    assert window.time_label.text() >= "2026-01-01 15:31:10"
    QTest.mouseClick(slider, LEFT, pos=QPoint(slider.x_of(9_000), slider.height() // 2))
    assert _near(window, slider.value())
    assert window.time_label.text() < "2026-01-01 15:30:10"
    _close(window)


def _go_to(window: PlayerWindow, moment: datetime.datetime) -> None:
    # As after a person closed the last dialog, the window has the keys again
    window.activateWindow()
    assert _wait(window.isActiveWindow)
    QTest.keyClick(window, Qt.Key.Key_G, Qt.KeyboardModifier.ControlModifier)
    assert _wait(lambda: window.time_dialog is not None
                 and window.time_dialog.isVisible())
    window.time_dialog.edit.setDateTime(moment.replace(tzinfo=None))
    ok = window.time_dialog.buttons.button(
        window.time_dialog.buttons.StandardButton.Ok
    )
    QTest.mouseClick(ok, LEFT)


@pytest.mark.usefixtures("app")
def test_go_to_camera_time(clips) -> None:
    window = _open(clips["gaps"])
    india = START.astimezone(INDIA)
    _go_to(window, india + datetime.timedelta(seconds=75))
    # 10 s before the first gap, 5 s after it: 15 s into the video
    assert _near(window, 15_000)
    assert window.time_label.text() == "2026-01-01 15:31:15"

    _go_to(window, india + datetime.timedelta(seconds=30))
    assert _near(window, 10_000)
    assert "No recording at that time; shown from 2026-01-01 15:31:10" in (
        window.statusBar().currentMessage()
    )
    # The dialog cannot go outside the export
    QTest.mouseClick(window.goto_button, LEFT)
    assert _wait(lambda: window.time_dialog.isVisible())
    edit = window.time_dialog.edit
    edit.setDateTime((india - datetime.timedelta(hours=1)).replace(tzinfo=None))
    assert edit.dateTime().toPython() == india.replace(tzinfo=None)
    window.time_dialog.reject()
    _close(window)


@_general
@pytest.mark.usefixtures("app")
def test_go_to_time_on_any_file(general) -> None:
    window = _open(*general)
    target = window.session.camera_time(window.player.duration() // 2)
    _go_to(window, target)
    position, _goes_on = window.session.position_at(target)
    assert _near(window, position)
    _close(window)


@_general
@pytest.mark.usefixtures("app")
def test_gap_marks_on_any_file(general) -> None:
    window = _open(*general)
    cuts = window.session.gap_positions()
    slider = window.slider
    assert [value for value, _text in slider.marks] == [cut for cut, _gap in cuts]
    zone = window.session.site_zone()
    for cut, gap in cuts:
        assert slider.mark_at(slider.x_of(cut)).endswith(
            gap.end.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S")
        )
        window.seek(cut + 2_000)
        assert _near(window, cut + 2_000)
        after = (gap.end + datetime.timedelta(seconds=1)).astimezone(zone)
        assert window.time_label.text() >= after.strftime("%Y-%m-%d %H:%M:%S")
        window.seek(max(0, cut - 2_000))
        assert _near(window, max(0, cut - 2_000))
        assert window.time_label.text() < gap.start.astimezone(zone).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    _close(window)


@pytest.mark.usefixtures("app")
def test_controls_wait_for_a_file() -> None:
    window = PlayerWindow()
    window.show()
    for widget in (window.play_button, window.slider, window.zoom_in_button,
                   window.copy_button, window.goto_button, window.mute_button):
        assert not widget.isEnabled()
    QTest.keyClick(window, Qt.Key.Key_Right)
    QTest.keyClick(window, Qt.Key.Key_G, Qt.KeyboardModifier.ControlModifier)
    assert window.time_dialog is None
    window.deleteLater()


def test_feature_list_matches_the_window() -> None:
    """A control named in the docs exists in the window."""
    for name in ("SeekSlider", "VideoView", "TimeDialog"):
        assert hasattr(window_module, name)
