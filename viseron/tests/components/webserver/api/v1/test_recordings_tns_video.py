"""Tests of exporting a recording as a TNS Video file."""

from __future__ import annotations

import io
import json
import os
import tempfile
import zipfile
from http import HTTPStatus
from typing import Any
from unittest.mock import PropertyMock, patch

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy.orm import Session, sessionmaker

from tns.components.webserver.api.v1 import recordings
from tns.components.webserver.auth import Role, User
from tns.domains.camera.hourly_compactor import ContinuousDownloadArtifact
from tns.helpers import export_proof
from tnsv import extract, parse_header

from tests.common import MockCamera
from tests.components.webserver.common import TestAppBaseAuth, TestAppBaseNoAuth

PATH = "/api/v1/recordings/continuous/cam1/export"
PASSWORD = "evidence-2026"
KEY = Ed25519PrivateKey.generate()


def _body(**extra: Any) -> str:
    return json.dumps(
        {"start_timestamp": 1_767_225_600, "end_timestamp": 1_767_225_660,
         "include_player": False, **extra}
    )


def _fake_player(folder: str) -> str:
    os.makedirs(os.path.join(folder, "_internal"), exist_ok=True)
    for name in ("TNS Player.exe", "TNS Player", os.path.join("_internal", "q.dll")):
        with open(os.path.join(folder, name), "wb") as file:
            file.write(b"program")
    return folder


class _Base:
    """Fakes the cameras, the video that FFmpeg would make and the signing key."""

    @pytest.fixture(autouse=True)
    def setup_export(self, get_db_session: sessionmaker[Session]) -> Any:
        self.tmp = tempfile.mkdtemp(prefix="tns_tnsv_api_")
        self.temp_dir = os.path.join(self.tmp, "temp")
        os.makedirs(self.temp_dir)
        self.video = os.urandom(200_000)
        self.cam1 = MockCamera(identifier="cam1")
        self.cam1.name = "Front Gate"
        self.cameras = {"cam1": self.cam1}
        self.prepared: list[dict] = []
        self.audited: list[Any] = []

        def lookup(_handler: Any, identifier: str, *, failed: bool = False) -> Any:
            del failed
            return self.cameras.get(identifier)

        self.periods: list[tuple[int, int]] = []

        def prepare(*args: Any, **kwargs: Any) -> list[ContinuousDownloadArtifact]:
            self.prepared.append(kwargs)
            self.periods.append((args[2], args[3]))
            path = os.path.join(self.temp_dir, "inner.mkv")
            with open(path, "wb") as file:
                file.write(self.video)
            kwargs["on_progress"](100.0)
            return [
                ContinuousDownloadArtifact(
                    file_path=path,
                    download_filename="Front_Gate_2026-01-01_00-00.mkv",
                    delete_after_send=True,
                    content_type="video/x-matroska",
                )
            ]

        handler = "tns.components.webserver.request_handler.TNSRequestHandler"
        with (
            patch(f"{handler}._get_cameras", return_value=self.cameras),
            patch(f"{handler}._get_failed_cameras", return_value={}),
            patch(f"{handler}._get_camera", new=lookup),
            patch(f"{handler}._get_session", side_effect=get_db_session),
            patch.object(recordings, "prepare_download_files", prepare),
            patch.object(
                recordings, "probe_video_info",
                return_value={"codec": "hevc", "width": 1920, "height": 1080},
            ),
            patch.object(recordings, "TEMP_DIR", self.temp_dir),
            patch.object(export_proof, "signing_key", return_value=KEY),
            patch.object(export_proof, "_known_gaps", return_value=[]),
            patch(
                "tns.components.webserver.api.handlers.record",
                side_effect=lambda *args, **kwargs: self.audited.append((args, kwargs)),
            ),
        ):
            yield
        import shutil  # noqa: PLC0415

        shutil.rmtree(self.tmp, ignore_errors=True)

    def _unpack(self, data: bytes, password: str | None = None) -> bytes:
        path = os.path.join(self.tmp, "got.tnsv")
        with open(path, "wb") as file:
            file.write(data)
        back = os.path.join(self.tmp, "back.mkv")
        extract(path, back, password)
        with open(back, "rb") as file:
            return file.read()


class TestTnsVideoExport(_Base, TestAppBaseNoAuth):
    """Exports through the API."""

    def _export(self, **extra: Any) -> Any:
        return self.fetch(PATH, method="POST", body=_body(**extra))

    def test_plain_export(self) -> None:
        response = self._export()
        assert response.code == HTTPStatus.OK
        assert response.headers["Content-Type"] == "application/x-tns-video"
        assert (
            'filename="Front_Gate_2026-01-01_00-00.tnsv"'
            in response.headers["Content-Disposition"]
        )
        header = parse_header(response.body)
        assert header.signature_ok
        assert not header.locked
        manifest = header.manifest
        assert manifest["camera"] == {"identifier": "cam1", "name": "Front Gate"}
        assert manifest["video"]["codec"] == "hevc"
        assert manifest["video"]["container"] == "matroska"
        assert self.prepared[0]["container"] == "mkv"
        assert self._unpack(response.body) == self.video
        assert os.listdir(self.temp_dir) == []

    def test_locked_export(self) -> None:
        response = self._export(password=PASSWORD)
        assert response.code == HTTPStatus.OK
        assert parse_header(response.body).locked
        assert self.video[:4096] not in response.body
        assert self._unpack(response.body, PASSWORD) == self.video
        assert PASSWORD not in repr(self.audited)
        descriptions = [kwargs.get("description") for _args, kwargs in self.audited]
        assert descriptions == [
            "Exported a recording as TNS Video (locked with a password)"
        ]

    def test_short_password(self) -> None:
        response = self._export(password="short")
        assert response.code == HTTPStatus.BAD_REQUEST
        assert "at least 8" in json.loads(response.body)["error"]
        assert not self.prepared
        assert "short" not in repr(self.audited)

    def test_with_player(self) -> None:
        player = _fake_player(os.path.join(self.tmp, "player"))
        with patch.dict(os.environ, {"TNS_PLAYER_DIR": player}):
            response = self._export(password=PASSWORD, include_player=True)
        assert response.code == HTTPStatus.OK
        assert response.headers["Content-Type"] == "application/zip"
        assert 'filename="Front_Gate_2026-01-01_00-00.zip"' in (
            response.headers["Content-Disposition"]
        )
        with zipfile.ZipFile(io.BytesIO(response.body)) as archive:
            names = set(archive.namelist())
            assert "Front_Gate_2026-01-01_00-00.tnsv" in names
            assert "TNS Player/_internal/q.dll" in names
            readme = archive.read("How to play this video.txt").decode()
            video = archive.read("Front_Gate_2026-01-01_00-00.tnsv")
        assert PASSWORD not in readme
        assert "Locked:    yes, with a password" in readme
        assert parse_header(video).key in readme
        assert self._unpack(video, PASSWORD) == self.video
        assert os.listdir(self.temp_dir) == []

    def test_player_missing(self) -> None:
        with patch.object(recordings, "find_player_bundle", return_value=None):
            response = self._export(include_player=True)
        assert response.code == HTTPStatus.BAD_REQUEST
        assert "TNS Player is not installed" in json.loads(response.body)["error"]
        assert not self.prepared

    def test_failed_export_leaves_nothing(self) -> None:
        with patch.object(
            recordings, "write_tns_video", side_effect=OSError("disk full")
        ):
            response = self._export()
        assert response.code == HTTPStatus.INTERNAL_SERVER_ERROR
        assert os.listdir(self.temp_dir) == []

    def test_unknown_camera_and_bad_period(self) -> None:
        response = self.fetch(
            "/api/v1/recordings/continuous/nope/export", method="POST", body=_body()
        )
        assert response.code == HTTPStatus.NOT_FOUND
        response = self.fetch(
            PATH, method="POST",
            body=json.dumps({"start_timestamp": 5, "end_timestamp": 1}),
        )
        assert response.code == HTTPStatus.BAD_REQUEST

    def test_plain_download_refuses_the_wrapper(self) -> None:
        response = self.fetch(
            "/api/v1/recordings/continuous/cam1/download"
            "?start_timestamp=1&end_timestamp=2&container=tnsv"
        )
        assert response.code == HTTPStatus.BAD_REQUEST


class TestRecordingTnsVideoExport(_Base, TestAppBaseNoAuth):
    """Every kind of recording (motion, AI, ...) exports as TNS Video too."""

    @pytest.fixture(autouse=True)
    def add_recording(
        self, setup_export: Any, get_db_session: sessionmaker[Session]
    ) -> None:
        del setup_export
        import datetime  # noqa: PLC0415
        from sqlalchemy import insert  # noqa: PLC0415

        from tns.components.storage.models import Recordings  # noqa: PLC0415

        self.start = datetime.datetime(2026, 1, 1, 9, 0, tzinfo=datetime.timezone.utc)
        with get_db_session() as session:
            self.recording_id = session.execute(
                insert(Recordings)
                .values(
                    camera_identifier="cam1",
                    start_time=self.start,
                    adjusted_start_time=self.start - datetime.timedelta(seconds=5),
                    end_time=self.start + datetime.timedelta(seconds=30),
                    trigger_type="motion",
                )
                .returning(Recordings.id)
            ).scalar_one()
            session.commit()

    def _export(self, path: str | None = None, **extra: Any) -> Any:
        return self.fetch(
            path or f"/api/v1/recordings/cam1/{self.recording_id}/export",
            method="POST",
            body=json.dumps({"include_player": False, **extra}),
        )

    def test_recording_with_lookback(self) -> None:
        response = self._export(password=PASSWORD)
        assert response.code == HTTPStatus.OK
        header = parse_header(response.body)
        assert header.signature_ok
        assert header.locked
        assert self._unpack(response.body, PASSWORD) == self.video
        start = int(self.start.timestamp())
        assert self.prepared[0]["container"] == "mkv"
        assert self.prepared[0]["requested_format"] == "copy"
        descriptions = [kwargs.get("description") for _args, kwargs in self.audited]
        assert descriptions == [
            "Exported a recording as TNS Video (locked with a password)"
        ]
        assert PASSWORD not in repr(self.audited)
        assert os.listdir(self.temp_dir) == []
        assert self.periods == [(start - 5, start + 31)]

    def test_unknown_recording_and_camera(self) -> None:
        assert self._export(
            f"/api/v1/recordings/cam1/{self.recording_id + 99}/export"
        ).code == HTTPStatus.NOT_FOUND
        self.cameras["cam2"] = MockCamera(identifier="cam2")
        assert self._export(
            f"/api/v1/recordings/cam2/{self.recording_id}/export"
        ).code == HTTPStatus.NOT_FOUND
        assert self._export(
            f"/api/v1/recordings/nope/{self.recording_id}/export"
        ).code == HTTPStatus.NOT_FOUND
        assert not self.prepared

    def test_short_password(self) -> None:
        response = self._export(password="short")
        assert response.code == HTTPStatus.BAD_REQUEST
        assert not self.prepared


class TestTnsVideoExportRoles(_Base, TestAppBaseAuth):
    """Exporting needs the right to export, like a plain download."""

    def _as(self, role: Role, assigned: list[str] | None = None) -> Any:
        user = User(name="u", username="u", password="pw", role=role,
                    assigned_cameras=assigned)
        handler = "tns.components.webserver.request_handler.TNSRequestHandler"
        with (
            patch(f"{handler}.current_user", new_callable=PropertyMock,
                  return_value=user),
            patch(f"{handler}.validate_access_token", return_value=True),
        ):
            return self.fetch_with_auth(PATH, method="POST", body=_body())

    def test_roles(self) -> None:
        assert self._as(Role.READ).code == HTTPStatus.FORBIDDEN
        assert self._as(Role.WRITE, ["cam2"]).code == HTTPStatus.FORBIDDEN
        assert self._as(Role.WRITE, ["cam1"]).code == HTTPStatus.OK
        assert self._as(Role.ADMIN).code == HTTPStatus.OK


class TestTnsVideoExportWithFfmpeg(TestAppBaseNoAuth):
    """The whole way: a recorded piece, FFmpeg, the TNS Video file, unpacked again."""

    @pytest.fixture(autouse=True)
    def setup_recording(self, get_db_session: sessionmaker[Session]) -> Any:
        import shutil  # noqa: PLC0415

        self.ffmpeg = shutil.which("ffmpeg")
        if not self.ffmpeg or not shutil.which("ffprobe"):
            pytest.skip("FFmpeg is not installed")
        self.tmp = tempfile.mkdtemp(prefix="tns_tnsv_real_")
        self.db = get_db_session
        self.cam1 = MockCamera(identifier="cam1")
        self.cam1.name = "Front Gate"
        cameras = {"cam1": self.cam1}

        def lookup(_handler: Any, identifier: str, *, failed: bool = False) -> Any:
            del failed
            return cameras.get(identifier)

        handler = "tns.components.webserver.request_handler.TNSRequestHandler"
        with (
            patch(f"{handler}._get_cameras", return_value=cameras),
            patch(f"{handler}._get_failed_cameras", return_value={}),
            patch(f"{handler}._get_camera", new=lookup),
            patch(f"{handler}._get_session", side_effect=get_db_session),
            patch.object(recordings, "TEMP_DIR", os.path.join(self.tmp, "temp")),
            patch.object(export_proof, "signing_key", return_value=KEY),
        ):
            yield
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_recorded_hevc_comes_back_unchanged(self) -> None:
        import datetime  # noqa: PLC0415
        import subprocess  # noqa: PLC0415

        from sqlalchemy import insert  # noqa: PLC0415

        from tns.components.storage.const import (  # noqa: PLC0415
            TIER_CATEGORY_RECORDER,
            TIER_SUBCATEGORY_SEGMENTS,
        )
        from tns.components.storage.models import Files  # noqa: PLC0415

        start = datetime.datetime(2025, 8, 10, 14, 0, tzinfo=datetime.timezone.utc)
        piece = os.path.join(self.tmp, "segments", "cam1", "2025-08-10_14-00.mp4")
        os.makedirs(os.path.dirname(piece))
        subprocess.run(
            [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
             "testsrc=size=320x240:rate=10:duration=3", "-c:v", "libx265",
             "-preset", "ultrafast", "-tag:v", "hvc1", "-y", piece],
            check=True,
        )
        with self.db() as session:
            session.execute(
                insert(Files).values(
                    tier_id=0, tier_path=self.tmp, camera_identifier="cam1",
                    category=TIER_CATEGORY_RECORDER,
                    subcategory=TIER_SUBCATEGORY_SEGMENTS, path=piece,
                    directory=os.path.dirname(piece),
                    filename=os.path.basename(piece), size=os.path.getsize(piece),
                    duration=3.0, orig_ctime=start,
                )
            )
            session.commit()
        response = self.fetch(
            PATH, method="POST",
            body=json.dumps({
                "start_timestamp": int(start.timestamp()),
                "end_timestamp": int(start.timestamp()) + 3,
                "password": PASSWORD, "include_player": False,
            }),
        )
        assert response.code == HTTPStatus.OK, response.body
        header = parse_header(response.body)
        assert header.locked
        assert header.manifest["video"]["codec"] == "hevc"
        assert header.manifest["video"]["width"] == 320
        path = os.path.join(self.tmp, "got.tnsv")
        with open(path, "wb") as file:
            file.write(response.body)
        back = os.path.join(self.tmp, "back.mkv")
        extract(path, back, PASSWORD)

        def frames(video: str) -> list[str]:
            result = subprocess.run(
                [self.ffmpeg, "-v", "error", "-i", video, "-map", "0:v:0", "-c", "copy",
                 "-bsf:v", "hevc_mp4toannexb", "-f", "framemd5", "-"],
                capture_output=True, text=True, check=True,
            )
            return [
                line.rsplit(",", 1)[-1].strip()
                for line in result.stdout.splitlines()
                if line and not line.startswith("#")
            ]

        assert frames(back) == frames(piece)
        assert os.listdir(os.path.join(self.tmp, "temp")) == []
