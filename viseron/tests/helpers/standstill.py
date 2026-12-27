"""Let a whole process stand still while the hang watchdog runs.

``test_hang_watchdog.py`` starts this as a process of its own: other tests leave threads
behind, and importing all of TNS would take longer than the standstill.

Usage: standstill.py <hang_watchdog.py> <folder> <stall seconds> <culprit> <threads>
"""

from __future__ import annotations

import asyncio
import ctypes
import importlib.util
import os
import sys
import threading
import time
import timeit
import types


def _block_all_python_threads(seconds: float) -> None:
    """Sleep without letting go of the interpreter, like a faulty native library."""
    if sys.platform == "win32":
        ctypes.PyDLL("kernel32").Sleep(int(seconds * 1000))
    else:
        ctypes.PyDLL(None).usleep(int(seconds * 1_000_000))


def _count_without_a_break(seconds: float) -> None:
    """Keep the interpreter busy. No other thread runs until the sum is there."""
    fastest = min(timeit.repeat(lambda: sum(range(1_000_000)), number=1, repeat=5))
    sum(range(int(1_000_000 * seconds / fastest)))


def _load(name: str, path: str) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def main(
    module_path: str, folder: str, stall_seconds: str, culprit: str, threads: str
) -> None:
    """Start the watchdog, and then the thread that blocks everything."""
    # Its only imports from TNS, without the rest of TNS
    for name in ("tns", "tns.helpers"):
        sys.modules[name] = types.ModuleType(name)
    for name in ("memory", "power"):
        path = os.path.join(os.path.dirname(module_path), f"{name}.py")
        _load(f"tns.helpers.{name}", path)
    hang_watchdog = _load("hang_watchdog", module_path)
    hang_watchdog.SHORT_STALL_SECONDS = 0.5
    hang_watchdog.NATIVE_STACKS_SECONDS = 0.4

    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    start, done, over = (threading.Event() for _ in range(3))

    def _culprit() -> None:
        start.wait()
        if culprit == "waits":
            _block_all_python_threads(1.2)
        else:
            _count_without_a_break(2)
        done.set()
        over.wait()

    threading.Thread(target=_culprit, name="the_culprit", daemon=True).start()
    for _ in range(int(threads)):
        threading.Thread(target=over.wait, daemon=True).start()
    watchdog = hang_watchdog.HangWatchdog(
        loop, folder, stall_seconds=float(stall_seconds), poll_seconds=0.05
    )
    watchdog.start()
    time.sleep(0.5)
    start.set()
    done.wait()
    time.sleep(1.5)
    watchdog.stop()
    over.set()
    loop.call_soon_threadsafe(loop.stop)


if __name__ == "__main__":
    main(*sys.argv[1:])
