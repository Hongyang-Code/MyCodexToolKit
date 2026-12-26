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
        kit.git(self.origin, "init")
        kit.git(self.origin, "symbolic-ref", "HEAD", "refs/heads/main")
        for filename in (*(v for k, v in kit.SOURCES.items() if k != kit.AGENTS), "skills/server-connect/SKILL.md",
                         "skills/server-connect/scripts/probe.py"):
            src = kit.ROOT / filename
            (self.origin / filename).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, self.origin / filename)
        kit.write(self.origin / kit.SOURCES[kit.AGENTS], b"# Test fixture only\n" + kit.LANGUAGE.encode())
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
        with self.assertRaisesRegex(ValueError, "覆盖规则"):
            self.install("--replace")
        (self.home / "AGENTS.override.md").unlink()
        with self.assertRaisesRegex(ValueError, "AGENTS.md"):
            self.install("--replace")
        self.install("--replace", "--append-agents")
        self.assertTrue((self.home / kit.AGENTS).read_bytes().startswith(b"unchanged"))
        kit.write(self.origin / kit.GUIDES[0], b"tampered")
        with self.assertRaisesRegex(ValueError, "损坏"):
            kit.deploy(self.home, self.origin, self.url)
        self.assertTrue((self.home / kit.AGENTS).read_bytes().startswith(b"unchanged"))
        self.assertFalse((self.home / "AGENTS.override.md").exists())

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

    def test_fresh_empty_or_language_uninstall(self):
        for index, old in enumerate([None, b"", b"\xef\xbb\xbf \n", kit.LANGUAGE.encode() + b"\r\n"]):
            home = self.base / str(index)
            with self.subTest(old=old), patch.dict(os.environ, CODEX_HOME=str(home)):
                if old is not None:
                    kit.write(home / kit.AGENTS, old)
                kit.write(home / "config.toml", b"# user config\n")
                kit.write(home / "skills/local/notes", b"custom")
                kit.write(home / "AGENTS.override.md", b" \n")
                original = kit.snapshot(home)
                self.install()
                self.assertEqual((home / kit.AGENTS).read_bytes().count(kit.LANGUAGE.encode()), 1)
                kit.main(["check"])
                kit.main(["status"])
                before = kit.snapshot(home)
                self.install()
                self.assertEqual(kit.snapshot(home), before)
                kit.main(["uninstall", "--preview"])
                self.assertEqual(kit.snapshot(home), before)
                kit.main(["uninstall"])
                self.assertEqual(kit.snapshot(home), original)
                self.assertEqual((home / "config.toml").read_bytes(), b"# user config\n")
                self.assertEqual((home / "skills/local/notes").read_bytes(), b"custom")
                self.assertEqual((home / "AGENTS.override.md").read_bytes(), b" \n")

    def test_personal_instructions_preserved_after_explicit_merge_and_update(self):
        personal = b"# My preferences\nKeep this text.\n"
        path = self.home / kit.AGENTS
        kit.write(path, personal)
        with self.assertRaisesRegex(ValueError, "AGENTS.md"):
            self.install()
        self.assertEqual(path.read_bytes(), personal)
        self.install("--append-agents")
        first = path.read_bytes()
        self.assertTrue(first.startswith(personal))
        self.install()
        self.assertEqual(first, path.read_bytes())
        kit.write(self.origin / kit.SOURCES[kit.AGENTS], b"# Updated fixture")
        self.release("v2")
        self.fresh("update", "--ref", "v2")
        self.assertEqual(path.read_bytes(), personal + kit.SEPARATOR + b"# Updated fixture")
        original = kit.snapshot(self.home)
        path.write_bytes(b"manual edit")
        self.fresh("uninstall", success=False)
        self.fresh("update", "--replace", success=False)
        self.assertEqual(path.read_bytes(), b"manual edit")
        path.write_bytes(original[kit.AGENTS])
        path.unlink()
        self.fresh("repair")
        self.assertEqual(kit.snapshot(self.home), original)
        self.fresh("uninstall")
        self.assertEqual(path.read_bytes(), personal)

    def test_invalid_record_cannot_delete_personal_instructions(self):
        path = self.home / kit.AGENTS
        kit.write(path, b"Local preferences")
        self.install("--append-agents")
        current = path.read_bytes()
        state = kit.installed(self.home)
        for version in ({**state, "baseline": None}, {**state, "appended": False}):
            kit.write(self.home / kit.STATE, kit.encoded(version))
            self.fresh("uninstall", success=False)
            self.fresh("check", success=False)
            self.assertEqual(path.read_bytes(), current)

    def test_migrate_legacy_and_preserve_custom_before_restore(self):
        # The legacy script and four guides were the only files in 1.0.x manifests.
        old = {key: b"legacy " + key.encode() for key in kit.LEGACY}
        for key, value in old.items():
            kit.write(self.home / key, value)
        kit.write(self.home / kit.STATE, kit.encoded({
            "version": "1.0.1", "repo": self.url, "sha256": kit.hashes(old)}))
        kit.write(self.home / kit.AGENTS, kit.LANGUAGE.encode())
        (self.home / kit.GUIDES[2]).unlink()
        before = kit.snapshot(self.home)
        self.install()
        new = kit.installed(self.home)
        self.assertEqual(new["version"], "v1")
        self.fresh("check")
        self.fresh("restore", new["baseline"])
        self.assertEqual(kit.snapshot(self.home), before)
        kit.write(self.home / kit.GUIDES[2], old[kit.GUIDES[2]])
        backup = sorted((self.home / "mycodextoolkit/backups").iterdir())[-1].name
        kit.write(self.home / kit.AGENTS, b"personal change")
        with self.assertRaisesRegex(ValueError, "AGENTS.md"):
            kit.main(["restore", backup])
        self.assertEqual((self.home / kit.AGENTS).read_bytes(), b"personal change")

    def test_git_url_spelling_migration_preserves_old_origin(self):
        url = "https://github.com/example/kit"
        kit.deploy(self.home, self.origin, url)
        kit.deploy(self.home, self.origin, url + ".git")
        self.assertEqual(kit.installed(self.home)["repo"], url)
        with self.assertRaisesRegex(ValueError, "来源"):
            kit.deploy(self.home, self.origin, url + "-other.git")

    def test_repair_pinned_release_and_missing_manager(self):
        self.install()
        original = kit.snapshot(self.home)
        kit.write(self.origin / kit.GUIDES[2], b"new")
        self.release("v2")
        target = self.home / kit.GUIDES[2]
        target.unlink()
        self.fresh("repair", "--preview")
        self.assertFalse(target.exists())
        self.fresh("repair")
        self.assertEqual(kit.snapshot(self.home), original)
        target.write_bytes(b"personal edits")
        self.fresh("repair", success=False)
        self.assertEqual(target.read_bytes(), b"personal edits")
        target.unlink()
        (self.home / kit.MANAGER).unlink()
        self.install("--ref", "v1")
        self.assertEqual(kit.snapshot(self.home), original)
        kit.write(self.home / "AGENTS.override.md", b"# mask")
        self.fresh("check", success=False)
        self.fresh("update", success=False)
        self.assertEqual(kit.snapshot(self.home), original)

    def test_crashed_writer_recover_and_refuse_external_changes(self):
        self.install()
        before = kit.snapshot(self.home)
        kit.write(self.origin / kit.GUIDES[0], b"new")
        self.release("v2")
        code = """from scripts import toolkit as t
import os
writer = t.write
def crash(path, data, **opts):
    writer(path, data, **opts)
    if path == t.config_home() / t.GUIDES[0]:
        os._exit(43)
t.write = crash
t.main(['update'])
"""
        run = subprocess.run([sys.executable, "-B", "-c", code], cwd=kit.ROOT,
                             env=os.environ.copy(), timeout=30)
        self.assertEqual(run.returncode, 43)
        self.fresh("check", success=False)
        target = self.home / kit.GUIDES[0]
        self.assertEqual(target.read_bytes(), b"new")
        target.write_bytes(b"other edit")
        self.fresh("recover", success=False)
        self.assertEqual(target.read_bytes(), b"other edit")
        target.write_bytes(b"new")
        self.fresh("recover")
        self.assertEqual(kit.snapshot(self.home), before)
        self.fresh("check")

    def test_profile_link_and_duplicate_keys_rejected(self):
        kit.write(self.home / kit.STATE, b'{"version": "1", "version":"2"}')
        with self.assertRaisesRegex(ValueError, "重复"):
            self.install()
        outside = self.base / "extra"
        outside.mkdir()
        link = self.base / "alias"
        if os.name == "nt":
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside)],
                           check=True, capture_output=True)
        else:
            link.symlink_to(outside, target_is_directory=True)
        with patch.dict(os.environ, CODEX_HOME=str(link / "profile")), self.assertRaisesRegex(ValueError, "链接"):
            self.install()
        self.assertFalse((outside / "profile").exists())

    def test_default_config_home_when_unset_or_empty(self):
        with patch.object(Path, "home", return_value=self.base), patch.dict(os.environ):
            os.environ.pop("CODEX_HOME", None)
            self.assertEqual(kit.config_home(), self.base / ".codex")
            os.environ["CODEX_HOME"] = ""
            self.assertEqual(kit.config_home(), self.base / ".codex")
            os.environ["CODEX_HOME"] = "relative"
            with self.assertRaisesRegex(ValueError, "绝对路径"):
                kit.config_home()

    def test_missing_template_cannot_be_installed(self):
        (self.origin / kit.SOURCES[kit.AGENTS]).unlink()
        with self.assertRaisesRegex(ValueError, "templates/AGENTS.md"):
            kit.deploy(self.home, self.origin, self.url)
        self.assertEqual(kit.snapshot(self.home), dict.fromkeys((*kit.FILES, kit.STATE)))

    def test_tag_cannot_be_substituted_with_branch_or_mislabeled_release(self):
        self.install()
        before = kit.snapshot(self.home)
        kit.git(self.origin, "branch", "v9.0.0")
        self.fresh("update", "--ref", "v9.0.0", success=False)
        kit.git(self.origin, "tag", "v9.0.1")
        self.fresh("update", "--ref", "v9.0.1", success=False)
        self.assertEqual(kit.snapshot(self.home), before)

    def test_project_rules_and_files_survive_deployment(self):
        project = self.base / "example"
        project.mkdir()
        kit.git(project, "init")
        contents = {"README.md": b"Project summary", "AGENTS.md": b"Local only",
                    "src/AGENTS.md": b"Source rules", "tools/AGENTS.md": b"Tool rules",
                    "src/train.py": b"# Data model fixture"}
        for name, data in contents.items():
            kit.write(project / name, data)
        exclude = project / ".git/info/exclude"
        previous = exclude.read_bytes()
        kit.write(self.home / kit.AGENTS, kit.LANGUAGE.encode())
        for action in (["install", "--repo", self.url], ["check"], ["uninstall"]):
            script = self.origin / "scripts/toolkit.py" if action[0] == "install" else self.home / kit.MANAGER
            subprocess.run([sys.executable, "-IB", script, *action], cwd=project, check=True,
                           capture_output=True, env=os.environ.copy(), timeout=45)
            self.assertEqual({f: (project / f).read_bytes() for f in contents}, contents)
            self.assertEqual(exclude.read_bytes(), previous)
            self.assertFalse((project / "CodexDir").exists())

    def test_old_complete_rules_require_local_review_without_echoing(self):
        import io
        from contextlib import redirect_stdout
        local = b"\n".join(f"## {i}. PrivateFixture{i}".encode() for i in range(1, 13))
        kit.write(self.home / kit.AGENTS, local)
        report = io.StringIO()
        with redirect_stdout(report):
            self.install("--preview")
            with self.assertRaisesRegex(ValueError, "AGENTS.md"):
                self.install()
        self.assertNotIn("PrivateFixture", report.getvalue())
        self.assertIn("本地第", report.getvalue())
        self.assertEqual((self.home / kit.AGENTS).read_bytes(), local)
        self.assertFalse((self.home / kit.STATE).exists())

    def test_initial_clone_pinned_and_existing_project_not_retargeted(self):
        self.install()
        initial = kit.head(self.origin)
        kit.write(self.origin / kit.GUIDES[0], b"v2")
        self.release("v2")
        project = self.base / "pin"
        project.mkdir()
        kit.git(project, "init")
        self.fresh("project", str(project), "--exclude")
        self.assertEqual(kit.head(project / kit.PROJECT), initial)
        self.fresh("update", "--ref", "v2")
        self.fresh("project", str(project), "--read-only")
        self.fresh("project", str(project), "--exclude")
        self.assertEqual(kit.head(project / kit.PROJECT), initial)
        self.fresh("project", str(project), "--update", "--ref", "v2")
        self.assertEqual(kit.head(project / kit.PROJECT), kit.head(self.origin))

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
