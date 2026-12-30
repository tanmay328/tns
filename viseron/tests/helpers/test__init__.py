"""Test helpers module."""

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pytest

from tns import helpers


@pytest.mark.parametrize(
    "rel_bbox, rel_contours, expected",
    [
        (
            (0.1, 0.1, 0.4, 0.4),
            [
                np.array(
                    [
                        [[0.1, 0.1]],
                        [[0.4, 0.1]],
                        [[0.4, 0.4]],
                        [[0.1, 0.4]],
                    ],
                    dtype=np.float32,
                )
            ],
            1.0,
        ),
        (
            (0.1, 0.1, 0.3, 0.3),
            [
                np.array(
                    [
                        [0.4, 0.4],
                        [0.5, 0.4],
                        [0.5, 0.5],
                        [0.4, 0.5],
                    ],
                    dtype=np.float32,
                )
            ],
            0.0,
        ),
        (
            (0.1, 0.1, 0.3, 0.3),
            [
                np.array(
                    [
                        [[0.1, 0.1]],
                        [[0.2, 0.1]],
                        [[0.2, 0.3]],
                        [[0.1, 0.3]],
                    ],
                    dtype=np.float32,
                )
            ],
            0.5,
        ),
        ((0.1, 0.1, 0.3, 0.3), [], 0.0),
        (
            (0.1, 0.1, 0.1, 0.3),
            [
                np.array(
                    [
                        [[0.1, 0.1]],
                        [[0.3, 0.1]],
                        [[0.3, 0.3]],
                        [[0.1, 0.3]],
                    ],
                    dtype=np.float32,
                )
            ],
            0.0,
        ),
    ],
)
def test_object_motion_overlap(rel_bbox, rel_contours, expected):
    """Test object_motion_overlap returns covered bbox fraction."""
    assert helpers.object_motion_overlap(rel_bbox, rel_contours) == pytest.approx(
        expected, abs=0.05
    )


def test_object_motion_overlap_reuses_motion_mask(monkeypatch):
    """Test motion mask is reused for multiple objects in the same frame."""
    helpers._get_motion_mask.cache_clear()
    fill_poly = MagicMock(wraps=helpers.cv2.fillPoly)
    monkeypatch.setattr(helpers.cv2, "fillPoly", fill_poly)
    rel_contours = [
        np.array(
            [
                [[0.1, 0.1]],
                [[0.4, 0.1]],
                [[0.4, 0.4]],
                [[0.1, 0.4]],
            ],
            dtype=np.float32,
        )
    ]

    assert helpers.object_motion_overlap(
        (0.1, 0.1, 0.4, 0.4), rel_contours
    ) == pytest.approx(1.0, abs=0.05)
    assert helpers.object_motion_overlap(
        (0.3, 0.3, 0.5, 0.5), rel_contours
    ) == pytest.approx(0.25, abs=0.05)
    assert fill_poly.call_count == 1


@pytest.mark.parametrize(
    "frame_res, model_res, bbox, expected, raises, message",
    [
        (
            (1920, 1080),
            (300, 300),
            (75, 90, 105, 120),
            (0.25, 0.144, 0.35, 0.322),
            nullcontext(),
            None,
        ),
        (
            (1080, 1920),
            (300, 300),
            (75, 90, 105, 120),
            (0.056, 0.3, 0.233, 0.4),
            nullcontext(),
            None,
        ),
        (
            (640, 360),
            (640, 640),
            (10, 320, 10, 320),
            (0.016, 0.5, 0.016, 0.5),
            nullcontext(),
            None,
        ),
        (
            (640, 360),
            (640, 640),
            (10, 140, 10, 140),
            (0.016, 0.0, 0.016, 0.0),
            nullcontext(),
            None,
        ),
        (
            (360, 640),
            (640, 640),
            (320, 5, 320, 5),
            (0.5, 0.008, 0.5, 0.008),
            nullcontext(),
            None,
        ),
        (
            (360, 640),
            (640, 640),
            (140, 5, 140, 5),
            (0.0, 0.008, 0.0, 0.008),
            nullcontext(),
            None,
        ),
        (
            (0, 0),
            (600, 640),
            (0, 0, 0, 0),
            (0, 0, 0, 0),
            pytest.raises(ValueError),
            (
                "Can only convert bbox from a letterboxed image "
                "for models of equal width and height, got 600x640"
            ),
        ),
    ],
)
def test_convert_letterboxed_bbox(
    frame_res, model_res, bbox, expected, raises, message
):
    """Test convert_letterboxed_bbox."""
    with raises as exception:
        converted_bbox = helpers.convert_letterboxed_bbox(
            frame_res[0], frame_res[1], model_res[0], model_res[1], bbox
        )
        assert converted_bbox == expected
    if message:
        assert str(exception.value) == message


def test_basic_conversion_zero_offset():
    """Test with zero UTC offset."""
    date = "2024-01-01"
    utc_offset = timedelta(hours=0)

    time_from, time_to = helpers.daterange_to_utc(date, utc_offset)

    assert time_from == datetime(2024, 1, 1, 0, 0, 0, 0, tzinfo=timezone.utc)
    assert time_to == datetime(2024, 1, 1, 23, 59, 59, 999999, tzinfo=timezone.utc)


def test_positive_utc_offset():
    """Test with positive UTC offset (e.g., UTC+5)."""
    date = "2024-01-01"
    utc_offset = timedelta(hours=5)

    time_from, time_to = helpers.daterange_to_utc(date, utc_offset)

    # With UTC+5, the UTC time should be 5 hours earlier
    assert time_from == datetime(2023, 12, 31, 19, 0, 0, 0, tzinfo=timezone.utc)
    assert time_to == datetime(2024, 1, 1, 18, 59, 59, 999999, tzinfo=timezone.utc)


def test_negative_utc_offset():
    """Test with negative UTC offset (e.g., UTC-5)."""
    date = "2024-01-01"
    utc_offset = timedelta(hours=-5)

    time_from, time_to = helpers.daterange_to_utc(date, utc_offset)

    # With UTC-5, the UTC time should be 5 hours later
    assert time_from == datetime(2024, 1, 1, 5, 0, 0, 0, tzinfo=timezone.utc)
    assert time_to == datetime(2024, 1, 2, 4, 59, 59, 999999, tzinfo=timezone.utc)


def test_fractional_hour_offset():
    """Test with UTC offset including minutes."""
    date = "2024-01-01"
    utc_offset = timedelta(hours=5, minutes=30)  # UTC+5:30 (like India)

    time_from, time_to = helpers.daterange_to_utc(date, utc_offset)

    assert time_from == datetime(2023, 12, 31, 18, 30, 0, 0, tzinfo=timezone.utc)
    assert time_to == datetime(2024, 1, 1, 18, 29, 59, 999999, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "subpath, expected",
    [
        (None, ""),
        ("", ""),
        ("/", ""),
        ("//", ""),
        ("///", ""),
        ("//evil.com", "/evil.com"),
        ("///evil.com", "/evil.com"),
        ("//evil.com/", "/evil.com"),
        ("///foo///", "/foo"),
        ("/normal/path", "/normal/path"),
        ("normal/path", "/normal/path"),
        ("/normal/path/", "/normal/path"),
        ("normal/path/", "/normal/path"),
        ("/api/hassio_ingress/abc123", "/api/hassio_ingress/abc123"),
        ("  /spaced/path/  ", "/spaced/path"),
    ],
)
def test_normalize_subpath(subpath: str | None, expected: str) -> None:
    """Test normalize_subpath with various inputs."""
    assert helpers.normalize_subpath(subpath) == expected


def test_year_boundary():
    """Test date at year boundary with offset that crosses the year."""
    date = "2024-01-01"
    utc_offset = timedelta(hours=2)

    time_from, time_to = helpers.daterange_to_utc(date, utc_offset)

    assert time_from == datetime(2023, 12, 31, 22, 0, 0, 0, tzinfo=timezone.utc)
    assert time_to == datetime(2024, 1, 1, 21, 59, 59, 999999, tzinfo=timezone.utc)


def test_invalid_date_format():
    """Test that invalid date format raises ValueError."""
    date = "2024/01/01"  # Wrong format
    utc_offset = timedelta(hours=0)

    with pytest.raises(ValueError):
        helpers.daterange_to_utc(date, utc_offset)


def test_leap_year_date():
    """Test with February 29th on a leap year."""
    date = "2024-02-29"  # 2024 is a leap year
    utc_offset = timedelta(hours=0)

    time_from, time_to = helpers.daterange_to_utc(date, utc_offset)

    assert time_from == datetime(2024, 2, 29, 0, 0, 0, 0, tzinfo=timezone.utc)
    assert time_to == datetime(2024, 2, 29, 23, 59, 59, 999999, tzinfo=timezone.utc)


def test_extreme_offset():
    """Test with maximum possible UTC offset."""
    date = "2024-01-01"
    utc_offset = timedelta(hours=14)  # Maximum UTC offset (UTC+14)

    time_from, time_to = helpers.daterange_to_utc(date, utc_offset)

    assert time_from == datetime(2023, 12, 31, 10, 0, 0, 0, tzinfo=timezone.utc)
    assert time_to == datetime(2024, 1, 1, 9, 59, 59, 999999, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("timestamp", "expected"),
    [
        pytest.param(0, datetime(1970, 1, 1, tzinfo=timezone.utc), id="epoch"),
        pytest.param(
            1719316800.25,
            datetime(2024, 6, 25, 12, 0, 0, 250000, tzinfo=timezone.utc),
            id="fractional",
        ),
        pytest.param(
            100000000000,
            datetime(5138, 11, 16, 9, 46, 40, tzinfo=timezone.utc),
            id="past_year_3000",
        ),
        pytest.param(
            -86400, datetime(1969, 12, 31, tzinfo=timezone.utc), id="negative"
        ),
    ],
)
def test_utc_from_timestamp(timestamp: float, expected: datetime) -> None:
    """Timestamps a client may send convert the same on Windows and Linux."""
    assert helpers.utc_from_timestamp(timestamp) == expected


def test_microsecond_precision():
    """Test that microsecond precision is maintained."""
    date = "2024-01-01"
    utc_offset = timedelta(hours=0)

    time_from, time_to = helpers.daterange_to_utc(date, utc_offset)

    assert time_from.microsecond == 0
    assert time_to.microsecond == 999999


class TestGetLocalTimezone:
    """Tests for get_local_timezone."""

    def setup_method(self):
        """Clear the lru_cache before each test."""
        helpers.get_local_timezone.cache_clear()

    def test_resolves_iana_name_via_tzlocal(self):
        """Test that the IANA name is taken from tzlocal.get_localzone()."""
        with patch(
            "tzlocal.get_localzone",
            return_value=ZoneInfo("Europe/Stockholm"),
        ):
            assert helpers.get_local_timezone() == "Europe/Stockholm"

    def test_falls_back_to_utc_when_tz_env_is_invalid(
        self, caplog: pytest.LogCaptureFixture
    ):
        """Test fallback to UTC when tzlocal can't resolve an invalid TZ env var."""
        with patch(
            "tzlocal.get_localzone",
            side_effect=ZoneInfoNotFoundError("bad tz"),
        ):
            assert helpers.get_local_timezone() == "UTC"
        assert "Could not determine the server's timezone" in caplog.text

    def test_falls_back_to_utc_when_localtime_is_a_copied_file(
        self, caplog: pytest.LogCaptureFixture
    ):
        """Test fallback to UTC when /etc/localtime is a copy, not a symlink.

        tzlocal represents this case as a ZoneInfo with key "local" - a valid
        tzinfo for offset/DST purposes, but not a real IANA name we can
        surface to the user or feed back into the timezone config option.
        """
        with patch("tzlocal.get_localzone", return_value=Mock(key="local")):
            assert helpers.get_local_timezone() == "UTC"
        assert "Could not determine the server's timezone" in caplog.text

    def test_falls_back_to_utc_when_tzlocal_returns_fixed_offset(
        self, caplog: pytest.LogCaptureFixture
    ):
        """Test fallback to UTC when tzlocal's own last resort has no IANA key."""
        with patch("tzlocal.get_localzone", return_value=timezone.utc):
            assert helpers.get_local_timezone() == "UTC"
        assert "Could not determine the server's timezone" in caplog.text

    def test_result_is_cached(self):
        """Test that tzlocal is only consulted once thanks to lru_cache."""
        with patch(
            "tzlocal.get_localzone",
            return_value=ZoneInfo("Europe/Stockholm"),
        ) as mock_get_localzone:
            helpers.get_local_timezone()
            helpers.get_local_timezone()
        mock_get_localzone.assert_called_once()


class TestGetImageFilesInFolder:
    """Tests for get_image_files_in_folder."""

    def test_returns_image_files(self, tmp_path):
        """Test that jpg, jpeg and png files are returned."""
        for name in ("image.jpg", "photo.JPEG", "pic.PNG"):
            (tmp_path / name).touch()

        result = helpers.get_image_files_in_folder(str(tmp_path))
        assert sorted(Path(file).name for file in result) == [
            "image.jpg",
            "photo.JPEG",
            "pic.PNG",
        ]

    @pytest.mark.parametrize(
        "name", ["notes.jpg.bak", "image.jpeg2000", "data.png.json"]
    )
    def test_ignores_files_with_trailing_extensions(self, tmp_path, name: str):
        """Test that files only starting with an image extension are ignored.

        The match used to be unanchored, so notes.jpg.bak and image.jpeg2000
        were returned as images and fed to the image loaders.
        """
        (tmp_path / name).touch()
        (tmp_path / "real.jpg").touch()

        result = helpers.get_image_files_in_folder(str(tmp_path))
        assert [Path(file).name for file in result] == ["real.jpg"]


def _drawn(labels: list[str] | None, boxes: list[list[float]]) -> np.ndarray:
    """Return where something was drawn."""
    frame = np.full((400, 600, 3), 90, np.uint8)
    returned = helpers._annotate_frame(frame, np.array(boxes), labels)
    # The frames are shared, so they are changed in place
    assert returned is frame
    return (frame != 90).any(axis=2)


def test_only_the_corners_of_a_box_are_drawn() -> None:
    """The object itself stays visible."""
    drawn = _drawn(None, [[100.7, 150.2, 300.9, 350.0]])
    rows, columns = np.nonzero(drawn)
    assert (columns.min(), columns.max()) == (98, 302)
    assert (rows.min(), rows.max()) == (148, 352)
    assert drawn[150, 100:120].all()
    assert not drawn[150, 125:275].any()
    assert not drawn[175:325].any()


def test_label_with_two_lines_is_above_the_box() -> None:
    """Every line gets its own height, and the text is readable."""
    box = [[100, 150, 300, 350]]
    one = np.nonzero(_drawn(["Person 91%"], box))
    two = np.nonzero(_drawn(["Person 91%\nFilter: confidence"], box))
    assert two[0].min() < one[0].min() < 120
    assert two[1].max() > one[1].max()
    frame = np.full((400, 600, 3), 90, np.uint8)
    helpers._annotate_frame(frame, np.array(box), ["Person 91%"])
    assert (frame[:150] == 255).all(axis=2).sum() > 200


def test_many_objects_and_none() -> None:
    """There are more objects than colors, and boxes reach out of the picture."""
    boxes = [[x * 10 - 30, 390, x * 10 + 20, 420] for x in range(50)]
    assert _drawn(["Car 50%"] * 50, boxes).any()
    assert not _drawn([], []).any()
