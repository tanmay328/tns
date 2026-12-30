"""The window of TNS Player."""

from __future__ import annotations

import datetime
import os

from PySide6.QtCore import QObject, QRectF, QSizeF, Qt, QThread, QUrl, Signal, Slot
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QKeySequence,
    QPainter,
    QPen,
    QShortcut,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaMetaData, QMediaPlayer
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFrame,
    QGraphicsScene,
    QGraphicsView,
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
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from tns_player import APP_NAME
from tns_player.session import Session, TooManyTries, Verdict
from tnsv import BadPassword, Changed, NotTnsv

SPEEDS = (0.125, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0, 16.0)
SKIP_MS = 10_000
MAX_ZOOM = 8.0
ZOOM_STEP = 1.25
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
NO_SOUND = "This video has no sound"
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
        self.setMouseTracking(True)
        self.sliderMoved.connect(self.seek)
        # Places where a part without recording was cut out, and what is missing
        self.marks: list[tuple[int, str]] = []

    def _geometry(self) -> tuple[int, int, int]:
        """Return where the bar starts, how long it is, and half the handle."""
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
        half = handle.width() // 2
        return groove.x() + half, max(1, groove.width() - handle.width()), half

    def value_at(self, x: float) -> int:
        start, span, _half = self._geometry()
        offset = round(x - start)
        return QStyle.sliderValueFromPosition(
            self.minimum(), self.maximum(), max(0, min(offset, span)), span
        )

    def x_of(self, value: int) -> int:
        start, span, _half = self._geometry()
        return start + QStyle.sliderPositionFromValue(
            self.minimum(), self.maximum(), value, span
        )

    def set_marks(self, marks: list[tuple[int, str]]) -> None:
        self.marks = marks
        self.update()

    def mark_at(self, x: float) -> str | None:
        for value, text in self.marks:
            if abs(self.x_of(value) - x) <= 4:
                return text
        return None

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self.marks or self.maximum() <= self.minimum():
            return
        painter = QPainter(self)
        painter.setPen(QPen(QColor("#d32f2f"), 3))
        for value, _text in self.marks:
            x = self.x_of(value)
            painter.drawLine(x, 2, x, self.height() - 2)
        painter.end()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        text = self.mark_at(event.position().x())
        if text:
            QToolTip.showText(event.globalPosition().toPoint(), text, self)
        else:
            QToolTip.hideText()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            value = self.value_at(event.position().x())
            self.setValue(value)
            self.seek.emit(value)
        super().mousePressEvent(event)


class VideoView(QGraphicsView):
    """The picture, with a digital zoom.

    The zoom enlarges the recorded pixels; it never talks to a camera, so it is
    the same for cameras with and without PTZ.
    """

    zoom_changed = Signal(float)
    full_screen = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.item = QGraphicsVideoItem()
        self.item.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        scene = QGraphicsScene(self)
        scene.addItem(self.item)
        self.setScene(scene)
        self.setBackgroundBrush(QBrush(Qt.GlobalColor.black))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.zoom = 1.0
        self.item.nativeSizeChanged.connect(self._native_size)

    def videoSink(self):  # noqa: N802
        return self.item.videoSink()

    def _native_size(self, size: QSizeF) -> None:
        if size.isValid() and not size.isEmpty():
            self.item.setSize(size)
            self.scene().setSceneRect(QRectF(self.item.pos(), size))
            self._fit()

    def _fit(self) -> None:
        """Show the whole picture, then the zoom again around the same center."""
        center = self.mapToScene(self.viewport().rect().center())
        self.resetTransform()
        self.fitInView(self.item, Qt.AspectRatioMode.KeepAspectRatio)
        if self.zoom > 1.0:
            self.scale(self.zoom, self.zoom)
            self.centerOn(center)

    def set_zoom(self, zoom: float, under_mouse: bool = False) -> None:
        zoom = max(1.0, min(MAX_ZOOM, zoom))
        if abs(zoom - self.zoom) < 1e-6:
            return
        self.setTransformationAnchor(
            QGraphicsView.ViewportAnchor.AnchorUnderMouse
            if under_mouse
            else QGraphicsView.ViewportAnchor.AnchorViewCenter
        )
        factor = zoom / self.zoom
        self.zoom = zoom
        if zoom == 1.0:
            self._fit()
        else:
            self.scale(factor, factor)
        self.setDragMode(
            QGraphicsView.DragMode.ScrollHandDrag
            if zoom > 1.0
            else QGraphicsView.DragMode.NoDrag
        )
        self.zoom_changed.emit(zoom)

    def zoom_in(self) -> None:
        self.set_zoom(self.zoom * ZOOM_STEP)

    def zoom_out(self) -> None:
        self.set_zoom(self.zoom / ZOOM_STEP)

    def reset_zoom(self) -> None:
        self.set_zoom(1.0)

    def visible_part(self) -> QRectF:
        """Return the part of the picture that is shown, in picture pixels."""
        return self.mapToScene(self.viewport().rect()).boundingRect().intersected(
            self.item.boundingRect()
        )

    def wheelEvent(self, event) -> None:  # noqa: N802
        steps = event.angleDelta().y() / 120
        if steps:
            self.set_zoom(self.zoom * ZOOM_STEP**steps, under_mouse=True)
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self.full_screen.emit()
        event.accept()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()


class TimeDialog(QDialog):
    """Asks for a camera time inside the export."""

    def __init__(
        self,
        parent: QWidget,
        first: datetime.datetime,
        last: datetime.datetime,
        now: datetime.datetime,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Go to camera time")
        self.edit = QDateTimeEdit(now.replace(tzinfo=None))
        self.edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.edit.setDateTimeRange(first.replace(tzinfo=None), last.replace(tzinfo=None))
        self.edit.setCalendarPopup(True)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.buttons = buttons
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("The camera's time (where the video was exported):"))
        layout.addWidget(self.edit)
        layout.addWidget(buttons)

    def moment(self) -> datetime.datetime:
        return self.edit.dateTime().toPython()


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
        self.video = VideoView()
        self.player.setVideoOutput(self.video.item)
        self.video.full_screen.connect(self.toggle_full_screen)
        self.time_dialog: TimeDialog | None = None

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
        self.player.hasAudioChanged.connect(self._on_audio)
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
        self.snapshot_button.setToolTip("Save the picture as a PNG file (Ctrl+S)")
        self.snapshot_button.clicked.connect(self.save_picture)
        self.copy_button = QPushButton("Copy picture")
        self.copy_button.setToolTip("Copy the picture to the clipboard (Ctrl+C)")
        self.copy_button.clicked.connect(self.copy_picture)
        self.goto_button = QPushButton("Go to time")
        self.goto_button.setToolTip("Go to a camera time (Ctrl+G)")
        self.goto_button.clicked.connect(self.ask_time)
        self.zoom_out_button = QPushButton("-")
        self.zoom_out_button.setToolTip("Zoom out (minus)")
        self.zoom_out_button.clicked.connect(self.video.zoom_out)
        self.zoom_label = QLabel("100 %")
        self.zoom_label.setToolTip(
            "Digital zoom: enlarges the recorded picture, it adds no detail"
        )
        self.zoom_in_button = QPushButton("+")
        self.zoom_in_button.setToolTip("Zoom in (plus, or the mouse wheel on the picture)")
        self.zoom_in_button.clicked.connect(self.video.zoom_in)
        self.fit_button = QPushButton("Fit")
        self.fit_button.setToolTip("Show the whole picture (0)")
        self.fit_button.clicked.connect(self.video.reset_zoom)
        self.video.zoom_changed.connect(
            lambda zoom: self.zoom_label.setText(f"{round(zoom * 100)} %")
        )
        self.full_button = QPushButton("Full screen")
        self.full_button.setToolTip("Full screen (F11 or double-click, Esc leaves)")
        self.full_button.clicked.connect(self.toggle_full_screen)
        self.mute_button = QPushButton()
        self.mute_button.setCheckable(True)
        self.mute_button.setIcon(style.standardIcon(QStyle.StandardPixmap.SP_MediaVolume))
        self.mute_button.setToolTip("Sound off or on (M)")
        self.mute_button.toggled.connect(self.set_muted)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(round(self.audio.volume() * 100))
        self.volume.setMaximumWidth(100)
        self.volume.setToolTip("Volume")
        self.volume.valueChanged.connect(lambda value: self.audio.setVolume(value / 100))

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
        row.addWidget(self.slider, 1)
        row.addWidget(self.time_label)
        tools = QHBoxLayout()
        for widget in (
            self.speed,
            self.zoom_out_button,
            self.zoom_label,
            self.zoom_in_button,
            self.fit_button,
            self.full_button,
            self.mute_button,
            self.volume,
        ):
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            tools.addWidget(widget)
        tools.addStretch(1)
        for widget in (self.goto_button, self.copy_button, self.snapshot_button):
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            tools.addWidget(widget)
        layout = QVBoxLayout()
        layout.addWidget(self.video, 1)
        layout.addLayout(row)
        layout.addLayout(tools)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)
        for key, action in (
            (Qt.Key.Key_Space, self.toggle_play),
            (Qt.Key.Key_Left, lambda: self.skip(-1)),
            (Qt.Key.Key_Right, lambda: self.skip(1)),
            (Qt.Key.Key_Comma, lambda: self.step(-1)),
            (Qt.Key.Key_Period, lambda: self.step(1)),
            (Qt.Key.Key_Plus, self.video.zoom_in),
            (Qt.Key.Key_Equal, self.video.zoom_in),
            (Qt.Key.Key_Minus, self.video.zoom_out),
            (Qt.Key.Key_0, self.video.reset_zoom),
            (Qt.Key.Key_F11, self.toggle_full_screen),
            (Qt.Key.Key_Escape, self.leave_full_screen),
            (Qt.Key.Key_M, self.mute_button.toggle),
            (QKeySequence.StandardKey.Copy, self.copy_picture),
            (QKeySequence("Ctrl+G"), self.ask_time),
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
            self.copy_button,
            self.goto_button,
            self.zoom_out_button,
            self.zoom_in_button,
            self.fit_button,
        ):
            widget.setEnabled(enabled)
        self._on_audio(enabled and self.player.hasAudio())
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
        self._show_marks()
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
        self.slider.set_marks([])
        self.video.reset_zoom()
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
        image = self.picture()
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

    def picture(self):
        """Return the whole picture shown now, without the zoom."""
        return self.video.videoSink().videoFrame().toImage()

    def copy_picture(self) -> None:
        if not self._playable():
            return
        image = self.picture()
        if image.isNull():
            self.statusBar().showMessage("There is no picture to copy yet")
            return
        QApplication.clipboard().setImage(image)
        self.statusBar().showMessage("Picture copied")

    def _on_audio(self, has_audio: bool) -> None:
        for widget in (self.mute_button, self.volume):
            widget.setEnabled(bool(has_audio) and self._playable())
            widget.setToolTip(
                ("Sound off or on (M)" if widget is self.mute_button else "Volume")
                if has_audio
                else NO_SOUND
            )

    def set_muted(self, muted: bool) -> None:
        self.audio.setMuted(muted)
        self.mute_button.setIcon(
            self.style().standardIcon(
                QStyle.StandardPixmap.SP_MediaVolumeMuted
                if muted
                else QStyle.StandardPixmap.SP_MediaVolume
            )
        )

    def toggle_full_screen(self) -> None:
        if self.isFullScreen():
            self.leave_full_screen()
            return
        self._dock_was_visible = self.info_dock.isVisible()
        self.menuBar().hide()
        self.info_dock.hide()
        self.statusBar().hide()
        self.full_button.setText("Leave full screen")
        self.showFullScreen()

    def leave_full_screen(self) -> None:
        if not self.isFullScreen():
            return
        self.showNormal()
        self.menuBar().show()
        self.statusBar().show()
        if getattr(self, "_dock_was_visible", True):
            self.info_dock.show()
        self.full_button.setText("Full screen")

    def _show_marks(self) -> None:
        if self.session is None:
            self.slider.set_marks([])
            return
        zone = self.session.site_zone()
        self.slider.set_marks(
            [
                (
                    cut,
                    "No recording "
                    f"{gap.start.astimezone(zone).strftime(TIME_FORMAT)} to "
                    f"{gap.end.astimezone(zone).strftime(TIME_FORMAT)}",
                )
                for cut, gap in self.session.gap_positions()
            ]
        )

    def ask_time(self) -> None:
        if not self._playable():
            return
        session = self.session
        zone = session.site_zone()
        first, last = session.start_time(), session.end_time()
        now = session.camera_time(self.player.position())
        if first is None or now is None:
            self.statusBar().showMessage("This video does not say when it was recorded")
            return
        last = last or session.camera_time(self.player.duration()) or now
        dialog = TimeDialog(
            self, first.astimezone(zone), last.astimezone(zone), now.astimezone(zone)
        )
        dialog.accepted.connect(lambda: self.go_to_time(dialog.moment()))
        dialog.finished.connect(dialog.deleteLater)
        self.time_dialog = dialog
        dialog.open()

    def go_to_time(self, moment: datetime.datetime) -> None:
        """Go to a camera time; a time without recording goes to where it goes on."""
        if not self._playable():
            return
        position, goes_on = self.session.position_at(moment)
        self.seek(position)
        if goes_on is not None:
            zone = self.session.site_zone()
            self.statusBar().showMessage(
                "No recording at that time; shown from "
                f"{goes_on.astimezone(zone).strftime(TIME_FORMAT)}"
            )

    # Dropping

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.open_file(url.toLocalFile())
                return
