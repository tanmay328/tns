"""Offline Super Admin password recovery: ``python -m tns reset-admin``.

Runs only on the TNS machine with TNS stopped. It edits the local auth store
directly and never listens on the network, so physical/OS access to the machine
is the only way to use it (the same trust model as a vendor NVR reset button).
"""

from __future__ import annotations

import argparse
import getpass
import socket
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from tns.components.webserver.auth import (
    Auth,
    Role,
    UserExistsError,
    password_problem,
)
from tns.components.webserver.config import AuthConfig
from tns.const import DEFAULT_PORT

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

COMMAND = "reset-admin"


class ResetAdminError(Exception):
    """Reset could not be done; the message is shown to the operator."""


def tns_is_running(port: int = DEFAULT_PORT) -> bool:
    """Return True if something accepts connections on the TNS web port."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def reset_admin(
    auth: Auth,
    username: str | None,
    password: str,
    name: str | None = None,
) -> str:
    """Reset an admin's password, or create a recovery admin. Return a summary."""
    if problem := password_problem(password):
        raise ResetAdminError(problem)

    admins = [u for u in auth.users.values() if u.role == Role.ADMIN]
    if username is None:
        if len(admins) == 1:
            username = admins[0].username
        elif not admins:
            raise ResetAdminError(
                "No Super Admin exists. Pass --username to create a recovery admin."
            )
        else:
            names = ", ".join(sorted(u.username for u in admins))
            raise ResetAdminError(
                f"Several Super Admins exist ({names}). Pass --username to choose."
            )

    normalized = username.strip().casefold()
    existing = next(
        (u for u in auth.users.values() if u.username == normalized), None
    )
    if existing is not None:
        if existing.role != Role.ADMIN:
            raise ResetAdminError(
                f"User '{normalized}' is not a Super Admin. Choose a Super Admin or a"
                " new username."
            )
        auth.change_password(existing.id, password)
        if not existing.enabled:
            existing.enabled = True
            auth.save()
        Path(auth.onboarding_path()).touch()
        return f"Password reset for Super Admin '{normalized}'."

    try:
        auth.add_user(name or normalized, normalized, password, Role.ADMIN)
    except UserExistsError as error:
        raise ResetAdminError(str(error)) from error
    Path(auth.onboarding_path()).touch()
    return f"Recovery Super Admin '{normalized}' created."


def run(
    argv: Sequence[str],
    *,
    prompt: Callable[[str], str] = getpass.getpass,
    is_running: Callable[[], bool] = tns_is_running,
    auth: Auth | None = None,
) -> int:
    """Entry point for ``python -m tns reset-admin``."""
    parser = argparse.ArgumentParser(
        prog=f"python -m tns {COMMAND}",
        description=(
            "Reset a Super Admin password, or create a recovery Super Admin. Stop TNS"
            " first."
        ),
    )
    parser.add_argument("--username", help="Super Admin to reset, or a new username")
    parser.add_argument("--name", help="Display name for a new recovery admin")
    args = parser.parse_args(list(argv))

    if is_running():
        print(  # noqa: T201
            "TNS is running. Stop it first, then run this command again.",
            file=sys.stderr,
        )
        return 2

    password = prompt("New password: ")
    if prompt("Repeat new password: ") != password:
        print("Passwords do not match.", file=sys.stderr)  # noqa: T201
        return 1

    store = auth if auth is not None else Auth(None, AuthConfig())  # type: ignore[arg-type]
    try:
        summary = reset_admin(store, args.username, password, args.name)
    except ResetAdminError as error:
        print(str(error), file=sys.stderr)  # noqa: T201
        return 1
    print(summary)  # noqa: T201
    return 0
