"""Tests for the offline ``python -m tns reset-admin`` recovery command."""

from __future__ import annotations

import os

import pytest

from tns.components.webserver import reset_admin
from tns.components.webserver.auth import Auth, Role
from tns.components.webserver.config import AuthConfig

GOOD = "Recover123"


@pytest.fixture(name="auth")
def fixture_auth() -> Auth:
    """Return an auth store on the per-test isolated storage path."""
    return Auth(None, AuthConfig())  # type: ignore[arg-type]


def _run(auth: Auth, argv: list[str], answers: list[str], running: bool = False):
    replies = iter(answers)
    return reset_admin.run(
        argv, prompt=lambda _msg: next(replies), is_running=lambda: running, auth=auth
    )


def test_resets_only_admin_and_revives_login(auth: Auth) -> None:
    """With one Super Admin and no --username, that admin is reset."""
    user = auth.add_user("Owner", "owner", "OldPass111", Role.ADMIN)
    assert _run(auth, [], [GOOD, GOOD]) == 0
    assert auth.validate_user("owner", GOOD).id == user.id
    assert os.path.exists(auth.onboarding_path())


def test_creates_recovery_admin_when_none(auth: Auth) -> None:
    """An empty store needs --username and then gets a recovery Super Admin."""
    assert _run(auth, [], [GOOD, GOOD]) == 1
    assert _run(auth, ["--username", "Rescue"], [GOOD, GOOD]) == 0
    rescue = next(iter(auth.users.values()))
    assert rescue.username == "rescue"
    assert rescue.role == Role.ADMIN
    assert auth.onboarding_complete()


def test_refuses_while_running_weak_or_mismatch(auth: Auth) -> None:
    """TNS must be stopped, the password strong and typed twice the same."""
    auth.add_user("Owner", "owner", "OldPass111", Role.ADMIN)
    assert _run(auth, [], [GOOD, GOOD], running=True) == 2
    assert _run(auth, [], ["weak", "weak"]) == 1
    assert _run(auth, [], [GOOD, "Other1234"]) == 1
    assert auth.validate_user("owner", "OldPass111")


def test_never_promotes_a_non_admin(auth: Auth) -> None:
    """Resetting an operator account is refused; roles never change here."""
    auth.add_user("Owner", "owner", "OldPass111", Role.ADMIN)
    auth.add_user("Guard", "guard", "GuardPass1", Role.READ)
    assert _run(auth, ["--username", "guard"], [GOOD, GOOD]) == 1
    guard = next(u for u in auth.users.values() if u.username == "guard")
    assert guard.role == Role.READ


def test_several_admins_need_a_choice(auth: Auth) -> None:
    """With more than one Super Admin the operator must pick one."""
    auth.add_user("A", "alpha", "AlphaPass1", Role.ADMIN)
    auth.add_user("B", "bravo", "BravoPass1", Role.ADMIN)
    assert _run(auth, [], [GOOD, GOOD]) == 1
    assert _run(auth, ["--username", "bravo"], [GOOD, GOOD]) == 0
