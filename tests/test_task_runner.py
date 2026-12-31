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
            ("11111111-1111-4111-8111-111111111111", "modify", "status:pending", "end:"),
            ("11111111-1111-4111-8111-111111111111", "modify", "end:20260101T000000Z"),
            ("11111111-1111-4111-8111-111111111111", "modify", "due:", "priority:", "project:"),
            ("11111111-1111-4111-8111-111111111111", "modify", "depends:-22222222-2222-4222-8222-222222222222"),
            ("add", "due:20260101T000000Z", "priority:H", "project:home.work", "iter:P1W", "iter_type:chained",
             "depends:11111111-1111-4111-8111-111111111111,22222222-2222-4222-8222-222222222222", "--", "Title"),
        ):
            with self.subTest(report_args=report_args):
                self.assertEqual(validate_task_args(report_args), report_args)

    def test_label_filter_rejects_rc_and_dash_terminator(self):
        from lookup_aliases import label_filter

        for expr in (
            "--", "++", "-.", "rc.hooks=off", "rc:/tmp/evil", "rc.hooks:off",
            "limit:5", "limit.is:5", "limit.not:1", "execute", 'project:"foo\x1bbar"',
            "project:foo\tbar", "project:foo\x9bbar",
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
            (uid, "modify", "uuid.is:" + uid2),
            (uid, "modify", "id:1"),
            (uid, "modify", "limit:5"),
            (uid, "modify", "limit.not:5"),
            (uid, "modify", "entry:20260101T000000Z"),
            (uid, "modify", "parent:" + uid2),
            (uid, "modify", "recur:1d"),
            (uid, "modify", "status:deleted"),
            (uid, "modify", "status:completed"),
            (uid, "modify", "status:recurring"),
            (uid, "modify", "status.is:pending"),
            (uid, "modify", "end:now"),
            (uid, "modify", "end:2026-01-01"),
            (uid, "modify", "description:"),
            (uid, "modify", "des:Bypass"),
            (uid, "modify", "stat:deleted"),
            (uid, "modify", "u:" + uid2),
            (uid, "modify", "project.is:home"),
            (uid, "modify", "depends:1"),
            (uid, "modify", "depends:"),
            (uid, "modify", "priority:urgent"),
            (uid, "modify", "iter_type:other"),
            (uid, "modify", "iter:every week"),
            (uid, "modify", "project:bad name"),
            (uid, "modify", "due:today"),
            (uid, "annotate", "--", "   "),
            (uid, "annotate", "--", "one", "two"),
            ("add", "des:Title", "--", "Title"),
            ("add", "stat:completed", "--", "Title"),
            ("add", "project.is:home", "--", "Title"),
            ("add", "description:Title", "--", "Title"),
            ("add", "entry:20260101T000000Z", "--", "Title"),
            ("add", "status:completed", "--", "Title"),
            ("add", "end:20260101T000000Z", "--", "Title"),
            ("add", "uuid.is:" + uid, "--", "Title"),
            ("add", "due:", "--", "Title"),
            ("add", "priority:", "--", "Title"),
            ("add", "project:", "--", "Title"),
            ("add", "depends:1", "--", "Title"),
            ("add", "depends:-" + uid, "--", "Title"),
            ("add", "--", "   "),
            ("add", "--", "Title", "extra"),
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
            ("limit.is:5", "export"),
            ("limit.not:5", "export"),
            ("limit:-1", "export"),
            ("limit:5", "count"),
            ("limit:5", "history.daily"),
        ):
            with self.subTest(bad_args=bad_args):
                with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior "):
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
            ("11111111-1111-4111-8111-111111111111", "annotate", "--", "bad\x9bnote"),
            ("11111111-1111-4111-8111-111111111111", "denotate", "--", "bad\rnote"),
            ("rc.json.array=on", "project:foo\x1bbar", "export"),
            ("rc.json.array=on", "project:foo\x9bbar", "export"),
            ("rc.json.array=on", "project:foo\tbar", "export"),
        ):
            with self.subTest(bad_ctrl=bad_ctrl):
                with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior argument"):
                    validate_task_args(bad_ctrl)

        from task_titles import validate_write_title
        for bad_title in ("bad\x00title", "bad\x1btitle", "bad\x9btitle", "bad\ttitle"):
            with self.subTest(bad_title=bad_title):
                with self.assertRaisesRegex(ValueError, "single line"):
                    validate_write_title(bad_title)

    def test_does_not_invoke_subprocess_on_rejected_args(self):
        import subprocess

        with patch("task_runner.subprocess.run") as mock_run:
            with self.assertRaises(ValueError):
                run_task_command("task", ("execute", "id"))
            with self.assertRaises(ValueError):
                run_task_command("task", ("rc:/tmp/alt", "export"))
            with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior executable"):
                run_task_command("sh", ("export",))
            with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior stdin"):
                run_task_command("task", ("export",), input_data="{}")
            with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior import argument"):
                run_task_command("task", ("import", "-"))
            for bad_import in (
                "{}",
                "not-json",
                '[{"description":"Bad\\u001btitle"}]',
                '[{"annotations":[{"description":"ok\\nline2","entry":"bad\\r"}]}]',
                '[{"rc.hooks":"off","description":"Task"}]',
                '[{"hook":"evil","description":"Task"}]',
                '[{"uuid":"not-a-uuid","description":"Task"}]',
                '[{"status":"recurring","description":"Task"}]',
            ):
                with self.subTest(bad_import=bad_import):
                    with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior import payload"):
                        run_task_command("task", ("import", "-"), input_data=bad_import)
            mock_run.assert_not_called()
            run_task_command("task", ("export",))
            self.assertEqual(mock_run.call_args.kwargs["stdin"], subprocess.DEVNULL)
            run_task_command("task", ("import", "-"), input_data="[]")
            self.assertEqual(mock_run.call_args.kwargs["input"], "[]")
            multiline_import = '[{"description":"Task","annotations":[{"description":"line1\\nline2"}]}]'
            run_task_command("task", ("import", "-"), input_data=multiline_import)
            self.assertEqual(mock_run.call_args.kwargs["input"], multiline_import)

    def test_allows_filter_field_values_containing_command_words(self):
        args = ("rc.json.array=on", "description:execute", "project:config", "export")
        self.assertEqual(validate_task_args(args), args)

    def test_restricts_hooks_off_override_to_read_only_commands(self):
        uid = "11111111-1111-4111-8111-111111111111"
        for read_args in (
            ("rc.hooks=off", "rc.json.array=on", "export"),
            ("rc.hooks=off", "count"),
            ("rc.hooks=off", "history.daily"),
        ):
            with self.subTest(read_args=read_args):
                self.assertEqual(validate_task_args(read_args), read_args)
        for write_args in (
            ("rc.hooks=off", "add", "--", "Title"),
            ("add", "rc.hooks=off", "--", "Title"),
            ("rc.hooks=off", uid, "modify", "project:home"),
            ("rc.hooks=off", uid, "delete"),
            ("rc.hooks=off", uid, "done"),
            ("rc.hooks=off", uid, "start"),
            ("rc.hooks=off", uid, "stop"),
            ("rc.hooks=off", uid, "annotate", "--", "Note"),
            ("rc.hooks=off", uid, "denotate", "--", "Note"),
            ("rc.hooks=off", "import", "-"),
            ("rc.hooks=off", "sync"),
        ):
            with self.subTest(write_args=write_args):
                with self.assertRaisesRegex(ValueError, "Disallowed Taskwarrior config override"):
                    validate_task_args(write_args)

    def test_request_validates_wingtask_method_and_path(self):
        import urllib.request
        from request import _NoRedirectHandler, validate_request_target

        self.assertEqual(validate_request_target("get", "/tasks?status=pending"), ("GET", "/tasks?status=pending"))
        for bad_method in ("TRACE", "CONNECT", "GET\nX-Evil: 1"):
            with self.assertRaises(ValueError):
                validate_request_target(bad_method, "/tasks")
        for bad_path in (
            "tasks", "//evil.com/tasks", "/tasks#frag", "/tasks/../admin",
            "/tasks\\admin", "/tasks\nHost: evil", "/tasks/%2e%2e/admin",
            "/tasks/%252e%252e/admin", "/tasks/%25252e%25252e/admin",
            "/tasks/..%2fadmin", "/tasks%5cadmin", "/tasks/%25255cadmin",
            "/tasks?q=a%0d%0ab", "/tasks?q=a%9bb", "/tasks/a\x9bb",
        ):
            with self.subTest(bad_path=bad_path):
                with self.assertRaises(ValueError):
                    validate_request_target("GET", bad_path)
        self.assertEqual(validate_request_target("get", "/tasks?q=a%20b&p=1"), ("GET", "/tasks?q=a%20b&p=1"))
        from io import BytesIO
        from request import read_bounded_body
        self.assertEqual(read_bounded_body(BytesIO(b"abc"), limit=3), b"abc")
        with self.assertRaisesRegex(ValueError, "exceeded"):
            read_bounded_body(BytesIO(b"abcd"), limit=3)
        req = urllib.request.Request("https://app.wingtask.com/api/v1/tasks", headers={"Authorization": "Bearer secret"})
        self.assertIsNone(_NoRedirectHandler().redirect_request(req, None, 302, "Found", {}, "https://evil.example/"))

    def test_glossary_and_skill_labels_reject_symlinks(self):
        from contextlib import ExitStack
        import importlib.machinery
        import importlib.util
        from io import StringIO
        from lookup_aliases import edit_glossary, glossary_path, read_glossary
        import write_task

        hook_path = ROOT / "taskscout" / "hooks" / "on-exit-skill-labels"
        loader = importlib.machinery.SourceFileLoader("on_exit_skill_labels", str(hook_path))
        spec = importlib.util.spec_from_loader("on_exit_skill_labels", loader)
        hook_mod = importlib.util.module_from_spec(spec)
        loader.exec_module(hook_mod)

        with TemporaryDirectory(prefix="taskscout-symlink-test-") as directory:
            root = Path(directory)
            target = root / "target.json"
            target.write_text('{"projects":{},"tags":{}}\n', encoding="utf-8")
            link = root / "labels.json"
            link.symlink_to(target)
            with patch.dict(os.environ, {"TASKSCOUT_LABELS": str(link)}):
                with self.assertRaisesRegex(ValueError, "symlinked"):
                    read_glossary(link)
                with self.assertRaisesRegex(ValueError, "symlinked"):
                    with edit_glossary():
                        pass
                with self.assertRaisesRegex(ValueError, "symlinked"):
                    hook_mod.refresh(link, {})
                with patch.object(sys, "argv", ["on-exit-skill-labels", "--refresh"]), \
                     patch("sys.stderr", new_callable=StringIO):
                    self.assertEqual(hook_mod.main(), 1)

            xdg = root / "xdg"
            (xdg / "taskscout").mkdir(parents=True)
            (xdg / "taskwarrior-skill").mkdir(parents=True)
            legacy_file = xdg / "taskwarrior-skill" / "labels.json"
            legacy_file.write_text('{"projects":{},"tags":{}}\n', encoding="utf-8")
            broken_primary = xdg / "taskscout" / "labels.json"
            broken_primary.symlink_to(root / "missing.json")
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}, clear=False):
                os.environ.pop("TASKSCOUT_LABELS", None)
                os.environ.pop("TASKWARRIOR_SKILL_LABELS", None)
                self.assertEqual(glossary_path(), broken_primary)
                with self.assertRaisesRegex(ValueError, "symlinked"):
                    read_glossary(glossary_path())

            real = root / "real.json"
            real.write_text('{"projects":{},"tags":{}}\n', encoding="utf-8")
            lock_link = root / "real.lock"
            lock_link.symlink_to(target)
            rec_lock_link = root / "real.recurrence.lock"
            rec_lock_link.symlink_to(target)
            with patch.dict(os.environ, {"TASKSCOUT_LABELS": str(real)}):
                with self.assertRaisesRegex(ValueError, "symlinked"):
                    with edit_glossary():
                        pass
                with self.assertRaisesRegex(ValueError, "symlinked"):
                    hook_mod.refresh(real, {})
                with patch.object(sys, "argv", [
                    "write_task.py", "add", "Test", "--iter", "P1W", "--due", "2026-01-01", "--timezone", "UTC",
                ]):
                    with self.assertRaisesRegex(ValueError, "symlinked"), ExitStack() as stack:
                        write_task.main(stack)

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
