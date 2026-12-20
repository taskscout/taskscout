"""Exercise installation modes with verified local archives and disposable homes."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
GIT = shutil.which("git")


@unittest.skipUnless(GIT, "Git is required")
class ComponentInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = tempfile.TemporaryDirectory()
        cls.addClassCleanup(fixture.cleanup)
        cls.repo = Path(fixture.name) / "repo"
        shutil.copytree(ROOT / "taskscout", cls.repo / "taskscout",
                        ignore=shutil.ignore_patterns("__pycache__"))
        subprocess.run([GIT, "init", "-q", str(cls.repo)], check=True, capture_output=True)
        subprocess.run([GIT, "-C", str(cls.repo), "add", "taskscout"], check=True)
        subprocess.run([GIT, "-C", str(cls.repo), "-c", "user.name=Test",
                        "-c", "user.email=test@example.invalid", "-c", "commit.gpgSign=false",
                        "commit", "-qm", "fixture"], check=True, capture_output=True)
        cls.revision = subprocess.check_output(
            [GIT, "-C", str(cls.repo), "rev-parse", "HEAD"], text=True).strip()
        cls.archive = Path(fixture.name) / "taskscout.tar.gz"
        subprocess.run([GIT, "-C", str(cls.repo), "archive", "--format=tar.gz",
                        f"--prefix=taskscout-{cls.revision}/",
                        f"--output={cls.archive}", "HEAD", "taskscout"], check=True)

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
        self.legacy = self.skill / "scripts" / "taskscout_mcp.py"
        self.log = self.home / "registrations.log"
        self.env = dict(os.environ, HOME=str(self.home), XDG_DATA_HOME=str(self.data),
                        XDG_CONFIG_HOME=str(self.home / "config"),
                        CLAUDE_CONFIG_DIR=str(self.home / "claude"),
                        PATH=f"{self.bin}:/usr/bin:/bin",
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
        return subprocess.run(["/bin/bash", str(ROOT / "install.sh"), *args],
                              env=self.env, capture_output=True, text=True, check=True)

    def test_skill_only_does_not_install_or_register_mcp(self):
        self.install("--skill-only")
        self.assertEqual((self.skill / "REVISION").read_text().strip(), self.revision)
        self.assertTrue((self.skill / "scripts" / "task_reports.py").is_file())
        self.assertTrue((self.home / "claude" / "skills" / "taskscout").is_symlink())
        self.assertFalse(self.legacy.exists())
        self.assertFalse(self.mcp.exists())
        self.assertFalse(self.log.exists())
        self.assertFalse((self.home / "config" / "opencode").exists())

    def test_mcp_only_registers_standalone_server_without_skill(self):
        self.install("--mcp-only")
        self.assertFalse(self.skill.exists())
        self.assertFalse((self.home / "claude" / "skills").exists())
        self.assertEqual((self.mcp / "REVISION").read_text().strip(), self.revision)
        self.assertTrue(self.server.is_file())
        self.assertTrue((self.mcp / "scripts" / "task_reports.py").is_file())
        self.assertFalse((self.mcp / "hooks").exists())
        self.assertEqual(self.log.read_text().count(str(self.server)), 2)
        config = json.loads((self.home / "config" / "opencode" / "opencode.json").read_text())
        self.assertEqual(config["mcp"]["servers"]["taskscout"]["command"][-1], str(self.server))
        self.assertIn(str(self.mcp / "references" / "opencode-agent.md"),
                      config["agents"]["Tasks"]["system"])

    def test_combined_and_independent_updates_preserve_other_component(self):
        self.install()
        self.assertEqual(self.legacy.resolve(), self.server)
        (self.skill / "custom-file").write_text("skill")
        (self.mcp / "custom-file").write_text("server")
        self.install("--mcp-only")
        self.assertEqual((self.skill / "custom-file").read_text(), "skill")
        self.assertFalse((self.mcp / "custom-file").exists())
        self.assertEqual(self.legacy.resolve(), self.server)
        (self.mcp / "custom-file").write_text("server")
        self.install("--skill-only")
        self.assertEqual((self.mcp / "custom-file").read_text(), "server")
        self.assertFalse((self.skill / "custom-file").exists())
        self.assertEqual(self.legacy.resolve(), self.server)

    def test_skill_only_upgrade_preserves_legacy_mcp_version(self):
        shutil.copytree(self.repo / "taskscout", self.skill)
        (self.skill / "REVISION").write_text("legacy\n")
        original_server = self.legacy.read_bytes() + b"\n# Legacy local server\n"
        self.legacy.write_bytes(original_server)
        self.install("--skill-only")
        self.assertEqual((self.skill / "REVISION").read_text().strip(), self.revision)
        self.assertEqual((self.mcp / "REVISION").read_text(), "legacy\n")
        self.assertEqual(self.server.read_bytes(), original_server)
        self.assertEqual(self.legacy.resolve(), self.server)
        self.assertFalse(self.log.exists())
        self.install("--mcp-only")
        self.assertEqual((self.mcp / "REVISION").read_text().strip(), self.revision)
        self.assertEqual(self.legacy.resolve(), self.server)

    def test_mcp_only_upgrade_migrates_existing_entry_point(self):
        shutil.copytree(self.repo / "taskscout", self.skill)
        (self.skill / "REVISION").write_text("legacy\n")
        self.install("--mcp-only")
        self.assertEqual((self.skill / "REVISION").read_text(), "legacy\n")
        self.assertEqual(self.legacy.resolve(), self.server)
        self.assertTrue(list((self.home / ".agents").glob(".taskscout-mcp-backup.*/taskscout_mcp.py")))


if __name__ == "__main__":
    unittest.main()
