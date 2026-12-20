"""Regression tests for the focused OpenCode agent installer."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "taskscout" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from configure_opencode import (mask_jsonc, migrate_managed_references, register_agent,
                                taskscout_agent, register_confirmation_instructions)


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

    def test_managed_references_migrate_to_standalone_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            old = home / ".agents" / "skills" / "taskscout"
            new = home / "data" / "taskscout" / "mcp"
            source = json.dumps({
                "instructions": ["other.md", str(old / "references" / "opencode-confirmations.md")],
                "agents": {"Tasks": {
                    "system": "{file:" + str(old / "references" / "opencode-agent.md") +
                              "}\nInstalled TaskScout directory: " + str(old) + "\nCustom instructions",
                    "model": "local/model",
                    "permissions": [
                        {"action": "read", "resource": str(old / "references" / "**"), "effect": "allow"},
                        {"action": "read", "resource": "custom", "effect": "deny"},
                    ],
                }},
            })
            with patch("pathlib.Path.home", return_value=home):
                result = migrate_managed_references(source, new / "scripts" / "taskscout_mcp.py")
                self.assertEqual(migrate_managed_references(result, new / "scripts" / "taskscout_mcp.py"),
                                 result)
            config = json.loads(result)
            self.assertEqual(config["instructions"],
                             ["other.md", str(new / "references" / "opencode-confirmations.md")])
            agent = config["agents"]["Tasks"]
            self.assertIn(str(new / "references" / "opencode-agent.md"), agent["system"])
            self.assertTrue(agent["system"].endswith("Custom instructions"))
            self.assertEqual(agent["model"], "local/model")
            self.assertEqual(agent["permissions"][0]["resource"], str(new / "references" / "**"))
            self.assertEqual(agent["permissions"][1]["resource"], "custom")

    def test_installer_v2_registers_agent_and_v1_preserves_config(self):
        for version in ("1", "2"):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                config = directory / "opencode.json"
                config.write_text('{"model":"local/model"}\n')
                args = [sys.executable, str(SCRIPTS / "configure_opencode.py"), tmp,
                        str(SCRIPTS / "taskscout_mcp.py"), "uv", version]
                subprocess.run(args, check=True, capture_output=True)
                before = config.read_text()
                data = json.loads(mask_jsonc(before))
                self.assertEqual(data["model"], "local/model")
                self.assertEqual("agents" in data, version == "2")
                subprocess.run(args, check=True, capture_output=True)
                self.assertEqual(config.read_text(), before)


if __name__ == "__main__":
    unittest.main()
