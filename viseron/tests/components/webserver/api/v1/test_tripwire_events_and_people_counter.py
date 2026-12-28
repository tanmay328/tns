"""Tests for persistent tripwire_events table, people-counter API, and snapshot limit."""

from __future__ import annotations

import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import delete, select

import tns.helpers.storage as storage_module
from tns.components.storage.models import Recordings, TriggerTypes, TripwireEvents
from tns.components.webserver.api.v1.recordings import RecordingsAPIHandler
from tns.domains.camera.recorder import (
    get_people_counter_counts,
    record_tripwire_events,
)
from tns.domains.object_detector.tripwire import TripwireCrossEvent
from tns.helpers.recording_config import save_playback_settings


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    """Redirect STORAGE_PATH so max_analytics_snapshots tests are isolated."""
    tns_dir = tmp_path / ".tns"
    tns_dir.mkdir(exist_ok=True)
    monkeypatch.setattr(storage_module, "STORAGE_PATH", str(tns_dir))
    return tmp_path


@pytest.mark.usefixtures("get_db_session")
def test_tripwire_events_persist_across_recording_delete(get_db_session) -> None:
    """One row per crossing; deleting a recording keeps people-counter counts."""
    with get_db_session() as session:
        rec = Recordings(
            camera_identifier="cam_pc_test",
            trigger_type=TriggerTypes.TRESPASS,
            initial_trigger_type=TriggerTypes.TRESPASS,
            trigger_direction="both",
            start_time=datetime.datetime(
                2026, 12, 19, 10, 0, 0, tzinfo=datetime.timezone.utc
            ),
            adjusted_start_time=datetime.datetime(
                2026, 12, 19, 9, 59, 50, tzinfo=datetime.timezone.utc
            ),
        )
        session.add(rec)
        session.commit()
        rec_id = rec.id

    ts_day1_in = datetime.datetime(
        2026, 12, 19, 10, 1, 0, tzinfo=datetime.timezone.utc
    ).timestamp()
    ts_day1_out = datetime.datetime(
        2026, 12, 19, 10, 2, 0, tzinfo=datetime.timezone.utc
    ).timestamp()
    ts_day2_in = datetime.datetime(
        2026, 12, 20, 11, 0, 0, tzinfo=datetime.timezone.utc
    ).timestamp()

    inserted = record_tripwire_events(
        get_db_session,
        "cam_pc_test",
        rec_id,
        [
            TripwireCrossEvent("in", "person", ts_day1_in),
            TripwireCrossEvent("out", "person", ts_day1_out),
        ],
    )
    assert inserted == 2

    # Crossing with no recording attached (e.g. trigger_event_recording=False)
    inserted_no_rec = record_tripwire_events(
        get_db_session,
        "cam_pc_test",
        None,
        [TripwireCrossEvent("in", "person", ts_day2_in)],
    )
    assert inserted_no_rec == 1

    # Deleting the recording must keep the tripwire_events rows (SET NULL)
    with get_db_session() as session:
        session.execute(delete(Recordings).where(Recordings.id == rec_id))
        session.commit()

    with get_db_session() as session:
        rows = session.execute(
            select(TripwireEvents).where(
                TripwireEvents.camera_identifier == "cam_pc_test"
            )
        ).scalars().all()
    assert len(rows) == 3
    assert all(row.recording_id is None for row in rows)

    counts_all = get_people_counter_counts(
        get_db_session,
        "cam_pc_test",
        datetime.timedelta(0),
    )
    assert counts_all == {"total": 3, "in_count": 2, "out_count": 1}

    counts_day1 = get_people_counter_counts(
        get_db_session,
        "cam_pc_test",
        datetime.timedelta(0),
        start_date="2026-12-19",
        end_date="2026-12-19",
    )
    assert counts_day1 == {"total": 2, "in_count": 1, "out_count": 1}


@pytest.mark.asyncio
async def test_people_counter_api_and_configurable_snapshot_limit(
    get_db_session, isolated_store, tmp_path, monkeypatch
) -> None:
    """people-counter endpoint returns DB totals; snapshots honor user limit."""
    ts = datetime.datetime(
        2026, 12, 19, 12, 0, 0, tzinfo=datetime.timezone.utc
    ).timestamp()
    record_tripwire_events(
        get_db_session,
        "cam_api_pc",
        None,
        [
            TripwireCrossEvent("in", "person", ts),
            TripwireCrossEvent("in", "person", ts + 1),
            TripwireCrossEvent("out", "person", ts + 2),
        ],
    )

    trespass_dir = tmp_path / "snaps"
    trespass_dir.mkdir()
    for idx in range(5):
        (trespass_dir / f"1_12-00-0{idx}_000_{idx}_in.jpg").write_bytes(b"jpg")

    camera = MagicMock()
    camera.snapshots_trespass_folder = str(trespass_dir)
    camera.snapshots_object_folder = str(tmp_path / "od_empty")

    async def _run_in_executor(fn, *args):
        return fn(*args)

    captured: list[object] = []

    async def _response_success(*, response):
        captured.append(response)

    fake_vis = SimpleNamespace(data={})
    save_playback_settings(fake_vis, {"max_analytics_snapshots": 3})

    handler = RecordingsAPIHandler.__new__(RecordingsAPIHandler)
    handler._vis = fake_vis
    handler._get_camera = MagicMock(return_value=camera)
    handler._get_session = get_db_session
    handler.get_subpath = MagicMock(return_value="")
    monkeypatch.setattr(
        RecordingsAPIHandler,
        "utc_offset",
        property(lambda _self: datetime.timedelta(0)),
    )
    handler.run_in_executor = _run_in_executor
    handler.response_success = _response_success

    # 1. People counter endpoint
    handler.request_arguments = {
        "failed": False,
        "start_date": "2026-12-19",
        "end_date": "2026-12-19",
        "direction": "in",
    }
    await handler.get_people_counter("cam_api_pc")
    assert captured[-1] == {
        "camera_identifier": "cam_api_pc",
        "total": 3,
        "in_count": 2,
        "out_count": 1,
        "direction": "in",
    }

    # 2. analytics-snapshots honors configured limit=3 when limit param omitted
    handler.request_arguments = {
        "kind": "trespass",
        "failed": False,
        "limit": None,
        "date": None,
        "include_all_detections": False,
    }
    await handler.get_analytics_snapshots("cam_api_pc")
    assert len(captured[-1]) == 3

    # 3. User can raise limit arbitrarily (e.g., 5000 > old hardcoded 2000 cap)
    save_playback_settings(fake_vis, {"max_analytics_snapshots": 5000})
    await handler.get_analytics_snapshots("cam_api_pc")
    assert len(captured[-1]) == 5


@pytest.mark.usefixtures("get_db_session")
def test_delete_all_recordings_resets_only_target_camera_people_counter(
    get_db_session,
) -> None:
    """Delete All clears tripwire_events for target cameras only."""
    from tns.domains.camera.recorder import delete_all_recordings

    ts = datetime.datetime(
        2026, 12, 19, 13, 0, 0, tzinfo=datetime.timezone.utc
    ).timestamp()
    record_tripwire_events(
        get_db_session,
        "cam_purge_a",
        None,
        [
            TripwireCrossEvent("in", "person", ts),
            TripwireCrossEvent("out", "person", ts + 1),
        ],
    )
    record_tripwire_events(
        get_db_session,
        "cam_purge_b",
        None,
        [TripwireCrossEvent("in", "person", ts)],
    )

    res = delete_all_recordings(
        get_db_session,
        datetime.timedelta(0),
        camera_identifiers=["cam_purge_a"],
        include_continuous=True,
        include_snapshots=True,
        include_detection_rows=True,
    )
    assert res["deleted_tripwire_events"] == 2
    assert get_people_counter_counts(
        get_db_session, "cam_purge_a", datetime.timedelta(0)
    ) == {"total": 0, "in_count": 0, "out_count": 0}
    assert get_people_counter_counts(
        get_db_session, "cam_purge_b", datetime.timedelta(0)
    ) == {"total": 1, "in_count": 1, "out_count": 0}


@pytest.mark.asyncio
async def test_reset_people_counter_api_resets_only_target_camera_and_resumes(
    get_db_session,
) -> None:
    """Manual reset clears DB + live counts for target camera and resumes counting."""
    from http import HTTPStatus

    from tns.components.webserver.auth import Role

    ts = datetime.datetime(
        2026, 12, 21, 5, 0, 0, tzinfo=datetime.timezone.utc
    ).timestamp()
    record_tripwire_events(
        get_db_session,
        "cam_reset_a",
        None,
        [
            TripwireCrossEvent("in", "person", ts),
            TripwireCrossEvent("in", "person", ts + 1),
            TripwireCrossEvent("out", "person", ts + 2),
        ],
    )
    record_tripwire_events(
        get_db_session,
        "cam_reset_b",
        None,
        [TripwireCrossEvent("out", "person", ts)],
    )

    people_a = SimpleNamespace(in_count=2, out_count=1)
    detector_a = SimpleNamespace(tripwire=SimpleNamespace(people=people_a))

    cam_a = MagicMock()
    cam_a.identifier = "cam_reset_a"

    async def _run_in_executor(fn, *args):
        return fn(*args)

    captured: list[object] = []
    errors: list[tuple[object, object]] = []

    async def _response_success(*, response):
        captured.append(response)

    def _response_error(status, reason=None):
        errors.append((status, reason))

    fake_vis = MagicMock()
    fake_vis.get_registered_domain.return_value = detector_a

    handler = RecordingsAPIHandler.__new__(RecordingsAPIHandler)
    handler._vis = fake_vis
    handler._get_camera = MagicMock(return_value=cam_a)
    handler._get_session = get_db_session
    handler.current_user = SimpleNamespace(
        role=Role.WRITE,
        assigned_cameras=["cam_reset_b"],
    )
    handler.request_arguments = {"failed": False}
    handler.run_in_executor = _run_in_executor
    handler.response_success = _response_success
    handler.response_error = _response_error

    # Non-admin without camera permission is rejected
    await handler.reset_people_counter_api("cam_reset_a")
    assert errors == [(HTTPStatus.FORBIDDEN, "Insufficient permissions for requested camera")]
    assert people_a.in_count == 2
    assert people_a.out_count == 1

    # Authorized user resets cam_reset_a only
    handler.current_user = SimpleNamespace(
        role=Role.WRITE,
        assigned_cameras=["cam_reset_a"],
    )
    await handler.reset_people_counter_api("cam_reset_a")
    # The endpoint returns immediately after zeroing the in-memory counter;
    # the tripwire_events purge runs in the background on _PURGE_EXECUTOR.
    assert captured[-1] == {
        "camera_identifier": "cam_reset_a",
        "deleted_events": 0,
        "total": 0,
        "in_count": 0,
        "out_count": 0,
    }
    assert people_a.in_count == 0
    assert people_a.out_count == 0
    # Wait for the background DB purge to finish, then verify rows gone.
    from tns.components.webserver.api.v1.recordings import (
        _PURGE_EXECUTOR as _RESET_PURGE_EXECUTOR,
    )

    _RESET_PURGE_EXECUTOR.submit(lambda: None).result(timeout=5)
    assert get_people_counter_counts(
        get_db_session, "cam_reset_a", datetime.timedelta(0)
    ) == {"total": 0, "in_count": 0, "out_count": 0}
    assert get_people_counter_counts(
        get_db_session, "cam_reset_b", datetime.timedelta(0)
    ) == {"total": 1, "in_count": 0, "out_count": 1}

    # Counting resumes immediately from 0 on the next crossing
    record_tripwire_events(
        get_db_session,
        "cam_reset_a",
        None,
        [TripwireCrossEvent("in", "person", ts + 10)],
    )
    assert get_people_counter_counts(
        get_db_session, "cam_reset_a", datetime.timedelta(0)
    ) == {"total": 1, "in_count": 1, "out_count": 0}


@pytest.mark.asyncio
async def test_purge_notifies_ui_once_rows_are_gone() -> None:
    """Background Delete All tells open UIs when it actually finishes, per camera."""
    order: list[str] = []
    fake_vis = MagicMock()
    fake_vis.dispatch_event.side_effect = lambda event, *_a, **_k: order.append(
        event
    )

    handler = RecordingsAPIHandler.__new__(RecordingsAPIHandler)
    handler._vis = fake_vis
    handler._begin_recording_purge = MagicMock(return_value=[])
    handler._end_recording_purge = MagicMock()
    handler._reset_in_memory_people_counters = MagicMock(
        side_effect=lambda ids: order.append("reset")
    )

    def _delete() -> dict:
        order.append("delete")
        return {"deleted_tripwire_events": 3, "deleted_snapshots": 0}

    await handler._run_recording_purge(  # noqa: SLF001
        ["cam_n1", "cam_n2"], _delete, include_snapshots=True
    )

    assert order == [
        "delete",
        "reset",
        "cam_n1/recordings/changed",
        "cam_n2/recordings/changed",
    ]
    for call in fake_vis.dispatch_event.call_args_list:
        assert call.kwargs == {"store": False}
