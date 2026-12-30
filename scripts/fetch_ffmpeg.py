"""Download the FFmpeg that goes into the installer: a build without GPL parts.

usage: python scripts/fetch_ffmpeg.py [folder]

Without a folder it goes into tns/bin, where TNS looks before it uses the one of the
system. TNS itself never downloads anything.
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from typing import IO, TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELEASE = "autobuild-2026-10-31-12-59"
VERSION = "n9.0.2-39-g7adfbe40dc"
ADDRESS = f"https://github.com/BtbN/FFmpeg-Builds/releases/download/{RELEASE}"


class Build(NamedTuple):
    """A file with FFmpeg for one kind of PC."""

    name: str
    sha256: str


BUILDS = {
    ("windows", "amd64"): Build(
        f"ffmpeg-{VERSION}-win64-lgpl-9.0.zip",
        "9d37c564e0d01c18cde184a079fa6ef04d7d2783ada41da81d04165cc8f1a650",
    ),
    ("linux", "x86_64"): Build(
        f"ffmpeg-{VERSION}-linux64-lgpl-9.0.tar.xz",
        "6046d6731b26f58887e953561551d254a6eec9fbca4100dfeab56e19af8328d5",
    ),
    ("linux", "aarch64"): Build(
        f"ffmpeg-{VERSION}-linuxarm64-lgpl-9.0.tar.xz",
        "3d1f66827a73ce5a446312bc4924234dc1515726d3743e2df35c0177e1f82128",
    ),
}
PROGRAMS = ("ffmpeg", "ffprobe")
LICENSE_NAME = "FFMPEG-LICENSE.txt"
NOTICE_NAME = "FFMPEG-NOTICE.txt"
NOTICE = f"""TNS runs FFmpeg as a program of its own. FFmpeg is used unchanged.
Its licence is the GNU Lesser General Public License, see {LICENSE_NAME}.

FFmpeg: (c) the FFmpeg developers, https://ffmpeg.org
This build: {{name}}
Built by: https://github.com/BtbN/FFmpeg-Builds, release {RELEASE}
Source code: https://github.com/FFmpeg/FFmpeg, version {VERSION}

You may replace ffmpeg and ffprobe in this folder by another version.
"""


def download(url: str, path: str) -> str:
    """Save a file and return its SHA-256."""
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": "python-urllib"})
    with (
        urllib.request.urlopen(request, timeout=60) as answer,
        open(path, "wb") as file,
    ):
        while piece := answer.read(1024 * 1024):
            digest.update(piece)
            file.write(piece)
    return digest.hexdigest()


def read_archive(path: str) -> Iterator[tuple[str, IO[bytes]]]:
    """Yield the name of each file in a ZIP or TAR file, and its content."""
    if path.endswith(".zip"):
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                if not info.is_dir():
                    with archive.open(info) as content:
                        yield os.path.basename(info.filename), content
        return
    with tarfile.open(path) as tar:
        for member in tar:
            content = tar.extractfile(member) if member.isfile() else None
            if content is not None:
                yield os.path.basename(member.name), content


def unpack(archive: str, folder: str) -> list[str]:
    """Take out the programs and the licence, and return what is missing."""
    wanted = {"LICENSE.txt": LICENSE_NAME}
    for program in PROGRAMS:
        wanted |= {program: program, f"{program}.exe": f"{program}.exe"}
    found = set()
    for name, content in read_archive(archive):
        if (target := wanted.get(name)) is None:
            continue
        path = os.path.join(folder, target)
        with open(f"{path}.part", "wb") as file:
            shutil.copyfileobj(content, file)
        os.chmod(f"{path}.part", 0o755 if target != LICENSE_NAME else 0o644)
        os.replace(f"{path}.part", path)
        found.add(os.path.splitext(target)[0])
    return sorted({*PROGRAMS, os.path.splitext(LICENSE_NAME)[0]} - found)


def main() -> int:
    """Download and unpack FFmpeg, and return 0 if that worked."""
    system, machine = platform.system().lower(), platform.machine().lower()
    build = BUILDS.get((system, machine))
    if build is None:
        print(f"There is no FFmpeg for {system} on {machine}")
        return 1
    folder = (
        os.path.abspath(sys.argv[1])
        if len(sys.argv) > 1
        else os.path.join(ROOT, "viseron", "tns", "bin")
    )
    os.makedirs(folder, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary:
        archive = os.path.join(temporary, build.name)
        try:
            if download(f"{ADDRESS}/{build.name}", archive) != build.sha256:
                raise OSError("this is not the file that was tested")
            missing = unpack(archive, folder)
        except (OSError, tarfile.TarError, zipfile.BadZipFile) as error:
            print(f"FFmpeg: failed, {error}")
            return 1
    if missing:
        print(f"FFmpeg: failed, {', '.join(missing)} is not in {build.name}")
        return 1
    with open(os.path.join(folder, NOTICE_NAME), "w", encoding="utf-8") as file:
        file.write(NOTICE.format(name=build.name))
    print(f"FFmpeg {VERSION}: in {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
