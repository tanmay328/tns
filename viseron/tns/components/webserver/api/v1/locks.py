"""API handler for locked video."""

from __future__ import annotations

import datetime
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, cast

import voluptuous as vol

from tns.components.storage.locks import active_locks, locked_size
from tns.components.storage.models import RecordingLocks
from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.audit_actions import camera_names, format_period
from tns.components.webserver.auth import Role
from tns.components.webserver.permissions import PLAYBACK_LOCK, PLAYBACK_VIEW
from tns.domains.camera.hourly_compactor import SEGMENT_FILE_LOCK
from tns.helpers import utc_from_timestamp, utcnow

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.orm import Session

MAX_REASON = 200
# More digits than a number in the database can have
_MAX_DIGITS = 10
# The clock of a browser can run ahead a little
_CLOCKS_DIFFER = datetime.timedelta(minutes=5)


def _iso(value: datetime.datetime | None) -> str | None:
    return value.isoformat() if value else None


def _as_dict(session: Session, lock: RecordingLocks) -> dict[str, Any]:
    files, size = locked_size(session, lock)
    return {
        "id": lock.id,
        "camera_identifier": lock.camera_identifier,
        "camera_name": lock.camera_name,
        "start_timestamp": lock.start_time.timestamp(),
        "end_timestamp": lock.end_time.timestamp(),
        "reason": lock.reason,
        "locked_by": lock.locked_by,
        "created_at": _iso(lock.created_at),
        "expires_at": _iso(lock.expires_at),
        "files": files,
        "size_bytes": size,
    }


def add_lock(
    get_session: Callable[[], Session], lock: RecordingLocks
) -> dict[str, Any] | None:
    """Save a lock, or return None if there is no recording in its period."""
    # Nothing is deleted or joined meanwhile, so what is counted here is there
    with SEGMENT_FILE_LOCK, get_session() as session:
        session.add(lock)
        session.flush()
        saved = _as_dict(session, lock)
        if not saved["files"]:
            session.rollback()
            return None
        session.commit()
        return saved


class LocksAPIHandler(BaseAPIHandler):
    """Handler for locking recordings against deletion."""

    routes = [
        {
            "requires_permission": [PLAYBACK_VIEW],
            "path_pattern": r"/locks",
            "supported_methods": ["GET"],
            "method": "get_locks",
        },
        {
            "requires_permission": [PLAYBACK_LOCK],
            "path_pattern": r"/locks",
            "supported_methods": ["POST"],
            "method": "post_lock",
            "json_body_schema": vol.Schema(
                {
                    vol.Required("camera_identifier"): str,
                    vol.Required("start_timestamp"): vol.Coerce(float),
                    vol.Required("end_timestamp"): vol.Coerce(float),
                    vol.Required("reason"): vol.All(
                        str, vol.Strip, vol.Length(min=1, max=MAX_REASON)
                    ),
                    vol.Optional("expires_at", default=None): vol.Maybe(
                        vol.Coerce(float)
                    ),
                }
            ),
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/locks/(?P<lock_id>[0-9]+)",
            "supported_methods": ["DELETE"],
            "method": "delete_lock",
        },
    ]

    def _visible_cameras(self) -> set[str] | None:
        """Return the cameras that the user may see, None for all."""
        user = self.current_user
        if not user or user.role == Role.ADMIN or user.assigned_cameras is None:
            return None
        return set(user.assigned_cameras)

    async def get_locks(self) -> None:
        """Return what is locked now, and the space that it uses."""
        cameras = self._visible_cameras()

        def read() -> dict[str, Any]:
            with self._get_session() as session:
                found = active_locks(session, cameras)
                locks = [_as_dict(session, lock) for lock in found]
                # A user with some of the cameras must not learn about the others
                total = locked_size(session)[1] if cameras is None else None
            return {"locks": locks, "size_bytes": total}

        await self.response_success(response=await self.run_in_executor(read))

    async def post_lock(self) -> None:
        """Lock a period of a camera."""
        body = self.json_body
        camera = self._get_camera(body["camera_identifier"], failed=True)
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {body['camera_identifier']} not found",
            )
            return
        now = utcnow()
        try:
            start = utc_from_timestamp(body["start_timestamp"])
            end = utc_from_timestamp(body["end_timestamp"])
            expires = (
                utc_from_timestamp(body["expires_at"]) if body["expires_at"] else None
            )
        except (OverflowError, OSError, ValueError):
            self.response_error(HTTPStatus.BAD_REQUEST, reason="Invalid time")
            return
        problem = None
        if end <= start:
            problem = "The end must be after the start"
        elif end > now + _CLOCKS_DIFFER:
            problem = "Only video that is recorded already can be locked"
        elif expires is not None and expires <= now:
            problem = "The lock would have ended already"
        if problem:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=problem)
            return
        user = self.current_user
        name = camera_names(self._vis, [camera.identifier])[camera.identifier]
        saved = await self.run_in_executor(
            add_lock,
            self._get_session,
            RecordingLocks(
                camera_identifier=camera.identifier,
                camera_name=name,
                start_time=start,
                end_time=end,
                reason=body["reason"],
                locked_by=user.username if user else None,
                created_at=now,
                expires_at=expires,
            ),
        )
        if saved is None:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"{name} has no recording in this period",
            )
            return
        await self.response_success(response=saved)

    async def delete_lock(self, lock_id: str) -> None:
        """Unlock a period again."""

        def remove() -> RecordingLocks | None:
            with self._get_session() as session:
                lock = session.get(RecordingLocks, int(lock_id))
                if lock is not None:
                    session.delete(lock)
                    session.commit()
                return lock

        lock = None
        if len(lock_id) < _MAX_DIGITS:
            lock = await self.run_in_executor(remove)
        if lock is None:
            self.response_error(HTTPStatus.NOT_FOUND, reason="Lock not found")
            return
        period = format_period(lock.start_time.timestamp(), lock.end_time.timestamp())
        self.audit_as(
            target=f"{period}: {lock.reason}",
            cameras={lock.camera_identifier: cast("str", lock.camera_name)},
        )
        await self.response_success()
