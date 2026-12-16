"""Tests for lazy SQLAlchemy engine initialization and bounded worker pools."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest

from tns.components.storage import const as storage_const


def test_import_and_reload_const_create_zero_engines() -> None:
    """Importing or reloading storage.const must never call create_engine eagerly."""
    spec = importlib.util.spec_from_file_location(
        "tns.components.storage._const_lazy_probe",
        storage_const.__file__,
    )
    assert spec is not None
    assert spec.loader is not None
    probe_module = importlib.util.module_from_spec(spec)
    with patch("sqlalchemy.create_engine") as mock_create_engine:
        spec.loader.exec_module(probe_module)
    mock_create_engine.assert_not_called()

    probe_script = (
        "import importlib\n"
        "from unittest.mock import patch\n"
        "with patch('sqlalchemy.create_engine') as mock_ce:\n"
        "    import tns.components.storage.const as mod\n"
        "    importlib.reload(mod)\n"
        "    assert mock_ce.call_count == 0, (\n"
        "        f'Expected 0 calls, got {mock_ce.call_count}'\n"
        "    )\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", probe_script],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout


def test_lazy_main_and_worker_pools_getattr_and_dispose() -> None:
    """Verify pool sizing (10/90 vs 2/5), lazy ENGINE attr, and dispose_engines()."""
    storage_const.dispose_engines()
    main_engine = MagicMock(name="main_engine")
    worker_engine = MagicMock(name="worker_engine")

    try:
        with patch(
            "tns.components.storage.const.create_engine",
            side_effect=[main_engine, worker_engine],
        ) as mock_create_engine:
            assert storage_const._MAIN_ENGINE is None
            assert storage_const._WORKER_ENGINE is None

            resolved_main = storage_const.get_engine()
            assert resolved_main is main_engine
            assert storage_const.get_engine() is main_engine
            assert storage_const.ENGINE is main_engine

            resolved_worker = storage_const.get_worker_engine()
            assert resolved_worker is worker_engine
            assert storage_const.get_worker_engine() is worker_engine

            assert mock_create_engine.call_count == 2
            main_kwargs = mock_create_engine.call_args_list[0].kwargs
            worker_kwargs = mock_create_engine.call_args_list[1].kwargs
            assert main_kwargs["pool_size"] == 10
            assert main_kwargs["max_overflow"] == 90
            assert worker_kwargs["pool_size"] == 2
            assert worker_kwargs["max_overflow"] == 5

            with pytest.raises(AttributeError, match="NO_SUCH_STORAGE_ATTR"):
                _ = storage_const.NO_SUCH_STORAGE_ATTR

        storage_const.dispose_engines()
        main_engine.dispose.assert_called_once_with()
        worker_engine.dispose.assert_called_once_with()
        assert storage_const._MAIN_ENGINE is None
        assert storage_const._WORKER_ENGINE is None
    finally:
        storage_const.dispose_engines()
