# PyInstaller build of TNS Player: one folder, no console window.
# Run through `npm run player:build`, which uses the player environment.
import os

HERE = os.path.abspath(SPECPATH)
ROOT = os.path.dirname(HERE)

# Qt parts the player never uses; leaving them out keeps the folder small
UNUSED = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQml", "PySide6.Qt3DCore",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSql", "PySide6.QtTest",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning",
    "PySide6.QtLocation", "PySide6.QtSensors", "PySide6.QtSerialPort",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtDesigner",
    "PySide6.QtHelp", "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech",
    "tkinter", "unittest", "pydoc",
]

analysis = Analysis(
    [os.path.join(HERE, "__main__.py")],
    pathex=[ROOT],
    datas=[(os.path.join(HERE, "LICENSES"), "LICENSES")],
    hiddenimports=["tns_player.window", "tns_player.session", "tnsv.format"],
    excludes=UNUSED,
    noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="TNS Player",
    console=False,
    upx=False,
)
COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    upx=False,
    name="TNS Player",
)
