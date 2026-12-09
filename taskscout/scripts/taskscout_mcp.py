"""Expose TaskScout reports and verified writes to OpenCode."""

import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from pydantic import PositiveInt

mcp = FastMCP("taskscout")
SCRIPTS = Path(__file__).resolve().parent
WRITE = SCRIPTS / "write_task.py"


def run(helper: Path, *args: str, key: str, expected: type) -> dict:
    if helper.name not in ("task_reports.py", "lookup_aliases.py") and os.environ.get("TASKSCOUT_SYNC") == "off":
        return {"status": "error", "message": "This helper requires configured sync. Use the skill’s local-only CLI workflow."}
    try:
        result = subprocess.run(
            [sys.executable, str(helper), *args],
            capture_output=True, text=True, timeout=180,
        )
        if result.returncode:
            detail = result.stderr.strip() or result.stdout.strip()
            return {"status": "error", "message": detail or "TaskScout command failed."}
        data = json.loads(result.stdout)
        if not isinstance(data, expected):
            raise ValueError("Unexpected TaskScout response.")
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        return {"status": "error", "message": str(error)}
    if key == "task":
        message = data.pop("confirmation")
        return {"status": "ok", "reply_to_user": message, key: data}
    return {"status": "ok", key: data}


@mcp.tool()
def agenda() -> dict:
    """Sync Taskwarrior and return today's agenda by heading."""
    return run(SCRIPTS / "task_reports.py", "agenda", key="agenda", expected=dict)


@mcp.tool()
def next_tasks(limit: PositiveInt = 5) -> dict:
    """Sync Taskwarrior and return up to limit next tasks in report order."""
    return run(SCRIPTS / "task_reports.py", "next", "--limit", str(limit), key="tasks", expected=list)


@mcp.tool()
def add_undated(title: str) -> dict:
    """Add, sync, and verify one undated task or reminder. Use only for a new task, such as “Remind me to buy stamps”. A report of completed work never creates a task."""
    return run(WRITE, "add", "--", title, key="task", expected=dict)


@mcp.tool()
def add_with_details(
    title: str,
    deadline_day: str = "",
    deadline_time: str = "",
    reminder_day: str = "",
    reminder_time: str = "",
    prerequisite_uuid: UUID | None = None,
) -> dict:
    """Add, sync, and verify a task with a deadline, reminder, or prerequisite.

    Use only when the user intends a new task. Use a date field only when the user supplied a date. “Remind me” alone supplies no date.
    Days accept today, tomorrow, eoy, or YYYY-MM-DD. Pass times only if requested,
    as local HH:MM or HH:MM:SS. A prerequisite UUID must come from a verified result.
    """
    args = ["add"]
    if deadline_day or reminder_day or deadline_time or reminder_time:
        zone = os.environ.get("TASKSCOUT_TIMEZONE")
        if not zone:
            return {"status": "error", "message": "Set TASKSCOUT_TIMEZONE to the user's IANA time zone before adding timed tasks."}
        args.extend(["--timezone", zone])
    for flag, value in (
        ("--due", deadline_day), ("--due-time", deadline_time),
        ("--wait", reminder_day), ("--wait-time", reminder_time),
    ):
        if value:
            args.extend([flag, value])
    if prerequisite_uuid:
        args.extend(["--depends", str(prerequisite_uuid)])
    return run(WRITE, *args, "--", title, key="task", expected=dict)


@mcp.tool()
def find_open(title: str) -> dict:
    """Sync and find open tasks by title. Use the verified matching record’s UUID for an update or completion. A missing match never triggers an add."""
    result = run(SCRIPTS / "find_open_tasks.py", "--", title, key="tasks", expected=list)
    if len(result.get("tasks", ())) > 1:
        return {
            "status": "ambiguous",
            "candidates": [task["description"] for task in result["tasks"]],
            "message": "Ask which task the user means before updating.",
        }
    return result


@mcp.tool()
def rename_task(uuid: UUID, title: str) -> dict:
    """Rename an open task by its verified UUID, then sync and verify the new title."""
    return run(WRITE, "modify", str(uuid), f"--title={title}", key="task", expected=dict)


@mcp.tool()
def complete_task(uuid: UUID) -> dict:
    """Mark a verified existing task complete, sync, and return any newly unblocked tasks."""
    return run(WRITE, "done", str(uuid), key="task", expected=dict)


@mcp.tool()
def remember_lookup_alias(canonical: str, alias: str) -> dict:
    """Save equivalent action phrases in the private glossary only after the user explicitly approves the alias."""
    return run(SCRIPTS / "lookup_aliases.py", "--", canonical, alias, key="alias", expected=dict)


if __name__ == "__main__":
    mcp.run()
