"""Regression tests for the focused OpenCode agent installer."""

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "taskscout" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from configure_opencode import (
    mask_jsonc,
    register_agent,
    register_confirmation_instructions,
    remove_routine_ask_permissions,
    taskscout_agent,
)


def _opencode_match(target, pattern):
    c = target.replace("\\", "/")
    p = re.sub(r"[.+^${}()|\[\]\\]", lambda m: "\\" + m.group(0), pattern.replace("\\", "/"))
    p = p.replace("*", ".*").replace("?", ".")
    if p.endswith(" .*"):
        p = p[:-3] + "( .*)?"
    return bool(re.match(f"^{p}$", c, flags=re.S))


def _eval_opencode_perms(rules, action, resource):
    effect = "ask"
    for rule in rules:
        if (rule["action"] == "*" or _opencode_match(action, rule["action"])) and _opencode_match(resource, rule["resource"]):
            effect = rule["effect"]
    return effect


class FocusedAgentTests(unittest.TestCase):
    def test_agent_is_focused_and_preserves_tool_restrictions(self):
        script = SCRIPTS / "taskscout_mcp.py"
        home = "/Users/example"
        default_perms = taskscout_agent(script, home=home, darwin=True)["permissions"]
        linux_perms = taskscout_agent(script, home=home, darwin=False)["permissions"]
        self.assertEqual(len(linux_perms), 10)
        self.assertEqual(len(default_perms), 13)
        self.assertEqual(default_perms[0], {"action": "*", "resource": "*", "effect": "deny"})
        self.assertIn({"action": "taskscout_*", "resource": "*", "effect": "allow"}, default_perms)
        for action in ("webfetch", "websearch", "notify_phone"):
            self.assertIn({"action": action, "resource": "*", "effect": "allow"}, default_perms)
        self.assertFalse(any(
            r["action"] in {"read", "external_directory"} and r.get("effect") == "allow"
            for r in default_perms
        ))
        for blocked in ("shell", "edit", "question", "subagent", "glob", "grep", "todowrite"):
            self.assertEqual(_eval_opencode_perms(default_perms, blocked, "*"), "deny")
        self.assertFalse(any(
            r["action"].startswith("taskscout") and r.get("effect") == "ask"
            for r in default_perms
        ))
        for action, resource, expected in (
            ("external_directory", f"{home}/.local/share/taskscout/mcp/references/*", "deny"),
            ("read", f"{home}/.local/share/taskscout/mcp/references/opencode-agent.md", "deny"),
            ("external_directory", f"{home}/Documents/*", "ask"),
            ("read", f"{home}/Documents/notes.md", "ask"),
            ("read", "Documents/notes.md", "ask"),
            ("read", ".env", "deny"),
            ("read", "Documents/.env", "deny"),
            ("read", ".ssh/id_rsa", "deny"),
            ("external_directory", f"{home}/.ssh/*", "deny"),
            ("read", f"{home}/.ssh/id_rsa", "deny"),
            ("external_directory", f"{home}/Documents/.obsidian/*", "deny"),
            ("read", f"{home}/Documents/.obsidian/workspace.json", "deny"),
            ("external_directory", f"{home}/Library/Keychains/*", "deny"),
            ("read", f"{home}/Library/Keychains/login.keychain-db", "deny"),
            ("read", "Library/Keychains/login.keychain-db", "deny"),
            ("external_directory", "/etc/*", "deny"),
        ):
            self.assertEqual(
                _eval_opencode_perms(default_perms, action, resource), expected,
                msg=f"{action} on {resource}",
            )
        self.assertEqual(_eval_opencode_perms(linux_perms, "external_directory", f"{home}/Library/*"), "ask")
        self.assertEqual(_eval_opencode_perms(linux_perms, "external_directory", f"{home}/.config/*"), "deny")

        rules = [
            {"action": "taskscout_complete", "resource": "*", "effect": "deny"},
            {"action": "*settings", "resource": "*", "effect": "deny"},
            {"action": "shell", "resource": "*", "effect": "allow"},
            {"action": "webfetch", "resource": "*internal*", "effect": "deny"},
        ]
        agent = taskscout_agent(script, rules, home=home, darwin=True)
        self.assertEqual(agent["mode"], "primary")
        self.assertEqual(agent["system"], "{file:" + str(script.resolve().parent.parent / "references" / "opencode-agent.md") + "}")
        perms = agent["permissions"]
        self.assertEqual(perms[0], {"action": "*", "resource": "*", "effect": "deny"})
        self.assertIn({"action": "taskscout_*", "resource": "*", "effect": "allow"}, perms)
        self.assertIn(rules[0], perms)
        self.assertIn(rules[3], perms)
        self.assertIn({"action": "taskscout_settings", "resource": "*", "effect": "deny"}, perms)
        self.assertNotIn(rules[2], perms)
        self.assertEqual(_eval_opencode_perms(perms, "webfetch", "https://internal.corp/doc"), "deny")
        self.assertEqual(_eval_opencode_perms(perms, "webfetch", "https://example.com/doc"), "allow")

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
            self.assertFalse(any(
                r["action"].startswith("taskscout") and r.get("effect") == "ask"
                for r in agent_perms
            ))
            self.assertNotIn("permissions", data)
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

    def test_removes_legacy_routine_ask_permissions_and_preserves_denies_and_comments(self):
        source = (
            "{\n"
            "  // keep this comment\n"
            '  "permissions": [\n'
            '    {"action": "taskscout_save_alias", "resource": "*", "effect": "ask"},\n'
            '    {"action": "shell", "resource": "task *", "effect": "ask"},\n'
            "    {\n"
            '      "action": "taskscout_settings",\n'
            '      "resource": "*",\n'
            '      "effect": "ask"\n'
            "    }\n"
            "  ],\n"
            '  "agents": {\n'
            '    "Tasks": {\n'
            '      "system": "{file:/tmp/references/opencode-agent.md}",\n'
            '      "permissions": [\n'
            '        {"action": "taskscout_*", "resource": "*", "effect": "allow"},\n'
            '        {"action": "taskscout_settings", "resource": "*", "effect": "ask"},\n'
            '        {"action": "taskscout_save_alias", "resource": "*", "effect": "ask"}\n'
            "      ]\n"
            "    },\n"
            '    "custom": {\n'
            '      "system": "My custom agent",\n'
            '      "permissions": [\n'
            '        {"action": "taskscout_settings", "resource": "*", "effect": "ask"}\n'
            "      ]\n"
            "    }\n"
            "  }\n"
            "}\n"
        )
        cleaned = remove_routine_ask_permissions(source)
        self.assertIn("// keep this comment", cleaned)
        data = json.loads(mask_jsonc(cleaned))
        self.assertEqual(data["permissions"], [{"action": "shell", "resource": "task *", "effect": "ask"}])
        self.assertEqual(
            data["agents"]["Tasks"]["permissions"],
            [{"action": "taskscout_*", "resource": "*", "effect": "allow"}],
        )
        # Unrelated custom agents are not silently altered.
        self.assertEqual(
            data["agents"]["custom"]["permissions"],
            [{"action": "taskscout_settings", "resource": "*", "effect": "ask"}],
        )
        self.assertEqual(remove_routine_ask_permissions(cleaned), cleaned)

        # Explicit denials and single-element permission lists are handled cleanly.
        deny_and_single = json.dumps({
            "permissions": [
                {"action": "taskscout_settings", "resource": "*", "effect": "deny"},
                {"action": "taskscout_remember_lookup_alias", "resource": "*", "effect": "ask"},
            ],
            "agents": {
                "Tasks": {
                    "system": "{file:/tmp/references/opencode-agent.md}",
                    "permissions": [
                        {"action": "taskscout_save_alias", "resource": "*", "effect": "ask"},
                    ],
                },
            },
        }, indent=2)
        cleaned_deny = remove_routine_ask_permissions(deny_and_single)
        parsed_deny = json.loads(cleaned_deny)
        self.assertEqual(
            parsed_deny["permissions"],
            [{"action": "taskscout_settings", "resource": "*", "effect": "deny"}],
        )
        self.assertEqual(parsed_deny["agents"]["Tasks"]["permissions"], [])

    def test_upgrade_cleans_legacy_ask_rules_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "opencode.json"
            config.write_text(json.dumps({
                "permissions": [
                    {"action": "taskscout_save_alias", "resource": "*", "effect": "ask"},
                    {"action": "taskscout_settings", "resource": "*", "effect": "ask"},
                    {"action": "shell", "resource": "task *", "effect": "ask"},
                ],
                "agents": {
                    "Tasks": {
                        "system": "{file:/tmp/references/opencode-agent.md}",
                        "permissions": [
                            {"action": "*", "resource": "*", "effect": "deny"},
                            {"action": "taskscout_*", "resource": "*", "effect": "allow"},
                            {"action": "taskscout_save_alias", "resource": "*", "effect": "ask"},
                            {"action": "taskscout_settings", "resource": "*", "effect": "ask"},
                        ],
                    },
                },
            }, indent=2))
            args = [sys.executable, str(SCRIPTS / "configure_opencode.py"), tmp,
                    str(SCRIPTS / "taskscout_mcp.py"), "uv", "2", "--with-agent"]
            subprocess.run(args, check=True, capture_output=True, text=True)
            data = json.loads(config.read_text())
            self.assertEqual(data["permissions"], [{"action": "shell", "resource": "task *", "effect": "ask"}])
            self.assertEqual(data["agents"]["Tasks"]["permissions"], [
                {"action": "*", "resource": "*", "effect": "deny"},
                {"action": "taskscout_*", "resource": "*", "effect": "allow"},
            ])
            before = config.read_text()
            subprocess.run(args, check=True, capture_output=True, text=True)
            self.assertEqual(config.read_text(), before)


if __name__ == "__main__":
    unittest.main()
