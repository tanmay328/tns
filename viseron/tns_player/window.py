"""The window of TNS Player."""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaMetaData, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QComboBox,
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QStyle,
    QStyleOptionSlider,
    QVBoxLayout,
    QWidget,
)

from tns_player import APP_NAME
from tns_player.session import Session, TooManyTries, Verdict
from tnsv import BadPassword, Changed, NotTnsv

SPEEDS = (0.25, 0.5, 1.0, 2.0, 4.0, 8.0)
SKIP_MS = 10_000
# Used only when neither the file nor the video says how many pictures a second it has
FALLBACK_FPS = 25.0
FILE_FILTER = "TNS Video (*.tnsv)"

ABOUT = f"""<b>{APP_NAME}</b><br>
Plays and checks videos exported from TNS Surveillance as TNS Video (.tnsv).<br><br>
A file without a password can be opened by anybody who has {APP_NAME}. The
password and the signature are the protection: the signature shows that the
video was not changed after it was exported, and by which TNS (the key code).<br><br>
{APP_NAME} uses Qt for Python and FFmpeg under the GNU Lesser General Public
License (LGPL) version 3. See the LICENSES folder next to the program.
"""


class SeekSlider(QSlider):
    """A time bar that jumps to where it is clicked, not one page further."""

    seek = Signal(int)

    def __init__(self) -> None:
        super().__init__(Qt.Orientation.Horizontal)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sliderMoved.connect(self.seek)

    def value_at(self, x: float) -> int:
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        style = self.style()
        groove = style.subControlRect(
            QStyle.ComplexControl.CC_Slider, option,
            QStyle.SubControl.SC_SliderGroove, self,
        )
        handle = style.subControlRect(
            QStyle.ComplexControl.CC_Slider, option,
            QStyle.SubControl.SC_SliderHandle, self,
        )
        span = max(1, groove.width() - handle.width())
        offset = round(x - groove.x() - handle.width() / 2)
        return QStyle.sliderValueFromPosition(
            self.minimum(), self.maximum(), max(0, min(offset, span)), span
        )

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            value = self.value_at(event.position().x())
            self.setValue(value)
            self.seek.emit(value)
        super().mousePressEvent(event)


class UnpackWorker(QObject):
    """Checks and unpacks a file away from the window, so it stays responsive."""

    progress = Signal(int)
    done = Signal(str)
    failed = Signal(str, str)

    def __init__(self, session: Session, password: str | None) -> None:
        super().__init__()
        self._session = session
        self._password = password
        self._percent = -1

    def _report(self, done: int, total: int) -> None:
        percent = int(done * 100 / total) if total else 100
        if percent != self._percent:
            self._percent = percent
            self.progress.emit(percent)

    @Slot()
    def run(self) -> None:
        try:
            path = self._session.open_video(self._password, self._report)
        except TooManyTries as error:
            self.failed.emit("tries", str(error))
        except BadPassword as error:
            self.failed.emit("password", str(error))
        except Changed as error:
            self.failed.emit("changed", str(error))
        except Exception as error:  # noqa: BLE001
            self.failed.emit("error", str(error))
        else:
            self.done.emit(path)
        finally:
            self._password = None


class PlayerWindow(QMainWindow):
    """Opens one TNS Video file at a time."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setAcceptDrops(True)
        self.resize(1280, 760)
        self.session: Session | None = None
        self._thread: QThread | None = None
        self._worker: UnpackWorker | None = None

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.video = QVideoWidget(self)
        self.player.setVideoOutput(self.video)

        self._build_controls()
        self._build_info()
        self._build_menu()
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(240)
        self.progress.hide()
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().showMessage(f"Open a TNS Video file (.tnsv) or drop it here")

        self.player.positionChanged.connect(self._on_position)
        self.player.durationChanged.connect(self._on_duration)
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.errorOccurred.connect(self._on_player_error)
        self._set_enabled(False)

    def _build_controls(self) -> None:
        style = self.style()
        self.play_button = QPushButton()
        self.play_button.setIcon(style.standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.play_button.setToolTip("Play or pause (Space)")
        self.play_button.clicked.connect(self.toggle_play)
        self.skip_back_button = QPushButton("-10 s")
        self.skip_back_button.setIcon(
            style.standardIcon(QStyle.StandardPixmap.SP_MediaSeekBackward)
        )
        self.skip_back_button.setToolTip("10 seconds back (Left)")
        self.skip_back_button.clicked.connect(lambda: self.skip(-1))
        self.back_button = QPushButton()
        self.back_button.setIcon(
            style.standardIcon(QStyle.StandardPixmap.SP_MediaSkipBackward)
        )
        self.back_button.setToolTip("One picture back (comma)")
        self.back_button.clicked.connect(lambda: self.step(-1))
        self.forward_button = QPushButton()
        self.forward_button.setIcon(
            style.standardIcon(QStyle.StandardPixmap.SP_MediaSkipForward)
        )
        self.forward_button.setToolTip("One picture forward (full stop)")
        self.forward_button.clicked.connect(lambda: self.step(1))
        self.skip_forward_button = QPushButton("+10 s")
        self.skip_forward_button.setIcon(
            style.standardIcon(QStyle.StandardPixmap.SP_MediaSeekForward)
        )
        self.skip_forward_button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.skip_forward_button.setToolTip("10 seconds forward (Right)")
        self.skip_forward_button.clicked.connect(lambda: self.skip(1))
        self.slider = SeekSlider()
        self.slider.seek.connect(self.seek)
        self.time_label = QLabel("--")
        self.time_label.setToolTip("The camera's time at this point of the video")
        self.speed = QComboBox()
        for speed in SPEEDS:
            self.speed.addItem(f"{speed:g}x", speed)
        self.speed.setCurrentIndex(SPEEDS.index(1.0))
        self.speed.setToolTip("Playback speed")
        self.speed.currentIndexChanged.connect(
            lambda _index: self.player.setPlaybackRate(self.speed.currentData())
        )
        self.snapshot_button = QPushButton("Save picture")
        self.snapshot_button.clicked.connect(self.save_picture)

        row = QHBoxLayout()
        for widget in (
            self.skip_back_button,
            self.back_button,
            self.play_button,
            self.forward_button,
            self.skip_forward_button,
        ):
            # The keys below belong to the player, not to the last button clicked
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            row.addWidget(widget)
        self.speed.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        row.addWidget(self.slider, 1)
        row.addWidget(self.time_label)
        row.addWidget(self.speed)
        row.addWidget(self.snapshot_button)
        layout = QVBoxLayout()
        layout.addWidget(self.video, 1)
        layout.addLayout(row)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)
        for key, action in (
            (Qt.Key.Key_Space, self.toggle_play),
            (Qt.Key.Key_Left, lambda: self.skip(-1)),
            (Qt.Key.Key_Right, lambda: self.skip(1)),
            (Qt.Key.Key_Comma, lambda: self.step(-1)),
            (Qt.Key.Key_Period, lambda: self.step(1)),
        ):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(action)

    def _build_info(self) -> None:
        self.badge = QLabel("No file is open")
        self.badge.setWordWrap(True)
        self.badge.setTextFormat(Qt.TextFormat.RichText)
        self.badge.setMargin(8)
        self.info_form = QFormLayout()
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.addWidget(self.badge)
        layout.addLayout(self.info_form)
        layout.addStretch(1)
        dock = QDockWidget("Information", self)
        dock.setObjectName("information")
        dock.setWidget(panel)
        dock.setMinimumWidth(300)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self.info_dock = dock

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        open_action = QAction("&Open...", self)
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.triggered.connect(self.choose_file)
        self.picture_action = QAction("&Save picture...", self)
        self.picture_action.setShortcut(QKeySequence.StandardKey.Save)
        self.picture_action.triggered.connect(self.save_picture)
        close_action = QAction("&Close file", self)
        close_action.triggered.connect(self.close_file)
        quit_action = QAction("&Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        for action in (open_action, self.picture_action, close_action):
            file_menu.addAction(action)
        file_menu.addSeparator()
        file_menu.addAction(quit_action)
        view_menu = self.menuBar().addMenu("&View")
        view_menu.addAction(self.info_dock.toggleViewAction())
        help_menu = self.menuBar().addMenu("&Help")
        about = QAction(f"&About {APP_NAME}", self)
        about.triggered.connect(lambda: QMessageBox.about(self, APP_NAME, ABOUT))
        help_menu.addAction(about)

    def _set_enabled(self, enabled: bool) -> None:
        for widget in (
            self.play_button,
            self.skip_back_button,
            self.back_button,
            self.forward_button,
            self.skip_forward_button,
            self.slider,
            self.speed,
            self.snapshot_button,
        ):
            widget.setEnabled(enabled)
        self.picture_action.setEnabled(enabled)

    def _set_badge(self, verdict: str, text: str) -> None:
        colors = {
            "verified": ("#1b5e20", "#e8f5e9"),
            "changed": ("#b71c1c", "#ffebee"),
            "checking": ("#0d47a1", "#e3f2fd"),
            "locked": ("#4e342e", "#efebe9"),
        }
        foreground, background = colors.get(verdict, ("#212121", "#f5f5f5"))
        self.badge.setStyleSheet(
            f"color: {foreground}; background: {background}; border-radius: 4px;"
        )
        self.badge.setText(text)

    def _show_info(self) -> None:
        while self.info_form.rowCount():
            self.info_form.removeRow(0)
        if self.session is None:
            return
        for label, text in self.session.info():
            value = QLabel(text)
            value.setWordWrap(True)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.info_form.addRow(f"{label}:", value)

    # Opening and closing

    def choose_file(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "Open a TNS Video file", "", FILE_FILTER
        )
        if path:
            self.open_file(path)

    def open_file(self, path: str, password: str | None = None) -> None:
        self.close_file()
        try:
            session = Session(path)
        except NotTnsv as error:
            QMessageBox.warning(self, APP_NAME, str(error))
            return
        except OSError as error:
            QMessageBox.warning(self, APP_NAME, f"The file cannot be opened: {error}")
            return
        self.session = session
        self.setWindowTitle(f"{os.path.basename(path)} - {APP_NAME}")
        self._show_info()
        if session.verdict is Verdict.CHANGED:
            self._changed(session.reason)
            return
        self._unlock(password)

    def _unlock(self, password: str | None = None) -> None:
        session = self.session
        if session is None:
            return
        if session.locked and not password:
            self._set_badge("locked", "<b>Locked</b><br>This video needs its password.")
            password, ok = QInputDialog.getText(
                self,
                APP_NAME,
                f"This video is locked. Password ({session.tries_left} tries left):",
                QLineEdit.EchoMode.Password,
            )
            if not ok or not password:
                self.statusBar().showMessage("The video stays locked")
                return
        self._start_unpack(password)

    def _start_unpack(self, password: str | None) -> None:
        self._set_badge("checking", "<b>Checking...</b><br>Reading the whole file.")
        self.progress.setValue(0)
        self.progress.show()
        self.statusBar().showMessage("Checking the video")
        thread = QThread(self)
        worker = UnpackWorker(self.session, password)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self.progress.setValue)
        worker.done.connect(self._on_unpacked)
        worker.failed.connect(self._on_unpack_failed)
        worker.done.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self._thread, self._worker = thread, worker
        thread.start()

    def _wait_for_unpack(self) -> None:
        if self._thread is not None:
            try:
                self._thread.quit()
                self._thread.wait()
            except RuntimeError:
                pass
        self._thread = None
        self._worker = None

    @Slot(str)
    def _on_unpacked(self, path: str) -> None:
        self.progress.hide()
        if self.session is None:
            return
        self._set_badge(
            "verified",
            "<b>Verified &#10003;</b><br>Not changed since it was exported.<br>"
            f"Key code: <b>{self.session.header.key}</b><br>"
            "Compare it with the key code that TNS shows under Check a File.",
        )
        self.statusBar().showMessage("Verified")
        self.player.setSource(QUrl.fromLocalFile(path))
        self._set_enabled(True)
        self.player.play()

    @Slot(str, str)
    def _on_unpack_failed(self, kind: str, message: str) -> None:
        self.progress.hide()
        if kind == "password":
            QMessageBox.warning(self, APP_NAME, message)
            self._unlock()
        elif kind == "tries":
            self._set_badge("locked", f"<b>Locked</b><br>{message}.")
            QMessageBox.warning(self, APP_NAME, f"{message}. Open the file again to retry.")
        elif kind == "changed":
            self._changed(message)
        else:
            self._set_badge("changed", f"<b>Cannot be opened</b><br>{message}")
            QMessageBox.warning(self, APP_NAME, message)

    def _changed(self, reason: str) -> None:
        self._set_badge(
            "changed",
            f"<b>Changed &#10007;</b><br>{reason}.<br>Do not use this file as evidence.",
        )
        self.statusBar().showMessage("The file was changed after it was exported")

    def close_file(self) -> None:
        self._wait_for_unpack()
        self.player.stop()
        # The media player has to let the file go before it can be removed
        self.player.setSource(QUrl())
        if self.session is not None:
            self.session.close()
        self.session = None
        self._set_enabled(False)
        self.slider.setValue(0)
        self.time_label.setText("--")
        self.setWindowTitle(APP_NAME)
        self._set_badge("", "No file is open")
        self._show_info()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.close_file()
        super().closeEvent(event)

    # Playback

    def _playable(self) -> bool:
        return self.session is not None and bool(self.session.video_path)

    def toggle_play(self) -> None:
        if not self._playable():
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def _fps(self) -> float:
        rate = self.player.metaData().value(QMediaMetaData.Key.VideoFrameRate)
        try:
            if rate and float(rate) > 0:
                return float(rate)
        except (TypeError, ValueError):
            pass
        if self.session is not None:
            fps = (self.session.manifest.get("video") or {}).get("fps")
            if isinstance(fps, (int, float)) and fps > 0:
                return float(fps)
        return FALLBACK_FPS

    def seek(self, position: int) -> None:
        if self._playable():
            self.player.setPosition(max(0, min(position, self.player.duration())))

    def skip(self, direction: int) -> None:
        self.seek(self.player.position() + direction * SKIP_MS)

    def step(self, direction: int) -> None:
        if not self._playable():
            return
        self.player.pause()
        frame_ms = max(1, round(1000 / self._fps()))
        self.seek(self.player.position() + direction * frame_ms)

    def _on_position(self, position: int) -> None:
        if not self.slider.isSliderDown():
            self.slider.setValue(position)
        if self.session is not None:
            moment = self.session.camera_time(position)
            self.time_label.setText(
                moment.strftime("%Y-%m-%d %H:%M:%S") if moment else f"{position // 1000}s"
            )

    def _on_duration(self, duration: int) -> None:
        self.slider.setRange(0, duration)

    def _on_state(self, state) -> None:
        icon = (
            QStyle.StandardPixmap.SP_MediaPause
            if state == QMediaPlayer.PlaybackState.PlayingState
            else QStyle.StandardPixmap.SP_MediaPlay
        )
        self.play_button.setIcon(self.style().standardIcon(icon))

    def _on_player_error(self, _error, message: str) -> None:
        if message:
            self.statusBar().showMessage(f"The video cannot be played: {message}")

    def save_picture(self) -> None:
        if self.session is None:
            return
        image = self.video.videoSink().videoFrame().toImage()
        if image.isNull():
            QMessageBox.information(self, APP_NAME, "There is no picture to save yet.")
            return
        name = self.session.snapshot_name(self.player.position())
        start = os.path.join(os.path.dirname(self.session.path), name)
        path, _filter = QFileDialog.getSaveFileName(
            self, "Save picture", start, "PNG picture (*.png)"
        )
        if path:
            if not image.save(path, "PNG"):
                QMessageBox.warning(self, APP_NAME, "The picture could not be saved.")
            else:
                self.statusBar().showMessage(f"Saved {os.path.basename(path)}")

    # Dropping

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.open_file(url.toLocalFile())
                return
