"""Start a separate TNS with fake cameras and check what only shows in the whole.

It never touches the TNS that is installed: it has ports, folders, a database and a user
of its own, and removes them at the end.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import secrets
import shutil
import signal
import socket
import stat
import subprocess as sp
import sys
import tempfile
import time
from typing import TYPE_CHECKING, Any

import psutil
import requests
import yaml

if TYPE_CHECKING:
    from collections.abc import Callable

HERE = os.path.dirname(os.path.abspath(__file__))
VISERON = os.path.abspath(os.path.join(HERE, "..", "..", "viseron"))
HIDDEN = {"creationflags": getattr(sp, "CREATE_NO_WINDOW", 0)}
START_SECONDS = 120
CAMERA_SECONDS = 60
STOP_SECONDS = 60

# Windows sends Ctrl+C only within a console, so a helper joins the one of TNS
PRESS_CTRL_C = """
import ctypes, sys, time
kernel = ctypes.windll.kernel32
kernel.FreeConsole()
if not kernel.AttachConsole(int(sys.argv[1])):
    sys.exit(1)
kernel.SetConsoleCtrlHandler(None, True)
sent = kernel.GenerateConsoleCtrlEvent(0, 0)
time.sleep(1)
sys.exit(not sent)
"""


def free_ports(count: int) -> list[int]:
    """Return ports that nobody uses, all different."""
    probes = [socket.socket() for _ in range(count)]
    for probe in probes:
        probe.bind(("127.0.0.1", 0))
    ports = [probe.getsockname()[1] for probe in probes]
    for probe in probes:
        probe.close()
    return ports


def wait_for(what: Callable[[], Any], seconds: float, pause: float = 0.5) -> Any:
    """Return the first answer that counts as true, or the last one."""
    end = time.monotonic() + seconds
    while True:
        try:
            answer = what()
        except (requests.RequestException, OSError):
            answer = None
        if answer or time.monotonic() > end:
            return answer
        time.sleep(pause)


class Report:
    """Print each check and remember if one failed."""

    def __init__(self) -> None:
        self.failed: list[str] = []
        self._since = time.monotonic()

    def check(self, name: str, passed: Any, detail: Any = "") -> bool:
        """Note the result of a check."""
        now = time.monotonic()
        mark = "ok  " if passed else "FAIL"
        print(f"  {mark} {name} {detail} ({now - self._since:.1f} s)", flush=True)
        self._since = now
        if not passed:
            self.failed.append(name)
        return bool(passed)


class Rig:
    """Fake cameras and a TNS of its own in a temporary folder."""

    def __init__(self) -> None:
        self.folder = tempfile.mkdtemp(prefix="tns-selftest-")
        ports = free_ports(8)
        self.web, self.database, self.api, self.rtsp = ports[:4]
        self.webrtc, self.camera_api, self.camera_rtsp, self.nobody = ports[4:]
        self.url = f"http://127.0.0.1:{self.web}"
        self.processes: list[sp.Popen] = []
        # Of this run only, and gone with it
        self.login = {
            "username": "selftest",
            "password": f"Aa1!{secrets.token_urlsafe(16)}",
        }

    def path(self, *names: str) -> str:
        """Return a path in the folder of this run."""
        return os.path.join(self.folder, *names)

    def start(self, name: str, command: list[str], **options: Any) -> sp.Popen:
        """Start a program and write what it says to a file."""
        with open(self.path(f"{name}.log"), "wb") as log:
            process = sp.Popen(
                command, stdin=sp.DEVNULL, stdout=log, stderr=log, **HIDDEN, **options
            )
        self.processes.append(process)
        return process

    def start_cameras(self) -> None:
        """Start a fake recorder: two channels with a main and a sub stream."""
        import cv2  # noqa: PLC0415

        from tns.components.detr.runtime import test_picture  # noqa: PLC0415
        from tns.components.go2rtc import find_go2rtc_binary  # noqa: PLC0415
        from tns.helpers.platform import find_ffmpeg_binary  # noqa: PLC0415

        go2rtc, ffmpeg = find_go2rtc_binary(), find_ffmpeg_binary()
        if not go2rtc or not ffmpeg:
            sys.exit("The self-test needs go2rtc and FFmpeg, like TNS itself")
        self.go2rtc = go2rtc
        streams = ("ch1", "ch1_sub", "ch2", "ch2_sub")
        with open(self.path("cameras.yaml"), "w", encoding="utf-8") as file:
            yaml.safe_dump(
                {
                    "api": {"listen": f"127.0.0.1:{self.camera_api}"},
                    "rtsp": {"listen": f"127.0.0.1:{self.camera_rtsp}"},
                    "webrtc": {"listen": ""},
                    "srtp": {"listen": ""},
                    "streams": dict.fromkeys(streams, ""),
                },
                file,
            )
        self.start("cameras", [go2rtc, "-config", self.path("cameras.yaml")])
        address = f"rtsp://127.0.0.1:{self.camera_rtsp}"
        wait_for(
            lambda: requests.get(f"http://127.0.0.1:{self.camera_api}/api", timeout=2),
            15,
        )
        sign = self.path("sign.png")
        cv2.imwrite(sign, test_picture()[:, :, ::-1])
        send = ["-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency"]
        send += ["-pix_fmt", "yuv420p", "-g", "25"]
        for size, names in (("1280x720", streams[::2]), ("640x360", streams[1::2])):
            outputs = "|".join(
                f"[f=rtsp:rtsp_transport=tcp]{address}/{name}" for name in names
            )
            source = ["-re", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=25"]
            source += ["-loop", "1", "-framerate", "25", "-i", sign]
            # Something moves around it, and the AI has to find it
            height = int(size.split("x")[1]) * 8 // 9
            layers = f"[1:v]scale=-2:{height}[s];[0:v][s]overlay=(W-w)/2:(H-h)/2[v]"
            source += ["-filter_complex", layers]
            self.start(
                f"picture-{size}",
                [ffmpeg, "-v", "error", *source, *send, "-b:v", "1M", "-map", "[v]"]
                + ["-flags", "+global_header", "-f", "tee", outputs],
            )

    def start_tns(self) -> None:
        """Start TNS without any settings, as after an installation."""
        folders = {}
        for name in ("config", "data", "temp"):
            folders[f"TNS_{name.upper()}_DIR"] = self.path(name)
            os.makedirs(self.path(name), exist_ok=True)
        environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("TNS_") and key != "POSTGRES_DATABASE_URL"
        }
        environment |= folders | {
            "TNS_PORT": str(self.web),
            "TNS_PG_PORT": str(self.database),
            "TNS_GO2RTC_PORT": str(self.api),
            "TNS_GO2RTC_RTSP_PORT": str(self.rtsp),
            "TNS_GO2RTC_BIN": self.go2rtc,
            # The AI must not need the internet, so nothing outside can be reached
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
            "NO_PROXY": "127.0.0.1,localhost",
            "TNS_NO_SUPERVISOR": "1",
            "TNS_INSTANCE_NAME": "selftest",
        }
        # A folder with the FFmpeg of the installer, see scripts/fetch_ffmpeg.py
        if folder := os.getenv("SELFTEST_FFMPEG"):
            for program in ("ffmpeg", "ffprobe"):
                path = shutil.which(program, path=folder)
                environment[f"TNS_{program.upper()}_PATH"] = path or sys.exit(
                    f"There is no {program} in {folder}"
                )
        from tns.helpers.ai_models import MODELS, find_model  # noqa: PLC0415

        if model := find_model(MODELS[0]):
            environment["TNS_MODELS_DIR"] = os.path.dirname(os.path.dirname(model))
        settings = self.path("config", "config.yaml")
        if not os.path.isfile(settings):
            with open(settings, "w", encoding="utf-8") as file:
                yaml.safe_dump(
                    {"go2rtc": {"webrtc": {"listen": f"127.0.0.1:{self.webrtc}"}}}, file
                )
        if sys.platform == "win32":
            # A shell may have switched Ctrl+C off, and programs inherit that
            ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
        self.tns = self.start(
            "tns", [sys.executable, "-m", "tns"], cwd=VISERON, env=environment
        )

    def press_ctrl_c(self) -> bool:
        """Stop TNS the way a person does, and return if it ended by itself."""
        if sys.platform == "win32":
            command = [sys.executable, "-c", PRESS_CTRL_C, str(self.tns.pid)]
            sp.run(command, check=True, timeout=30, **HIDDEN)
        else:
            self.tns.send_signal(signal.SIGINT)
        try:
            return self.tns.wait(STOP_SECONDS) == 0
        except sp.TimeoutExpired:
            return False

    def database_lock(self) -> str:
        """Return the file that is there while the database runs."""
        return self.path("config", "postgresql", "postmaster.pid")

    def database_log(self) -> str:
        """Return what the database wrote so far."""
        with open(
            self.path("config", "postgres.log"), encoding="utf-8", errors="replace"
        ) as file:
            return file.read()

    def programs(self) -> list[psutil.Process]:
        """Return everything that belongs to this run, also what lost its parent."""
        found = []
        for process in psutil.process_iter(["cmdline"]):
            if process.pid == os.getpid():
                continue
            if self.folder in " ".join(process.info["cmdline"] or []).replace(
                "/", os.sep
            ):
                found.append(process)
        return found

    def stop(self) -> None:
        """End everything and remove the folder."""
        victims = {process.pid: process for process in self.programs()}
        for started in self.processes:
            try:
                root = psutil.Process(started.pid)
                for process in (root, *root.children(recursive=True)):
                    victims[process.pid] = process
            except psutil.NoSuchProcess:
                continue
        for process in victims.values():
            try:
                process.kill()
            except psutil.NoSuchProcess:
                continue
        psutil.wait_procs(list(victims.values()), 10)
        # The cache of the AI is read-only, and Windows does not delete such files
        for folder, _folders, names in os.walk(self.folder):
            for name in names:
                try:
                    os.chmod(os.path.join(folder, name), stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    continue
        shutil.rmtree(self.folder, ignore_errors=True)


class Client:
    """A signed-in user."""

    def __init__(self, url: str, token: str = "") -> None:
        self.url = url
        self.token = token
        self.session = requests.Session()
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"
        else:
            # Tokens of programs are refused in requests that come from a browser
            self.session.headers["X-Requested-With"] = "XMLHttpRequest"

    def ask(self, method: str, path: str, **options: Any) -> requests.Response:
        """Send a request to the API."""
        options.setdefault("timeout", 60)
        return self.session.request(method, f"{self.url}/api/v1{path}", **options)

    def get(self, path: str, **parameters: Any) -> Any:
        """Return the answer of a request that has to work."""
        response = self.ask("GET", path, params=parameters)
        response.raise_for_status()
        return response.json()


def sign_in(url: str, path: str, person: dict[str, Any]) -> Client:
    """Sign in like a browser, and return a client with a token like a program."""
    browser = Client(url)
    answer = browser.ask("POST", path, json={"client_id": f"{url}/", **person})
    answer.raise_for_status()
    tokens = answer.json()
    browser.session.headers.update(
        {
            "Authorization": f"Bearer {tokens['header']}.{tokens['payload']}",
            "X-XSRFToken": browser.session.cookies.get("_xsrf") or "",
        }
    )
    created = browser.ask("POST", "/profile/access_tokens", json={"name": "selftest"})
    created.raise_for_status()
    return Client(url, created.json()["token"])


def check_first_start(rig: Rig, report: Report) -> Client:
    """A clean installation asks for the first user and gives nothing away."""
    guest = Client(rig.url)
    state = wait_for(lambda: guest.get("/auth/enabled"), START_SECONDS)
    report.check("TNS starts without any settings", state)
    if not state:
        sys.exit("TNS did not start, the rest makes no sense")
    report.check("asks for the first user", not state["onboarding_complete"])
    codes = {
        path: guest.ask("GET", path).status_code
        for path in ("/cameras", "/config", "/recording/settings", "/auth/users")
    }
    report.check("nothing without signing in", set(codes.values()) == {401}, codes)
    with open(rig.path("config", "config.yaml"), encoding="utf-8") as file:
        settings = file.read().strip()
    outside = [
        path
        for path in ("/files/%2e%2e/config/config.yaml", "/files/config.yaml")
        if settings in requests.get(f"{rig.url}{path}", timeout=10).text
    ]
    report.check("settings can not be read as files", not outside, outside or "")
    person = {"name": "Self Test", **rig.login}
    admin = sign_in(rig.url, "/onboarding", person)
    report.check("the first user is there", admin.get("/cameras") == {})
    second = {"client_id": f"{rig.url}/", **person, "username": "second"}
    again = guest.ask("POST", "/onboarding", json=second)
    report.check("only once", again.status_code == 403, again.status_code)
    return admin


def check_stop(rig: Rig, report: Report, cameras: str) -> None:
    """Ctrl+C closes the database in order, and the next start has no repair to do."""
    before = len(rig.database_log())
    started = time.monotonic()
    ended = rig.press_ctrl_c()
    seconds = time.monotonic() - started
    report.check(f"Ctrl+C ends TNS with {cameras}", ended, f"in {seconds:.1f} s")
    closed = "database system is shut down" in rig.database_log()[before:]
    report.check("the database is closed in order", closed)
    left = wait_for(lambda: not os.path.isfile(rig.database_lock()), 2)
    report.check("and left no lock behind", left)
    before = len(rig.database_log())
    rig.start_tns()
    guest = Client(rig.url)
    report.check(
        "TNS starts again", wait_for(lambda: guest.get("/auth/enabled"), START_SECONDS)
    )
    log = rig.database_log()[before:]
    clean = "was shut down at" in log and "not properly shut down" not in log
    report.check("without a repair of the database", clean)


def check_cameras(rig: Rig, admin: Client, report: Report) -> None:
    """Cameras are added while TNS runs, and one that is dead harms nobody."""
    recorder = {
        "nvr_name": "Site",
        "host": "127.0.0.1",
        "port": rig.camera_rtsp,
        "path_template": "/ch{ch}",
        "substream_path_template": "/ch{ch}_sub",
        "use_substream": True,
        "channels": [{"channel": 1}, {"channel": 2}],
        "continuous_recording": True,
        "enable_onvif": False,
    }
    added = admin.ask("POST", "/nvr/bulk", json=recorder)
    report.check("two channels are added", added.status_code == 201, added.status_code)
    dead = {
        "identifier": "dead",
        "name": "Dead",
        "host": "127.0.0.1",
        "port": rig.nobody,
        "path": "/nothing",
        "continuous_recording": True,
        "enable_onvif": False,
    }
    added = admin.ask("POST", "/cameras", json=dead)
    report.check("and one that is off", added.status_code < 400, added.status_code)

    def pieces() -> dict[str, int]:
        found = {}
        for camera in ("site_ch1", "site_ch2", "dead"):
            folder = rig.path("data", "segments", camera, ".chunks")
            found[camera] = (
                sum(name.endswith(".mp4") for name in os.listdir(folder))
                if os.path.isdir(folder)
                else 0
            )
        return found

    enough = wait_for(
        lambda: min(pieces()["site_ch1"], pieces()["site_ch2"]) >= 6, CAMERA_SECONDS
    )
    report.check("both record at once, without a restart", enough, pieces())
    report.check("nothing is made up for the dead one", not pieces()["dead"])
    # The first time, it looks for graphics chips
    admin.get("/system/health")
    quick = time.monotonic()
    admin.get("/system/health")
    report.check("TNS still answers quickly", time.monotonic() - quick < 3)


def check_ai(rig: Rig, admin: Client, report: Report) -> None:
    """A free AI model finds something, without YOLO and without the internet."""
    offered = admin.get("/recording/ai/models")
    names = {model["id"]: model for model in offered["models"]}
    locked = [name for name, model in names.items() if model["locked"]]
    report.check("four free AI models, YOLO is locked", locked == ["yolov8n.pt"])
    if not names["dfine_nano"]["installed"]:
        report.check(
            "the files of the AI models are there",
            False,
            "run python scripts/fetch_ai_models.py",
        )
        return
    wanted = {
        "yolo": {
            "enabled": True,
            "model_path": "dfine_nano",
            "fps": 5,
            "scan_on_motion_only": False,
            "labels": [{"label": "stop sign", "confidence": 0.5, "store": True}],
        }
    }
    other = {"yolo": {**wanted["yolo"], "model_path": "yolov8s.pt"}}
    refused = admin.ask("PUT", "/recording/cameras/site_ch2", json=other)
    report.check("YOLO is refused", refused.status_code == 400, refused.status_code)
    saved = admin.ask("PUT", "/recording/cameras/site_ch2", json=wanted)
    report.check("AI is switched on for one camera", saved.ok, saved.status_code)
    folder = rig.path("data", "snapshots", "object_detector", "site_ch2")
    found = wait_for(
        lambda: [
            name
            for name in (os.listdir(folder) if os.path.isdir(folder) else [])
            if name.endswith(".jpg") and "latest" not in name
        ],
        90,
    )
    status = admin.get("/recording/yolo/status")
    detail = f"on {status.get('device')}, {len(found or [])} pictures"
    report.check("it finds the stop sign in the picture", found, detail)
    loaded = {
        os.path.basename(library.path).lower()
        for process in rig.programs()
        for library in _libraries(process)
    }
    report.check(
        "nothing of YOLO is loaded", not [n for n in loaded if n.startswith("torch")]
    )


def _libraries(process: psutil.Process) -> list[Any]:
    try:
        return process.memory_maps() if "python" in process.name().lower() else []
    except psutil.Error:
        return []


def check_download(rig: Rig, admin: Client, report: Report) -> None:
    """A download is a video of the wanted length."""
    from tns.helpers.platform import find_ffprobe_binary  # noqa: PLC0415

    end = int(time.time()) - 12
    answer = admin.ask(
        "GET",
        "/recordings/continuous/site_ch1/download",
        params={"start_timestamp": end - 15, "end_timestamp": end},
    )
    target = rig.path("download.mp4")
    with open(target, "wb") as file:
        file.write(answer.content)
    length = sp.run(
        [find_ffprobe_binary() or "ffprobe", "-v", "error", "-show_entries"]
        + ["format=duration", "-of", "csv=p=0", target],
        capture_output=True,
        text=True,
        check=False,
        **HIDDEN,
    ).stdout.strip()
    seconds = float(length) if length.replace(".", "", 1).isdigit() else 0
    report.check("a download of 15 s", 10 <= seconds <= 26, f"has {seconds:.1f} s")


def check_roles(rig: Rig, admin: Client, report: Report) -> None:
    """Somebody who may only watch can do nothing else."""
    viewer = {"name": "Viewer", "username": "viewer", "role": "read"}
    viewer["password"] = f"Bb2!{secrets.token_urlsafe(16)}"
    extra = {"assigned_cameras": ["site_ch1"], "permission_overrides": None}
    admin.ask("POST", "/auth/create", json={**viewer, **extra}).raise_for_status()
    login = {key: viewer[key] for key in ("username", "password")}
    watcher = sign_in(rig.url, "/auth/login", login)
    seen = list(watcher.get("/cameras"))
    report.check("a viewer sees the assigned camera only", seen == ["site_ch1"], seen)
    codes = {
        f"{method} {path}": watcher.ask(method, path).status_code
        for method, path in (
            ("GET", "/config"),
            ("GET", "/auth/users"),
            ("GET", "/recordings/continuous"),
            ("GET", "/recording/settings"),
            ("POST", "/camera/site_ch1/snapshot/save"),
            ("DELETE", "/cameras/remove?identifiers=site_ch1"),
        )
    }
    report.check("and may do nothing else", set(codes.values()) == {403}, codes)


def check_browser(rig: Rig, admin: Client, report: Report) -> None:
    """The main pages open without errors, also after a refresh, and live view plays."""
    result = sp.run(
        ["node", os.path.join(HERE, "browser.mjs"), rig.url],
        env={
            **os.environ,
            "SELFTEST_LOGIN": json.dumps(rig.login),
            "SELFTEST_TOKEN": admin.token,
            "SELFTEST_DATA": rig.path("data"),
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        check=False,
        **HIDDEN,
    )
    lines = [line for line in result.stdout.splitlines() if line[:3] in ("ok ", "no ")]
    for line in lines:
        report.check(line[3:], line.startswith("ok "))
    if result.returncode or not lines:
        report.check("the browser", False, result.stderr[-500:])


def check_restart_button(rig: Rig, report: Report) -> None:
    """The button on the health page ends TNS in order and asks for a new start."""
    from tns.const import RESTART_EXIT_CODE  # noqa: PLC0415

    before = len(rig.database_log())
    pressed = sp.run(
        ["node", os.path.join(HERE, "restart.mjs"), rig.url],
        env={**os.environ, "SELFTEST_LOGIN": json.dumps(rig.login)},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
        check=False,
        **HIDDEN,
    )
    code = None
    with contextlib.suppress(sp.TimeoutExpired):
        code = rig.tns.wait(STOP_SECONDS if not pressed.returncode else 1)
    report.check(
        "the button restarts TNS",
        code == RESTART_EXIT_CODE,
        pressed.stderr[-300:] or f"exit code {code}",
    )
    closed = "database system is shut down" in rig.database_log()[before:]
    report.check("and closes the database in order", closed)


def check_recording_again(rig: Rig, admin: Client, report: Report) -> None:
    """The cameras are still there after a restart, and record again."""
    cameras = wait_for(lambda: admin.get("/cameras"), START_SECONDS)
    report.check("the cameras are still there", "site_ch1" in (cameras or {}))
    folder = rig.path("data", "segments", "site_ch1", ".chunks")
    before = set(os.listdir(folder))
    new = wait_for(lambda: set(os.listdir(folder)) - before, CAMERA_SECONDS)
    report.check("and record again", new)


def check_removal(rig: Rig, admin: Client, report: Report) -> None:
    """A removed camera leaves nothing running, and the others go on."""
    removed = admin.ask("DELETE", "/cameras/remove?identifiers=site_ch2,dead")
    report.check("two cameras are removed", removed.ok, removed.status_code)

    def programs_of(camera: str) -> int:
        return sum(
            camera in " ".join(process.cmdline())
            for process in rig.programs()
            if process.is_running()
        )

    gone = wait_for(lambda: programs_of("site_ch2") == 0, 30)
    report.check("nothing of them runs on", gone, programs_of("site_ch2"))
    folder = rig.path("data", "segments", "site_ch1", ".chunks")
    before = len(os.listdir(folder))
    more = wait_for(lambda: len(os.listdir(folder)) > before + 1, 20)
    report.check("the other camera goes on recording", more)


def main() -> int:
    """Run all checks and return the exit code."""
    rig, report = Rig(), Report()
    keep = "--keep" in sys.argv
    print(f"Self-test in {rig.folder}", flush=True)
    try:
        rig.start_cameras()
        rig.start_tns()
        admin = check_first_start(rig, report)
        check_stop(rig, report, "no camera")
        check_cameras(rig, admin, report)
        check_ai(rig, admin, report)
        check_download(rig, admin, report)
        check_roles(rig, admin, report)
        if shutil.which("node"):
            check_browser(rig, admin, report)
        check_stop(rig, report, "three cameras")
        check_recording_again(rig, admin, report)
        check_removal(rig, admin, report)
        check_stop(rig, report, "one camera")
        if shutil.which("node"):
            check_restart_button(rig, report)
        if report.failed:
            log = rig.path("config", "tns.log")
            if os.path.isfile(log):
                with open(log, encoding="utf-8", errors="replace") as file:
                    lines = [x for x in file if "[ERROR" in x or "Traceback" in x]
                print("".join(lines[-12:]))
    finally:
        if keep:
            print(f"Still running: {rig.url} in {rig.folder}")
        else:
            rig.stop()
    print(
        f"{len(report.failed)} checks failed: {', '.join(report.failed)}"
        if report.failed
        else "All checks passed"
    )
    return bool(report.failed)


if __name__ == "__main__":
    sys.exit(main())
