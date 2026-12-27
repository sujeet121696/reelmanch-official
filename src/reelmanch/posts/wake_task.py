"""A Windows scheduled task that sends waiting posts when the app is closed.

The task starts at the times posts have to be sent, not every few minutes, because it may wake
the computer. So sync() has to run after every change to what is waiting. A start that was missed
because the computer was off is made up for once it is on again (StartWhenAvailable).

Element names: learn.microsoft.com/windows/win32/taskschd/task-scheduler-schema
"""

from __future__ import annotations

import logging
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from reelmanch.posts.ledger import data_dir
from reelmanch.posts.worker import next_runs

_log = logging.getLogger(__name__)
NAME = "ReelManch posts"
_MOST_STARTS = 48  # Windows takes no more triggers for one task
available = sys.platform == "win32"


class TaskError(RuntimeError):
    """Windows didn't take the task."""


def _marker() -> Path:
    return data_dir() / "wake-task-on"


def is_on() -> bool:
    return available and _marker().exists()


def turn_on() -> None:
    if not available:
        raise TaskError(
            "This works on Windows only. Elsewhere, let cron run `reelmanch worker --once` "
            "every few minutes."
        )
    _create()
    _marker().parent.mkdir(parents=True, exist_ok=True)
    _marker().touch()


def turn_off() -> None:
    if is_on():
        _schtasks("/Delete", "/TN", NAME, "/F")
        _marker().unlink(missing_ok=True)


def sync() -> None:
    """Set the task's start times to what is waiting now. Does nothing if the task is off."""
    if not is_on():
        return
    try:
        _create()
    except (TaskError, OSError, RuntimeError) as exc:
        # The posts are recorded and the open app still sends them.
        _log.warning("Couldn't update the Windows task: %s", exc)


def _create() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "task.xml"
        path.write_text(task_xml(next_runs()), encoding="utf-16")
        _schtasks("/Create", "/TN", NAME, "/XML", str(path), "/F")


def _schtasks(*args: str) -> None:
    result = subprocess.run(
        ["schtasks", *args], capture_output=True, encoding="utf-8", errors="replace"
    )
    if result.returncode != 0:
        raise TaskError((result.stderr or result.stdout).strip() or "schtasks failed.")


def _python() -> str:
    """The Python that runs without opening a console window, if there is one."""
    quiet = Path(sys.executable).with_name("pythonw.exe")
    return str(quiet if quiet.exists() else sys.executable)


def task_xml(starts: list[datetime]) -> str:
    # A start in the past would only count as missed, so "now" becomes a minute from now.
    soonest = datetime.now(UTC) + timedelta(minutes=1)
    triggers = "".join(
        "<TimeTrigger><StartBoundary>"
        f"{max(at, soonest).astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}"
        "</StartBoundary><Enabled>true</Enabled></TimeTrigger>"
        for at in starts[:_MOST_STARTS]
    )
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
<RegistrationInfo><Description>Sends posts that wait in ReelManch's queue.</Description>\
</RegistrationInfo>
<Triggers>{triggers}</Triggers>
<Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType>\
<RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
<Settings>
<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
<StartWhenAvailable>true</StartWhenAvailable>
<WakeToRun>true</WakeToRun>
<ExecutionTimeLimit>PT2H</ExecutionTimeLimit>
<RestartOnFailure><Interval>PT5M</Interval><Count>12</Count></RestartOnFailure>
</Settings>
<Actions Context="Author"><Exec><Command>{escape(_python())}</Command>\
<Arguments>-m reelmanch.cli worker --once</Arguments>\
<WorkingDirectory>{escape(str(data_dir()))}</WorkingDirectory></Exec></Actions>
</Task>
"""
