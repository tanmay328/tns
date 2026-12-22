"""Generic thread-safe refcounted shared-resource pool.

Lets many holders (cameras, analyzers, plugins) share one expensive resource
(a loaded model, a decoder, a connection) keyed by an arbitrary hashable key,
building it once per unique key and disposing it when the last holder releases.

Modeled behaviorally on the YOLO ``_model_pool`` in
``tns/components/yolo/object_detector.py`` but carries no component-specific
logic: the factory/disposer are supplied by the caller and the key space is
fully generic (distinct custom model weights never collide or evict each other).
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Generic, TypeVar

if TYPE_CHECKING:
    from collections.abc import Callable

K = TypeVar("K")
V = TypeVar("V")


class _Entry(Generic[V]):
    """One pooled resource with its refcount and a per-key init lock."""

    __slots__ = ("init_lock", "ready", "refcount", "value")

    def __init__(self) -> None:
        self.value: V | None = None
        self.refcount: int = 0
        self.init_lock = threading.Lock()
        self.ready = False


class SharedResourcePool(Generic[K, V]):
    """Refcounted pool of resources shared by key.

    The pool lock is never held while a slow factory runs for a distinct key, so
    one camera building its own custom weights never blocks another camera on a
    different key. Two holders requesting the *same* key build it exactly once.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._entries: dict[K, _Entry[V]] = {}

    def acquire(self, key: K, factory: Callable[[], V]) -> V:
        """Acquire a reference to the resource for ``key``, creating it once.

        Increments the refcount. The factory runs exactly once per unique key,
        outside the pool lock, so distinct keys build concurrently.
        """
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                entry = _Entry()
                self._entries[key] = entry
            entry.refcount += 1

        # Build (or wait for) the value under the per-key init lock, not the pool
        # lock, so a slow build for one key never blocks other keys.
        with entry.init_lock:
            if not entry.ready:
                try:
                    entry.value = factory()
                    entry.ready = True
                except BaseException:
                    # Roll back this holder's refcount; drop the entry if we were
                    # the only holder, so a failed build leaves no ghost key.
                    with self._lock:
                        entry.refcount -= 1
                        if entry.refcount <= 0 and self._entries.get(key) is entry:
                            self._entries.pop(key, None)
                    raise
            return entry.value  # type: ignore[return-value]

    def release(self, key: K, disposer: Callable[[V], None] | None = None) -> bool:
        """Release one reference to ``key``.

        Decrements the refcount; disposes and removes the entry only when the
        refcount reaches zero. A no-op (returns ``False``) if the key is absent
        or already at zero, so double-release is safe.

        Returns ``True`` when this call disposed the resource.
        """
        with self._lock:
            entry = self._entries.get(key)
            if entry is None or entry.refcount <= 0:
                return False
            entry.refcount -= 1
            if entry.refcount > 0:
                return False
            self._entries.pop(key, None)
            value = entry.value
            disposed = entry.ready
        if disposer is not None and disposed and value is not None:
            disposer(value)
        return disposed

    def swap(
        self,
        old_key: K,
        new_key: K,
        factory: Callable[[], V],
        disposer: Callable[[V], None] | None = None,
    ) -> V:
        """Atomically move one reference from ``old_key`` to ``new_key``.

        Acquires ``new_key`` FIRST; if the factory raises, ``old_key`` is left
        intact with its refcount unchanged (atomic rollback on a bad new
        resource). Only on success is one reference released from ``old_key``.
        """
        if old_key == new_key:
            return self.acquire(new_key, factory)
        value = self.acquire(new_key, factory)
        self.release(old_key, disposer)
        return value

    def stats(self) -> dict[K, int]:
        """Return a snapshot of ``{key: refcount}`` for ready/pending entries."""
        with self._lock:
            return {key: entry.refcount for key, entry in self._entries.items()}

    def clear(self, disposer: Callable[[V], None] | None = None) -> None:
        """Dispose and drop every entry (for graceful app shutdown)."""
        with self._lock:
            entries = list(self._entries.items())
            self._entries.clear()
        if disposer is not None:
            for _key, entry in entries:
                if entry.ready and entry.value is not None:
                    disposer(entry.value)
