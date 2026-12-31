"""Regression tests for the focused OpenCode agent installer."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "taskscout" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from configure_opencode import mask_jsonc, register_agent, taskscout_agent, register_confirmation_instructions


class FocusedAgentTests(unittest.TestCase):
    def test_agent_is_focused_and_preserves_tool_restrictions(self):
        script = SCRIPTS / "taskscout_mcp.py"
        rules = [
            {"action": "taskscout_complete", "resource": "*", "effect": "deny"},
            {"action": "*alias", "resource": "*", "effect": "deny"},
            {"action": "shell", "resource": "*", "effect": "allow"},
        ]
        agent = taskscout_agent(script, rules)
        self.assertEqual(agent["mode"], "primary")
        self.assertIn("{file:", agent["system"])
        self.assertIn("opencode-agent.md", agent["system"])
        perms = agent["permissions"]
        self.assertEqual(perms[0], {"action": "*", "resource": "*", "effect": "deny"})
        self.assertIn({"action": "taskscout_*", "resource": "*", "effect": "allow"}, perms)
        self.assertIn(rules[0], perms)
        self.assertEqual(perms[-1], {"action": "taskscout_save_alias", "resource": "*", "effect": "deny"})
        self.assertNotIn(rules[2], perms)
        self.assertTrue(all(r["resource"] != "*" for r in perms if r["action"] == "read"))

    def test_registration_preserves_existing_agent_and_comments(self):
        source = '{\n  // keep this comment\n  "model": "local/model",\n}\n'
        result, note = register_agent(source, SCRIPTS / "taskscout_mcp.py", [])
        self.assertIsNone(note)
        self.assertIn("// keep this comment", result)
        self.assertIn("task", json.loads(mask_jsonc(result))["agents"])
        self.assertEqual(register_agent(result, SCRIPTS / "taskscout_mcp.py", []), (result, None))
        # Custom agent named "task" triggers automatic fallback to "task-2" without overwriting.
        custom = {"agents": {"task": {"system": "My own instructions"}}}
        fallback, fallback_note = register_agent(source, SCRIPTS / "taskscout_mcp.py", [custom])
        self.assertIn("task-2", json.loads(mask_jsonc(fallback))["agents"])
        self.assertIn('registered the optional TaskScout agent as "task-2"', fallback_note)
        # If task and task-2 are taken, fall back to task-3.
        crowded = {
            "agents": {
                "task": {"system": "custom 1"},
                "task-2": {"system": "custom 2"},
            }
        }
        numbered, numbered_note = register_agent(source, SCRIPTS / "taskscout_mcp.py", [crowded])
        self.assertIn("task-3", json.loads(mask_jsonc(numbered))["agents"])
        self.assertIn('"task-3"', numbered_note)

    def test_installed_legacy_agent_is_renamed_without_changing_settings(self):
        agent = taskscout_agent(SCRIPTS / "taskscout_mcp.py")
        source = json.dumps({"agents": {"taskscout": agent}})
        result, note = register_agent(source, SCRIPTS / "taskscout_mcp.py", [])
        self.assertIsNone(note)
        self.assertEqual(json.loads(result)["agents"], {"task": agent})
        # Existing TaskScout-managed "Tasks" agent is preserved for compatibility.
        tasks_source = json.dumps({"agents": {"Tasks": agent}})
        kept, kept_note = register_agent(tasks_source, SCRIPTS / "taskscout_mcp.py", [])
        self.assertIsNone(kept_note)
        self.assertEqual(kept, tasks_source)

    def test_server_and_agent_fallbacks_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            config = directory / "opencode.json"
            (directory / "agents").mkdir()
            (directory / "agents" / "task.md").write_text("Custom user agent\n")
            config.write_text(json.dumps({
                "mcp": {
                    "servers": {
                        "taskscout": {"type": "remote", "url": "https://mcp.taskscout.org"},
                    }
                },
                "agents": {
                    "task-2": {"system": "Other custom agent"},
                },
            }))
            args = [sys.executable, str(SCRIPTS / "configure_opencode.py"), tmp,
                    str(SCRIPTS / "taskscout_mcp.py"), "uv", "2", "--with-agent"]
            proc = subprocess.run(args, check=True, capture_output=True, text=True)
            self.assertIn('registered TaskScout as "taskscout-2"', proc.stdout)
            self.assertIn('registered the optional TaskScout agent as "task-3"', proc.stdout)
            data = json.loads(mask_jsonc(config.read_text()))
            self.assertEqual(data["mcp"]["servers"]["taskscout"]["type"], "remote")
            self.assertEqual(data["mcp"]["servers"]["taskscout-2"]["type"], "local")
            agent_perms = data["agents"]["task-3"]["permissions"]
            self.assertIn({"action": "taskscout-2_*", "resource": "*", "effect": "allow"}, agent_perms)
            self.assertIn({"action": "taskscout-2_save_alias", "resource": "*", "effect": "ask"}, agent_perms)
            # Re-running is idempotent and does not allocate another suffix.
            before = config.read_text()
            subprocess.run(args, check=True, capture_output=True, text=True)
            self.assertEqual(config.read_text(), before)

    def test_global_confirmation_instruction_preserves_existing_files(self):
        source = '{"instructions": ["existing.md"]}'
        result = register_confirmation_instructions(source, SCRIPTS / "taskscout_mcp.py", [])
        instructions = json.loads(mask_jsonc(result))["instructions"]
        self.assertEqual(instructions[0], "existing.md")
        self.assertTrue(instructions[1].endswith("opencode-confirmations.md"))
        self.assertEqual(register_confirmation_instructions(result, SCRIPTS / "taskscout_mcp.py", []), result)

    def test_installer_v2_registers_agent_only_when_requested(self):
        for version, extra, expect_agent in (
            ("1", [], False),
            ("1", ["--with-agent"], False),
            ("2", [], False),
            ("2", ["--no-agent"], False),
            ("2", ["--with-agent"], True),
        ):
            with self.subTest(version=version, extra=extra), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                config = directory / "opencode.json"
                config.write_text('{"model":"local/model"}\n')
                args = [sys.executable, str(SCRIPTS / "configure_opencode.py"), tmp,
                        str(SCRIPTS / "taskscout_mcp.py"), "uv", version, *extra]
                subprocess.run(args, check=True, capture_output=True)
                before = config.read_text()
                data = json.loads(mask_jsonc(before))
                self.assertEqual(data["model"], "local/model")
                self.assertEqual("agents" in data, expect_agent)
                subprocess.run(args, check=True, capture_output=True)
                self.assertEqual(config.read_text(), before)


if __name__ == "__main__":
    unittest.main()
