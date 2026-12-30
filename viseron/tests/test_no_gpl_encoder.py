"""Nothing of TNS needs or brings the encoders x264 and x265 (DECISION-028).

They are under the GPL, so TNS could not be sold with them.
"""

from __future__ import annotations

import os
import re
from importlib import metadata

import pytest

VISERON = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Recognises what older versions wrote into the settings
OLD_NAMES = os.path.join("helpers", "old_recording_formats.py")
ENCODERS = re.compile(r"libx26[45]|-x26[45]-params|-x264opts")
# They bring an FFmpeg of their own that has these encoders
UNWANTED_PACKAGES = ("av", "supervision", "imageio-ffmpeg", "ultralytics")


def test_tns_never_asks_for_them() -> None:
    """Not in the program, and not in its scripts for the installer."""
    found = []
    folders = [os.path.join(VISERON, name) for name in ("tns", "tns_player", "tnsv")]
    for folder in folders:
        for parent, names, files in os.walk(folder):
            names[:] = [name for name in names if name not in ("bin", "__pycache__")]
            for file in files:
                path = os.path.join(parent, file)
                if not file.endswith(".py") or path.endswith(OLD_NAMES):
                    continue
                with open(path, encoding="utf-8") as source:
                    found += [
                        f"{os.path.relpath(path, VISERON)}:{number}"
                        for number, line in enumerate(source, 1)
                        if ENCODERS.search(line)
                    ]
    assert not found


def _needs(package: str, seen: set[str]) -> None:
    """Add a package and everything it needs, as far as it is installed here."""
    name = re.split(r"[^A-Za-z0-9._-]", package.strip(), maxsplit=1)[0]
    name = re.sub(r"[-_.]+", "-", name).lower()
    if not name or name in seen:
        return
    seen.add(name)
    try:
        requires = metadata.requires(name) or []
    except metadata.PackageNotFoundError:
        return
    for other in requires:
        if "extra ==" not in other:
            _needs(other, seen)


@pytest.mark.parametrize(
    "file", ["requirements.txt", "requirements_native.txt", "requirements-player.txt"]
)
def test_no_package_brings_them(file: str) -> None:
    """Also not one that another package needs."""
    needed: set[str] = set()
    with open(os.path.join(VISERON, file), encoding="utf-8") as requirements:
        for line in requirements:
            if line.strip() and not line.startswith(("#", "-")):
                _needs(line, needed)
    assert needed
    assert not needed & set(UNWANTED_PACKAGES)
