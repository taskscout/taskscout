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
            self.instructions = kwargs.get("instructions", "")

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
        prereq = UUID("11111111-2222-3333-4444-555555555555")
        with patch.object(MCP, "run", return_value={"status": "ok"}) as mocked:
            MCP.start_task(uid, "Train in rope-climbing")
            MCP.stop_task(uid, "Train in rope-climbing")
            MCP.delete_task(uid, "Get Claude Code")
            MCP.unlink_dependency(uid, prereq)
        self.assertEqual(mocked.call_args_list[0].args, (
            MCP.WRITE, "modify", str(uid), "--expect-title=Train in rope-climbing", "--start",
        ))
        self.assertEqual(mocked.call_args_list[1].args, (
            MCP.WRITE, "modify", str(uid), "--expect-title=Train in rope-climbing", "--stop",
        ))
        self.assertEqual(mocked.call_args_list[2].args, (
            MCP.WRITE, "delete", str(uid), "--expect-title=Get Claude Code",
        ))
        self.assertEqual(mocked.call_args_list[3].args, (
            MCP.WRITE, "unlink-dependency", str(uid), str(prereq),
        ))

    def test_find_open_and_find_closed_handle_single_and_ambiguous_matches(self):
        single = {"status": "ok", "tasks": [{"uuid": "1", "description": "Buy stamps"}]}
        multiple = {
            "status": "ok",
            "tasks": [
                {"uuid": "1", "description": "Buy stamps", "end": "2026-12-20"},
                {"uuid": "2", "description": "Buy stamps", "end": "2026-12-10"},
            ],
        }
        with patch.object(MCP, "run", side_effect=[single, multiple, multiple]) as mocked:
            self.assertEqual(MCP.find_open("Buy stamps"), single)
            open_ambig = MCP.find_open("Buy stamps")
            closed_ambig = MCP.find_closed("Buy stamps", "completed")
        self.assertEqual(open_ambig["status"], "ambiguous")
        self.assertEqual(open_ambig["candidates"], ["Buy stamps", "Buy stamps"])
        self.assertEqual(closed_ambig["status"], "ambiguous")
        self.assertEqual(closed_ambig["matches"], multiple["tasks"])
        self.assertIn("`end`", closed_ambig["message"])
        self.assertEqual(mocked.call_args_list[0].args, (MCP.SCRIPTS / "find_open_tasks.py", "--", "Buy stamps"))
        self.assertEqual(
            mocked.call_args_list[2].args,
            (MCP.SCRIPTS / "find_open_tasks.py", "--status", "completed", "--", "Buy stamps"),
        )

    def test_annotate_and_denotate_forward_and_validate(self):
        uid = UUID("72301935-4287-4711-a1c9-ac86e2822080")
        with patch.object(MCP, "run", return_value={"status": "ok"}) as mocked:
            MCP.annotate(uid, "Pay St Luke’s", "  Account #12345  ")
            MCP.denotate(uid, "Pay St Luke’s", "  Account  ")
        self.assertEqual(mocked.call_args_list[0].args, (
            MCP.WRITE, "modify", str(uid), "--expect-title=Pay St Luke’s", "--annotate", "Account #12345",
        ))
        self.assertEqual(mocked.call_args_list[1].args, (
            MCP.WRITE, "modify", str(uid), "--expect-title=Pay St Luke’s", "--denotate", "Account",
        ))
        self.assertEqual(MCP.annotate(uid, "Pay St Luke’s", "   ")["status"], "error")
        self.assertEqual(MCP.denotate(uid, "Pay St Luke’s", "   ")["status"], "error")

    def test_add_and_add_with_details_forward_and_validate_note(self):
        with patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}), \
             patch.object(MCP, "label_choices", return_value={"status": "ok", "enabled": False}), \
             patch.object(MCP, "run", return_value={"status": "ok"}) as mocked:
            MCP.add_undated("Check tax portal", note="  https://irs.gov/portal  ")
            MCP.add_with_details("Pay St Luke’s", deadline_date="today", project="church", note="  Account #12345  ")
        self.assertEqual(mocked.call_args_list[0].args, (
            MCP.WRITE, "add", "--annotate", "https://irs.gov/portal", "--", "Check tax portal",
        ))
        self.assertEqual(mocked.call_args_list[1].args, (
            MCP.WRITE, "add", "--timezone", "America/Boise", "--project", "church",
            "--annotate", "Account #12345", "--due", "today", "--", "Pay St Luke’s",
        ))
        self.assertEqual(MCP.add_undated("Check tax portal", note="   ")["status"], "error")
        self.assertEqual(MCP.add_with_details("Pay St Luke’s", deadline_date="today", note="   ")["status"], "error")

    def test_complete_forwards_optional_completed_date_and_requires_timezone(self):
        uid = UUID("72301935-4287-4711-a1c9-ac86e2822080")
        with patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}), \
             patch.object(MCP, "run", return_value={"status": "ok"}) as mocked:
            MCP.complete_task(uid)
            MCP.complete_task(uid, completed_date="2026-12-20")
        self.assertEqual(mocked.call_args_list[0].args, (MCP.WRITE, "done", str(uid)))
        self.assertEqual(mocked.call_args_list[1].args, (
            MCP.WRITE, "done", str(uid), "--date", "2026-12-20", "--timezone", "America/Boise",
        ))
        with patch.dict(os.environ, {}, clear=True):
            err = MCP.complete_task(uid, completed_date="2026-12-20")
        self.assertEqual(err["status"], "error")

    def test_query_forwards_filter_limit_and_details(self):
        with patch.object(MCP, "rendered_report", return_value={"status": "ok"}) as mocked:
            result = MCP.query(filter="project:home", limit=10, include_details=True)
        self.assertEqual(result, {"status": "ok"})
        mocked.assert_called_once_with(
            "query", "--filter=project:home", "--limit", "10", include_details=True,
        )

    def test_query_forwards_search_when_provided(self):
        with patch.object(MCP, "rendered_report", return_value={"status": "ok"}) as mocked:
            result = MCP.query(filter="project:home", limit=5, search="christmas")
        self.assertEqual(result, {"status": "ok"})
        mocked.assert_called_once_with(
            "query", "--filter=project:home", "--limit", "5", "--search=christmas",
            include_details=False,
        )

    def test_recent_forwards_scope_days_limit_and_details(self):
        with patch.object(MCP, "rendered_report", return_value={"status": "ok"}) as mocked:
            result = MCP.recent(days=3, project="home", tags=("errand",), limit=5, include_details=True, search="milk")
        self.assertEqual(result, {"status": "ok"})
        mocked.assert_called_once_with(
            "recent", "--days", "3", "--limit", "5", "--project", "home", "--tag", "errand", "--search=milk",
            include_details=True,
        )

        with patch.object(MCP, "rendered_report", return_value={"status": "ok"}) as mocked:
            ranged = MCP.recent(start_date="2026-12-10", end_date="2026-12-15", event="completed")
        self.assertEqual(ranged, {"status": "ok"})
        mocked.assert_called_once_with(
            "recent", "--days", "7", "--limit", "20", "--start-date=2026-12-10", "--end-date=2026-12-15",
            "--event=completed", include_details=False,
        )

    def test_confirmation_includes_weekday_only_for_upcoming_taskwarrior_week(self):
        from datetime import date
        from task_dates import confirmation

        today = date(2026, 12, 24)
        self.assertEqual(
            confirmation("Updated", "Task", {"wait_local": "2026-12-23T00:00:00-07:00"}, today=today),
            "Updated *Task* — wait: 2026-12-23.",
        )
        self.assertEqual(
            confirmation("Updated", "Task", {"due_local": "2026-12-24T23:59:59-07:00"}, date_only=("due_local",), today=today),
            "Updated *Task* — due: 2026-12-24.",
        )
        self.assertEqual(
            confirmation("Updated", "Task", {"wait_local": "2026-12-25T09:00:00-07:00"}, today=today),
            "Updated *Task* — wait: Friday, 2026-12-25 at 09:00.",
        )
        self.assertEqual(
            confirmation("Updated", "Task", {"scheduled_local": "2026-12-31T00:00:00-07:00"}, today=today),
            "Updated *Task* — scheduled: Thursday, 2026-12-31.",
        )
        self.assertEqual(
            confirmation("Updated", "Task", {"wait_local": "2027-01-04T00:00:00-07:00"}, today=today),
            "Updated *Task* — wait: 2027-01-04.",
        )

    def test_projects_forwards_scope_limit_and_details(self):
        with patch.object(MCP, "rendered_report", return_value={"status": "ok"}) as mocked:
            result = MCP.projects(project="home", limit=10, include_details=True)
            flagged = MCP.projects(stale_days=14, flagged_only=True)
        self.assertEqual(result, {"status": "ok"})
        self.assertEqual(flagged, {"status": "ok"})
        self.assertEqual(
            mocked.call_args_list[0].args,
            ("projects", "--limit", "10", "--project", "home"),
        )
        self.assertEqual(mocked.call_args_list[0].kwargs, {"include_details": True})
        self.assertEqual(
            mocked.call_args_list[1].args,
            ("projects", "--limit", "20", "--stale-days", "14", "--flagged-only"),
        )
        self.assertEqual(mocked.call_args_list[1].kwargs, {"include_details": False})

    def test_inspect_forwards_uuid_title_closed_details_and_validates(self):
        uid = UUID("72301935-4287-4711-a1c9-ac86e2822080")
        self.assertEqual(MCP.inspect_task()["status"], "error")
        self.assertEqual(MCP.inspect_task(title="   ")["status"], "error")
        with patch.object(MCP, "rendered_report", return_value={"status": "ok"}) as mocked:
            MCP.inspect_task(uuid=uid, include_details=True)
            MCP.inspect_task(title="  Buy stamps  ", include_closed=True)
        self.assertEqual(mocked.call_args_list[0].args, ("inspect", "--uuid", str(uid)))
        self.assertEqual(mocked.call_args_list[0].kwargs, {"include_details": True})
        self.assertEqual(mocked.call_args_list[1].args, ("inspect", "--title", "Buy stamps", "--include-closed"))
        self.assertEqual(mocked.call_args_list[1].kwargs, {"include_details": False})

    def test_dependencies_forwards_scope_limit_and_details_and_detects_cycles(self):
        uid = UUID("72301935-4287-4711-a1c9-ac86e2822080")
        with patch.object(MCP, "rendered_report", return_value={"status": "ok"}) as mocked:
            MCP.dependencies()
            MCP.dependencies(uuid=uid, include_details=True)
            MCP.dependencies(title="  Mail card  ")
            MCP.dependencies(project="  home ", limit=5)
        self.assertEqual(mocked.call_args_list[0].args, ("dependencies", "--limit", "10"))
        self.assertEqual(mocked.call_args_list[1].args, ("dependencies", "--limit", "10", "--uuid", str(uid)))
        self.assertEqual(mocked.call_args_list[1].kwargs, {"include_details": True})
        self.assertEqual(mocked.call_args_list[2].args, ("dependencies", "--limit", "10", "--title", "Mail card"))
        self.assertEqual(mocked.call_args_list[3].args, ("dependencies", "--limit", "5", "--project", "home"))

        import task_reports as REPORTS
        u1, u2, u3, u_miss = (
            "11111111-1111-4111-8111-111111111111",
            "22222222-2222-4222-8222-222222222222",
            "33333333-3333-4333-8333-333333333333",
            "44444444-4444-4444-8444-444444444444",
        )
        open_rows = [
            {"uuid": u1, "description": "Task A", "status": "pending", "depends": [u2]},
            {"uuid": u2, "description": "Task B", "status": "pending", "depends": [u1]},
            {"uuid": u3, "description": "Task C", "status": "pending", "depends": [u1, u_miss]},
        ]
        with patch.object(REPORTS, "export_rows", side_effect=[open_rows, []]):
            raw = REPORTS.dependencies_report("task", None)
        rendered = REPORTS.render_dependencies(raw)
        self.assertEqual(len(rendered["cycles"]), 1)
        self.assertEqual(rendered["cycle_blocked_count"], 3)
        self.assertEqual(len(rendered["dangling"]), 1)
        self.assertEqual(rendered["dangling"][0]["reason"], "missing")
        self.assertIn("**Dependency cycles**", rendered["reply_to_user"])
        self.assertIn("3 open tasks cannot become actionable until cycles are broken", rendered["reply_to_user"])
        self.assertIn("**Dangling links**", rendered["reply_to_user"])
        self.assertIn(u_miss, rendered["reply_to_user"])

    def test_hygiene_forwards_scope_thresholds_limit_and_details(self):
        with patch.object(MCP, "rendered_report", return_value={"status": "ok"}) as mocked:
            MCP.hygiene()
            MCP.hygiene(project="  home ", due_days=14, stale_days=45, limit=3, include_details=True)
        self.assertEqual(
            mocked.call_args_list[0].args,
            ("hygiene", "--days", "7", "--stale-days", "30", "--limit", "10"),
        )
        self.assertEqual(mocked.call_args_list[0].kwargs, {"include_details": False})
        self.assertEqual(
            mocked.call_args_list[1].args,
            ("hygiene", "--days", "14", "--stale-days", "45", "--limit", "3", "--project", "home"),
        )
        self.assertEqual(mocked.call_args_list[1].kwargs, {"include_details": True})

        import project_metadata as PM
        with tempfile.TemporaryDirectory() as tmpdir, \
             patch.dict(os.environ, {"TASKSCOUT_LABELS": str(Path(tmpdir) / "labels.json")}), \
             patch.object(PM, "task_rows", return_value=[]):
            with self.assertRaises(ValueError) as ctx:
                PM.update("gridscout", snooze_days=7)
            self.assertIn("No task uses project 'gridscout'", str(ctx.exception))
            with self.assertRaises(ValueError) as ctx:
                PM.update("gridscout", finish_condition="2027-01-01")
            self.assertIn("Provide a purpose and a finite or perpetual intention", str(ctx.exception))
            saved = PM.update("gridscout", meaning="Open-source software products", intention="perpetual")
            self.assertEqual(saved["meaning"], "Open-source software products")
            self.assertNotIn("observed", saved)

    def test_update_project_and_explicit_new_project_adds_forward_project(self):
        uid = UUID("72301935-4287-4711-a1c9-ac86e2822080")
        glossary = {"status": "ok", "enabled": True, "projects": [{"name": "finance", "meaning": ""}], "tags": []}
        mock_ok = {
            "status": "ok",
            "task": {"recur": "P1Y", "created": True},
            "reply_to_user": "Added.",
            "reply_to_user_bullet": "- Added.",
        }
        with patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}), \
             patch.object(MCP, "label_choices", return_value=glossary), \
             patch.object(MCP, "run", return_value=mock_ok) as mocked:
            MCP.add_undated("Draft roadmap", project="taskscout")
            MCP.add_with_details("Register LLC", deadline_date="2027-01-10", project="taskscout")
            MCP.ensure_recurring_reminder("File annual LLC report", "P1Y", "fixed",
                                          first_due_date="2027-01-31", project="taskscout")
            MCP.update_project(uid, "File annual LLC report", "taskscout")
            MCP.update_project(uid, "File annual LLC report", "none")
        self.assertEqual(mocked.call_args_list[0].args, (
            MCP.WRITE, "add", "--project", "taskscout", "--", "Draft roadmap",
        ))
        self.assertEqual(mocked.call_args_list[1].args, (
            MCP.WRITE, "add", "--timezone", "America/Boise", "--project", "taskscout",
            "--due", "2027-01-10", "--", "Register LLC",
        ))
        self.assertEqual(mocked.call_args_list[2].args, (
            MCP.WRITE, "add", "--iter=P1Y", "--repeat-type", "fixed", "--due", "2027-01-31",
            "--timezone", "America/Boise", "--project", "taskscout", "--", "File annual LLC report",
        ))
        self.assertEqual(mocked.call_args_list[3].args, (
            MCP.WRITE, "modify", str(uid), "--expect-title=File annual LLC report", "--project=taskscout",
        ))
        self.assertEqual(mocked.call_args_list[4].args, (
            MCP.WRITE, "modify", str(uid), "--expect-title=File annual LLC report", "--project=clear",
        ))
        self.assertEqual(MCP.update_project(uid, "Task", "   ")["status"], "error")
        with patch.object(MCP, "label_choices", return_value=glossary):
            prompt = MCP.pending_label_selection(None, False)
            self.assertEqual(prompt["status"], "needs_labels")
            self.assertNotIn("save_project_metadata", prompt["message"])
            self.assertIsNone(MCP.pending_label_selection(None, False, project="sec.locksport"))
            self.assertIsNone(MCP.pending_label_selection(["urgent"], False, project="sec.locksport"))

    def test_priority_tools_forward_priority_and_clear(self):
        uid = UUID("72301935-4287-4711-a1c9-ac86e2822080")
        glossary = {"status": "ok", "enabled": True, "projects": [{"name": "church", "meaning": ""}], "tags": []}
        mock_ok = {
            "status": "ok",
            "task": {"iter": "P1D", "created": True},
            "reply_to_user": "Added.",
            "reply_to_user_bullet": "- Added.",
        }
        with patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}), \
             patch.object(MCP, "label_choices", return_value=glossary), \
             patch.object(MCP, "run", return_value=dict(mock_ok)) as mocked:
            MCP.add_undated("Pay St Luke’s", labels=["church"], priority="H")
            MCP.add_with_details("Pay St Luke’s", deadline_date="today", labels=["church"], priority="M")
            MCP.ensure_rolling_reminder("Play chess", "P1D", no_auto_labels=True, priority="L")
            MCP.update_priority(uid, "Pay St Luke’s", "H")
            MCP.update_priority(uid, "Pay St Luke’s", "clear")
        self.assertEqual(mocked.call_args_list[0].args, (
            MCP.WRITE, "add", "--priority", "H", "--labels", "church", "--", "Pay St Luke’s",
        ))
        self.assertEqual(mocked.call_args_list[1].args, (
            MCP.WRITE, "add", "--timezone", "America/Boise", "--priority", "M",
            "--due", "today", "--labels", "church", "--", "Pay St Luke’s",
        ))
        self.assertEqual(mocked.call_args_list[2].args, (
            MCP.WRITE, "add", "--iter=P1D", "--repeat-type", "chained", "--due", "today",
            "--timezone", "America/Boise", "--no-auto-labels", "--priority", "L", "--", "Play chess",
        ))
        self.assertEqual(mocked.call_args_list[3].args, (
            MCP.WRITE, "modify", str(uid), "--expect-title=Pay St Luke’s", "--priority=H",
        ))
        self.assertEqual(mocked.call_args_list[4].args, (
            MCP.WRITE, "modify", str(uid), "--expect-title=Pay St Luke’s", "--priority=clear",
        ))

    def test_update_tags_forwards_and_validates(self):
        uid = UUID("72301935-4287-4711-a1c9-ac86e2822080")
        mock_ok = {"status": "ok", "task": {"uuid": str(uid)}, "reply_to_user": "Updated.", "reply_to_user_bullet": "- Updated."}
        with patch.object(MCP, "run", return_value=dict(mock_ok)) as mocked:
            MCP.update_tags(uid, "Buy stamps", add_tags=["errands", "home", "errands"], remove_tags=["old"])
            MCP.update_tags(uid, "Buy stamps", clear_tags=True)
            MCP.update_tags(uid, "Buy stamps", add_tags=["next"], clear_tags=True)
        self.assertEqual(mocked.call_args_list[0].args, (
            MCP.WRITE, "modify", str(uid), "--expect-title=Buy stamps",
            "--add-tag", "errands", "--add-tag", "home", "--remove-tag", "old",
        ))
        self.assertEqual(mocked.call_args_list[1].args, (
            MCP.WRITE, "modify", str(uid), "--expect-title=Buy stamps", "--clear-tags",
        ))
        self.assertEqual(mocked.call_args_list[2].args, (
            MCP.WRITE, "modify", str(uid), "--expect-title=Buy stamps", "--clear-tags", "--add-tag", "next",
        ))
        self.assertEqual(MCP.update_tags(uid, "Buy stamps")["status"], "error")
        self.assertEqual(MCP.update_tags(uid, "Buy stamps", remove_tags=["a"], clear_tags=True)["status"], "error")
        self.assertEqual(MCP.update_tags(uid, "Buy stamps", add_tags=["a"], remove_tags=["a"])["status"], "error")
        self.assertEqual(MCP.update_tags(uid, "Buy stamps", add_tags=["+errands"])["status"], "error")

    def test_ensure_recurring_and_rolling_reminder_forward_wait_timing(self):
        glossary = {"status": "ok", "enabled": True, "projects": [{"name": "health", "meaning": ""}], "tags": []}
        mock_ok = {
            "status": "ok",
            "task": {"iter": "P1Y", "created": True},
            "reply_to_user": "Added.",
            "reply_to_user_bullet": "- Added.",
        }
        with patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}), \
             patch.object(MCP, "label_choices", return_value=glossary), \
             patch.object(MCP, "run", return_value=dict(mock_ok)) as mocked:
            MCP.ensure_recurring_reminder(
                "Get flu shot", "P1Y", "fixed",
                first_due_date="2027-10-15", labels=["health"],
                reminder_date="2027-09-01", reminder_time="08:30",
            )
            MCP.ensure_rolling_reminder(
                "Review budget", "P1M", no_auto_labels=True, reminder_date="2027-02-01",
                note="https://budget.example.com",
            )
        self.assertEqual(mocked.call_args_list[0].args, (
            MCP.WRITE, "add", "--iter=P1Y", "--repeat-type", "fixed",
            "--due", "2027-10-15", "--timezone", "America/Boise",
            "--wait", "2027-09-01", "--wait-time", "08:30", "--labels", "health", "--", "Get flu shot",
        ))
        self.assertEqual(mocked.call_args_list[1].args, (
            MCP.WRITE, "add", "--iter=P1M", "--repeat-type", "chained",
            "--due", "2027-02-01", "--timezone", "America/Boise",
            "--wait", "2027-02-01", "--no-auto-labels", "--annotate", "https://budget.example.com",
            "--", "Review budget",
        ))
        self.assertEqual(
            MCP.ensure_recurring_reminder("Get flu shot", "P1Y", "fixed", reminder_time="08:30")["status"],
            "error",
        )
        self.assertEqual(
            MCP.ensure_recurring_reminder("Get flu shot", "P1Y", "fixed", note="   ")["status"],
            "error",
        )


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
                        TASKSCOUT_LABELS=str(root / "labels.json"),
                        TASKSCOUT_SYNC="on", TASKSCOUT_TIMEZONE="America/Boise", TZ="America/Boise")

    def run_command(self, *command):
        return subprocess.run(command, env=self.env, capture_output=True, check=True, text=True).stdout

    def test_clear_scheduled_and_set_wait_persists_and_is_idempotent(self):
        from datetime import date, datetime
        from zoneinfo import ZoneInfo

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
        today = datetime.now(ZoneInfo("America/Boise")).date()
        wait_day = "Monday, 2027-01-04" if 1 <= (date(2027, 1, 4) - today).days <= 7 else "2027-01-04"
        due_day = "Sunday, 2027-01-10" if 1 <= (date(2027, 1, 10) - today).days <= 7 else "2027-01-10"
        self.assertEqual(updated["confirmation"],
                         f"Updated *{title}* — wait: {wait_day}; due: {due_day}.")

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

    def test_find_open_fallback_handles_intervening_words_and_inflections(self):
        self.run_command("task", "add", "--", "Reapply for AWS startup credits")
        self.run_command("task", "add", "--", "Buy Urban Air pass")
        self.run_command("task", "add", "--", "Schedule eye doctor")
        lookup = (sys.executable, str(SCRIPTS / "find_open_tasks.py"))
        for query in ("Reapply for AWS credits", "AWS credits", "AWS credit", "reapplied for AWS"):
            rows = json.loads(self.run_command(*lookup, query))
            self.assertEqual([row["description"] for row in rows], ["Reapply for AWS startup credits"], query)
        partial = json.loads(self.run_command(*lookup, "Buy Urban Air ticket"))
        self.assertEqual([row["description"] for row in partial], ["Buy Urban Air pass"])
        self.assertEqual(json.loads(self.run_command(*lookup, "Schedule dentist appointment")), [])
        self.assertEqual(json.loads(self.run_command(*lookup, "Nonexistent task")), [])

    def test_unlink_dependency_preserves_other_prerequisites_and_is_idempotent(self):
        self.run_command("task", "add", "--", "Prerequisite one")
        self.run_command("task", "add", "--", "Prerequisite two")
        rows = json.loads(self.run_command("task", "export"))
        p1 = next(row["uuid"] for row in rows if row["description"] == "Prerequisite one")
        p2 = next(row["uuid"] for row in rows if row["description"] == "Prerequisite two")
        self.run_command("task", "add", f"depends:{p1},{p2}", "--", "Target task")
        target = next(row["uuid"] for row in json.loads(self.run_command("task", "export"))
                      if row["description"] == "Target task")

        writer = (sys.executable, str(SCRIPTS / "write_task.py"), "unlink-dependency")
        first = json.loads(self.run_command(*writer, target, p1))
        self.assertEqual(first.get("depends"), [p2])
        self.assertEqual(first["confirmation"], "*Target task* — no longer depends on: *Prerequisite one*.")

        again = json.loads(self.run_command(*writer, target, p1))
        self.assertEqual(again.get("depends"), [p2])

        last = json.loads(self.run_command(*writer, target, p2))
        self.assertNotIn("depends", last)

    def test_query_filters_renders_metadata_caps_limit_and_rejects_unsafe_tokens(self):
        self.run_command("task", "add", "project:fitness", "+swim", "priority:H", "due:2027-01-10", "--", "Swim 450 yards")
        self.run_command("task", "add", "project:fitness", "wait:2027-01-05", "--", "Rest knees")
        self.run_command("task", "add", "--", "Buy stamps")

        reporter = (sys.executable, str(SCRIPTS / "task_reports.py"), "query", "--render-report")
        fitness = json.loads(self.run_command(*reporter, "--filter=project:fitness"))
        self.assertEqual(fitness["count"], 2)
        self.assertEqual([t["description"] for t in fitness["tasks"]], ["Swim 450 yards", "Rest knees"])
        self.assertIn("Swim 450 yards — project: `fitness` · tags: `+swim` · priority: H · due: 2027-01-10", fitness["reply_to_user"])
        self.assertIn("Rest knees — status: waiting · project: `fitness` · wait: 2027-01-05", fitness["reply_to_user"])

        projectless = json.loads(self.run_command(*reporter, "--filter=project:"))
        self.assertEqual([t["description"] for t in projectless["tasks"]], ["Buy stamps"])

        capped = json.loads(self.run_command(*reporter, "--limit", "1"))
        self.assertEqual(capped["count"], 3)
        self.assertEqual(len(capped["tasks"]), 1)
        self.assertTrue(capped["reply_to_user"].endswith("- ... and 2 more"))

        empty = json.loads(self.run_command(*reporter, "--filter=+NONEXISTENT"))
        self.assertEqual(empty["count"], 0)
        self.assertEqual(empty["reply_to_user"], "No matching tasks.")

        bad = subprocess.run([*reporter, "--filter=limit:5"], env=self.env, capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)

    def test_query_defaults_to_open_and_supports_case_insensitive_search(self):
        self.run_command("task", "add", "project:rec.xmas2026", "+xmas", "--", "Build gingerbread house")
        self.run_command("task", "add", "project:rec.xmas2026", "--", "Visit live nativity")
        self.run_command("task", "add", "project:errands", "--", "Pick up café beans")
        rows = json.loads(self.run_command("task", "export"))
        nativity = next(row["uuid"] for row in rows if row["description"] == "Visit live nativity")
        self.run_command("task", nativity, "done")

        reporter = (sys.executable, str(SCRIPTS / "task_reports.py"), "query", "--render-report")
        open_xmas = json.loads(self.run_command(*reporter, "--filter=project:rec.xmas2026"))
        self.assertEqual([t["description"] for t in open_xmas["tasks"]], ["Build gingerbread house"])

        closed_xmas = json.loads(self.run_command(*reporter, "--filter=status:completed project:rec.xmas2026"))
        self.assertEqual([t["description"] for t in closed_xmas["tasks"]], ["Visit live nativity"])

        by_search = json.loads(self.run_command(*reporter, "--search=xmas house"))
        self.assertEqual([t["description"] for t in by_search["tasks"]], ["Build gingerbread house"])
        self.assertEqual(by_search["search"], "xmas house")

        by_accent = json.loads(self.run_command(*reporter, "--search=CAFE"))
        self.assertEqual([t["description"] for t in by_accent["tasks"]], ["Pick up café beans"])

        or_filter = json.loads(self.run_command(*reporter, "--filter=project:rec.xmas2026 or project:errands"))
        self.assertEqual(
            {t["description"] for t in or_filter["tasks"]},
            {"Build gingerbread house", "Pick up café beans"},
        )

    def test_recent_activity_groups_sorts_scopes_and_caps_limit(self):
        self.run_command("task", "add", "project:home", "+errand", "--", "Buy milk")
        self.run_command("task", "add", "project:work", "--", "Ship feature")
        self.run_command("task", "add", "project:home", "--", "Paint fence")
        self.run_command("task", "add", "project:home", "--", "Old mistake")
        rows = json.loads(self.run_command("task", "export"))
        by_name = {row["description"]: row["uuid"] for row in rows}
        self.run_command("task", by_name["Buy milk"], "done")
        self.run_command("task", by_name["Ship feature"], "start")
        self.run_command("task", by_name["Old mistake"], "delete")

        reporter = (sys.executable, str(SCRIPTS / "task_reports.py"), "recent", "--render-report")
        full = json.loads(self.run_command(*reporter, "--days", "1"))
        self.assertEqual(full["count"], 4)
        self.assertEqual([t["description"] for t in full["activity"]["Completed"]], ["Buy milk"])
        self.assertEqual([t["description"] for t in full["activity"]["Started"]], ["Ship feature"])
        self.assertEqual([t["description"] for t in full["activity"]["Added"]], ["Paint fence"])
        self.assertEqual([t["description"] for t in full["activity"]["Deleted"]], ["Old mistake"])
        self.assertIn("**Completed**\n\n- Buy milk — project: `home` · tags: `+errand` · completed:", full["reply_to_user"])
        self.assertIn("**Deleted**\n\n- Old mistake — project: `home` · deleted:", full["reply_to_user"])

        scoped = json.loads(self.run_command(*reporter, "--project", "home", "--tag", "errand"))
        self.assertEqual(scoped["count"], 1)
        self.assertEqual([t["description"] for t in scoped["activity"]["Completed"]], ["Buy milk"])

        capped = json.loads(self.run_command(*reporter, "--limit", "2"))
        self.assertEqual(capped["count"], 4)
        self.assertEqual(sum(len(v) for v in capped["activity"].values()), 2)
        self.assertTrue(capped["reply_to_user"].endswith("- ... and 2 more"))

        empty = json.loads(self.run_command(*reporter, "--project", "nonexistent"))
        self.assertEqual(empty["count"], 0)
        self.assertEqual(empty["reply_to_user"], "No recent task activity.")

        completed_only = json.loads(self.run_command(*reporter, "--event", "completed", "--limit", "1"))
        self.assertEqual(completed_only["event"], "completed")
        self.assertEqual(completed_only["count"], 1)
        self.assertEqual(list(completed_only["activity"]), ["Completed"])
        self.assertEqual([t["description"] for t in completed_only["activity"]["Completed"]], ["Buy milk"])

        bad_mode = subprocess.run(
            [sys.executable, str(SCRIPTS / "task_reports.py"), "next", "--event", "completed"],
            env=self.env, text=True, capture_output=True, check=False,
        )
        self.assertNotEqual(bad_mode.returncode, 0)

    def test_recent_activity_supports_case_insensitive_search(self):
        self.run_command("task", "add", "project:rec", "--", "Play chess")
        self.run_command("task", "add", "project:home", "--", "Pick up café beans")
        rows = json.loads(self.run_command("task", "export"))
        chess_uuid = next(row["uuid"] for row in rows if row["description"] == "Play chess")
        self.run_command("task", chess_uuid, "done")

        reporter = (sys.executable, str(SCRIPTS / "task_reports.py"), "recent", "--render-report")
        matched = json.loads(self.run_command(*reporter, "--days", "1", "--search", "CHESS", "--limit", "1"))
        self.assertEqual(matched["count"], 1)
        self.assertEqual(matched["search"], "CHESS")
        self.assertEqual([t["description"] for t in matched["activity"]["Completed"]], ["Play chess"])

        accented = json.loads(self.run_command(*reporter, "--days", "1", "--search", "cafe"))
        self.assertEqual(accented["count"], 1)
        self.assertEqual([t["description"] for t in accented["activity"]["Added"]], ["Pick up café beans"])

        missed = json.loads(self.run_command(*reporter, "--days", "1", "--search", "dentist"))
        self.assertEqual(missed["count"], 0)
        self.assertEqual(missed["reply_to_user"], "No recent task activity.")

        from datetime import datetime
        from zoneinfo import ZoneInfo
        today_str = datetime.now(ZoneInfo("America/Boise")).date().isoformat()
        dated = json.loads(self.run_command(*reporter, "--start-date", today_str, "--end-date", today_str))
        self.assertEqual(dated["count"], 2)
        self.assertEqual(dated["start_date"], today_str)
        self.assertEqual(dated["end_date"], today_str)
        self.assertEqual(dated["days"], 1)

        past = json.loads(self.run_command(*reporter, "--start-date", "2020-01-01", "--end-date", "2020-01-02"))
        self.assertEqual(past["count"], 0)
        self.assertEqual(past["reply_to_user"], "No task activity between 2020-01-01 and 2020-01-02.")

    def test_projects_report_summarizes_counts_next_action_blocked_and_unassigned(self):
        self.run_command("task", "add", "project:home", "due:2020-01-01", "--", "Fix leaky faucet")
        self.run_command("task", "add", "project:home", "--", "Paint trim")
        self.run_command("task", "add", "project:taxes", "wait:2030-01-01", "--", "File return")
        self.run_command("task", "add", "project:taxes", "--", "Gather receipts")
        rows = json.loads(self.run_command("task", "export"))
        receipts_uuid = next(r["uuid"] for r in rows if r["description"] == "Gather receipts")
        self.run_command("task", receipts_uuid, "modify", f"depends:{next(r['uuid'] for r in rows if r['description'] == 'File return')}")
        self.run_command("task", "add", "--", "Buy stamps")

        reporter = (sys.executable, str(SCRIPTS / "task_reports.py"), "projects", "--render-report")
        full = json.loads(self.run_command(*reporter))
        self.assertEqual(full["count"], 2)
        self.assertEqual(full["unassigned_count"], 1)
        self.assertEqual([p["project"] for p in full["projects"]], ["home", "taxes"])
        home, taxes = full["projects"]
        self.assertEqual((home["open_count"], home["overdue_count"], home["ready_count"]), (2, 1, 2))
        self.assertEqual(home["next_action"]["description"], "Fix leaky faucet")
        self.assertEqual((taxes["open_count"], taxes["ready_count"], taxes["blocked_count"], taxes["waiting_count"]), (2, 0, 1, 1))
        self.assertIsNone(taxes["next_action"])
        self.assertIn("- `home` — 2 open · 1 overdue · next: *Fix leaky faucet* (due: 2020-01-01)", full["reply_to_user"])
        self.assertIn("- `taxes` — 2 open · no ready action (1 blocked, 1 waiting)", full["reply_to_user"])
        self.assertIn("Unassigned (no project): 1 open.", full["reply_to_user"])

        scoped = json.loads(self.run_command(*reporter, "--project", "taxes"))
        self.assertEqual(scoped["count"], 1)
        self.assertEqual(scoped["unassigned_count"], 0)

        capped = json.loads(self.run_command(*reporter, "--limit", "1"))
        self.assertEqual(capped["count"], 2)
        self.assertEqual(len(capped["projects"]), 1)
        self.assertTrue("- ... and 1 more" in capped["reply_to_user"])

        empty = json.loads(self.run_command(*reporter, "--project", "nonexistent"))
        self.assertEqual(empty["count"], 0)
        self.assertEqual(empty["reply_to_user"], "No open projects.")

    def test_find_open_matches_irregular_verb_forms(self):
        self.run_command("task", "add", "--", "Grind heels")
        self.run_command("task", "add", "--", "Buy Urban Air pass")
        self.run_command("task", "add", "--", "Ground beef")
        lookup = (sys.executable, str(SCRIPTS / "find_open_tasks.py"))
        for query in ("Ground heels", "I ground my heels"):
            rows = json.loads(self.run_command(*lookup, query))
            self.assertEqual([row["description"] for row in rows], ["Grind heels"], query)
        bought = json.loads(self.run_command(*lookup, "Bought Urban Air pass"))
        self.assertEqual([row["description"] for row in bought], ["Buy Urban Air pass"])
        beef = json.loads(self.run_command(*lookup, "ground beef"))
        self.assertEqual([row["description"] for row in beef], ["Ground beef"])

    def test_add_with_new_project_and_modify_project_on_iterative_task(self):
        writer = (sys.executable, str(SCRIPTS / "write_task.py"))
        created = json.loads(self.run_command(
            *writer, "add", "--iter=P1Y", "--repeat-type", "fixed",
            "--due", "2027-01-31", "--timezone", "America/Boise",
            "--project", "taskscout", "File annual LLC report",
        ))
        self.assertEqual(created["project"], "taskscout")
        self.assertEqual(created["status"], "iterative")
        self.assertEqual(
            created["confirmation"],
            "Added *File annual LLC report* — project: `taskscout`; wait: 2026-02-01; due: 2027-01-31.",
        )

        moved = json.loads(self.run_command(
            *writer, "modify", created["uuid"],
            "--expect-title", "File annual LLC report", "--project", "compliance",
        ))
        self.assertEqual(moved["project"], "compliance")
        self.assertEqual(moved["status"], "iterative")
        self.assertEqual(moved["iter"], "P1Y")
        self.assertEqual(moved["confirmation"], "Updated *File annual LLC report* — project: `compliance`.")

        cleared = json.loads(self.run_command(
            *writer, "modify", created["uuid"],
            "--expect-title", "File annual LLC report", "--project", "clear",
        ))
        self.assertNotIn("project", cleared)
        self.assertEqual(cleared["confirmation"], "Updated *File annual LLC report* — project: cleared.")

    def test_inspect_task_shows_metadata_dependencies_unlocks_timeline_and_closed(self):
        self.run_command("task", "add", "--", "Buy stamps")
        rows = json.loads(self.run_command("task", "export"))
        stamps_uuid = next(r["uuid"] for r in rows if r["description"] == "Buy stamps")
        self.run_command(
            "task", "add", "project:home", "+card", "priority:H", "due:2027-01-10",
            f"depends:{stamps_uuid}", "--", "Mail thank-you card",
        )
        rows = json.loads(self.run_command("task", "export"))
        card_uuid = next(r["uuid"] for r in rows if r["description"] == "Mail thank-you card")
        self.run_command("task", card_uuid, "annotate", "Check return address")
        self.run_command("task", card_uuid, "start")
        self.run_command("task", "add", f"depends:{card_uuid}", "--", "Confirm delivery")
        self.run_command("task", "add", "project:rec.xmas2026", "--", "Visit live nativity")
        self.run_command("task", "add", "--", "Review draft A")
        self.run_command("task", "add", "--", "Review draft B")
        rows = json.loads(self.run_command("task", "export"))
        nativity_uuid = next(r["uuid"] for r in rows if r["description"] == "Visit live nativity")
        self.run_command("task", nativity_uuid, "done")

        inspector = (sys.executable, str(SCRIPTS / "task_reports.py"), "inspect", "--render-report")
        card = json.loads(self.run_command(*inspector, "--title", "Mail thank-you card"))
        self.assertTrue(card["found"])
        self.assertEqual(card["task"]["uuid"], card_uuid)
        self.assertEqual(card["task"]["blocked_by"], ["Buy stamps"])
        self.assertEqual(card["task"]["unlocks"], ["Confirm delivery"])
        reply = card["reply_to_user"]
        self.assertIn("**Mail thank-you card**", reply)
        self.assertIn("Status: pending · project: `home` · tags: `+card` · priority: H", reply)
        self.assertIn("Timing: due: 2027-01-10", reply)
        self.assertIn("- Depends on: *Buy stamps*", reply)
        self.assertIn("- Unlocks: *Confirm delivery*", reply)
        self.assertIn("- Timeline: added: ", reply)
        self.assertIn("started: ", reply)
        self.assertIn("Check return address", reply)

        detailed = json.loads(self.run_command(*inspector, "--uuid", card_uuid, "--task-records"))
        self.assertEqual(detailed["task"]["project"], "home")
        self.assertEqual(detailed["task"]["annotations"][0]["description"], "Check return address")

        missing_closed = json.loads(self.run_command(*inspector, "--title", "Visit live nativity"))
        self.assertFalse(missing_closed["found"])
        self.assertEqual(missing_closed["reply_to_user"], "No matching task found.")

        with_closed = json.loads(self.run_command(*inspector, "--title", "Visit live nativity", "--include-closed"))
        self.assertTrue(with_closed["found"])
        self.assertEqual(with_closed["task"]["status"], "completed")
        self.assertIn("completed:", with_closed["reply_to_user"])

        by_uuid_closed = json.loads(self.run_command(*inspector, "--uuid", nativity_uuid))
        self.assertTrue(by_uuid_closed["found"])
        self.assertEqual(by_uuid_closed["task"]["uuid"], nativity_uuid)

        ambiguous = json.loads(self.run_command(*inspector, "--title", "Review draft"))
        self.assertFalse(ambiguous["found"])
        self.assertTrue(ambiguous["ambiguous"])
        self.assertEqual(set(ambiguous["candidates"]), {"Review draft A", "Review draft B"})
        self.assertTrue(ambiguous["reply_to_user"].startswith("Multiple tasks match:\n\n- Review draft"))

    def test_recurring_wait_and_title_linter_leading_digit(self):
        writer = (sys.executable, str(SCRIPTS / "write_task.py"))
        added = json.loads(self.run_command(
            *writer, "add", "--no-auto-labels", "--timezone", "America/Boise",
            "--iter=P1Y", "--repeat-type", "fixed",
            "--wait", "2027-09-01", "--due", "2027-10-15", "--", "Get flu shot",
        ))
        self.assertEqual(added["wait_local"], "2027-09-01T00:00:00-06:00")
        self.assertEqual(added["due_local"], "2027-10-15T23:59:59-06:00")
        self.assertEqual(added["confirmation"], "Added *Get flu shot* — wait: 2027-09-01; due: 2027-10-15.")

        invalid = subprocess.run(
            [*writer, "add", "--no-auto-labels", "--timezone", "America/Boise",
             "--iter=P1Y", "--repeat-type", "fixed",
             "--wait", "2027-10-20", "--due", "2027-10-15", "--", "Bad wait order"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("cannot be after the first deadline", invalid.stderr)

        linter = str(SCRIPTS.parent / "hooks" / "on-add-task-linter")
        ok = subprocess.run(
            [sys.executable, linter],
            input=json.dumps({"description": "3-D print bases for the junior detective pawns"}),
            capture_output=True, text=True,
        )
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        bad = subprocess.run(
            [sys.executable, linter],
            input=json.dumps({"description": "buy milk"}),
            capture_output=True, text=True,
        )
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("uppercase letter", bad.stdout)

    def test_dependencies_report_analyzes_blockers_shortest_path_and_dangling(self):
        self.run_command("task", "add", "project:home", "--", "Get address")
        self.run_command("task", "add", "project:home", "--", "Buy stamps")
        self.run_command("task", "add", "project:home", "--", "Done prep")
        self.run_command("task", "add", "project:home", "--", "Cancelled prep")
        self.run_command("task", "add", "project:clean", "--", "Standalone chore")
        rows = json.loads(self.run_command("task", "export"))
        by_desc = {r["description"]: r["uuid"] for r in rows}

        self.run_command("task", by_desc["Done prep"], "done")
        self.run_command("task", by_desc["Cancelled prep"], "delete")
        self.run_command("task", "add", "project:home", f"depends:{by_desc['Get address']}", "--", "Address card")
        rows = json.loads(self.run_command("task", "export"))
        addr_card_uuid = next(r["uuid"] for r in rows if r["description"] == "Address card")

        self.run_command(
            "task", "add", "project:home",
            f"depends:{by_desc['Buy stamps']},{addr_card_uuid},{by_desc['Done prep']}",
            "--", "Mail thank-you card",
        )
        rows = json.loads(self.run_command("task", "export"))
        mail_uuid = next(r["uuid"] for r in rows if r["description"] == "Mail thank-you card")

        self.run_command("task", "add", "project:home", f"depends:{mail_uuid}", "--", "Confirm delivery")
        self.run_command("task", "add", "project:home", f"depends:{by_desc['Cancelled prep']}", "--", "Orphan task")

        deps_cmd = (sys.executable, str(SCRIPTS / "task_reports.py"), "dependencies", "--render-report")
        card = json.loads(self.run_command(*deps_cmd, "--title", "Mail thank-you card"))
        self.assertTrue(card["found"])
        self.assertNotIn("blocked_by_refs", card["task"])
        self.assertEqual(card["task"]["total_prerequisites"], 3)
        self.assertEqual(card["task"]["total_unlocks"], 1)
        self.assertEqual(
            [n["description"] for n in card["task"]["shortest_path"]],
            ["Buy stamps", "Mail thank-you card"],
        )
        self.assertEqual(
            {n["description"] for n in card["task"]["root_prerequisites"]},
            {"Buy stamps", "Get address"},
        )
        self.assertEqual(card["dangling"], [])
        self.assertIn("- Start with: *Buy stamps*, *Get address*", card["reply_to_user"])
        self.assertIn("- Shortest prerequisite path: *Buy stamps* → *Mail thank-you card*", card["reply_to_user"])
        self.assertIn("- Total open prerequisites: 3", card["reply_to_user"])
        self.assertIn("- Unlocks (1 total, 1 direct): *Confirm delivery*", card["reply_to_user"])

        card_detailed = json.loads(self.run_command(*deps_cmd, "--task-records", "--title", "Mail thank-you card"))
        self.assertIn("blocked_by_refs", card_detailed["task"])

        overview = json.loads(self.run_command(*deps_cmd, "--project", "home"))
        self.assertEqual(overview["blockers"][0]["description"], "Get address")
        self.assertNotIn("status", overview["blockers"][0])
        self.assertEqual(overview["blockers"][0]["transitive_unlocks_count"], 3)
        self.assertEqual(overview["blockers"][0]["direct_unlocks_count"], 1)
        self.assertEqual(len(overview["dangling"]), 1)
        self.assertEqual(overview["dangling"][0]["task_description"], "Orphan task")
        self.assertEqual(overview["dangling"][0]["reason"], "deleted")
        self.assertIn("**Biggest blockers**", overview["reply_to_user"])
        self.assertIn("unlocks 3 total (1 direct)", overview["reply_to_user"])
        self.assertIn("**Dangling links**", overview["reply_to_user"])
        self.assertIn("*Cancelled prep* (deleted)", overview["reply_to_user"])

        clean = json.loads(self.run_command(*deps_cmd, "--project", "clean"))
        self.assertEqual(clean["blocker_count"], 0)
        self.assertEqual(clean["reply_to_user"], "No open dependencies, cycles, or dangling links in `clean`.")

    def test_hygiene_report_audits_missing_dates_unassigned_stale_and_duplicates(self):
        self.run_command("task", "add", "project:home", "due:tomorrow", "--", "Pay utility bill")
        self.run_command("task", "add", "project:home", "scheduled:tomorrow", "--", "Paint porch")
        self.run_command("task", "add", "due:2099-01-01", "--", "Unassigned future item")
        subprocess.run(
            ["task", "import", "-"],
            input=json.dumps([{
                "uuid": "11111111-1111-4111-8111-111111111119",
                "description": "Old backlog chore",
                "project": "home",
                "status": "pending",
                "entry": "20200101T120000Z",
                "modified": "20200101T120000Z",
            }]),
            env=self.env, text=True, check=True, capture_output=True,
        )
        self.run_command("task", "add", "project:home", "--", "Check smoke alarm")
        self.run_command("task", "add", "project:work", "--", "check  smoke alarm")
        self.run_command("task", "add", "project:clean", "due:2099-01-01", "scheduled:2098-12-20", "--", "Well planned")

        hygiene_cmd = (sys.executable, str(SCRIPTS / "task_reports.py"), "hygiene", "--render-report")
        full = json.loads(self.run_command(*hygiene_cmd, "--limit", "5"))
        self.assertEqual(full["counts"]["due_unscheduled"], 1)
        self.assertEqual(full["counts"]["scheduled_undated"], 1)
        self.assertEqual(full["counts"]["no_project"], 1)
        self.assertEqual(full["counts"]["stale"], 1)
        self.assertEqual(full["counts"]["duplicates"], 1)
        reply = full["reply_to_user"]
        self.assertIn("**Due soon without scheduled work**", reply)
        self.assertIn("Pay utility bill", reply)
        self.assertIn("project: `home`", reply)
        self.assertIn("**Scheduled without a deadline**", reply)
        self.assertIn("Paint porch", reply)
        self.assertIn("scheduled:", reply)
        self.assertIn("**Unassigned (no project)**", reply)
        self.assertIn("Unassigned future item", reply)
        self.assertIn("**Stale (30+ days untouched)**", reply)
        self.assertIn("Old backlog chore", reply)
        self.assertIn("untouched:", reply)
        self.assertIn("**Possible duplicates**", reply)
        self.assertIn("*Check smoke alarm* (2 open)", reply)

        home_only = json.loads(self.run_command(*hygiene_cmd, "--project", "home"))
        self.assertEqual(home_only["counts"]["no_project"], 0)
        self.assertEqual(home_only["counts"]["duplicates"], 0)
        self.assertEqual(home_only["counts"]["due_unscheduled"], 1)

        clean = json.loads(self.run_command(*hygiene_cmd, "--project", "clean"))
        self.assertEqual(clean["reply_to_user"], "No hygiene issues found in `clean`.")

    def test_complete_supports_past_date_today_and_rejects_future_date(self):
        from datetime import datetime, time, timedelta
        from zoneinfo import ZoneInfo
        from task_dates import local_datetime, task_timestamp

        zone = ZoneInfo("America/Boise")
        today = datetime.now(zone).date()
        past_day = today - timedelta(days=3)
        future_day = today + timedelta(days=1)
        writer = (sys.executable, str(SCRIPTS / "write_task.py"))

        self.run_command("task", "add", "--", "Read chess book")
        self.run_command("task", "add", "--", "Sweep porch")
        self.run_command("task", "add", f"due:{today.isoformat()}", "iter:P1D", "iter_type:fixed+", "--", "Play chess")
        self.run_command("task", "add", f"due:{past_day.isoformat()}", "iter:P4D", "iter_type:chained", "--", "Water fern")
        rows = {row["description"]: row["uuid"] for row in json.loads(self.run_command("task", "export"))}

        past_done = json.loads(self.run_command(
            *writer, "done", rows["Read chess book"], "--date", past_day.isoformat(), "--timezone", "America/Boise",
        ))
        expected_past_ts = task_timestamp(local_datetime(past_day.isoformat(), time(23, 59, 59), zone))
        self.assertEqual(past_done["status"], "completed")
        self.assertEqual(past_done["end"], expected_past_ts)
        self.assertEqual(past_done["confirmation"], f"Completed *Read chess book* — completed: {past_day.isoformat()}.")

        today_done = json.loads(self.run_command(
            *writer, "done", rows["Sweep porch"], "--date", "today", "--timezone", "America/Boise",
        ))
        self.assertEqual(today_done["status"], "completed")
        self.assertEqual(today_done["confirmation"], "Completed *Sweep porch*.")

        chess_done = json.loads(self.run_command(
            *writer, "done", rows["Play chess"], "--date", "yesterday", "--timezone", "America/Boise",
        ))
        yesterday = today - timedelta(days=1)
        expected_yesterday_ts = task_timestamp(local_datetime(yesterday.isoformat(), time(23, 59, 59), zone))
        self.assertEqual(chess_done["end"], expected_yesterday_ts)
        self.assertEqual(
            chess_done["confirmation"],
            f"Completed *Play chess* — completed: {yesterday.isoformat()}; due: {today.isoformat()}.",
        )

        fern_done = json.loads(self.run_command(
            *writer, "done", rows["Water fern"], "--date", past_day.isoformat(), "--timezone", "America/Boise",
        ))
        self.assertEqual(fern_done["end"], expected_past_ts)
        all_rows = json.loads(self.run_command("task", "export"))
        next_fern = [r for r in all_rows if r["description"] == "Water fern" and r["status"] == "iterative"][0]
        expected_next_fern = task_timestamp(local_datetime((past_day + timedelta(days=4)).isoformat(), time(23, 59, 59), zone))
        self.assertEqual(next_fern["due"], expected_next_fern)

        for bad_day in (future_day.isoformat(), "tomorrow"):
            err = subprocess.run(
                [*writer, "done", next_fern["uuid"], "--date", bad_day, "--timezone", "America/Boise"],
                env=self.env, text=True, capture_output=True,
            )
            self.assertNotEqual(err.returncode, 0)
            self.assertIn("future", err.stderr.casefold())

    def test_add_and_update_priority_persists_and_clears_preserving_fields(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        writer = (sys.executable, str(SCRIPTS / "write_task.py"))
        today = datetime.now(ZoneInfo("America/Boise")).date().isoformat()
        added = json.loads(self.run_command(
            *writer, "add", "--due", "today", "--timezone", "America/Boise",
            "--project", "church", "--priority", "H", "--", "Pay St Luke’s",
        ))
        self.assertEqual(added["priority"], "H")
        self.assertEqual(
            added["confirmation"],
            f"Added *Pay St Luke’s* — project: `church`; priority: H; due: {today}.",
        )

        raised = json.loads(self.run_command(
            *writer, "modify", added["uuid"], "--expect-title", "Pay St Luke’s", "--priority", "M",
        ))
        self.assertEqual(raised["priority"], "M")
        self.assertEqual(raised["project"], "church")
        self.assertEqual(raised["due"], added["due"])
        self.assertEqual(raised["confirmation"], "Updated *Pay St Luke’s* — priority: M.")

        cleared = json.loads(self.run_command(
            *writer, "modify", added["uuid"], "--expect-title", "Pay St Luke’s", "--priority", "clear",
        ))
        self.assertNotIn("priority", cleared)
        self.assertEqual(cleared["project"], "church")
        self.assertEqual(cleared["due"], added["due"])
        self.assertEqual(cleared["confirmation"], "Updated *Pay St Luke’s* — priority: cleared.")

        self.run_command("task", "add", f"due:{today}", "iter:P1D", "iter_type:chained", "--", "Play chess")
        chess = [r for r in json.loads(self.run_command("task", "export")) if r["description"] == "Play chess"][0]
        chess_pri = json.loads(self.run_command(
            *writer, "modify", chess["uuid"], "--expect-title", "Play chess", "--priority", "L",
        ))
        self.assertEqual(chess_pri["priority"], "L")

        bad = subprocess.run(
            [*writer, "modify", added["uuid"], "--expect-title", "Pay St Luke’s", "--priority", "urgent"],
            env=self.env, text=True, capture_output=True,
        )
        self.assertNotEqual(bad.returncode, 0)

    def test_projects_report_flags_stale_blocked_overdue_and_missing_metadata(self):
        from pathlib import Path

        Path(self.env["TASKSCOUT_LABELS"]).write_text(json.dumps({
            "projects": {
                "healthy": {"meaning": "Ongoing upkeep", "intention": "perpetual"},
                "deferred": {"meaning": "Future prep", "intention": "finite", "finish_condition": "Done"},
                "stale_proj": {"meaning": "Backlog", "intention": "perpetual"},
            },
        }))
        self.run_command("task", "add", "project:healthy", "--", "Replace air filter")
        self.run_command("task", "add", "project:deferred", "wait:2030-01-01", "--", "Wait on permit")
        self.run_command("task", "add", "project:partial", "--", "First step")
        self.run_command("task", "add", "project:partial", "--", "Second step")
        rows = json.loads(self.run_command("task", "export"))
        first_uuid = next(r["uuid"] for r in rows if r["description"] == "First step")
        second_uuid = next(r["uuid"] for r in rows if r["description"] == "Second step")
        self.run_command("task", second_uuid, "modify", f"depends:{first_uuid}")
        subprocess.run(
            ["task", "import", "-"],
            input=json.dumps([{
                "uuid": "22222222-2222-4222-8222-222222222229",
                "description": "Dust off old plan",
                "project": "stale_proj",
                "status": "pending",
                "entry": "20200101T120000Z",
                "modified": "20200101T120000Z",
            }]),
            env=self.env, text=True, check=True, capture_output=True,
        )

        reporter = (sys.executable, str(SCRIPTS / "task_reports.py"), "projects", "--render-report")
        full = json.loads(self.run_command(*reporter))
        by_name = {item["project"]: item for item in full["projects"]}
        self.assertEqual(by_name["healthy"]["flags"], [])
        self.assertEqual(by_name["deferred"]["flags"], ["no_next_action"])
        self.assertEqual(by_name["partial"]["flags"], ["blocked", "missing_metadata"])
        self.assertEqual(by_name["stale_proj"]["flags"], ["stale"])
        self.assertGreater(by_name["stale_proj"]["days_stale"], 30)
        self.assertIn("- `healthy` — 1 open · next: *Replace air filter*\n", full["reply_to_user"])
        self.assertIn("1 blocked · next: *First step* · missing metadata", full["reply_to_user"])
        self.assertIn(f"stale ({by_name['stale_proj']['days_stale']}d)", full["reply_to_user"])

        flagged = json.loads(self.run_command(*reporter, "--flagged-only"))
        self.assertTrue(flagged["flagged_only"])
        self.assertEqual(flagged["count"], 3)
        self.assertNotIn("healthy", {item["project"] for item in flagged["projects"]})

        healthy_flagged = json.loads(self.run_command(*reporter, "--project", "healthy", "--flagged-only"))
        self.assertEqual(healthy_flagged["count"], 0)
        self.assertEqual(healthy_flagged["reply_to_user"], "No flagged projects.")

    def test_hygiene_suggests_projects_for_unassigned_tasks_read_only(self):
        Path(self.env["TASKSCOUT_LABELS"]).write_text(json.dumps({
            "projects": {
                "church": {
                    "observed": True,
                    "meaning": "St Luke's parish and choir",
                    "intention": "perpetual",
                },
            },
        }), encoding="utf-8")
        self.run_command("task", "add", "project:home", "--", "Paint porch")
        self.run_command("task", "add", "project:home", "--", "Check smoke alarm")
        self.run_command("task", "add", "project:work", "--", "Check smoke alarm")
        self.run_command("task", "add", "project:taskscout", "--", "Release MCP server")
        self.run_command("task", "add", "--", "Fix porch railing")
        self.run_command("task", "add", "--", "Pay St Luke’s")
        self.run_command("task", "add", "--", "Document TaskScout hygiene")
        self.run_command("task", "add", "--", "Test smoke alarm")
        self.run_command("task", "add", "--", "Unrelated future item")

        report = json.loads(self.run_command(
            sys.executable, str(SCRIPTS / "task_reports.py"), "hygiene", "--render-report", "--limit", "10",
        ))
        by_title = {item["description"]: item for item in report["no_project"]}
        self.assertEqual(by_title["Fix porch railing"]["suggested_project"], "home")
        self.assertEqual(by_title["Fix porch railing"]["suggestion_reason"], "porch")
        self.assertEqual(by_title["Pay St Luke’s"]["suggested_project"], "church")
        self.assertEqual(by_title["Pay St Luke’s"]["suggestion_reason"], "luke")
        self.assertEqual(by_title["Document TaskScout hygiene"]["suggested_project"], "taskscout")
        self.assertEqual(by_title["Document TaskScout hygiene"]["suggestion_reason"], "taskscout")
        self.assertEqual(by_title["Test smoke alarm"]["suggested_projects"], ["home", "work"])
        self.assertEqual(by_title["Test smoke alarm"]["suggestion_reason"], "alarm, smoke")
        self.assertNotIn("suggested_project", by_title["Unrelated future item"])
        self.assertNotIn("suggested_projects", by_title["Unrelated future item"])

        reply = report["reply_to_user"]
        self.assertIn("Fix porch railing — suggested: `home` (porch)", reply)
        self.assertIn("Pay St Luke’s — suggested: `church` (luke)", reply)
        self.assertIn("Document TaskScout hygiene — suggested: `taskscout` (taskscout)", reply)
        self.assertIn("Test smoke alarm — suggested: `home` or `work` (alarm, smoke)", reply)

        exported = json.loads(self.run_command("task", "export"))
        for title in ("Fix porch railing", "Pay St Luke’s", "Document TaskScout hygiene", "Test smoke alarm", "Unrelated future item"):
            row = next(r for r in exported if r["description"] == title)
            self.assertNotIn("project", row)

    def test_update_tags_adds_removes_and_clears_preserving_fields(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        writer = (sys.executable, str(SCRIPTS / "write_task.py"))
        today = datetime.now(ZoneInfo("America/Boise")).date().isoformat()
        added = json.loads(self.run_command(
            *writer, "add", "--due", "today", "--timezone", "America/Boise",
            "--project", "home", "--priority", "H", "--", "Mail card",
        ))
        first = json.loads(self.run_command(
            *writer, "modify", added["uuid"], "--expect-title", "Mail card",
            "--add-tag", "errands", "--add-tag", "post",
        ))
        self.assertEqual(set(first["tags"]), {"errands", "post"})
        self.assertEqual(first["project"], "home")
        self.assertEqual(first["priority"], "H")
        self.assertEqual(first["due"], added["due"])
        self.assertEqual(first["confirmation"], "Updated *Mail card* — tags: `+errands` `+post`.")

        replaced = json.loads(self.run_command(
            *writer, "modify", added["uuid"], "--expect-title", "Mail card",
            "--add-tag", "urgent", "--remove-tag", "post", "--remove-tag", "absent",
        ))
        self.assertEqual(set(replaced["tags"]), {"errands", "urgent"})
        self.assertEqual(replaced["project"], "home")
        self.assertEqual(replaced["priority"], "H")
        self.assertEqual(replaced["due"], added["due"])

        cleared = json.loads(self.run_command(
            *writer, "modify", added["uuid"], "--expect-title", "Mail card", "--clear-tags",
        ))
        self.assertNotIn("tags", cleared)
        self.assertEqual(cleared["project"], "home")
        self.assertEqual(cleared["priority"], "H")
        self.assertEqual(cleared["due"], added["due"])
        self.assertEqual(cleared["confirmation"], "Updated *Mail card* — tags: cleared.")

        reset = json.loads(self.run_command(
            *writer, "modify", added["uuid"], "--expect-title", "Mail card",
            "--clear-tags", "--add-tag", "post",
        ))
        self.assertEqual(reset["tags"], ["post"])

        self.run_command("task", "add", f"due:{today}", "iter:P1D", "iter_type:chained", "--", "Play chess")
        chess = [r for r in json.loads(self.run_command("task", "export")) if r["description"] == "Play chess"][0]
        chess_tagged = json.loads(self.run_command(
            *writer, "modify", chess["uuid"], "--expect-title", "Play chess", "--add-tag", "hobby",
        ))
        self.assertEqual(chess_tagged["tags"], ["hobby"])

        bad_title = subprocess.run(
            [*writer, "modify", added["uuid"], "--expect-title", "Wrong title", "--add-tag", "x"],
            env=self.env, text=True, capture_output=True,
        )
        self.assertNotEqual(bad_title.returncode, 0)
        bad_tag = subprocess.run(
            [*writer, "modify", added["uuid"], "--expect-title", "Mail card", "--add-tag", "+post"],
            env=self.env, text=True, capture_output=True,
        )
        self.assertNotEqual(bad_tag.returncode, 0)

    def test_projects_report_scoped_includes_metadata_history_and_closed_only(self):
        from task_dates import display_task_dates
        from zoneinfo import ZoneInfo

        Path(self.env["TASKSCOUT_LABELS"]).write_text(json.dumps({
            "projects": {
                "personal": {
                    "meaning": "Household errands and personal upkeep",
                    "intention": "perpetual",
                    "first_observed": "20261221T150000Z",
                },
                "finished": {
                    "meaning": "One-off setup",
                    "intention": "finite",
                    "finish_condition": "All steps done",
                },
            },
        }), encoding="utf-8")
        subprocess.run(
            ["task", "import", "-"],
            input=json.dumps([
                {
                    "uuid": "33333333-3333-4333-8333-333333333331",
                    "description": "Old errand",
                    "project": "personal",
                    "status": "completed",
                    "entry": "20261210T160000Z",
                    "end": "20261211T160000Z",
                },
                {
                    "uuid": "33333333-3333-4333-8333-333333333332",
                    "description": "Buy AA batteries",
                    "project": "personal",
                    "status": "pending",
                    "entry": "20261225T150000Z",
                },
                {
                    "uuid": "33333333-3333-4333-8333-333333333333",
                    "description": "Initial setup",
                    "project": "finished",
                    "status": "completed",
                    "entry": "20261205T160000Z",
                    "end": "20261206T160000Z",
                },
            ]),
            env=self.env, text=True, check=True, capture_output=True,
        )

        reporter = (sys.executable, str(SCRIPTS / "task_reports.py"), "projects", "--render-report")
        scoped = json.loads(self.run_command(*reporter, "--project", "personal"))
        self.assertEqual(scoped["count"], 1)
        proj = scoped["projects"][0]
        self.assertEqual(proj["project"], "personal")
        self.assertEqual(proj["open_count"], 1)
        self.assertEqual(proj["completed_count"], 1)
        self.assertEqual(proj["meaning"], "Household errands and personal upkeep")
        self.assertEqual(proj["intention"], "perpetual")
        displayed = display_task_dates(proj, ZoneInfo("America/Boise"))
        self.assertEqual(displayed["earliest_entry"], "2026-12-10 at 09:00")
        self.assertEqual(displayed["first_observed"], "2026-12-21 at 08:00")
        self.assertIn("- `personal` — 1 open · next: *Buy AA batteries*", scoped["reply_to_user"])
        self.assertIn(
            "  - Household errands and personal upkeep · perpetual · earliest task: 2026-12-10 at 09:00 · first observed: 2026-12-21 at 08:00 · 1 completed",
            scoped["reply_to_user"],
        )

        closed_only = json.loads(self.run_command(*reporter, "--project", "finished"))
        self.assertEqual(closed_only["count"], 1)
        done_proj = closed_only["projects"][0]
        self.assertEqual(done_proj["open_count"], 0)
        self.assertEqual(done_proj["completed_count"], 1)
        self.assertEqual(done_proj["flags"], [])
        self.assertIn("- `finished` — 0 open", closed_only["reply_to_user"])
        self.assertIn("finite (done when: All steps done) · earliest task: 2026-12-05 at 09:00 · 1 completed", closed_only["reply_to_user"])

    def test_stop_clears_start_preserving_fields_and_is_idempotent(self):
        added = json.loads(self.run_command(
            sys.executable, str(SCRIPTS / "write_task.py"), "add",
            "--project", "home", "--priority", "M", "--start", "--", "Organize garage",
        ))
        uid = added["uuid"]
        self.assertIn("start", added)

        stopped = json.loads(self.run_command(
            sys.executable, str(SCRIPTS / "write_task.py"), "modify", uid,
            "--expect-title", "Organize garage", "--stop",
        ))
        self.assertEqual(stopped["confirmation"], "Stopped *Organize garage*.")
        self.assertNotIn("start", stopped)
        self.assertEqual(stopped["project"], "home")
        self.assertEqual(stopped["priority"], "M")

        again = json.loads(self.run_command(
            sys.executable, str(SCRIPTS / "write_task.py"), "modify", uid,
            "--expect-title", "Organize garage", "--stop",
        ))
        self.assertEqual(again["confirmation"], "Already stopped *Organize garage*.")

        mismatch = subprocess.run(
            [sys.executable, str(SCRIPTS / "write_task.py"), "modify", uid,
             "--expect-title", "Wrong title", "--stop"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertNotEqual(mismatch.returncode, 0)

        conflict = subprocess.run(
            [sys.executable, str(SCRIPTS / "write_task.py"), "modify", uid,
             "--expect-title", "Organize garage", "--start", "--stop"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertNotEqual(conflict.returncode, 0)

    def test_query_and_labels_accept_attached_parens_case_insensitive_ops_and_empty_filter_search(self):
        self.run_command("task", "add", "project:rec.xmas2026", "+xmas", "--", "Water the Christmas tree")
        self.run_command("task", "add", "project:errands", "+holiday", "--", "Buy stamps (forever)")
        self.run_command("task", "add", "project:personal", "--", "Read book")

        reporter = (sys.executable, str(SCRIPTS / "task_reports.py"))
        labels = json.loads(self.run_command(
            *reporter, "labels", "--kind", "both",
            "--filter=+PENDING (tags:xmas OR tags:holiday OR project:rec.xmas2026)",
        ))
        self.assertEqual([p["name"] for p in labels["projects"]], ["errands", "rec.xmas2026"])
        self.assertEqual([t["name"] for t in labels["tags"]], ["holiday", "xmas"])

        grouped = json.loads(self.run_command(
            *reporter, "query", "--render-report",
            "--filter=(project:rec.xmas2026 OR project:errands)",
        ))
        self.assertEqual(
            {t["description"] for t in grouped["tasks"]},
            {"Water the Christmas tree", "Buy stamps (forever)"},
        )

        quoted = json.loads(self.run_command(
            *reporter, "query", "--render-report",
            '--filter=description:"Buy stamps (forever)"',
        ))
        self.assertEqual([t["description"] for t in quoted["tasks"]], ["Buy stamps (forever)"])

        search_only = json.loads(self.run_command(
            *reporter, "query", "--render-report", "--filter=", "--search=book",
        ))
        self.assertEqual([t["description"] for t in search_only["tasks"]], ["Read book"])

    def test_annotate_and_denotate_preserve_fields_and_handle_matches(self):
        writer = (sys.executable, str(SCRIPTS / "write_task.py"))
        added = json.loads(self.run_command(
            *writer, "add", "--project", "church", "--priority", "H",
            "--timezone", "America/Boise", "--due", "2027-01-10",
            "--", "Pay St Luke’s",
        ))
        uid = added["uuid"]

        first = json.loads(self.run_command(
            *writer, "modify", uid, "--expect-title", "Pay St Luke’s",
            "--annotate", "Account #12345",
        ))
        self.assertEqual(first["confirmation"], "Annotated *Pay St Luke’s* — note: Account #12345.")
        self.assertEqual(first["project"], "church")
        self.assertEqual(first["priority"], "H")
        self.assertEqual([n["description"] for n in first["annotations"]], ["Account #12345"])

        repeat = json.loads(self.run_command(
            *writer, "modify", uid, "--expect-title", "Pay St Luke’s",
            "--annotate", "Account #12345",
        ))
        self.assertEqual(repeat["confirmation"], "Already annotated *Pay St Luke’s* — note: Account #12345.")
        self.assertEqual([n["description"] for n in repeat["annotations"]], ["Account #12345"])

        second = json.loads(self.run_command(
            *writer, "modify", uid, "--expect-title", "Pay St Luke’s",
            "--annotate", "Account billing code: 99",
        ))
        self.assertEqual(
            [n["description"] for n in second["annotations"]],
            ["Account #12345", "Account billing code: 99"],
        )

        ambiguous = subprocess.run(
            [*writer, "modify", uid, "--expect-title", "Pay St Luke’s", "--denotate", "Account"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertNotEqual(ambiguous.returncode, 0)
        self.assertIn("Multiple annotations match", ambiguous.stderr)

        missing = subprocess.run(
            [*writer, "modify", uid, "--expect-title", "Pay St Luke’s", "--denotate", "nonexistent"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("No matching annotation found", missing.stderr)

        removed = json.loads(self.run_command(
            *writer, "modify", uid, "--expect-title", "Pay St Luke’s",
            "--denotate", "billing code",
        ))
        self.assertEqual(removed["confirmation"], "Removed note from *Pay St Luke’s* — Account billing code: 99.")
        self.assertEqual([n["description"] for n in removed["annotations"]], ["Account #12345"])
        self.assertEqual(removed["project"], "church")
        self.assertEqual(removed["priority"], "H")

        inspected = json.loads(self.run_command(
            sys.executable, str(SCRIPTS / "task_reports.py"), "inspect", "--render-report", "--uuid", uid,
        ))
        self.assertIn("Note (", inspected["reply_to_user"])
        self.assertIn(r"Account \#12345", inspected["reply_to_user"])
        self.assertNotIn("Account billing code: 99", inspected["reply_to_user"])

        wrong_title = subprocess.run(
            [*writer, "modify", uid, "--expect-title", "Wrong title", "--annotate", "Should fail"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertNotEqual(wrong_title.returncode, 0)

    def test_add_with_annotate_persists_and_verifies_idempotency(self):
        writer = (sys.executable, str(SCRIPTS / "write_task.py"))
        added = json.loads(self.run_command(
            *writer, "add", "--project", "church", "--timezone", "America/Boise",
            "--due", "2027-01-10", "--annotate", "https://billing.example.com",
            "--", "Check billing portal",
        ))
        self.assertTrue(added["created"])
        self.assertEqual(
            added["confirmation"],
            "Added *Check billing portal* — note: https://billing.example.com; project: `church`; due: 2027-01-10.",
        )
        self.assertEqual([n["description"] for n in added["annotations"]], ["https://billing.example.com"])

        repeat = json.loads(self.run_command(
            *writer, "add", "--project", "church", "--timezone", "America/Boise",
            "--due", "2027-01-10", "--annotate", "https://billing.example.com",
            "--", "Check billing portal",
        ))
        self.assertFalse(repeat["created"])
        self.assertEqual(
            repeat["confirmation"],
            "Found existing task *Check billing portal* — note: https://billing.example.com; project: `church`; due: 2027-01-10.",
        )

        different_note = subprocess.run(
            [*writer, "add", "--project", "church", "--timezone", "America/Boise",
             "--due", "2027-01-10", "--annotate", "https://other.example.com",
             "--", "Check billing portal"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertNotEqual(different_note.returncode, 0)

    def test_recurring_add_with_annotate_persists_and_verifies_idempotency(self):
        writer = (sys.executable, str(SCRIPTS / "write_task.py"))
        added = json.loads(self.run_command(
            *writer, "add", "--iter=P1M", "--repeat-type", "fixed",
            "--due", "2027-02-01", "--timezone", "America/Boise",
            "--annotate", "https://portal.example.com", "--", "Review budget",
        ))
        self.assertTrue(added["created"])
        self.assertEqual([n["description"] for n in added["annotations"]], ["https://portal.example.com"])
        self.assertIn("note: https://portal.example.com", added["confirmation"])

        repeat = json.loads(self.run_command(
            *writer, "add", "--iter=P1M", "--repeat-type", "fixed",
            "--due", "2027-02-01", "--timezone", "America/Boise",
            "--annotate", "https://portal.example.com", "--", "Review budget",
        ))
        self.assertFalse(repeat["created"])
        self.assertIn("Found existing recurring reminder *Review budget*", repeat["confirmation"])
        self.assertIn("note: https://portal.example.com", repeat["confirmation"])
        self.assertTrue(repeat["confirmation"].endswith("due: 2027-02-01."))

        different_note = subprocess.run(
            [*writer, "add", "--iter=P1M", "--repeat-type", "fixed",
             "--due", "2027-02-01", "--timezone", "America/Boise",
             "--annotate", "https://other.example.com", "--", "Review budget"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertNotEqual(different_note.returncode, 0)

    def test_write_project_definition_prompt_scopes_to_written_project(self):
        import project_metadata as PM

        Path(self.env["TASKSCOUT_LABELS"]).write_text(json.dumps({
            "projects": {
                "personal": {"meaning": "Personal errands", "intention": "perpetual", "observed": True},
                "snoozed": {"meaning": "Paused", "prompt_after": 9999999999, "observed": True},
                "service": {"meaning": "Service or helping others", "observed": True},
            },
        }), encoding="utf-8")
        self.run_command("task", "add", "project:service", "--", "Tune Shannon’s lap harp")
        self.run_command("task", "add", "project:personal", "--", "Shop for Alice’s recipes")

        with patch.dict(os.environ, self.env):
            with patch.object(PM, "task_rows", side_effect=AssertionError("unexpected export")):
                self.assertEqual(PM.pending(project="personal"), {"projects": [], "remaining": 0})
                self.assertEqual(PM.pending(project="snoozed"), {"projects": [], "remaining": 0})
            scoped_service = PM.pending(project="service")["projects"]
            self.assertEqual([item["name"] for item in scoped_service], ["service"])
            self.assertEqual(
                scoped_service[0]["question"],
                "Is the `service` project perpetual, or at what point will you consider it done?",
            )
            self.assertEqual([item["name"] for item in PM.pending()["projects"]], ["service"])
        self.assertEqual(
            PM.project_definition_question("home.shed"),
            "What’s the `home.shed` project for — and is it perpetual, or at what point will you consider it done?",
        )
        self.assertEqual(
            PM.project_definition_question("kitchen", meaning="Kitchen remodel", intention="finite"),
            "At what point will you consider the `kitchen` project done?",
        )
        self.assertEqual(
            PM.project_definition_question("kitchen", intention="finite"),
            "What’s the `kitchen` project for — and at what point will you consider it done?",
        )
        self.assertEqual(
            PM.project_definition_question("home", intention="perpetual"),
            "What’s the `home` project for?",
        )

        real_run = subprocess.run

        def fake_subprocess(command, **kwargs):
            if command[0] == "task":
                return real_run(command, **kwargs)
            script = Path(command[1]).name
            if script == "write_task.py":
                is_clear = "--project=clear" in command
                is_service = not is_clear and (
                    any("service" in arg for arg in command)
                    or any(op in command for op in ("done", "reopen", "--annotate"))
                )
                is_snoozed = "snoozed" in command
                is_existing = "Existing" in command
                payload = {
                    "uuid": "b0e72654-a0f1-49e7-9b2c-283092b7de8d",
                    "description": "Shop for Alice’s recipes",
                    "project": (
                        "" if is_clear or "unlabeled" in command
                        else "service" if is_service
                        else "snoozed" if is_snoozed
                        else "personal"
                    ),
                    "created": not is_existing,
                    "confirmation": "Added.",
                }
                return subprocess.CompletedProcess(command, 0, json.dumps(payload), "")
            if script == "project_metadata.py":
                project_arg = command[command.index("--project") + 1] if "--project" in command else None
                return subprocess.CompletedProcess(
                    command, 0, json.dumps(PM.pending(project=project_arg)), "",
                )
            raise AssertionError(f"Unexpected helper call: {command}")

        with patch.dict(os.environ, self.env), patch.object(MCP.subprocess, "run", side_effect=fake_subprocess) as mocked:
            result = MCP.run(MCP.WRITE, "add", "--labels", "personal", "--", "Shop for Alice’s recipes",
                             key="task", expected=dict)
            snoozed_result = MCP.run(MCP.WRITE, "add", "--labels", "snoozed", "--", "Wait on snoozed task",
                                     key="task", expected=dict)
            service_result = MCP.run(MCP.WRITE, "add", "--labels", "service", "--", "Tune Shannon’s lap harp",
                                     key="task", expected=dict)
            unlabeled_result = MCP.run(MCP.WRITE, "add", "--", "unlabeled", key="task", expected=dict)
            existing_result = MCP.run(MCP.WRITE, "add", "--labels", "service", "--", "Existing",
                                      key="task", expected=dict)
            assigned_result = MCP.run(
                MCP.WRITE, "modify", "b0e72654-a0f1-49e7-9b2c-283092b7de8d",
                "--expect-title=Existing", "--project=service",
                key="task", expected=dict,
            )
            cleared_result = MCP.run(
                MCP.WRITE, "modify", "b0e72654-a0f1-49e7-9b2c-283092b7de8d",
                "--expect-title=Existing", "--project=clear",
                key="task", expected=dict,
            )
            annotated_result = MCP.run(
                MCP.WRITE, "modify", "b0e72654-a0f1-49e7-9b2c-283092b7de8d",
                "--expect-title=Existing", "--annotate", "Call first",
                key="task", expected=dict,
            )
            reopened_result = MCP.run(
                MCP.WRITE, "reopen", "b0e72654-a0f1-49e7-9b2c-283092b7de8d",
                "--expect-title=Existing", "--from-status", "completed",
                key="task", expected=dict,
            )
            deleted_result = MCP.run(
                MCP.WRITE, "delete", "b0e72654-a0f1-49e7-9b2c-283092b7de8d", "--expect-title=Existing",
                key="task", expected=dict,
            )
            done_result = MCP.run(
                MCP.WRITE, "done", "b0e72654-a0f1-49e7-9b2c-283092b7de8d",
                key="task", expected=dict,
            )
            linked_result = MCP.run(
                MCP.WRITE, "link-dependency",
                "b0e72654-a0f1-49e7-9b2c-283092b7de8d", "11111111-1111-4111-8111-111111111111",
                key="task", expected=dict,
            )
            unlinked_result = MCP.run(
                MCP.WRITE, "unlink-dependency",
                "b0e72654-a0f1-49e7-9b2c-283092b7de8d", "11111111-1111-4111-8111-111111111111",
                key="task", expected=dict,
            )
        self.assertEqual(result["status"], "ok")
        self.assertIsNone(result["project_definition_prompt"])
        self.assertEqual(result["reply_to_user"], "Added.")
        self.assertIsNone(snoozed_result["project_definition_prompt"])
        self.assertEqual(service_result["project_definition_prompt"]["name"], "service")
        self.assertEqual(
            service_result["reply_to_user"],
            "Added.\n\n---\n\nIs the `service` project perpetual, or at what point will you consider it done?",
        )
        self.assertEqual(service_result["reply_to_user_bullet"], "- Added.")
        self.assertIsNone(unlabeled_result["project_definition_prompt"])
        self.assertIsNone(existing_result["project_definition_prompt"])
        self.assertEqual(assigned_result["project_definition_prompt"]["name"], "service")
        self.assertIsNone(cleared_result["project_definition_prompt"])
        self.assertIsNone(annotated_result["project_definition_prompt"])
        self.assertIsNone(reopened_result["project_definition_prompt"])
        self.assertIsNone(deleted_result["project_definition_prompt"])
        self.assertIsNone(done_result["project_definition_prompt"])
        self.assertIsNone(linked_result["project_definition_prompt"])
        self.assertIsNone(unlinked_result["project_definition_prompt"])
        meta_calls = [c.args[0][2:] for c in mocked.call_args_list if Path(c.args[0][1]).name == "project_metadata.py"]
        self.assertEqual(meta_calls, [["pending", "--project", "service"], ["pending", "--project", "service"]])
        with patch.dict(os.environ, self.env):
            pending_single = MCP.pending_project_metadata()
            pending_review = MCP.pending_project_metadata(review=True)
        self.assertEqual(
            pending_single["reply_to_user"],
            "Is the `service` project perpetual, or at what point will you consider it done?",
        )
        self.assertEqual(
            pending_review["reply_to_user"],
            "- Is the `service` project perpetual, or at what point will you consider it done?",
        )

    def test_on_exit_skill_labels_prunes_deleted_only_labels_and_keeps_completed(self):
        import project_metadata as PM

        glossary = Path(self.env["TASKSCOUT_LABELS"])
        glossary.write_text(json.dumps({
            "auto_labeling": True,
            "projects": {
                "service": {"meaning": "Service or helping others", "observed": True},
                "finished": {"meaning": "Completed project", "intention": "finite", "finish_condition": "Shipped", "observed": True},
                "orphan": {"meaning": "No tasks at all", "observed": True},
                "planned": {"meaning": "Planned project", "intention": "perpetual"},
            },
            "tags": {
                "obsolete": {"meaning": "Old tag", "observed": True},
                "milestone": {"meaning": "Done milestone", "observed": True},
                "unused": {"meaning": "Never used", "observed": True},
            },
        }), encoding="utf-8")
        subprocess.run(
            ["task", "import", "-"],
            input=json.dumps([
                {
                    "uuid": "44444444-4444-4444-8444-444444444441",
                    "description": "Old deleted task",
                    "project": "service",
                    "tags": ["obsolete"],
                    "status": "deleted",
                    "entry": "20141203T230350Z",
                    "end": "20151230T031158Z",
                },
                {
                    "uuid": "44444444-4444-4444-8444-444444444442",
                    "description": "Active personal task",
                    "project": "personal",
                    "tags": ["errand"],
                    "status": "pending",
                    "entry": "20261225T150000Z",
                },
                {
                    "uuid": "44444444-4444-4444-8444-444444444443",
                    "description": "Completed project task",
                    "project": "finished",
                    "tags": ["milestone"],
                    "status": "completed",
                    "entry": "20261220T150000Z",
                    "end": "20261224T150000Z",
                },
            ]),
            env=self.env, text=True, check=True, capture_output=True,
        )

        hook = str(SCRIPTS.parent / "hooks" / "on-exit-skill-labels")
        self.run_command(sys.executable, hook, "--refresh")
        updated = json.loads(glossary.read_text(encoding="utf-8"))
        self.assertNotIn("service", updated["projects"])
        self.assertNotIn("orphan", updated["projects"])
        self.assertEqual(updated["projects"]["planned"], {"meaning": "Planned project", "intention": "perpetual"})
        self.assertTrue(updated["projects"]["personal"]["observed"])
        self.assertEqual(updated["projects"]["finished"]["meaning"], "Completed project")
        self.assertTrue(updated["projects"]["finished"]["observed"])
        self.assertNotIn("obsolete", updated["tags"])
        self.assertNotIn("unused", updated["tags"])
        self.assertTrue(updated["tags"]["errand"]["observed"])
        self.assertEqual(updated["tags"]["milestone"]["meaning"], "Done milestone")
        self.assertTrue(updated["tags"]["milestone"]["observed"])

        with patch.dict(os.environ, self.env, clear=True):
            with self.assertRaises(ValueError):
                PM.update("service", snooze_days=7)
            with self.assertRaises(ValueError):
                PM.save_tag_meaning("obsolete", "Deleted only")
            with patch.object(PM, "task_rows", side_effect=AssertionError("unexpected export")):
                with self.assertRaisesRegex(ValueError, "omit '\\+'"):
                    PM.save_tag_meaning("+milestone", "Completed milestone")
            with patch.object(PM, "task_rows", wraps=PM.task_rows) as wrapped_rows:
                saved = PM.save_tag_meaning("milestone", "Completed milestone")
            wrapped_rows.assert_called_once_with("+milestone", "-DELETED")
            self.assertEqual(saved["meaning"], "Completed milestone")

    def test_inspect_includes_urgency_for_open_tasks_only(self):
        self.run_command("task", "add", "priority:H", "--", "Urgent open task")
        self.run_command("task", "add", "--", "Closed task")
        rows = json.loads(self.run_command("task", "export"))
        closed_uuid = next(r["uuid"] for r in rows if r["description"] == "Closed task")
        self.run_command("task", closed_uuid, "done")

        inspector = (sys.executable, str(SCRIPTS / "task_reports.py"), "inspect", "--render-report")
        open_res = json.loads(self.run_command(*inspector, "--title", "Urgent open task"))
        self.assertTrue(open_res["found"])
        self.assertIn("urgency:", open_res["reply_to_user"])
        detailed = json.loads(self.run_command(*inspector, "--title", "Urgent open task", "--task-records"))
        self.assertGreater(detailed["task"]["urgency"], 0)

        closed_res = json.loads(self.run_command(*inspector, "--title", "Closed task", "--include-closed", "--task-records"))
        self.assertTrue(closed_res["found"])
        self.assertNotIn("urgency", closed_res["task"])
        self.assertNotIn("urgency:", closed_res["reply_to_user"])

    def test_find_open_matches_silent_e_double_consonants_and_contractions(self):
        for title in (
            "File cabinet",
            "Fill cabinet",
            "Schedule dentist",
            "Tune Shannon's lap harp",
            "Call dentist",
            "Meditate",
            "Take vitamins",
        ):
            self.run_command("task", "add", "--", title)

        lookup = (sys.executable, str(SCRIPTS / "find_open_tasks.py"))
        cases = (
            ("filed cabinet", ["File cabinet"]),
            ("filled cabinet", ["Fill cabinet"]),
            ("I've scheduled the dentist", ["Schedule dentist"]),
            ("tuned Shannon's lap harp", ["Tune Shannon's lap harp"]),
            ("I called the dentist", ["Call dentist"]),
            ("I meditated", ["Meditate"]),
            ("taking vitamins", ["Take vitamins"]),
        )
        for query, expected in cases:
            rows = json.loads(self.run_command(*lookup, query))
            self.assertEqual([row["description"] for row in rows], expected, query)

    def test_query_and_recent_search_match_inflections_lemmas_and_aliases(self):
        self.run_command("task", "add", "--", "Pay St Luke’s")
        self.run_command("task", "add", "--", "Play chess")
        self.run_command("task", "add", "--", "File taxes")
        self.run_command("task", "add", "--", "Register for workshop")
        rows = json.loads(self.run_command("task", "export"))
        by_name = {row["description"]: row["uuid"] for row in rows}
        self.run_command("task", by_name["Play chess"], "done")
        self.run_command("task", by_name["Pay St Luke’s"], "done")

        query_rep = (sys.executable, str(SCRIPTS / "task_reports.py"), "query", "--render-report")
        recent_rep = (sys.executable, str(SCRIPTS / "task_reports.py"), "recent", "--render-report", "--days", "1")

        filed = json.loads(self.run_command(*query_rep, "--search=filed the taxes"))
        self.assertEqual([t["description"] for t in filed["tasks"]], ["File taxes"])
        enrolled = json.loads(self.run_command(*query_rep, "--search=enrolled"))
        self.assertEqual([t["description"] for t in enrolled["tasks"]], ["Register for workshop"])

        paid = json.loads(self.run_command(*recent_rep, "--search=paid St Luke's"))
        self.assertEqual([t["description"] for t in paid["activity"]["Completed"]], ["Pay St Luke’s"])
        played = json.loads(self.run_command(*recent_rep, "--search=played chess"))
        self.assertEqual([t["description"] for t in played["activity"]["Completed"]], ["Play chess"])
        missed = json.loads(self.run_command(*recent_rep, "--search=dentist"))
        self.assertEqual(missed["count"], 0)

    def test_shared_glossary_alias_and_additional_irregular_lemmas(self):
        from project_metadata import edit_glossary

        with patch.dict(os.environ, self.env):
            with edit_glossary() as glossary:
                glossary["auto_labeling"] = False
        alias_cli = (sys.executable, str(SCRIPTS / "lookup_aliases.py"))
        first = json.loads(self.run_command(*alias_cli, "say hello", "greet"))
        self.assertEqual(first, {"saved": True, "canonical": "say hello", "alias": "greet"})
        repeat = json.loads(self.run_command(*alias_cli, "say hello", "greet"))
        self.assertEqual(repeat, {"saved": False, "canonical": "say hello", "alias": "greet"})
        conflict = subprocess.run([*alias_cli, "call mom", "greet"], env=self.env, capture_output=True, text=True)
        self.assertNotEqual(conflict.returncode, 0)

        self.run_command("task", "add", "--", "Say hello to Alice")
        self.run_command("task", "add", "--", "Speed up build")
        lookup = (sys.executable, str(SCRIPTS / "find_open_tasks.py"))
        self.assertEqual(
            [row["description"] for row in json.loads(self.run_command(*lookup, "said hello to Alice"))],
            ["Say hello to Alice"],
        )
        self.assertEqual(
            [row["description"] for row in json.loads(self.run_command(*lookup, "sped up build"))],
            ["Speed up build"],
        )

    def test_shared_label_clear_and_metadata_formatting_helpers(self):
        import io
        from contextlib import redirect_stdout
        import lookup_aliases as ALIASES
        import task_reports as REPORTS
        import write_task as WRITE

        self.assertTrue(ALIASES.LABEL_PATTERN.fullmatch("home.2026-a_b"))
        self.assertIsNone(ALIASES.LABEL_PATTERN.fullmatch("-bad"))
        self.assertTrue(ALIASES.is_clear_value(" CLEAR "))
        self.assertTrue(ALIASES.is_clear_value("none"))
        self.assertFalse(ALIASES.is_clear_value(""))
        self.assertTrue(ALIASES.is_clear_value("  ", allow_empty=True))

        buf = io.StringIO()
        with redirect_stdout(buf):
            WRITE.print_verified(
                {"uuid": "11111111-1111-4111-8111-111111111111", "description": "Pay bill", "project": "home"},
                "Updated",
                show_project=True,
                show_priority=True,
                show_tags=True,
            )
        payload = json.loads(buf.getvalue())
        self.assertEqual(
            payload["confirmation"],
            "Updated *Pay bill* — project: `home`; tags: cleared; priority: cleared.",
        )

        self.assertEqual(
            REPORTS._meta_fields({"project": "home", "tags": ["errand", "urgent"], "priority": "H"}),
            ["project: `home`", "tags: `+errand` `+urgent`", "priority: H"],
        )

    def test_find_open_and_inspect_rank_ambiguity_by_urgency_and_compact_closed_deps(self):
        self.run_command("task", "add", "priority:L", "--", "Review draft A")
        self.run_command("task", "add", "priority:H", "--", "Review draft B")
        self.run_command("task", "add", "due:today", "--", "Closed dep check")
        rows = json.loads(self.run_command("task", "rc.json.array=on", "status:pending", "export"))
        closed_uuid = next(r["uuid"] for r in rows if r["description"] == "Closed dep check")
        self.run_command("task", closed_uuid, "done")

        lookup = (sys.executable, str(SCRIPTS / "find_open_tasks.py"))
        found = json.loads(self.run_command(*lookup, "Review draft"))
        self.assertEqual([row["description"] for row in found], ["Review draft B", "Review draft A"])

        inspector = (sys.executable, str(SCRIPTS / "task_reports.py"), "inspect", "--render-report")
        ambiguous = json.loads(self.run_command(*inspector, "--title", "Review draft"))
        self.assertEqual(ambiguous["candidates"], ["Review draft B", "Review draft A"])

        deps = (sys.executable, str(SCRIPTS / "task_reports.py"), "dependencies", "--render-report", "--uuid", closed_uuid)
        closed_dep = json.loads(self.run_command(*deps))
        self.assertTrue(closed_dep["found"])
        self.assertNotIn("due", closed_dep["task"])
        self.assertEqual(closed_dep["task"]["uuid"], closed_uuid)

    def test_clock_pair_validation_and_shared_mcp_schema_guards(self):
        self.assertEqual(
            MCP.add_with_details("Call dentist", deadline_time="09:00")["status"],
            "error",
        )
        self.assertEqual(
            MCP.ensure_recurring_reminder("Water plant", "P2D", "chained", reminder_time="08:00")["status"],
            "error",
        )
        save_doc = " ".join((MCP.save_project_metadata.__doc__ or "").casefold().split())
        self.assertIn("never preemptively", save_doc)
        self.assertIn("only when intention is finite", save_doc)
        finish_meta = MCP.save_project_metadata.__annotations__["finish_condition"].__metadata__[0]
        if finish_meta is not None:
            self.assertIn("omit for 'perpetual'", finish_meta.description.casefold())
        with patch.object(MCP, "run") as mocked_run:
            bad_empty = MCP.save_project_metadata("service")
            bad_name = MCP.save_project_metadata("bad name", "Meaning", "perpetual")
            bad_delete = MCP.delete_project_metadata("bad name")
            bad_perpetual = MCP.save_project_metadata(
                "service", "Helping tasks", "perpetual", "No overall completion",
            )
            bad_finite = MCP.save_project_metadata("trip", "Pack bags", "finite", "   ")
            bad_meaning = MCP.save_project_metadata("service", "   ", "perpetual")
            bad_tag_prefix = MCP.save_tag_meaning("+fun", "Recreation", False)
            bad_tag_name = MCP.save_tag_meaning("bad tag", "Recreation", False)
            bad_tag_meaning = MCP.save_tag_meaning("fun", "   ", False)
        mocked_run.assert_not_called()
        self.assertEqual(bad_empty["status"], "error")
        self.assertEqual(bad_name["status"], "error")
        self.assertEqual(bad_delete["status"], "error")
        self.assertEqual(bad_perpetual["status"], "error")
        self.assertEqual(bad_finite["status"], "error")
        self.assertEqual(bad_meaning["status"], "error")
        self.assertEqual(bad_tag_prefix["status"], "error")
        self.assertEqual(bad_tag_name["status"], "error")
        self.assertEqual(bad_tag_meaning["status"], "error")
        for tool in (MCP.agenda, MCP.query, MCP.inspect_task, MCP.hygiene):
            self.assertIs(tool.__annotations__["include_details"], MCP.IncludeDetails)
            meta = tool.__annotations__["include_details"].__metadata__[0]
            if meta is not None:
                self.assertIn("custom task metadata", meta.description)
        for tool in (MCP.add_undated, MCP.add_with_details):
            self.assertIs(tool.__annotations__["title"], MCP.AddTitle)
            self.assertIs(tool.__annotations__["priority"], MCP.PriorityChoice)
        for tool in (MCP.ensure_rolling_reminder, MCP.ensure_recurring_reminder, MCP.add_with_details):
            self.assertIs(tool.__annotations__["reminder_date"], MCP.WaitDate)
            self.assertIs(tool.__annotations__["priority"], MCP.PriorityChoice)
        for field in ("deadline_time", "reminder_time", "scheduled_time"):
            self.assertIs(MCP.add_with_details.__annotations__[field], MCP.LocalTime)
            self.assertIs(MCP.update_timing.__annotations__[field], MCP.LocalTime)
        inst = (MCP.mcp.instructions or "").casefold()
        for phrase in (
            "reply_to_user", "project_definition_prompt", "find_open", "find_closed",
            "inspect", "recent", "hygiene", "listed distinct item",
            "cloud-local-sync.md", "recurrence=no", "rc.recurrence=no", "rc.hooks=off", "cron",
        ):
            self.assertIn(phrase, inst)

    def test_conversational_completion_stopwords_and_irregular_lemmas(self):
        import find_open_tasks as FIND
        import task_reports as REPORTS

        tasks = [
            {"uuid": "1", "description": "Play chess"},
            {"uuid": "2", "description": "Tie shoes"},
            {"uuid": "3", "description": "Mow lawn"},
            {"uuid": "4", "description": "Weave basket"},
            {"uuid": "5", "description": "Swear off sugar"},
            {"uuid": "6", "description": "Pay St Luke’s"},
            {"uuid": "7", "description": "Be kind"},
            {"uuid": "8", "description": "Think through renewal"},
            {"uuid": "9", "description": "Repay Alex"},
            {"uuid": "10", "description": "Undo rule change"},
            {"uuid": "11", "description": "Ice ankle"},
        ]
        for query, expected in (
            ("already played", ["Play chess"]),
            ("we've just paid", ["Pay St Luke’s"]),
            ("I've tied my shoes", ["Tie shoes"]),
            ("tying my shoes", ["Tie shoes"]),
            ("mown lawn", ["Mow lawn"]),
            ("wove the basket", ["Weave basket"]),
            ("swore off sugar", ["Swear off sugar"]),
            ("be", ["Be kind"]),
            ("thought through renewal", ["Think through renewal"]),
            ("repaid Alex", ["Repay Alex"]),
            ("undid rule change", ["Undo rule change"]),
            ("icing ankle", ["Ice ankle"]),
        ):
            self.assertEqual([t["description"] for t in FIND.match_tasks(tasks, query)], expected, query)

        self.assertEqual(
            [t["description"] for t in REPORTS.filter_rows_by_search(tasks, "already played")],
            ["Play chess"],
        )
        self.assertEqual(
            [t["description"] for t in REPORTS.filter_rows_by_search(tasks, "just tied")],
            ["Tie shoes"],
        )

    def test_waiting_wait_dates_in_hygiene_and_dependencies(self):
        import task_reports as REPORTS

        self.assertTrue(REPORTS.is_waiting({"status": "waiting"}))
        self.assertTrue(REPORTS.is_waiting({"status": "pending", "wait": "20990101T000000Z"}))
        self.assertFalse(REPORTS.is_waiting({"status": "pending", "wait": "20200101T000000Z"}))

        subprocess.run(
            ["task", "import", "-"],
            input=json.dumps([{
                "uuid": "22222222-2222-4222-8222-222222222201",
                "description": "Deferred spring task",
                "project": "garden",
                "status": "pending",
                "wait": "20990101T070000Z",
                "entry": "20200101T120000Z",
                "modified": "20200101T120000Z",
            }]),
            env=self.env, text=True, check=True, capture_output=True,
        )
        self.run_command(
            "task", "add", "project:garden",
            "depends:22222222-2222-4222-8222-222222222201",
            "--", "Plant seedlings",
        )

        hygiene_cmd = (sys.executable, str(SCRIPTS / "task_reports.py"), "hygiene", "--render-report")
        hygiene_res = json.loads(self.run_command(*hygiene_cmd, "--project", "garden"))
        self.assertEqual(hygiene_res["counts"]["stale"], 0)
        self.assertEqual(hygiene_res["reply_to_user"], "No hygiene issues found in `garden`.")

        deps_cmd = (sys.executable, str(SCRIPTS / "task_reports.py"), "dependencies", "--render-report")
        overview = json.loads(self.run_command(*deps_cmd, "--project", "garden"))
        self.assertEqual(overview["blockers"][0]["readiness"], "waiting")
        self.assertIn("*Deferred spring task* (`garden`, waiting)", overview["reply_to_user"])

        prereq = json.loads(self.run_command(*deps_cmd, "--title", "Deferred spring task"))
        self.assertTrue(prereq["task"]["waiting"])
        self.assertFalse(prereq["task"]["actionable"])
        self.assertIn("- Status: waiting", prereq["reply_to_user"])

        dependent = json.loads(self.run_command(*deps_cmd, "--title", "Plant seedlings"))
        self.assertIn("- Start with: *Deferred spring task* (waiting)", dependent["reply_to_user"])

        inspect_cmd = (sys.executable, str(SCRIPTS / "task_reports.py"), "inspect", "--render-report")
        inspected = json.loads(self.run_command(*inspect_cmd, "--title", "Deferred spring task"))
        self.assertTrue(inspected["task"]["waiting"])
        self.assertIn("- Status: waiting · project: `garden`", inspected["reply_to_user"])

    def test_unseen_labels_and_projects_do_not_require_upfront_metadata(self):
        self.run_command("task", "add", "project:sec", "+lock", "--", "Existing sec task")
        existing_uuid = json.loads(self.run_command("task", "export"))[0]["uuid"]
        glossary_path = Path(self.env["TASKSCOUT_LABELS"])
        glossary_path.write_text(json.dumps({
            "auto_labeling": True,
            "projects": {"sec": {"observed": True}},
            "tags": {"lock": {"observed": True}},
        }), encoding="utf-8")
        writer = (sys.executable, str(SCRIPTS / "write_task.py"))

        created_with_tag = json.loads(self.run_command(
            *writer, "add", "--labels", "sec", "--labels", "brandnewtag", "--", "Pack lock picks",
        ))
        self.assertEqual(created_with_tag["project"], "sec")
        self.assertEqual(created_with_tag["tags"], ["brandnewtag"])

        created_with_project = json.loads(self.run_command(
            *writer, "add", "--project", "sec.locksport", "--", "Build Altoids locksmith kit",
        ))
        self.assertEqual(created_with_project["project"], "sec.locksport")

        modified_project = json.loads(self.run_command(
            *writer, "modify", existing_uuid, "--expect-title", "Existing sec task", "--project", "sec.unseen",
        ))
        self.assertEqual(modified_project["project"], "sec.unseen")

        meta = (sys.executable, str(SCRIPTS / "project_metadata.py"))
        self.run_command(*meta, "save", "sec.locksport", "Locksport and locks", "perpetual")
        hook = str(SCRIPTS.parent / "hooks" / "on-exit-skill-labels")
        self.run_command(sys.executable, hook, "--refresh")

        with patch.dict(os.environ, self.env):
            choices = MCP.label_choices()
        self.assertIn({"name": "sec.locksport", "meaning": "Locksport and locks"}, choices["projects"])

        created = json.loads(self.run_command(
            *writer, "add", "--labels", "sec.locksport", "--labels", "lock", "--", "Carry pocket picks",
        ))
        self.assertEqual(created["project"], "sec.locksport")
        self.assertEqual(created["tags"], ["lock"])
        self.assertEqual(created["confirmation"], "Added *Carry pocket picks* — project: `sec.locksport`; tags: `+lock`.")

        self.run_command(sys.executable, hook, "--refresh")
        refreshed = json.loads(glossary_path.read_text(encoding="utf-8"))
        self.assertTrue(refreshed["projects"]["sec.locksport"]["observed"])

        self.run_command(*writer, "delete", created_with_project["uuid"], "--expect-title", "Build Altoids locksmith kit")
        self.run_command(*writer, "delete", created["uuid"], "--expect-title", "Carry pocket picks")
        self.run_command(sys.executable, hook, "--refresh")
        pruned = json.loads(glossary_path.read_text(encoding="utf-8"))
        self.assertNotIn("sec.locksport", pruned["projects"])

    def test_post_write_label_correction_suggestion_aside(self):
        self.run_command("task", "add", "project:home", "+xmas", "--", "Hang holiday wreath")
        self.run_command("task", "add", "project:home", "+errands", "--", "Pick up hardware")
        self.run_command("task", "add", "project:home", "+decor", "--", "Untangle garland")
        self.run_command("task", "add", "project:home", "+gifts", "--", "Label gift bags")
        self.run_command("task", "add", "project:sec.locksport", "--", "Clean tension wrench")
        existing_uuid = json.loads(self.run_command("task", "+errands", "export"))[0]["uuid"]
        glossary_path = Path(self.env["TASKSCOUT_LABELS"])
        glossary_path.write_text(json.dumps({
            "auto_labeling": True,
            "projects": {
                "home": {"meaning": "Home upkeep", "intention": "perpetual", "observed": True},
                "sec.locksport": {"meaning": "Locksport", "intention": "perpetual", "observed": True},
            },
            "tags": {
                "xmas": {"observed": True}, "errands": {"observed": True},
                "decor": {"observed": True}, "gifts": {"observed": True},
            },
        }), encoding="utf-8")

        with patch.dict(os.environ, self.env):
            dotted = MCP.add_undated("Buy holiday lights", project="home.xmas", no_auto_labels=True)
            legit_new = MCP.add_undated("Paint shed", project="home.shed", no_auto_labels=True)
            dotted_label = MCP.add_undated("Wrap presents", labels=["home.errands"])
            tag_typo = MCP.add_undated("Drop off dry cleaning", labels=["home", "errand"])
            proj_typo = MCP.add_undated("File pin kit", project="sec.locksoprt", no_auto_labels=True)
            modified = MCP.modify_task(
                uuid=UUID(existing_uuid), expected_title="Pick up hardware", project="home.decor",
            )
            recurring = MCP.ensure_recurring_reminder(
                "Store holiday boxes", iter="P1Y", recurrence_type="fixed",
                first_due_date="2027-01-05", project="home.gifts", no_auto_labels=True,
            )

        self.assertEqual(dotted["status"], "ok")
        self.assertIsNone(dotted["project_definition_prompt"])
        self.assertEqual(dotted["label_suggestion"], "New project `home.xmas` — use `home` with `+xmas` instead?")
        self.assertIn("\n\n---\n\n", dotted["reply_to_user"])
        self.assertTrue(dotted["reply_to_user"].endswith(dotted["label_suggestion"]))

        self.assertEqual(legit_new["status"], "ok")
        self.assertNotIn("label_suggestion", legit_new)
        self.assertIsNotNone(legit_new["project_definition_prompt"])
        self.assertEqual(legit_new["project_definition_prompt"]["name"], "home.shed")
        self.assertEqual(
            legit_new["project_definition_prompt"]["question"],
            "What’s the `home.shed` project for — and is it perpetual, or at what point will you consider it done?",
        )
        self.assertTrue(
            legit_new["reply_to_user"].endswith(
                "\n\n---\n\n" + legit_new["project_definition_prompt"]["question"],
            ),
        )

        self.assertEqual(dotted_label["status"], "ok")
        self.assertEqual(dotted_label["task"]["tags"], ["home.errands"])
        self.assertEqual(
            dotted_label["label_suggestion"],
            "New tag `+home.errands` — use project `home` with `+errands` instead?",
        )

        self.assertEqual(tag_typo["status"], "ok")
        self.assertEqual(tag_typo["label_suggestion"], "New tag `+errand` — use `+errands` instead?")

        self.assertEqual(proj_typo["status"], "ok")
        self.assertEqual(proj_typo["label_suggestion"], "New project `sec.locksoprt` — use `sec.locksport` instead?")

        self.assertEqual(modified["status"], "ok")
        self.assertEqual(modified["label_suggestion"], "New project `home.decor` — use `home` with `+decor` instead?")
        self.assertIsNone(modified["project_definition_prompt"])

        self.assertEqual(recurring["status"], "ok")
        head, sep, tail = recurring["reply_to_user"].partition("\n\n---\n\n")
        self.assertEqual(sep, "\n\n---\n\n")
        self.assertIn("Repeats on the original schedule", head)
        self.assertEqual(tail, "New project `home.gifts` — use `home` with `+gifts` instead?")

    def test_predefined_project_visibility_and_delete_metadata(self):
        meta = (sys.executable, str(SCRIPTS / "project_metadata.py"))
        self.run_command(*meta, "save", "sec.locksoprt", "Locksport typo", "perpetual")
        self.run_command("task", "add", "project:activeproj", "--", "Active task")
        self.run_command("task", "add", "project:doneproj", "--", "Completed task")
        self.run_command("task", "project:doneproj", "done")
        glossary_path = Path(self.env["TASKSCOUT_LABELS"])
        glossary = json.loads(glossary_path.read_text(encoding="utf-8"))
        glossary["projects"]["doneproj"] = {
            "meaning": "Finished work",
            "intention": "perpetual",
            "observed": True,
        }
        glossary_path.write_text(json.dumps(glossary), encoding="utf-8")

        with patch.dict(os.environ, self.env):
            pending_labels = MCP.list_labels(kind="projects")
        self.assertEqual(pending_labels["status"], "ok")
        names = [item["name"] for item in pending_labels["inventory"]["projects"]]
        self.assertEqual(names, ["activeproj", "sec.locksoprt"])
        self.assertIn("- `sec.locksoprt` — 0 pending · perpetual · Locksport typo", pending_labels["reply_to_user"])

        with patch.dict(os.environ, self.env):
            blocked = MCP.delete_project_metadata("activeproj")
            missing = MCP.delete_project_metadata("nonexistent")
            removed = MCP.delete_project_metadata("sec.locksoprt")
        self.assertEqual(blocked["status"], "error")
        self.assertIn("non-deleted tasks", blocked["message"])
        self.assertEqual(missing["status"], "error")
        self.assertEqual(removed["status"], "ok")
        self.assertEqual(removed["reply_to_user"], "Deleted saved metadata for `sec.locksoprt`.")
        self.assertNotIn("sec.locksoprt", json.loads(glossary_path.read_text(encoding="utf-8"))["projects"])

    def test_list_labels_empty_filter_and_clean_write_errors(self):
        self.run_command("task", "add", "project:activeproj", "--", "Active task")
        self.run_command("task", "add", "project:doneproj", "--", "Completed task")
        self.run_command("task", "project:doneproj", "done")
        meta = (sys.executable, str(SCRIPTS / "project_metadata.py"))
        self.run_command(*meta, "save", "sec.locksport", "Locksport practice", "perpetual")
        glossary_path = Path(self.env["TASKSCOUT_LABELS"])
        glossary = json.loads(glossary_path.read_text(encoding="utf-8"))
        glossary["auto_labeling"] = True
        glossary_path.write_text(json.dumps(glossary), encoding="utf-8")

        with patch.dict(os.environ, self.env):
            all_labels = MCP.list_labels(kind="projects", filter="")
            multi_proj_err = MCP.add_undated("Build Altoids locksmith kit", labels=["activeproj", "sec.locksport"])
        self.assertEqual(all_labels["status"], "ok")
        self.assertEqual(all_labels["inventory"]["filter"], "-DELETED")
        self.assertEqual(
            [item["name"] for item in all_labels["inventory"]["projects"]],
            ["activeproj", "doneproj", "sec.locksport"],
        )
        self.assertEqual(multi_proj_err["status"], "error")
        self.assertTrue(multi_proj_err["message"].startswith("Multiple projects selected."))
        self.assertNotIn("Configuration override", multi_proj_err["message"])
        self.assertNotIn("Syncing with", multi_proj_err["message"])

    def test_complete_reports_recurring_next_occurrence_and_series_end(self):
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        zone = ZoneInfo("America/Boise")
        today = datetime.now(zone).date()
        tomorrow = today + timedelta(days=1)

        with patch.dict(os.environ, self.env):
            added = MCP.ensure_recurring_reminder(
                "Play chess", iter="P1D", recurrence_type="fixed+",
                first_due_date=today.isoformat(), no_auto_labels=True,
            )
            bounded = MCP.ensure_recurring_reminder(
                "Open door", iter=f"FREQ=DAILY;UNTIL={today.strftime('%Y%m%d')}T235959Z",
                recurrence_type="fixed+", first_due_date=today.isoformat(), first_due_time="09:00",
                no_auto_labels=True,
            )
            self.assertEqual(added["status"], "ok")
            self.assertEqual(bounded["status"], "ok")

            self.run_command("task", "add", f"due:{today.isoformat()}", "recur:1d", "--", "Classic daily")
            classic_child = next(
                r for r in json.loads(self.run_command("task", "export"))
                if r.get("parent") and r["status"] == "pending"
            )

            chess_done = MCP.complete_task(UUID(added["task"]["uuid"]))
            classic_done = MCP.complete_task(UUID(classic_child["uuid"]))
            bounded_done = MCP.complete_task(UUID(bounded["task"]["uuid"]))

        self.assertEqual(chess_done["status"], "ok")
        self.assertEqual(chess_done["task"]["next_occurrence"]["due"], f"{tomorrow.isoformat()} at 23:59:59")
        self.assertEqual(chess_done["task"]["next_occurrence"]["iter_type"], "fixed+")
        self.assertEqual(chess_done["task"]["next_occurrence"]["iter"], "P1D")
        self.assertIn("past", chess_done["task"]["next_occurrence"]["recurrence_note"])
        self.assertEqual(
            chess_done["reply_to_user"],
            f"Completed *Play chess*. Next occurrence due {tomorrow.isoformat()} at 23:59:59.",
        )
        self.assertEqual(
            chess_done["reply_to_user_bullet"],
            f"- Completed *Play chess*. Next occurrence due {tomorrow.isoformat()} at 23:59:59.",
        )
        self.assertEqual(classic_done["status"], "ok")
        self.assertEqual(classic_done["task"]["next_occurrence"]["recur"], "1d")
        self.assertEqual(
            classic_done["reply_to_user"],
            f"Completed *Classic daily*. Next occurrence due {tomorrow.isoformat()}.",
        )
        self.assertEqual(bounded_done["status"], "ok")
        self.assertTrue(bounded_done["task"]["series_ended"])
        self.assertEqual(
            bounded_done["reply_to_user"],
            "Completed *Open door*. Series complete (no further occurrences).",
        )

        with patch.object(
            MCP, "run",
            return_value={
                "status": "ok",
                "task": {
                    "uuid": str(UUID(int=1)),
                    "description": "Review plan",
                    "next_occurrence": {"uuid": str(UUID(int=2)), "scheduled": "2026-12-29"},
                },
                "reply_to_user": "Completed *Review plan*.",
                "reply_to_user_bullet": "- Completed *Review plan*.",
                "project_definition_prompt": None,
            },
        ):
            scheduled_done = MCP.complete_task(UUID(int=1))
        self.assertEqual(
            scheduled_done["reply_to_user"],
            "Completed *Review plan*. Next occurrence scheduled for 2026-12-29.",
        )

    def test_shared_timestamp_parsing_and_wip_helpers(self):
        from datetime import timezone
        from zoneinfo import ZoneInfo
        import task_dates as DATES

        utc_dt = DATES.parse_task_timestamp("20261227T065959Z")
        self.assertEqual(utc_dt.tzinfo, timezone.utc)
        self.assertEqual((utc_dt.hour, utc_dt.minute, utc_dt.second), (6, 59, 59))

        boise_dt = DATES.parse_task_timestamp("20261227T065959Z", ZoneInfo("America/Boise"))
        self.assertEqual((boise_dt.year, boise_dt.month, boise_dt.day, boise_dt.hour), (2026, 12, 26, 23))

        local_dt = DATES.parse_task_timestamp("20261227T065959Z", None)
        self.assertIsNotNone(local_dt.tzinfo)

        self.assertEqual(MCP._wip_args(None), [])
        self.assertEqual(MCP._wip_args(3), ["--wip-limit", "3"])
        self.assertEqual(MCP._wip_args("unlimited"), ["--wip-limit", "unlimited"])

    def test_modify_verifies_preserved_fields_and_reply_suffix_helper(self):
        import write_task as WRITE
        from contextlib import ExitStack

        resp = {"reply_to_user": "Done.", "reply_to_user_bullet": "- Done."}
        MCP._append_reply_suffix(resp, "")
        self.assertEqual(resp, {"reply_to_user": "Done.", "reply_to_user_bullet": "- Done."})
        MCP._append_reply_suffix(resp, " Next.")
        self.assertEqual(resp, {"reply_to_user": "Done. Next.", "reply_to_user_bullet": "- Done. Next."})

        uid = "33333333-3333-4333-8333-333333333301"
        before = {
            "uuid": uid,
            "description": "Mail card",
            "status": "pending",
            "project": "personal",
            "due": "20261231T065959Z",
            "annotations": [{"entry": "20261226T170000Z", "description": "Keep note"}],
            "id": 1,
            "urgency": 2.0,
            "modified": "20261226T170000Z",
        }
        drifted = {**before, "priority": "M", "annotations": []}
        self.assertEqual(
            set(WRITE._preserved_fields(before, {"id", "urgency", "modified", "status", "priority"})),
            {"uuid", "description", "project", "due", "annotations"},
        )
        with (
            patch.object(sys, "argv", ["write_task.py", "modify", uid, "--expect-title", "Mail card", "--priority", "M"]),
            patch.object(WRITE, "run_checked"),
            patch.object(WRITE, "write"),
            patch.object(WRITE, "record", side_effect=[before, drifted, drifted]),
        ):
            with self.assertRaisesRegex(ValueError, "Could not verify the requested state"):
                with ExitStack() as stack:
                    WRITE.main(stack)

        prereq_uid = "33333333-3333-4333-8333-333333333302"
        prereq = {"uuid": prereq_uid, "description": "Buy stamps", "status": "pending"}
        linked_drifted = {**before, "depends": [prereq_uid], "due": ""}
        with (
            patch.object(sys, "argv", ["write_task.py", "link-dependency", uid, prereq_uid]),
            patch.object(WRITE, "run_checked"),
            patch.object(WRITE, "write"),
            patch.object(WRITE, "record", side_effect=[before, prereq, linked_drifted]),
        ):
            with self.assertRaisesRegex(ValueError, "prerequisite link could not be verified"):
                with ExitStack() as stack:
                    WRITE.main(stack)

        before_linked = {**before, "depends": [prereq_uid]}
        unlinked_drifted = {**before, "project": ""}
        with (
            patch.object(sys, "argv", ["write_task.py", "unlink-dependency", uid, prereq_uid]),
            patch.object(WRITE, "run_checked"),
            patch.object(WRITE, "write"),
            patch.object(WRITE, "record", side_effect=[before_linked, prereq, unlinked_drifted]),
        ):
            with self.assertRaisesRegex(ValueError, "prerequisite removal could not be verified"):
                with ExitStack() as stack:
                    WRITE.main(stack)

    def test_add_scopes_exports_and_verifies_completed_only_project(self):
        import write_task as WRITE
        from contextlib import ExitStack
        from io import StringIO

        glossary_path = Path(self.env["TASKSCOUT_LABELS"])
        glossary_path.write_text(json.dumps({"auto_labeling": True, "projects": {}, "tags": {}}), encoding="utf-8")

        self.run_command("task", "add", "project:openproj", "--", "Open task")
        self.run_command("task", "add", "project:archived", "--", "Finished earlier")
        self.run_command("task", "project:archived", "done")
        self.run_command("task", "add", "project:archived2", "--", "Finished label only")
        self.run_command("task", "project:archived2", "done")
        self.run_command("task", "add", "project:gone", "--", "Deleted earlier")
        self.run_command("task", "project:gone", "delete")

        calls = []
        real_export = WRITE.export

        def traced_export(*filters):
            calls.append(filters)
            return real_export(*filters)

        with patch.dict(os.environ, self.env), patch.object(WRITE, "export", side_effect=traced_export):
            with (
                patch.object(sys, "argv", ["write_task.py", "add", "--no-auto-labels", "--", "Buy stamps"]),
                patch("sys.stdout", new_callable=StringIO),
            ):
                with ExitStack() as stack:
                    WRITE.main(stack)

            with (
                patch.object(sys, "argv", [
                    "write_task.py", "add", "--iter", "P1D", "--due", "today", "--timezone", "America/Boise",
                    "--no-auto-labels", "--", "Water plants",
                ]),
                patch("sys.stdout", new_callable=StringIO),
            ):
                with ExitStack() as stack:
                    WRITE.main(stack)

            with (
                patch.object(sys, "argv", ["write_task.py", "add", "--project", "archived", "--", "Follow up"]),
                patch("sys.stdout", new_callable=StringIO),
            ):
                with ExitStack() as stack:
                    WRITE.main(stack)

            with (
                patch.object(sys, "argv", ["write_task.py", "add", "--project", "gone", "--", "Allow unseen project"]),
                patch("sys.stdout", new_callable=StringIO),
            ):
                with ExitStack() as stack:
                    WRITE.main(stack)

            with (
                patch.object(sys, "argv", ["write_task.py", "add", "--labels", "archived2", "--", "Labeled follow up"]),
                patch("sys.stdout", new_callable=StringIO),
            ):
                with ExitStack() as stack:
                    WRITE.main(stack)

            with (
                patch.object(sys, "argv", ["write_task.py", "add", "--labels", "openproj", "--", "Open follow up"]),
                patch("sys.stdout", new_callable=StringIO),
            ):
                with ExitStack() as stack:
                    WRITE.main(stack)

        self.assertNotIn((), calls)
        self.assertNotIn(("-DELETED",), calls)
        scan_calls = [c for c in calls if not (len(c) == 1 and c[0].count("-") == 4)]
        self.assertEqual(scan_calls, [
            ("(", "+PENDING", "or", "+WAITING", ")"),
            ("(", "+PENDING", "or", "+WAITING", "or", "status:recurring", ")"),
            ("(", "+PENDING", "or", "+WAITING", ")"),
            ("project.is:archived", "-DELETED"),
            ("(", "+PENDING", "or", "+WAITING", ")"),
            ("project.is:gone", "-DELETED"),
            ("(", "+PENDING", "or", "+WAITING", ")"),
            ("-DELETED", "(", "project.is:archived2", "or", "+archived2", ")"),
            ("(", "+PENDING", "or", "+WAITING", ")"),
        ])

    def test_metadata_pending_scoped_snooze_validation_and_predefined_hygiene(self):
        from datetime import date
        from zoneinfo import ZoneInfo
        import project_metadata as PM
        import task_reports

        glossary_path = Path(self.env["TASKSCOUT_LABELS"])
        glossary_path.write_text(json.dumps({
            "projects": {
                "sec.locksport": {
                    "meaning": "Locksport practice and lockpicking kits",
                    "intention": "perpetual",
                },
            },
        }), encoding="utf-8")
        self.run_command("task", "add", "project:gone", "--", "Deleted task")
        self.run_command("task", "project:gone", "delete")
        self.run_command("task", "add", "project:active", "--", "Active task")
        self.run_command("task", "add", "--", "Buy lockpicking practice kit")

        calls = []
        real_task_rows = PM.task_rows

        def traced_rows(*filters):
            calls.append(filters)
            return real_task_rows(*filters)

        with patch.dict(os.environ, self.env), patch.object(PM, "task_rows", side_effect=traced_rows):
            unscoped = PM.pending()
            scoped = PM.pending(project="active")
        self.assertEqual([item["name"] for item in unscoped["projects"]], ["active"])
        self.assertEqual([item["name"] for item in scoped["projects"]], ["active"])
        self.assertEqual(calls, [("-DELETED", "project.any:"), ("project.is:active", "-DELETED")])

        with patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")):
            bad_snooze = MCP.snooze_project_metadata("bad name!")
            zero_snooze_meta = MCP.snooze_project_metadata("home", days=0)
        self.assertEqual(bad_snooze["status"], "error")
        self.assertIn("Invalid project name", bad_snooze["message"])
        self.assertEqual(zero_snooze_meta["status"], "error")
        self.assertEqual(zero_snooze_meta["message"], "Snooze for at least one day.")

        with patch.dict(os.environ, self.env):
            gone_proj = task_reports.projects_report("task", ["project:gone"], ZoneInfo("America/Boise"), date(2026, 12, 26))
            hygiene = task_reports.hygiene_report("task", [], ZoneInfo("America/Boise"), date(2026, 12, 26))
        self.assertEqual(gone_proj["count"], 0)
        unassigned = [item for item in hygiene["no_project"] if item["description"] == "Buy lockpicking practice kit"]
        self.assertEqual(unassigned[0]["suggested_project"], "sec.locksport")

        with patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")):
            bad_closeout = MCP.confirm_project_closeout("bad name!", "2026-12-26T00:00:00Z/abc")
            empty_event = MCP.confirm_project_closeout("home", " ")
            both_snooze = MCP.snooze_project_closeout("home", "ev", days=3, until_date="2026-12-30")
            bad_date = MCP.snooze_project_closeout("home", "ev", until_date="not-a-date")
            zero_snooze = MCP.snooze_project_closeout("home", "ev", days=0)
            neg_snooze = MCP.snooze_project_closeout("home", "ev", days=-1)
        for err in (bad_closeout, empty_event, both_snooze, bad_date, zero_snooze, neg_snooze):
            self.assertEqual(err["status"], "error")
        self.assertEqual(zero_snooze["message"], "Choose a future snooze date.")
        self.assertEqual(neg_snooze["message"], "Choose a future snooze date.")

    def test_upfront_mcp_validation_rejects_invalid_project_labels_and_report_scopes(self):
        uid = UUID("33333333-3333-4333-8333-333333333399")
        with (
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
            patch.object(MCP, "pending_label_selection", side_effect=AssertionError("unexpected glossary read")),
        ):
            bad_update_proj = MCP.update_project(uid, "Task", "bad project!")
            bad_add_proj = MCP.add_undated("Task", project="bad project!")
            bad_add_label = MCP.add_undated("Task", labels=["+bad"])
            conflict_add = MCP.add_undated("Task", no_auto_labels=True, labels=["home"])
            bad_recent_proj = MCP.recent(project="bad project!")
            bad_recent_tag = MCP.recent(tags=("+bad",))
            bad_recent_date = MCP.recent(start_date="2026-13-01")
            reversed_recent = MCP.recent(start_date="2026-12-30", end_date="2026-12-20")
            bad_projects = MCP.projects(project="bad project!")
            bad_deps = MCP.dependencies(project="bad project!")
            bad_hygiene = MCP.hygiene(project="bad project!")
            blank_add = MCP.add_undated("   ")
            done_add = MCP.add_undated("Task (done)")
            multiline_add = MCP.add_with_details("Line 1\nLine 2")
            with patch.dict(os.environ, {}, clear=True):
                blank_add_with_date = MCP.add_with_details("   ", deadline_date="today")
                blank_timing_date = MCP.update_timing(uid, "Task", deadline_date="   ")
            blank_recur = MCP.ensure_recurring_reminder(" ", "P1D", "fixed")
            done_rename = MCP.rename_task(uid, "Done (done)")
            self_link = MCP.link_dependency(uid, uid)
            self_unlink = MCP.unlink_dependency(uid, uid)
            bad_weekly_wait = MCP.weekly_review(waiting_for_tag="+bad")
            bad_weekly_someday = MCP.weekly_review(someday_tag="bad tag")
            bad_query_filter = MCP.query(filter="rc.hooks=off")
            bad_query_limit_mod = MCP.query(filter="limit.is:5")
            bad_query_quote = MCP.query(filter='project:"unclosed')
            bad_query_unclosed_paren = MCP.query(filter="( +PENDING")
            bad_query_empty_paren = MCP.query(filter="( )")
            bad_labels_filter = MCP.list_labels(filter="bareword")
            bad_labels_unmatched_paren = MCP.list_labels(filter="+PENDING )")
            empty_find_open = MCP.find_open("---")
            empty_find_closed = MCP.find_closed("   ", "completed")
            punct_inspect = MCP.inspect_task(title="---")
            empty_inspect = MCP.inspect_task()
            punct_deps = MCP.dependencies(title="---")
            same_alias = MCP.remember_lookup_alias("Buy stamps", "buy stamps")
            blank_alias = MCP.remember_lookup_alias("Buy stamps", "---")
            blank_iter_recur = MCP.ensure_recurring_reminder("Water plant", "   ", "fixed")
            blank_iter_change = MCP.change_recurrence_interval(uid, "Water plant", "   ")
            bad_iter_recur = MCP.ensure_recurring_reminder("Water plant", "weekly", "fixed")
            bad_iter_rolling = MCP.ensure_rolling_reminder("Water plant", "P0D")
            bad_iter_until = MCP.change_recurrence_interval(uid, "Water plant", "FREQ=DAILY;UNTIL=20260230T000000Z")
            blank_expect_timing = MCP.update_timing(uid, "   ", deadline_date="today")
            blank_expect_modify = MCP.start_task(uid, " ")
            blank_expect_rtype = MCP.change_recurrence_type(uid, " ", "fixed")
            blank_expect_rrule = MCP.change_recurrence_interval(uid, " ", "P1D")
            blank_expect_delete = MCP.delete_task(uid, " ")
            blank_expect_reopen = MCP.reopen_task(uid, " ")
            ws_deps = MCP.dependencies(project="   ")
            ws_hygiene = MCP.hygiene(project="   ")
            with patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}):
                bad_add_date = MCP.add_with_details("Task", deadline_date="2026-13-01")
                bad_add_time = MCP.add_with_details("Task", deadline_date="today", deadline_time="25:00")
                bad_recur_date = MCP.ensure_recurring_reminder("Water plant", "P1D", "fixed", first_due_date="not-a-date")
                bad_recur_time = MCP.ensure_recurring_reminder("Water plant", "P1D", "fixed", first_due_time="bad")
                recur_until_before_due = MCP.ensure_recurring_reminder(
                    "Water plant", "FREQ=DAILY;UNTIL=20261217T235959Z", "fixed", first_due_date="2026-12-18",
                )
                recur_wait_after_due = MCP.ensure_recurring_reminder(
                    "Water plant", "P1D", "fixed", first_due_date="2026-12-18", reminder_date="2026-12-19",
                )
                bad_timing_date = MCP.update_timing(uid, "Task", deadline_date="not-a-date")
                bad_timing_time = MCP.update_timing(uid, "Task", deadline_date="today", deadline_time="25:00")
                future_complete = MCP.complete_task(uid, completed_date="2099-01-01")
                bad_complete_date = MCP.complete_task(uid, completed_date="bad-date")
                future_recent_start = MCP.recent(start_date="2099-01-01")
                past_snooze = MCP.snooze_project_closeout("home", "ev", until_date="2020-01-01")
                with self.assertRaisesRegex(MCP.ToolError, r"expected start <= end <= today"):
                    MCP.history(end_date="2099-01-01")
                with self.assertRaisesRegex(MCP.ToolError, r"expected start <= end <= today"):
                    MCP.history(start_date="2099-01-01")
                with self.assertRaisesRegex(MCP.ToolError, "at most 366 chart periods"):
                    MCP.history(start_date="2020-01-01", end_date="2026-12-26", group="daily")
            with patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "Invalid/Zone"}):
                bad_recent_tz = MCP.recent(start_date="2026-12-20")
                bad_snooze_tz = MCP.snooze_project_closeout("home", "ev", until_date="2099-01-01")
                with self.assertRaises(MCP.ToolError):
                    MCP.history(start_date="2026-12-20")
            with self.assertRaisesRegex(MCP.ToolError, "Invalid project name"):
                MCP.history(project="bad project!")
            with self.assertRaisesRegex(MCP.ToolError, "Invalid tag name"):
                MCP.history(tags=("+bad",))
            with self.assertRaisesRegex(MCP.ToolError, "Provide start_date as YYYY-MM-DD."):
                MCP.history(start_date="2026-13-01")
            with self.assertRaisesRegex(MCP.ToolError, "start_date must be on or before end_date."):
                MCP.history(start_date="2026-12-30", end_date="2026-12-20")

        self.assertIn("Invalid project name", bad_update_proj["message"])
        self.assertIn("Invalid project name", bad_add_proj["message"])
        self.assertIn("Invalid label name", bad_add_label["message"])
        self.assertIn("Choose labels or disable automatic labeling", conflict_add["message"])
        self.assertIn("Invalid project name", bad_recent_proj["message"])
        self.assertIn("Invalid tag name", bad_recent_tag["message"])
        self.assertEqual(bad_recent_date["message"], "Provide start_date as YYYY-MM-DD.")
        self.assertEqual(reversed_recent["message"], "start_date must be on or before end_date.")
        self.assertIn("Invalid project name", bad_projects["message"])
        self.assertIn("Invalid project name", bad_deps["message"])
        self.assertIn("Invalid project name", bad_hygiene["message"])
        self.assertIn("nonempty single line", blank_add["message"])
        self.assertIn("completion status", done_add["message"])
        self.assertIn("nonempty single line", multiline_add["message"])
        self.assertIn("nonempty single line", blank_add_with_date["message"])
        self.assertIn("at least one changed date", blank_timing_date["message"])
        self.assertIn("nonempty single line", blank_recur["message"])
        self.assertIn("completion status", done_rename["message"])
        self.assertEqual(self_link["message"], "A task cannot depend on itself.")
        self.assertEqual(self_unlink["message"], "A task cannot depend on itself.")
        self.assertIn("Invalid tag name", bad_weekly_wait["message"])
        self.assertIn("Invalid tag name", bad_weekly_someday["message"])
        self.assertIn("Unsupported filter term", bad_query_filter["message"])
        self.assertIn("Unsupported filter term", bad_query_limit_mod["message"])
        self.assertEqual(bad_query_filter["reply_to_user"], "TaskScout couldn't generate the report.")
        self.assertIn("Unclosed quote", bad_query_quote["message"])
        self.assertIn("Unclosed '('", bad_query_unclosed_paren["message"])
        self.assertIn("Empty parentheses", bad_query_empty_paren["message"])
        self.assertIn("Unsupported filter term", bad_labels_filter["message"])
        self.assertIn("Unmatched ')'", bad_labels_unmatched_paren["message"])
        self.assertIn("word or number", empty_find_open["message"])
        self.assertIn("word or number", empty_find_closed["message"])
        self.assertIn("word or number", punct_inspect["message"])
        self.assertIn("word or number", punct_deps["message"])
        self.assertEqual(same_alias["message"], "Provide two distinct action phrases.")
        self.assertEqual(blank_alias["message"], "Provide two distinct action phrases.")
        self.assertEqual(blank_iter_recur["message"], "Provide a nonempty iteration rule.")
        self.assertEqual(blank_iter_change["message"], "Provide a nonempty iteration rule.")
        self.assertIn("ISO 8601 duration", bad_iter_recur["message"])
        self.assertIn("supported range", bad_iter_rolling["message"])
        self.assertRegex(
            bad_iter_until["message"],
            r"day (?:is out of range for month|\d+ must be in range 1\.\.28 for month 2)",
        )
        self.assertIn("Provide a project name", ws_deps["message"])
        self.assertIn("Provide a project name", ws_hygiene["message"])
        self.assertEqual(future_complete["message"], "Completion date cannot be in the future.")
        self.assertIn("YYYY-MM-DD", bad_complete_date["message"])
        self.assertIn("YYYY-MM-DD", bad_add_date["message"])
        self.assertIn("hour must be in 0..23", bad_add_time["message"])
        self.assertIn("YYYY-MM-DD", bad_recur_date["message"])
        self.assertIn("Invalid isoformat string", bad_recur_time["message"])
        self.assertEqual(recur_until_before_due["message"], "The recurrence end date precedes the first deadline.")
        self.assertEqual(recur_wait_after_due["message"], "The initial reminder/wait date cannot be after the first deadline.")
        self.assertIn("YYYY-MM-DD", bad_timing_date["message"])
        self.assertIn("hour must be in 0..23", bad_timing_time["message"])
        self.assertEqual(future_recent_start["message"], "start_date must be on or before end_date.")
        self.assertEqual(past_snooze["message"], "Choose a future snooze date.")
        self.assertIn("Invalid/Zone", bad_recent_tz["message"])
        self.assertIn("Invalid/Zone", bad_snooze_tz["message"])
        for err in (
            blank_expect_timing, blank_expect_modify, blank_expect_rtype,
            blank_expect_rrule, blank_expect_delete, blank_expect_reopen,
        ):
            self.assertEqual(err["message"], "Provide the expected task title.")
        self.assertEqual(empty_inspect["message"], "Provide a task uuid or title.")
        for report_err in (
            bad_recent_proj, bad_recent_tag, bad_recent_date, reversed_recent,
            bad_projects, bad_deps, bad_hygiene, ws_deps, ws_hygiene,
            bad_weekly_wait, bad_weekly_someday, bad_query_filter, bad_query_quote,
            bad_labels_filter, punct_inspect, empty_inspect, punct_deps,
            future_recent_start, bad_recent_tz,
        ):
            self.assertEqual(report_err["reply_to_user"], "TaskScout couldn't generate the report.")
        for err in (
            bad_update_proj, bad_add_proj, bad_add_label, conflict_add,
            bad_recent_proj, bad_recent_tag, bad_recent_date, reversed_recent,
            bad_projects, bad_deps, bad_hygiene, ws_deps, ws_hygiene,
            blank_add, done_add, multiline_add, blank_recur, done_rename,
            self_link, self_unlink, bad_weekly_wait, bad_weekly_someday,
            bad_query_filter, bad_query_quote, bad_labels_filter,
            empty_find_open, empty_find_closed, punct_inspect, empty_inspect, punct_deps,
            same_alias, blank_alias, blank_iter_recur, blank_iter_change,
            bad_iter_recur, bad_iter_rolling, bad_iter_until,
            blank_expect_timing, blank_expect_modify, blank_expect_rtype,
            blank_expect_rrule, blank_expect_delete, blank_expect_reopen,
            bad_add_date, bad_add_time, bad_recur_date, bad_recur_time,
            recur_until_before_due, recur_wait_after_due,
            bad_timing_date, bad_timing_time, future_complete, bad_complete_date,
            future_recent_start, past_snooze, bad_recent_tz, bad_snooze_tz,
        ):
            self.assertEqual(err["status"], "error")
        with patch.object(MCP, "run", side_effect=lambda *args, **kwargs: {"status": "error", "message": "boom"}):
            failed_labels = MCP.list_labels()
            failed_wip = MCP.set_wip_limit(3)
        self.assertEqual(failed_labels["reply_to_user"], "TaskScout couldn't generate the report.")
        self.assertNotIn("reply_to_user", failed_wip)

    def test_shared_history_window_validation(self):
        from datetime import date
        from io import StringIO
        import task_dates
        import task_history

        self.assertEqual(
            task_dates.resolve_history_window(date(2024, 1, 1), date(2026, 12, 26), "weekly", date(2026, 12, 26)),
            (date(2024, 1, 1), date(2026, 12, 26)),
        )
        with patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}), \
             patch.object(sys, "argv", ["task_history.py", "--start-date", "2020-01-01", "--end-date", "2026-12-26"]), \
             patch("sys.stderr", new_callable=StringIO) as stderr:
            with self.assertRaises(SystemExit) as exc:
                task_history.main()
        self.assertEqual(exc.exception.code, 2)
        self.assertIn("at most 366 chart periods", stderr.getvalue())

    def test_done_scopes_blocked_dependent_exports(self):
        from contextlib import ExitStack
        from io import StringIO
        import write_task as WRITE

        self.run_command("task", "add", "--", "First prerequisite")
        self.run_command("task", "add", "--", "Second prerequisite")
        rows = json.loads(self.run_command("task", "export"))
        p1 = next(r["uuid"] for r in rows if r["description"] == "First prerequisite")
        p2 = next(r["uuid"] for r in rows if r["description"] == "Second prerequisite")
        self.run_command("task", "add", f"depends:{p1}", "--", "Unblocked by first")
        self.run_command("task", "add", f"depends:{p1}", "--", "Also unblocked by first")
        self.run_command("task", "add", f"depends:{p1},{p2}", "--", "Needs both prerequisites")
        self.run_command("task", "add", f"depends:{p2}", "--", "Unrelated blocked task")
        rows = json.loads(self.run_command("task", "export"))
        u_one = next(r["uuid"] for r in rows if r["description"] == "Unblocked by first")
        u_two = next(r["uuid"] for r in rows if r["description"] == "Also unblocked by first")
        u_both = next(r["uuid"] for r in rows if r["description"] == "Needs both prerequisites")

        calls = []
        real_export = WRITE.export

        def traced_export(*filters):
            calls.append(filters)
            return real_export(*filters)

        out = StringIO()
        with (
            patch.dict(os.environ, self.env),
            patch.object(WRITE, "export", side_effect=traced_export),
            patch.object(sys, "argv", ["write_task.py", "done", p1]),
            patch("sys.stdout", out),
        ):
            with ExitStack() as stack:
                WRITE.main(stack)

        result = json.loads(out.getvalue())
        self.assertEqual(result["unblocked"], ["Unblocked by first", "Also unblocked by first"])
        self.assertNotIn(("+BLOCKED",), calls)
        self.assertIn(("+BLOCKED", f"depends.contains:{p1}"), calls)
        post_blocked = [c for c in calls if len(c) > 2 and c[:2] == ("+BLOCKED", "(")]
        self.assertEqual(len(post_blocked), 1)
        self.assertEqual(set(post_blocked[0][2:-1]) - {"or"}, {f"uuid:{u_one}", f"uuid:{u_two}", f"uuid:{u_both}"})
        unblocked_exports = [c for c in calls if c and c[0] == "("]
        self.assertEqual(len(unblocked_exports), 1)
        self.assertEqual(set(unblocked_exports[0][1:-1]) - {"or"}, {f"uuid:{u_one}", f"uuid:{u_two}"})

    def test_write_task_validates_iter_before_sync(self):
        from contextlib import ExitStack
        import write_task as WRITE

        uid = "33333333-3333-4333-8333-333333333399"
        for argv, pattern in (
            (["write_task.py", "add", "--timezone", "America/Boise", "--iter", "weekly", "--due", "2030-12-18", "Task"], "ISO 8601 duration"),
            (["write_task.py", "add", "--timezone", "America/Boise", "--iter", "FREQ=DAILY;UNTIL=20301217T235959Z", "--due", "2030-12-18", "Task"], "precedes the first deadline"),
            (["write_task.py", "change-recurrence-interval", uid, "--expect-title", "Task", "--iter", "weekly"], "ISO 8601 duration"),
        ):
            with (
                patch.dict(os.environ, self.env),
                patch.object(WRITE, "run_checked", side_effect=AssertionError("unexpected sync")),
                patch.object(sys, "argv", argv),
            ):
                with ExitStack() as stack, self.assertRaisesRegex(ValueError, pattern):
                    WRITE.main(stack)

    def test_configured_timezone_and_normalized_query_filter(self):
        from datetime import date, datetime
        from unittest.mock import call
        import project_metadata
        import task_dates

        with patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "", "TZ": "America/New_York"}, clear=False):
            self.assertIsNone(task_dates.configured_timezone())
            self.assertEqual(task_dates.configured_timezone("TASKSCOUT_TIMEZONE", "TZ").key, "America/New_York")
        self.assertEqual(task_dates.validate_date_range(" 2026-12-20 ", "2026-12-26"), (
            date(2026, 12, 20), date(2026, 12, 26),
        ))
        with self.assertRaisesRegex(ValueError, "Provide until_date as YYYY-MM-DD."):
            task_dates.parse_iso_date(datetime(2026, 12, 20), "until_date")
        with self.assertRaisesRegex(ValueError, "Provide until_date as YYYY-MM-DD."):
            project_metadata.update_closeout("home", "ev", snooze=True, until="")
        self.assertEqual(task_dates.resolve_snooze_until(days=3, today=date(2026, 12, 27)), date(2026, 12, 30))
        self.assertEqual(
            task_dates.resolve_snooze_until(until_date="2026-12-30", today=date(2026, 12, 27)),
            date(2026, 12, 30),
        )
        with self.assertRaisesRegex(ValueError, "Choose a future snooze date."):
            task_dates.resolve_snooze_until(days=0, today=date(2026, 12, 27))
        with patch.object(MCP, "rendered_report", return_value={"status": "ok", "reply_to_user": "ok"}) as mocked:
            MCP.query(filter="   ")
        mocked.assert_called_once_with("query", "--filter=( +PENDING or +WAITING )", "--limit", "20", include_details=False)
        with patch.object(MCP, "_run_with_reply", return_value={"status": "ok", "reply_to_user": "ok"}) as mocked_labels:
            MCP.list_labels(filter="   ")
            MCP.list_labels(kind="tags", filter="  +PENDING  ")
        self.assertEqual(
            mocked_labels.call_args_list,
            [
                call(SCRIPTS / "task_reports.py", "labels", "--kind", "both", "--filter=-DELETED", key="inventory", report_error=True),
                call(SCRIPTS / "task_reports.py", "labels", "--kind", "tags", "--filter=+PENDING", key="inventory", report_error=True),
            ],
        )

    def test_upfront_auto_labeling_checks_avoid_subprocesses(self):
        import project_metadata as PM

        labels_file = Path(self.env["TASKSCOUT_LABELS"])
        labels_file.write_text(
            json.dumps({
                "auto_labeling": True,
                "tags": {"errand": {"observed": True, "meaning": "Short local trip"}},
            }),
            encoding="utf-8",
        )
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
        ):
            existing_tag = MCP.save_tag_meaning("errand", "Duplicate meaning", True)
        self.assertEqual(existing_tag, {
            "status": "ok",
            "tag": {"name": "errand", "meaning": "Short local trip", "saved": False},
        })

        labels_file.write_text(json.dumps({"auto_labeling": False}), encoding="utf-8")
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
            patch.object(PM, "task_rows", side_effect=AssertionError("unexpected Taskwarrior export")),
        ):
            disabled_add = MCP.add_undated("Buy stamps", labels=["home"])
            disabled_tag = MCP.save_tag_meaning("fun", "Recreation", True)
            self.assertIsNone(MCP.pending_label_selection([], False))
            self.assertIsNone(MCP.pending_label_selection(None, False))
            with self.assertRaisesRegex(ValueError, "Automatic labeling is disabled"):
                PM.save_tag_meaning("fun", "Recreation", inferred=True)

            labels_file.write_text("{not-json", encoding="utf-8")
            corrupt_add = MCP.add_undated("Buy stamps", labels=["home"])
            corrupt_tag = MCP.save_tag_meaning("fun", "Recreation", True)
            self.assertIsNone(MCP.pending_label_selection([], False))

        self.assertEqual(disabled_add["status"], "error")
        self.assertIn("Judgment-based labeling is disabled", disabled_add["message"])
        self.assertEqual(disabled_tag["status"], "error")
        self.assertIn("Automatic labeling is disabled", disabled_tag["message"])
        self.assertEqual(corrupt_add["status"], "error")
        self.assertIn("Could not read the private label glossary", corrupt_add["message"])
        self.assertEqual(corrupt_tag["status"], "error")
        self.assertIn("Could not read the private label glossary", corrupt_tag["message"])

        labels_file.write_text(
            json.dumps({
                "auto_labeling": True,
                "tags": {"errand": {"observed": True, "meaning": "Short local trip"}},
            }),
            encoding="utf-8",
        )
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
        ):
            existing_tag = MCP.save_tag_meaning("errand", "Duplicate meaning", True)
        self.assertEqual(existing_tag, {
            "status": "ok",
            "tag": {"name": "errand", "meaning": "Short local trip", "saved": False},
        })

        labels_file.write_text(json.dumps({"auto_labeling": False}), encoding="utf-8")
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP, "run", return_value={"status": "ok", "task": {"uuid": "33333333-3333-4333-8333-333333333399"}, "reply_to_user": "Added.", "reply_to_user_bullet": "- Added."}) as mock_run,
        ):
            empty_labels_add = MCP.add_undated("Buy stamps", labels=[])
        self.assertEqual(empty_labels_add["status"], "ok")
        mock_run.assert_called_once()

    def test_write_task_batches_multi_step_sync_and_validates_denotate_upfront(self):
        from contextlib import ExitStack
        from io import StringIO
        import write_task as WRITE

        real_task = WRITE.task
        task_calls = []

        def traced_task(*args, **kwargs):
            task_calls.append(args)
            return real_task(*args, **kwargs)

        add_out = StringIO()
        with (
            patch.dict(os.environ, self.env),
            patch.object(WRITE, "task", side_effect=traced_task),
            patch.object(
                sys,
                "argv",
                ["write_task.py", "add", "--no-auto-labels", "--start", "--annotate", "https://example.com", "--", "Check portal"],
            ),
            patch("sys.stdout", add_out),
        ):
            with ExitStack() as stack:
                WRITE.main(stack)

        added = json.loads(add_out.getvalue())
        uid = added["uuid"]
        self.assertTrue(added["start"])
        self.assertEqual([n["description"] for n in added["annotations"]], ["https://example.com"])
        self.assertEqual(sum(1 for args in task_calls if args == ("sync",)), 2)
        self.assertEqual(sum(1 for args in task_calls if args[-1] == "export"), 2)

        task_calls.clear()
        mod_out = StringIO()
        with (
            patch.dict(os.environ, self.env),
            patch.object(WRITE, "task", side_effect=traced_task),
            patch.object(
                sys,
                "argv",
                ["write_task.py", "modify", uid, "--expect-title", "Check portal", "--priority", "H", "--denotate", "https://example.com"],
            ),
            patch("sys.stdout", mod_out),
        ):
            with ExitStack() as stack:
                WRITE.main(stack)

        modified = json.loads(mod_out.getvalue())
        self.assertEqual(modified["priority"], "H")
        self.assertEqual(modified.get("annotations", []), [])
        self.assertEqual(sum(1 for args in task_calls if args == ("sync",)), 2)
        self.assertEqual(sum(1 for args in task_calls if args[-1] == "export"), 2)

        task_calls.clear()
        with (
            patch.dict(os.environ, self.env),
            patch.object(WRITE, "task", side_effect=traced_task),
            patch.object(
                sys,
                "argv",
                ["write_task.py", "modify", uid, "--expect-title", "Check portal", "--priority", "L", "--denotate", "missing"],
            ),
        ):
            with ExitStack() as stack, self.assertRaisesRegex(ValueError, "No matching annotation found"):
                WRITE.main(stack)

        self.assertEqual(sum(1 for args in task_calls if args == ("sync",)), 1)
        stored = json.loads(self.run_command("task", uid, "export"))[0]
        self.assertEqual(stored["priority"], "H")

    def test_write_task_modify_same_project_reuses_before_row(self):
        from contextlib import ExitStack
        from io import StringIO
        import write_task as WRITE

        self.run_command("task", "add", "project:home", "--", "Paint trim")
        uid = json.loads(self.run_command("task", "export"))[0]["uuid"]
        Path(self.env["TASKSCOUT_LABELS"]).write_text(json.dumps({"auto_labeling": True}), encoding="utf-8")

        real_task = WRITE.task
        task_calls = []

        def traced_task(*args, **kwargs):
            task_calls.append(args)
            return real_task(*args, **kwargs)

        out = StringIO()
        with (
            patch.dict(os.environ, self.env),
            patch.object(WRITE, "task", side_effect=traced_task),
            patch.object(sys, "argv", ["write_task.py", "modify", uid, "--expect-title", "Paint trim", "--project", "home"]),
            patch("sys.stdout", out),
        ):
            with ExitStack() as stack:
                WRITE.main(stack)

        result = json.loads(out.getvalue())
        self.assertEqual(result["project"], "home")
        self.assertEqual(sum(1 for args in task_calls if args == ("sync",)), 1)
        self.assertEqual(sum(1 for args in task_calls if args[-1] == "export"), 1)

    def test_write_task_noop_dependency_and_recurrence_skip_extra_exports(self):
        from contextlib import ExitStack
        from io import StringIO
        import write_task as WRITE

        self.run_command("task", "add", "--", "Buy filter")
        prereq_uid = json.loads(self.run_command("task", "export"))[0]["uuid"]
        self.run_command("task", "add", f"depends:{prereq_uid}", "--", "Replace filter")
        target_uid = next(
            row["uuid"] for row in json.loads(self.run_command("task", "export"))
            if row["description"] == "Replace filter"
        )
        self.run_command(
            "task", "add", "due:2027-01-10T23:59:59", "iter:P1W", "iter_type:fixed", "--", "Weekly check",
        )
        iter_uid = next(
            row["uuid"] for row in json.loads(self.run_command("task", "export"))
            if row["description"] == "Weekly check"
        )
        self.run_command(
            "task", "add", "due:2027-01-05T23:59:59", "iter:FREQ=DAILY;COUNT=1", "iter_type:chained", "--", "Single habit",
        )
        ended_uid = next(
            row["uuid"] for row in json.loads(self.run_command("task", "export"))
            if row["description"] == "Single habit"
        )

        real_task = WRITE.task
        task_calls = []

        def traced_task(*args, **kwargs):
            task_calls.append(args)
            return real_task(*args, **kwargs)

        def run_write(*argv):
            task_calls.clear()
            out = StringIO()
            with (
                patch.dict(os.environ, self.env),
                patch.object(WRITE, "task", side_effect=traced_task),
                patch.object(sys, "argv", ["write_task.py", *argv]),
                patch("sys.stdout", out),
            ):
                with ExitStack() as stack:
                    WRITE.main(stack)
            return json.loads(out.getvalue()), list(task_calls)

        linked, calls = run_write("link-dependency", target_uid, prereq_uid)
        self.assertEqual(linked["confirmation"], "*Replace filter* — depends on: *Buy filter*.")
        self.assertEqual(sum(1 for args in calls if args == ("sync",)), 1)
        self.assertEqual(sum(1 for args in calls if args[-1] == "export"), 2)
        self.assertFalse(any("modify" in args for args in calls))

        unlinked, calls = run_write("unlink-dependency", prereq_uid, target_uid)
        self.assertEqual(unlinked["confirmation"], "*Buy filter* — no longer depends on: *Replace filter*.")
        self.assertEqual(sum(1 for args in calls if args == ("sync",)), 1)
        self.assertEqual(sum(1 for args in calls if args[-1] == "export"), 2)
        self.assertFalse(any("modify" in args for args in calls))

        rtype, calls = run_write("change-recurrence-type", iter_uid, "--expect-title", "Weekly check", "fixed")
        self.assertEqual(rtype["confirmation"], "*Weekly check* now uses `fixed` recurrence.")
        self.assertEqual(sum(1 for args in calls if args == ("sync",)), 1)
        self.assertEqual(sum(1 for args in calls if args[-1] == "export"), 1)
        self.assertFalse(any("modify" in args for args in calls))

        rrule, calls = run_write("change-recurrence-interval", iter_uid, "--expect-title", "Weekly check", "--iter", "P1W")
        self.assertEqual(rrule["confirmation"], "*Weekly check* now uses iteration rule `P1W`.")
        self.assertEqual(sum(1 for args in calls if args == ("sync",)), 1)
        self.assertEqual(sum(1 for args in calls if args[-1] == "export"), 1)
        self.assertFalse(any("modify" in args for args in calls))

        done_ended, calls = run_write(
            "done", ended_uid, "--date", "2026-12-26", "--timezone", "America/Boise",
        )
        self.assertTrue(done_ended["series_ended"])
        self.assertEqual(sum(1 for args in calls if args == ("status:iterative", "export")), 2)

    def test_timing_cli_args_normalizes_whitespace_and_rejects_blank_clock_dates(self):
        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}),
            patch.object(MCP, "pending_label_selection", return_value=None),
            patch.object(MCP, "run", return_value={"status": "ok", "task": {"description": "Task", "iter": "P2D"}, "reply_to_user": "ok", "reply_to_user_bullet": "- ok"}) as mocked_run,
        ):
            ws_add_clock = MCP.add_with_details("Call dentist", deadline_date="   ", deadline_time="09:00")
            ws_recur_clock = MCP.ensure_recurring_reminder(
                "Water plant", "P2D", "chained", reminder_date="   ", reminder_time="08:00",
            )
            mocked_run.assert_not_called()
            self.assertEqual(ws_add_clock, {"status": "error", "message": "A clock time needs a corresponding date."})
            self.assertEqual(ws_recur_clock, {"status": "error", "message": "A clock time needs a corresponding date."})

            padded_add = MCP.add_with_details(
                "Call dentist", deadline_date=" 2026-12-28 ", deadline_time=" 09:00 ", no_auto_labels=True,
            )
            self.assertEqual(padded_add["status"], "ok")
            self.assertEqual(
                mocked_run.call_args.args[1:],
                ("add", "--timezone", "America/Boise", "--no-auto-labels",
                 "--due", "2026-12-28", "--due-time", "09:00", "--", "Call dentist"),
            )

            mocked_run.reset_mock()
            ws_recur = MCP.ensure_recurring_reminder(
                "Water plant", " P2D ", "chained", first_due_date="   ", no_auto_labels=True,
            )
            self.assertEqual(ws_recur["status"], "ok")
            self.assertEqual(
                mocked_run.call_args.args[1:],
                ("add", "--iter=P2D", "--repeat-type", "chained", "--due", "today",
                 "--timezone", "America/Boise", "--no-auto-labels", "--", "Water plant"),
            )

            mocked_run.reset_mock()
            uid = UUID("33333333-3333-4333-8333-333333333399")
            padded_update = MCP.update_timing(
                uid, "Call dentist", deadline_date=" clear ", scheduled_date=" 2026-12-29 ",
            )
            self.assertEqual(padded_update["status"], "ok")
            self.assertEqual(
                mocked_run.call_args.args[1:],
                ("modify", str(uid), "--expect-title", "Call dentist",
                 "--timezone", "America/Boise", "--due", "clear", "--scheduled", "2026-12-29"),
            )

            mocked_run.reset_mock()
            padded_rrule = MCP.change_recurrence_interval(uid, "Water plant", " P1W ")
            self.assertEqual(padded_rrule["status"], "ok")
            self.assertEqual(
                mocked_run.call_args.args[1:],
                ("change-recurrence-interval", str(uid), "--expect-title=Water plant", "--iter=P1W"),
            )

        with patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "Invalid/Zone"}):
            bad_tz_rrule = MCP.change_recurrence_interval(uid, "Water plant", "P1W")
        self.assertIn("Invalid/Zone", bad_tz_rrule["message"])

        import io
        import write_task as WT

        with patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise", "TZ": "UTC"}):
            # 2026-12-27T01:00:00Z is 2026-12-26T18:00:00-07:00 in Boise, before 2026-12-27T00:00:00-07:00.
            WT.validate_iteration_change({"due": "20261227T010000Z"}, "FREQ=DAILY;UNTIL=20261227")

    def test_report_error_reply_and_project_scope_helper(self):
        with patch.object(
            MCP, "run",
            return_value={"status": "error", "message": "Taskwarrior sync failed: timeout"},
        ):
            labels_err = MCP.list_labels()
        self.assertEqual(labels_err["status"], "error")
        self.assertEqual(labels_err["reply_to_user"], "Taskwarrior sync failed. I couldn't generate the report.")

        with patch.object(
            MCP, "run",
            return_value={"status": "error", "message": "Other error"},
        ):
            other_err = MCP.list_labels()
        self.assertEqual(other_err["reply_to_user"], "TaskScout couldn't generate the report.")

        self.assertEqual(MCP._project_scope_args(""), ([], None))
        self.assertEqual(MCP._project_scope_args(" home "), (["--project", "home"], None))
        bad_args, bad_err = MCP._project_scope_args("bad project")
        self.assertEqual(bad_args, [])
        self.assertEqual(bad_err["status"], "error")
        self.assertEqual(bad_err["reply_to_user"], "TaskScout couldn't generate the report.")

    def test_upfront_report_timezone_and_merged_project_metadata_validation(self):
        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "Invalid/Zone"}),
            patch.object(MCP, "run") as mocked_run,
        ):
            bad_agenda = MCP.agenda()
            bad_recent = MCP.recent(days=7)
            bad_projects = MCP.projects()
        mocked_run.assert_not_called()
        for err in (bad_agenda, bad_recent, bad_projects):
            self.assertEqual(err["status"], "error")
            self.assertIn("Invalid/Zone", err["message"])
            self.assertEqual(err["reply_to_user"], "TaskScout couldn't generate the report.")

        import project_metadata as PM

        with tempfile.TemporaryDirectory() as tmpdir:
            labels = Path(tmpdir) / "labels.json"
            labels.write_text(json.dumps({
                "projects": {
                    "perpetual_proj": {"meaning": "Ongoing help", "intention": "perpetual"},
                }
            }), encoding="utf-8")
            with (
                patch.dict(os.environ, {"TASKSCOUT_LABELS": str(labels)}),
                patch.object(PM, "_has_non_deleted_project_task", side_effect=AssertionError("unexpected task export")) as mocked_has_task,
            ):
                with self.assertRaisesRegex(ValueError, "purpose and a finite or perpetual intention"):
                    PM.update("brand_new", meaning="Missing intention")
                with self.assertRaisesRegex(ValueError, "finish condition"):
                    PM.update("perpetual_proj", intention="finite")
            mocked_has_task.assert_not_called()

            with (
                patch.dict(os.environ, {"TASKSCOUT_LABELS": str(labels)}),
                patch.object(PM, "_has_non_deleted_project_task", return_value=False),
            ):
                saved = PM.update("perpetual_proj", meaning="Family help")
            self.assertEqual(saved["meaning"], "Family help")
            self.assertEqual(saved["intention"], "perpetual")

    def test_run_and_list_labels_validate_timezone_before_subprocess(self):
        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "Invalid/Zone"}),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")) as mocked_subproc,
        ):
            bad_add = MCP.add_undated("Buy milk", no_auto_labels=True)
            bad_complete = MCP.complete_task(UUID("33333333-3333-4333-8333-333333333399"))
            bad_labels = MCP.list_labels()
        mocked_subproc.assert_not_called()
        self.assertEqual(bad_add["status"], "error")
        self.assertIn("Invalid/Zone", bad_add["message"])
        self.assertEqual(bad_complete["status"], "error")
        self.assertIn("Invalid/Zone", bad_complete["message"])
        self.assertEqual(bad_labels["status"], "error")
        self.assertIn("Invalid/Zone", bad_labels["message"])
        self.assertEqual(bad_labels["reply_to_user"], "TaskScout couldn't generate the report.")

        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "Invalid/Zone"}),
            patch.object(MCP, "run") as mocked_run,
        ):
            mocked_labels = MCP.list_labels()
        mocked_run.assert_not_called()
        self.assertEqual(mocked_labels["status"], "error")
        self.assertEqual(mocked_labels["reply_to_user"], "TaskScout couldn't generate the report.")

        import io
        import write_task as WT

        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "", "TZ": "America/New_York"}, clear=False),
            patch.object(WT, "record", side_effect=[
                {"uuid": "33333333-3333-4333-8333-333333333399", "description": "Check", "status": "iterative", "iter": "P1W", "iter_type": "fixed"},
                {"uuid": "33333333-3333-4333-8333-333333333399", "description": "Check", "status": "iterative", "iter": "FREQ=DAILY;UNTIL=20261228T045959Z", "iter_type": "fixed"},
            ]),
            patch.object(WT, "run_checked"),
            patch.object(WT, "write"),
            patch("sys.argv", ["write_task.py", "change-recurrence-interval", "33333333-3333-4333-8333-333333333399", "--expect-title", "Check", "--iter", "FREQ=DAILY;UNTIL=20261228T045959Z"]),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            with WT.ExitStack() as stack:
                WT.main(stack)
        payload = json.loads(out.getvalue())
        self.assertEqual(
            payload["confirmation"],
            "*Check* now uses iteration rule `FREQ=DAILY;UNTIL=2026-12-27 at 23:59:59`.",
        )

    def test_classic_to_iterative_validates_end_date_before_writes(self):
        import write_task as WT

        template_uuid = "44444444-4444-4444-8444-444444444401"
        child_uuid = "44444444-4444-4444-8444-444444444402"
        before = {
            "uuid": child_uuid,
            "parent": template_uuid,
            "description": "Pay rent",
            "status": "pending",
            "recur": "monthly",
            "due": "20261231T235959Z",
        }
        rows = [
            {
                "uuid": template_uuid,
                "description": "Pay rent",
                "status": "recurring",
                "recur": "monthly",
                "rtype": "periodic",
            },
            before,
        ]
        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}),
            patch.object(WT, "export", return_value=rows),
            patch.object(WT, "initial_iteration_wait", side_effect=AssertionError("unexpected probe")) as mocked_wait,
            patch.object(WT, "write", side_effect=AssertionError("unexpected write")) as mocked_write,
        ):
            with self.assertRaisesRegex(ValueError, "end date precedes the current occurrence"):
                WT.classic_to_iterative(before, "fixed", interval="FREQ=MONTHLY;UNTIL=20261220T235959Z")
        mocked_wait.assert_not_called()
        mocked_write.assert_not_called()

    def test_query_renders_waiting_on_deferred_iterative_and_interval_requires_title(self):
        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "Invalid/Zone"}),
            patch.object(MCP, "run") as mocked_run,
        ):
            blank_title = MCP.change_recurrence_interval(
                UUID("44444444-4444-4444-8444-444444444409"), "   ", "P1W",
            )
        mocked_run.assert_not_called()
        self.assertEqual(blank_title, {"status": "error", "message": "Provide the expected task title."})

        with patch.dict(os.environ, self.env):
            added = MCP.ensure_recurring_reminder(
                "Water orchids",
                "P1W",
                "chained",
                first_due_date="2099-01-05",
                reminder_date="2099-01-02",
                no_auto_labels=True,
            )
            self.assertEqual(added["status"], "ok")
            queried = MCP.query(filter="status:iterative")
            detailed = MCP.query(filter="status:iterative", include_details=True)

        self.assertEqual(queried["status"], "ok")
        self.assertIn(
            "- Water orchids — status: waiting · repeats: chained `P1W` · wait: 2099-01-02 · due: 2099-01-05",
            queried["reply_to_user"],
        )
        self.assertEqual(detailed["tasks"][0]["status"], "iterative")
        self.assertTrue(detailed["tasks"][0]["waiting"])

    def test_save_project_metadata_validates_merged_upfront_and_fixed_reminder_includes_due(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            labels = Path(tmpdir) / "labels.json"
            labels.write_text(json.dumps({
                "projects": {
                    "perpetual_proj": {"meaning": "Ongoing help", "intention": "perpetual"},
                }
            }), encoding="utf-8")
            with (
                patch.dict(os.environ, {"TASKSCOUT_LABELS": str(labels)}),
                patch.object(MCP, "run") as mocked_run,
            ):
                bad_new = MCP.save_project_metadata("brand_new", meaning="Missing intention")
                bad_switch = MCP.save_project_metadata("perpetual_proj", intention="finite")
            mocked_run.assert_not_called()
            self.assertEqual(bad_new["status"], "error")
            self.assertIn("purpose and a finite or perpetual intention", bad_new["message"])
            self.assertEqual(bad_switch["status"], "error")
            self.assertIn("finish condition", bad_switch["message"])

        import io
        import write_task as WT

        template_uuid = "55555555-5555-4555-8555-555555555501"
        child_uuid = "55555555-5555-4555-8555-555555555502"
        child = {
            "uuid": child_uuid,
            "parent": template_uuid,
            "description": "Pay rent",
            "status": "pending",
            "recur": "monthly",
            "due": "20990115T070000Z",
        }
        template = {
            "uuid": template_uuid,
            "description": "Pay rent",
            "status": "recurring",
            "recur": "monthly",
            "rtype": "periodic",
        }
        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}),
            patch.object(WT, "run_checked"),
            patch.object(WT, "record", side_effect=[child, template]),
            patch.object(WT, "export", return_value=[child]),
            patch("sys.argv", ["write_task.py", "change-recurrence-type", child_uuid, "fixed", "--expect-title", "Pay rent"]),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            with WT.ExitStack() as stack:
                WT.main(stack)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["due_local"], "2099-01-15T00:00:00-07:00")
        self.assertEqual(payload["confirmation"], "Found existing fixed reminder *Pay rent* — due: 2099-01-15.")

    def test_closeout_upfront_glossary_validation_and_reopen_includes_local_due(self):
        import io
        import write_task as WT

        Path(self.env["TASKSCOUT_LABELS"]).write_text(json.dumps({
            "projects": {
                "ongoing": {"meaning": "Ongoing", "intention": "perpetual"},
                "doneproj": {
                    "meaning": "Finished",
                    "intention": "finite",
                    "finish_condition": "Shipped",
                    "closeout_confirmed": "2026-12-26T00:00:00Z/abc",
                },
            },
        }), encoding="utf-8")
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
        ):
            missing = MCP.confirm_project_closeout("unknown", "2026-12-26T00:00:00Z/abc")
            perpetual = MCP.snooze_project_closeout("ongoing", "2026-12-26T00:00:00Z/abc")
            confirmed = MCP.snooze_project_closeout("doneproj", "2026-12-26T00:00:00Z/abc")
        self.assertEqual(missing, {"status": "error", "message": "That project closeout is no longer current."})
        self.assertEqual(perpetual, {"status": "error", "message": "That project closeout is no longer current."})
        self.assertEqual(confirmed, {"status": "error", "message": "That project closeout is already confirmed."})

        task_uuid = "11111111-1111-4111-8111-111111111199"
        completed = {"uuid": task_uuid, "description": "File taxes", "status": "completed", "due": "20990416T055959Z"}
        reopened = {"uuid": task_uuid, "description": "File taxes", "status": "pending", "due": "20990416T055959Z"}
        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}),
            patch.object(WT, "run_checked"),
            patch.object(WT, "write"),
            patch.object(WT, "record", side_effect=[completed, reopened]),
            patch("sys.argv", ["write_task.py", "reopen", task_uuid, "--expect-title", "File taxes"]),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            with WT.ExitStack() as stack:
                WT.main(stack)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["due_local"], "2099-04-15T23:59:59-06:00")
        self.assertEqual(payload["confirmation"], "Reopened *File taxes* — due: 2099-04-15.")

    def test_date_only_due_confirmations_suppress_23_59_59_across_writes(self):
        import io
        import write_task as WT

        task_uuid = "11111111-1111-4111-8111-111111111188"
        template_uuid = "55555555-5555-4555-8555-555555555581"
        child_uuid = "55555555-5555-4555-8555-555555555582"
        child = {
            "uuid": child_uuid,
            "parent": template_uuid,
            "description": "Pay rent",
            "status": "pending",
            "recur": "monthly",
            "due": "20990116T065959Z",  # 2099-01-15T23:59:59-07:00
        }
        template = {
            "uuid": template_uuid,
            "description": "Pay rent",
            "status": "recurring",
            "recur": "monthly",
            "rtype": "periodic",
        }
        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}),
            patch.object(WT, "run_checked"),
            patch.object(WT, "record", side_effect=[child, template]),
            patch.object(WT, "export", return_value=[child]),
            patch("sys.argv", ["write_task.py", "change-recurrence-type", child_uuid, "fixed", "--expect-title", "Pay rent"]),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            with WT.ExitStack() as stack:
                WT.main(stack)
        fixed_payload = json.loads(out.getvalue())
        self.assertEqual(fixed_payload["confirmation"], "Found existing fixed reminder *Pay rent* — due: 2099-01-15.")

        before = {"uuid": task_uuid, "description": "File taxes", "status": "pending", "due": "20990416T055959Z"}
        after = {**before, "scheduled": "20990410T060000Z"}
        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}),
            patch.object(WT, "run_checked"),
            patch.object(WT, "write"),
            patch.object(WT, "record", side_effect=[before, after]),
            patch("sys.argv", [
                "write_task.py", "modify", task_uuid, "--expect-title", "File taxes",
                "--timezone", "America/Boise", "--scheduled", "2099-04-10",
            ]),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            with WT.ExitStack() as stack:
                WT.main(stack)
        updated_payload = json.loads(out.getvalue())
        self.assertEqual(
            updated_payload["confirmation"],
            "Updated *File taxes* — scheduled: 2099-04-10; due: 2099-04-15.",
        )

        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}),
            patch.object(WT, "run_checked"),
            patch.object(WT, "write"),
            patch.object(WT, "record", side_effect=[before, {**before, "due": "20990416T055959Z"}]),
            patch("sys.argv", [
                "write_task.py", "modify", task_uuid, "--expect-title", "File taxes",
                "--timezone", "America/Boise", "--due", "2099-04-15", "--due-time", "23:59:59",
            ]),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            with WT.ExitStack() as stack:
                WT.main(stack)
        explicit_payload = json.loads(out.getvalue())
        self.assertEqual(explicit_payload["confirmation"], "Updated *File taxes* — due: 2099-04-15 at 23:59:59.")

        completed = {**before, "status": "completed", "end": "20261227T065959Z"}
        with (
            patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}),
            patch.object(WT, "run_checked"),
            patch.object(WT, "write"),
            patch.object(WT, "_sync_after_writes"),
            patch.object(WT, "record", side_effect=[before, completed]),
            patch.object(WT, "export", return_value=[]),
            patch("sys.argv", [
                "write_task.py", "done", task_uuid, "--date", "2026-12-26", "--timezone", "America/Boise",
            ]),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            with WT.ExitStack() as stack:
                WT.main(stack)
        done_payload = json.loads(out.getvalue())
        self.assertEqual(
            done_payload["confirmation"],
            "Completed *File taxes* — completed: 2026-12-26; due: 2099-04-15.",
        )

    def test_leading_dash_values_and_corrupt_glossary_project_metadata_checks(self):
        dash_title = "- Check thermostat"
        dash_note = "- Set to 68F"
        extra_note = "-- Verify battery"
        with patch.dict(os.environ, self.env):
            added = MCP.add_undated(dash_title, no_auto_labels=True, note=dash_note)
            self.assertEqual(added["status"], "ok")
            uid = added["task"]["uuid"]

            inspected = MCP.inspect_task(title=dash_title)
            self.assertEqual(inspected["status"], "ok")
            self.assertTrue(inspected["found"])

            deps = MCP.dependencies(title=dash_title)
            self.assertEqual(deps["status"], "ok")
            self.assertTrue(deps["found"])

            timed = MCP.update_timing(uid, dash_title, scheduled_date="2099-01-10")
            self.assertEqual(timed["status"], "ok")
            self.assertEqual(timed["task"]["scheduled"], "2099-01-10")

            annotated = MCP.annotate(uid, dash_title, extra_note)
            self.assertEqual(annotated["status"], "ok")

            denotated = MCP.denotate(uid, dash_title, extra_note)
            self.assertEqual(denotated["status"], "ok")

        labels_file = Path(self.env["TASKSCOUT_LABELS"])
        labels_file.write_text("{not-json", encoding="utf-8")
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
        ):
            corrupt_delete = MCP.delete_project_metadata("home")
            corrupt_snooze = MCP.snooze_project_metadata("home", days=5)
            corrupt_pending = MCP.pending_project_metadata()
            corrupt_tag = MCP.save_tag_meaning("home", "Household tasks", inferred=False)
            corrupt_alias = MCP.remember_lookup_alias("Buy stamps", "pick up stamps")
            corrupt_add_project = MCP.add_undated("Buy stamps", project="home")
            corrupt_update_project = MCP.update_project(uid, dash_title, "home")
            corrupt_wip = MCP.set_wip_limit(3)
            corrupt_agenda = MCP.agenda()
            corrupt_next = MCP.next_tasks()
            corrupt_finish = MCP.finish_tasks()
            corrupt_review = MCP.weekly_review()
            corrupt_labels = MCP.list_labels()
            corrupt_projects = MCP.projects(project="home")
            bad_wip_zero = MCP.set_wip_limit(0)
            bad_wip_bool = MCP.set_wip_limit(True)
            bad_wip_text = MCP.set_wip_limit("bad")
        for response in (
            corrupt_delete, corrupt_snooze, corrupt_pending, corrupt_tag,
            corrupt_alias, corrupt_add_project, corrupt_update_project, corrupt_wip,
        ):
            self.assertEqual(response["status"], "error")
            self.assertIn("Could not read the private label glossary", response["message"])
        for response in (
            corrupt_agenda, corrupt_next, corrupt_finish,
            corrupt_review, corrupt_labels, corrupt_projects,
        ):
            self.assertEqual(response["status"], "error")
            self.assertIn("Could not read the private label glossary", response["message"])
            self.assertEqual(response["reply_to_user"], "TaskScout couldn't generate the report.")
        for response in (bad_wip_zero, bad_wip_bool, bad_wip_text):
            self.assertEqual(response["status"], "error")
            self.assertIn("WIP limit", response["message"])

        labels_file.write_text(
            json.dumps({"lookup_aliases": {"buy stamps": ["get stamps"]}, "projects": {}}),
            encoding="utf-8",
        )
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
        ):
            existing_alias = MCP.remember_lookup_alias("Buy stamps", "get stamps")
            conflict_alias = MCP.remember_lookup_alias("Mail card", "get stamps")
        self.assertEqual(existing_alias, {"status": "ok", "alias": {"saved": False, "canonical": "buy stamps", "alias": "get stamps"}})
        self.assertEqual(conflict_alias["status"], "error")
        self.assertIn("different action", conflict_alias["message"])

        from datetime import date
        from zoneinfo import ZoneInfo
        import find_open_tasks as FIND_OPEN
        import task_reports as REPORTS
        with patch.object(REPORTS, "load_aliases", side_effect=AssertionError("unexpected glossary read")):
            self.assertEqual(REPORTS.filter_rows_by_search([], "milk"), [])
        with (
            patch.object(REPORTS, "export_rows", return_value=[]),
            patch.object(REPORTS, "read_glossary", side_effect=AssertionError("unexpected glossary read")),
        ):
            empty_projects = REPORTS.projects_report("task", [], ZoneInfo("America/Boise"), date(2026, 12, 27))
        self.assertEqual(empty_projects["count"], 0)
        with patch.object(FIND_OPEN, "load_aliases", side_effect=AssertionError("unexpected glossary read")):
            self.assertEqual(FIND_OPEN.match_tasks([], "buy milk"), [])
        filtered = REPORTS.filter_rows_by_search(
            [{"description": "Buy milk", "project": None, "tags": None, "annotations": [{"description": None}]}],
            "milk",
        )
        self.assertEqual([row["description"] for row in filtered], ["Buy milk"])

    def test_padded_titles_and_cli_project_iter_normalization(self):
        import io
        import write_task as WT

        with patch.dict(os.environ, self.env):
            padded_add = MCP.add_undated("  Check filters  ", no_auto_labels=True)
            self.assertEqual(padded_add["status"], "ok")
            self.assertEqual(padded_add["task"]["description"], "Check filters")
            self.assertEqual(padded_add["reply_to_user"], "Added *Check filters*.")
            padded_uid = padded_add["task"]["uuid"]

            padded_retry = MCP.add_undated(" Check filters ", no_auto_labels=True)
            self.assertEqual(padded_retry["status"], "ok")
            self.assertFalse(padded_retry["task"]["created"])
            self.assertEqual(padded_retry["task"]["uuid"], padded_uid)

            padded_rename = MCP.rename_task(padded_uid, "  Clean filters  ")
            self.assertEqual(padded_rename["status"], "ok")
            self.assertEqual(padded_rename["task"]["description"], "Clean filters")

            padded_expect = MCP.update_priority(padded_uid, "  Clean filters  ", "M")
            self.assertEqual(padded_expect["status"], "ok")
            self.assertEqual(padded_expect["task"]["priority"], "M")

            with (
                patch.object(sys, "argv", [
                    "write_task.py", "add", "  Water ferns  ",
                    "--iter", " P1W ", "--due", "today", "--timezone", "America/Boise",
                    "--no-auto-labels", "--project", " home ",
                ]),
                patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                with WT.ExitStack() as stack:
                    WT.main(stack)
            fern_row = json.loads(out.getvalue())
            self.assertEqual(fern_row["description"], "Water ferns")
            self.assertEqual(fern_row["iter"], "P1W")
            self.assertEqual(fern_row["project"], "home")

        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
        ):
            cr_title = MCP.add_undated("Check filters\r", no_auto_labels=True)
        self.assertEqual(cr_title, {"status": "error", "message": "Title must be a nonempty single line."})

    def test_find_open_clean_sync_export_errors_and_local_sync_skip(self):
        import io
        import find_open_tasks as FIND_OPEN

        def failed(stderr="", stdout=""):
            return subprocess.CompletedProcess(["task"], 1, stdout=stdout, stderr=stderr)

        with (
            patch.dict(os.environ, {**self.env, "TASKSCOUT_SYNC": "on"}),
            patch.object(sys, "argv", ["find_open_tasks.py", "Buy milk"]),
            patch.object(
                FIND_OPEN.subprocess, "run",
                return_value=failed("Configuration override rc.data.location=/tmp\nSync refused.\n"),
            ),
        ):
            with self.assertRaises(ValueError) as ctx:
                FIND_OPEN.main()
        self.assertEqual(str(ctx.exception), "Taskwarrior sync failed: Sync refused.")

        with (
            patch.dict(os.environ, {**self.env, "TASKSCOUT_SYNC": "on"}),
            patch.object(sys, "argv", ["find_open_tasks.py", "Buy milk"]),
            patch.object(
                FIND_OPEN.subprocess, "run",
                return_value=failed("Configuration override rc.data.location=/tmp\n"),
            ),
        ):
            with self.assertRaises(ValueError) as ctx:
                FIND_OPEN.main()
        self.assertEqual(str(ctx.exception), "Taskwarrior sync failed.")

        with (
            patch.dict(os.environ, {**self.env, "TASKSCOUT_SYNC": "off"}),
            patch.object(sys, "argv", ["find_open_tasks.py", "Buy milk"]),
            patch.object(FIND_OPEN.subprocess, "run", return_value=failed()) as mocked,
        ):
            with self.assertRaises(ValueError) as ctx:
                FIND_OPEN.main()
        self.assertEqual(str(ctx.exception), "Taskwarrior export failed.")
        self.assertEqual(mocked.call_count, 1)
        self.assertIn("export", mocked.call_args.args[0])

        exported = json.dumps([{"uuid": "11111111-1111-1111-1111-111111111111", "description": "Buy milk", "status": "pending"}])
        with (
            patch.dict(os.environ, {**self.env, "TASKSCOUT_SYNC": "off"}),
            patch.object(sys, "argv", ["find_open_tasks.py", "Buy milk"]),
            patch.object(FIND_OPEN.subprocess, "run", return_value=subprocess.CompletedProcess(["task"], 0, stdout=exported, stderr="")) as mocked,
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            FIND_OPEN.main()
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual([row["description"] for row in json.loads(out.getvalue())], ["Buy milk"])

    def test_project_metadata_and_report_clean_task_errors(self):
        import project_metadata as PM
        import task_reports as TR

        failed = subprocess.CompletedProcess(
            ["task"], 1, stdout="",
            stderr="Configuration override rc.data.location=/tmp\nExport refused.\n",
        )
        chatter_only = subprocess.CompletedProcess(
            ["task"], 1, stdout="",
            stderr="Configuration override rc.data.location=/tmp\n",
        )
        with (
            patch.dict(os.environ, self.env),
            patch.object(PM.subprocess, "run", return_value=failed),
        ):
            with self.assertRaises(ValueError) as ctx:
                PM.task_rows("-DELETED")
        self.assertEqual(str(ctx.exception), "Export refused.")

        with (
            patch.dict(os.environ, self.env),
            patch.object(PM.subprocess, "run", return_value=chatter_only),
        ):
            with self.assertRaises(ValueError) as ctx:
                PM.task_rows("-DELETED")
        self.assertEqual(str(ctx.exception), "Taskwarrior export failed.")

        with (
            patch.dict(os.environ, self.env),
            patch.object(TR.subprocess, "run", return_value=chatter_only),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                TR.run_task("task", "sync")
        self.assertEqual(str(ctx.exception), "Taskwarrior sync failed (1).")

    def test_history_clean_errors_and_upfront_wip_override_validation(self):
        import task_history as TH

        failed_history = subprocess.CompletedProcess(
            ["task"], 1, stdout="",
            stderr="Configuration override rc.verbose=footnote\nHistory disabled.\n",
        )
        chatter_only = subprocess.CompletedProcess(
            ["task"], 1, stdout="",
            stderr="Configuration override rc.verbose=footnote\n",
        )
        with (
            patch.dict(os.environ, self.env),
            patch.object(TH.subprocess, "run", return_value=failed_history) as mocked,
        ):
            with self.assertRaises(RuntimeError) as ctx:
                TH.native_history("task", [])
        self.assertEqual(str(ctx.exception), "Taskwarrior history.daily failed. History disabled.")
        self.assertEqual(mocked.call_args.kwargs["env"]["TZ"], "America/Boise")

        with (
            patch.dict(os.environ, self.env),
            patch.object(TH.subprocess, "run", return_value=chatter_only),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                TH.native_history("task", [])
        self.assertEqual(str(ctx.exception), "Taskwarrior history.daily failed.")

        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", return_value=chatter_only),
        ):
            clean_run_err = MCP.run(MCP.PROJECT_METADATA, "pending", key="definitions", expected=dict)
        self.assertEqual(clean_run_err, {"status": "error", "message": "TaskScout command failed."})

        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
        ):
            for bad in (0, True, "bad"):
                for result in (MCP.next_tasks(wip_limit=bad), MCP.finish_tasks(wip_limit=bad)):
                    self.assertEqual(result["status"], "error")
                    self.assertIn("WIP limit", result["message"])
                    self.assertEqual(result["reply_to_user"], "TaskScout couldn't generate the report.")

    def test_upfront_unscoped_projects_glossary_boolean_filters_and_bool_snooze(self):
        from lookup_aliases import label_filter

        self.assertEqual(label_filter("( +PENDING or +WAITING )"), ["(", "+PENDING", "or", "+WAITING", ")"])
        self.assertEqual(label_filter("+PENDING +WAITING"), ["+PENDING", "+WAITING"])
        self.assertEqual(label_filter("( +PENDING ) ( +WAITING )"), ["(", "+PENDING", ")", "(", "+WAITING", ")"])

        labels_file = Path(self.env["TASKSCOUT_LABELS"])
        labels_file.write_text("{not-json", encoding="utf-8")
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
        ):
            corrupt_unscoped_projects = MCP.projects()
            for bad_expr in ("or +PENDING", "+PENDING or", "+PENDING and or +WAITING", "( and +PENDING )", "( +PENDING or )"):
                for err in (MCP.query(filter=bad_expr), MCP.list_labels(filter=bad_expr)):
                    self.assertEqual(err["status"], "error")
                    self.assertIn("Misplaced boolean operator", err["message"])
                    self.assertEqual(err["reply_to_user"], "TaskScout couldn't generate the report.")
            for bool_days in (True, False):
                meta_err = MCP.snooze_project_metadata("home", days=bool_days)
                closeout_err = MCP.snooze_project_closeout("home", "ev", days=bool_days)
                for err in (meta_err, closeout_err):
                    self.assertEqual(err["status"], "error")
                    self.assertEqual(err["message"], "Snooze for at least one day.")
        self.assertEqual(corrupt_unscoped_projects["status"], "error")
        self.assertIn("Could not read the private label glossary", corrupt_unscoped_projects["message"])
        self.assertEqual(corrupt_unscoped_projects["reply_to_user"], "TaskScout couldn't generate the report.")

    def test_upfront_unscoped_hygiene_glossary_and_report_integer_bounds(self):
        labels_file = Path(self.env["TASKSCOUT_LABELS"])
        labels_file.write_text("{not-json", encoding="utf-8")
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
        ):
            corrupt_hygiene = MCP.hygiene()
            bad_calls = (
                MCP.deadlines(days_ahead=True),
                MCP.deadlines(days_ahead=400),
                MCP.next_tasks(limit=True),
                MCP.next_tasks(limit=0),
                MCP.query(limit=False),
                MCP.recent(days=True),
                MCP.recent(days=0),
                MCP.recent(limit=False),
                MCP.projects(limit=True),
                MCP.projects(stale_days=400),
                MCP.dependencies(limit=True),
                MCP.hygiene(due_days=True),
                MCP.hygiene(due_days=91),
                MCP.hygiene(stale_days=False),
                MCP.hygiene(limit=0),
            )
        self.assertEqual(corrupt_hygiene["status"], "error")
        self.assertIn("Could not read the private label glossary", corrupt_hygiene["message"])
        self.assertEqual(corrupt_hygiene["reply_to_user"], "TaskScout couldn't generate the report.")
        for err in bad_calls:
            self.assertEqual(err["status"], "error")
            self.assertIn("must be an integer", err["message"])
            self.assertEqual(err["reply_to_user"], "TaskScout couldn't generate the report.")

    def test_upfront_priority_and_recent_event_validation(self):
        uid = UUID("11111111-2222-3333-4444-555555555555")
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
        ):
            bad_add = MCP.add_undated("Buy stamps", no_auto_labels=True, priority="urgent")
            bad_details = MCP.add_with_details("Buy stamps", no_auto_labels=True, priority=" ")
            bad_rec = MCP.ensure_recurring_reminder("Play chess", "P1D", "chained", no_auto_labels=True, priority="clear")
            bad_update = MCP.update_priority(uid, "Buy stamps", "urgent")
            bad_event = MCP.recent(event="bogus")
        for err in (bad_add, bad_details, bad_rec, bad_update):
            self.assertEqual(err["status"], "error")
            self.assertIn("Priority must be", err["message"])
        self.assertEqual(bad_event["status"], "error")
        self.assertIn("event must be one of:", bad_event["message"])
        self.assertEqual(bad_event["reply_to_user"], "TaskScout couldn't generate the report.")

    def test_upfront_choice_validation(self):
        uid = UUID("11111111-2222-3333-4444-555555555555")
        labels_file = Path(self.env["TASKSCOUT_LABELS"])
        labels_file.write_text("{not-json", encoding="utf-8")
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP.subprocess, "run", side_effect=AssertionError("unexpected subprocess")),
        ):
            bad_agenda = MCP.agenda(full_section="overdue")
            bad_labels = MCP.list_labels(kind="status")
            bad_recur = MCP.ensure_recurring_reminder("Water plant", "P1D", "daily")
            bad_rtype = MCP.change_recurrence_type(uid, "Water plant", "daily")
            bad_closed = MCP.find_closed("Water plant", "pending")
            bad_reopen = MCP.reopen_task(uid, "Water plant", from_status="pending")
            with self.assertRaises(MCP.ToolError) as history_ctx:
                MCP.history(group="monthly")
        for err in (bad_agenda, bad_labels):
            self.assertEqual(err["status"], "error")
            self.assertIn("must be one of:", err["message"])
            self.assertEqual(err["reply_to_user"], "TaskScout couldn't generate the report.")
        for err in (bad_recur, bad_rtype, bad_closed, bad_reopen):
            self.assertEqual(err["status"], "error")
            self.assertIn("must be one of:", err["message"])
        self.assertEqual(str(history_ctx.exception), "group must be one of: daily, weekly.")

    def test_settings_tool_routes_actions_and_validates_upfront(self):
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP, "set_wip_limit", return_value={"status": "ok", "via": "wip"}) as mock_wip,
            patch.object(MCP, "pending_project_metadata", return_value={"status": "ok", "via": "pending"}) as mock_pending,
            patch.object(MCP, "save_project_metadata", return_value={"status": "ok", "via": "save_proj"}) as mock_save_proj,
            patch.object(MCP, "delete_project_metadata", return_value={"status": "ok", "via": "del_proj"}) as mock_del_proj,
            patch.object(MCP, "snooze_project_metadata", return_value={"status": "ok", "via": "snooze_proj"}) as mock_snooze_proj,
            patch.object(MCP, "confirm_project_closeout", return_value={"status": "ok", "via": "confirm"}) as mock_confirm,
            patch.object(MCP, "snooze_project_closeout", return_value={"status": "ok", "via": "snooze_close"}) as mock_snooze_close,
            patch.object(MCP, "save_tag_meaning", return_value={"status": "ok", "via": "tag"}) as mock_tag,
            patch.object(MCP, "remember_lookup_alias", return_value={"status": "ok", "via": "alias"}) as mock_alias,
        ):
            self.assertEqual(MCP.settings("bogus")["status"], "error")
            self.assertEqual(MCP.settings("set_wip_limit")["status"], "error")
            self.assertEqual(MCP.settings("set_wip_limit", limit=3)["via"], "wip")
            self.assertEqual(MCP.settings("pending_project_metadata", review=True)["via"], "pending")
            self.assertEqual(MCP.settings("save_project_metadata", name="home", meaning="Upkeep", intention="perpetual")["via"], "save_proj")
            self.assertEqual(MCP.settings("delete_project_metadata", name="home")["via"], "del_proj")
            self.assertEqual(MCP.settings("snooze_project_metadata", name="home", days=5)["via"], "snooze_proj")
            self.assertEqual(MCP.settings("confirm_project_closeout", name="home", event="evt1")["via"], "confirm")
            self.assertEqual(MCP.settings("snooze_project_closeout", name="home", event="evt1", days=3)["via"], "snooze_close")
            self.assertEqual(MCP.settings("save_tag_meaning", name="errand", meaning="Out of house", inferred=True)["via"], "tag")
            self.assertEqual(MCP.settings("save_alias", name="pay bill", value="settle bill")["via"], "alias")
        mock_wip.assert_called_once_with(3)
        mock_pending.assert_called_once_with(review=True)
        mock_save_proj.assert_called_once_with(name="home", meaning="Upkeep", intention="perpetual", finish_condition="")
        mock_del_proj.assert_called_once_with(name="home")
        mock_snooze_proj.assert_called_once_with(name="home", days=5)
        mock_confirm.assert_called_once_with(name="home", event="evt1")
        mock_snooze_close.assert_called_once_with(name="home", event="evt1", days=3, until_date="")
        mock_tag.assert_called_once_with(name="errand", meaning="Out of house", inferred=True)
        mock_alias.assert_called_once_with(canonical="pay bill", alias="settle bill")

    def test_bulk_start_stop_delete_targets(self):
        u1 = "11111111-2222-3333-4444-555555555551"
        u2 = "11111111-2222-3333-4444-555555555552"
        with (
            patch.object(MCP, "_modify_task", side_effect=[
                {"status": "ok", "reply_to_user_bullet": "- Started A."},
                {"status": "ok", "reply_to_user_bullet": "- Started B."},
            ]) as mock_mod,
            patch.object(MCP, "_title_checked_write", return_value={"status": "ok", "reply_to_user_bullet": "- Deleted A."}) as mock_del,
        ):
            self.assertEqual(MCP.start_task(targets=[])["status"], "error")
            self.assertEqual(MCP.start_task()["status"], "error")
            started = MCP.start_task(targets=[{"uuid": u1, "expected_title": "A"}, {"uuid": u2, "expected_title": "B"}])
            self.assertEqual(started["status"], "ok")
            self.assertEqual(started["count"], 2)
            self.assertEqual(started["error_count"], 0)
            self.assertEqual(started["reply_to_user"], "- Started A.\n- Started B.")
            partial = MCP.delete_task(targets=[
                {"uuid": u1, "expected_title": "A"},
                {"uuid": "not-a-uuid", "expected_title": "B"},
                "not-a-dict",
            ])
            self.assertEqual(partial["status"], "partial")
            self.assertEqual(partial["error_count"], 2)
        self.assertEqual(mock_mod.call_count, 2)
        mock_del.assert_called_once_with("delete", UUID(u1), "A")

    def test_bulk_annotate_and_denotate_targets(self):
        u1 = "11111111-2222-3333-4444-555555555551"
        with patch.object(MCP, "_modify_note", return_value={"status": "ok", "reply_to_user_bullet": "- Noted."}) as mock_note:
            self.assertEqual(MCP.annotate()["status"], "error")
            res = MCP.annotate(note="ref 42", targets=[{"uuid": u1, "expected_title": "A"}])
            self.assertEqual(res["status"], "ok")
            res2 = MCP.denotate(note="ref 42", targets=[{"uuid": u1, "expected_title": "A"}])
            self.assertEqual(res2["status"], "ok")
        self.assertEqual(mock_note.call_count, 2)

    def test_add_task_forwards_start_now_across_variants(self):
        mock_reply = {
            "status": "ok",
            "task": {"iter": "P1D"},
            "reply_to_user": "Added.",
            "reply_to_user_bullet": "- Added.",
        }
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP, "label_choices", return_value={"status": "ok", "enabled": False}),
            patch.object(MCP, "run", return_value=mock_reply) as mocked,
        ):
            MCP.add_task(title="Write report", start_now=True)
            MCP.add_task(title="Pay bill", due_date="today", start_now=True)
            MCP.add_task(title="Stretch", iter="P1D", recurrence_type="chained", start_now=True)
        self.assertEqual(mocked.call_args_list[0].args, (MCP.WRITE, "add", "--start", "--", "Write report"))
        self.assertEqual(
            mocked.call_args_list[1].args,
            (MCP.WRITE, "add", "--timezone", "America/Boise", "--start", "--due", "today", "--", "Pay bill"),
        )
        self.assertEqual(
            mocked.call_args_list[2].args,
            (MCP.WRITE, "add", "--iter=P1D", "--repeat-type", "chained", "--due", "today",
             "--timezone", "America/Boise", "--start", "--", "Stretch"),
        )

    def test_modify_task_combines_fields_validates_conflicts_and_supports_bulk_targets(self):
        u1 = "11111111-2222-3333-4444-555555555551"
        u2 = "11111111-2222-3333-4444-555555555552"
        with (
            patch.dict(os.environ, self.env),
            patch.object(MCP, "run", return_value={"status": "ok", "reply_to_user_bullet": "- Updated."}) as mocked,
        ):
            self.assertEqual(MCP.modify_task()["status"], "error")
            self.assertEqual(MCP.modify_task(uuid=UUID(u1), targets=[{"uuid": u2, "expected_title": "B"}])["status"], "error")
            self.assertEqual(MCP.modify_task(uuid=UUID(u1))["status"], "error")
            self.assertEqual(MCP.modify_task(uuid=UUID(u1), completed_date="2026-12-20")["status"], "error")
            self.assertEqual(
                MCP.modify_task(uuid=UUID(u1), expected_title="A", completed=True, project="home")["status"],
                "error",
            )
            self.assertEqual(
                MCP.modify_task(uuid=UUID(u1), project="home")["status"],
                "error",
            )
            self.assertEqual(mocked.call_count, 0)

            res = MCP.modify_task(
                uuid=UUID(u1),
                expected_title="Old title",
                title="New title",
                project="clear",
                priority="H",
                add_tags=["next"],
                due_date="2027-01-10",
            )
            self.assertEqual(res["status"], "ok")
            mocked.assert_called_once_with(
                MCP.WRITE, "modify", u1, "--expect-title", "Old title", "--title=New title",
                "--timezone", "America/Boise", "--due", "2027-01-10", "--project=clear",
                "--priority=H", "--add-tag", "next", key="task", expected=dict,
            )

            mocked.reset_mock()
            bulk = MCP.modify_task(
                project="clear",
                priority="L",
                targets=[{"uuid": u1, "expected_title": "A"}, {"uuid": u2, "expected_title": "B"}],
            )
            self.assertEqual(bulk["status"], "ok")
            self.assertEqual(bulk["count"], 2)
            self.assertEqual(bulk["reply_to_user"], "- Updated.\n- Updated.")
            self.assertEqual(mocked.call_count, 2)

    def test_add_task_start_now_and_bulk_multi_field_modify_end_to_end(self):
        with patch.dict(os.environ, self.env):
            first = MCP.add_task(title="Draft design doc", project="work", start_now=True, no_auto_labels=True)
            second = MCP.add_task(title="Review design doc", project="work", no_auto_labels=True)
            self.assertEqual(first["status"], "ok")
            self.assertEqual(second["status"], "ok")
            self.assertIn("start", first["task"])
            self.assertNotIn("start", second["task"])

            u1 = UUID(first["task"]["uuid"])
            u2 = UUID(second["task"]["uuid"])
            combined = MCP.modify_task(
                uuid=u1,
                expected_title="Draft design doc",
                title="Finalize design doc",
                priority="H",
                add_tags=["urgent"],
            )
            self.assertEqual(combined["status"], "ok")
            self.assertEqual(combined["task"]["description"], "Finalize design doc")
            self.assertEqual(combined["task"]["priority"], "H")
            self.assertEqual(combined["task"]["tags"], ["urgent"])
            self.assertEqual(combined["task"]["project"], "work")
            self.assertIn("start", combined["task"])

            cleared = MCP.modify_task(
                project="clear",
                targets=[
                    {"uuid": str(u1), "expected_title": "Finalize design doc"},
                    {"uuid": str(u2), "expected_title": "Review design doc"},
                ],
            )
            self.assertEqual(cleared["status"], "ok")
            self.assertEqual(cleared["count"], 2)
            self.assertEqual(cleared["error_count"], 0)
            for item in cleared["results"]:
                self.assertNotIn("project", item["task"])

    def test_bulk_modify_replace_text_and_add_duplicate_validation(self):
        u1 = "11111111-2222-3333-4444-555555555551"
        u2 = "11111111-2222-3333-4444-555555555552"
        with patch.dict(os.environ, self.env), patch.object(MCP, "run") as mocked:
            for bad_mod in (
                {"uuid": UUID(u1), "expected_title": "A", "title": "B", "replace_text": "A"},
                {"uuid": UUID(u1), "expected_title": "A", "with_text": "B"},
                {"uuid": UUID(u1), "expected_title": "A", "replace_text": "A\x1b"},
                {"uuid": UUID(u1), "replace_text": "A", "with_text": "B"},
            ):
                with self.subTest(bad_mod=bad_mod):
                    self.assertEqual(MCP.modify_task(**bad_mod)["status"], "error")
            for bad_add in (
                {"title": "T", "replace_text": "A"},
                {"title": "T", "with_text": "B"},
                {"title": "T", "add_tags": ["x"]},
                {"title": "T", "clear_dependencies": True},
                {"targets": []},
                {"targets": [{"uuid": u1, "expected_title": ""}]},
                {"targets": [{"uuid": "bad", "expected_title": "A"}]},
                {"targets": [{"uuid": u1, "expected_title": "A"}, {"uuid": u1, "expected_title": "A"}]},
                {"targets": [{"uuid": u1, "expected_title": "A"}], "iter": "P1W"},
                {"targets": [{"uuid": u1, "expected_title": "A"}], "labels": ["work"]},
                {"targets": [{"uuid": u1, "expected_title": "A"}], "no_auto_labels": True},
                {"targets": [{"uuid": u1, "expected_title": "A"}], "clear_dependencies": True, "prerequisite_uuid": UUID(u2)},
                {"targets": [{"uuid": u1, "expected_title": "A"}, {"uuid": u2, "expected_title": "B"}], "title": "One"},
                {"targets": [{"uuid": u1, "expected_title": "A"}], "title": "One", "replace_text": "A"},
                {"targets": [{"uuid": u1, "expected_title": "A"}], "with_text": "B"},
            ):
                with self.subTest(bad_add=bad_add):
                    self.assertEqual(MCP.add_task(**bad_add)["status"], "error")
            mocked.assert_not_called()

    def test_bulk_modify_replace_text_and_duplicate_end_to_end(self):
        with patch.dict(os.environ, self.env):
            first = MCP.add_task(
                title="Draft Q1 summary",
                project="work",
                priority="H",
                due_date="2027-01-15",
                note="Check totals",
                no_auto_labels=True,
            )
            self.assertEqual(first["status"], "ok")
            u1 = first["task"]["uuid"]
            tagged_first = MCP.modify_task(
                uuid=UUID(u1),
                expected_title="Draft Q1 summary",
                add_tags=["q1", "admin"],
            )
            self.assertEqual(tagged_first["status"], "ok")

            second = MCP.add_task(
                title="Send Q1 summary",
                project="work",
                prerequisite_uuid=UUID(u1),
                no_auto_labels=True,
            )
            self.assertEqual(second["status"], "ok")
            u2 = second["task"]["uuid"]
            tagged_second = MCP.modify_task(
                uuid=UUID(u2),
                expected_title="Send Q1 summary",
                add_tags=["q1"],
            )
            self.assertEqual(tagged_second["status"], "ok")

            # Duplicate in reverse dependency order, remapping intra-group deps and swapping text/tags.
            cloned = MCP.add_task(
                targets=[
                    {"uuid": u2, "expected_title": "Send Q1 summary"},
                    {"uuid": u1, "expected_title": "Draft Q1 summary"},
                ],
                replace_text="Q1",
                with_text="Q2",
                remove_tags=["q1"],
                add_tags=["q2"],
                due_date="2027-04-15",
            )
            self.assertEqual(cloned["status"], "ok")
            self.assertEqual(cloned["count"], 2)
            clone_second, clone_first = cloned["tasks"]
            self.assertEqual(clone_first["description"], "Draft Q2 summary")
            self.assertEqual(clone_first["project"], "work")
            self.assertEqual(clone_first["priority"], "H")
            self.assertEqual(clone_first["tags"], ["admin", "q2"])
            self.assertEqual(clone_first["annotations"][0]["description"], "Check totals")
            self.assertEqual(clone_second["description"], "Send Q2 summary")
            self.assertEqual(clone_second["tags"], ["q2"])
            self.assertEqual(clone_second["depends"], [clone_first["uuid"]])
            self.assertTrue(clone_first["due_local"].startswith("2027-04-15"))
            self.assertTrue(clone_second["due_local"].startswith("2027-04-15"))

            # Duplicate with clear_dependencies, word removal, cleared project/priority, and start_now.
            cleared_dup = MCP.add_task(
                targets=[{"uuid": clone_second["uuid"], "expected_title": "Send Q2 summary"}],
                replace_text="Q2",
                with_text="",
                project="clear",
                priority="clear",
                due_date="clear",
                clear_tags=True,
                clear_dependencies=True,
                start_now=True,
            )
            self.assertEqual(cleared_dup["status"], "ok")
            self.assertEqual(cleared_dup["count"], 1)
            solo = cleared_dup["task"]
            self.assertEqual(solo["description"], "Send summary")
            self.assertNotIn("project", solo)
            self.assertNotIn("priority", solo)
            self.assertNotIn("due", solo)
            self.assertNotIn("tags", solo)
            self.assertNotIn("depends", solo)
            self.assertIn("start", solo)

            # Bulk modify with replace_text/with_text and tag swap across multiple tasks.
            bulk_mod = MCP.modify_task(
                replace_text="Q2",
                with_text="Q3",
                remove_tags=["q2"],
                add_tags=["q3"],
                targets=[
                    {"uuid": clone_first["uuid"], "expected_title": "Draft Q2 summary"},
                    {"uuid": clone_second["uuid"], "expected_title": "Send Q2 summary"},
                ],
            )
            self.assertEqual(bulk_mod["status"], "ok")
            self.assertEqual(bulk_mod["count"], 2)
            self.assertEqual(bulk_mod["error_count"], 0)
            self.assertEqual(bulk_mod["results"][0]["task"]["description"], "Draft Q3 summary")
            self.assertEqual(bulk_mod["results"][0]["task"]["tags"], ["admin", "q3"])
            self.assertEqual(bulk_mod["results"][1]["task"]["description"], "Send Q3 summary")
            self.assertEqual(bulk_mod["results"][1]["task"]["tags"], ["q3"])

            # Missing replace_text fails cleanly without modifying the task.
            missing = MCP.modify_task(
                uuid=UUID(solo["uuid"]),
                expected_title="Send summary",
                replace_text="Nonexistent",
                with_text="X",
            )
            self.assertEqual(missing["status"], "error")

    def test_fixed_plus_completion_time_and_skip_prior_end_to_end(self):
        from datetime import datetime, timedelta, timezone

        with patch.dict(os.environ, self.env):
            now_utc = datetime.now(timezone.utc)
            today_str = now_utc.date().isoformat()
            d_minus_3 = (now_utc.date() - timedelta(days=3)).isoformat()
            d_minus_2 = (now_utc.date() - timedelta(days=2)).isoformat()
            d_plus_1 = (now_utc.date() + timedelta(days=1)).isoformat()

            # completed_time requires completed=true.
            self.assertEqual(
                MCP.modify_task(uuid=UUID("00000000-0000-0000-0000-000000000001"), completed_time="09:00")["status"],
                "error",
            )

            # Case 1: Completed 3 days ago before due -> keeps due_0, successor moves to d_minus_2 (not tomorrow).
            self.run_command(
                "task", "add", f"due:{d_minus_3}T18:00:00", f"wait:{d_minus_3}T08:00:00",
                "iter:P1D", "iter_type:fixed+", "--", "Fixed on time",
            )
            u1 = [t["uuid"] for t in json.loads(self.run_command("task", "export")) if t["description"] == "Fixed on time"][0]
            res1 = MCP.modify_task(
                uuid=UUID(u1), expected_title="Fixed on time",
                completed=True, completed_date=d_minus_3, completed_time="12:00",
            )
            self.assertEqual(res1["status"], "ok")
            self.assertNotIn("skipped_prior_count", res1["task"])
            self.assertTrue(res1["task"]["due"].startswith(d_minus_3))
            self.assertTrue(res1["task"]["end"].startswith(f"{d_minus_3} at 12:00"))
            self.assertTrue(res1["task"]["next_occurrence"]["due"].startswith(d_minus_2))

            # Case 2: Overdue by 3 days, completed at wall-clock now -> skips 3 prior occurrences, updates completed due.
            self.run_command(
                "task", "add", f"due:{d_minus_3}T00:00:01",
                "iter:P1D", "iter_type:fixed+", "--", "Fixed overdue",
            )
            u2 = [t["uuid"] for t in json.loads(self.run_command("task", "export")) if t["description"] == "Fixed overdue"][0]
            res2 = MCP.modify_task(uuid=UUID(u2), expected_title="Fixed overdue", completed=True)
            self.assertEqual(res2["status"], "ok")
            self.assertEqual(res2["task"]["skipped_prior_count"], 3)
            self.assertTrue(res2["task"]["due"].startswith(today_str))
            self.assertTrue(res2["task"]["next_occurrence"]["due"].startswith(d_plus_1))
            self.assertIn("(skipping 3 prior occurrences)", res2["reply_to_user"])

    def test_query_group_by_readiness_end_to_end(self):
        with patch.dict(os.environ, self.env):
            first = MCP.add_task(title="Buy paint", project="home", no_auto_labels=True)
            self.assertEqual(first["status"], "ok")
            prereq_uuid = first["task"]["uuid"]
            second = MCP.add_task(
                title="Paint fence",
                project="home",
                prerequisite_uuid=UUID(prereq_uuid),
                no_auto_labels=True,
            )
            self.assertEqual(second["status"], "ok")
            waiting = MCP.add_task(
                title="Check fence warranty",
                project="home",
                wait_date="2099-01-05",
                no_auto_labels=True,
            )
            self.assertEqual(waiting["status"], "ok")
            scheduled = MCP.add_task(
                title="Wash brushes",
                project="home",
                scheduled_date="2099-01-10",
                no_auto_labels=True,
            )
            self.assertEqual(scheduled["status"], "ok")

            grouped = MCP.query(filter="project:home", group_by="readiness")
            self.assertEqual(grouped["status"], "ok")
            self.assertEqual(grouped["group_by"], "readiness")
            self.assertEqual(grouped["count"], 4)
            self.assertEqual([t["description"] for t in grouped["groups"]["ready"]["tasks"]], ["Buy paint"])
            self.assertEqual([t["description"] for t in grouped["groups"]["blocked"]["tasks"]], ["Paint fence"])
            self.assertEqual(grouped["groups"]["blocked"]["tasks"][0]["blocked_by"], ["Buy paint"])
            self.assertEqual([t["description"] for t in grouped["groups"]["waiting"]["tasks"]], ["Check fence warranty"])
            self.assertEqual([t["description"] for t in grouped["groups"]["scheduled_later"]["tasks"]], ["Wash brushes"])
            self.assertIn("**Ready**", grouped["reply_to_user"])
            self.assertIn("**Blocked**", grouped["reply_to_user"])
            self.assertIn("depends on: *Buy paint*", grouped["reply_to_user"])
            self.assertIn("**Waiting**", grouped["reply_to_user"])
            self.assertIn("**Scheduled later**", grouped["reply_to_user"])

            invalid = MCP.query(status="completed", title="Paint", group_by="readiness")
            self.assertEqual(invalid["status"], "error")
            self.assertIn("open-task queries", invalid["message"])

    def test_mcp_server_transport_cli_validation(self):
        import shutil
        import subprocess
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        script = str(root / "taskscout" / "scripts" / "taskscout_mcp.py")
        check_code = (
            "import importlib.util, sys; "
            f"sys.path.insert(0, {str(root / 'taskscout' / 'scripts')!r}); "
            f"spec = importlib.util.spec_from_file_location('taskscout_mcp', {script!r}); "
            "mod = importlib.util.module_from_spec(spec); "
            "spec.loader.exec_module(mod); "
            "assert mod._parse_args([]).transport == 'stdio'; "
            "a = mod._parse_args(['--transport', 'streamable-http', '--port', '9000']); "
            "assert a.host == '127.0.0.1' and a.port == 9000; "
            "assert mod._is_loopback_host('localhost'); "
            "assert mod._is_loopback_host('::1'); "
            "assert not mod._is_loopback_host('0.0.0.0'); "
            "assert not mod._is_loopback_host('192.168.1.5'); "
        )
        uv = shutil.which("uv")
        if not uv:
            self.skipTest("uv is required to import mcp SDK")
        subprocess.run([uv, "run", "--no-project", "--with", "mcp==1.30.0", "python", "-c", check_code],
                       check=True, capture_output=True, text=True)
        bad_host = subprocess.run(
            [uv, "run", "--no-project", "--with", "mcp==1.30.0", "python", script,
             "--transport", "streamable-http", "--host", "0.0.0.0"],
            capture_output=True, text=True,
        )
        self.assertNotEqual(bad_host.returncode, 0)
        self.assertIn("loopback", bad_host.stderr)


