"""Purges run while every camera keeps recording (production VMS semantics)."""

from __future__ import annotations

import asyncio
import os
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tns.components.webserver.api.v1 import recordings
from tns.components.webserver.api.v1.recordings import RecordingsAPIHandler
from tns.domains.camera import recorder
from tns.domains.camera.recorder import wipe_camera_media_directories


def _camera(tmp_path, identifier: str) -> SimpleNamespace:
    root = tmp_path / identifier
    folders = {
        "segments_folder": root / "segments",
        "thumbnails_folder": root / "thumbnails",
        "snapshots_trespass_folder": root / "snapshots_trespass",
        "temp_segments_folder": root / "temp_segments",
    }
    for folder in folders.values():
        folder.mkdir(parents=True)
    return SimpleNamespace(
        identifier=identifier,
        pause_recording_writers=MagicMock(return_value=True),
        resume_recording_writers=MagicMock(),
        **{name: str(path) for name, path in folders.items()},
    )


def _write(path, age_seconds: float, now: float) -> None:
    path.write_bytes(b"data")
    os.utime(path, (now - age_seconds, now - age_seconds))


def test_wipe_keeps_live_writer_dir_and_media_written_after_cutoff(tmp_path) -> None:
    """Closed media before the cutoff goes; the writer's folder and new media stay."""
    camera = _camera(tmp_path, "cam_a")
    now = time.time()
    cutoff = now - 5
    _write(tmp_path / "cam_a/segments/old.m4s", 60, now)
    _write(tmp_path / "cam_a/segments/new.m4s", 1, now)
    _write(tmp_path / "cam_a/snapshots_trespass/old_in.jpg", 60, now)
    for name in ("init.mp4", "index.m3u8", "open.m4s"):
        _write(tmp_path / "cam_a/temp_segments" / name, 60, now)

    removed = wipe_camera_media_directories(
        camera, before=cutoff, include_live_writer_dirs=False
    )

    assert removed == 2
    assert not (tmp_path / "cam_a/segments/old.m4s").exists()
    assert not (tmp_path / "cam_a/snapshots_trespass/old_in.jpg").exists()
    assert (tmp_path / "cam_a/segments/new.m4s").exists()
    assert sorted(os.listdir(tmp_path / "cam_a/temp_segments")) == [
        "index.m3u8",
        "init.mp4",
        "open.m4s",
    ]


def test_wipe_default_still_clears_everything(tmp_path, monkeypatch) -> None:
    """The unfiltered wipe keeps its old behaviour for callers that stop writers."""
    monkeypatch.setattr(recorder, "TEMP_DIR", str(tmp_path / "tns_temp"))
    camera = _camera(tmp_path, "cam_b")
    now = time.time()
    _write(tmp_path / "cam_b/segments/new.m4s", 0, now)
    _write(tmp_path / "cam_b/temp_segments/open.m4s", 0, now)

    wipe_camera_media_directories(camera)

    assert not (tmp_path / "cam_b/segments/new.m4s").exists()
    assert not (tmp_path / "cam_b/temp_segments/open.m4s").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("camera_count", [0, 1, 4])
async def test_purge_never_pauses_cameras(tmp_path, camera_count: int) -> None:
    """0/1/N cameras: only event recorders are held; pipelines never stop."""
    cameras = {
        f"cam_{idx}": _camera(tmp_path, f"cam_{idx}") for idx in range(camera_count)
    }
    nvrs = {cam_id: MagicMock() for cam_id in cameras}
    order: list[str] = []

    handler = RecordingsAPIHandler.__new__(RecordingsAPIHandler)
    handler._vis = MagicMock()  # noqa: SLF001
    handler._vis.get_registered_domain.side_effect = (  # noqa: SLF001
        lambda _domain, cam_id: nvrs[cam_id]
    )
    handler._get_cameras = MagicMock(return_value=cameras)  # noqa: SLF001
    handler._get_failed_cameras = MagicMock(return_value={})  # noqa: SLF001
    handler._get_camera = MagicMock(  # noqa: SLF001
        side_effect=lambda cam_id, failed=False: None if failed else cameras[cam_id]
    )
    handler._notify_recordings_purged = MagicMock(  # noqa: SLF001
        side_effect=lambda _ids: order.append("notify")
    )
    sweep_calls: list[float | None] = []

    def _sweep(_ids, before=None) -> int:
        sweep_calls.append(before)
        order.append("sweep")
        return 0

    handler._sweep_camera_media_dirs = _sweep  # noqa: SLF001
    started = time.time()

    def _delete() -> dict:
        order.append("delete")
        return {"deleted_snapshots": 0}

    await handler._run_recording_purge(  # noqa: SLF001
        None, _delete, include_snapshots=True, wipe_leftover_dirs=True
    )

    for camera in cameras.values():
        camera.pause_recording_writers.assert_not_called()
        camera.resume_recording_writers.assert_not_called()
    for nvr in nvrs.values():
        nvr.begin_recording_purge.assert_called_once()
        nvr.end_recording_purge.assert_called_once()
    assert order == ["delete", "sweep", "notify"]
    assert sweep_calls[0] is not None
    assert started <= sweep_calls[0] <= time.time()


@pytest.mark.asyncio
async def test_purge_releases_event_recorders_when_delete_fails(tmp_path) -> None:
    """A failing delete still lets event recorders start again."""
    camera = _camera(tmp_path, "cam_x")
    nvr = MagicMock()
    handler = RecordingsAPIHandler.__new__(RecordingsAPIHandler)
    handler._vis = MagicMock()  # noqa: SLF001
    handler._vis.get_registered_domain.return_value = nvr  # noqa: SLF001
    handler._get_camera = MagicMock(return_value=camera)  # noqa: SLF001

    def _delete() -> dict:
        raise RuntimeError("db down")

    with pytest.raises(RuntimeError):
        await handler._run_recording_purge(["cam_x"], _delete)  # noqa: SLF001

    nvr.end_recording_purge.assert_called_once()
    camera.pause_recording_writers.assert_not_called()


def test_locked_file_is_retried_until_released(tmp_path, monkeypatch) -> None:
    """A file a reader still holds is queued and deleted once released."""
    target = tmp_path / "held.mp4"
    target.write_bytes(b"data")
    real_remove = os.remove
    held = {"locked": True}

    def _remove(path):
        if held["locked"] and os.fspath(path) == str(target):
            raise PermissionError(13, "in use by another process")
        real_remove(path)

    monkeypatch.setattr(recorder.os, "remove", _remove)
    monkeypatch.setattr(recorder, "sleep", lambda _s: None)
    monkeypatch.setattr(recorder, "_PENDING_REMOVALS", set())

    assert recorder._safe_remove_file(str(target)) is False  # noqa: SLF001
    assert recorder.pending_file_removals() == 1
    assert recorder.retry_pending_file_removals() == 0
    assert recorder.pending_file_removals() == 1

    held["locked"] = False
    assert recorder.retry_pending_file_removals() == 1
    assert recorder.pending_file_removals() == 0
    assert not target.exists()


@pytest.mark.asyncio
async def test_purge_schedules_retries_for_locked_files(monkeypatch) -> None:
    """Retries run off the event loop and stop once nothing is pending."""
    pending = {"count": 2}
    calls: list[int] = []

    def _retry() -> int:
        calls.append(pending["count"])
        pending["count"] -= 1
        return 1

    monkeypatch.setattr(recordings, "retry_pending_file_removals", _retry)
    monkeypatch.setattr(recordings, "pending_file_removals", lambda: pending["count"])
    recordings._schedule_pending_removal_retries(  # noqa: SLF001
        asyncio.get_running_loop(), (0.01, 0.01, 0.01, 0.01)
    )
    await asyncio.sleep(0.5)
    assert calls == [2, 1]
