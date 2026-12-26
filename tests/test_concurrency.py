"""Launch independent installed managers against one real, local Git remote."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from scripts import toolkit as kit


class ParallelProjects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="kit race ")
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name).resolve()
        home = cls.base / "home"
        cls.manager = home / kit.MANAGER
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(CODEX_HOME=str(home), GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="file")
        sandbox = patch.object(os, "environ", env)
        sandbox.start()
        cls.addClassCleanup(sandbox.stop)

        source = cls.base / "source"
        for name in (*(v for k, v in kit.SOURCES.items() if k != kit.AGENTS), "skills/server-connect/SKILL.md"):
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(kit.ROOT / name, source / name)
        kit.write(source / kit.SOURCES[kit.AGENTS], b"# Test fixture only\n" + kit.LANGUAGE.encode())
        kit.git(source, "init")
        kit.git(source, "symbolic-ref", "HEAD", "refs/heads/main")
        kit.write(source / "skills/index.json", kit.skill_index(source))
        kit.write(source / "release.json", kit.encoded({
            "version": "v1", "sha256": kit.hashes(kit.manifest(source))}))
        kit.git(source, "add", ".")
        kit.git(source, "-c", "user.name=Test", "-c", "user.email=test.invalid",
                "commit", "-m", "fixture")
        kit.git(source, "tag", "v1")
        kit.main(["install", "--repo", str(source)])
        cls.source = source
        cls.commit = kit.head(source)

    def run_parallel(self, commands, **environment):
        # Synchronize only the launch. A barrier inside a locked section would deadlock.
        start = threading.Barrier(len(commands), timeout=10)

        def worker(command):
            start.wait()
            return subprocess.run([sys.executable, "-X", "utf8", *command], cwd=self.base,
                                  env=dict(os.environ, **environment), capture_output=True, timeout=90)

        with ThreadPoolExecutor(max_workers=len(commands)) as workers:
            results = list(workers.map(worker, commands))
        for result in results:
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        return results

    def initialize(self, roots):
        for result in self.run_parallel([(self.manager, "project", root, "--exclude", "--ref", "v1")
                                         for root in roots]):
            self.assertIn(self.commit.encode(), result.stdout)

    def test_parallel_global_install_update_and_project_update(self):
        home = self.base / "second home"
        manager = home / kit.MANAGER
        self.run_parallel([(self.source / "scripts/toolkit.py", "install", "--repo", self.source)] * 3,
                          CODEX_HOME=str(home))
        self.run_parallel([(manager, "update", "--ref", "v1")] * 2, CODEX_HOME=str(home))
        self.assertFalse(kit.changes(kit.snapshot(home), kit.installed(home)))
        self.assertFalse((home / "mycodextoolkit/backups").exists())
        root = self.base / "plain"
        root.mkdir()
        self.initialize([root, root])
        self.run_parallel([(manager, "project", root, "--update", "--ref", "v1")] * 2,
                          CODEX_HOME=str(home))
        self.assertEqual(kit.head(root / kit.PROJECT), self.commit)
        kit.git(root, "init")
        kit.project(root, str(self.source), exclude=True)
        kit.git(root, "add", ".")
        self.assertEqual(kit.git(root, "ls-files"), "")

    def test_common_lock_timeout_then_abrupt_exit(self):
        root = self.base / "interrupted"
        root.mkdir()
        kit.git(root, "init")
        path = root / ".git/info/exclude"
        path.write_bytes(b"# preserve me")
        lock = root / ".git/mycodextoolkit/exclude.lock"
        script = """from scripts import toolkit
from pathlib import Path
import sys
with toolkit.locked(Path(sys.argv[1])):
    print('ready', flush=True)
    sys.stdin.read()
"""
        with subprocess.Popen([sys.executable, "-B", "-c", script, str(lock)], cwd=kit.ROOT,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as owner:
            try:
                self.assertEqual(owner.stdout.readline().strip(), b"ready")
                acquire = kit.locked
                def short_wait(path, **kwargs):
                    return acquire(path, **dict(kwargs, timeout=0.15))
                with patch.object(kit, "locked", short_wait), self.assertRaises(TimeoutError):
                    kit.protect(root, True)
                self.assertEqual(path.read_bytes(), b"# preserve me")
            finally:
                owner.kill()
                owner.wait(timeout=10)
        kit.protect(root, True)
        self.assertEqual(path.read_bytes(), b"# preserve me\n/CodexDir/MyCodexToolKit/\n")

    def exercise(self, names):
        parent = self.base / self._testMethodName
        parent.mkdir()
        kit.git(parent, "init")
        exclude = parent / ".git/info/exclude"
        original = b"# user settings\r\n/local-only.txt"  # intentionally no final newline
        exclude.write_bytes(original)
        (parent / "local-only.txt").write_bytes(b"ignored")
        (parent / "work.txt").write_bytes(b"staged")
        kit.git(parent, "add", "work.txt")
        (parent / "work.txt").write_bytes(b"editing")
        staged = kit.git(parent, "ls-files", "--stage")
        roots = [parent / name for name in names]
        for root in set(roots):
            root.mkdir(parents=True)

        self.initialize(roots)
        rules = exclude.read_bytes()
        self.assertTrue(rules.startswith(original))
        self.assertEqual(rules.count(kit.PROJECT.encode()), len(set(roots)))
        self.assertEqual(kit.git(parent, "ls-files", "--stage"), staged)
        self.assertEqual((parent / "work.txt").read_bytes(), b"editing")

        expected = {"work.txt"}
        for root in set(roots):
            self.assertEqual(kit.head(root / kit.PROJECT), self.commit)
            note = root / "CodexDir/note.txt"
            note.write_bytes(b"visible")
            expected.add(note.relative_to(parent).as_posix())
        kit.git(parent, "add", ".")
        # Match every index entry, including any accidental gitlinks or lock files.
        entries = kit.git(parent, "ls-files", "-z").rstrip("\0").split("\0")
        self.assertEqual(set(entries), expected)
        self.initialize(roots)
        self.assertEqual(exclude.read_bytes(), rules)

    def test_parallel_first_use_of_one_project(self):
        self.exercise(["同一项目"] * 3)

    def test_parallel_first_use_of_siblings(self):
        names = ["普通子项目", "nested/中文 [1]", "! # 项目 $", "#tag [abc]"]
        if os.name != "nt":
            names.append("literal * ?")
        self.exercise(names)


if __name__ == "__main__":
    unittest.main()
