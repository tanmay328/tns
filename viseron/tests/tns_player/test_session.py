"""Tests of an opened TNS Video file in the player, without a window."""

from __future__ import annotations

import datetime
import os
import tempfile

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tns_player import session as session_module
from tns_player.session import Session, TooManyTries, Verdict, sweep_stale_folders
from tnsv import BadPassword, Changed, NotTnsv, write_tnsv

FAST = 2**10
PASSWORD = "correct horse"


def _manifest(**extra) -> dict:
    manifest = {
        "camera": {"identifier": "camera_one", "name": "Front Gate"},
        "from": "2026-01-01T10:00:00+00:00",
        "to": "2026-01-01T10:10:00+00:00",
        "exported_at": "2026-01-02T08:00:00+00:00",
        "exported_by": "operator",
        "utc_offset_minutes": 330,
        "video": {"container": "matroska", "codec": "hevc", "width": 1920,
                  "height": 1080},
        "gaps": [],
    }
    manifest.update(extra)
    return manifest


def _file(tmp_path, password=None, **extra) -> tuple[str, bytes]:
    content = os.urandom(300_000)
    source = tmp_path / "in.mkv"
    source.write_bytes(content)
    target = str(tmp_path / "clip.tnsv")
    write_tnsv(str(source), target, _manifest(**extra), Ed25519PrivateKey.generate(),
               password, scrypt_n=FAST)
    return target, content


def test_open_plain_file_verifies_and_cleans_up(tmp_path) -> None:
    path, content = _file(tmp_path)
    session = Session(path)
    assert session.verdict is Verdict.UNCHECKED
    assert not session.locked
    video = session.open_video()
    assert session.verdict is Verdict.VERIFIED
    with open(video, "rb") as file:
        assert file.read() == content
    folder = os.path.dirname(video)
    assert os.path.basename(folder).startswith(session_module.TEMP_PREFIX)
    session.close()
    assert not os.path.exists(folder)
    assert session.video_path is None


def test_locked_file_counts_wrong_passwords(tmp_path) -> None:
    path, content = _file(tmp_path, password=PASSWORD)
    session = Session(path)
    assert session.locked
    with pytest.raises(BadPassword):
        session.open_video()
    assert session.tries == 0
    for _ in range(2):
        with pytest.raises(BadPassword):
            session.open_video("wrong password")
    assert session.tries_left == 1
    video = session.open_video(PASSWORD)
    with open(video, "rb") as file:
        assert file.read() == content
    session.close()


def test_third_wrong_password_stops(tmp_path) -> None:
    path, _content = _file(tmp_path, password=PASSWORD)
    session = Session(path)
    with pytest.raises(BadPassword):
        session.open_video("wrong one")
    with pytest.raises(BadPassword):
        session.open_video("wrong two")
    with pytest.raises(TooManyTries):
        session.open_video("wrong three")
    with pytest.raises(TooManyTries):
        session.open_video(PASSWORD)
    assert session.video_path is None
    assert session._folder is None


def test_changed_file_is_not_played(tmp_path) -> None:
    path, _content = _file(tmp_path)
    with open(path, "r+b") as file:
        file.seek(-100, os.SEEK_END)
        file.write(b"\x00" * 10)
    session = Session(path)
    with pytest.raises(Changed):
        session.open_video()
    assert session.verdict is Verdict.CHANGED
    assert session.video_path is None


def test_not_a_tnsv_file(tmp_path) -> None:
    path = tmp_path / "video.mp4"
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    with pytest.raises(NotTnsv):
        Session(str(path))


def test_camera_time_skips_cut_out_parts(tmp_path) -> None:
    path, _content = _file(
        tmp_path,
        gaps=[{"from": "2026-01-01T10:01:00+00:00", "to": "2026-01-01T10:03:00+00:00"}],
    )
    session = Session(path)
    india = datetime.timezone(datetime.timedelta(minutes=330))
    assert session.camera_time(30_000) == datetime.datetime(
        2026, 1, 1, 15, 30, 30, tzinfo=india
    )
    # One minute in, the two missing minutes are skipped
    assert session.camera_time(90_000) == datetime.datetime(
        2026, 1, 1, 15, 33, 30, tzinfo=india
    )


def test_gap_positions_and_going_to_a_time(tmp_path) -> None:
    path, _content = _file(
        tmp_path,
        gaps=[
            {"from": "2026-01-01T10:01:00+00:00", "to": "2026-01-01T10:03:00+00:00"},
            {"from": "2026-01-01T10:05:00+00:00", "to": "2026-01-01T10:06:00+00:00"},
        ],
    )
    session = Session(path)
    utc = datetime.timezone.utc
    cuts = [cut for cut, _gap in session.gap_positions()]
    # 1 minute of video before the first gap, 2 more before the second
    assert cuts == [60_000, 180_000]
    for cut in cuts:
        assert session.position_at(session.camera_time(cut)) == (cut, None)

    def at(minute: int, second: int = 0) -> tuple[int, datetime.datetime | None]:
        return session.position_at(
            datetime.datetime(2026, 1, 1, 10, minute, second, tzinfo=utc)
        )

    assert at(0, 30) == (30_000, None)
    assert at(4) == (120_000, None)
    # Inside a gap: the place of the cut, and where the video goes on
    assert at(2) == (60_000, datetime.datetime(2026, 1, 1, 10, 3, tzinfo=utc))
    assert at(5, 30) == (180_000, datetime.datetime(2026, 1, 1, 10, 6, tzinfo=utc))
    assert at(7) == (240_000, None)
    # A time in the site zone without a zone is read in the site zone
    assert session.position_at(datetime.datetime(2026, 1, 1, 15, 30, 30))[0] == 30_000
    for position in (0, 59_000, 61_000, 179_000, 181_000, 300_000):
        assert session.position_at(session.camera_time(position)) == (position, None)


def test_without_gaps_or_start(tmp_path) -> None:
    path, _content = _file(tmp_path)
    session = Session(path)
    assert session.gap_positions() == []
    path, _content = _file(tmp_path, **{"from": None})
    assert Session(path).position_at(datetime.datetime.now()) == (0, None)


def test_snapshot_name_and_info(tmp_path) -> None:
    path, _content = _file(tmp_path, password=PASSWORD)
    session = Session(path)
    assert session.snapshot_name(5_000) == "Front_Gate_2026-01-01_15-30-05.png"
    info = dict(session.info())
    assert info["Camera"] == "Front Gate"
    assert info["Video"] == "HEVC, 1920x1080"
    assert info["Locked"] == "with a password"
    assert info["Key code"] == session.header.key
    assert "UTC+0530" in info["From"]
    assert "1920x1080" in info["Zoom"]


def test_missing_offset_falls_back_to_utc(tmp_path) -> None:
    path, _content = _file(tmp_path, utc_offset_minutes=None)
    session = Session(path)
    assert session.camera_time(0).utcoffset() == datetime.timedelta(0)


def test_sweep_removes_only_old_player_folders(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    old = tmp_path / f"{session_module.TEMP_PREFIX}old"
    new = tmp_path / f"{session_module.TEMP_PREFIX}new"
    other = tmp_path / "something-else"
    for folder in (old, new, other):
        folder.mkdir()
    past = os.path.getmtime(new) - 2 * 24 * 3600
    os.utime(old, (past, past))
    os.utime(other, (past, past))
    sweep_stale_folders()
    assert not old.exists()
    assert new.exists()
    assert other.exists()
