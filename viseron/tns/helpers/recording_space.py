"""Estimate how long the drive lasts when cameras record 24/7."""

from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from tns.components.storage.const import (
    COMPONENT as STORAGE_COMPONENT,
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.models import Files
from tns.helpers import utcnow
from tns.helpers.disk_space import GB, reserve_of
from tns.helpers.recording_config import (
    DEFAULT_RETENTION_DAYS,
    get_alert_settings,
    get_recording_settings,
)

if TYPE_CHECKING:
    from tns import TNS

LOGGER = logging.getLogger(__name__)

MEASURED_OVER: Final = datetime.timedelta(days=1)
SECONDS_PER_DAY: Final = 86400
# A few seconds of video say nothing about a day
_MIN_MEASURED_SECONDS: Final = 60


def _recorded(vis: TNS | None, path: str) -> tuple[int, dict[str, int]]:
    """Return the size of the recordings, and what each camera records a day."""
    storage = vis.data.get(STORAGE_COMPONENT) if vis is not None else None
    if storage is None:
        return 0, {}
    segments = (
        Files.category == TIER_CATEGORY_RECORDER,
        Files.subcategory == TIER_SUBCATEGORY_SEGMENTS,
    )
    try:
        with storage.get_session() as session:
            total = session.execute(
                select(func.coalesce(func.sum(Files.size), 0)).where(
                    *segments, Files.tier_path == path
                )
            ).scalar_one()
            rows = session.execute(
                select(
                    Files.camera_identifier,
                    func.sum(Files.size),
                    func.sum(Files.duration),
                )
                .where(
                    *segments,
                    Files.duration > 0,
                    Files.orig_ctime >= utcnow() - MEASURED_OVER,
                )
                .group_by(Files.camera_identifier)
            ).all()
    except SQLAlchemyError as error:
        LOGGER.debug("Could not measure the recordings: %s", error)
        return 0, {}
    return int(total), {
        identifier: int(float(size) / seconds * SECONDS_PER_DAY)
        for identifier, size, seconds in rows
        if seconds >= _MIN_MEASURED_SECONDS
    }


def recording_space(vis: TNS | None, config_path: str) -> dict[str, Any]:
    """Return what an estimate for new cameras needs."""
    settings = get_recording_settings(vis, config_path)
    storage = settings["storage"]
    alerts = get_alert_settings(vis)
    disk = storage["disk"]
    wanted = alerts["disk_reserve_gb"]
    reserve = reserve_of(
        int(disk["total_gb"] * GB), None if wanted is None else int(wanted * GB)
    )
    recorded, measured = _recorded(vis, storage["recorder_path"])
    continuous = [
        identifier
        for identifier, camera in settings["cameras"].items()
        if camera["effective_continuous_recording"]
    ]
    typical = sum(measured.values()) // len(measured) if measured else None
    rule = storage["continuous"]
    days = rule["max_age_days"] + rule["max_age_hours"] / 24
    limit = int(rule["max_size_gb"] * GB) or None
    return {
        "path": storage["recorder_path"],
        # What is recorded now makes room for what comes
        "usable_bytes": max(int(disk["free_gb"] * GB) - reserve, 0) + recorded,
        "bytes_per_day": {
            identifier: measured.get(identifier) for identifier in continuous
        },
        "typical_bytes_per_day": typical,
        "keep_days": days if rule["enabled"] else DEFAULT_RETENTION_DAYS,
        "size_limit_bytes": limit if rule["enabled"] else None,
        "deletes_oldest": alerts["disk_action"] == "delete_oldest",
    }
