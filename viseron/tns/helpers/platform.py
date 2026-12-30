"""Cross-platform OS path, container, and process helpers."""

from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
import signal
import sys
import tempfile
import threading

import psutil

LOGGER = logging.getLogger(__name__)

_WINDOWS_INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*]')
_WINDOWS_JOB_HANDLE: int | None = None


def is_windows() -> bool:
    """Return True if running on Windows."""
    return sys.platform == "win32"


def is_container() -> bool:
    """Return True if running inside a Docker/container environment."""
    if os.path.exists("/.dockerenv"):
        return True
    return os.getenv("TNS_DOCKER", "").strip().lower() in ("1", "true", "yes")


def _dir_from_env(name: str) -> str | None:
    """Return the folder an environment variable names, None if it is not set.

    FFmpeg and the database compare paths as text, so both kinds of slashes that
    Windows accepts must become one.
    """
    value = os.getenv(name, "").strip()
    return os.path.normpath(value) if value else None


def get_default_config_dir() -> str:
    """Return the configuration directory for TNS."""
    if env_dir := _dir_from_env("TNS_CONFIG_DIR"):
        return env_dir

    if is_container():
        return "/config"

    if is_windows():
        local_app_data = os.getenv("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(local_app_data, "TNS", "config")

    xdg_config_home = os.getenv("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    return os.path.join(xdg_config_home, "tns")


def get_default_temp_dir() -> str:
    """Return the temporary directory for TNS."""
    if env_dir := _dir_from_env("TNS_TEMP_DIR"):
        return env_dir
    return os.path.join(tempfile.gettempdir(), "tns")


def get_default_data_dir() -> str:
    """Return the default native data directory for TNS."""
    if env_dir := _dir_from_env("TNS_DATA_DIR"):
        return env_dir

    if is_windows():
        local_app_data = os.getenv("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(local_app_data, "TNS", "data")

    xdg_data_home = os.getenv("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    return os.path.join(xdg_data_home, "tns")


def get_default_tier_path() -> str:
    """Return the default storage tier root path."""
    if is_container():
        return "/"
    return get_default_data_dir()


def find_executable(binary_name: str, env_var: str | None = None) -> str | None:
    """Locate a native executable across Windows and POSIX hosts."""
    if env_var:
        env_path = os.getenv(env_var)
        if env_path:
            if os.path.isfile(env_path):
                return env_path
            LOGGER.warning(
                "%s is set to '%s', but the file does not exist",
                env_var,
                env_path,
            )
            return None

    search_name = (
        f"{binary_name}.exe"
        if is_windows() and not binary_name.lower().endswith(".exe")
        else binary_name
    )
    exe_dir = os.path.dirname(sys.executable)
    candidate_dirs = [
        exe_dir,
        os.path.join(exe_dir, "bin"),
    ]

    import tns  # noqa: PLC0415

    tns_dir = os.path.dirname(tns.__file__) if getattr(tns, "__file__", None) else ""
    if tns_dir:
        candidate_dirs.extend(
            [
                os.path.join(tns_dir, "bin"),
                os.path.abspath(os.path.join(tns_dir, "..", "..", "native", "bin")),
            ]
        )
    candidate_dirs.append(os.path.join(get_default_config_dir(), "bin"))

    for candidate_dir in candidate_dirs:
        candidate = os.path.join(candidate_dir, search_name)
        if os.path.isfile(candidate):
            return candidate

    which_name = (
        binary_name[:-4] if binary_name.lower().endswith(".exe") else binary_name
    )
    return shutil.which(which_name)


PLAYER_PROGRAM = "TNS Player"
PLAYER_DIR_ENV = "TNS_PLAYER_DIR"


def player_program_name() -> str:
    """Return the file name of the TNS Player program on this system."""
    return f"{PLAYER_PROGRAM}.exe" if is_windows() else PLAYER_PROGRAM


def find_player_bundle() -> str | None:
    """Return the folder of a built TNS Player, None if none is installed.

    Looked for in TNS_PLAYER_DIR, then <config>/player, tns/bin/player and
    <python environment>/tns-player. `npm run player:build` fills tns/bin/player.
    """
    program = player_program_name()
    if env_dir := _dir_from_env(PLAYER_DIR_ENV):
        if os.path.isfile(os.path.join(env_dir, program)):
            return env_dir
        LOGGER.warning(
            "%s is set to '%s', but %s is not in it", PLAYER_DIR_ENV, env_dir, program
        )
        return None
    import tns  # noqa: PLC0415

    tns_dir = os.path.dirname(tns.__file__) if getattr(tns, "__file__", None) else ""
    candidates = [os.path.join(get_default_config_dir(), "player")]
    if tns_dir:
        candidates.append(os.path.join(tns_dir, "bin", "player"))
    candidates.append(os.path.join(sys.prefix, "tns-player"))
    for candidate in candidates:
        if os.path.isfile(os.path.join(candidate, program)):
            return candidate
    return None


def find_ffmpeg_binary() -> str | None:
    """Locate the native ffmpeg executable."""
    return find_executable("ffmpeg", "TNS_FFMPEG_PATH")


def find_ffprobe_binary() -> str | None:
    """Locate the native ffprobe executable."""
    return find_executable("ffprobe", "TNS_FFPROBE_PATH")


def find_mp4box_binary() -> str | None:
    """Locate the native MP4Box executable."""
    if os.getenv("TNS_MP4BOX_PATH"):
        return find_executable("MP4Box", "TNS_MP4BOX_PATH")

    found = find_executable("MP4Box", "TNS_MP4BOX_PATH")
    if found:
        return found

    if is_windows():
        program_files = os.environ.get("PROGRAMFILES") or r"C:\Program Files"
        gpac_candidate = os.path.join(program_files, "GPAC", "MP4Box.exe")
        if os.path.isfile(gpac_candidate):
            return gpac_candidate
    elif os.path.isfile("/usr/bin/MP4Box"):
        return "/usr/bin/MP4Box"

    return None


def sanitize_filename(name: str, replacement: str = "-") -> str:
    """Sanitize a filename component for Windows NTFS compatibility."""
    if not is_windows():
        return name
    return _WINDOWS_INVALID_FILENAME_RE.sub(replacement, name).rstrip(". ")


def to_files_url(subpath: str, file_path: str) -> str:
    """Build a /files URL for a POSIX or Windows filesystem path."""
    normalized = file_path.replace("\\", "/")
    if not normalized.startswith("/"):
        normalized = f"/{normalized}"
    return f"{subpath}/files{normalized}"


def to_picture_url(subpath: str, path: str) -> str:
    """Return the /files URL of a picture that can be replaced by a better one.

    Browsers go on showing what they have as long as the address is the same.
    """
    url = to_files_url(subpath, path)
    try:
        return f"{url}?v={os.path.getsize(path)}"
    except (OSError, TypeError):
        return url


def attach_windows_job_object() -> bool:
    """Bind the current process tree to a Windows Job Object with KILL_ON_JOB_CLOSE.

    Ensures that if the main TNS process crashes or is forcefully terminated on
    Windows, the kernel automatically terminates all spawned child processes
    (multiprocessing workers, ffmpeg, go2rtc) so none are left orphaned holding
    file handles on ``tns.log`` or camera streams.

    No-op returning False on non-Windows platforms.
    """
    global _WINDOWS_JOB_HANDLE  # noqa: PLW0603
    if not is_windows() or _WINDOWS_JOB_HANDLE is not None:
        return _WINDOWS_JOB_HANDLE is not None

    try:
        from ctypes import wintypes  # noqa: PLC0415

        class _IO_COUNTERS(ctypes.Structure):  # noqa: N801
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):  # noqa: N801
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):  # noqa: N801
            _fields_ = [
                ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", _IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
        ]
        kernel32.SetInformationJobObject.restype = wintypes.BOOL
        kernel32.AssignProcessToJobObject.argtypes = [
            wintypes.HANDLE,
            wintypes.HANDLE,
        ]
        kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        job_handle = kernel32.CreateJobObjectW(None, None)
        if not job_handle:
            return False

        job_object_extended_limit_information = 9
        job_object_limit_breakaway_ok = 0x00000800
        job_object_limit_kill_on_job_close = 0x00002000

        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = (
            job_object_limit_kill_on_job_close | job_object_limit_breakaway_ok
        )
        if not kernel32.SetInformationJobObject(
            job_handle,
            job_object_extended_limit_information,
            ctypes.byref(info),
            ctypes.sizeof(info),
        ):
            kernel32.CloseHandle(job_handle)
            return False

        if not kernel32.AssignProcessToJobObject(
            job_handle, kernel32.GetCurrentProcess()
        ):
            kernel32.CloseHandle(job_handle)
            return False

        # Keep handle open for the lifetime of the process so the kernel only
        # closes it (and kills descendants) when this process exits.
        _WINDOWS_JOB_HANDLE = int(job_handle)
        return True
    except Exception:  # pylint: disable=broad-except
        LOGGER.debug("Failed to attach Windows Job Object", exc_info=True)
        return False


def prefer_python_threads() -> None:
    """Let the Python threads of this process go before other calculations.

    Only one of them can run at a time, and it keeps that right while it waits for a
    processor. Windows lets it wait for a second or more when many programs want to
    compute, and all of TNS stands still. Threads of native libraries stay as they are,
    so detection does not hold up the recorders and other programs.

    Linux shares the time more evenly, and only administrators may change that.
    """
    if sys.platform != "win32":
        return
    query_and_set_information = 0x0040 | 0x0020
    normal, above_normal = 0, 1
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenThread.restype = ctypes.c_void_p
    for thread in threading.enumerate():
        handle = thread.native_id and kernel32.OpenThread(
            query_and_set_information, False, thread.native_id
        )
        if not handle:
            continue
        if kernel32.GetThreadPriority(ctypes.c_void_p(handle)) == normal:
            kernel32.SetThreadPriority(ctypes.c_void_p(handle), above_normal)
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def list_names(folder: str) -> list[str]:
    """Return the names in a folder, like ``os.listdir``, but let other threads go on.

    A drive can be held up for seconds, by a virus scanner for example. On Windows,
    Python keeps its lock during the last step of ``os.listdir``, so all of TNS would
    stand still for that time. ``os.scandir`` and ``os.walk`` let go of it.
    """
    with os.scandir(folder) as entries:
        return [entry.name for entry in entries]


def set_file_time(path: str, timestamp: float) -> None:
    """Set when a file was changed, like ``os.utime``, but let other threads go on.

    Python for Windows keeps its lock during ``os.utime`` too, see ``list_names``.
    """
    if sys.platform != "win32":
        os.utime(path, (timestamp, timestamp))
        return
    write_attributes, share_all, open_existing = 0x0100, 0x7, 3
    also_folders = 0x02000000
    seconds_from_1601_to_1970 = 11_644_473_600
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(
        kernel32.CreateFileW(
            path, write_attributes, share_all, None, open_existing, also_folders, None
        )
    )
    if handle.value == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    time_ = ctypes.byref(
        # In steps of 100 nanoseconds
        ctypes.c_ulonglong(int((timestamp + seconds_from_1601_to_1970) * 10_000_000))
    )
    error = None
    if not kernel32.SetFileTime(handle, None, time_, time_):
        error = ctypes.WinError(ctypes.get_last_error())
    kernel32.CloseHandle(handle)
    if error:
        raise error


def move_file(source: str, target: str) -> None:
    """Move a file, also to another drive, without the problem of ``os.utime``."""
    shutil.move(source, target, copy_function=shutil.copyfile)


def _add_file_attribute(path: str, attribute: int) -> None:
    """Set a file attribute on Windows and keep the others (no-op on POSIX)."""
    if sys.platform != "win32":
        return
    # ctypes can crash the program on anything that is not a string
    path = os.fspath(path)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetFileAttributesW.restype = ctypes.c_uint32
    present = kernel32.GetFileAttributesW(path)
    unknown = 0xFFFFFFFF
    if present == unknown or present & attribute:
        return
    if not kernel32.SetFileAttributesW(path, present | attribute):
        LOGGER.debug("Could not mark %s: %s", path, ctypes.get_last_error())


def hide_path(path: str) -> None:
    """Mark a file or directory as hidden on Windows (no-op on POSIX)."""
    if path:
        _add_file_attribute(path, 0x0002)


def leave_out_of_search(folder: str) -> None:
    """Keep Windows Search from reading the files in a folder of TNS.

    It would open every piece of every camera a moment after it was saved. New files and
    folders take this over from the folder they are in.
    """
    if sys.platform != "win32":
        return
    not_content_indexed = 0x2000
    _add_file_attribute(folder, not_content_indexed)
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    _add_file_attribute(entry.path, not_content_indexed)
    except OSError as error:
        LOGGER.debug("Could not look into %s: %s", folder, error)


def force_exit_process(pid: int | None = None, exit_code: int = 1) -> None:
    """Forcefully terminate a process or the current process."""
    sigkill = getattr(signal, "SIGKILL", None)
    if is_windows() or sigkill is None:
        if pid is None or pid == os.getpid():
            os._exit(exit_code)
            return
        try:
            psutil.Process(pid).kill()
        except psutil.NoSuchProcess:
            pass
        return

    target_pid = os.getpid() if pid is None else pid
    try:
        os.kill(target_pid, sigkill)
    except ProcessLookupError:
        pass
