import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "taskscout" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from task_runner import ALLOWED_RC_OVERRIDES, run_task_command, validate_task_args


class TaskRunnerTests(unittest.TestCase):
    def test_rejects_disallowed_commands_before_terminator(self):
        for cmd in ("execute", "EXECUTE", "exec", "shell", "edit", "config", "context"):
            with self.subTest(cmd=cmd):
                with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior command"):
                    validate_task_args((cmd, "echo", "hi"))

    def test_rejects_disallowed_rc_overrides_before_terminator(self):
        bad_tokens = (
            "rc:/tmp/evil.taskrc",
            "RC:/tmp/evil.taskrc",
            "rc.foo=bar",
            "rc.foo:bar",
            "rc.alias.foo=execute",
            "rc.hooks.location=/tmp/hooks",
            "rc.json.array=off",
            "rc.color=on",
        )
        for token in bad_tokens:
            with self.subTest(token=token):
                with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior config override"):
                    validate_task_args((token, "export"))

    def test_allows_hardcoded_rc_overrides_and_normal_commands(self):
        args = (*sorted(ALLOWED_RC_OVERRIDES), "+PENDING", "export")
        self.assertEqual(validate_task_args(args), args)

    def test_allows_risky_looking_text_after_terminator(self):
        args = ("add", "--", "Review task execute and rc.foo=bar or rc:/etc/passwd")
        self.assertEqual(validate_task_args(args), args)

    def test_does_not_invoke_subprocess_on_rejected_args(self):
        with patch("task_runner.subprocess.run") as mock_run:
            with self.assertRaises(ValueError):
                run_task_command("task", ("execute", "id"))
            with self.assertRaises(ValueError):
                run_task_command("task", ("rc:/tmp/alt", "export"))
            mock_run.assert_not_called()

    def test_allows_filter_field_values_containing_command_words(self):
        args = ("rc.json.array=on", "description:execute", "project:config", "export")
        self.assertEqual(validate_task_args(args), args)

    def test_end_to_end_temp_taskwarrior(self):
        with TemporaryDirectory(prefix="taskscout-runner-test-") as directory:
            root = Path(directory)
            data = root / "data"
            data.mkdir()
            rc = root / "taskrc"
            rc.write_text(f"data.location={data}\nhooks=off\nconfirmation=off\n")
            env = {**os.environ, "TASKRC": str(rc), "TASKDATA": str(data)}
            added = run_task_command(
                "task",
                ("rc.json.array=on", "rc.context=none", "rc.color=off", "add", "--", "Test execute rc.foo=bar"),
                env=env,
                check=True,
            )
            self.assertIn("Created task", added.stdout)
            exported = run_task_command(
                "task",
                ("rc.json.array=on", "rc.context=none", "rc.color=off", "export"),
                env=env,
                check=True,
            )
            rows = json.loads(exported.stdout)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["description"], "Test execute rc.foo=bar")


if __name__ == "__main__":
    unittest.main()
