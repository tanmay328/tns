"""Start TNS Player: ``python -m tns_player [file.tnsv]``.

``--self-test=<result.json>`` opens the file, waits until it plays or fails, writes what
happened to the result file and quits. Builds are checked with it, without a person.
The password for a locked file then comes from TNS_PLAYER_TEST_PASSWORD.
"""

from __future__ import annotations

import json
import os
import sys

SELF_TEST = "--self-test="
SELF_TEST_SECONDS = 60


def _self_test(app, window, path: str, result_path: str) -> None:
    from PySide6.QtCore import QElapsedTimer, QTimer  # noqa: PLC0415
    from PySide6.QtMultimedia import QMediaPlayer  # noqa: PLC0415
    from PySide6.QtWidgets import QApplication  # noqa: PLC0415

    from tns_player.session import Verdict  # noqa: PLC0415

    playing = (
        QMediaPlayer.MediaStatus.LoadedMedia,
        QMediaPlayer.MediaStatus.BufferedMedia,
        QMediaPlayer.MediaStatus.BufferingMedia,
        QMediaPlayer.MediaStatus.EndOfMedia,
    )
    clock = QElapsedTimer()
    clock.start()
    timer = QTimer(window)
    seek: dict[str, int] = {}

    def finish(outcome: str) -> None:
        timer.stop()
        session = window.session
        result = {
            "outcome": outcome,
            "verdict": session.verdict.value if session else None,
            "reason": session.reason if session else "",
            "key": session.header.key if session else None,
            "status": window.player.mediaStatus().name,
            "duration_ms": window.player.duration(),
            "badge": window.badge.text(),
            # Where the middle of the video was asked for, and what was shown
            "seek_to_ms": seek.get("to"),
            "seek_position_ms": seek.get("position"),
            "seek_shown_ms": seek.get("shown"),
            # Share of the picture shown at a zoom of 2 (1.0 is all of it)
            "zoom_shown_share": seek.get("zoom_share"),
            # Video time per real time at 2x, about 2
            "speed_2x_measured": seek.get("speed"),
            "clipboard_size": seek.get("clipboard"),
            "picture_size": seek.get("picture"),
        }
        with open(result_path, "w", encoding="utf-8") as file:
            json.dump(result, file, indent=2)
        window.close()
        app.quit()

    def check() -> None:
        session = window.session
        if session is None:
            finish("not_opened")
        elif session.verdict is Verdict.CHANGED:
            finish("changed")
        elif "speed_from" in seek:
            elapsed = clock.elapsed() - seek["speed_started"]
            if elapsed >= 1500:
                window.player.pause()
                speed = (window.player.position() - seek["speed_from"]) / elapsed
                seek["speed"] = round(speed, 2)
                window.copy_picture()
                copied = QApplication.clipboard().image()
                picture = window.picture()
                seek["clipboard"] = [copied.width(), copied.height()]
                seek["picture"] = [picture.width(), picture.height()]
                if not 1.4 <= speed <= 2.6:
                    finish("wrong_speed")
                elif copied.isNull() or seek["clipboard"] != seek["picture"]:
                    finish("not_copying")
                else:
                    finish("playing")
        elif "to" in seek:
            seek["position"] = window.player.position()
            seek["shown"] = window.video.videoSink().videoFrame().startTime() // 1000
            arrived = all(abs(seek[name] - seek["to"]) < 1000 for name in ("position", "shown"))
            if arrived:
                video = window.video
                video.set_zoom(2.0)
                part, whole = video.visible_part(), video.item.boundingRect()
                share = (part.width() * part.height()) / max(
                    1.0, whole.width() * whole.height()
                )
                seek["zoom_share"] = round(share, 3)
                video.reset_zoom()
                # Depends on the shape of the picture and the window; whole is 1.0
                if not 0.1 <= share <= 0.6:
                    finish("not_zooming")
                    return
                window.speed.setCurrentIndex(window.speed.findData(2.0))
                window.seek(max(0, seek["to"] - 2000))
                window.player.play()
                seek["speed_from"] = window.player.position()
                seek["speed_started"] = clock.elapsed()
            elif clock.elapsed() > seek["deadline"]:
                finish("not_seeking")
        elif (
            window.player.mediaStatus() in playing
            and window.player.duration() > 0
            and session.verdict is Verdict.VERIFIED
        ):
            window.player.pause()
            seek["to"] = window.player.duration() // 2
            seek["deadline"] = clock.elapsed() + 10_000
            window.seek(seek["to"])
        elif window.progress.isHidden() and session.verdict is Verdict.UNCHECKED:
            finish("locked")
        elif clock.elapsed() > SELF_TEST_SECONDS * 1000:
            finish("timeout")

    # A wrong password must end the test, not ask again
    def unlock(password: str | None = None) -> None:
        session = window.session
        if session is not None and (password or not session.locked):
            window._start_unpack(password)

    window._unlock = unlock  # type: ignore[method-assign]
    window.open_file(path, os.environ.get("TNS_PLAYER_TEST_PASSWORD") or None)
    timer.timeout.connect(check)
    timer.start(100)


def main() -> int:
    """Open the window, and the file given on the command line."""
    # The FFmpeg backend plays H.265 without the codecs of the operating system
    os.environ.setdefault("QT_MEDIA_BACKEND", "ffmpeg")
    result_path = next(
        (arg[len(SELF_TEST) :] for arg in sys.argv[1:] if arg.startswith(SELF_TEST)),
        None,
    )
    if result_path:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QTimer  # noqa: PLC0415
    from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: PLC0415

    from tns_player import APP_NAME  # noqa: PLC0415
    from tns_player.session import sweep_stale_folders  # noqa: PLC0415
    from tns_player.window import PlayerWindow  # noqa: PLC0415

    sweep_stale_folders()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    window = PlayerWindow()
    window.show()
    files = [arg for arg in sys.argv[1:] if not arg.startswith("-")]
    if result_path:
        if not files:
            return 2
        QMessageBox.warning = lambda *_args, **_kwargs: None  # type: ignore[method-assign]
        QTimer.singleShot(0, lambda: _self_test(app, window, files[0], result_path))
    elif files:
        QTimer.singleShot(0, lambda: window.open_file(files[0]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
