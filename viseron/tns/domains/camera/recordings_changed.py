"""One announcement for everything that the Recordings page shows.

Pages used to listen to a list of events, and every new kind of recording was forgotten
in one of these lists. Whoever saves something for that page calls this function. Files
in the folders of a camera are announced by the storage, also for kinds that do not
exist yet.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from tns.domains.camera.const import EVENT_RECORDINGS_CHANGED
from tns.events import EventData

if TYPE_CHECKING:
    from tns import TNS

LOGGER = logging.getLogger(__name__)


@dataclass
class RecordingsChangedData(EventData):
    """What changed: the kind of file, or what happened."""

    camera_identifier: str
    kind: str

    def as_dict(self) -> dict[str, Any]:
        """Return as dict."""
        return {"camera_identifier": self.camera_identifier, "kind": self.kind}


def announce_recordings_changed(vis: TNS, camera_identifier: str, kind: str) -> None:
    """Tell open pages to ask again. Call it when files and database are saved."""
    try:
        vis.dispatch_event(
            EVENT_RECORDINGS_CHANGED.format(camera_identifier=camera_identifier),
            RecordingsChangedData(camera_identifier, kind),
            store=False,
        )
    except Exception:  # noqa: BLE001
        # A page that is late must never stop a recording
        LOGGER.debug("Could not announce %s", kind, exc_info=True)
