"""Tests for the proof that a download was not changed."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import tracemalloc
import zipfile
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest

from tns.helpers import export_proof, utc_from_timestamp
from tns.helpers.export_proof import (
    PROOF_NAME,
    README_NAME,
    Export,
    Verdict,
    Video,
    find_gaps,
    own_key_code,
    read_proof,
    write_with_proof,
)
from tns.helpers.storage import StorageReadError

if TYPE_CHECKING:
    from pathlib import Path

VIDEO = os.urandom(300_000)
START = 1_800_000_000.0
EXPORT = Export("gate", "Gate – Nörd", START, START + 60, "anna", converted=False)


class Site:
    """An installation with its own folder for the key."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.folder.mkdir()
        self.vis = MagicMock()
        self.video = folder / "video.mp4"
        self.video.write_bytes(VIDEO)
        self.zip = folder / "video.zip"
        self.pieces = [(START, 30.0), (START + 40, 40.0)]

    def use(self) -> Any:
        """Use the folder of this installation."""
        return patch("tns.helpers.storage.STORAGE_PATH", str(self.folder))

    def write(
        self, export: Export = EXPORT, videos: list[Video] | None = None
    ) -> dict[str, Any]:
        """Export the video, or several, and return the proof."""
        files = [
            SimpleNamespace(orig_ctime=utc_from_timestamp(start), duration=length)
            for start, length in self.pieces
        ]
        with (
            self.use(),
            patch.object(export_proof, "get_time_period_fragments", return_value=files),
        ):
            write_with_proof(
                self.vis,
                MagicMock(),
                videos or [Video(str(self.video), "a.mp4")],
                str(self.zip),
                export,
            )
        with zipfile.ZipFile(self.zip) as archive:
            return json.loads(archive.read(PROOF_NAME))

    def read(self, proof: Any) -> export_proof.ReadProof:
        """Read a proof here."""
        with self.use():
            return read_proof(
                self.vis, proof if isinstance(proof, str) else json.dumps(proof)
            )


@pytest.fixture(name="site")
def fixture_site(tmp_path: Path) -> Site:
    """Return an installation."""
    return Site(tmp_path / "one")


def test_unchanged(site: Site) -> None:
    """The proof names the video, and what is missing in it."""
    proof = site.write()
    read = site.read(proof)
    assert read.verdict is Verdict.OWN
    assert read.content["camera"] == "Gate – Nörd"
    assert read.content["exported_by"] == "anna"
    assert read.content["gaps"] == [
        {"from": "2027-01-15T08:00:30+00:00", "to": "2027-01-15T08:00:40+00:00"}
    ]
    with zipfile.ZipFile(site.zip) as archive:
        assert archive.namelist() == ["a.mp4", PROOF_NAME, README_NAME]
        # Compressing video costs time and saves nothing
        assert archive.getinfo("a.mp4").compress_type == zipfile.ZIP_STORED
        video = archive.read("a.mp4")
        readme = archive.read(README_NAME).decode()
    assert video == VIDEO
    fingerprint = hashlib.sha256(video).hexdigest()
    assert read.content["video"] == {
        "name": "a.mp4",
        "size": len(video),
        "sha256": fingerprint,
    }
    assert fingerprint in readme
    assert read.key in readme
    with site.use():
        assert own_key_code(site.vis) == read.key


def test_several_videos(site: Site) -> None:
    """Each has its own fingerprint, its time, and is explained."""
    second = site.folder / "second.mp4"
    second.write_bytes(b"sub stream")
    proof = site.write(
        videos=[
            Video(str(site.video), "1_HD.mp4", (START, START + 20)),
            Video(str(second), "2_SD.mp4", (START + 20, START + 60)),
        ]
    )
    content = site.read(proof).content
    # An older TNS looks for "video", and would say that all is well after one of them
    assert "video" not in content
    assert content["version"] == 2
    assert [
        (video["name"], video["size"], video["sha256"]) for video in content["videos"]
    ] == [
        ("1_HD.mp4", len(VIDEO), hashlib.sha256(VIDEO).hexdigest()),
        ("2_SD.mp4", 10, hashlib.sha256(b"sub stream").hexdigest()),
    ]
    assert content["videos"][1]["from"] == "2027-01-15T08:00:20+00:00"
    with zipfile.ZipFile(site.zip) as archive:
        assert archive.namelist() == ["1_HD.mp4", "2_SD.mp4", PROOF_NAME, README_NAME]
        readme = archive.read(README_NAME).decode()
    assert "2 videos" in readme
    assert "WHY THERE ARE SEVERAL VIDEOS" in readme
    assert all(video["sha256"] in readme for video in content["videos"])
    proof["proof"]["videos"][1]["sha256"] = "0" * 64
    assert site.read(proof).verdict is Verdict.CHANGED


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("camera", "Yard"),
        ("from", "2020-01-01T00:00:00+00:00"),
        ("exported_by", None),
        ("gaps", []),
        ("converted", True),
        ("more", 1),
    ],
)
def test_changed_proof(site: Site, name: str, value: Any) -> None:
    """Every value is signed."""
    proof = site.write()
    proof["proof"][name] = value
    assert site.read(proof).verdict is Verdict.CHANGED


def test_another_installation(site: Site, tmp_path: Path) -> None:
    """It is unchanged, but somebody else signed it, and that is said."""
    other = Site(tmp_path / "two")
    proof = other.write()
    read = site.read(proof)
    assert read.verdict is Verdict.OTHER
    with other.use():
        assert read.key == own_key_code(other.vis)
    with site.use():
        assert read.key != own_key_code(site.vis)
    # Putting the own key into it does not help
    proof["public_key"] = site.write()["public_key"]
    assert site.read(proof).verdict is Verdict.CHANGED


@pytest.mark.parametrize(
    "text",
    [
        "",
        "nonsense",
        "[]",
        "3",
        "{}",
        '{"proof": 1, "public_key": "", "signature": ""}',
        '{"proof": {"format": "x"}, "public_key": "YQ==", "signature": "YQ=="}',
        '{"proof": {"format": "tns-export-proof"}, "public_key": "é", "signature": ""}',
        pytest.param("[" * 100_000, id="deep"),
    ],
)
def test_no_proof(site: Site, text: str) -> None:
    """Anything else is not a proof, and never an error."""
    assert site.read(text).verdict is Verdict.NO_PROOF


def test_key_is_kept(site: Site) -> None:
    """The key stays the same, and a damaged one is not replaced silently."""
    first = site.write()["public_key"]
    assert site.write()["public_key"] == first
    path = site.folder / export_proof.STORAGE_KEY
    saved = json.loads(path.read_text())
    private = base64.b64decode(saved["data"]["private_key"])
    assert private not in site.zip.read_bytes()
    saved["data"]["private_key"] = "abc"
    path.write_text(json.dumps(saved))
    with pytest.raises(StorageReadError):
        site.write()


def test_nothing_is_left_when_it_fails(site: Site) -> None:
    """A full drive must not leave half a file."""
    with (
        patch.object(zipfile.ZipFile, "writestr", side_effect=OSError("full")),
        pytest.raises(OSError, match="full"),
    ):
        site.write()
    assert not site.zip.exists()
    assert site.video.exists()


def test_large_video_takes_little_memory(site: Site) -> None:
    """The video is read in parts."""
    with open(site.video, "wb") as file:
        file.truncate(64 * 1024 * 1024)
    tracemalloc.start()
    site.write()
    _, most = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert most < 16 * 1024 * 1024


@pytest.mark.parametrize(
    ("pieces", "gaps"),
    [
        ([], [(0, 100)]),
        ([(0, 100)], []),
        ([(-50, 200)], []),
        ([(0, 40), (41, 100)], []),
        ([(0, 40), (45, 100)], [(40, 45)]),
        ([(60, 100), (0, 40), (10, 20)], [(40, 60)]),
        ([(10, 40)], [(0, 10), (40, 100)]),
        ([(0, 40), (150, 200)], [(40, 100)]),
    ],
)
def test_gaps(pieces: list[tuple[float, float]], gaps: list[Any]) -> None:
    """Known holes in the video."""
    assert find_gaps(pieces, 0, 100) == gaps
