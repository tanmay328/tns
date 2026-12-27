"""Tests for locking recordings, through the API."""

from __future__ import annotations

import datetime
import json
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, PropertyMock, patch

from sqlalchemy import delete, insert, select

from tns.components.storage.models import Files, RecordingLocks, Recordings
from tns.components.webserver.api.v1.recordings import wait_pending_background_purges
from tns.components.webserver.auth import Role, User
from tns.domains.camera.recorder import RecorderBase
from tns.helpers import utcnow
from tns.helpers.audit_log import DATA_AUDIT_LOG, AuditLog

from tests.components.webserver.common import TestAppBaseAuth

if TYPE_CHECKING:
    from collections.abc import Iterator

BASE = "tns.components.webserver"
GUARD = User("Guard", "guard", "x", Role.WRITE)
VIEWER = User("Viewer", "viewer", "x", Role.READ)
ONLY_YARD = User("Yard", "yard", "x", Role.WRITE, assigned_cameras=["yard"])


class TestLocksAPIHandler(TestAppBaseAuth):
    """Test locks with the database of the tests."""

    def setUp(self) -> None:
        """Add two cameras with one recorded hour each."""
        super().setUp()
        self.log = MagicMock(spec=AuditLog)
        self.vis.data[DATA_AUDIT_LOG] = self.log
        self.start = utcnow().replace(microsecond=0) - datetime.timedelta(hours=5)
        self.cameras: dict[str, Any] = {}
        for name in ("gate", "yard"):
            camera = MagicMock()
            camera.name = name.title()
            camera.identifier = name
            camera.recorder.delete_recording = MagicMock(return_value=True)
            self.cameras[name] = camera
        with self._session() as session:
            for name in self.cameras:
                session.execute(
                    insert(Files).values(
                        tier_id=0,
                        tier_path="/rec",
                        camera_identifier=name,
                        category="recorder",
                        subcategory="segments",
                        path=f"/rec/segments/{name}/hour.mp4",
                        directory=f"/rec/segments/{name}",
                        filename="hour.mp4",
                        size=1000,
                        duration=3600,
                        orig_ctime=self.start,
                    )
                )
            recording = Recordings(
                camera_identifier="gate",
                start_time=self.start,
                adjusted_start_time=self.start,
                end_time=self.start + datetime.timedelta(minutes=1),
            )
            session.add(recording)
            session.commit()
            self.recording_id = recording.id

        def get(_handler: Any, identifier: str, *, failed: bool = False) -> Any:
            del failed
            user = _handler.current_user
            if user and user.assigned_cameras is not None:
                return (
                    self.cameras[identifier]
                    if identifier in user.assigned_cameras
                    else None
                )
            return self.cameras.get(identifier)

        for name, value in (
            ("_get_camera", get),
            ("_get_cameras", lambda _handler: self.cameras),
        ):
            patcher = patch(f"{BASE}.request_handler.TNSRequestHandler.{name}", value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch(
            f"{BASE}.api.v1.locks.camera_names",
            lambda _vis, names: {name: name.title() for name in names},
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _session(self) -> Any:
        return self.vis.data["storage"].get_session()

    def tearDown(self) -> None:
        """Leave no rows for other tests."""
        with self._session() as session:
            for table in (RecordingLocks, Files, Recordings):
                session.execute(delete(table))
            session.commit()
        super().tearDown()

    def _as(self, user: User) -> Iterator[Any]:
        return patch.multiple(  # type: ignore[return-value]
            f"{BASE}.api.handlers.BaseAPIHandler",
            validate_auth_header=lambda _self: True,
            current_user=PropertyMock(return_value=user),
        )

    def _send(
        self, method: str, path: str, body: Any = None, user: User | None = None
    ) -> tuple[int, Any]:
        content = {} if body is None else {"body": json.dumps(body)}
        if user is None:
            response = self.fetch_with_auth(f"/api/v1{path}", method=method, **content)
        else:
            with self._as(user):
                response = self.fetch(f"/api/v1{path}", method=method, **content)
        return response.code, json.loads(response.body or "{}")

    def _lock(self, user: User | None = None, **values: Any) -> tuple[int, Any]:
        start = self.start.timestamp()
        body = {
            "camera_identifier": "gate",
            "start_timestamp": start + 60,
            "end_timestamp": start + 120,
            "reason": " Break-in ",
            **values,
        }
        return self._send("POST", "/locks", body, user)

    def test_lock_and_unlock(self) -> None:
        """A guard locks, only the Super Admin unlocks."""
        code, lock = self._lock(GUARD)
        assert code == 200
        assert (lock["camera_name"], lock["reason"]) == ("Gate", "Break-in")
        assert (lock["locked_by"], lock["size_bytes"]) == ("guard", 1000)
        entry = self.log.record.call_args[0][0]
        assert (entry.action, entry.user_name) == ("lock", "guard")
        assert entry.target.endswith(": Break-in")

        code, found = self._send("GET", "/locks", user=GUARD)
        assert [item["id"] for item in found["locks"]] == [lock["id"]]
        assert found["size_bytes"] == 1000

        path = f"/locks/{lock['id']}"
        assert self._send("DELETE", path, user=GUARD)[0] == 403
        assert self._send("DELETE", path)[0] == 200
        entry = self.log.record.call_args[0][0]
        assert entry.description == "Unlocked recordings"
        assert entry.target.endswith(": Break-in")
        assert entry.cameras == {"gate": "Gate"}
        assert self._send("DELETE", path)[0] == 404
        assert self._send("DELETE", f"/locks/{'9' * 30}")[0] == 404

    def test_who_may_lock_what(self) -> None:
        """Only with playback, and only cameras of the user."""
        assert self._lock(VIEWER)[0] == 403
        assert self._send("GET", "/locks", user=VIEWER)[0] == 403
        assert self._lock(ONLY_YARD)[0] == 404
        assert self._lock()[0] == 200
        assert self._lock(ONLY_YARD, camera_identifier="yard")[0] == 200
        _, found = self._send("GET", "/locks", user=ONLY_YARD)
        assert [lock["camera_name"] for lock in found["locks"]] == ["Yard"]
        assert found["size_bytes"] is None

    def test_what_can_not_be_locked(self) -> None:
        """Nothing is saved then."""
        now = utcnow().timestamp()
        start = self.start.timestamp()
        for code, values in (
            (400, {"reason": "  "}),
            (400, {"reason": "x" * 201}),
            (400, {"end_timestamp": start}),
            (400, {"end_timestamp": now + 3600}),
            (400, {"end_timestamp": 1e18}),
            (400, {"expires_at": now - 5}),
            (404, {"camera_identifier": "nobody"}),
            (404, {"start_timestamp": start - 900, "end_timestamp": start - 600}),
        ):
            assert self._lock(**values)[0] == code, values
        with self._session() as session:
            assert session.scalars(select(RecordingLocks)).all() == []

    def test_delete_is_refused_with_the_reason(self) -> None:
        """The event and the hour that are locked, but not another camera."""
        assert self._lock(start_timestamp=self.start.timestamp())[0] == 200
        code, answer = self._send("DELETE", f"/recordings/gate/{self.recording_id}")
        assert code == 409
        assert answer["error"] == "This recording of Gate is locked by asd: Break-in"
        self.cameras["gate"].recorder.delete_recording.assert_not_called()
        entry = self.log.record.call_args[0][0]
        assert entry.description == "Tried to delete locked recordings"

        start = int(self.start.timestamp())
        hour = f"start_timestamp={start}&end_timestamp={start + 3600}"
        path = "/recordings/continuous"
        assert self._send("DELETE", f"{path}/gate?{hour}")[0] == 409
        code, answer = self._send("DELETE", f"{path}/yard?{hour}")
        assert (code, answer["deleted_segments"]) == (200, 1)
        assert answer["locked_cameras"] == []

    def test_neighbours_of_a_locked_hour_can_go(self) -> None:
        """The times of a block are rounded, so two of them can touch."""
        start = int(self.start.timestamp())
        assert self._lock(start_timestamp=start, end_timestamp=start + 1)[0] == 200
        before = f"start_timestamp={start - 3600}&end_timestamp={start}"
        assert self._send("DELETE", f"/recordings/continuous/gate?{before}")[0] == 200

    def test_delete_all_says_what_stays(self) -> None:
        """The rest goes."""
        assert self._lock()[0] == 200
        code, answer = self._send("DELETE", "/recordings")
        assert (code, answer["locked_cameras"]) == (200, ["Gate"])
        self.io_loop.run_sync(wait_pending_background_purges)
        with self._session() as session:
            assert session.scalars(select(Files.camera_identifier)).all() == ["gate"]

    def test_recorder_does_not_delete_a_locked_event(self) -> None:
        """Also when it is asked directly."""
        assert self._lock(start_timestamp=self.start.timestamp())[0] == 200
        recorder = MagicMock(spec=RecorderBase)
        recorder._storage = self.vis.data["storage"]
        recorder._camera = self.cameras["gate"]
        assert not RecorderBase.delete_recording(
            recorder, datetime.timedelta(0), recording_id=self.recording_id
        )
