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
        self.mcp = self.data / "taskscout" / "mcp"
        self.server = self.mcp / "scripts" / "taskscout_mcp.py"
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

    def test_install_registers_standalone_server(self):
        self.install("--non-interactive")
        self.assertFalse((self.home / ".agents" / "skills" / "taskscout").exists())
        self.assertFalse((self.home / "claude" / "skills").exists())
        self.assertEqual((self.mcp / "REVISION").read_text().strip(), self.revision)
        self.assertTrue(self.server.is_file())
        self.assertTrue((self.mcp / "scripts" / "task_reports.py").is_file())
        self.assertTrue((self.mcp / "scripts" / "schedule_opencode_agenda.py").is_file())
        self.assertTrue((self.mcp / "references" / "cloud-local-sync.md").is_file())
        self.assertFalse((self.mcp / "hooks").exists())
        self.assertEqual(self.log.read_text().count(str(self.server)), 2)
        config = json.loads((self.home / "config" / "opencode" / "opencode.json").read_text())
        self.assertEqual(config["mcp"]["servers"]["taskscout"]["command"][-1], str(self.server))
        self.assertNotIn("agents", config)
        self.assertEqual(self.saved_choices(), {
            "access": "local", "remote_method": "", "ssh_destination": "",
        })
        self.assertEqual(self.preferences.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.launcher.exists())

    def test_install_agent_flag_is_opt_in_and_remembered(self):
        result = self.install("--non-interactive", "--install-agent")
        self.assertNotIn("Pass --install-agent", result.stdout)
        config = json.loads((self.home / "config" / "opencode" / "opencode.json").read_text())
        self.assertIn(str(self.mcp / "references" / "opencode-agent.md"),
                      config["agents"]["Tasks"]["system"])
        self.assertEqual(self.saved_choices()["install_agent"], "true")

        # Upgrade preserves the opted-in preference.
        self.install("--non-interactive")
        self.assertEqual(self.saved_choices()["install_agent"], "true")

        # Opting back out records install_agent=false without deleting user config.
        result = self.install("--non-interactive", "--no-agent")
        self.assertIn("Pass --install-agent", result.stdout)
        self.assertEqual(self.saved_choices()["install_agent"], "false")

    def test_interactive_choice_is_remembered_until_reconfigured(self):
        output = self.interactive_install("2\n\n")
        self.assertIn("How will you access TaskScout?", output)
        self.assertIn("optional dedicated Tasks agent", output)
        self.assertEqual(self.saved_choices()["access"], "agent")
        self.assertEqual(self.saved_choices()["install_agent"], "false")
        output = self.interactive_install()
        self.assertNotIn("How will you access TaskScout?", output)
        self.assertNotIn("optional dedicated Tasks agent", output)
        self.assertIn("remote access through your AI client", output)
        output = self.interactive_install("1\ny\n", "--reconfigure")
        self.assertIn("How will you access TaskScout?", output)
        self.assertIn("optional dedicated Tasks agent", output)
        self.assertEqual(self.saved_choices()["access"], "local")
        self.assertEqual(self.saved_choices()["install_agent"], "true")

    def test_interactive_direct_install_remembers_connection_details(self):
        output = self.interactive_install("3\n\nmy-task-host\n\n")
        self.assertIn("Choose a private direct MCP connection", output)
        self.assertEqual(self.saved_choices(), {
            "access": "direct", "remote_method": "ssh", "ssh_destination": "my-task-host",
            "install_agent": "false",
        })
        output = self.interactive_install()
        self.assertNotIn("How will you access TaskScout?", output)
        self.assertNotIn("Choose a private direct MCP connection", output)
        self.assertIn("ssh -T -o BatchMode=yes my-task-host", output)
        original = self.saved_choices()
        output = self.interactive_install("\n\n\n\n", "--reconfigure")
        self.assertIn("Choose [1-5, default 3]", output)
        self.assertIn("Choose [1-2, default 1]", output)
        self.assertIn("[my-task-host]", output)
        self.assertEqual(self.saved_choices(), original)

    def test_enter_selects_local_on_first_install(self):
        output = self.interactive_install("\n\n")
        self.assertIn("Choose [1-5, default 1]", output)
        self.assertEqual(self.saved_choices()["access"], "local")
        self.assertEqual(self.saved_choices()["install_agent"], "false")
        self.assertTrue(self.server.is_file())

    def test_direct_ssh_preferences_and_launcher_survive_upgrade(self):
        result = self.install("--non-interactive", "--access", "direct",
                              "--remote-method", "ssh", "--ssh-destination", "scout@workstation")
        self.assertIn("ssh -T -o BatchMode=yes scout@workstation", result.stdout)
        self.assertEqual(self.saved_choices(), {
            "access": "direct", "remote_method": "ssh", "ssh_destination": "scout@workstation",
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
        self.assertEqual(self.saved_choices(), {
            "access": "direct", "remote_method": "openai-tunnel", "ssh_destination": "",
        })
        result = self.install("--non-interactive")
        self.assertIn("Secure MCP Tunnel stdio profile", result.stdout)
        self.assertEqual(self.saved_choices()["remote_method"], "openai-tunnel")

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

    def test_local_http_launcher_and_service_setup(self):
        http_launcher = self.mcp / "bin" / "taskscout-mcp-http"
        # macOS launchd service
        self.stub("uname", 'printf "Darwin\\n"')
        self.stub("launchctl", 'exit 0')
        result = self.install("--non-interactive", "--access", "local-http",
                              "--http-port", "9123", "--install-service")
        self.assertIn("http://127.0.0.1:9123/mcp", result.stdout)
        self.assertIn("HTTPS bridge", result.stdout)
        self.assertIn("single user", result.stdout)
        self.assertTrue(http_launcher.is_file())
        self.assertTrue(os.access(http_launcher, os.X_OK))
        launcher_text = http_launcher.read_text()
        self.assertIn("--transport streamable-http --host 127.0.0.1 --port 9123", launcher_text)
        plist = self.home / "Library" / "LaunchAgents" / "org.taskscout.mcp-http.plist"
        self.assertTrue(plist.is_file())
        self.assertIn(str(http_launcher), plist.read_text())
        self.assertEqual(self.saved_choices(), {
            "access": "local-http", "remote_method": "", "ssh_destination": "",
            "http_port": "9123", "install_service": "true",
        })

        # Linux systemd --user service
        self.stub("uname", 'printf "Linux\\n"')
        self.stub("systemctl", 'exit 0')
        result = self.install("--non-interactive")
        unit = self.home / "config" / "systemd" / "user" / "taskscout-mcp-http.service"
        self.assertTrue(unit.is_file())
        self.assertIn(str(http_launcher), unit.read_text())
        self.assertIn("http://127.0.0.1:9123/mcp", result.stdout)

        # Switching back to local removes the HTTP launcher
        self.install("--non-interactive", "--access", "local")
        self.assertFalse(http_launcher.exists())
        self.assertEqual(self.saved_choices()["access"], "local")

        # Refuse symlinked service files on both macOS and Linux
        plist_target = self.home / "plist-target"
        plist_target.write_text("keep")
        plist.unlink()
        plist.symlink_to(plist_target)
        self.stub("uname", 'printf "Darwin\\n"')
        bad_mac = subprocess.run(
            [BASH, str(ROOT / "install.sh"), "--non-interactive", "--access", "local-http", "--install-service"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertNotEqual(bad_mac.returncode, 0)
        self.assertIn("Cannot write launchd service plist", bad_mac.stderr)
        self.assertEqual(plist_target.read_text(), "keep")

        unit_target = self.home / "unit-target"
        unit_target.write_text("keep")
        unit.unlink()
        unit.symlink_to(unit_target)
        self.stub("uname", 'printf "Linux\\n"')
        bad_linux = subprocess.run(
            [BASH, str(ROOT / "install.sh"), "--non-interactive", "--access", "local-http", "--install-service"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertNotEqual(bad_linux.returncode, 0)
        self.assertIn("Cannot write systemd user unit", bad_linux.stderr)
        self.assertEqual(unit_target.read_text(), "keep")

    def test_interactive_local_http_prompts_for_port_and_service(self):
        self.stub("uname", 'printf "Linux\\n"')
        self.stub("systemctl", 'exit 0')
        output = self.interactive_install("4\n9001\nn\n\n")
        self.assertIn("Local HTTP listener runs a private Streamable HTTP server on 127.0.0.1", output)
        self.assertIn("persistent user-level system service", output)
        self.assertEqual(self.saved_choices(), {
            "access": "local-http", "remote_method": "", "ssh_destination": "",
            "http_port": "9001", "install_service": "false", "install_agent": "false",
        })
        self.assertFalse((self.home / "config" / "systemd" / "user" / "taskscout-mcp-http.service").exists())

    def test_local_http_rejects_invalid_options(self):
        result = subprocess.run([BASH, str(ROOT / "install.sh"), "--non-interactive",
                                 "--access", "local-http", "--http-port", "70000"],
                                env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Invalid --http-port", result.stderr)

        result = subprocess.run([BASH, str(ROOT / "install.sh"), "--non-interactive",
                                 "--access", "local", "--http-port", "8765"],
                                env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("require --access local-http", result.stderr)

    def test_cloud_access_prints_isolation_and_advantages(self):
        result = self.install("--non-interactive", "--access", "cloud")
        self.assertIn("TaskScout Cloud (multi-user, hosted)", result.stdout)
        self.assertIn("strict per-user isolation", result.stdout)
        self.assertIn("standard ChatGPT and claude.ai web/mobile chats", result.stdout)
        self.assertIn("WingTask", result.stdout)
        self.assertIn("cloud-local-sync", result.stdout)
        self.assertIn("recurrence disabled", result.stdout)
        self.assertEqual(self.saved_choices(), {
            "access": "cloud", "remote_method": "", "ssh_destination": "",
        })

    def test_mcp_server_transport_cli_validation(self):
        script = str(ROOT / "taskscout" / "scripts" / "taskscout_mcp.py")
        check_code = (
            "import importlib.util, sys; "
            f"sys.path.insert(0, {str(ROOT / 'taskscout' / 'scripts')!r}); "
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


if __name__ == "__main__":
    unittest.main()
