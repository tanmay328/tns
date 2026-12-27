"""Keep the tests away from the TNS that is installed on this PC.

Tests start a whole TNS, and that opens the database and the folders it is told to. On
24 December 2026 those were the real ones, and a test run deleted all real recordings.
So every test process gets a database and folders of its own, before anything of TNS is
imported, because TNS reads where they are while it is imported.
"""

from __future__ import annotations

import atexit
import os
import shutil
import socket
import sys
import tempfile
from typing import Any

import psycopg2
from psycopg2.extensions import parse_dsn

APP_DATABASE = "tns_app_test"
# Where an installed TNS runs its database
REAL_DATABASE_PORT = 55432


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _refuse_the_real_database() -> None:
    """Fail loudly if something finds its way around the settings below."""
    connect = psycopg2.connect

    def guarded(dsn: str | None = None, *args: Any, **kwargs: Any) -> Any:
        port = kwargs.get("port") or parse_dsn(dsn or "").get("port")
        if int(port or REAL_DATABASE_PORT) == REAL_DATABASE_PORT:
            raise RuntimeError("A test tried to open the database of the real TNS")
        return connect(dsn, *args, **kwargs)

    psycopg2.connect = guarded


def isolate() -> int:
    """Point TNS at an own database and own folders, and return the database port."""
    if "tns" in sys.modules:
        raise RuntimeError("TNS was imported before the tests were isolated")
    folder = tempfile.mkdtemp(prefix="tns-tests-")
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    for name in ("CONFIG", "DATA", "TEMP"):
        path = os.path.join(folder, name.lower())
        os.makedirs(path)
        os.environ[f"TNS_{name}_DIR"] = path
    # A request in a test may load PyTorch while other tests use the drive
    os.environ.setdefault("ASYNC_TEST_TIMEOUT", "30")
    _refuse_the_real_database()
    # Nothing listens here, so a stray request can not reach the go2rtc of a real TNS
    os.environ["TNS_GO2RTC_PORT"] = str(_free_port())
    port = _free_port()
    os.environ["TNS_PG_PORT"] = str(port)
    os.environ["POSTGRES_DATABASE_URL"] = (
        f"postgresql://postgres@127.0.0.1:{port}/{APP_DATABASE}"
    )
    return port
