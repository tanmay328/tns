"""Tests for what the activity log says about a request."""

from __future__ import annotations

import importlib
import os
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest

from tns.components.webserver import audit_actions
from tns.components.webserver.api import v1
from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.audit_actions import (
    API_ACTIONS,
    Audited,
    describe_request,
    find_action,
    format_period,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

SECRET = "Pa55word-of-the-gate"


def _handlers() -> Iterator[type[BaseAPIHandler]]:
    """Import all modules, because handlers are found by the name of their file."""
    root = os.path.dirname(str(v1.__file__))
    for folder, _folders, files in os.walk(root):
        for name in files:
            if name.endswith(".py") and name != "__init__.py":
                path = os.path.relpath(os.path.join(folder, name[:-3]), root)
                module = importlib.import_module(
                    f"{v1.__name__}.{path.replace(os.sep, '.')}"
                )
                for value in vars(module).values():
                    if (
                        isinstance(value, type)
                        and issubclass(value, BaseAPIHandler)
                        and value.__module__ == module.__name__
                    ):
                        yield value


def test_every_change_is_listed() -> None:
    """A new route must say what the log tells about it, or that it tells nothing."""
    known = {
        (handler.__name__.removesuffix("APIHandler"), route["method"]): route
        for handler in _handlers()
        for route in handler.routes
    }
    changing = {
        key
        for key, route in known.items()
        if set(route["supported_methods"]) & {"POST", "PUT", "DELETE"}
    }
    assert len(changing) > 80
    assert changing - set(API_ACTIONS) == set()
    assert set(API_ACTIONS) - set(known) == set(), "routes that do not exist any more"


def test_find_action() -> None:
    """By the name of the handler and of its method."""

    class RecordingsAPIHandler:
        """Only its name counts."""

    found = find_action(RecordingsAPIHandler(), "delete_recording")
    assert found is not None
    assert found.action == "delete"
    assert find_action(RecordingsAPIHandler(), "get_recordings") is None
    assert find_action(object(), None) is None


def _describe(audited: Audited, body: Any = None, **path: Any) -> tuple[str, dict]:
    vis = MagicMock()
    vis.get_registered_identifiers.return_value = {
        "gate": SimpleNamespace(name="Front Gate")
    }
    vis.domain_registry.get_failed.return_value = {
        "yard": SimpleNamespace(error_instance=SimpleNamespace(name="Yard"))
    }
    return describe_request(
        vis,
        audited,
        path=path,
        arguments={},
        body=body,
        auth=SimpleNamespace(users={"u1": SimpleNamespace(username="ben")}),
    )


@pytest.mark.parametrize("action", [a for a in API_ACTIONS.values() if a is not None])
def test_no_secret_is_ever_described(action: Audited) -> None:
    """Whatever is sent, only names and harmless values are kept."""
    body = {
        "name": "New",
        "username": "carl",
        "password": SECRET,
        "new_password": SECRET,
        "onvif_password": SECRET,
        "token": SECRET,
        "setup_code": SECRET,
        "config": SECRET,
        "url": f"rtsp://admin:{SECRET}@192.0.2.1/1",
        "path": "recordings",
        "host": "192.0.2.1",
        "cameras": [{"identifier": "gate", "password": SECRET, "host": "192.0.2.9"}],
    }
    assert SECRET not in str(_describe(action, body))


def test_cameras_are_named() -> None:
    """Also those that failed, and those that TNS does not know."""
    action = Audited("camera", "x")
    assert _describe(action, camera_identifier="gate")[1] == {"gate": "Front Gate"}
    assert _describe(action, camera_identifiers="gate, yard,old")[1] == {
        "gate": "Front Gate",
        "yard": "Yard",
        "old": "old",
    }
    added = {"cameras": [{"identifier": "new", "name": "Garage", "host": "192.0.2.9"}]}
    assert _describe(action, added)[1] == {"new": "Garage"}
    assert _describe(action, {"identifier": "x1", "name": "Roof"})[1] == {"x1": "Roof"}
    assert _describe(action)[1] == {}


def test_targets() -> None:
    """What exactly was changed or deleted."""
    actions = API_ACTIONS

    def target(handler: str, method: str, body: Any = None, **path: Any) -> str:
        action = actions[handler, method]
        assert action is not None
        return _describe(action, body, **path)[0]

    assert target("Auth", "auth_delete", user_id="u1") == "ben"
    assert target("Recordings", "delete_recording", recording_id="7") == "recording 7"
    assert target("Recordings", "delete_recording", date="2026-12-26") == "2026-12-26"
    assert target("Recordings", "delete_all_recordings") == "all cameras"
    assert target("Recording", "put_settings_endpoint", {"b": 1, "a": SECRET}) == "a, b"


def test_format_period() -> None:
    """In the time of this PC, and without the day twice."""
    start = audit_actions.datetime.datetime(2026, 3, 4, 23, 50).timestamp()
    assert format_period(start, start + 60) == "2026-03-04 23:50:00 to 23:51:00"
    assert format_period(start, start + 900).endswith("to 2026-03-05 00:05:00")
    assert format_period(start, None) == "from 2026-03-04 23:50:00"
    assert format_period(None, None) == ""
