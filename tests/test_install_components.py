"""Exercise installation modes with verified local archives and disposable homes."""

import json
import os
from pathlib import Path
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
GIT = shutil.which("git")
BASH = shutil.which("bash") or "/bin/bash"


@unittest.skipUnless(GIT, "Git is required")
class ComponentInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = tempfile.TemporaryDirectory()
        cls.addClassCleanup(fixture.cleanup)
        cls.repo = Path(fixture.name) / "repo"
        shutil.copytree(ROOT / "taskscout", cls.repo / "taskscout",
                        ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("LICENSE",):
            shutil.copy2(ROOT / name, cls.repo / name)
        subprocess.run([GIT, "init", "-q", str(cls.repo)], check=True, capture_output=True)
        subprocess.run([GIT, "-C", str(cls.repo), "add", "taskscout", "LICENSE"], check=True)
        subprocess.run([GIT, "-C", str(cls.repo), "-c", "user.name=Test",
                        "-c", "user.email=test@example.invalid", "-c", "commit.gpgSign=false",
                        "commit", "-qm", "fixture"], check=True, capture_output=True)
        cls.revision = subprocess.check_output(
            [GIT, "-C", str(cls.repo), "rev-parse", "HEAD"], text=True).strip()
        cls.archive = Path(fixture.name) / "taskscout.tar.gz"
        subprocess.run([GIT, "-C", str(cls.repo), "archive", "--format=tar.gz",
                        f"--prefix=taskscout-{cls.revision}/",
                        f"--output={cls.archive}", "HEAD", "taskscout", "LICENSE"], check=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "home"
        self.home.mkdir()
        self.bin = Path(temp.name) / "bin"
        self.bin.mkdir()
        self.data = self.home / "data"
        self.skill = self.home / ".agents" / "skills" / "taskscout"
        self.mcp = self.data / "taskscout" / "mcp"
        self.server = self.mcp / "scripts" / "taskscout_mcp.py"
        self.skill_mcp = self.skill / "scripts" / "taskscout_mcp.py"
        self.preferences = self.home / "config" / "taskscout" / "installer.conf"
        self.launcher = self.mcp / "bin" / "taskscout-mcp"
        self.log = self.home / "registrations.log"
        self.env = dict(os.environ, HOME=str(self.home), XDG_DATA_HOME=str(self.data),
                        XDG_CONFIG_HOME=str(self.home / "config"),
                        CLAUDE_CONFIG_DIR=str(self.home / "claude"),
                        PATH=f"{self.bin}:/usr/local/bin:/usr/bin:/bin",
                        FIXTURE_ARCHIVE=str(self.archive), FIXTURE_REVISION=self.revision,
                        REAL_GIT=GIT, REGISTRATION_LOG=str(self.log))
        self.stub("git", """if [ "$1" = ls-remote ]; then
  printf '%s\\trefs/heads/main\\n' "$FIXTURE_REVISION"
else
  exec "$REAL_GIT" "$@"
fi""")
        self.stub("curl", """while [ $# -gt 0 ]; do
  case "$1" in
    -o) shift; cp "$FIXTURE_ARCHIVE" "$1"; exit ;;
  esac
  shift
done
exit 1""")
        self.stub("opencode", 'printf "2.6.4\\n"')
        self.stub("uv", 'exit 0')
        self.stub("task", 'printf "3.6.0\\n"')
        self.stub("codex", """if [ "$2" = get ]; then exit 1; fi
printf '%s\\n' "$*" >> "$REGISTRATION_LOG" """)
        self.stub("claude", """if [ "$2" = get ]; then exit 1; fi
printf '%s\\n' "$*" >> "$REGISTRATION_LOG" """)
        (self.bin / "python3").symlink_to(sys.executable)

    def stub(self, name, content):
        target = self.bin / name
        target.write_text("#!/bin/sh\n" + content + "\n")
        target.chmod(0o755)

    def install(self, *args):
        return subprocess.run([BASH, str(ROOT / "install.sh"), *args],
                              env=self.env, capture_output=True, text=True, check=True)

    def interactive_install(self, response=None, *args):
        pid, terminal = pty.fork()
        if pid == 0:
            os.execve(BASH, [BASH, str(ROOT / "install.sh"), *args], self.env)
        output = bytearray()
        try:
            if response is not None:
                os.write(terminal, response.encode())
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                ready, _, _ = select.select([terminal], [], [], 0.2)
                if not ready:
                    continue
                try:
                    data = os.read(terminal, 4096)
                except OSError:
                    break
                if not data:
                    break
                output.extend(data)
            else:
                self.fail("Interactive installer did not finish: " + output.decode(errors="replace"))
            _, status = os.waitpid(pid, 0)
            pid = None
            self.assertEqual(os.waitstatus_to_exitcode(status), 0, output.decode(errors="replace"))
            return output.decode(errors="replace")
        finally:
            if pid is not None:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            os.close(terminal)

    def saved_choices(self):
        return dict(line.split("=", 1) for line in self.preferences.read_text().splitlines())

    def test_skill_only_does_not_install_or_register_mcp(self):
        self.install("--skill-only")
        self.assertEqual((self.skill / "REVISION").read_text().strip(), self.revision)
        self.assertTrue((self.skill / "scripts" / "task_reports.py").is_file())
        self.assertTrue((self.skill / "scripts" / "schedule_opencode_agenda.py").is_file())
        self.assertTrue((self.home / "claude" / "skills" / "taskscout").is_symlink())
        self.assertFalse(self.skill_mcp.exists())
        self.assertFalse(self.mcp.exists())
        self.assertFalse(self.log.exists())
        self.assertEqual(self.saved_choices()["components"], "skill-only")
        self.assertEqual(self.saved_choices()["access"], "")
        self.assertFalse((self.home / "config" / "opencode").exists())

    def test_mcp_only_registers_standalone_server_without_skill(self):
        self.install("--mcp-only")
        self.assertFalse(self.skill.exists())
        self.assertFalse((self.home / "claude" / "skills").exists())
        self.assertEqual((self.mcp / "REVISION").read_text().strip(), self.revision)
        self.assertTrue(self.server.is_file())
        self.assertTrue((self.mcp / "scripts" / "task_reports.py").is_file())
        self.assertTrue((self.mcp / "scripts" / "schedule_opencode_agenda.py").is_file())
        self.assertFalse((self.mcp / "hooks").exists())
        self.assertEqual(self.log.read_text().count(str(self.server)), 2)
        config = json.loads((self.home / "config" / "opencode" / "opencode.json").read_text())
        self.assertEqual(config["mcp"]["servers"]["taskscout"]["command"][-1], str(self.server))
        self.assertIn(str(self.mcp / "references" / "opencode-agent.md"),
                      config["agents"]["Tasks"]["system"])
        self.assertEqual(self.saved_choices()["access"], "local")
        self.assertEqual(self.saved_choices()["components"], "mcp-only")
        self.assertEqual(self.preferences.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.launcher.exists())

    def test_combined_and_independent_updates_preserve_other_component(self):
        self.install()
        self.assertFalse(self.skill_mcp.exists())
        self.assertEqual((self.skill / "REVISION").read_text().strip(), self.revision)
        self.assertEqual((self.mcp / "REVISION").read_text().strip(), self.revision)
        self.assertTrue(self.server.is_file())
        evaluator_path = subprocess.check_output(
            [sys.executable, "-B", "-c",
             "from pathlib import Path; from evaluate_model import mcp_script_path; "
             "print(mcp_script_path(Path.cwd().parent))"],
            cwd=self.skill / "scripts", env=self.env, text=True).strip()
        self.assertEqual(evaluator_path, str(self.server))
        (self.skill / "custom-file").write_text("skill")
        (self.mcp / "custom-file").write_text("server")
        self.install("--mcp-only")
        self.assertEqual((self.skill / "custom-file").read_text(), "skill")
        self.assertFalse((self.mcp / "custom-file").exists())
        self.assertFalse(self.skill_mcp.exists())
        (self.mcp / "custom-file").write_text("server")
        self.install("--skill-only")
        self.assertEqual((self.mcp / "custom-file").read_text(), "server")
        self.assertFalse((self.skill / "custom-file").exists())
        self.assertFalse(self.skill_mcp.exists())

    def test_interactive_choice_is_remembered_until_reconfigured(self):
        output = self.interactive_install("\n2\n")
        self.assertIn("Which TaskScout components", output)
        self.assertIn("How will you access TaskScout?", output)
        self.assertEqual(self.saved_choices()["components"], "all")
        self.assertEqual(self.saved_choices()["access"], "agent")
        output = self.interactive_install("\n")
        self.assertNotIn("How will you access TaskScout?", output)
        self.assertIn("remote access through your AI client", output)
        output = self.interactive_install("\n1\n", "--reconfigure")
        self.assertIn("How will you access TaskScout?", output)
        self.assertEqual(self.saved_choices()["access"], "local")

    def test_interactive_direct_install_remembers_connection_details(self):
        output = self.interactive_install("\n3\n\nmy-task-host\n")
        self.assertIn("Choose a private direct MCP connection", output)
        self.assertEqual(self.saved_choices(),
                         {"components": "all", "access": "direct", "remote_method": "ssh", "ssh_destination": "my-task-host"})
        output = self.interactive_install("\n")
        self.assertNotIn("How will you access TaskScout?", output)
        self.assertNotIn("Choose a private direct MCP connection", output)
        self.assertIn("ssh -T -o BatchMode=yes my-task-host", output)
        original = self.saved_choices()
        output = self.interactive_install("\n\n\n\n", "--reconfigure")
        self.assertIn("Choose [1-3, default 3]", output)
        self.assertIn("Choose [1-2, default 1]", output)
        self.assertIn("[my-task-host]", output)
        self.assertEqual(self.saved_choices(), original)

    def test_enter_selects_both_and_local_on_first_install(self):
        output = self.interactive_install("\n\n")
        self.assertIn("Choose [1-3, default 1]", output)
        self.assertEqual(self.saved_choices()["components"], "all")
        self.assertEqual(self.saved_choices()["access"], "local")
        self.assertTrue(self.skill.is_dir())
        self.assertTrue(self.server.is_file())

    def test_interactive_skill_only_is_the_next_upgrade_default(self):
        output = self.interactive_install("2\n")
        self.assertNotIn("How will you access TaskScout?", output)
        self.assertEqual(self.saved_choices()["components"], "skill-only")
        self.assertFalse(self.mcp.exists())
        output = self.interactive_install("\n")
        self.assertIn("Choose [1-3, default 2]", output)
        self.assertFalse(self.mcp.exists())
        self.install("--non-interactive")
        self.assertFalse(self.mcp.exists())

    def test_explicit_component_selection_skips_prompt_and_updates_default(self):
        self.install("--skill-only")
        output = self.interactive_install("\n", "--mcp-only")
        self.assertNotIn("Which TaskScout components", output)
        self.assertEqual(self.saved_choices()["components"], "mcp-only")
        (self.skill / "custom-file").write_text("skill")
        output = self.interactive_install("\n")
        self.assertIn("Choose [1-3, default 3]", output)
        self.install("--non-interactive")
        self.assertTrue((self.skill / "custom-file").is_file())

    def test_older_install_without_component_preference_defaults_to_installed_components(self):
        self.install("--mcp-only", "--access", "agent")
        self.preferences.write_text("access=agent\nremote_method=\nssh_destination=\n")
        output = self.interactive_install("\n")
        self.assertIn("Choose [1-3, default 3]", output)
        self.assertFalse(self.skill.exists())
        self.assertEqual(self.saved_choices()["components"], "mcp-only")

    def test_direct_ssh_preferences_and_launcher_survive_upgrade(self):
        result = self.install("--non-interactive", "--access", "direct",
                              "--remote-method", "ssh", "--ssh-destination", "scout@workstation")
        self.assertIn("ssh -T -o BatchMode=yes scout@workstation", result.stdout)
        self.assertEqual(self.saved_choices(), {
            "components": "all", "access": "direct", "remote_method": "ssh", "ssh_destination": "scout@workstation",
        })
        self.assertTrue(self.launcher.is_file())
        self.assertTrue(os.access(self.launcher, os.X_OK))
        self.stub("uv", """printf '%s\\n' "$@" >> "$REGISTRATION_LOG" """)
        subprocess.run([str(self.launcher)], env=self.env, check=True)
        self.assertIn(str(self.server), self.log.read_text())
        result = self.install("--non-interactive")
        self.assertIn("scout@workstation", result.stdout)
        self.assertEqual(self.saved_choices()["remote_method"], "ssh")
        self.assertTrue(self.launcher.is_file())
        self.install("--access", "local", "--non-interactive")
        self.assertEqual(self.saved_choices()["access"], "local")
        self.assertFalse(self.launcher.exists())

    def test_tunnel_choice_is_retained_without_credentials(self):
        result = self.install("--non-interactive", "--access", "direct",
                              "--remote-method", "openai-tunnel")
        self.assertIn("Secure MCP Tunnel stdio profile", result.stdout)
        self.assertEqual(self.saved_choices(),
                         {"components": "all", "access": "direct", "remote_method": "openai-tunnel", "ssh_destination": ""})
        result = self.install("--non-interactive", "--mcp-only")
        self.assertIn("Secure MCP Tunnel stdio profile", result.stdout)
        self.assertEqual(self.saved_choices(),
                         {"components": "mcp-only", "access": "direct", "remote_method": "openai-tunnel", "ssh_destination": ""})
        self.install("--skill-only")
        self.assertEqual(self.saved_choices()["remote_method"], "openai-tunnel")
        self.assertEqual(self.saved_choices()["components"], "skill-only")

    def test_direct_access_does_not_guess_a_method_without_a_terminal(self):
        result = subprocess.run([BASH, str(ROOT / "install.sh"), "--non-interactive",
                                 "--access", "direct"], env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Choose --remote-method", result.stderr)
        self.assertFalse(self.preferences.exists())
        self.assertFalse(self.mcp.exists())

    def test_installer_preferences_are_never_executed(self):
        self.preferences.parent.mkdir(parents=True)
        sentinel = self.home / "unexpected"
        self.preferences.write_text(f"access=$(touch {sentinel})\n")
        result = subprocess.run([BASH, str(ROOT / "install.sh"), "--non-interactive"],
                                env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(sentinel.exists())
        self.assertFalse(self.mcp.exists())

    def test_installer_rejects_unsupported_operating_systems(self):
        for os_name, expected in (
            ("MINGW64_NT-10.0-22631", "Native Windows is not supported"),
            ("Plan9", "Unsupported operating system: Plan9"),
        ):
            with self.subTest(os_name=os_name):
                self.stub("uname", f'printf "{os_name}\\n"')
                result = subprocess.run(
                    [BASH, str(ROOT / "install.sh"), "--non-interactive"],
                    env=self.env, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)
                self.assertFalse(self.preferences.exists())
                self.assertFalse(self.mcp.exists())

    def test_installer_allows_freebsd(self):
        self.stub("uname", 'printf "FreeBSD\\n"')
        self.install("--non-interactive")
        self.assertTrue(self.server.is_file())

    def test_ubuntu_installs_taskwarrior_with_homebrew_when_outdated(self):
        os_release = self.home / "os-release"
        os_release.write_text('ID=ubuntu\nNAME="Ubuntu"\n')
        brew_log = self.home / "brew.log"
        task_version = self.home / "task-version"
        task_version.write_text("2.6.2\n")
        self.stub("uname", 'printf "Linux\\n"')
        self.stub("task", f'cat "{task_version}"')
        self.stub("brew", f"""if [ "$1" = shellenv ]; then
  exit 0
fi
printf '%s\\n' "$*" >> "{brew_log}"
if [ "$1" = install ] && [ "$2" = task ]; then
  printf "3.6.0\\n" > "{task_version}"
fi""")
        self.env["TASKSCOUT_OS_RELEASE"] = str(os_release)
        self.env["SHELL"] = "/bin/bash"
        result = self.install("--non-interactive")
        self.assertEqual(brew_log.read_text().strip(), "install task")
        self.assertIn("Taskwarrior 3.6.0 is ready via Homebrew.", result.stdout)
        bashrc = self.home / ".bashrc"
        self.assertIn("brew shellenv bash", bashrc.read_text())
        self.assertTrue(self.server.is_file())
        # Running again with an outdated task does not duplicate shellenv.
        task_version.write_text("2.6.2\n")
        self.install("--non-interactive")
        self.assertEqual(bashrc.read_text().count("brew shellenv"), 1)

    def test_ubuntu_shellenv_handles_fish_and_unknown_shells(self):
        os_release = self.home / "os-release"
        os_release.write_text('ID=ubuntu\nNAME="Ubuntu"\n')
        task_version = self.home / "task-version"
        self.stub("uname", 'printf "Linux\\n"')
        self.stub("task", f'cat "{task_version}"')
        self.stub("brew", f"""if [ "$1" = shellenv ]; then
  exit 0
fi
if [ "$1" = install ] && [ "$2" = task ]; then
  printf "3.6.0\\n" > "{task_version}"
fi""")
        self.env["TASKSCOUT_OS_RELEASE"] = str(os_release)

        task_version.write_text("2.6.2\n")
        self.env["SHELL"] = "/usr/bin/fish"
        self.install("--non-interactive")
        fish_config = self.home / "config" / "fish" / "config.fish"
        self.assertIn("brew shellenv fish | source", fish_config.read_text())

        task_version.write_text("2.6.2\n")
        self.env["SHELL"] = "/bin/tcsh"
        result = self.install("--non-interactive")
        self.assertIn("Add Homebrew to your tcsh startup file", result.stdout)
        self.assertFalse((self.home / ".tcshrc").exists())


if __name__ == "__main__":
    unittest.main()
