"""Tests for analytics-snapshots list API helpers."""

from __future__ import annotations

import datetime
import os
from unittest.mock import MagicMock

import pytest

from tns.components.storage.const import LATEST_SNAPSHOT_FILENAME
from tns.components.storage.models import Recordings, TriggerTypes
from tns.components.webserver.api.v1.recordings import (
    ANALYTICS_SNAPSHOT_KINDS,
    _ANALYTICS_SNAPSHOT_FILENAME_RE,
    _KIND_TO_FOLDER_ATTR,
    RecordingsAPIHandler,
    _attach_recording_triggers,
)


def test_analytics_snapshot_kinds_cover_plan() -> None:
    assert ANALYTICS_SNAPSHOT_KINDS == {
        "trespass",
        "people_counter",
        "license_plate",
    }
    for kind in ANALYTICS_SNAPSHOT_KINDS:
        assert kind in _KIND_TO_FOLDER_ATTR


@pytest.mark.parametrize(
    ("name", "recording_id"),
    [
        ("42_15-04-05.jpg", 42),
        ("42_15-04-05_123_1.jpg", 42),
        ("7_00-00-01_009_12.jpeg", 7),
        ("7_00-00-01.jpeg", 7),
        ("bad.jpg", None),
        ("42_15-04-05.png", None),
    ],
)
def test_analytics_snapshot_filename_re(name: str, recording_id: int | None) -> None:
    match = _ANALYTICS_SNAPSHOT_FILENAME_RE.match(name)
    if recording_id is None:
        assert match is None
    else:
        assert match is not None
        assert int(match.group("recording_id")) == recording_id


def test_list_folder_newest_first(tmp_path) -> None:
    folder = tmp_path / "snapshots" / "trespass" / "cam1"
    folder.mkdir(parents=True)
    older = folder / "1_10-00-00.jpg"
    newer = folder / "2_11-00-00.jpg"
    older.write_bytes(b"old")
    newer.write_bytes(b"new")
    os.utime(older, (1000, 1000))
    os.utime(newer, (2000, 2000))

    camera = MagicMock()
    camera.snapshots_trespass_folder = str(folder)

    entries = []
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        st = os.stat(path)
        match = _ANALYTICS_SNAPSHOT_FILENAME_RE.match(name)
        entries.append(
            (
                st.st_mtime,
                {
                    "filename": name,
                    "recording_id": int(match.group("recording_id")) if match else None,
                },
            )
        )
    entries.sort(key=lambda item: item[0], reverse=True)
    assert [e[1]["filename"] for e in entries] == ["2_11-00-00.jpg", "1_10-00-00.jpg"]


def test_attach_recording_triggers_batches_db_metadata(get_db_session) -> None:
    """_attach_recording_triggers attaches trigger_type and initial_trigger_type."""
    now = datetime.datetime(2026, 12, 18, 10, 0, 0, tzinfo=datetime.timezone.utc)
    with get_db_session() as session:
        direct_rec = Recordings(
            camera_identifier="cam_snap_meta",
            start_time=now,
            adjusted_start_time=now,
            trigger_type=TriggerTypes.TRESPASS,
            initial_trigger_type=TriggerTypes.TRESPASS,
        )
        promoted_rec = Recordings(
            camera_identifier="cam_snap_meta",
            start_time=now,
            adjusted_start_time=now,
            trigger_type=TriggerTypes.TRESPASS,
            initial_trigger_type=TriggerTypes.OBJECT,
        )
        session.add_all([direct_rec, promoted_rec])
        session.commit()
        direct_id = direct_rec.id
        promoted_id = promoted_rec.id

    entries = [
        {"filename": f"{direct_id}_10-00-00.jpg", "recording_id": direct_id},
        {"filename": f"{promoted_id}_10-00-05.jpg", "recording_id": promoted_id},
        {"filename": "orphan.jpg", "recording_id": None},
    ]
    _attach_recording_triggers(get_db_session, entries)

    assert entries[0]["trigger_type"] == "trespass"
    assert entries[0]["initial_trigger_type"] == "trespass"
    assert entries[1]["trigger_type"] == "trespass"
    assert entries[1]["initial_trigger_type"] == "object"
    assert "initial_trigger_type" not in entries[2]


@pytest.mark.asyncio
async def test_get_analytics_snapshots_include_all_detections(
    tmp_path, get_db_session
) -> None:
    """include_all_detections=True merges trespass + object_detector folders."""
    trespass_dir = tmp_path / "snapshots" / "trespass" / "cam1"
    od_dir = tmp_path / "snapshots" / "object_detector" / "cam1"
    trespass_dir.mkdir(parents=True)
    od_dir.mkdir(parents=True)

    t_file = trespass_dir / "10_10-00-00.jpg"
    od_file = od_dir / "2026-12-18-10-05-00-abc.jpg"
    latest_file = od_dir / LATEST_SNAPSHOT_FILENAME
    t_file.write_bytes(b"trespass")
    od_file.write_bytes(b"object")
    latest_file.write_bytes(b"latest")
    os.utime(t_file, (1000, 1000))
    os.utime(od_file, (2000, 2000))
    os.utime(latest_file, (3000, 3000))

    camera = MagicMock()
    camera.snapshots_trespass_folder = str(trespass_dir)
    camera.snapshots_object_folder = str(od_dir)

    async def _run_in_executor(fn, *args):
        return fn(*args)

    captured: list[list[dict[str, object]]] = []

    async def _response_success(*, response):
        captured.append(response)

    handler = RecordingsAPIHandler.__new__(RecordingsAPIHandler)
    handler._get_camera = MagicMock(return_value=camera)
    handler._get_session = get_db_session
    handler.get_subpath = MagicMock(return_value="")
    handler.run_in_executor = _run_in_executor
    handler.response_success = _response_success

    # Default: trespass folder only
    handler.request_arguments = {
        "kind": "trespass",
        "failed": False,
        "limit": 100,
        "date": None,
        "include_all_detections": False,
    }
    await handler.get_analytics_snapshots("cam1")
    assert [e["filename"] for e in captured[-1]] == ["10_10-00-00.jpg"]
    assert captured[-1][0]["trigger_type"] == "trespass"

    # include_all_detections=True: includes object_detector (not latest_snapshot.jpg)
    handler.request_arguments["include_all_detections"] = True
    await handler.get_analytics_snapshots("cam1")
    assert [e["filename"] for e in captured[-1]] == [
        "2026-12-18-10-05-00-abc.jpg",
        "10_10-00-00.jpg",
    ]
    assert captured[-1][0]["trigger_type"] == "object"
    assert captured[-1][1]["trigger_type"] == "trespass"


@pytest.mark.asyncio
async def test_analytics_snapshots_parse_direction_suffix_and_db_fallback(
    tmp_path,
) -> None:
    """Snapshot API parses _in/_out/_both suffix and falls back to trigger_direction."""
    from tns.components.webserver.api.v1.recordings import (
        _ANALYTICS_SNAPSHOT_FILENAME_RE,
        _attach_recording_triggers,
    )

    m_in = _ANALYTICS_SNAPSHOT_FILENAME_RE.match("42_15-16-01_123_1_in.jpg")
    assert m_in is not None
    assert m_in.group("recording_id") == "42"
    assert m_in.group("direction") == "in"

    m_out_short = _ANALYTICS_SNAPSHOT_FILENAME_RE.match("42_15-16-01_out.jpg")
    assert m_out_short is not None
    assert m_out_short.group("recording_id") == "42"
    assert m_out_short.group("direction_short") == "out"

    m_both = _ANALYTICS_SNAPSHOT_FILENAME_RE.match("42_15-16-01_123_2_both.jpg")
    assert m_both is not None
    assert m_both.group("direction") == "both"

    m_legacy = _ANALYTICS_SNAPSHOT_FILENAME_RE.match("42_15-16-01.jpg")
    assert m_legacy is not None
    assert m_legacy.group("recording_id") == "42"
    assert m_legacy.group("direction") is None
    assert m_legacy.group("direction_short") is None

    # Mock DB session returning 4-tuples including trigger_direction
    session = MagicMock()
    session.__enter__ = MagicMock(return_value=session)
    session.__exit__ = MagicMock(return_value=False)
    session.execute.return_value.all.return_value = [
        (42, "trespass", "object", "out"),
    ]
    entries: list[dict[str, object]] = [
        {"recording_id": 42, "filename": "42_15-16-01_123_1_in.jpg", "direction": "in"},
        {"recording_id": 42, "filename": "42_15-16-01.jpg", "direction": None},
    ]
    _attach_recording_triggers(lambda: session, entries)
    # Filename direction wins over recording fallback; legacy falls back to DB
    assert entries[0]["direction"] == "in"
    assert entries[1]["direction"] == "out"
