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
        result = register_agent(source, SCRIPTS / "taskscout_mcp.py", [])
        self.assertIn("// keep this comment", result)
        self.assertIn("Tasks", json.loads(mask_jsonc(result))["agents"])
        self.assertEqual(register_agent(result, SCRIPTS / "taskscout_mcp.py", []), result)
        custom = {"agents": {"taskscout": {"system": "My own instructions"}}}
        self.assertEqual(register_agent(source, SCRIPTS / "taskscout_mcp.py", [custom]), source)

    def test_installed_legacy_agent_is_renamed_without_changing_settings(self):
        agent = taskscout_agent(SCRIPTS / "taskscout_mcp.py")
        source = json.dumps({"agents": {"taskscout": agent}})
        result = register_agent(source, SCRIPTS / "taskscout_mcp.py", [])
        self.assertEqual(json.loads(result)["agents"], {"Tasks": agent})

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
