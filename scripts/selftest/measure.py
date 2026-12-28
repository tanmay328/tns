"""Measure the TNS that runs on this PC with its real cameras. It changes nothing.

usage: npm run selftest -- --real [--seconds 60]
"""

from __future__ import annotations

import collections
import itertools
import json
import os
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import psutil
import requests
import yaml

from tns.components.storage.const import DEFAULT_TIER_PATH
from tns.const import CONFIG_PATH
from tns.helpers.go2rtc_streams import SUBSTREAM_SUFFIX
from tns.helpers.platform import find_ffprobe_binary
from tns.helpers.recording_files import INIT_FILENAMES

if TYPE_CHECKING:
    from collections.abc import Callable

HERE = os.path.dirname(os.path.abspath(__file__))
HIDDEN = {"creationflags": getattr(sp, "CREATE_NO_WINDOW", 0)}
WEB = f"http://127.0.0.1:{os.getenv('TNS_PORT', '8888')}"
GO2RTC = f"http://127.0.0.1:{os.getenv('TNS_GO2RTC_PORT', '1984')}"
PAUSE_SECONDS = 1.0
LATE_MS = 1000
# The newest pieces are still being written
UNFINISHED_SECONDS = 8


class Delays:
    """Ask again and again, and remember how long the answers took."""

    def __init__(self, seconds: float) -> None:
        self._end = time.monotonic() + seconds
        self._took: dict[str, list[float]] = collections.defaultdict(list)
        self._failed: collections.Counter[str] = collections.Counter()
        self._threads: list[threading.Thread] = []

    def watch(self, name: str, ask: Callable[[], Any], pause: float = 0.5) -> None:
        """Start to ask something in a thread of its own."""

        def run() -> None:
            while time.monotonic() < self._end:
                begin = time.perf_counter()
                try:
                    ask()
                except (requests.RequestException, OSError):
                    self._failed[name] += 1
                self._took[name].append((time.perf_counter() - begin) * 1000)
                time.sleep(pause)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self._threads.append(thread)

    def print(self) -> None:
        """Print the usual and the longest delay of each."""
        for thread in self._threads:
            thread.join()
        for name, took in self._took.items():
            took.sort()
            late = sum(value > LATE_MS for value in took)
            print(
                f"  {name:<22} usually {took[len(took) // 2]:.0f} ms, at worst "
                f"{took[-1]:.0f} ms, over a second {late} of {len(took)} times, "
                f"no answer {self._failed[name]} times"
            )


def _write_and_flush(path: str) -> None:
    with open(path, "wb") as file:
        file.write(b"0" * 1024 * 1024)
        file.flush()
        os.fsync(file.fileno())


def print_live(result: list[dict[str, Any]], seconds: float) -> None:
    """Print which tiles stood still, and when."""
    pauses = [pause[1] / 1000 for tile in result for pause in tile["pauses"]]
    share = 100 * sum(pauses) / max(seconds * len(result), 1)
    print(
        f"\nLive view, {len(result)} tiles: {len(pauses)} pauses over 1 s, together "
        f"{sum(pauses):.1f} s ({share:.1f} % of the time), at worst "
        f"{max(pauses, default=0):.1f} s"
    )
    for tile in result:
        when = " ".join(
            f"{time.strftime('%H:%M:%S', time.localtime(start / 1000))}"
            f"+{length / 1000:.1f}s"
            for start, length in tile["pauses"][:6]
        )
        print(
            f"  {tile['name'].removesuffix(SUBSTREAM_SUFFIX):<24} {tile['way']:<6} "
            f"{tile['width'] or 0:>4} px {tile['fps']:5.1f} fps, "
            f"lost {tile['lost'] if tile['lost'] is not None else '-'} {when}"
        )


def _recordings_folder() -> str:
    with open(CONFIG_PATH, encoding="utf-8") as file:
        # Only the path is needed, so passwords behind !secret may stay unknown
        loader = type("Loader", (yaml.SafeLoader,), {})
        loader.add_multi_constructor("!", lambda *_args: None)
        settings = yaml.load(file, Loader=loader) or {}  # noqa: S506
    recorder = (settings.get("storage") or {}).get("recorder") or {}
    tiers = recorder.get("tiers") or [{}]
    return os.path.join(tiers[0].get("path") or DEFAULT_TIER_PATH, "segments")


def _frame_times(path: str) -> list[float]:
    output = sp.run(
        [find_ffprobe_binary() or "ffprobe", "-v", "error", "-select_streams", "v:0"]
        + ["-show_entries", "packet=pts_time", "-of", "csv=p=0", path],
        capture_output=True,
        text=True,
        check=False,
        **HIDDEN,
    ).stdout
    times = [line.strip(",") for line in output.split()]
    return sorted(float(value) for value in times if value not in ("", "N/A"))


def print_recordings(since: float, until: float) -> None:
    """Print how complete every camera was saved, by the times of its pictures."""
    folder = _recordings_folder()
    print("\nRecordings")
    if not os.path.isdir(folder):
        print(f"  {folder} does not exist")
        return
    cameras = sorted(os.listdir(folder), key=lambda name: (len(name), name))
    for camera in cameras:
        pieces = os.path.join(folder, camera, ".chunks")
        if not os.path.isdir(pieces):
            continue
        with os.scandir(pieces) as entries:
            files = sorted(
                entry.path
                for entry in entries
                if entry.name.endswith((".mp4", ".m4s"))
                and entry.name not in INIT_FILENAMES
                and since <= entry.stat().st_mtime <= until - UNFINISHED_SECONDS
            )
        if not files:
            continue
        with ThreadPoolExecutor(6) as pool:
            read = list(pool.map(_frame_times, files))
        # TNS joins the pieces of a finished hour, also while they are read here
        all_times = [
            times
            for path, times in zip(files, read, strict=True)
            if times or os.path.exists(path)
        ]
        joined = len(files) - len(all_times)
        if joined:
            # What was joined is missing here, so only the newest pieces tell something
            newest = max(
                index
                for index, path in enumerate(files)
                if not read[index] and not os.path.exists(path)
            )
            all_times = read[newest + 1 :]
        steps: list[float] = []
        previous: float | None = None
        for times in filter(None, all_times):
            # The clock starts again with the recorder
            if previous is not None and times[0] < previous - PAUSE_SECONDS:
                previous = None
            line = [previous, *times] if previous is not None else times
            steps += [later - earlier for earlier, later in itertools.pairwise(line)]
            previous = times[-1]
        missing = [step for step in steps if step > PAUSE_SECONDS]
        shown = sum(steps)
        frames = sum(map(len, all_times))
        print(
            f"  {camera:<24} {shown:5.0f} s, {frames / max(shown, 1):4.1f} fps, "
            f"{sum(not times for times in all_times)} pieces without a picture, "
            f"{len(missing)} gaps over 1 s = {sum(missing):.1f} s"
            + (f", {joined} pieces were joined meanwhile" if joined else "")
        )


def print_load(since: tuple[float, Any, Any], used: list[float]) -> None:
    """Print what the PC had to do."""
    began, network, drive = since
    seconds = time.time() - began
    received = psutil.net_io_counters().bytes_recv - network.bytes_recv
    written = psutil.disk_io_counters().write_bytes - drive.write_bytes
    read = psutil.disk_io_counters().read_bytes - drive.read_bytes
    battery = psutil.sensors_battery()
    power = "battery" if battery and not battery.power_plugged else "mains"
    print(
        f"\nThis PC: processor {sum(used) / max(len(used), 1):.0f} % (at worst "
        f"{max(used, default=0):.0f} %), memory {psutil.virtual_memory().percent:.0f} %, "
        f"received {received * 8 / seconds / 1e6:.1f} Mbps, drive read "
        f"{read / seconds / 1e6:.1f} and written {written / seconds / 1e6:.1f} MB/s, "
        f"free {shutil.disk_usage(_recordings_folder()).free / 1024**3:.1f} GB, "
        f"power {power}"
    )


def main() -> int:
    """Measure and print."""
    seconds = 60.0
    if "--seconds" in sys.argv:
        seconds = float(sys.argv[sys.argv.index("--seconds") + 1])
    try:
        streams = requests.get(f"{GO2RTC}/api/streams", timeout=5).json()
    except requests.RequestException:
        print("TNS does not run on this PC, or its go2rtc uses another port")
        return 1
    print(f"Watching {len(streams)} streams for {seconds:.0f} s, please wait")
    began = time.time()
    load = began, psutil.net_io_counters(), psutil.disk_io_counters()
    delays = Delays(seconds + 10)
    delays.watch("web server", lambda: requests.get(f"{WEB}/", timeout=15))
    delays.watch("go2rtc", lambda: requests.get(f"{GO2RTC}/api", timeout=15))
    probe = os.path.join(tempfile.gettempdir(), "tns-selftest-drive.bin")
    delays.watch("drive, 1 MB", lambda: _write_and_flush(probe), 1)
    for address in sorted(
        {
            producer["remote_addr"]
            for stream in streams.values()
            for producer in stream.get("producers") or []
            if producer.get("remote_addr")
        }
    ):
        host, _, port = address.partition(" ")[0].rpartition(":")
        delays.watch(
            host.strip("[]"),
            lambda host=host, port=port: socket.create_connection(
                (host.strip("[]"), int(port)), 10
            ).close(),
            2,
        )
    watching = sp.Popen(
        ["node", os.path.join(HERE, "watch.mjs"), GO2RTC, str(seconds)],
        stdout=sp.PIPE,
        text=True,
        encoding="utf-8",
        **HIDDEN,
    )
    psutil.cpu_percent()
    used: list[float] = []
    answer: list[str] = []
    reader = threading.Thread(
        target=lambda: answer.append(watching.communicate()[0]), daemon=True
    )
    reader.start()
    while reader.is_alive():
        reader.join(1)
        used.append(psutil.cpu_percent())
    if watching.returncode:
        return 1
    print_live(json.loads(answer[0].splitlines()[-1]), seconds)
    print_recordings(began, time.time())
    print("\nAnswers")
    delays.print()
    print_load(load, used)
    os.unlink(probe)
    return 0


if __name__ == "__main__":
    sys.exit(main())
