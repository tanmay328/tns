"""Test the Recordings API handler."""

from __future__ import annotations

import datetime
import json
import os
import tempfile
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.orm.session import Session, sessionmaker

from tests.common import BaseTestWithRecordings, MockCamera
from tests.components.webserver.common import TestAppBaseNoAuth


class TestRecordingsApiHandler(TestAppBaseNoAuth, BaseTestWithRecordings):
    """Test the Recordings API handler."""

    @pytest.fixture(scope="function", autouse=True)
    def prepare_and_mock(self, get_db_session: sessionmaker[Session]):
        """Prepare the database with recordings and setup mocks."""
        mock_recordings = {
            "2024-06-22": {
                "1": {
                    "id": 1,
                    "camera_identifier": "test",
                    "path": "/recordings/test/2024-06-22/recording_1.mp4",
                    "start_time": datetime.datetime(
                        2024, 6, 22, 1, 0, 0, tzinfo=datetime.timezone.utc
                    ),
                    "end_time": datetime.datetime(
                        2024, 6, 22, 1, 1, 0, tzinfo=datetime.timezone.utc
                    ),
                },
                "2": {
                    "id": 2,
                    "camera_identifier": "test",
                    "path": "/recordings/test/2024-06-22/recording_2.mp4",
                    "start_time": datetime.datetime(
                        2024, 6, 22, 3, 0, 0, tzinfo=datetime.timezone.utc
                    ),
                    "end_time": datetime.datetime(
                        2024, 6, 22, 3, 1, 0, tzinfo=datetime.timezone.utc
                    ),
                },
            },
            "2024-06-23": {
                "3": {
                    "id": 3,
                    "camera_identifier": "test",
                    "path": "/recordings/test/2024-06-23/recording_3.mp4",
                    "start_time": datetime.datetime(
                        2024, 6, 23, 1, 0, 0, tzinfo=datetime.timezone.utc
                    ),
                    "end_time": datetime.datetime(
                        2024, 6, 23, 1, 1, 0, tzinfo=datetime.timezone.utc
                    ),
                }
            },
            "2024-06-24": {
                "4": {
                    "id": 4,
                    "camera_identifier": "test",
                    "path": "/recordings/test/2024-06-24/recording_4.mp4",
                    "start_time": datetime.datetime(
                        2024, 6, 24, 1, 0, 0, tzinfo=datetime.timezone.utc
                    ),
                    "end_time": datetime.datetime(
                        2024, 6, 24, 1, 1, 0, tzinfo=datetime.timezone.utc
                    ),
                }
            },
        }

        # Create a different set of recordings for test2 camera
        mock_recordings_test2 = {
            "2024-06-22": {
                "5": {
                    "id": 5,
                    "camera_identifier": "test2",
                    "path": "/recordings/test2/2024-06-22/recording_5.mp4",
                    "start_time": datetime.datetime(
                        2024, 6, 22, 1, 0, 0, tzinfo=datetime.timezone.utc
                    ),
                    "end_time": datetime.datetime(
                        2024, 6, 22, 1, 1, 0, tzinfo=datetime.timezone.utc
                    ),
                }
            }
        }

        mock_camera = MockCamera(identifier="test")
        mock_camera.recorder = MagicMock()
        mock_camera.recorder.get_recordings.return_value = mock_recordings
        mock_camera.recorder.get_latest_recording.return_value = mock_recordings[
            "2024-06-24"
        ]["4"]
        mock_camera.recorder.get_latest_recording_daily.return_value = {
            "2024-06-24": mock_recordings["2024-06-24"]["4"]
        }
        mock_camera.recorder.delete_recording.return_value = True

        mock_camera2 = MockCamera(identifier="test2")
        mock_camera2.recorder = MagicMock()
        mock_camera2.recorder.get_recordings.return_value = mock_recordings_test2
        mock_camera2.recorder.get_latest_recording.return_value = mock_recordings_test2[
            "2024-06-22"
        ]["5"]
        mock_camera2.recorder.get_latest_recording_daily.return_value = {
            "2024-06-22": mock_recordings_test2["2024-06-22"]["5"]
        }
        mock_camera2.recorder.delete_recording.return_value = True

        with (
            patch(
                (
                    "tns.components.webserver.request_handler.TNSRequestHandler."
                    "_get_camera"
                ),
                return_value=mock_camera,
            ),
            patch(
                (
                    "tns.components.webserver.request_handler.TNSRequestHandler."
                    "_get_cameras"
                ),
                return_value={"test": mock_camera, "test2": mock_camera2},
            ),
            patch(
                (
                    "tns.components.webserver.request_handler.TNSRequestHandler"
                    "._get_session"
                ),
                return_value=get_db_session(),
            ),
        ):
            yield

    def test_get_recordings(self):
        """Test getting all recordings."""
        response = self.fetch("/api/v1/recordings")
        assert response.code == 200
        body = json.loads(response.body)

        assert "test" in body
        assert "test2" in body

        # Verify test camera recordings
        test_recordings = body["test"]
        assert "2024-06-22" in test_recordings
        assert "2024-06-23" in test_recordings
        assert "2024-06-24" in test_recordings
        assert len(test_recordings["2024-06-22"]) == 2
        assert len(test_recordings["2024-06-23"]) == 1
        assert len(test_recordings["2024-06-24"]) == 1

        # Verify specific recording
        assert (
            test_recordings["2024-06-22"]["1"]["path"]
            == "/recordings/test/2024-06-22/recording_1.mp4"
        )
        assert (
            test_recordings["2024-06-22"]["1"]["start_time"]
            == "2024-06-22T01:00:00+00:00"
        )
        assert (
            test_recordings["2024-06-22"]["1"]["end_time"]
            == "2024-06-22T01:01:00+00:00"
        )

        # Verify test2 camera recordings
        test2_recordings = body["test2"]
        assert "2024-06-22" in test2_recordings
        assert len(test2_recordings["2024-06-22"]) == 1
        assert (
            test2_recordings["2024-06-22"]["5"]["path"]
            == "/recordings/test2/2024-06-22/recording_5.mp4"
        )

    def test_get_recordings_latest(self):
        """Test getting latest recording."""
        response = self.fetch("/api/v1/recordings?latest")
        assert response.code == 200
        body = json.loads(response.body)

        assert "test" in body
        assert "test2" in body
        assert body["test"]["id"] == 4
        assert body["test"]["start_time"] == "2024-06-24T01:00:00+00:00"
        assert body["test2"]["id"] == 5
        assert body["test2"]["start_time"] == "2024-06-22T01:00:00+00:00"

    def test_get_recordings_latest_daily(self):
        """Test getting latest daily recording."""
        response = self.fetch("/api/v1/recordings?latest&daily")
        assert response.code == 200
        body = json.loads(response.body)

        assert "test" in body
        assert "test2" in body
        assert "2024-06-24" in body["test"]
        assert body["test"]["2024-06-24"]["id"] == 4
        assert "2024-06-22" in body["test2"]
        assert body["test2"]["2024-06-22"]["id"] == 5

    def test_get_recordings_camera(self):
        """Test getting recordings for specific camera."""
        response = self.fetch("/api/v1/recordings/test")
        assert response.code == 200
        body = json.loads(response.body)

        assert "2024-06-22" in body
        assert "2024-06-23" in body
        assert "2024-06-24" in body
        assert len(body["2024-06-22"]) == 2
        assert len(body["2024-06-23"]) == 1
        assert len(body["2024-06-24"]) == 1

    def test_get_recordings_camera_date(self):
        """Test getting recordings for specific camera and date."""
        response = self.fetch("/api/v1/recordings/test/2024-06-22")
        assert response.code == 200
        body = json.loads(response.body)

        assert "2024-06-22" in body
        assert len(body["2024-06-22"]) == 2
        assert body["2024-06-22"]["1"]["start_time"] == "2024-06-22T01:00:00+00:00"
        assert body["2024-06-22"]["2"]["start_time"] == "2024-06-22T03:00:00+00:00"

    def test_get_recordings_invalid_camera(self):
        """Test getting recordings for invalid camera."""
        with patch(
            "tns.components.webserver.request_handler.TNSRequestHandler._get_camera",
            return_value=None,
        ):
            response = self.fetch("/api/v1/recordings/invalid")
            assert response.code == 404

    def test_delete_recording(self):
        """Test deleting a specific recording."""
        response = self.fetch(
            "/api/v1/recordings/test/1",
            method="DELETE",
        )
        assert response.code == 200

    def test_delete_recordings_date(self):
        """Test deleting all recordings for a specific date."""
        response = self.fetch(
            "/api/v1/recordings/test/2024-06-22",
            method="DELETE",
        )
        assert response.code == 200

    def test_delete_recordings_camera(self):
        """Test deleting all recordings for a specific camera."""
        response = self.fetch(
            "/api/v1/recordings/test",
            method="DELETE",
        )
        assert response.code == 200

    def test_delete_recording_invalid_camera(self):
        """Test deleting recording for invalid camera."""
        with patch(
            "tns.components.webserver.request_handler.TNSRequestHandler._get_camera",
            return_value=None,
        ):
            response = self.fetch(
                "/api/v1/recordings/invalid/1",
                method="DELETE",
            )
            assert response.code == 404

    def test_delete_recording_failure(self):
        """Test deleting recording when deletion fails."""
        mock_camera = MockCamera(identifier="test")
        mock_camera.recorder = MagicMock()
        mock_camera.recorder.delete_recording.return_value = False

        with patch(
            "tns.components.webserver.request_handler.TNSRequestHandler._get_camera",
            return_value=mock_camera,
        ):
            response = self.fetch(
                "/api/v1/recordings/test/1",
                method="DELETE",
            )
            assert response.code == 500

    def test_get_analytics_snapshots_returns_json_array(self):
        """List analytics snapshots without Tornado TypeError on list responses."""
        with tempfile.TemporaryDirectory() as tmpdir:
            folder = os.path.join(tmpdir, "snapshots", "trespass", "test")
            os.makedirs(folder, exist_ok=True)
            older = os.path.join(folder, "10_10-00-00.jpg")
            newer = os.path.join(folder, "11_11-00-00.jpg")
            with open(older, "wb") as f:
                f.write(b"old-jpg")
            with open(newer, "wb") as f:
                f.write(b"new-jpg")
            os.utime(older, (1000, 1000))
            os.utime(newer, (2000, 2000))

            mock_camera = MockCamera(identifier="test")
            mock_camera.snapshots_trespass_folder = folder

            with patch(
                "tns.components.webserver.request_handler.TNSRequestHandler._get_camera",
                return_value=mock_camera,
            ):
                response = self.fetch(
                    "/api/v1/recordings/test/analytics-snapshots"
                    "?kind=trespass&failed=true"
                )
        assert response.code == 200
        assert "application/json" in response.headers.get("Content-Type", "")
        payload = json.loads(response.body)
        assert isinstance(payload, list)
        assert [item["filename"] for item in payload] == [
            "11_11-00-00.jpg",
            "10_10-00-00.jpg",
        ]
        assert payload[0]["recording_id"] == 11
        assert payload[0]["url"].startswith("/files/")

    def test_get_analytics_snapshots_uses_crossing_time_from_tripwire_name(self):
        """tw_<epoch_ms>_<seq>_<dir>.jpg reports the crossing time, not file mtime."""
        crossed_a = datetime.datetime(2026, 12, 18, 9, 30, 0).timestamp()
        crossed_b = crossed_a + 2.5
        with tempfile.TemporaryDirectory() as tmpdir:
            folder = os.path.join(tmpdir, "snapshots", "trespass", "cam_tw")
            os.makedirs(folder, exist_ok=True)
            name_a = f"tw_{round(crossed_a * 1000)}_1_in.jpg"
            name_b = f"tw_{round(crossed_b * 1000)}_2_out.jpg"
            for name in (name_a, name_b):
                path = os.path.join(folder, name)
                with open(path, "wb") as f:
                    f.write(b"jpg")
                # mtime deliberately wrong: listing must use the filename time.
                os.utime(path, (5000, 5000))

            mock_camera = MockCamera(identifier="cam_tw")
            mock_camera.snapshots_trespass_folder = folder
            with patch(
                "tns.components.webserver.request_handler.TNSRequestHandler._get_camera",
                return_value=mock_camera,
            ):
                resp = self.fetch(
                    "/api/v1/recordings/cam_tw/analytics-snapshots"
                    "?kind=trespass&date=2026-12-18"
                )
        assert resp.code == 200
        payload = json.loads(resp.body)
        assert [item["filename"] for item in payload] == [name_b, name_a]
        assert payload[0]["direction"] == "out"
        assert payload[1]["direction"] == "in"
        assert payload[0]["recording_id"] is None
        assert payload[0]["mtime"] == pytest.approx(crossed_b, abs=1e-3)
        assert payload[1]["mtime"] == pytest.approx(crossed_a, abs=1e-3)

    def test_get_analytics_snapshots_empty_folder_returns_empty_json_array(self):
        """Empty or missing analytics snapshot folder returns 200 JSON []."""
        mock_camera = MockCamera(identifier="test")
        mock_camera.snapshots_trespass_folder = ""

        with patch(
            "tns.components.webserver.request_handler.TNSRequestHandler._get_camera",
            return_value=mock_camera,
        ):
            response = self.fetch(
                "/api/v1/recordings/test/analytics-snapshots?kind=trespass"
            )
        assert response.code == 200
        assert "application/json" in response.headers.get("Content-Type", "")
        assert json.loads(response.body) == []

    def test_get_analytics_snapshots_date_filter_and_license_plate(self):
        """Filter analytics snapshots by calendar date across any analytics kind."""
        with tempfile.TemporaryDirectory() as tmpdir:
            folder = os.path.join(tmpdir, "snapshots", "license_plate", "cam_new")
            os.makedirs(folder, exist_ok=True)
            day1_ts = datetime.datetime(2026, 12, 17, 14, 0, 0).timestamp()
            day2_ts = datetime.datetime(2026, 12, 18, 10, 0, 0).timestamp()
            day1_file = os.path.join(folder, "1_14-00-00.jpg")
            day2_file = os.path.join(folder, "2_10-00-00.jpg")
            with open(day1_file, "wb") as f:
                f.write(b"day1")
            with open(day2_file, "wb") as f:
                f.write(b"day2")
            os.utime(day1_file, (day1_ts, day1_ts))
            os.utime(day2_file, (day2_ts, day2_ts))

            mock_camera = MockCamera(identifier="cam_new")
            mock_camera.snapshots_license_plate_analytics_folder = folder

            with patch(
                "tns.components.webserver.request_handler.TNSRequestHandler._get_camera",
                return_value=mock_camera,
            ):
                resp = self.fetch(
                    "/api/v1/recordings/cam_new/analytics-snapshots"
                    "?kind=license_plate&date=2026-12-18"
                )
        assert resp.code == 200
        payload = json.loads(resp.body)
        assert [item["filename"] for item in payload] == ["2_10-00-00.jpg"]
        assert payload[0]["kind"] == "license_plate"
