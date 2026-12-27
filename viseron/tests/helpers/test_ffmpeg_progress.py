"""Tests for following how far FFmpeg is. A small script takes the place of FFmpeg."""

from __future__ import annotations

import subprocess as sp
import sys
import textwrap
from typing import TYPE_CHECKING, Any

import pytest

from tns.helpers.ffmpeg_progress import report_progress, run_ffmpeg

if TYPE_CHECKING:
    from pathlib import Path


def _script(tmp_path: Path, code: str) -> list[str]:
    path = tmp_path / "fake_ffmpeg.bat"
    script = tmp_path / "fake_ffmpeg.py"
    script.write_text(textwrap.dedent(code), encoding="utf-8")
    if sys.platform == "win32":
        path.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    else:
        path.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8"
        )
        path.chmod(0o755)
    return [str(path), "-y", "out.mp4"]


def test_reports_the_percentage(tmp_path: Path) -> None:
    """The time in the file is compared with its length."""
    command = _script(
        tmp_path,
        """
        import sys
        assert sys.argv[1:4] == ["-progress", "pipe:1", "-nostats"]
        text = sys.stdin.read()
        for value in ("N/A", 5_000_000, 10_000_000, 99_000_000):
            print(f"out_time_us={value}")
            print("progress=continue")
        print(text, file=sys.stderr)
        sys.exit(3)
        """,
    )
    found: list[float] = []
    with report_progress("out.mp4", 20, found.append):
        result = run_ffmpeg(command, "out.mp4", stdin=b"pieces", timeout=30)
    assert result is not None
    assert found == [25, 50, 100]
    assert result.returncode == 3
    assert result.stderr.strip() == b"pieces"


def test_other_files_are_not_followed() -> None:
    """Parts are copied first, and most FFmpegs do not belong to a download."""
    found: list[float] = []
    assert run_ffmpeg(["nothing"], "out.mp4", timeout=1) is None
    with report_progress("out.mp4", 20, found.append):
        assert run_ffmpeg(["nothing"], "part.mp4", timeout=1) is None
    with report_progress("out.mp4", 20, None):
        assert run_ffmpeg(["nothing"], "out.mp4", timeout=1) is None
    with report_progress("out.mp4", 0, found.append):
        assert run_ffmpeg(["nothing"], "out.mp4", timeout=1) is None
    assert run_ffmpeg(["nothing"], "out.mp4", timeout=1) is None
    assert not found


def _replace_ffmpeg(patch: pytest.MonkeyPatch, code: str) -> list[sp.Popen]:
    """Start Python in place of FFmpeg and return the processes."""
    popen = sp.Popen
    started: list[sp.Popen] = []

    def start(_command: list[str], **kwargs: Any) -> sp.Popen:
        started.append(popen([sys.executable, "-uc", code], **kwargs))
        return started[-1]

    patch.setattr(sp, "Popen", start)
    return started


def test_stops_when_nothing_happens(monkeypatch: pytest.MonkeyPatch) -> None:
    """A FFmpeg that hangs does not block the download forever."""
    started = _replace_ffmpeg(monkeypatch, "import time; time.sleep(60)")
    with (
        report_progress("out.mp4", 20, lambda _percent: None),
        pytest.raises(sp.TimeoutExpired),
    ):
        run_ffmpeg(["ffmpeg"], "out.mp4", timeout=0.5)
    assert started[0].poll() is not None


def test_goes_on_while_there_is_progress(monkeypatch: pytest.MonkeyPatch) -> None:
    """A long recording takes longer than the limit."""
    _replace_ffmpeg(
        monkeypatch,
        "import time\n"
        "for i in range(12): print(f'out_time_us={i}000000'); time.sleep(0.25)",
    )
    found: list[float] = []
    with report_progress("out.mp4", 11, found.append):
        result = run_ffmpeg(["ffmpeg"], "out.mp4", timeout=2)
    assert result is not None
    assert result.returncode == 0
    assert found[-1] == 100


def test_ends_when_nobody_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    """The callback can stop it."""
    started = _replace_ffmpeg(
        monkeypatch, "import time; print('out_time_us=1000000'); time.sleep(60)"
    )

    def stop(_percent: float) -> None:
        raise LookupError

    with report_progress("out.mp4", 20, stop), pytest.raises(LookupError):
        run_ffmpeg(["ffmpeg"], "out.mp4", timeout=30)
    assert started[0].poll() is not None
