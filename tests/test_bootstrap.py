"""Run the published commands against disposable local Git repositories."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from scripts import toolkit as kit


ROOT = Path(__file__).resolve().parents[1]
URL = "https://github.com/Hongyang-Code/MyCodexToolKit"
DOC = (ROOT / "docs/install.md").read_text(encoding="utf-8")
COMMANDS = dict(re.findall(r"```(powershell|bash)\n([^\n]+)\n```", DOC))
TAG = "v" + kit.VERSION
SHELL = "powershell" if os.name == "nt" else "bash"
SCRIPT = b"""import os, sys
from pathlib import Path
assert sys.flags.isolated
if sys.argv[1:] == ['install', '--preview']:
    sys.exit(int(os.environ.get('PREVIEW_EXIT', '0')))
if sys.argv[1:] == ['check']:
    assert (Path(os.environ['CODEX_HOME']) / 'marker').is_file()
    sys.exit(int(os.environ.get('CHECK_EXIT', '0')))
assert sys.argv[1:] == ['install']
assert Path.cwd() == Path(__file__).resolve().parents[1]
home = Path(os.environ['CODEX_HOME'])
home.mkdir(parents=True, exist_ok=True)
(home/'marker').write_text('install')
sys.exit(int(os.environ.get('INSTALL_EXIT', '0')))
"""


class Bootstrap(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="kit bootstrap ")
        self.addCleanup(work.cleanup)
        self.base = Path(work.name).resolve()
        self.origin = self.base / "upstream kit"
        self.loader = self.origin / TAG / "scripts/bootstrap.py"
        self.loader.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / "scripts/bootstrap.py", self.loader)
        self.home = self.base / "test home"
        self.temp = self.base / "tmp"
        self.temp.mkdir()
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("GIT_") and k not in ("BASH_ENV", "ENV")}
        self.env.update(HOME=str(self.base), USERPROFILE=str(self.base),
                        TEMP=str(self.temp), TMP=str(self.temp), TMPDIR=str(self.temp),
                        CODEX_HOME=str(self.home), GIT_ALLOW_PROTOCOL="file",
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.git("init", "-q")
        self.script = self.origin / "scripts/toolkit.py"
        self.script.parent.mkdir()
        self.script.write_bytes(SCRIPT)
        (self.origin / ".gitattributes").write_text("* text=auto eol=lf\n")
        self.manifest = {"version": TAG[1:],
                         "sha256": {"mycodextoolkit/toolkit.py": sha256(SCRIPT).hexdigest()}}

    def git(self, *args):
        subprocess.run(["git", *args], env=self.env, cwd=self.origin, check=True,
                       capture_output=True, timeout=20)

    def publish(self, *, tag=True):
        (self.origin / "release.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        self.git("add", ".")
        self.git("-c", "user.name=Test", "-c", "user.email=test.invalid", "commit", "-qm", "test")
        self.git("tag" if tag else "branch", TAG)

    def launch(self, *, shell=SHELL, source=None, **env):
        # Change only the public URL, never the command itself. Disallow network protocols too.
        command = COMMANDS[shell].replace(URL, (source or self.origin).as_uri())
        if shell == "bash":
            args = [shutil.which("bash"), "--noprofile", "--norc", "-c", command]
        else:
            args = [shutil.which("pwsh") or shutil.which("powershell"),
                    "-NoProfile", "-NonInteractive", "-Command", command]
        result = subprocess.run(args, cwd=self.base, env={**self.env, **env}, capture_output=True,
                                timeout=45)
        self.assertEqual(list(self.temp.glob("codex-kit-*")), [])
        return result

    def test_both_commands_use_same_pinned_payload(self):
        self.assertEqual(set(COMMANDS), {"bash", "powershell"})
        payloads = set()
        for command in COMMANDS.values():
            self.assertEqual(command.count(f"{URL} {TAG}"), 1)
            self.assertNotIn("--replace", command)
            self.assertIn(sha256(self.loader.read_bytes()).hexdigest(), command)
            payloads.add(re.search(r'-c "([^"]+)" ', command)[1])
        self.assertEqual(len(payloads), 1)
        compile(payloads.pop(), "<bootstrap>", "exec")

    def test_copy_paste(self):
        self.publish()
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / "marker").read_text(), "install")

    def test_official_template_and_installer(self):
        for name, relative in kit.SOURCES.items():
            target = self.origin / relative
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / relative, target)
        self.manifest = json.loads((ROOT / "release.json").read_bytes())
        self.assertEqual(self.manifest["sha256"], kit.hashes(kit.manifest(self.origin)))
        self.publish()
        result = self.launch(GIT_DIR=str(self.base / "other.git"), GIT_WORK_TREE=str(self.base))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(kit.installed(self.home)["version"], kit.VERSION)
        self.assertEqual((self.home / kit.AGENTS).read_bytes(), (ROOT / kit.SOURCES[kit.AGENTS]).read_bytes())
        check = subprocess.run([sys.executable, "-IB", "-X", "utf8", str(self.home / kit.MANAGER), "check"],
                               env=self.env, cwd=self.base, capture_output=True, timeout=20)
        self.assertEqual(check.returncode, 0, check.stderr.decode(errors="replace"))
        self.assertFalse((self.base / "CodexDir").exists())
        self.assertFalse((self.base / "other.git").exists())

    @unittest.skipUnless(os.name != "nt" and shutil.which("pwsh"), "PowerShell Core not available")
    def test_powershell_on_posix(self):
        self.publish()
        result = self.launch(shell="powershell")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.home / "marker").is_file())

    def test_missing_dependencies(self):
        path = self.base / "commands"
        path.mkdir()
        result = self.launch(PATH=str(path))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"Python", result.stderr)
        if SHELL == "bash":
            (path / "python3").symlink_to(sys.executable)
            result = self.launch(PATH=str(path))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"Git", result.stderr)
        self.assertFalse(self.home.exists())

    def test_entry_checksum_before_execution(self):
        self.loader.write_bytes(b"from pathlib import Path\nPath('executed').touch()\n")
        self.assertNotEqual(self.launch().returncode, 0)
        self.assertFalse((self.base / "executed").exists())
        self.assertFalse(self.home.exists())

    def test_unavailable_source(self):
        self.assertNotEqual(self.launch(source=self.base / "offline").returncode, 0)
        self.assertFalse(self.home.exists())

    def test_source_rewrite(self):
        self.publish()
        renamed = self.base / "rewritten"
        shutil.copytree(self.origin / TAG, renamed / TAG)
        rules = self.base / "gitconfig"
        self.git("config", "--file", str(rules), f"url.{self.origin.as_posix()}.insteadOf",
                 renamed.as_posix())
        result = self.launch(source=renamed, GIT_CONFIG_GLOBAL=str(rules))
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.home.exists())

    def test_branch_does_not_substitute_for_tag(self):
        self.publish(tag=False)
        self.assertNotEqual(self.launch().returncode, 0)
        self.assertFalse(self.home.exists())

    def test_bad_manifest_version(self):
        self.manifest["version"] = "0.0.1"
        self.publish()
        self.assertNotEqual(self.launch().returncode, 0)
        self.assertFalse(self.home.exists())

    def test_corrupt_script_is_not_executed(self):
        self.script.write_bytes(SCRIPT + b"\n")
        self.publish()
        self.assertNotEqual(self.launch().returncode, 0)
        self.assertFalse(self.home.exists())

    def test_preview_failure_stops_before_installation(self):
        self.publish()
        self.assertNotEqual(self.launch(PREVIEW_EXIT="1").returncode, 0)
        self.assertFalse(self.home.exists())

    def test_check_failure_propagates(self):
        self.publish()
        self.assertNotEqual(self.launch(CHECK_EXIT="1").returncode, 0)

    def test_installer_error_propagates(self):
        self.publish()
        self.assertNotEqual(self.launch(INSTALL_EXIT="1").returncode, 0)
        self.assertTrue((self.home / "marker").is_file())


if __name__ == "__main__":
    unittest.main()
