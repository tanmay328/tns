"""Tests for the native restart supervisor in tns.__main__."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from tns import __main__ as tns_main
from tns.const import RESTART_EXIT_CODE


def test_supervisor_relaunches_on_restart_exit_code() -> None:
    """Exit code 100 relaunches TNS; any other code ends the supervisor."""
    procs = [MagicMock(), MagicMock(), MagicMock()]
    procs[0].wait.return_value = RESTART_EXIT_CODE
    procs[1].wait.return_value = RESTART_EXIT_CODE
    procs[2].wait.return_value = 0
    with patch.object(tns_main.subprocess, "Popen", side_effect=procs) as popen:
        assert tns_main._supervise() == 0
    assert popen.call_count == 3
    assert popen.call_args.kwargs["env"][tns_main.SUPERVISED_CHILD_ENV] == "1"


def test_supervisor_propagates_crash_code() -> None:
    """A crash is not silently restarted."""
    proc = MagicMock()
    proc.wait.return_value = 1
    with patch.object(tns_main.subprocess, "Popen", return_value=proc) as popen:
        assert tns_main._supervise() == 1
    assert popen.call_count == 1
