"""Tests for deleting the oldest continuous recordings, with the real database."""

from __future__ import annotations

import datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import event, insert

from tns.components.storage import low_space
from tns.components.storage.low_space import delete_oldest_continuous
from tns.components.storage.models import Files, Recordings
from tns.helpers import utcnow

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from sqlalchemy.orm import Session

TIER = "D:/rec"


class _Recordings:
    """Recordings of an age in hours, and what was deleted of them."""

    def __init__(self, get_session: Callable[[], Session]) -> None:
        self.storage = SimpleNamespace(get_session=get_session)
        self.deleted: list[str] = []

    def add(
        self,
        name: str,
        hours_ago: float,
        *,
        tier: str = TIER,
        category: str = "recorder",
        subcategory: str = "segments",
        camera: str = "a",
        duration: float = 3600,
    ) -> None:
        with self.storage.get_session() as session:
            session.execute(
                insert(Files).values(
                    tier_id=0,
                    tier_path=tier,
                    camera_identifier=camera,
                    category=category,
                    subcategory=subcategory,
                    path=f"{tier}/{name}",
                    directory=tier,
                    filename=name,
                    size=100,
                    duration=duration,
                    orig_ctime=utcnow() - datetime.timedelta(hours=hours_ago),
                )
            )
            session.commit()

    def add_event(self, hours_ago: float, clip: str | None, camera: str = "a") -> None:
        start = utcnow() - datetime.timedelta(hours=hours_ago)
        with self.storage.get_session() as session:
            session.execute(
                insert(Recordings).values(
                    camera_identifier=camera,
                    start_time=start,
                    adjusted_start_time=start,
                    end_time=start + datetime.timedelta(seconds=30),
                    clip_path=clip,
                )
            )
            session.commit()

    def delete(self, needed: int) -> list[str]:
        self.deleted.clear()
        delete_oldest_continuous(self.storage, {TIER}, needed)
        return self.deleted


@pytest.fixture
def recordings(
    get_db_session: Callable[[], Session], monkeypatch: pytest.MonkeyPatch
) -> _Recordings:
    """No recordings yet."""
    found = _Recordings(get_db_session)
    monkeypatch.setattr(
        low_space,
        "delete_file",
        lambda _storage, path: found.deleted.append(path.rsplit("/", 1)[1]),
    )
    return found


@pytest.mark.parametrize("batch", [1, 2, 500])
def test_oldest_first_and_only_as_much_as_needed(
    recordings: _Recordings, monkeypatch: pytest.MonkeyPatch, batch: int
) -> None:
    """Of all cameras on this drive."""
    monkeypatch.setattr(low_space, "_BATCH", batch)
    recordings.add("3.mp4", 20)
    recordings.add("1.mp4", 40, camera="b")
    recordings.add("2.mp4", 30)
    recordings.add("4.mp4", 10)
    assert recordings.delete(250) == ["1.mp4", "2.mp4", "3.mp4"]
    assert not recordings.delete(0)


def test_never_touches_anything_else(recordings: _Recordings) -> None:
    """Event clips, pictures, other drives, headers, and what was just recorded."""
    recordings.add("clip.mp4", 50, subcategory="event_clips")
    recordings.add("face.jpg", 50, category="snapshots", subcategory="face")
    recordings.add("other.mp4", 50, tier="E:/rec")
    recordings.add("init.mp4", 50)
    recordings.add("new.m4s", 0.5, duration=5)
    recordings.add("just_ended.mp4", 1.5)
    recordings.add("old.mp4", 5)
    assert recordings.delete(10**9) == ["old.mp4"]


def test_events_without_a_clip_keep_their_video(
    recordings: _Recordings, tmp_path: Path
) -> None:
    """They are played from the continuous recording."""
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    recordings.add("no_clip.mp4", 40)
    recordings.add_event(39.5, None)
    recordings.add("lost_clip.mp4", 30)
    recordings.add_event(29.5, str(tmp_path / "lost.mp4"))
    recordings.add("has_clip.mp4", 20)
    recordings.add_event(19.5, str(clip))
    recordings.add("event_of_other_camera.mp4", 10)
    recordings.add_event(9.5, None, camera="b")
    assert recordings.delete(10**9) == ["has_clip.mp4", "event_of_other_camera.mp4"]


@pytest.mark.parametrize("count", [3, 60])
def test_many_recordings_do_not_need_many_questions(
    recordings: _Recordings, get_db_session: Callable[[], Session], count: int
) -> None:
    """Asking for each file kept TNS busy when events needed thousands of them."""
    for number in range(count):
        recordings.add(f"{number}.mp4", 10 + number)
        recordings.add_event(9.5 + number, None)
    asked: list[str] = []
    with get_db_session() as session:
        engine = session.get_bind()
    event.listen(
        engine, "before_cursor_execute", lambda *args: asked.append(str(args[2]))
    )
    assert not recordings.delete(10**9)
    assert len([statement for statement in asked if "SELECT" in statement]) == 1
