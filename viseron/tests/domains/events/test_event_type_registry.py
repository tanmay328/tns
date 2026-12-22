"""Test the extensible event type registry, FlexibleTriggerType, and routing."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
import tornado.routing
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from tns.components.storage.models import FlexibleTriggerType, TriggerTypes
from tns.components.webserver.api.const import API_BASE
from tns.components.webserver.api.v1.events import EventsAPIHandler
from tns.domains.events.registry import EventTypeRegistry, EventTypeSpec


class TestEventTypeRegistry:
    """Registry registration / validation / normalization behavior."""

    def test_register_custom_type_appears(self):
        """A synthetic custom type registers and appears in list_all()."""
        registry = EventTypeRegistry()
        spec = EventTypeSpec(
            "custom_door_open", "Door Open", "custom", storage_subdir="door_open"
        )
        registry.register(spec)
        assert spec in registry.list_all()
        assert registry.get("custom_door_open") == spec

    def test_invalid_and_conflicting_registration_raise(self):
        """Invalid slugs and conflicting duplicates raise ValueError."""
        registry = EventTypeRegistry()
        with pytest.raises(ValueError):
            registry.register(EventTypeSpec("Bad Type!", "Bad", "custom"))
        with pytest.raises(ValueError):
            registry.register(EventTypeSpec("", "Empty", "custom"))

        registry.register(EventTypeSpec("thing", "Thing", "custom"))
        with pytest.raises(ValueError):
            registry.register(EventTypeSpec("thing", "Different", "custom"))
        # Re-registering the identical spec is a no-op, not an error.
        registry.register(EventTypeSpec("thing", "Thing", "custom"))
        # allow_override permits replacing with a different spec.
        registry.register(
            EventTypeSpec("thing", "Renamed", "custom"), allow_override=True
        )
        assert registry.get("thing").display_name == "Renamed"

    def test_unregister_leaves_builtins(self):
        """unregister removes a custom type without touching others."""
        registry = EventTypeRegistry()
        registry.register(EventTypeSpec("motion", "Motion", "core"))
        registry.register(EventTypeSpec("custom_x", "Custom X", "custom"))
        registry.unregister("custom_x")
        registry.unregister("does_not_exist")
        assert registry.get("custom_x") is None
        assert registry.get("motion") is not None

    def test_normalize_accepts_enum_and_uppercase(self):
        """normalize_event_type accepts enum, uppercase label, and slug."""
        registry = EventTypeRegistry()
        assert registry.normalize_event_type(TriggerTypes.TRESPASS) == "trespass"
        assert registry.normalize_event_type("PEOPLE_COUNTER") == "people_counter"
        assert registry.normalize_event_type("motion") == "motion"
        assert registry.normalize_event_type(None) is None


class _FlexBase(DeclarativeBase):
    """Isolated declarative base for the round-trip table."""


class _FlexRow(_FlexBase):
    __tablename__ = "flex_trigger_rows"

    id: Mapped[int] = mapped_column(sa.Integer, primary_key=True, autoincrement=True)
    trigger_type: Mapped[TriggerTypes | str | None] = mapped_column(
        FlexibleTriggerType(), nullable=True
    )


class TestFlexibleTriggerType:
    """Round-trip built-in enums and custom strings on a real SQLite table."""

    def test_roundtrip_builtin_and_custom(self):
        """Built-in enums return as TriggerTypes; custom strings stay strings."""
        engine = sa.create_engine("sqlite://")
        _FlexBase.metadata.create_all(engine)

        with Session(engine) as session:
            session.add(_FlexRow(trigger_type=TriggerTypes.TRESPASS))
            session.add(_FlexRow(trigger_type="MOTION"))
            session.add(_FlexRow(trigger_type="custom_fighting"))
            session.add(_FlexRow(trigger_type=None))
            session.commit()

        with Session(engine) as session:
            rows = session.execute(
                sa.select(_FlexRow).order_by(_FlexRow.id)
            ).scalars().all()

        assert rows[0].trigger_type == TriggerTypes.TRESPASS
        assert rows[1].trigger_type == TriggerTypes.MOTION
        assert rows[2].trigger_type == "custom_fighting"
        assert rows[3].trigger_type is None

    def test_invalid_bind_values_rejected(self):
        """Empty and over-long slugs are rejected at bind time."""
        engine = sa.create_engine("sqlite://")
        _FlexBase.metadata.create_all(engine)
        with Session(engine) as session:
            session.add(_FlexRow(trigger_type="x" * 65))
            with pytest.raises((ValueError, sa.exc.StatementError)):
                session.commit()


class TestEventsRouteOrdering:
    """The /events/types route must win over the dynamic camera route."""

    def test_types_route_matches_types_handler(self):
        """First matching route for /events/types is the types handler."""
        path = f"{API_BASE}/events/types"
        matched = None
        for route in EventsAPIHandler.routes:
            regex = tornado.routing.PathMatches(
                f"{API_BASE}{route['path_pattern']}"
            ).regex
            if regex.match(path):
                matched = route
                break
        assert matched is not None
        assert matched["method"] == "get_event_types"
