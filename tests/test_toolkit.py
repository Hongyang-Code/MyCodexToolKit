"""Real, isolated Git remotes. Never read the user's Codex settings."""
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import toolkit as kit


class Installation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="kit test ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.home = self.base / "profile"
        self.origin = self.base / "source"
        self.origin.mkdir()
        self.url = str(self.origin)
        # Avoid round-tripping empty Windows environment values via os.putenv.
        env = patch.object(os, "environ", dict(os.environ, CODEX_HOME=str(self.home),
                           GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_COUNT="0",
                           GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="file"))
        env.start()
        self.addCleanup(env.stop)
        kit.git(self.origin, "init", "-b", "main")
        for filename in (*kit.GUIDES, "scripts/toolkit.py", "skills/server-connect/SKILL.md",
                         "skills/server-connect/scripts/probe.py"):
            src = kit.ROOT / filename
            (self.origin / filename).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, self.origin / filename)
        self.release("v1")

    def release(self, version):
        kit.write(self.origin / "skills/index.json", kit.skill_index(self.origin))
        kit.write(self.origin / "release.json", kit.encoded({
            "version": version, "sha256": kit.hashes(kit.manifest(self.origin))}))
        kit.git(self.origin, "add", ".")
        kit.git(self.origin, "-c", "user.name=Test", "-c", "user.email=test.invalid",
                "commit", "-m", version)
        kit.git(self.origin, "tag", version)

    def install(self, *args):
        kit.main(["install", "--repo", self.url, *args])

    def fresh(self, *args, success=True):
        result = subprocess.run([sys.executable, "-X", "utf8", str(self.home / kit.MANAGER), *args],
                                cwd=self.base, env=os.environ.copy(), capture_output=True, timeout=40)
        self.assertEqual(result.returncode == 0, success, result.stderr.decode(errors="replace"))
        return result.stdout

    def test_preview_empty_home_then_install_twice(self):
        self.install("--preview")
        self.assertFalse(self.home.exists())
        self.install()
        self.fresh("check")
        self.assertEqual({p.name for p in (self.home / "guides").iterdir()},
                         {Path(n).name for n in kit.GUIDES})
        stamps = {n: (self.home / n).stat().st_mtime_ns for n in (*kit.FILES, kit.STATE)}
        self.fresh("install", "--repo", self.url)
        self.assertEqual(stamps, {n: (self.home / n).stat().st_mtime_ns for n in stamps})
        self.assertFalse((self.home / "mycodextoolkit/backups").exists())

    def test_install_from_existing_checkout_cross_platform_url(self):
        kit.git(self.base, "clone", "--quiet", "--", self.origin.as_posix(), "checkout")
        script = self.base / "checkout/scripts/toolkit.py"
        result = subprocess.run([sys.executable, script, "install"], cwd=self.base,
                                env=os.environ.copy(), capture_output=True, timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(kit.installed(self.home)["repo"], self.url)
        self.fresh("check")

    def test_custom_files_not_overwritten_and_damaged_release_refused(self):
        target = self.home / kit.GUIDES[0]
        kit.write(target, b"custom")
        kit.write(self.home / "AGENTS.md", b"unchanged")
        kit.write(self.home / "AGENTS.override.md", b"unchanged")
        with self.assertRaisesRegex(ValueError, "保留本地"):
            self.install()
        self.assertEqual(target.read_bytes(), b"custom")
        self.install("--replace")
        kit.write(self.origin / kit.GUIDES[0], b"tampered")
        with self.assertRaisesRegex(ValueError, "损坏"):
            kit.deploy(self.home, self.origin, self.url)
        for filename in ["AGENTS.md", "AGENTS.override.md"]:
            self.assertEqual((self.home / filename).read_bytes(), b"unchanged")

    def test_update_conflict_missing_repair_restore(self):
        self.install()
        target = self.home / kit.GUIDES[0]
        original = kit.snapshot(self.home)
        kit.write(self.origin / kit.GUIDES[0], b"second")
        self.release("v2")
        self.fresh("update", "--preview")
        self.assertEqual(original, kit.snapshot(self.home))
        self.fresh("update", "--ref", "v2")
        self.assertEqual(target.read_bytes(), b"second")
        tag = next((self.home / "mycodextoolkit/backups").iterdir()).name
        self.fresh("restore", tag)
        self.assertEqual(original, kit.snapshot(self.home))
        target.unlink()
        self.fresh("check", success=False)
        self.fresh("update", "--ref", "v1")
        self.assertEqual(original, kit.snapshot(self.home))
        kit.write(target, b"mine")
        self.fresh("update", success=False)
        self.assertEqual(target.read_bytes(), b"mine")
        self.fresh("update", "--replace")
        self.assertTrue(any(p.read_bytes() == b"mine" for p in
                            (self.home / "mycodextoolkit/backups").glob("*/guides/project.md")))

    def test_partial_write_failure_rolls_back(self):
        self.install()
        before = kit.snapshot(self.home)
        for name in kit.GUIDES[:2]:
            kit.write(self.origin / name, b"new")
        self.release("v2")
        writer = kit.write

        def denied(path, data, **kwargs):
            if path == self.home / kit.GUIDES[1] and data == b"new":
                raise PermissionError("simulated")
            writer(path, data, **kwargs)

        with patch.object(kit, "write", denied), self.assertRaises(PermissionError):
            kit.deploy(self.home, self.origin, self.url)
        self.assertEqual(kit.snapshot(self.home), before)

    def test_rollback_preserves_intervening_edits(self):
        self.install()
        before = kit.snapshot(self.home)
        first, second, third = kit.GUIDES[:3]
        new = dict(before, **{name: b"new" for name in (first, second, third)})
        writer = kit.write

        def edit_during_install(path, value, **kwargs):
            if path == self.home / third:
                (self.home / first).write_bytes(b"edited after replacement")
                path.write_bytes(b"edited before replacement")
            writer(path, value, **kwargs)

        with patch.object(kit, "write", edit_during_install), self.assertRaisesRegex(ValueError, "变化"):
            kit.apply(self.home, before, new)
        self.assertEqual((self.home / first).read_bytes(), b"edited after replacement")
        self.assertEqual((self.home / second).read_bytes(), before[second])
        self.assertEqual((self.home / third).read_bytes(), b"edited before replacement")

    def test_exclude_failure_does_not_undo_other_rules(self):
        parent = self.base / "parent"
        one, two = parent / "one", parent / "two"
        one.mkdir(parents=True)
        two.mkdir()
        kit.git(parent, "init")
        path = parent / ".git/info/exclude"
        path.write_bytes(b"# mine\r\n")
        kit.protect(one, True)
        before = path.read_bytes()
        self.assertTrue(before.endswith(b"/one/CodexDir/MyCodexToolKit/\r\n"))
        with patch.object(kit, "check_ignore", side_effect=[False, False]), \
                self.assertRaisesRegex(ValueError, "未生效"):
            kit.protect(two, True)
        self.assertEqual(path.read_bytes(), before)

        writer = kit.write

        def failed_after_replace(p, data, **kwargs):
            writer(p, data, **kwargs)
            if data != before:
                raise OSError("simulated verification error")

        with patch.object(kit, "write", failed_after_replace), self.assertRaises(OSError):
            kit.protect(two, True)
        self.assertEqual(path.read_bytes(), before)

        def edit_before_verification(repo, rel):
            if path.read_bytes() != before:
                path.write_bytes(before + b"/external-edit\n")
                raise OSError("simulated concurrent edit")
            return False

        with patch.object(kit, "check_ignore", edit_before_verification), self.assertRaises(OSError):
            kit.protect(two, True)
        self.assertEqual(path.read_bytes(), before + b"/external-edit\n")
        kit.protect(two, True)
        self.assertTrue(path.read_bytes().startswith(before + b"/external-edit\n"))

    def test_exclude_conflict_no_duplicate_or_clone(self):
        root = self.base / "project"
        root.mkdir()
        kit.git(root, "init")
        path = root / ".git/info/exclude"
        rule = b"/CodexDir/MyCodexToolKit/\n"
        path.write_bytes(rule)
        (root / ".gitignore").write_bytes(b"!" + rule)
        with self.assertRaisesRegex(ValueError, "未生效"):
            kit.project(root, self.url, exclude=True)
        self.assertEqual(path.read_bytes(), rule)
        self.assertFalse((root / "CodexDir").exists())

    def test_concurrent_identical_edit_is_not_rolled_back(self):
        root = self.base / "project"
        root.mkdir()
        kit.git(root, "init")
        path = root / ".git/info/exclude"
        path.write_bytes(b"# original\n")
        writer = kit.write

        def other_writer_first(p, data, **kwargs):
            p.write_bytes(data)
            writer(p, data, **kwargs)

        with patch.object(kit, "write", other_writer_first), self.assertRaisesRegex(ValueError, "变化"):
            kit.protect(root, True)
        self.assertEqual(path.read_bytes(), b"# original\n/CodexDir/MyCodexToolKit/\n")

    def test_user_removes_exclusion_during_download(self):
        root = self.base / "project"
        root.mkdir()
        kit.git(root, "init")
        path = root / ".git/info/exclude"
        clone = kit.clone

        def changed(*args):
            repo = clone(*args)
            path.write_bytes(b"# changed during clone")
            return repo

        with patch.object(kit, "clone", changed), self.assertRaisesRegex(ValueError, "排除"):
            kit.project(root, self.url, exclude=True)
        self.assertFalse((root / kit.PROJECT).exists())
        self.assertEqual(path.read_bytes(), b"# changed during clone")

    def test_failed_clone_in_git_metadata_is_not_staged(self):
        root, meta = self.base / "project", self.base / "metadata"
        root.mkdir()
        kit.git(root, "init", "--separate-git-dir", str(meta))

        def fail(directory, *args):
            self.assertIn(meta, directory.parents)
            (directory / "leftover").write_bytes(b"partial")
            kit.git(root, "add", ".")
            self.assertEqual(kit.git(root, "ls-files"), "")
            raise OSError("simulated interrupted download")

        with patch.object(kit, "clone", fail), self.assertRaises(OSError):
            kit.project(root, self.url, exclude=True)
        self.assertFalse((root / kit.PROJECT).exists())
        self.assertTrue((meta / "mycodextoolkit/exclude.lock").is_file())
        kit.project(root, self.url, exclude=True)
        kit.git(root, "add", ".")
        self.assertEqual(kit.git(root, "ls-files"), "")

    def test_network_disabled_and_precise_origin(self):
        self.install()
        original = kit.snapshot(self.home)
        self.fresh("install", "--repo", self.url, "--ref", "--help", success=False)
        with self.assertRaises(ValueError):
            kit.main(["install", "--repo", "https://github.com/example/kit"])
        self.assertEqual(kit.snapshot(self.home), original)
        with self.assertRaises(ValueError):
            kit.source_url("https://account" + "@" + "example.invalid/kit")
        with self.assertRaises(ValueError):
            kit.main(["restore", "../../outside"])

    def test_damaged_state_restored_from_verified_backup(self):
        self.install()
        before = kit.snapshot(self.home)
        kit.write(self.origin / kit.GUIDES[1], b"new")
        self.release("v2")
        kit.main(["update"])
        backup = next((self.home / "mycodextoolkit/backups").iterdir())
        kit.write(self.home / kit.STATE, b"{")
        self.fresh("restore", backup.name, "--replace")
        self.assertEqual(before, kit.snapshot(self.home))
        kit.write(backup / kit.GUIDES[0], b"oops")
        self.fresh("restore", backup.name, "--replace", success=False)
        self.assertEqual(before, kit.snapshot(self.home))

    def test_sibling_projects_and_ignored_local_file(self):
        self.install()
        with tempfile.TemporaryDirectory(dir=self.base) as directory:
            a, b = Path(directory), self.base / "independent"
            b.mkdir()
            kit.git(a, "init")
            for root in (a, b):
                kit.project(root, self.url, exclude=True)
            local_a, local_b = a / kit.PROJECT, b / kit.PROJECT
            original = kit.head(local_b)
            kit.write(self.origin / "note", b"second")
            self.release("v2")
            kit.project(a, self.url, update=True)
            self.assertNotEqual(kit.head(local_a), original)
            self.assertEqual(kit.head(local_b), original)
            kit.write(local_a / ".git/info/exclude", b"/local.txt\n")
            kit.write(local_a / "local.txt", b"must survive")
            kit.write(self.origin / "local.txt", b"upstream")
            self.release("v3")
            with self.assertRaises(ValueError):
                kit.project(a, self.url, update=True)
            self.assertEqual((local_a / "local.txt").read_bytes(), b"must survive")
            with self.assertRaisesRegex(ValueError, "嵌套"):
                kit.project(local_a / "skills", self.url, exclude=True)
        self.assertFalse(a.exists())
        self.fresh("project", str(b), "--read-only")
        self.assertEqual(kit.head(local_b), original)
        self.fresh("check")

    def test_blank_non_git_project_and_offline_reuse(self):
        self.install()
        project_dir = tempfile.TemporaryDirectory(dir=self.base, prefix="空白项目")
        self.addCleanup(project_dir.cleanup)
        root = Path(project_dir.name)
        self.fresh("project", str(root), "--read-only", success=False)
        self.assertEqual(list(root.iterdir()), [])
        self.fresh("project", str(root), "--skill", "server-connect")
        checkout = root / kit.PROJECT
        old = kit.head(checkout)
        self.origin.rename(self.base / "offline")
        self.fresh("project", str(root), "--read-only", "--skill", "server-connect")
        self.fresh("update", success=False)
        self.assertEqual(kit.head(checkout), old)
        probe = checkout / "skills/server-connect/scripts/probe.py"
        self.assertIsInstance(json.loads(subprocess.check_output([sys.executable, probe], cwd=root)), dict)
        project_dir.cleanup()
        self.assertFalse(root.exists())
        self.fresh("check")

    def test_nested_projects_independent_versions_and_parent_index(self):
        self.install()
        root = self.base / "project"
        sub = root / "child [1]"
        sub.mkdir(parents=True)
        kit.git(root, "init")
        kit.write(root / "work", b"staged")
        kit.git(root, "add", "work")
        kit.write(root / "work", b"modified")
        before = kit.git(root, "diff"), kit.git(root, "diff", "--cached")
        with self.assertRaisesRegex(ValueError, "排除"):
            kit.project(root, self.url)
        for p in [root, sub]:
            kit.project(p, self.url, exclude=True, ref="v1")
            self.assertTrue(kit.check_ignore(root, (p / kit.PROJECT).relative_to(root).as_posix()))
            self.assertFalse(kit.check_ignore(root, (p / "CodexDir/docs").relative_to(root).as_posix()))
        self.assertEqual(before, (kit.git(root, "diff"), kit.git(root, "diff", "--cached")))
        self.assertEqual(kit.git(root, "status", "--porcelain"), "AM work")
        v1 = kit.head(sub / kit.PROJECT)
        kit.write(self.origin / kit.GUIDES[0], b"v2")
        self.release("v2")
        kit.project(root, self.url, update=True, ref="v2")
        self.assertEqual(kit.head(root / kit.PROJECT), kit.head(self.origin))
        self.assertEqual(kit.head(sub / kit.PROJECT), v1)
        self.assertEqual(kit.installed(self.home)["version"], "v1")
        kit.write(sub / kit.PROJECT / "mine", b"keep")
        with self.assertRaisesRegex(ValueError, "本地"):
            kit.project(sub, self.url, update=True)
        self.assertEqual((sub / kit.PROJECT / "mine").read_bytes(), b"keep")

    def test_wrong_path_tracked_wrong_origin_and_invalid_name(self):
        root = self.base / "project"
        with self.assertRaises(ValueError):
            kit.project(root, self.url)
        root.mkdir()
        with self.assertRaises(ValueError):
            kit.project(root, self.url, name="../bad")
        self.assertFalse((root / "CodexDir").exists())
        kit.project(root, self.url)
        with self.assertRaisesRegex(ValueError, "来源"):
            kit.project(root, str(self.home))
        kit.git(root, "init")
        kit.git(root, "add", kit.PROJECT)
        staged = kit.git(root, "ls-files", "--stage")
        with self.assertRaisesRegex(ValueError, "跟踪"):
            kit.project(root, self.url, exclude=True)
        self.assertEqual(kit.git(root, "ls-files", "--stage"), staged)

    def test_malformed_config_and_links(self):
        kit.write(self.home / kit.STATE, b"{")
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual((self.home / kit.STATE).read_bytes(), b"{")
        project = self.base / "linked"
        project.mkdir()
        link = project / "CodexDir"
        if os.name == "nt":
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(self.home)],
                           check=True, capture_output=True)
        else:
            link.symlink_to(self.home, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "链接"):
            kit.project(project, self.url)
        self.assertEqual(list((self.home / "mycodextoolkit").iterdir()), [self.home / kit.STATE])


if __name__ == "__main__":
    unittest.main()
