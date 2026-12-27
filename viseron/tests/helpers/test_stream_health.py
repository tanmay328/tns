"""Tests for judging whether recordings are complete."""

import itertools
import random

import pytest

from tns.helpers.stream_health import (
    REPEAT_MEASUREMENT_SECONDS,
    CameraQuality,
    CameraQualityTracker,
    Cause,
    Measurement,
    Packet,
    Quality,
    diagnose,
    measure_rates,
)

PIECE = 5.0


class _Simulation:
    """A camera, the connection to it, and a recorder that saves pieces."""

    def __init__(
        self, *, announced=25.0, converted=False, measurable=True, paced=False
    ) -> None:
        self.tracker = CameraQualityTracker(0)
        self.now = 0.0
        self.measured = 0
        self._announced = announced
        self._converted = converted
        self._measurable = measurable
        self._paced = paced
        self._random = random.Random(1)  # noqa: S311

    def run(self, seconds, *, camera=25.0, arrives=1.0, saves=True, reconnects=False):
        """Let time pass.

        ``arrives`` is the share of the frames that gets through, or a range of shares
        for a connection that is uneven.
        """
        end = self.now + seconds
        while self.now < end:
            self.now += PIECE
            share = (
                self._random.uniform(*arrives)
                if isinstance(arrives, tuple)
                else arrives
            )
            rate = camera * share
            if saves and rate:
                frames = None if self._converted else round(rate * PIECE)
                self.tracker.add_piece(self.now - PIECE, PIECE, frames, self.now)
            if reconnects:
                self.tracker.add_reconnect(self.now)
            self.tracker.evaluate(self._announced, self.now)
            if self.tracker.wants_measurement(self.now):
                self.measured += 1
                worked = self._measurable and rate
                paced = rate if self._paced else None
                self.tracker.add_measurement(
                    Measurement(camera, rate, paced) if worked else None, self.now
                )
        return self.tracker.snapshot()


def test_complete_recording_is_ok():
    """A recording at the full rate is fine, and the stream is left alone."""
    simulation = _Simulation()
    snapshot = simulation.run(1200)
    assert snapshot.quality is Quality.OK
    assert snapshot.saved_fps == pytest.approx(25)
    assert simulation.measured == 0


@pytest.mark.parametrize(
    "arrives",
    [
        pytest.param((0.1, 0.6), id="uneven"),
        pytest.param(0.52, id="evenly_too_slow"),
    ],
)
def test_lost_video_is_reported_only_after_a_while(arrives):
    """A minute of loss is needed, but it does not matter how even the loss is."""
    simulation = _Simulation()
    simulation.run(120)
    assert simulation.run(45, arrives=arrives).quality is Quality.OK
    snapshot = simulation.run(120, arrives=arrives)
    assert snapshot.quality is Quality.POOR
    assert snapshot.saved_fps < 15
    assert snapshot.expected_fps == pytest.approx(25)


def test_slow_connection_from_the_start():
    """It is noticed too when the camera never had a good connection."""
    assert _Simulation().run(200, arrives=0.5).quality is Quality.POOR


def test_connection_that_gets_worse_bit_by_bit():
    """Small steps must not make a bad connection look usual."""
    simulation = _Simulation()
    for arrives in (1.0, 0.85, 0.75, 0.65, 0.55):
        snapshot = simulation.run(200, arrives=arrives)
    assert snapshot.quality is Quality.POOR
    assert snapshot.expected_fps == pytest.approx(25)


def test_short_blip_is_not_reported():
    """A hiccup of some seconds is not worth a warning."""
    simulation = _Simulation()
    simulation.run(120)
    simulation.run(10, arrives=0.2)
    assert simulation.run(200).quality is Quality.OK


def test_recovery_needs_some_good_minutes():
    """The warning does not flicker while the network is still unstable."""
    simulation = _Simulation()
    simulation.run(300, arrives=(0.1, 0.6))
    assert simulation.run(90).quality is Quality.POOR
    assert simulation.run(240).quality is Quality.OK


def test_frames_that_arrive_late_do_not_raise_the_expected_rate():
    """What a slow connection held up comes on top of the frames that follow."""
    simulation = _Simulation()
    simulation.run(300, arrives=0.5)
    snapshot = simulation.run(400, arrives=1.1)
    assert snapshot.quality is Quality.OK
    assert snapshot.saved_fps == pytest.approx(27.6)
    assert snapshot.expected_fps == pytest.approx(25)
    assert simulation.run(900).expected_fps == pytest.approx(25)


def test_camera_that_lowers_its_own_rate_is_ok():
    """A lower rate at night is a choice of the camera and not lost video."""
    simulation = _Simulation()
    simulation.run(120)
    for _ in range(20):
        snapshot = simulation.run(20, camera=12.5)
        assert snapshot.quality is Quality.OK
    assert snapshot.expected_fps == pytest.approx(12.5, abs=0.2)
    # And in the morning
    snapshot = simulation.run(700, camera=25.0)
    assert snapshot.expected_fps == pytest.approx(25)
    assert simulation.run(200, arrives=0.5).quality is Quality.POOR


def test_almost_dead_connection_is_not_taken_for_a_slow_camera():
    """Hardly any frame arrives, so a measurement can not show the real rate."""
    simulation = _Simulation()
    simulation.run(120)
    # The camera seems to send what little gets through
    assert simulation.run(300, camera=1.6).quality is Quality.POOR
    assert simulation.tracker.snapshot().expected_fps == pytest.approx(25)


def test_wrong_announced_rate_is_corrected():
    """Some cameras announce twice the rate they send."""
    simulation = _Simulation(announced=50.0)
    snapshot = simulation.run(200, arrives=(0.9, 1.0))
    assert snapshot.quality is Quality.OK
    assert snapshot.expected_fps == pytest.approx(25)


def test_wrong_camera_clock():
    """A camera that claims 25 frames per second but always sent 15 loses nothing."""
    simulation = _Simulation(paced=True)
    assert simulation.run(150, arrives=0.6).quality is Quality.UNKNOWN
    snapshot = simulation.run(150, arrives=0.6)
    assert snapshot.quality is Quality.OK
    assert snapshot.expected_fps == pytest.approx(15)
    assert simulation.measured == 4


@pytest.mark.parametrize("reconnects", [False, True])
def test_buffer_that_fills_up_is_not_a_wrong_clock(reconnects):
    """Nothing is lost at first on a slow connection, frames only come late."""
    simulation = _Simulation(paced=True)
    assert simulation.run(100, arrives=0.6).quality is Quality.UNKNOWN
    # The buffer is full: frames get lost, or the camera gives up and connects again
    simulation._paced = reconnects
    snapshot = simulation.run(200, arrives=0.6, reconnects=reconnects)
    assert snapshot.quality is Quality.POOR
    assert snapshot.expected_fps == pytest.approx(25)


def test_right_camera_clock_is_known_from_better_times():
    """The same measurement means lost video if the camera managed 25 before."""
    simulation = _Simulation(paced=True)
    simulation.run(120)
    assert simulation.run(300, arrives=0.6).quality is Quality.POOR


def test_missing_pieces_count_as_lost():
    """Pieces at the full rate with holes in between are not complete."""
    simulation = _Simulation()
    for _ in range(30):
        simulation.run(5)
        snapshot = simulation.run(10, arrives=0.0)
    assert snapshot.quality is Quality.POOR
    assert snapshot.saved_fps < 15


@pytest.mark.parametrize(
    ("arrives", "quality"),
    [(1.0, Quality.OK), (0.5, Quality.POOR), ((0.1, 0.6), Quality.POOR)],
)
def test_converted_recording(arrives, quality):
    """FFmpeg fills up converted recordings, so the stream is sampled instead."""
    simulation = _Simulation(converted=True)
    snapshot = simulation.run(600, arrives=arrives)
    assert snapshot.quality is quality
    assert snapshot.expected_fps == pytest.approx(25)
    assert 8 <= simulation.measured <= 12


def test_converted_recording_without_go2rtc_is_unknown():
    """Nothing is claimed when there is no way to tell."""
    simulation = _Simulation(converted=True, measurable=False)
    assert simulation.run(600, arrives=0.5).quality is Quality.UNKNOWN


@pytest.mark.parametrize(
    ("arrives", "reconnects", "quality"),
    [
        pytest.param(0.5, False, Quality.OK, id="even_is_believed"),
        pytest.param(0.5, True, Quality.POOR, id="even_but_reconnecting"),
        pytest.param((0.1, 0.6), False, Quality.POOR, id="uneven"),
    ],
)
def test_without_go2rtc(arrives, reconnects, quality):
    """The recording alone has to be enough when the stream can not be measured."""
    simulation = _Simulation(measurable=False)
    simulation.run(120)
    snapshot = simulation.run(300, arrives=arrives, reconnects=reconnects)
    assert snapshot.quality is quality


def test_one_failed_measurement_does_not_hide_a_slow_connection():
    """go2rtc may be restarting just when it is asked."""
    simulation = _Simulation()
    simulation.run(120)
    simulation._measurable = False
    simulation.run(60, arrives=0.5)
    assert simulation.measured == 1
    simulation._measurable = True
    assert simulation.run(200, arrives=0.5).quality is Quality.POOR
    # Later failures do not take back what is already known
    simulation._measurable = False
    simulation.run(2 * REPEAT_MEASUREMENT_SECONDS, arrives=0.5)
    assert simulation.measured > 4
    assert simulation.tracker.snapshot().quality is Quality.POOR


def test_unknown_rate_is_not_judged():
    """Uneven pieces without any known rate can not be judged."""
    simulation = _Simulation(announced=None, measurable=False)
    assert simulation.run(300, arrives=(0.1, 0.6)).quality is Quality.UNKNOWN


def test_no_video_at_all():
    """A camera that never delivers anything loses everything."""
    snapshot = _Simulation().run(200, arrives=0.0)
    assert snapshot.quality is Quality.POOR
    assert snapshot.saved_fps == 0
    assert not snapshot.saving_fails


def test_video_that_arrives_but_is_not_saved():
    """A full or missing drive is not a problem of the network."""
    simulation = _Simulation()
    simulation.run(120)
    snapshot = simulation.run(200, saves=False)
    assert snapshot.quality is Quality.POOR
    assert snapshot.saving_fails
    assert not simulation.run(10).saving_fails


def test_measurements_are_rare():
    """A long problem does not lead to a constant extra load."""
    simulation = _Simulation()
    simulation.run(120)
    simulation.run(2 * REPEAT_MEASUREMENT_SECONDS, arrives=(0.1, 0.6))
    assert 2 <= simulation.measured <= 4


def _stream(
    *,
    fps=25.0,
    seconds=6.0,
    mbps=None,
    buffer=0.6,
    blocked=None,
    clock_fps=None,
    jitter=0.004,
    skip=lambda _index: False,
):
    """Return the frames of a stream with a large frame every two seconds.

    ``mbps`` limits the connection. The camera throws frames away when they would be
    late by more than ``buffer`` seconds, until half of that is free again. Nothing gets
    through in ``blocked``. ``clock_fps`` is what a camera with a wrong clock claims,
    and ``skip`` picks the frames that the camera does not send at all.
    """
    generator = random.Random(2)  # noqa: S311
    packets = []
    free_at = 0.0
    dropping = False
    for index in range(round(seconds * fps)):
        large = index % round(2 * fps) == 10
        size = round((90_000 if large else 12_000) * generator.uniform(0.85, 1.15))
        sent = index / fps
        late = free_at - sent
        dropping = late > (buffer / 2 if dropping else buffer)
        if dropping or skip(index):
            continue
        free_at = max(sent, free_at)
        if mbps:
            free_at += size * 8 / (mbps * 1e6)
        if blocked and blocked[0] < free_at < blocked[1]:
            free_at = blocked[1]
        arrival = free_at + generator.uniform(0, jitter)
        packets.append(Packet(arrival, index / (clock_fps or fps), size))
    packets.sort()
    return [packet for packet in packets if packet.arrived_at <= seconds]


@pytest.mark.parametrize(
    ("stream", "camera_fps", "arrival_fps"),
    [
        pytest.param({}, 25, 25, id="complete"),
        pytest.param({"jitter": 0.06}, 25, 25, id="unsteady"),
        pytest.param({"fps": 12.5}, 12.5, 12.5, id="night"),
        pytest.param({"mbps": 1.5}, 25, 13.5, id="too_slow"),
        pytest.param({"mbps": 1.5, "jitter": 0.06}, 25, 13.5, id="slow_and_unsteady"),
        pytest.param({"mbps": 0.4}, 25, 3.5, id="far_too_slow"),
        pytest.param({"mbps": 1.5, "buffer": 9}, 25, 13.5, id="too_slow_large_buffer"),
        pytest.param({"blocked": (2, 4)}, 25, 18, id="interrupted"),
        pytest.param({"blocked": (2, 6.5)}, 25, 7, id="interrupted_until_the_end"),
        pytest.param(
            {"skip": lambda index: index % 50 in range(20, 45)}, 12.5, 12.5, id="pauses"
        ),
        pytest.param(
            {"skip": lambda index: index % 7 in (1, 2, 5), "jitter": 0.03},
            14.3,
            14.3,
            id="uneven_rate",
        ),
        # 20 of 25 frames per second, that arrive at even intervals or late
        pytest.param(
            {"skip": lambda index: index % 5 == 4, "jitter": 0.06}, 20, 20, id="rhythm"
        ),
        pytest.param(
            {"skip": lambda index: index % 5 == 4, "blocked": (2, 4)},
            20,
            15,
            id="rhythm_and_interrupted",
        ),
    ],
)
def test_measure_rates(stream, camera_fps, arrival_fps):
    """The clock of the camera shows what it sends, however little arrives."""
    measurement = measure_rates(_stream(**stream), 6.0)
    assert measurement.camera_fps == pytest.approx(camera_fps, rel=0.15)
    assert measurement.arrival_fps == pytest.approx(arrival_fps, rel=0.2)
    assert measurement.paced_fps is None


def _evenly_arriving(steps, arrives_every):
    clock = itertools.accumulate(steps, initial=0.0)
    return [
        Packet(index * arrives_every, at, 9000 + index % 7)
        for index, at in enumerate(clock)
    ]


def test_camera_that_leaves_out_frames_in_a_rhythm():
    """A recorder can send 20 frames per second evenly, and number them like 25."""
    packets = _evenly_arriving([0.04, 0.04, 0.04, 0.08] * 30, 0.05)
    measurement = measure_rates(packets, packets[-1].arrived_at)
    assert measurement.camera_fps == pytest.approx(20, rel=0.01)


@pytest.mark.parametrize("share", [0.1, 0.2, 0.4])
def test_frames_lost_at_random_are_no_rhythm(share):
    """Otherwise lost video would look like a slow camera."""
    for seed in range(20):
        generator = random.Random(seed)  # noqa: S311
        kept = [index for index in range(200) if generator.random() > share]
        steps = [(b - a) * 0.04 for a, b in itertools.pairwise(kept)]
        packets = _evenly_arriving(steps, 0.04 / (1 - share))
        measurement = measure_rates(packets, packets[-1].arrived_at)
        assert measurement.camera_fps == pytest.approx(25, rel=0.01)


@pytest.mark.parametrize("jitter", [0.004, 0.06])
def test_measure_rates_with_a_wrong_clock(jitter):
    """Frames that come evenly but too slowly for the clock hint at a wrong clock."""
    measurement = measure_rates(_stream(fps=15, clock_fps=25, jitter=jitter), 6.0)
    assert measurement.camera_fps == pytest.approx(25)
    assert measurement.paced_fps == pytest.approx(15, rel=0.05)


@pytest.mark.parametrize(
    ("packets", "expected"),
    [
        ([], None),
        ([Packet(0.0, 0.0, 9)], Measurement(None, 0.0)),
        ([Packet(0.0, 0.0, 9), Packet(3.5, 3.0, 9)], Measurement(None, 0.2)),
        # A clock that does not move, or runs far too fast
        ([Packet(i / 10, 0.0, 9) for i in range(56)], Measurement(None, 10.0)),
        ([Packet(i / 10, i / 1e6, 9) for i in range(56)], Measurement(None, 10.0)),
    ],
)
def test_measure_rates_with_little_to_go_on(packets, expected):
    """Nothing is claimed about the camera when its frames do not tell it."""
    measurement = measure_rates(packets, 5.5)
    if expected is None:
        assert measurement is None
    else:
        assert measurement.camera_fps is None
        assert measurement.arrival_fps == pytest.approx(expected.arrival_fps)


def _cameras(**hosts):
    """Build cameras: host="PPO" means two poor cameras and one good one.

    "S" is a camera whose video arrives but is not saved.
    """
    states = {
        "P": (Quality.POOR, False),
        "S": (Quality.POOR, True),
        "O": (Quality.OK, False),
        "U": (Quality.UNKNOWN, False),
    }
    return [
        CameraQuality(f"{host}_{index}", host, *states[state])
        for host, pattern in hosts.items()
        for index, state in enumerate(pattern)
    ]


@pytest.mark.parametrize(
    ("cameras", "cpu", "cause"),
    [
        ({}, None, None),
        ({"nvr": "OOO"}, 99, None),
        ({"nvr": "UUU"}, None, None),
        ({"nvr": "PPO"}, 99, Cause.CPU),
        ({"nvr": "PPPO", "cam": "P"}, 40, Cause.NETWORK),
        ({"a": "P", "b": "P", "c": "O"}, 40, Cause.NETWORK),
        ({"nvr": "PPPO", "cam": "O"}, 40, Cause.HOST),
        ({"nvr": "PPPO"}, 40, Cause.HOST_OR_NETWORK),
        ({"nvr": "POOO"}, 40, Cause.CAMERA),
        ({"nvr": "OOOO", "cam": "P"}, 40, Cause.CAMERA),
        ({"cam": "P"}, 40, Cause.CAMERA_OR_NETWORK),
        ({"a": "P", "b": "P", "c": "O", "d": "O", "e": "O"}, 40, Cause.CAMERA),
        ({"nvr": "SSS", "cam": "S"}, 99, Cause.SAVING),
        ({"nvr": "SPPPO", "cam": "P"}, 40, Cause.NETWORK),
    ],
)
def test_diagnose(cameras, cpu, cause):
    """The path that the affected cameras share points to the cause."""
    diagnosis = diagnose(_cameras(**cameras), cpu)
    assert (diagnosis.cause if diagnosis else None) is cause
    not_saved = sum(states.count("S") for states in cameras.values())
    assert len(diagnosis.not_saved if diagnosis else ()) == not_saved


def test_only_lasting_quality_is_evidence():
    """A camera that has only just become fine proves nothing about its network."""
    simulation = _Simulation()

    def evidence():
        return simulation.tracker.evidence("a", "host", simulation.now).quality

    simulation.run(40)
    assert simulation.tracker.snapshot().quality is Quality.OK
    assert evidence() is Quality.UNKNOWN
    simulation.run(100)
    assert evidence() is Quality.OK
    # Something is wrong, but it is not clear yet
    simulation.run(40, arrives=(0.1, 0.6))
    assert simulation.tracker.snapshot().quality is Quality.OK
    assert evidence() is Quality.UNKNOWN
    simulation.run(100, arrives=(0.1, 0.6))
    assert evidence() is Quality.POOR
    while simulation.run(5).quality is Quality.POOR:
        pass
    assert evidence() is Quality.UNKNOWN
    simulation.run(60)
    assert evidence() is Quality.OK


def test_diagnose_without_host():
    """Cameras without a known host are treated as separate."""
    diagnosis = diagnose([CameraQuality("a", None, Quality.POOR)])
    assert diagnosis.cause is Cause.CAMERA_OR_NETWORK
    assert diagnosis.cameras == ("a",)
