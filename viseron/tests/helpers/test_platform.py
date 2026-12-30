"""Tests for the operating system helpers."""

from __future__ import annotations

import ctypes
import os
import shutil
import socket
import stat
import sys
import threading
from typing import TYPE_CHECKING

import pytest

from tns import TNS
from tns.domains.camera.fragmenter_process import _get_mp4_files_to_fragment
from tns.helpers import get_free_port
from tns.helpers import platform
from tns.helpers.platform import (
    find_player_bundle,
    hide_path,
    leave_out_of_search,
    list_names,
    move_file,
    prefer_python_threads,
    set_file_time,
)

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.skipif(sys.platform != "win32", reason="Only Windows lets threads wait")
def test_python_threads_are_preferred() -> None:
    """New threads get one step more, others keep what they were given."""
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentThread.restype = ctypes.c_void_p
    ready = threading.Barrier(4)
    done = threading.Event()
    found = {}

    def _run(step: int) -> None:
        thread = ctypes.c_void_p(kernel32.GetCurrentThread())
        kernel32.SetThreadPriority(thread, step)
        ready.wait(10)
        done.wait(10)
        found[step] = kernel32.GetThreadPriority(thread)

    threads = [threading.Thread(target=_run, args=(step,)) for step in (-1, 0, 2)]
    for thread in threads:
        thread.start()
    ready.wait(10)
    prefer_python_threads()
    done.set()
    for thread in threads:
        thread.join()
    assert found == {-1: -1, 0: 1, 2: 2}


def test_other_systems_are_left_alone(monkeypatch) -> None:
    """Only administrators may raise the priority there."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(ctypes, "WinDLL", None, raising=False)
    prefer_python_threads()


def test_threads_that_start_later_are_preferred_too() -> None:
    """Threads come and go while TNS runs."""
    vis = TNS(start_background_scheduler=False)
    vis.setup()
    assert prefer_python_threads in [
        job.func for job in vis.background_scheduler.get_jobs()
    ]


def test_set_file_time(tmp_path) -> None:
    """Files and folders get the time, whatever happens to be reading them."""
    path = tmp_path / "bild ü.jpg"
    path.write_text("x")
    with open(path, encoding="utf-8"):
        set_file_time(str(path), 1_700_000_000.25)
    assert path.stat().st_mtime == pytest.approx(1_700_000_000.25, abs=0.001)
    set_file_time(str(tmp_path), 1_600_000_000)
    assert tmp_path.stat().st_mtime == pytest.approx(1_600_000_000)
    with pytest.raises(FileNotFoundError):
        set_file_time(str(tmp_path / "missing"), 1)


@pytest.mark.skipif(sys.platform != "win32", reason="Python only blocks on Windows")
@pytest.mark.parametrize("other_drive", [False, True])
def test_all_of_tns_goes_on_while_a_drive_is_slow(
    tmp_path, monkeypatch, other_drive: bool
) -> None:
    """Python keeps its lock during these calls, so nothing else could run."""

    def _blocks(*_args, **_kwargs) -> None:
        raise AssertionError("Stops all threads")

    monkeypatch.setattr(os, "utime", _blocks)
    monkeypatch.setattr(os, "listdir", _blocks)
    if other_drive:
        monkeypatch.setattr(os, "rename", lambda *_args: (_ for _ in ()).throw(OSError))
    source, target = tmp_path / "a.mp4", tmp_path / "b.mp4"
    source.write_bytes(b"video")
    set_file_time(str(source), 1_700_000_000)
    move_file(str(source), str(target))
    assert target.read_bytes() == b"video"
    assert list_names(str(tmp_path)) == ["b.mp4"]
    set_file_time(str(target), 1_700_000_000)
    assert _get_mp4_files_to_fragment(str(tmp_path)) == ["b.mp4"]
    with pytest.raises(AssertionError):
        shutil.copystat(target, target)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Search is meant")
def test_recordings_are_left_out_of_search(tmp_path: Path) -> None:
    """New folders and files take the mark over, and hiding keeps it."""
    not_content_indexed = stat.FILE_ATTRIBUTE_NOT_CONTENT_INDEXED

    def marked(path: Path) -> bool:
        return bool(path.stat().st_file_attributes & not_content_indexed)

    camera = tmp_path / "camera"
    (camera / "old").mkdir(parents=True)
    leave_out_of_search(str(camera))
    leave_out_of_search(str(tmp_path / "missing"))
    assert not marked(tmp_path)
    hide_path(str(camera / "old"))
    (camera / "new").mkdir()
    for folder in (camera, camera / "old", camera / "new"):
        piece = folder / "piece.mp4"
        piece.touch()
        assert marked(folder)
        assert marked(piece)
    assert (camera / "old").stat().st_file_attributes & stat.FILE_ATTRIBUTE_HIDDEN


@pytest.mark.parametrize("address", ["127.0.0.1", ""])
def test_a_used_port_is_not_free(address: str) -> None:
    """Whether a program uses it for this PC only or for the network."""
    with socket.socket() as used:
        used.bind((address, 0))
        used.listen()
        port = used.getsockname()[1]
        assert get_free_port(port) > port


def _player(folder: Path) -> str:
    folder.mkdir(parents=True)
    (folder / platform.player_program_name()).write_bytes(b"program")
    return str(folder)


def test_player_bundle_from_the_environment(tmp_path: Path, monkeypatch) -> None:
    """TNS_PLAYER_DIR wins, and a wrong one finds nothing instead of another."""
    monkeypatch.setenv("TNS_CONFIG_DIR", str(tmp_path / "config"))
    _player(tmp_path / "config" / "player")
    chosen = _player(tmp_path / "chosen")
    monkeypatch.setenv("TNS_PLAYER_DIR", chosen)
    assert find_player_bundle() == chosen
    monkeypatch.setenv("TNS_PLAYER_DIR", str(tmp_path / "empty"))
    assert find_player_bundle() is None


def test_player_bundle_in_the_config_folder(tmp_path: Path, monkeypatch) -> None:
    """Without the variable, the configuration folder is looked in first."""
    monkeypatch.delenv("TNS_PLAYER_DIR", raising=False)
    monkeypatch.setenv("TNS_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "env"))
    monkeypatch.setattr(os.path, "isfile", _only_under(tmp_path, os.path.isfile))
    assert find_player_bundle() is None
    found = _player(tmp_path / "config" / "player")
    assert find_player_bundle() == found


def _only_under(root: Path, isfile):
    """Hide a player that this computer may have built in tns/bin/player."""

    def check(path: str) -> bool:
        return str(path).startswith(str(root)) and isfile(path)

    return check
