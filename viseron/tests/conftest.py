"""TNS fixtures."""

from __future__ import annotations

import os
import socket
import tempfile


def _isolate_from_live_install() -> None:
    """Keep the suite off a running TNS on the same machine.

    Runs before any ``tns`` import, because paths and the go2rtc API URL are
    resolved at import time. Without this, tests wrote to the real config dir
    (hang dumps, state files), the shared runtime temp dir (``go2rtc.yaml``),
    and pushed fixture streams into the live go2rtc API on its default port.
    Explicitly exported values still win.
    """
    root = tempfile.mkdtemp(prefix="tns-pytest-")
    for env_name, sub_dir in (
        ("TNS_CONFIG_DIR", "config"),
        ("TNS_DATA_DIR", "data"),
        ("TNS_TEMP_DIR", "tmp"),
    ):
        if not os.environ.get(env_name):
            path = os.path.join(root, sub_dir)
            os.makedirs(path, exist_ok=True)
            os.environ[env_name] = path
    if not os.environ.get("TNS_GO2RTC_PORT"):
        # A port that was free a moment ago: any stray request fails fast with
        # "connection refused" instead of reaching a real go2rtc.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            os.environ["TNS_GO2RTC_PORT"] = str(probe.getsockname()[1])


_isolate_from_live_install()

# ruff: noqa: E402

from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, Mock, patch

import pytest
from pytest_postgresql import factories
from pytest_postgresql.janitor import DatabaseJanitor
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from tns import TNS
from tns.components.data_stream import COMPONENT as DATA_STREAM, DataStream
from tns.components.storage import COMPONENT as STORAGE, Storage
from tns.components.storage.const import DEFAULT_TIER_CHECK_BATCH_SIZE
from tns.components.storage.models import Base
from tns.components.webserver import COMPONENT as WEBSERVER, Webserver
from tns.const import FAILED, LOADED, LOADING

from tests.common import MockCamera, patch_storage_path

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator

    from pytest_postgresql.executor import PostgreSQLExecutor

    from tns.helpers.entity import EntityT
    from tns.tns_types import SupportedDomains

test_db = factories.postgresql_proc(port=None, dbname="test_db")


class MockTNS(TNS):
    """Protocol for mocking TNS.

    Provides mocked versions of commonly-used methods to avoid side effects
    during testing. This includes event dispatching, entity registration,
    and event listening.
    """

    def __init__(self) -> None:
        super().__init__(start_background_scheduler=False)
        self.register_domain: Mock = Mock(
            side_effect=self.register_domain,
        )
        self.mocked_register_domain = self.register_domain
        self.add_entity: MagicMock = MagicMock(
            auto_spec=self.add_entity,
            side_effect=self._mock_add_entity,
        )
        self.listen_event: MagicMock = MagicMock(
            auto_spec=self.listen_event,
        )
        self.dispatch_event: MagicMock = MagicMock(
            auto_spec=self.dispatch_event,
        )
        self.initialized_event.set()
        self._original_register_signal_handler = self.register_signal_handler
        self.register_signal_handler: MagicMock = MagicMock(
            side_effect=self._original_register_signal_handler
        )

    def _mock_add_entity(
        self,
        component: str,  # pylint: disable=W0613 # noqa: ARG002
        entity: EntityT,
        domain: SupportedDomains | None = None,  # pylint: disable=W0613 # noqa: ARG002
        identifier: str | None = None,  # pylint: disable=W0613 # noqa: ARG002
    ) -> EntityT:
        """Assign vis the way States.add_entity does, without registering."""
        entity.vis = self
        return entity


@pytest.fixture
def vis() -> MockTNS:
    """Fixture to test TNS instance."""
    tns = MockTNS()
    tns.data[DATA_STREAM] = MagicMock(spec=DataStream)
    tns.data[STORAGE] = MagicMock(spec=Storage)
    tns.data[STORAGE].file_batch_size = (  # type: ignore[misc]
        DEFAULT_TIER_CHECK_BATCH_SIZE
    )
    tns.data[WEBSERVER] = MagicMock(spec=Webserver)
    tns.data[LOADED] = {}
    tns.data[LOADING] = {}
    tns.data[FAILED] = {}

    return tns


@pytest.fixture
def camera() -> MockCamera:
    """Fixture to test camera."""
    return MockCamera()


@pytest.fixture(scope="session", autouse=True)
def patch_tier_check_worker() -> Iterator[None]:
    """Patch TierCheckWorker to prevent real subprocesses from spawning in tests."""
    with patch("tns.components.storage.TierCheckWorker"):
        yield


@pytest.fixture(autouse=True)
def isolate_storage_path() -> Iterator[str]:
    """Give every test its own .tns store.

    Without this, code that loads persisted settings (recording defaults, camera
    source metadata, auth) reads and writes the developer machine's real store,
    making results depend on whoever ran TNS on that box. Tests that patch
    storage themselves still win because their patch is applied inside this one.
    """
    with patch_storage_path() as storage_dir:
        yield storage_dir


@pytest.fixture(autouse=True)
def isolate_inference_probe() -> Iterator[None]:
    """Hide the host's real OpenVINO devices from tests.

    Otherwise YOLO tier selection would follow whatever GPU the test machine has
    (and trigger a real OpenVINO export). Tests that exercise OpenVINO patch
    ``accelerators._probe_openvino`` themselves; CUDA still follows the
    (usually faked) ``torch`` module.
    """
    from tns.helpers import accelerators  # noqa: PLC0415

    accelerators.reset_probe_cache()
    with patch.object(accelerators, "_probe_openvino", return_value=[]):
        yield
    accelerators.reset_probe_cache()


@pytest.fixture(scope="session", autouse=True)
def patch_enable_logging() -> Iterator[None]:
    """Patch enable_logging to avoid adding duplicate handlers."""
    with patch("tns.helpers.logs.enable_logging"):
        yield


def _make_db_session(database: PostgreSQLExecutor) -> Generator[Session, Any, None]:
    """Create a DB session."""
    with DatabaseJanitor(
        user=database.user,
        host=database.host,
        port=database.port,
        dbname=database.dbname,
        version=database.version,
        password=database.password,
    ):
        connection_str = (
            "postgresql+psycopg2://"
            f"{database.user}:@{database.host}:{database.port}/{database.dbname}"
        )
        engine = create_engine(connection_str)
        Base.metadata.create_all(engine)
        _sessionmaker = sessionmaker(bind=engine, expire_on_commit=False)
        with _sessionmaker() as session:
            yield session
        Base.metadata.drop_all(engine)


def _get_db_session(
    database: PostgreSQLExecutor,
) -> Generator[sessionmaker[Session], Any, None]:
    """Create a DB session."""
    with DatabaseJanitor(
        user=database.user,
        host=database.host,
        port=database.port,
        dbname=database.dbname,
        version=database.version,
        password=database.password,
    ):
        connection_str = (
            "postgresql+psycopg2://"
            f"{database.user}:@{database.host}:{database.port}/{database.dbname}"
        )
        engine = create_engine(connection_str)
        Base.metadata.create_all(engine)
        yield sessionmaker(bind=engine, expire_on_commit=False)
        Base.metadata.drop_all(engine)


@pytest.fixture
def db_session(test_db: PostgreSQLExecutor):
    """Session for SQLAlchemy."""
    yield from _make_db_session(test_db)


@pytest.fixture(scope="class")
def db_session_class(test_db: PostgreSQLExecutor):
    """Session for SQLAlchemy."""
    yield from _make_db_session(test_db)


@pytest.fixture
def get_db_session(test_db: PostgreSQLExecutor):
    """Session for SQLAlchemy with function scope."""
    yield from _get_db_session(test_db)


@pytest.fixture(scope="class")
def get_db_session_class(test_db: PostgreSQLExecutor):
    """Session for SQLAlchemy with class scope."""
    yield from _get_db_session(test_db)


@pytest.fixture
def alembic_config() -> dict[str, str]:
    """Return config for pytest-alembic."""
    return {
        "file": "tns/components/storage/alembic.ini",
        "script_location": "tns/components/storage/alembic",
    }


@pytest.fixture
def alembic_engine(test_db: PostgreSQLExecutor):
    """Return engine for pytest-alembic."""
    with DatabaseJanitor(
        user=test_db.user,
        host=test_db.host,
        port=test_db.port,
        dbname=test_db.dbname,
        version=test_db.version,
        password=test_db.password,
    ):
        connection_str = (
            "postgresql+psycopg2://"
            f"{test_db.user}:@{test_db.host}:{test_db.port}/{test_db.dbname}"
        )
        yield create_engine(connection_str)


CONTAINER_TESTS_DIR = Path(__file__).parent / "container"


def _is_inside_container_tests(path: Path) -> bool:
    """Return True if path is the container smoke test dir or below it."""
    try:
        path.resolve().relative_to(CONTAINER_TESTS_DIR.resolve())
    except ValueError:
        return False
    return True


def _container_tests_requested(config: pytest.Config) -> bool:
    """Return True if the user explicitly requested tests/container."""
    rootpath = Path(config.rootpath)

    for arg in config.args:
        path_arg = arg.split("::", 1)[0]
        candidate = Path(path_arg)
        if not candidate.is_absolute():
            candidate = rootpath / candidate

        if _is_inside_container_tests(candidate):
            return True

    return False


def pytest_ignore_collect(
    collection_path: Path,
    config: pytest.Config,
) -> bool | None:
    """Skip container smoke tests unless explicitly requested."""
    if _is_inside_container_tests(collection_path) and not _container_tests_requested(
        config
    ):
        return True

    return None
