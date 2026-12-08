"""Tests for removing cameras / NVR channels from config.yaml."""

from __future__ import annotations

import os

import yaml

from tns.components.webserver.api.v1.cameras import remove_cameras_from_config

CONFIG = """\
ffmpeg:
  camera:
    keep:
      name: Keep
    gone:
      name: Gone
nvr:
  keep: {}
  gone: {}
background_subtractor:
  motion_detector:
    cameras:
      keep: {}
      gone: {}
go2rtc:
  streams:
    keep: [rtsp://a]
    gone: [rtsp://b]
"""


def test_remove_cameras_from_config(tmp_path) -> None:
    """Identifier is pruned from camera, nvr, detector and go2rtc sections."""
    path = os.path.join(tmp_path, "config.yaml")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(CONFIG)

    removed = remove_cameras_from_config(path, ["gone"])
    assert removed == ["gone"]

    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    assert list(data["ffmpeg"]["camera"]) == ["keep"]
    assert list(data["nvr"]) == ["keep"]
    assert list(data["background_subtractor"]["motion_detector"]["cameras"]) == [
        "keep"
    ]
    assert list(data["go2rtc"]["streams"]) == ["keep"]
