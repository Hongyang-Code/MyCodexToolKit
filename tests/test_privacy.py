"""Independent synthetic fixtures; no network, real credentials or user repositories."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCAN = ROOT / "skills" / "privacy-review" / "scripts" / "scan.py"
HOOK = ROOT / ".githooks" / "pre-commit"


class PrivacyScan(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.work = self.root / "sample project"
        self.work.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + self.env["PATH"]

    def run_cmd(self, *args, code=0):
        process = subprocess.run(
            args, cwd=self.work, env=self.env, capture_output=True, timeout=25,
            text=True, encoding="utf-8", errors="replace",
        )
        report = process.stdout + process.stderr
        self.assertEqual(process.returncode, code, report)
        return report

    def scan(self, *args, code=0):
        return self.run_cmd(sys.executable, "-B", SCAN, *args, code=code)

    def test_generic_templates(self):
        (self.work / ".env.example").write_text("API_KEY" + "=<local-value>\n", encoding="utf-8")
        (self.work / "read.py").write_text("secret" + " = os.getenv('LOCAL_VALUE')", encoding="utf-8")
        self.assertIn("Findings: 0", self.scan())

    def test_python_references_and_hardcoded_credentials(self):
        source = self.work / "settings.py"
        source.write_text("token" + " = match.group(1)\n", encoding="utf-8")
        self.scan()
        source.write_text("token" + ' = "synthetic"\n', encoding="utf-8")
        self.assertIn("credential-field", self.scan(code=1))

    def test_private_material_is_not_echoed(self):
        marker = "synth" + "etic-value"
        sample = {
            "library-reference": "lib" + "file_" + marker,
            "private-key": "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
            "credential-field": '"api_key": "' + marker + '"',
            "authorization": "Bearer " + marker,
            "url-credentials": "https://" + marker + "@example.invalid",
            "identity-field": "患者姓名" + "：" + marker,
            "email-or-login": marker + "@example.invalid",
            "network-address": ".".join(["192", "0", "2", "25"]),
            "home-path": "C:" + "/Users/" + marker,
            "token-pattern": "ghp_" + "X" * 35,
        }
        source = self.work / (marker + "@example.invalid")
        source.write_text("\n".join(sample.values()), encoding="utf-16")
        result = self.scan("--show-paths", source, code=1)
        for category, value in sample.items():
            self.assertIn(category, result)
            self.assertNotIn(value, result)
        self.assertIn("sensitive-filename", result)
        self.assertNotIn(marker, result)

    def test_dangerous_or_unreadable_payload(self):
        (self.work / "outputs").mkdir()
        (self.work / ".env").write_bytes(b"")
        (self.work / "image.bin").write_bytes(b"\x00\x02")
        (self.work / "large.bin").write_bytes(b"X" * (5 * 1024 * 1024 + 1))
        (self.work / "log.bin").write_bytes(b"\x80")
        result = self.scan(code=1)
        for tag in ["private-path", "review-private-directory", "review-binary", "review-size", "review-encoding-or-binary"]:
            self.assertIn(tag, result)
        self.assertNotIn("image.bin", result)
        self.assertIn("image.bin", self.scan("--show-paths", code=1))

    def test_bad_path_or_non_repo(self):
        self.assertNotIn("hidden-name", self.scan("hidden-name", code=2))
        self.assertNotIn(str(self.root), self.scan("--staged", code=2))
        self.scan("--invalid", code=2)

    def test_link_does_not_read_other_project(self):
        outside = self.root / "external"
        outside.mkdir()
        (outside / "other.cfg").write_text("token" + "=fake", encoding="utf-8")
        link = self.work / "indirect"
        if os.name == "nt":
            self.run_cmd("powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                         "New-Item -ItemType Junction -Path indirect -Target (Resolve-Path ../external) -ErrorAction Stop")
        else:
            link.symlink_to(outside, target_is_directory=True)
        result = self.scan(code=1)
        self.assertIn("review-link", result)
        self.assertNotIn("credential-field", result)
        self.scan(link, code=2)

    def test_index_bytes_not_worktree(self):
        self.run_cmd("git", "init", "-q")
        source = self.work / "fake name.md"
        source.write_text("password" + "=synthetic", encoding="utf-8")
        self.run_cmd("git", "add", "--", source.name)
        source.write_text("sanitized", encoding="utf-8")
        self.scan()
        result = self.scan("--staged", code=1)
        self.assertIn("credential-field", result)
        self.assertNotIn("synthetic", result)
        self.run_cmd("git", "add", "--", source.name)
        source.write_bytes(b"\x00")
        self.scan("--staged")
        self.scan(code=1)
        child = self.work / "child"
        child.mkdir()
        self.scan("--staged", child, code=2)

    def test_installed_hook_blocks_bad_index(self):
        self.run_cmd("git", "init", "-q")
        hook = self.work / ".githooks" / "pre-commit"
        hook.parent.mkdir()
        hook.write_bytes(HOOK.read_bytes().replace(b"\r\n", b"\n"))
        hook.chmod(0o755)
        local_scan = self.work / SCAN.relative_to(ROOT)
        local_scan.parent.mkdir(parents=True)
        shutil.copyfile(SCAN, local_scan)
        self.run_cmd("git", "config", "--local", "core.hooksPath", ".githooks")
        self.run_cmd("git", "add", ".")
        commit = ("git", "-c", "user.name=Test", "-c", "user.email=test.invalid", "commit", "-m", "fixture")
        self.run_cmd(*commit)
        (self.work / ".env").touch()
        self.run_cmd("git", "add", ".env")
        self.assertIn("private-path", self.run_cmd(*commit, code=1))


if __name__ == "__main__":
    unittest.main()
