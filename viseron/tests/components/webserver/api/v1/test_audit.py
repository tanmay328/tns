"""Tests for the activity log API, and for what requests leave behind in it."""

from __future__ import annotations

import csv
import io
import json
from typing import Any
from unittest.mock import MagicMock, PropertyMock, patch
from urllib.parse import urlencode

from sqlalchemy import delete
from tns.components.storage.models import AuditLogEntries
from tns.components.webserver.auth import Role, User
from tns.helpers.audit_log import DATA_AUDIT_LOG, AuditEntry, AuditLog

from tests.components.webserver.common import READ_USER_ID, USER_ID, TestAppBaseAuth

BASE = "tns.components.webserver"


class TestAuditAPIHandler(TestAppBaseAuth):
    """Test the activity log with the real database of the application."""

    def setUp(self) -> None:
        """Keep the entries instead of saving them."""
        super().setUp()
        self.log = MagicMock(spec=AuditLog)
        self.log.record.side_effect = lambda entry: self.entries.append(entry)  # noqa: PLW0108
        self.log.record_watching.side_effect = self.log.record.side_effect
        self.entries: list[AuditEntry] = []
        self.vis.data[DATA_AUDIT_LOG] = self.log

    def _send(self, method: str, path: str, body: Any = None, **kwargs: Any) -> int:
        self.entries.clear()
        fetch = kwargs.pop("fetch", self.fetch_with_auth)
        content = json.dumps(body) if body is not None else ""
        if method in ("GET", "DELETE"):
            return fetch(f"/api/v1{path}", method=method, **kwargs).code
        return fetch(f"/api/v1{path}", method=method, body=content, **kwargs).code

    def test_change_is_remembered(self) -> None:
        """Who, from where, and what, but no values."""
        assert (
            self._send("PUT", "/alerts/settings", {"offline_after_seconds": 90}) == 200
        )
        (entry,) = self.entries
        assert entry.user_name == "asd"
        assert entry.user_role == "admin"
        assert entry.address == "127.0.0.1"
        assert entry.action == "settings"
        assert entry.target == "offline after seconds"
        assert entry.result == "ok"

    def test_deleted_user_keeps_the_name(self) -> None:
        """The name is read before it is gone."""
        assert self._send("DELETE", f"/auth/user/{READ_USER_ID}") == 200
        assert self.entries[0].target == "read_user"

    def test_refused_and_failed(self) -> None:
        """An attempt is worth knowing too."""
        assert self._send("PUT", "/alerts/settings", {"nonsense": 1}) == 400
        assert [entry.result for entry in self.entries] == ["failed"]
        with (
            patch(f"{BASE}.api.handlers.BaseAPIHandler.validate_auth_header"),
            patch(
                f"{BASE}.request_handler.TNSRequestHandler.current_user",
                new_callable=PropertyMock,
                return_value=User("Ben", "ben", "x", Role.READ),
            ),
        ):
            path = "/recordings/continuous/gate/2026-12-26"
            assert self._send("DELETE", path, fetch=self.fetch) == 403
        (entry,) = self.entries
        assert (entry.user_name, entry.result) == ("ben", "refused")
        assert entry.cameras == {"gate": "gate"}

    def test_reading_leaves_nothing(self) -> None:
        """Only watching recordings does."""
        assert self._send("GET", "/alerts") == 200
        assert not self.entries

    def test_forged_cookie_never_gives_a_name(self) -> None:
        """Anybody can send the cookie that says who it is."""
        # Writes the users of these tests
        self._send("GET", "/alerts")
        forged = {"headers": {"Cookie": f"user={USER_ID}"}, "fetch": self.fetch}
        assert self._send("PUT", "/alerts/settings", {}, **forged) == 401
        assert not self.entries
        login = {"username": "asd", "password": "wrong", "client_id": "x"}
        forged = {"headers": {"Cookie": f"user={USER_ID}"}, "fetch": self.fetch}
        assert self._send("POST", "/auth/login", login, **forged) == 401
        (entry,) = self.entries
        assert entry.user_name is None
        assert entry.description == "Failed to sign in"
        assert entry.target == "user asd"
        assert entry.result == "refused"

    def test_password_typed_as_user_name_is_not_kept(self) -> None:
        """It happens to everybody."""
        login = {"username": "My-Secret-1", "password": "x", "client_id": "x"}
        assert self._send("POST", "/auth/login", login, fetch=self.fetch) == 401
        assert "secret" not in str(self.entries[0]).lower()

    def test_claimed_address_is_kept_apart(self) -> None:
        """A proxy header can say anything."""
        headers = {"X-Real-Ip": "203.0.113.5"}
        self._send("POST", "/alerts/test", headers=headers)
        assert self.entries[0].address == "127.0.0.1"

    def test_log_that_fails_breaks_nothing(self) -> None:
        """The action itself matters more."""
        self.log.record.side_effect = RuntimeError
        assert self._send("POST", "/alerts/test") == 200
        self.vis.data.pop(DATA_AUDIT_LOG)
        assert self._send("POST", "/alerts/test") == 200


class TestReadAudit(TestAppBaseAuth):
    """Reading, filtering and exporting."""

    def setUp(self) -> None:
        """Save some entries."""
        super().setUp()
        self.vis.data.pop(DATA_AUDIT_LOG).stop()
        with self.vis.storage.get_session() as session:
            session.execute(delete(AuditLogEntries))
            session.commit()
        log = AuditLog(self.vis.storage.get_session, lambda: 0)
        log.start()
        for number in range(5):
            log.record(
                AuditEntry(
                    "delete" if number % 2 else "watch",
                    f"entry {number}",
                    "anna" if number < 3 else "ben",
                    target="=1+1" if number == 4 else "",
                    cameras={"gate": "Gate"} if number in (1, 4) else {},
                    result="refused" if number == 3 else "ok",
                )
            )
        log.stop()

    def _get(self, path: str = "", **arguments: Any) -> Any:
        query = f"?{urlencode(arguments)}" if arguments else ""
        response = self.fetch_with_auth(f"/api/v1/audit{path}{query}")
        assert response.code == 200
        return response.body

    def _found(self, **arguments: Any) -> list[str]:
        entries = json.loads(self._get(**arguments))["entries"]
        return [entry["description"][-1] for entry in entries]

    def test_filters_and_pages(self) -> None:
        """The newest first."""
        assert self._found() == ["4", "3", "2", "1", "0"]
        assert self._found(user="ben") == ["4", "3"]
        assert self._found(action="delete") == ["3", "1"]
        assert self._found(camera="gate") == ["4", "1"]
        assert self._found(result="refused") == ["3"]
        assert self._found(to=1) == []
        page = json.loads(self._get(limit=2))
        assert page["has_more"] is True
        page = json.loads(self._get(limit=3, before_id=page["entries"][-1]["id"]))
        assert [entry["description"][-1] for entry in page["entries"]] == list("210")
        assert page["has_more"] is False
        assert page["entries"][1]["cameras"] == ["Gate"]
        assert json.loads(self._get("/users")) == {"users": ["anna", "ben"]}

    def test_export(self) -> None:
        """A table that Excel can not take for formulas."""
        text = self._get("/export", user="ben").decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text)))
        assert rows[0][:2] == ["Time", "User"]
        assert [row[5] for row in rows[1:]] == ["entry 4", "entry 3"]
        assert rows[1][6] == "'=1+1"

    def test_settings(self) -> None:
        """Only the choices that are offered."""
        path = "/api/v1/audit/settings"
        assert json.loads(self._get("/settings")) == {"keep_days": 365}
        for days, code in ((90, 200), (0, 200), (1, 400)):
            body = json.dumps({"keep_days": days})
            assert self.fetch_with_auth(path, method="PUT", body=body).code == code
        assert json.loads(self._get("/settings")) == {"keep_days": 0}

    def test_nobody_can_change_it(self) -> None:
        """There is no way to change or delete an entry, and others can not read it."""
        for method in ("DELETE", "PUT", "POST"):
            body = {} if method == "DELETE" else {"body": "{}"}
            assert (
                self.fetch_with_auth("/api/v1/audit", method=method, **body).code == 405
            )
        assert self.fetch("/api/v1/audit").code == 401
