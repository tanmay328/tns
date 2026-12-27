"""Activity log API handler."""

from __future__ import annotations

import csv
import datetime
import io
import logging
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from sqlalchemy import select

from tns.components.storage.models import AuditLogEntries
from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.audit_actions import ACTIONS
from tns.components.webserver.auth import Role
from tns.helpers.audit_log import (
    RESULT_FAILED,
    RESULT_OK,
    RESULT_REFUSED,
    get_audit_log,
)
from tns.helpers.recording_config import (
    AUDIT_KEEP_DAYS,
    get_audit_settings,
    save_audit_settings,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from sqlalchemy import Select
    from sqlalchemy.orm import Session

LOGGER = logging.getLogger(__name__)

MAX_ENTRIES = 200
MAX_EXPORTED = 100_000

FILTERS = {
    vol.Optional("from"): vol.Coerce(float),
    vol.Optional("to"): vol.Coerce(float),
    vol.Optional("user"): str,
    vol.Optional("action"): vol.In(ACTIONS),
    vol.Optional("camera"): str,
    vol.Optional("result"): vol.In((RESULT_OK, RESULT_REFUSED, RESULT_FAILED)),
}


def _filtered(arguments: Mapping[str, Any]) -> Select[tuple[AuditLogEntries]]:
    entry = AuditLogEntries
    stmt = select(entry).order_by(entry.id.desc())
    for name, column in (("from", entry.created_at), ("to", entry.created_at)):
        if (value := arguments.get(name)) is not None:
            at = datetime.datetime.fromtimestamp(value, tz=datetime.timezone.utc)
            stmt = stmt.where(column >= at if name == "from" else column < at)
    if user := arguments.get("user"):
        stmt = stmt.where(entry.user_name == user)
    if action := arguments.get("action"):
        stmt = stmt.where(entry.action == action)
    if result := arguments.get("result"):
        stmt = stmt.where(entry.result == result)
    if camera := arguments.get("camera"):
        stmt = stmt.where(entry.cameras.has_key(camera))
    return stmt


def _as_dict(entry: AuditLogEntries) -> dict[str, Any]:
    return {
        "id": entry.id,
        "created_at": entry.created_at.isoformat(),
        "user_name": entry.user_name,
        "user_role": entry.user_role,
        "address": entry.address,
        "forwarded_for": entry.forwarded_for,
        "action": entry.action,
        "description": entry.description,
        "target": entry.target,
        "cameras": sorted(entry.cameras.values(), key=str.casefold),
        "result": entry.result,
    }


def read_entries(
    get_session: Callable[[], Session], arguments: Mapping[str, Any]
) -> dict[str, Any]:
    """Return the newest entries, and whether there are older ones."""
    limit = arguments["limit"]
    stmt = _filtered(arguments).limit(limit + 1)
    if before := arguments.get("before_id"):
        stmt = stmt.where(AuditLogEntries.id < before)
    with get_session() as session:
        entries = [_as_dict(entry) for entry in session.scalars(stmt)]
    return {"entries": entries[:limit], "has_more": len(entries) > limit}


def _cell(value: object) -> str:
    """Return text for a table. Excel would run what begins like a formula."""
    text = "" if value is None else str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def export_entries(
    get_session: Callable[[], Session],
    arguments: Mapping[str, Any],
    utc_offset: datetime.timedelta,
) -> bytes:
    """Return entries as a CSV file, with the times of the user."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ["Time", "User", "Role", "Address", "Address claimed by a proxy"]
        + ["What", "Details", "Cameras", "Result"]
    )
    with get_session() as session:
        for entry in session.scalars(
            _filtered(arguments).limit(MAX_EXPORTED).execution_options(yield_per=1000)
        ):
            row = _as_dict(entry)
            at = (entry.created_at + utc_offset).strftime("%Y-%m-%d %H:%M:%S")
            writer.writerow(
                _cell(value)
                for value in (
                    at,
                    row["user_name"],
                    row["user_role"],
                    row["address"],
                    row["forwarded_for"],
                    row["description"],
                    row["target"],
                    ", ".join(row["cameras"]),
                    row["result"],
                )
            )
    # Excel only reads other letters than ours correctly with this mark
    return output.getvalue().encode("utf-8-sig")


class AuditAPIHandler(BaseAPIHandler):
    """Handler for reading who did what. Nothing here can change an entry."""

    routes = [
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/audit",
            "supported_methods": ["GET"],
            "method": "get_entries",
            "request_arguments_schema": vol.Schema(
                {
                    **FILTERS,
                    vol.Optional("before_id"): vol.Coerce(int),
                    vol.Optional("limit", default=50): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=MAX_ENTRIES)
                    ),
                }
            ),
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/audit/users",
            "supported_methods": ["GET"],
            "method": "get_users",
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/audit/export",
            "supported_methods": ["GET"],
            "method": "export",
            "request_arguments_schema": vol.Schema(FILTERS),
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/audit/settings",
            "supported_methods": ["GET"],
            "method": "get_settings",
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/audit/settings",
            "supported_methods": ["PUT"],
            "method": "put_settings",
            "json_body_schema": vol.Schema(
                {vol.Required("keep_days"): vol.In(AUDIT_KEEP_DAYS)}
            ),
        },
    ]

    async def get_entries(self) -> None:
        """Return the newest entries that match."""
        await self.response_success(
            response=await self.run_in_executor(
                read_entries, self._get_session, self.request_arguments
            )
        )

    async def get_users(self) -> None:
        """Return the names of everybody in the log, also of deleted users."""

        def read() -> list[str]:
            stmt = (
                select(AuditLogEntries.user_name)
                .where(AuditLogEntries.user_name.isnot(None))
                .distinct()
                .order_by(AuditLogEntries.user_name)
            )
            with self._get_session() as session:
                return [name for name in session.scalars(stmt) if name]

        await self.response_success(
            response={"users": await self.run_in_executor(read)}
        )

    async def export(self) -> None:
        """Return the entries that match as a file."""
        content = await self.run_in_executor(
            export_entries, self._get_session, self.request_arguments, self.utc_offset
        )
        await self.response_success(
            response=content,
            headers={
                "Content-Type": "text/csv; charset=utf-8",
                "Content-Disposition": 'attachment; filename="tns-activity-log.csv"',
            },
        )

    async def get_settings(self) -> None:
        """Return how long entries are kept."""
        await self.response_success(
            response=await self.run_in_executor(get_audit_settings, self._vis)
        )

    async def put_settings(self) -> None:
        """Save how long entries are kept."""
        try:
            settings = await self.run_in_executor(
                save_audit_settings, self._vis, self.json_body
            )
        except OSError as error:
            LOGGER.error("Failed saving the settings of the activity log: %s", error)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR, reason="Failed writing the settings"
            )
            return
        if log := get_audit_log(self._vis):
            log.forget_soon()
        await self.response_success(response=settings)
