"""Tests for TaskScout MCP tools, open-task metadata lookup, and timing clearing."""

import importlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch
from uuid import UUID

SCRIPTS = Path(__file__).resolve().parents[1] / "taskscout" / "scripts"
sys.path.insert(0, str(SCRIPTS))


def load_taskscout_mcp():
    """Import taskscout_mcp with a minimal FastMCP stub if mcp is absent."""
    try:
        return importlib.import_module("taskscout_mcp")
    except ModuleNotFoundError:
        pass

    class _FastMCP:
        def __init__(self, *args, **kwargs):
            pass

        def tool(self, *args, **kwargs):
            return lambda fn: fn

    saved = {
        name: sys.modules.get(name)
        for name in (
            "mcp",
            "mcp.server",
            "mcp.server.fastmcp",
            "mcp.server.fastmcp.exceptions",
            "mcp.server.fastmcp.utilities",
            "mcp.server.fastmcp.utilities.types",
            "mcp.types",
            "pydantic",
        )
    }
    try:
        mcp_mod = ModuleType("mcp")
        server_mod = ModuleType("mcp.server")
        fastmcp_mod = ModuleType("mcp.server.fastmcp")
        fastmcp_mod.FastMCP = _FastMCP
        exc_mod = ModuleType("mcp.server.fastmcp.exceptions")
        exc_mod.ToolError = RuntimeError
        util_mod = ModuleType("mcp.server.fastmcp.utilities")
        types_util_mod = ModuleType("mcp.server.fastmcp.utilities.types")
        types_util_mod.Image = object
        mcp_types_mod = ModuleType("mcp.types")
        mcp_types_mod.TextContent = object
        pydantic_mod = ModuleType("pydantic")
        pydantic_mod.Field = lambda *args, **kwargs: None
        pydantic_mod.PositiveInt = int
        sys.modules.update({
            "mcp": mcp_mod,
            "mcp.server": server_mod,
            "mcp.server.fastmcp": fastmcp_mod,
            "mcp.server.fastmcp.exceptions": exc_mod,
            "mcp.server.fastmcp.utilities": util_mod,
            "mcp.server.fastmcp.utilities.types": types_util_mod,
            "mcp.types": mcp_types_mod,
            "pydantic": pydantic_mod,
        })
        return importlib.import_module("taskscout_mcp")
    finally:
        for name, mod in saved.items():
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod


MCP = load_taskscout_mcp()


class McpUpdateTimingToolTests(unittest.TestCase):
    def test_update_timing_sets_wait_and_clears_scheduled(self):
        uid = UUID("72301935-4287-4711-a1c9-ac86e2822080")
        with patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}), \
             patch.object(MCP, "run", return_value={"status": "ok"}) as mocked:
            result = MCP.update_timing(
                uid, "Swim 450 yards",
                reminder_date="2027-01-04",
                scheduled_date="clear",
            )
        self.assertEqual(result, {"status": "ok"})
        mocked.assert_called_once_with(
            MCP.WRITE, "modify", str(uid), "--expect-title", "Swim 450 yards",
            "--timezone", "America/Boise", "--wait", "2027-01-04", "--scheduled", "clear",
            key="task", expected=dict,
        )

    def test_update_timing_clear_only_allows_no_timezone_and_rejects_time(self):
        uid = UUID("72301935-4287-4711-a1c9-ac86e2822080")
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(MCP, "run", return_value={"status": "ok"}) as mocked:
            ok = MCP.update_timing(uid, "Swim 450 yards", scheduled_date="none")
        self.assertEqual(ok, {"status": "ok"})
        mocked.assert_called_once_with(
            MCP.WRITE, "modify", str(uid), "--expect-title", "Swim 450 yards",
            "--scheduled", "clear", key="task", expected=dict,
        )
        err = MCP.update_timing(uid, "Swim 450 yards", scheduled_date="clear", scheduled_time="09:00")
        self.assertEqual(err["status"], "error")

    def test_start_and_delete_tools_forward_verified_args(self):
        uid = UUID("72301935-4287-4711-a1c9-ac86e2822080")
        with patch.object(MCP, "run", return_value={"status": "ok"}) as mocked:
            MCP.start_task(uid, "Train in rope-climbing")
            MCP.delete_task(uid, "Get Claude Code")
        self.assertEqual(mocked.call_args_list[0].args, (
            MCP.WRITE, "modify", str(uid), "--expect-title=Train in rope-climbing", "--start",
        ))
        self.assertEqual(mocked.call_args_list[1].args, (
            MCP.WRITE, "delete", str(uid), "--expect-title=Get Claude Code",
        ))


@unittest.skipUnless(shutil.which("task"), "Taskwarrior is required")
class DisposableTimingAndMetadataTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "data").mkdir()
        (root / "sync").mkdir()
        rc = root / "taskrc"
        rc.write_text(f"data.location={root / 'data'}\nsync.local.server_dir={root / 'sync'}\n"
                      "confirmation=off\nhooks=off\n")
        self.env = dict(os.environ, TASKRC=str(rc), TASKDATA=str(root / "data"),
                        TASKSCOUT_SYNC="on", TASKSCOUT_TIMEZONE="America/Boise", TZ="America/Boise")

    def run_command(self, *command):
        return subprocess.run(command, env=self.env, capture_output=True, check=True, text=True).stdout

    def test_clear_scheduled_and_set_wait_persists_and_is_idempotent(self):
        title = "Swim 450 yards"
        self.run_command("task", "add", "scheduled:2027-01-04", "due:2027-01-10", "--", title)
        uuid = json.loads(self.run_command("task", "export"))[0]["uuid"]

        updated = json.loads(self.run_command(
            sys.executable, str(SCRIPTS / "write_task.py"), "modify", uuid,
            "--expect-title", title, "--timezone", "America/Boise",
            "--wait", "2027-01-04", "--scheduled", "clear",
        ))
        self.assertNotIn("scheduled", updated)
        self.assertIn("wait", updated)
        self.assertIn("due", updated)
        self.assertEqual(updated["confirmation"],
                         f"Updated *{title}* — wait: Monday, 2027-01-04; due: Sunday, 2027-01-10.")

        # Clearing an already-absent scheduled field and clearing wait restores pending status.
        cleared = json.loads(self.run_command(
            sys.executable, str(SCRIPTS / "write_task.py"), "modify", uuid,
            "--expect-title", title, "--wait", "clear", "--scheduled", "clear", "--due", "none",
        ))
        self.assertEqual(cleared["status"], "pending")
        for field in ("wait", "scheduled", "due"):
            self.assertNotIn(field, cleared)
        self.assertEqual(cleared["confirmation"], f"Updated *{title}*.")

    def test_find_open_returns_full_task_metadata(self):
        self.run_command(
            "task", "add", "project:fitness", "+swim", "priority:H",
            "scheduled:2027-01-04", "wait:2027-01-02", "--", "Swim 450 yards",
        )
        rows = json.loads(self.run_command(sys.executable, str(SCRIPTS / "find_open_tasks.py"), "Swim 450 yards"))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["project"], "fitness")
        self.assertEqual(row["tags"], ["swim"])
        self.assertEqual(row["priority"], "H")
        self.assertIn("scheduled", row)
        self.assertIn("wait", row)
