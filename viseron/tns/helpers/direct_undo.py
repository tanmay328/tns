"""Keep what is needed to put directly connected cameras back on their recorder.

The original settings contain the recorder's login. That may not be copied to a second
file, so it is left out here, and taken from another camera of the same recorder when
it is needed again.
"""

from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, unquote

from ruamel.yaml.comments import CommentedMap, TaggedScalar

from tns.helpers.onvif_encoder import _resolve_secret_value
from tns.helpers.storage import Storage, StorageReadError, StorageWriteError

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

    from tns import TNS

    Snapshot = dict[tuple[str, ...], tuple[bool, Any]]

LOGGER = logging.getLogger(__name__)

STORAGE_KEY = "direct_undo"

_LOGIN_KEYS = ("username", "password")
_LEFT_OUT = "$login"
_SECRET = "$secret"
_URL_LOGIN_RE = re.compile(r"(?<=://)[^/\s]*@")
_URL_LEFT_OUT = "{login}@"


def _leave_out_logins(value: Any, key: str = "") -> Any:
    """Return settings as plain data, with marks where the logins were."""
    if isinstance(value, TaggedScalar):
        return {_SECRET: str(value.value)}
    if key in _LOGIN_KEYS and value:
        return {_LEFT_OUT: key}
    if isinstance(value, dict):
        return {str(k): _leave_out_logins(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_leave_out_logins(item) for item in value]
    if isinstance(value, str):
        return _URL_LOGIN_RE.sub(_URL_LEFT_OUT, value)
    return value


def _put_logins_back(value: Any, login: Mapping[str, Any], url_login: str) -> Any:
    if isinstance(value, dict):
        if _SECRET in value:
            return TaggedScalar(value=value[_SECRET], style=None, tag="!secret")
        if _LEFT_OUT in value:
            return login[value[_LEFT_OUT]]
        return CommentedMap(
            (k, _put_logins_back(v, login, url_login)) for k, v in value.items()
        )
    if isinstance(value, list):
        return [_put_logins_back(item, login, url_login) for item in value]
    if isinstance(value, str):
        return value.replace(_URL_LEFT_OUT, url_login)
    return value


def _texts(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for child in value.values():
            yield from _texts(child)
    elif isinstance(value, list):
        for child in value:
            yield from _texts(child)
    elif isinstance(value, str):
        yield value


def _passwords(value: Any, secrets: dict[str, Any], key: str = "") -> set[str]:
    """Return every password in the original settings."""
    if isinstance(value, dict) and not isinstance(value, TaggedScalar):
        return {
            password
            for child_key, child in value.items()
            for password in _passwords(child, secrets, str(child_key))
        }
    if isinstance(value, list):
        return {password for item in value for password in _passwords(item, secrets)}
    if key == "password":
        return {_resolve_secret_value(value, secrets)}
    if isinstance(value, str) and (found := _URL_LOGIN_RE.search(value)):
        return {unquote(found.group().removesuffix("@").partition(":")[2])}
    return set()


def _without_logins(
    snapshot: dict[str, Any], secrets: dict[str, Any]
) -> dict[str, Any] | None:
    """Return a snapshot that can be saved, None if a password would remain in it."""
    nodes: Snapshot = snapshot["nodes"]
    stored = {
        "nodes": [
            [list(path), existed, _leave_out_logins(value, path[-1])]
            for path, (existed, value) in nodes.items()
        ],
        "source": snapshot["source"],
        "target": list(snapshot["target"]),
    }
    passwords = {
        password
        for path, (_existed, value) in nodes.items()
        for password in _passwords(value, secrets, path[-1])
    } - {""}
    # An address can also carry the login in its path, where nobody marks it as such
    for text in _texts([value for _path, _existed, value in stored["nodes"]]):
        if any(p in text or quote(p, safe="") in text for p in passwords):
            return None
    return stored


def _load(vis: TNS | None) -> dict[str, Any]:
    try:
        stored = Storage(vis, STORAGE_KEY).load()  # type: ignore[arg-type]
    except (StorageReadError, OSError) as error:
        LOGGER.warning("Could not read how to undo moved cameras: %s", error)
        return {}
    return stored if isinstance(stored, dict) else {}


def _save(vis: TNS | None, stored: dict[str, Any]) -> None:
    try:
        Storage(vis, STORAGE_KEY).save(stored)  # type: ignore[arg-type]
    except (StorageWriteError, OSError) as error:
        LOGGER.warning("Could not save how to undo moved cameras: %s", error)


def remember_snapshots(
    vis: TNS | None, snapshots: dict[str, dict[str, Any]], secrets: dict[str, Any]
) -> None:
    """Save snapshots so that they are still there after a restart."""
    if not snapshots:
        return
    stored = _load(vis)
    for identifier, snapshot in snapshots.items():
        stripped = _without_logins(snapshot, secrets)
        if stripped is None:
            stored.pop(identifier, None)
            LOGGER.info(
                "Moving %s back is only possible until TNS restarts, because the "
                "address of its stream contains a password",
                identifier,
            )
        else:
            # Goes through JSON once, so that a mistake shows now and not at undo
            stored[identifier] = json.loads(json.dumps(stripped))
    _save(vis, stored)


def forget_snapshots(vis: TNS | None, identifiers: Iterable[str]) -> None:
    """Delete the snapshots of cameras that were moved back or removed."""
    stored = _load(vis)
    remaining = {k: v for k, v in stored.items() if k not in set(identifiers)}
    if len(remaining) != len(stored):
        _save(vis, remaining)


def undoable_cameras(vis: TNS | None) -> set[str]:
    """Return the cameras that can be moved back after a restart."""
    return set(_load(vis))


def load_snapshots(
    vis: TNS | None, identifiers: Iterable[str]
) -> dict[str, dict[str, Any]]:
    """Return saved snapshots, still without logins."""
    stored = _load(vis)
    return {
        identifier: {
            "nodes": {
                tuple(path): (existed, value)
                for path, existed, value in stored[identifier]["nodes"]
            },
            "source": stored[identifier]["source"],
            "target": tuple(stored[identifier]["target"]),
        }
        for identifier in identifiers
        if identifier in stored
    }


def recorder_of(snapshot: dict[str, Any], identifier: str) -> str:
    """Return the address of the recorder a camera was moved away from."""
    _existed, host = snapshot["nodes"][("ffmpeg", "camera", identifier, "host")]
    return str(host or "")


def fill_in_logins(
    snapshot: dict[str, Any],
    identifier: str,
    cameras: Mapping[str, Any],
    secrets: dict[str, Any],
) -> Snapshot | None:
    """Return the original settings, None if nobody has the recorder's login now."""
    nodes: Snapshot = snapshot["nodes"]
    login: Mapping[str, Any] = {}
    marked = json.dumps([value for _existed, value in nodes.values()])
    if _LEFT_OUT in marked or _URL_LEFT_OUT in marked:
        host = recorder_of(snapshot, identifier).strip().lower()
        login = next(
            (
                {key: camera.get(key) or "" for key in _LOGIN_KEYS}
                for camera in cameras.values()
                if isinstance(camera, dict)
                and str(camera.get("host") or "").strip().lower() == host
                and camera.get("username")
            ),
            {},
        )
        if not login:
            return None
    username, password = (
        quote(_resolve_secret_value(login.get(key), secrets), safe="")
        for key in _LOGIN_KEYS
    )
    url_login = f"{username}:{password}@" if password else f"{username}@"
    return {
        path: (existed, _put_logins_back(value, login, url_login))
        for path, (existed, value) in nodes.items()
    }
