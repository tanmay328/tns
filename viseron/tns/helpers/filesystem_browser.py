"""Cross-platform server-side filesystem directory browser and folder creator."""

from __future__ import annotations

import os
import re
import string
import uuid
from typing import Any

import psutil

from tns.components.storage.config import _is_reserved_path, normalize_tier_path
from tns.helpers.platform import (
    get_default_config_dir,
    get_default_data_dir,
    is_windows,
)

_BYTES_PER_GB = 1024**3
_DRIVE_PREFIX_MIN_LEN = 2
_ASCII_CONTROL_LIMIT = 32
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:$")
_WINDOWS_INVALID_FOLDER_CHARS_RE = re.compile(r'[<>:"/\\|?*]')
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_SKIP_SYSTEM_FOLDERS = frozenset({"$recycle.bin", "system volume information"})


def _normalize_browse_path(raw_path: str) -> str:
    """Expand user home and normalize bare Windows drive letters (e.g. C:)."""
    expanded = os.path.expanduser(raw_path.strip())
    if is_windows() and _WINDOWS_DRIVE_RE.match(expanded):
        expanded = f"{expanded.upper()}\\"
    return os.path.abspath(expanded)


def _find_existing_ancestor(path: str) -> str | None:
    """Return path if it exists, otherwise its nearest existing parent directory."""
    if not path:
        return None
    current = os.path.abspath(path)
    while current:
        if os.path.exists(current):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return None


def get_disk_metrics(path: str) -> dict[str, Any]:
    """Return total, used, free GB and utilization percentage for path."""
    try:
        usage = psutil.disk_usage(path)
    except OSError:
        return {
            "total_gb": 0.0,
            "used_gb": 0.0,
            "free_gb": 0.0,
            "percent": 0.0,
        }
    return {
        "total_gb": round(usage.total / _BYTES_PER_GB, 2),
        "used_gb": round(usage.used / _BYTES_PER_GB, 2),
        "free_gb": round(usage.free / _BYTES_PER_GB, 2),
        "percent": round(float(usage.percent), 1),
    }


def is_directory_writable(path: str) -> bool:
    """Return True if path is an existing directory that permits file creation."""
    if not path or not os.path.isdir(path):
        return False
    probe_name = f".tns_write_probe_{uuid.uuid4().hex}"
    probe_path = os.path.join(path, probe_name)
    try:
        with open(probe_path, "w", encoding="utf-8") as probe_file:
            probe_file.write("")
    except OSError:
        return False
    else:
        return True
    finally:
        if os.path.exists(probe_path):
            try:
                os.remove(probe_path)
            except OSError:
                pass


def _build_quick_paths(current_storage_path: str | None = None) -> list[dict[str, Any]]:
    """Build quick-access location entries for the directory picker."""
    candidates: list[tuple[str, str]] = []
    if current_storage_path and current_storage_path.strip():
        candidates.append(("Current Storage", current_storage_path.strip()))
    candidates.append(("Default Data Dir", get_default_data_dir()))
    candidates.append(("Config Dir", get_default_config_dir()))

    quick_paths: list[dict[str, Any]] = []
    seen: set[str] = set()
    for label, raw_candidate in candidates:
        normalized = _normalize_browse_path(raw_candidate)
        if _is_reserved_path(normalized):
            continue
        dedupe_key = os.path.normcase(os.path.normpath(normalized))
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        exists = os.path.isdir(normalized)
        ancestor = normalized if exists else _find_existing_ancestor(normalized)
        quick_paths.append(
            {
                "label": label,
                "path": normalize_tier_path(normalized),
                "browse_path": normalized,
                "exists": exists,
                "writable": (
                    is_directory_writable(normalized)
                    if exists
                    else (
                        is_directory_writable(ancestor)
                        if ancestor is not None
                        else False
                    )
                ),
            }
        )
    return quick_paths


def list_root_locations(
    current_storage_path: str | None = None,
) -> list[dict[str, Any]]:
    """Return ready Windows drive roots or POSIX mount roots with disk stats."""
    roots: list[dict[str, Any]] = []
    if is_windows():
        candidate_drives: dict[str, str] = {}
        try:
            partitions = psutil.disk_partitions(all=False)
        except OSError:
            partitions = []
        for part in partitions:
            mount = part.mountpoint
            if mount and len(mount) >= _DRIVE_PREFIX_MIN_LEN and mount[1] == ":":
                drive_root = f"{mount[0].upper()}:\\"
                candidate_drives[drive_root] = drive_root

        for letter in string.ascii_uppercase:
            drive_root = f"{letter}:\\"
            if drive_root in candidate_drives:
                continue
            try:
                if os.path.exists(drive_root):
                    candidate_drives[drive_root] = drive_root
            except OSError:
                continue

        for drive_root in sorted(candidate_drives):
            try:
                if not os.path.isdir(drive_root):
                    continue
                usage = psutil.disk_usage(drive_root)
            except OSError:
                # Skip unmounted optical/removable drives without failing.
                continue
            roots.append(
                {
                    "name": drive_root,
                    "path": drive_root,
                    "total_gb": round(usage.total / _BYTES_PER_GB, 2),
                    "used_gb": round(usage.used / _BYTES_PER_GB, 2),
                    "free_gb": round(usage.free / _BYTES_PER_GB, 2),
                    "percent": round(float(usage.percent), 1),
                    "writable": is_directory_writable(drive_root),
                }
            )
        return roots

    posix_candidates = [
        "/",
        "/mnt",
        "/media",
        "/data",
        "/srv",
        os.path.expanduser("~"),
        get_default_data_dir(),
    ]
    if current_storage_path and current_storage_path.strip():
        posix_candidates.append(current_storage_path.strip())

    seen_posix: set[str] = set()
    for candidate in posix_candidates:
        if not candidate:
            continue
        resolved = os.path.abspath(os.path.expanduser(candidate))
        if resolved in seen_posix or _is_reserved_path(resolved):
            continue
        try:
            if not os.path.isdir(resolved):
                continue
        except OSError:
            continue
        seen_posix.add(resolved)
        roots.append(
            {
                "name": resolved,
                "path": resolved,
                **get_disk_metrics(resolved),
                "writable": is_directory_writable(resolved),
            }
        )
    return roots


def browse_directory(
    path: str | None = None,
    current_storage_path: str | None = None,
) -> dict[str, Any]:
    """Browse filesystem root locations or list subdirectories for a given path."""
    quick_paths = _build_quick_paths(current_storage_path)
    roots = list_root_locations(current_storage_path)

    if path is None or not path.strip():
        return {
            "is_root": True,
            "current_path": "",
            "parent_path": None,
            "writable": False,
            "is_reserved": False,
            "disk": None,
            "directories": [],
            "quick_paths": quick_paths,
            "roots": roots,
        }

    raw_stripped = path.strip()
    resolved = _normalize_browse_path(raw_stripped)
    if _is_reserved_path(raw_stripped) or _is_reserved_path(resolved):
        raise ValueError(
            f"Path '{resolved}' is a reserved temporary directory and cannot be used"
        )

    if not os.path.exists(resolved):
        raise FileNotFoundError(f"Directory does not exist: {resolved}")
    if not os.path.isdir(resolved):
        raise NotADirectoryError(f"Path is not a directory: {resolved}")

    directories: list[dict[str, Any]] = []
    with os.scandir(resolved) as entries:
        for entry in entries:
            name = entry.name
            if name.startswith(".") or name.casefold() in _SKIP_SYSTEM_FOLDERS:
                continue
            try:
                if not entry.is_dir(follow_symlinks=True):
                    continue
            except OSError:
                continue
            directories.append(
                {
                    "name": name,
                    "path": os.path.normpath(entry.path),
                }
            )

    directories.sort(key=lambda item: item["name"].casefold())
    parent = os.path.dirname(resolved)
    parent_path = None if parent == resolved else parent

    return {
        "is_root": False,
        "current_path": resolved,
        "parent_path": parent_path,
        "writable": is_directory_writable(resolved),
        "is_reserved": False,
        "disk": get_disk_metrics(resolved),
        "directories": directories,
        "quick_paths": quick_paths,
        "roots": roots,
    }


def create_directory_safe(parent_path: str, folder_name: str) -> dict[str, Any]:
    """Safely create a new subdirectory under parent_path without traversal."""
    if not parent_path or not parent_path.strip():
        raise ValueError("Parent directory path is required")
    if not folder_name or not folder_name.strip():
        raise ValueError("Folder name is required")

    clean_name = folder_name.strip()
    if clean_name in {".", ".."} or ".." in clean_name:
        raise ValueError("Folder name cannot contain '..'")
    if _WINDOWS_INVALID_FOLDER_CHARS_RE.search(clean_name):
        raise ValueError(
            'Folder name cannot contain path separators or characters <>:"|?*'
        )
    if any(ord(ch) < _ASCII_CONTROL_LIMIT for ch in clean_name) or clean_name.endswith(
        "."
    ):
        raise ValueError("Folder name contains invalid characters")
    if clean_name.upper() in _WINDOWS_RESERVED_NAMES:
        raise ValueError(f"Folder name '{clean_name}' is reserved by the OS")

    parent_stripped = parent_path.strip()
    parent_resolved = _normalize_browse_path(parent_stripped)
    if _is_reserved_path(parent_stripped) or _is_reserved_path(parent_resolved):
        raise ValueError(
            f"Parent path '{parent_resolved}' is a reserved temporary directory"
        )
    if not os.path.exists(parent_resolved):
        raise FileNotFoundError(f"Parent directory does not exist: {parent_resolved}")
    if not os.path.isdir(parent_resolved):
        raise NotADirectoryError(f"Parent path is not a directory: {parent_resolved}")

    target = os.path.abspath(os.path.join(parent_resolved, clean_name))
    if (
        os.path.commonpath([parent_resolved, target]) != parent_resolved
        or target == parent_resolved
    ):
        raise ValueError("Invalid folder path traversal attempt")
    if _is_reserved_path(target):
        raise ValueError(f"Target path '{target}' is a reserved temporary directory")

    os.makedirs(target, exist_ok=True)
    writable = is_directory_writable(target)
    return {
        "created": True,
        "name": clean_name,
        "path": target,
        "writable": writable,
        "disk": get_disk_metrics(target),
    }
