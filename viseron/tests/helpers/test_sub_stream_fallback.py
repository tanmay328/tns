"""Tests for the choice of cameras that record their sub stream."""

import pytest

from tns.helpers.stream_health import (
    CameraQuality,
    Cause,
    Diagnosis,
    Quality,
    QualitySnapshot,
    diagnose,
)
from tns.helpers.sub_stream_fallback import (
    MAX_RETURN_AFTER_SECONDS,
    RETURN_AFTER_SECONDS,
    RecordedCamera,
    SubStreamFallback,
    Switch,
)

FPS = 25.0
SETTLE = 90.0


def _camera(identifier, saved=FPS, *, sub=False, allowed=True, **details):
    """Return a camera. It is on its own connection unless a host is given."""
    poor = saved is not None and saved < FPS * 0.8
    return RecordedCamera(
        identifier,
        details.get("host", identifier),
        allowed,
        sub,
        QualitySnapshot(
            details.get("quality", Quality.POOR if poor else Quality.OK),
            saved,
            FPS,
            details.get("since", 0.0),
        ),
        details.get("mbps", 2.0),
    )


def _next(fallback, now, *cameras):
    diagnosis = diagnose(
        CameraQuality(
            camera.identifier,
            camera.host,
            # The monitor does it like this too: a sub stream proves nothing
            Quality.UNKNOWN
            if camera.on_sub_stream and camera.quality.quality is Quality.OK
            else camera.quality.quality,
        )
        for camera in cameras
    )
    return fallback.next_switch(cameras, diagnosis, now)


def test_nothing_to_do():
    """No cameras, or cameras that are fine, change nothing."""
    fallback = SubStreamFallback()
    assert _next(fallback, 1000) is None
    assert _next(fallback, 1005, _camera("a"), _camera("b")) is None


def test_most_demanding_camera_goes_first_and_one_at_a_time():
    """The next camera has to wait until the effect of the last switch is visible."""
    fallback = SubStreamFallback()
    # Half and two thirds of the video arrive, so 4 and 4.5 Mbps are needed
    cameras = _camera("a", 12.5, mbps=2.0), _camera("b", 16.6, mbps=3.0)
    assert _next(fallback, 1000, *cameras) == Switch("b", to_sub_stream=True)
    cameras = cameras[0], _camera("b", sub=True)
    assert _next(fallback, 1000 + SETTLE - 5, *cameras) is None
    assert _next(fallback, 1000 + SETTLE, *cameras) == Switch("a", to_sub_stream=True)


def test_cameras_that_must_not_switch_are_left_alone():
    """Always full quality, no sub stream, or the setting is off."""
    fallback = SubStreamFallback()
    cameras = _camera("a", 5.0, allowed=False), _camera("b", 15.0)
    assert _next(fallback, 1000, *cameras) == Switch("b", to_sub_stream=True)
    assert _next(fallback, 5000, cameras[0]) is None


@pytest.mark.parametrize("cause", [Cause.CPU, Cause.SAVING])
def test_problems_of_the_pc_are_not_solved_by_less_video(cause):
    """Only a connection that is too slow is a reason to give up quality."""
    diagnosis = Diagnosis(cause, ("a",), ())
    assert SubStreamFallback().next_switch([_camera("a", 5.0)], diagnosis, 1000) is None


@pytest.mark.parametrize(
    ("mbps", "switches"), [(None, False), (0.0, False), (0.2, True)]
)
def test_camera_that_is_off_is_not_switched(mbps, switches):
    """Its sub stream would be off as well, unless something still arrives."""
    switch = _next(SubStreamFallback(), 1000, _camera("a", 0.0, mbps=mbps))
    assert (switch is not None) == switches


def test_recovering_cameras_need_no_more_switches():
    """The report is withdrawn minutes after the last lost frame."""
    recovering = _camera("a", FPS, quality=Quality.POOR)
    assert _next(SubStreamFallback(), 1000, recovering, _camera("b")) is None


def _switched(fallback, now, *identifiers, mbps=2.0):
    """Switch cameras that all lose video, one after the other."""
    waiting = list(identifiers)
    while waiting:
        switch = _next(
            fallback,
            now,
            *(
                _camera(
                    name,
                    *([] if name not in waiting else [10.0]),
                    mbps=mbps,
                    sub=name not in waiting,
                )
                for name in identifiers
            ),
        )
        assert switch.to_sub_stream
        waiting.remove(switch.identifier)
        now += SETTLE
    return now - SETTLE


def test_returns_after_healthy_minutes():
    """A camera with trouble of its own does not keep the others from returning."""
    fallback = SubStreamFallback()
    now = _switched(fallback, 1000, "a")
    healthy = _camera("a", sub=True)
    far_away = _camera("b", 5.0, allowed=False)
    others = _camera("c"), _camera("d")
    ready_at = now + RETURN_AFTER_SECONDS
    assert _next(fallback, ready_at - 5, healthy, far_away, *others) is None
    switch = _next(fallback, ready_at, healthy, far_away, *others)
    assert switch == Switch("a", to_sub_stream=False)


def test_camera_does_not_return_while_its_sub_stream_suffers():
    """The ten minutes start again with every sign of trouble."""
    fallback = SubStreamFallback()
    now = _switched(fallback, 1000, "a")
    assert _next(fallback, now + 500, _camera("a", 10.0, sub=True)) is None
    assert _next(fallback, now + 1000, _camera("a", sub=True)) is None
    assert _next(fallback, now + 1100, _camera("a", sub=True)) is not None


def test_least_demanding_camera_returns_first():
    """And the next one waits until it is known if that was too much."""
    fallback = SubStreamFallback()
    cameras = _camera("a", 10.0, mbps=3.0), _camera("b", 10.0, mbps=1.0)
    assert _next(fallback, 1000, *cameras).identifier == "a"
    switch = _next(fallback, 1100, _camera("a", sub=True), cameras[1])
    assert switch.identifier == "b"

    both = _camera("a", sub=True), _camera("b", sub=True)
    assert _next(fallback, 1700, *both) == Switch("b", to_sub_stream=False)
    remaining = _camera("a", sub=True), _camera("b")
    assert _next(fallback, 1900, *remaining) is None
    assert _next(fallback, 1910, *remaining) == Switch("a", to_sub_stream=False)


def test_failed_return_is_undone_and_all_wait_longer():
    """Even if it is not the returned camera that loses video now."""
    fallback = SubStreamFallback()
    _switched(fallback, 1000, "a", "b", "c")
    on_sub = [_camera(name, sub=True) for name in "abc"]
    returned = _next(fallback, 2000, *on_sub)
    assert returned == Switch("a", to_sub_stream=False)

    others = [_camera("d", 15.0, since=2100), _camera("e", 15.0, since=2100)]
    after = [_camera("a"), *on_sub[1:]]
    # The return was too much, and no other camera has to suffer for that
    switch = _next(fallback, 2100, *after, *others)
    assert switch == Switch("a", to_sub_stream=True)

    fine = [*on_sub, _camera("d"), _camera("e")]
    assert _next(fallback, 2100 + 2 * RETURN_AFTER_SECONDS - 5, *fine) is None
    again = 2100 + 2 * RETURN_AFTER_SECONDS
    assert not _next(fallback, again, *fine).to_sub_stream


def test_waiting_time_is_limited():
    """TNS keeps trying every two hours, however often it failed."""
    fallback = SubStreamFallback()
    now = _switched(fallback, 1000, "a")
    waited = []
    for _ in range(6):
        since = now
        while _next(fallback, now, _camera("a", sub=True)) is None:
            now += 5
        waited.append(now - since)
        now += 100
        assert _next(fallback, now, _camera("a", 10.0, since=now)).to_sub_stream
    assert waited == [600, 1200, 2400, 4800, MAX_RETURN_AFTER_SECONDS] + [
        MAX_RETURN_AFTER_SECONDS
    ]


def test_old_trouble_elsewhere_does_not_undo_a_return():
    """Cameras that always lose video say nothing about the camera that returned."""
    fallback = SubStreamFallback()
    now = _switched(fallback, 1000, "a") + RETURN_AFTER_SECONDS
    always_bad = [_camera(name, 5.0, allowed=False, since=500) for name in "bc"]
    assert _next(fallback, now, _camera("a", sub=True), *always_bad) is None
    now += RETURN_AFTER_SECONDS
    fine = [_camera(name) for name in "defgh"]
    assert not _next(
        fallback, now, _camera("a", sub=True), *always_bad, *fine
    ).to_sub_stream
    assert _next(fallback, now + 120, _camera("a"), *always_bad, *fine) is None


def test_dead_sub_stream_is_given_up():
    """Nothing is saved at all then, which is worse than losing some frames."""
    fallback = SubStreamFallback()
    now = _switched(fallback, 1000, "a")
    unknown = _camera("a", None, sub=True, quality=Quality.UNKNOWN)
    assert _next(fallback, now + 30, unknown) is None
    silent = _camera("a", 0.0, sub=True, quality=Quality.UNKNOWN)
    assert _next(fallback, now + 50, silent) == Switch(
        "a", to_sub_stream=False, sub_stream_fails=True
    )

    poor = _camera("a", 10.0, since=now + 40)
    assert _next(fallback, now + 200, poor) is None
    # Another camera can still help
    assert _next(fallback, now + 205, poor, _camera("b", 10.0)).identifier == "b"
    later = now + 50 + MAX_RETURN_AFTER_SECONDS
    assert _next(fallback, later, poor).to_sub_stream


def test_short_interruption_keeps_the_sub_stream():
    """Otherwise a restart of the router would undo all switches."""
    fallback = SubStreamFallback()
    now = _switched(fallback, 1000, "a")
    assert _next(fallback, now + 100, _camera("a", sub=True)) is None
    silent = _camera("a", 0.0, sub=True, mbps=None)
    assert _next(fallback, now + 200, silent) is None
    assert _next(fallback, now + 695, silent) is None
    # The sub stream may have been switched off in the camera
    assert _next(fallback, now + 700, silent).sub_stream_fails
    # It did work, so it is not ruled out for hours
    assert _next(fallback, now + 900, _camera("a", 10.0)).to_sub_stream


def test_setting_that_is_switched_off_applies_at_once():
    """No waiting for the effect of an earlier switch."""
    fallback = SubStreamFallback()
    now = _switched(fallback, 1000, "a", "b")
    cameras = [_camera(name, sub=True, allowed=False) for name in "ab"]
    assert _next(fallback, now + 5, *cameras) == Switch("a", to_sub_stream=False)
    assert _next(fallback, now + 10, _camera("a"), cameras[1]).identifier == "b"
    # That was not a try, so it does not count as a failed one
    assert _next(fallback, now + 200, _camera("a", 10.0, since=now + 100)).to_sub_stream
    assert not _next(
        fallback, now + 200 + RETURN_AFTER_SECONDS, _camera("a", sub=True)
    ).to_sub_stream


def test_removed_camera_is_forgotten():
    """A camera that is added again starts from scratch."""
    fallback = SubStreamFallback()
    now = _switched(fallback, 1000, "a", "b")
    assert _next(fallback, now + 300, _camera("b", sub=True)) is None
    both = _camera("a", sub=True), _camera("b", sub=True)
    assert _next(fallback, now + 600, *both).identifier == "b"
