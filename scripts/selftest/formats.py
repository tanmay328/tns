"""Record fake cameras of every video format, one of which changes it on the way.

SELFTEST_FFMPEG can name a folder with the FFmpeg that TNS shall use. The cameras are
played by the FFmpeg of this PC, because the one of the installer can not make H.265.
"""

from __future__ import annotations

import datetime
import hashlib
import io
import itertools
import json
import os
import re
import shutil
import subprocess as sp
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import requests
import yaml
from selftest import (
    HERE,
    HIDDEN,
    Client,
    Report,
    Rig,
    check_first_start,
    free_ports,
    wait_for,
)

FPS = 10
# What a camera sends, with which sound, and what has to be recorded
CAMERAS = {
    "h264": (["-c:v", "libx264", "-preset", "ultrafast", "-bf", "0"], "aac", "h264"),
    # Cameras do not use pictures that need a later one
    "h265": (["-c:v", "libx265", "-preset", "ultrafast", "-bf", "0"], None, "hevc"),
    "mjpeg": (["-c:v", "mjpeg", "-q:v", "5", "-huffman", "0"], None, "h264"),
    "mpeg4": (["-c:v", "mpeg4", "-q:v", "5"], "pcm_mulaw", "h264"),
    "av1": (["-c:v", "libsvtav1", "-preset", "12"], None, "av1"),
}
CHANGER = "changer"
ALL = [*CAMERAS, CHANGER]
FILE_TYPES = ("mp4", "mkv", "ts", "avi")


class FormatRig(Rig):
    """One camera for each format, and one that starts with H.264."""

    def __init__(self) -> None:
        super().__init__()
        [self.mpeg4_port] = free_ports(1)

    def start_cameras(self) -> None:
        """Start a server for the cameras, and the cameras."""
        from tns.components.go2rtc import find_go2rtc_binary  # noqa: PLC0415

        self.go2rtc = find_go2rtc_binary() or sys.exit("go2rtc is missing")
        listen = {
            "api": {"listen": f"127.0.0.1:{self.camera_api}"},
            "rtsp": {"listen": f"127.0.0.1:{self.camera_rtsp}"},
            "webrtc": {"listen": ""},
            "srtp": {"listen": ""},
        }
        with open(self.path("cameras.yaml"), "w", encoding="utf-8") as file:
            yaml.safe_dump({**listen, "streams": dict.fromkeys(ALL, "")}, file)
        self.start("cameras", [self.go2rtc, "-config", self.path("cameras.yaml")])
        address = f"http://127.0.0.1:{self.camera_api}/api"
        wait_for(lambda: requests.get(address, timeout=2), 15)
        for name in CAMERAS:
            self.play(name, name)
        self.changer = self.play(CHANGER, "h264")

    def play(self, camera: str, video: str, fps: int = FPS) -> sp.Popen:
        """Let a camera send a format."""
        encoder, sound, _recorded = CAMERAS[video]
        if video == "mpeg4":
            # go2rtc, which plays the other cameras, does not know this format
            server = os.path.join(HERE, "rtsp_camera.py")
            inputs = ["-re", "-f", "lavfi", "-i", f"testsrc2=s=640x360:r={FPS}"]
            inputs += ["-re", "-f", "lavfi", "-i", "sine=sample_rate=8000"]
            codecs = [*encoder, "-g", str(2 * FPS), "-flags", "+global_header"]
            return self.start(
                f"{camera}-{video}",
                [sys.executable, server, str(self.mpeg4_port), self.folder, *inputs]
                + ["--", *codecs, "-c:a", str(sound)],
            )
        command = ["ffmpeg", "-v", "error", "-re", "-f", "lavfi"]
        command += ["-i", f"testsrc2=s=640x360:r={fps}"]
        if sound:
            command += ["-f", "lavfi", "-i", "sine=sample_rate=8000", "-c:a", sound]
        else:
            command += ["-an"]
        command += [*encoder, "-pix_fmt", "yuvj420p" if video == "mjpeg" else "yuv420p"]
        command += ["-g", str(2 * fps), "-strict", "experimental", "-f", "rtsp"]
        command += ["-rtsp_transport", "tcp"]
        return self.start(
            f"{camera}-{video}",
            [*command, f"rtsp://127.0.0.1:{self.camera_rtsp}/{camera}"],
        )

    def pieces(self, camera: str) -> list[str]:
        """Return the saved pieces, the oldest first."""
        folder = self.path("data", "segments", camera, ".chunks")
        names = os.listdir(folder) if os.path.isdir(folder) else []
        return [
            os.path.join(folder, name)
            for name in sorted(names)
            if re.fullmatch(r"\d+_\d+.*\.mp4|\d{10,}.*\.mp4", name)
        ]


def begin_of(piece: str) -> float:
    """Return when a piece begins, by its name. Windows has no seconds since 1970."""
    name = os.path.basename(piece).split("_")[0]
    if len(name) == len("YYYYmmddHHMMSS"):
        return datetime.datetime.strptime(name, "%Y%m%d%H%M%S").timestamp()
    return float(name)


def ask_ffprobe(path: str, entries: str, *more: str) -> str:
    """Return what FFprobe says about a file."""
    return sp.run(
        ["ffprobe", "-v", "error", *more, "-show_entries", entries, "-of", "json"]
        + [path],
        capture_output=True,
        text=True,
        check=False,
        **HIDDEN,
    ).stdout


def codecs_of(path: str) -> list[str]:
    """Return the codecs in a file, the picture first."""
    found = json.loads(ask_ffprobe(path, "stream=codec_name,codec_type") or "{}")
    streams = found.get("streams", [])
    streams.sort(key=lambda stream: stream["codec_type"] != "video")
    return [stream["codec_name"] for stream in streams]


def frames_of(path: str) -> int:
    """Decode a whole file, and return how many pictures are in it."""
    found = ask_ffprobe(
        path, "stream=nb_read_frames", "-select_streams", "v:0", "-count_frames"
    )
    streams = json.loads(found or "{}").get("streams") or [{}]
    return int(streams[0].get("nb_read_frames", 0))


def check_recordings(rig: FormatRig, admin: Client, report: Report) -> None:
    """Every camera is recorded, and in the right format."""

    def add(name: str) -> int:
        camera = {
            "identifier": name,
            "name": name,
            "host": "127.0.0.1",
            "port": rig.mpeg4_port if name == "mpeg4" else rig.camera_rtsp,
            "path": f"/{name}",
            "continuous_recording": True,
            "enable_onvif": False,
        }
        return admin.ask("POST", "/cameras", json=camera).status_code

    codes = {name: add(name) for name in ALL}
    report.check("cameras are added", max(codes.values()) < 400, codes)
    wait_for(lambda: all(len(rig.pieces(name)) >= 4 for name in ALL), 75)
    for name in ALL:
        pieces = rig.pieces(name)
        expected = CAMERAS.get(name, CAMERAS["h264"])[2]
        found = codecs_of(pieces[-1]) if pieces else []
        frames = frames_of(pieces[-1]) if pieces else 0
        # Pieces end at a keyframe, and the cameras send one every 2 seconds
        good = found[:1] == [expected] and 3 * FPS <= frames <= 8 * FPS
        report.check(f"{name} is recorded", good, f"{found}, {frames} pictures")


def change_format(rig: FormatRig) -> tuple[float, int]:
    """Set a camera from H.264 to MJPEG, return when, and how much it had recorded."""
    rig.changer.kill()
    rig.changer.wait()
    # Chips are picky about parts with different rates in one file
    rig.play(CHANGER, "mjpeg", FPS // 2)
    return time.time(), len(rig.pieces(CHANGER))


def check_change(
    rig: FormatRig, report: Report, changed_at: float, before: int
) -> tuple[float, float]:
    """The recorder notices the new format, and no other camera does."""

    def goes_on() -> bool:
        pieces = rig.pieces(CHANGER)
        return len(pieces) >= before + 4 and codecs_of(pieces[-1])[:1] == ["h264"]

    good = wait_for(goes_on, 75, 2)
    pieces = rig.pieces(CHANGER)
    kinds = [codecs_of(piece)[:1] for piece in pieces]
    names = [kind[0] if kind else "?" for kind, _same in itertools.groupby(kinds)]
    took = f"after {time.time() - changed_at:.0f} s, {names}"
    report.check("another format is converted soon", good, took)
    for name in CAMERAS:
        pieces = rig.pieces(name)
        # The names have full seconds
        passed = begin_of(pieces[-1]) - begin_of(pieces[0]) if pieces else 0
        with ThreadPoolExecutor(3) as pool:
            recorded = sum(pool.map(frames_of, pieces[:-1])) / FPS
        good = passed > 30 and abs(passed - recorded) <= 2.5
        report.check(f"{name} loses nothing", good, f"{recorded:.0f} of {passed:.0f} s")
    return changed_at - 12, time.time() - 12


def _download(admin: Client, camera: str, start: float, end: float, **more: Any) -> Any:
    return admin.ask(
        "GET",
        f"/recordings/continuous/{camera}/download",
        params={"start_timestamp": int(start), "end_timestamp": int(end), **more},
    )


def check_downloads(rig: FormatRig, admin: Client, report: Report) -> None:
    """Every camera, as recorded and in H.264, in every type of file."""
    end = time.time() - 12
    asked = {"start_timestamp": int(end - 12), "end_timestamp": int(end)}
    impossible = {
        name: admin.get(f"/recordings/continuous/{name}/formats", **asked)[
            "not_original"
        ]
        for name in CAMERAS
    }
    right = {"h264": [], "h265": ["avi"], "mjpeg": [], "mpeg4": [], "av1": ["ts", "avi"]}
    report.check("TNS says what can not hold it", impossible == right, impossible)

    def one(job: tuple[str, str, str]) -> str | None:
        name, wanted, file_type = job
        answer = _download(
            admin, name, end - 12, end, format=wanted, container=file_type
        )
        if wanted == "copy" and file_type in impossible[name]:
            return None if answer.status_code == 400 else f"{job} was not refused"
        if answer.status_code != 200:
            return f"{job}: {answer.status_code} {answer.text[:200]}"
        path = rig.path(f"{name}-{wanted}.{file_type}")
        with open(path, "wb") as file:
            file.write(answer.content)
        found, pictures = codecs_of(path), frames_of(path)
        codec = "h264" if wanted == "mp4" else CAMERAS[name][2]
        if found[:1] != [codec] or not 9 * FPS <= pictures <= 22 * FPS:
            return f"{job}: {found}, {pictures} pictures"
        if len(found) != (2 if CAMERAS[name][1] else 1):
            return f"{job}: sound {found}"
        return None

    jobs = list(itertools.product(CAMERAS, ("copy", "mp4"), FILE_TYPES))
    with ThreadPoolExecutor(3) as pool:
        wrong = [problem for problem in pool.map(one, jobs) if problem]
    report.check(f"{len(jobs)} kinds of downloads", not wrong, wrong or "")
    codes = {
        gone: _download(admin, "h264", end - 12, end, format=gone).status_code
        for gone in ("h265", "h265_plus")
    }
    report.check("no H.265 on request", set(codes.values()) == {400}, codes)


def check_mixed_download(
    rig: FormatRig, admin: Client, report: Report, start: float, end: float
) -> None:
    """The time in which a camera changed its format."""
    from tnsv import parse_header  # noqa: PLC0415

    asked = {"start_timestamp": int(start), "end_timestamp": int(end)}
    parts = admin.get(f"/recordings/continuous/{CHANGER}/formats", **asked)["parts"]
    answer = _download(admin, CHANGER, start, end, proof=True)
    with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
        videos = [name for name in archive.namelist() if name.endswith(".mp4")]
        proof = json.loads(archive.read("proof.json"))["proof"]
        listed = proof.get("videos") or [proof["video"]]
        same = [
            hashlib.sha256(archive.read(video["name"])).hexdigest() == video["sha256"]
            for video in listed
        ]
        archive.extractall(rig.path("mixed"))
    pictures = [frames_of(rig.path("mixed", name)) for name in videos]
    good = len(videos) == len(parts) == len(listed) > 1 and all(same) and all(pictures)
    report.check("the original comes in parts, with proof", good, pictures)

    plain = _download(admin, CHANGER, start, end)
    with zipfile.ZipFile(io.BytesIO(plain.content)) as archive:
        report.check("and without", len(archive.namelist()) == len(parts))
    whole = _download(admin, CHANGER, start, end, format="mp4")
    path = rig.path("whole.mp4")
    with open(path, "wb") as file:
        file.write(whole.content)
    found, all_pictures = frames_of(path), sum(pictures)
    good = found >= all_pictures * 0.9 and codecs_of(path)[:1] == ["h264"]
    detail = f"{whole.status_code}, {found} of {all_pictures} pictures"
    report.check("H.264 is one file", good, detail)

    body = {**asked, "include_player": False}
    exported = admin.ask(
        "POST", f"/recordings/continuous/{CHANGER}/export", json=body
    ).content
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        headers = [parse_header(archive.read(name)) for name in archive.namelist()]
    signed = len(headers) == len(parts) and all(x.signature_ok for x in headers)
    report.check("TNS Video has every part", signed, len(headers))


def make_them_old(rig: FormatRig) -> str:
    """Move two cameras into the last hour, because a running one can not be opened.

    Returns the day of that hour, as the pages name it.
    """
    import psycopg2  # noqa: PLC0415

    now = datetime.datetime.now().astimezone()
    wanted = now.replace(minute=30, second=0) - datetime.timedelta(hours=1)
    connection = psycopg2.connect(
        host="127.0.0.1", port=rig.database, user="postgres", dbname="tns"
    )
    with connection, connection.cursor() as cursor:
        for camera in ("h265", CHANGER):
            cursor.execute(
                "UPDATE files SET orig_ctime = orig_ctime - ((SELECT max(orig_ctime)"
                " FROM files WHERE camera_identifier = %(camera)s"
                " AND subcategory = 'segments') - %(wanted)s)"
                " WHERE camera_identifier = %(camera)s AND subcategory = 'segments'",
                {
                    "camera": camera,
                    "wanted": wanted.astimezone(datetime.timezone.utc).replace(
                        tzinfo=None
                    ),
                },
            )
    connection.close()
    return wanted.date().isoformat()


def check_menu(rig: FormatRig, report: Report) -> None:
    """Somebody opens the menu, chooses, and gets what the menu promised."""
    folder = rig.path("saved")
    os.makedirs(folder)
    result = sp.run(
        ["node", os.path.join(HERE, "downloads.mjs"), rig.url, folder]
        + [make_them_old(rig)],
        env={**os.environ, "SELFTEST_LOGIN": json.dumps(rig.login)},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=240,
        check=False,
        **HIDDEN,
    )
    for line in result.stdout.splitlines():
        if line[:3] in ("ok ", "no "):
            report.check(line[3:], line.startswith("ok "))
        elif line.startswith("file "):
            _file, codec, path = line.split(" ", 2)
            good = codecs_of(path)[:1] == [codec] and frames_of(path) > 5 * FPS
            report.check(f"saved {os.path.basename(path)}", good, codec)
    if result.returncode:
        report.check("the browser", False, result.stderr[-1500:])


def main() -> int:
    """Run all checks and return the exit code."""
    rig, report = FormatRig(), Report()
    print(f"Self-test of the formats in {rig.folder}", flush=True)
    try:
        rig.start_cameras()
        rig.start_tns()
        admin = check_first_start(rig, report)
        check_recordings(rig, admin, report)
        changed = change_format(rig)
        check_downloads(rig, admin, report)
        start, end = check_change(rig, report, *changed)
        check_mixed_download(rig, admin, report, start, end)
        if shutil.which("node"):
            check_menu(rig, report)
        with open(rig.path("config", "tns.log"), encoding="utf-8") as file:
            lines = [line.rstrip() for line in file]
        for line in lines:
            if "can be converted with" in line or "another format now" in line:
                print("   ", line)
        if report.failed:
            bad = ("[ERROR", "[WARNING", "Traceback")
            print("\n".join([x for x in lines if any(b in x for b in bad)][-40:]))
    finally:
        if "--keep" in sys.argv:
            print(f"Still running: {rig.url} in {rig.folder}")
        else:
            rig.stop()
    print(f"{len(report.failed)} checks failed" if report.failed else "All checks passed")
    return bool(report.failed)


if __name__ == "__main__":
    sys.exit(main())
