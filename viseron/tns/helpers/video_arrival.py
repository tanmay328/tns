"""Notice within seconds that a camera sends nothing any more.

An unplugged camera does not say goodbye. Its connection stays open for half a minute,
only the number of received bytes does not grow. Pure logic without a clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

# Even a camera that sends a picture per second is heard several times in between
NOTHING_FOR_SECONDS: Final = 10.0
# Between two looks. After a longer break nobody knows what happened meanwhile.
_BREAK_SECONDS: Final = 8.0


@dataclass
class _Counter:
    """Received bytes of one stream, and since when they do not grow."""

    received: int
    since: float


class ArrivalWatch:
    """Watch the byte counters of all streams."""

    def __init__(self) -> None:
        self._counters: dict[str, _Counter] = {}
        # The time of the last byte, by stream that sends nothing
        self._silent: dict[str, float] = {}
        self._looked_at: float | None = None

    def look(self, received: Mapping[str, int | None], now: float) -> None:
        """Take over the byte counters of all connected streams.

        None is a stream without a connection to its camera. That alone does not tell
        whether the camera is gone or whether nobody wants its video at the moment.
        """
        if self._looked_at is not None and now - self._looked_at > _BREAK_SECONDS:
            for counter in self._counters.values():
                counter.since = now
        self._looked_at = now
        for name in (set(self._counters) | set(self._silent)) - set(received):
            self._counters.pop(name, None)
            self._silent.pop(name, None)
        for name, count in received.items():
            if not count:
                self._counters.pop(name, None)
                continue
            counter = self._counters.get(name)
            if counter is None or counter.received != count:
                self._counters[name] = _Counter(count, now)
                self._silent.pop(name, None)
            elif now - counter.since >= NOTHING_FOR_SECONDS:
                self._silent.setdefault(name, counter.since)

    def forget(self) -> None:
        """Start over, because nobody can be asked right now."""
        self._counters.clear()
        self._silent.clear()
        self._looked_at = None

    def silent_since(self, names: Iterable[str]) -> float | None:
        """Return when the last byte of some streams of one camera arrived.

        None if one of them still receives, or if nothing is known.
        """
        silent = []
        for name in names:
            if name in self._silent:
                silent.append(self._silent[name])
            elif name in self._counters:
                return None
        return max(silent, default=None)
