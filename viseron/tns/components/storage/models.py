"""Database models for storage component."""

from __future__ import annotations

import datetime
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Label,
    LargeBinary,
    Sequence,
    String,
    text,
    types,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.sql import expression

ColumnMeta = dict[str, str]


class UTCDateTime(types.TypeDecorator):
    """A DateTime type which can only store UTC datetimes."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, _dialect):
        """Remove timezone info from datetime."""
        # Only allow UTC datetimes
        if isinstance(value, datetime.datetime):
            if value.tzinfo is None:
                raise ValueError("Only UTC datetimes are allowed")
            return value.replace(tzinfo=None)
        return value

    def process_result_value(self, value, _dialect):
        """Add timezone info to datetime."""
        if isinstance(value, datetime.datetime):
            return value.replace(tzinfo=datetime.timezone.utc)
        return value

    class Comparator(DateTime.Comparator):
        """Comparator for UTCDateTime."""

        def local(
            self, utc_offset: datetime.timedelta | None = None
        ) -> Label | ColumnElement:
            """Convert UTC timestamp to local time using PostgreSQL timezone arithmetic.

            Args:
                utc_offset: User's UTC offset as timedelta (e.g., timedelta(hours=-5))

            Returns:
                Column expression with localized timestamp
            """
            if utc_offset is None:
                return self.expr

            # Convert timedelta to PostgreSQL interval string
            total_seconds = int(utc_offset.total_seconds())
            hours, remainder = divmod(abs(total_seconds), 3600)
            minutes, _seconds = divmod(remainder, 60)
            offset_str = f"{'-' if total_seconds < 0 else '+'}{hours:02d}:{minutes:02d}"

            # Convert UTC timestamp to local time using interval arithmetic
            return (self.expr + text(f"interval '{offset_str}'")).label(
                "local_timestamp"
            )

    comparator_factory = Comparator


class UTCNow(expression.FunctionElement):  # pylint: disable=inconsistent-mro
    """Return the current timestamp in UTC."""

    type = UTCDateTime()
    inherit_cache = True


@compiles(UTCNow, "postgresql")
def pg_utcnow(
    _element, _compiler, **_kw
) -> Literal["TIMEZONE('utc', CURRENT_TIMESTAMP)"]:
    """Compile utcnow function for postgresql."""
    return "TIMEZONE('utc', CURRENT_TIMESTAMP)"


class Base(DeclarativeBase):
    """Base class for database models."""

    type_annotation_map = {ColumnMeta: JSONB}


FILE_KEY_SEQUENCE = Sequence("files_file_key_seq", metadata=Base.metadata)


class Files(Base):
    """Database model for files."""

    __tablename__ = "files"

    __table_args__ = (
        Index("idx_files_path", "path"),
        Index("idx_files_camera_id", "camera_identifier"),
        Index(
            "idx_files_tier_lookup",
            "camera_identifier",
            "tier_id",
            "category",
            "subcategory",
        ),
        Index("idx_files_file_key", "file_key"),
        Index(
            "idx_files_name_lookup",
            "camera_identifier",
            "category",
            "subcategory",
            "filename",
        ),
        Index(
            "idx_files_orig_ctime_lookup",
            "camera_identifier",
            "category",
            "subcategory",
            "orig_ctime",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Identifies the logical file across tier moves. Not unique: the source and
    # destination rows carry the same key while a move is in flight.
    file_key: Mapped[int] = mapped_column(
        BigInteger,
        FILE_KEY_SEQUENCE,
        server_default=FILE_KEY_SEQUENCE.next_value(),
    )
    tier_id: Mapped[int] = mapped_column(Integer)
    tier_path: Mapped[str] = mapped_column(String)
    camera_identifier: Mapped[str] = mapped_column(String)
    category: Mapped[str] = mapped_column(String)
    subcategory: Mapped[str] = mapped_column(String)
    path: Mapped[str] = mapped_column(String, unique=True)
    directory: Mapped[str] = mapped_column(String)
    filename: Mapped[str] = mapped_column(String)
    size: Mapped[int] = mapped_column(BigInteger)
    duration: Mapped[float] = mapped_column(Float, nullable=True)
    orig_ctime: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), nullable=False
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), server_default=UTCNow(), nullable=True
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), onupdate=UTCNow(), nullable=True
    )


@dataclass
class FilesMeta:
    """Files meta dataclass.

    Holds temporary information about files before they are inserted into the DB.
    """

    orig_ctime: datetime.datetime
    duration: float | None
    file_key: int | None = None


@dataclass
class PendingMove:
    """Destination of a file that is being moved to another tier."""

    dst: str
    tier_id: int
    tier_path: str


class TriggerTypes(Enum):
    """Built-in trigger types for recordings.

    Kept as a backward-compatible constant namespace: existing callers compare
    ``rec.trigger_type == TriggerTypes.PEOPLE_COUNTER`` and many modules import
    these members. Custom/plugin event types are stored as plain strings via
    :class:`FlexibleTriggerType` and never need an entry here.
    """

    MOTION = "motion"
    OBJECT = "object"
    MANUAL = "manual"
    TRESPASS = "trespass"
    PEOPLE_COUNTER = "people_counter"
    LICENSE_PLATE = "license_plate"


class FlexibleTriggerType(types.TypeDecorator):
    """String(64)-backed trigger type accepting enum members or custom slugs.

    Stores a lowercase string. On load, returns the matching :class:`TriggerTypes`
    member for built-in values (so existing enum comparisons keep working) and a
    plain ``str`` for custom future event types (e.g. ``"fighting"``).
    """

    impl = String(64)
    cache_ok = True

    _MAX_LEN = 64

    def process_bind_param(self, value, _dialect):
        """Accept a TriggerTypes member or any non-empty slug; store lowercase."""
        if value is None:
            return None
        if isinstance(value, TriggerTypes):
            return value.value
        if isinstance(value, str):
            cleaned = value.strip().lower()
            if not cleaned:
                raise ValueError("Trigger type must be a non-empty string")
            if len(cleaned) > self._MAX_LEN:
                raise ValueError(
                    f"Trigger type exceeds {self._MAX_LEN} characters: {value!r}"
                )
            return cleaned
        raise ValueError(f"Unsupported trigger type value: {value!r}")

    def process_result_value(self, value, _dialect):
        """Return a TriggerTypes member for built-ins, else the plain string."""
        if value is None:
            return None
        normalized = value.strip().lower() if isinstance(value, str) else value
        try:
            return TriggerTypes(normalized)
        except ValueError:
            return normalized


class Recordings(Base):
    """Database model for recordings."""

    __tablename__ = "recordings"

    __table_args__ = (
        Index(
            "idx_recordings_camera_times", "camera_identifier", "start_time", "end_time"
        ),
        Index("idx_recordings_thumbnail", "thumbnail_path"),
        Index("idx_recordings_clip", "clip_path"),
        Index("idx_recordings_trigger_type", "trigger_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_identifier: Mapped[str] = mapped_column(String)
    start_time: Mapped[datetime.datetime] = mapped_column(UTCDateTime(timezone=False))
    end_time: Mapped[datetime.datetime | None] = mapped_column(
        UTCDateTime(timezone=False), nullable=True
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), server_default=UTCNow(), nullable=True
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), onupdate=UTCNow(), nullable=True
    )

    trigger_type: Mapped[TriggerTypes | str | None] = mapped_column(
        FlexibleTriggerType(), nullable=True
    )
    initial_trigger_type: Mapped[TriggerTypes | str | None] = mapped_column(
        FlexibleTriggerType(), nullable=True
    )
    trigger_direction: Mapped[str | None] = mapped_column(String(8), nullable=True)
    trigger_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thumbnail_path: Mapped[str] = mapped_column(String, nullable=True)
    clip_path: Mapped[str] = mapped_column(String, nullable=True)
    adjusted_start_time: Mapped[datetime.datetime | None] = mapped_column(
        UTCDateTime(timezone=False), nullable=False
    )

    def get_fragments(
        self, lookback: float, get_session: Callable[[], Session], now=None
    ):
        """Get all files for this recording.

        Local import to avoid circular imports.
        """
        # pylint: disable-next=import-outside-toplevel
        from tns.components.storage.queries import (  # noqa: PLC0415
            get_recording_fragments,
        )

        return get_recording_fragments(self.id, lookback, get_session, now)


class Objects(Base):
    """Database model for objects."""

    __tablename__ = "objects"

    __table_args__ = (Index("idx_objects_snapshot", "snapshot_path"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_identifier: Mapped[str] = mapped_column(String)
    label: Mapped[str] = mapped_column(String)
    confidence: Mapped[float] = mapped_column(Float)
    width: Mapped[float] = mapped_column(Float)
    height: Mapped[float] = mapped_column(Float)
    x1: Mapped[float] = mapped_column(Float)
    y1: Mapped[float] = mapped_column(Float)
    x2: Mapped[float] = mapped_column(Float)
    y2: Mapped[float] = mapped_column(Float)
    snapshot_path: Mapped[str] = mapped_column(String, nullable=True)
    zone: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), server_default=UTCNow(), nullable=True
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), onupdate=UTCNow(), nullable=True
    )


class Motion(Base):
    """Database model for motion."""

    __tablename__ = "motion"

    __table_args__ = (Index("idx_motion_snapshot", "snapshot_path"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_identifier: Mapped[str] = mapped_column(String)
    start_time: Mapped[datetime.datetime] = mapped_column(UTCDateTime(timezone=False))
    end_time: Mapped[datetime.datetime | None] = mapped_column(
        UTCDateTime(timezone=False), nullable=True
    )
    snapshot_path: Mapped[str] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), server_default=UTCNow(), nullable=True
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), onupdate=UTCNow(), nullable=True
    )


class MotionContours(Base):
    """Database model for motion contours."""

    __tablename__ = "motion_contours"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    motion_id: Mapped[int] = mapped_column(Integer)
    contour: Mapped[LargeBinary] = mapped_column(LargeBinary)
    created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), server_default=UTCNow(), nullable=True
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), onupdate=UTCNow(), nullable=True
    )


class PostProcessorResults(Base):
    """Database model for post processor results."""

    __tablename__ = "post_processor_results"

    __table_args__ = (Index("idx_ppr_snapshot", "snapshot_path"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_identifier: Mapped[str] = mapped_column(String)
    domain: Mapped[str] = mapped_column(String)
    snapshot_path: Mapped[str] = mapped_column(String, nullable=True)
    data: Mapped[ColumnMeta] = mapped_column(JSONB)
    created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), server_default=UTCNow(), nullable=True
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), onupdate=UTCNow(), nullable=True
    )


class Events(Base):
    """Database model for dispatched events."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String)
    data: Mapped[ColumnMeta] = mapped_column(JSONB)
    created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), server_default=UTCNow(), nullable=True
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), onupdate=UTCNow(), nullable=True
    )


class TripwireEvents(Base):
    """Persistent log of every individual tripwire line crossing."""

    __tablename__ = "tripwire_events"

    __table_args__ = (
        Index(
            "idx_tripwire_events_camera_time_dir",
            "camera_identifier",
            "crossed_at",
            "direction",
        ),
        Index("idx_tripwire_events_recording_id", "recording_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_identifier: Mapped[str] = mapped_column(String, nullable=False)
    recording_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("recordings.id", ondelete="SET NULL"),
        nullable=True,
    )
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    label: Mapped[str] = mapped_column(
        String(64), nullable=False, default="person", server_default="person"
    )
    crossed_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), nullable=False
    )


class Alerts(Base):
    """Problems the user was told about, for example a camera that is offline."""

    __tablename__ = "alerts"

    __table_args__ = (Index("idx_alerts_opened_at", "opened_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # Names by camera identifier or drive, and which of them still fail
    subjects: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    failing: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    details: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    opened_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), nullable=False
    )
    closed_at: Mapped[datetime.datetime | None] = mapped_column(
        UTCDateTime(timezone=False), nullable=True
    )


class AuditLogEntries(Base):
    """Who did what. TNS never changes a row, and only removes them by age."""

    __tablename__ = "audit_log"

    __table_args__ = (Index("idx_audit_log_created_at", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), nullable=False
    )
    # As text, so the entry stays readable when the user or camera is gone
    user_name: Mapped[str | None] = mapped_column(String, nullable=True)
    user_role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    address: Mapped[str | None] = mapped_column(String, nullable=True)
    forwarded_for: Mapped[str | None] = mapped_column(String, nullable=True)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(String, nullable=False)
    target: Mapped[str] = mapped_column(String, nullable=False)
    cameras: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    result: Mapped[str] = mapped_column(String(16), nullable=False)


class RecordingLocks(Base):
    """Periods of a camera that must not be deleted, see locks.py."""

    __tablename__ = "recording_locks"

    __table_args__ = (
        Index(
            "idx_recording_locks_camera_times",
            "camera_identifier",
            "start_time",
            "end_time",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_identifier: Mapped[str] = mapped_column(String, nullable=False)
    # As text, so the lock stays readable when the camera or user is gone
    camera_name: Mapped[str] = mapped_column(String, nullable=False)
    start_time: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), nullable=False
    )
    end_time: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), nullable=False
    )
    reason: Mapped[str] = mapped_column(String, nullable=False)
    locked_by: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        UTCDateTime(timezone=False), nullable=False
    )
    expires_at: Mapped[datetime.datetime | None] = mapped_column(
        UTCDateTime(timezone=False), nullable=True
    )
