"""The tests must never reach the TNS that is installed on this PC."""

from __future__ import annotations

import os
import tempfile

import psycopg2
import pytest

from tests.isolation import REAL_DATABASE_PORT
from tns import const
from tns.components.storage.const import (
    DATABASE_URL,
    DEFAULT_PG_PORT,
    DEFAULT_TIER_PATH,
    get_engine,
)


def test_database_is_not_the_real_one() -> None:
    """Neither by the settings, nor by asking for it."""
    assert DEFAULT_PG_PORT == REAL_DATABASE_PORT
    assert f":{REAL_DATABASE_PORT}" not in DATABASE_URL
    assert get_engine().url.port != REAL_DATABASE_PORT
    for target in (
        f"postgresql://postgres@localhost:{REAL_DATABASE_PORT}/tns",
        f"host=127.0.0.1 port={REAL_DATABASE_PORT}",
        "host=127.0.0.1",
    ):
        with pytest.raises(RuntimeError, match="the real TNS"):
            psycopg2.connect(target)
    with pytest.raises(RuntimeError, match="the real TNS"):
        psycopg2.connect(host="localhost", port=REAL_DATABASE_PORT)


def test_folders_are_temporary() -> None:
    """Recordings, settings and logs."""
    temporary = os.path.realpath(tempfile.gettempdir())
    for path in (DEFAULT_TIER_PATH, const.CONFIG_DIR, const.TEMP_DIR):
        assert os.path.realpath(path).startswith(temporary), path
