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
        for cmd in (
            "execute", "EXECUTE", "exe", "execu", "exec", "shell", "sh",
            "edit", "ed", "config", "conf", "context", "cont",
            "diagnostics", "show", "calc",
        ):
            with self.subTest(cmd=cmd):
                with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior command"):
                    validate_task_args((cmd, "echo", "hi"))

    def test_rejects_missing_command_or_terminator_before_command(self):
        for bad_args in (
            ("--", "execute", "echo", "hi"),
            ("--", "export"),
            ("+PENDING",),
            ("rc.json.array=on",),
        ):
            with self.subTest(bad_args=bad_args):
                with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior command"):
                    validate_task_args(bad_args)

    def test_rejects_disallowed_rc_overrides_before_terminator(self):
        bad_tokens = (
            "rc:/tmp/evil.taskrc",
            "RC:/tmp/evil.taskrc",
            "rc=/tmp/evil.taskrc",
            "RC=/tmp/evil.taskrc",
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
        with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior config override"):
            validate_task_args(("rc", "/tmp/evil.taskrc", "export"))

    def test_allows_hardcoded_rc_overrides_and_normal_commands(self):
        args = (*sorted(ALLOWED_RC_OVERRIDES), "+PENDING", "export")
        self.assertEqual(validate_task_args(args), args)
        for report_args in (
            ("rc.json.array=on", "export", "active"),
            ("rc.json.array=on", "+READY", "limit:5", "export", "next"),
            ("rc.recurrence.confirmation=0", "import", "-"),
            ("11111111-1111-4111-8111-111111111111", "modify", "description:execute"),
        ):
            with self.subTest(report_args=report_args):
                self.assertEqual(validate_task_args(report_args), report_args)

    def test_label_filter_rejects_rc_and_dash_terminator(self):
        from lookup_aliases import label_filter

        for expr in (
            "--", "++", "-.", "rc.hooks=off", "rc:/tmp/evil", "rc.hooks:off",
            "limit:5", "execute", 'project:"foo\x1bbar"', "project:foo\tbar",
        ):
            with self.subTest(expr=expr):
                with self.assertRaises(ValueError):
                    label_filter(expr)

    def test_allows_risky_looking_text_after_terminator(self):
        args = ("add", "--", "Review task execute and rc.foo=bar or rc:/etc/passwd")
        self.assertEqual(validate_task_args(args), args)
        uid = "11111111-1111-4111-8111-111111111111"
        note_args = (uid, "annotate", "--", "Line 1\nLine 2")
        self.assertEqual(validate_task_args(note_args), note_args)

    def test_rejects_unscoped_single_task_commands_and_dangling_dash(self):
        uid = "11111111-1111-4111-8111-111111111111"
        uid2 = "22222222-2222-4222-8222-222222222222"
        for bad_args in (
            ("delete",),
            ("+PENDING", "delete"),
            ("done",),
            ("modify", "project:home"),
            ("start",),
            ("stop",),
            (uid,),
            ("modify", uid),
            ("export", "-"),
            (uid, "delete", "-"),
            (uid, "or", "+PENDING", "delete"),
            ("(", uid, "or", uid2, ")", "done"),
            (uid, uid2, "delete"),
            ("+PENDING", uid, "delete"),
            (uid, "delete", "+PENDING"),
            (uid, "done", "project:home"),
            (uid, "start", "+PENDING"),
            (uid, "stop", "project:home"),
            (uid, "modify"),
            (uid, "modify", "or"),
            (uid, "modify", "uuid:" + uid2),
            (uid, "modify", "id:1"),
            (uid, "modify", "limit:5"),
            (uid, "annotate"),
            (uid, "annotate", "+PENDING", "--", "note"),
            (uid, "annotate", "--"),
            (uid, "denotate", "--"),
            ("+PENDING", "add", "--", "Title"),
            ("add", "or", "--", "Title"),
            ("add", "--"),
            ("project:home", "sync"),
            ("sync", "+PENDING"),
            ("export", "active", "+PENDING"),
        ):
            with self.subTest(bad_args=bad_args):
                with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior command"):
                    validate_task_args(bad_args)

    def test_rejects_multiple_commands_multiple_reports_and_non_text_terminators(self):
        for bad_args in (
            ("export", "delete"),
            ("add", "sync"),
            ("export", "active", "next"),
            ("export", "--", "execute"),
            ("delete", "--", "rc.hooks=off"),
            ("done", "--", "extra"),
            ("import", "--", "-"),
            ("sync", "--", "foo"),
        ):
            with self.subTest(bad_args=bad_args):
                with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior command"):
                    validate_task_args(bad_args)

    def test_restricts_import_to_stdin_and_rejects_control_chars(self):
        for bad_args in (
            ("import", "file:///etc/passwd"),
            ("import", "http://example.com/tasks.json"),
            ("import", "+PENDING"),
            ("file:///etc/passwd", "import"),
            ("import",),
        ):
            with self.subTest(bad_args=bad_args):
                with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior import argument"):
                    validate_task_args(bad_args)
        for bad_ctrl in (
            ("add", "--", "bad\x00title"),
            ("add", "--", "bad\ntitle"),
            ("add", "--", "bad\x1btitle"),
            ("11111111-1111-4111-8111-111111111111", "annotate", "--", "bad\x1bnote"),
            ("11111111-1111-4111-8111-111111111111", "denotate", "--", "bad\rnote"),
            ("rc.json.array=on", "project:foo\x1bbar", "export"),
            ("rc.json.array=on", "project:foo\tbar", "export"),
        ):
            with self.subTest(bad_ctrl=bad_ctrl):
                with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior argument"):
                    validate_task_args(bad_ctrl)

    def test_does_not_invoke_subprocess_on_rejected_args(self):
        with patch("task_runner.subprocess.run") as mock_run:
            with self.assertRaises(ValueError):
                run_task_command("task", ("execute", "id"))
            with self.assertRaises(ValueError):
                run_task_command("task", ("rc:/tmp/alt", "export"))
            with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior executable"):
                run_task_command("sh", ("export",))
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
