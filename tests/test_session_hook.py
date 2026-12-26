"""Isolated registration and SessionStart protocol tests. No Codex client or model required."""
import json
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import session_hook as hook, toolkit as kit


class SessionHook(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="session hook ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.project = self.base / "sample"
        self.project.mkdir()
        (self.project / ".git").mkdir()
        self.home = self.base / "本地 配置"
        self.path = self.home / "hooks.json"
        self.script = self.home / hook.SCRIPT
        profile = patch.dict(os.environ, {"CODEX_HOME": str(self.home)})
        profile.start()
        self.addCleanup(profile.stop)
        origin = self.base / "release"
        for name, rel in kit.SOURCES.items():
            data = b"fixture only" if name == kit.AGENTS else (kit.ROOT / rel).read_bytes()
            kit.write(origin / rel, data)
        kit.write(origin / "release.json", kit.encoded({
            "version": kit.VERSION, "sha256": kit.hashes(kit.manifest(origin))}))
        kit.deploy(self.home, origin, str(origin))

    def run_event(self, source="startup", event=hook.EVENT, *, cwd=None, shell=False):
        data = json.dumps({"hook_event_name": event, "source": source, "cwd": "ignored"})
        if shell:
            args = json.loads(self.path.read_bytes())["hooks"][hook.EVENT][0]["hooks"][0]["command"]
        else:
            args = [sys.executable, "-IBS", self.script, hook.FLAG]
        result = subprocess.run(args, cwd=cwd or self.project, input=data.encode(), timeout=5,
                                shell=shell, capture_output=True, check=True)
        self.assertFalse(result.stderr)
        if not result.stdout:
            return None
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], hook.EVENT)
        return output["additionalContext"]

    def test_announcement_is_conditional_and_stateless(self):
        self.assertIn("只读也主动问", self.run_event())
        for phrase in ("不阻塞", "无人值守", "不继承", "未见项目配置", "不追问", "不代选"):
            self.assertIn(phrase, self.run_event("clear"))
        for source in ("compact", "fork", "resume", "other"):
            self.assertIsNone(self.run_event(source))
        self.assertIsNone(self.run_event(event="UserPromptSubmit"))
        self.assertEqual([p.name for p in self.project.iterdir()], [".git"])
        self.assertFalse(self.path.exists())

    def test_candidate_never_supplies_instructions_or_automatic_choices(self):
        child = self.project / "child"
        child.mkdir()
        ctx = self.project / "CodexDir/.project-context.json"
        ctx.parent.mkdir()
        for body in (b'{"status":"enabled"}', b'{"status":"declined"}', b"bad JSON"):
            ctx.write_bytes(body)
            note = self.run_event(cwd=child)
            self.assertIn("候选", note)
            self.assertNotIn(body.decode(), note)
            self.assertEqual(ctx.read_bytes(), body)
        (child / ".git").touch()
        self.assertIn("未见", self.run_event(cwd=child))

    def test_symlinks_and_project_code_are_not_used(self):
        try:
            (self.project / "CodexDir").symlink_to(self.home, target_is_directory=True)
            self.path.symlink_to(self.project / "unrelated")
        except OSError:
            self.skipTest("symlink creation unavailable")
        self.assertIn("未完成", self.run_event())
        with self.assertRaises(ValueError):
            hook.manage(kit, "enable")
        self.assertFalse((self.project / "unrelated").exists())

    def test_idempotence_status_and_generated_command(self):
        hook.manage(kit, "status")
        self.assertFalse(self.path.exists())
        hook.manage(kit, "enable")
        before = self.path.stat().st_mtime_ns
        hook.manage(kit, "enable")
        self.assertEqual(before, self.path.stat().st_mtime_ns)
        groups = json.loads(self.path.read_bytes())["hooks"][hook.EVENT]
        self.assertEqual(groups, [hook.definition(self.script)])
        (self.project / "json.py").write_text("raise RuntimeError")
        if os.name != "nt":
            self.assertIn("未见", self.run_event(shell=True))
        for action in ("status", "disable", "disable"):
            result = subprocess.run([sys.executable, "-IB", self.script, action], cwd=self.project,
                                    timeout=5, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertFalse(self.path.exists())

    def test_redirected_non_utf8_output_does_not_fail_after_registration(self):
        # Reproduce redirected Windows pipes without changing this test process.
        code = ("import runpy, sys; sys.stdout.reconfigure(encoding='cp1252'); "
                "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
        for action in ("enable", "status", "disable"):
            result = subprocess.run([sys.executable, "-IB", "-c", code, str(self.script), action],
                                    cwd=self.project, timeout=10, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            self.assertIn("注册", result.stdout.decode("utf-8"))
        self.assertFalse(self.path.exists())

    def test_preserve_other_handlers_and_back_up(self):
        existing = {"description": "other", "hooks": {
            hook.EVENT: [{"hooks": [{"type": "command", "command": "echo original"}]}],
            "Stop": [{"hooks": [{"type": "command", "command": "echo bye"}]}]}}
        original = json.dumps(existing).encode()
        self.path.write_bytes(original)
        config = self.home / "config.toml"
        config.write_bytes(b"# original\n")
        hook.manage(kit, "enable")
        backup = self.home / "mycodextoolkit/hook-backups" / (kit.digest(original) + ".json")
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(len(json.loads(self.path.read_bytes())["hooks"][hook.EVENT]), 2)
        hook.manage(kit, "disable")
        self.assertEqual(json.loads(self.path.read_bytes()), existing)
        self.assertEqual(config.read_bytes(), b"# original\n")

    def test_concurrent_registration_and_uninstall(self):
        def enable(_):
            result = subprocess.run([sys.executable, "-IB", self.script, "enable"], cwd=self.project,
                                    timeout=15, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(enable, range(3)))
        groups = json.loads(self.path.read_bytes())["hooks"][hook.EVENT]
        self.assertEqual(groups, [hook.definition(self.script)])
        with self.assertRaises(ValueError):
            kit.uninstall(self.home, False)
        hook.manage(kit, "disable")
        kit.uninstall(self.home, False)
        self.assertFalse(self.script.exists())
        self.assertFalse(self.path.exists())

    def test_pending_deploy_and_intervening_edit(self):
        journal = self.home / kit.PENDING
        journal.write_bytes(b"pending")
        with self.assertRaises(ValueError):
            hook.manage(kit, "enable")
        self.assertFalse(self.path.exists())
        journal.unlink()
        writer = kit.write

        def edit(path, data, **kwargs):
            if path == self.path:
                self.path.write_bytes(b"changed")
            writer(path, data, **kwargs)

        with patch.object(kit, "write", edit), self.assertRaises(ValueError):
            hook.manage(kit, "enable")
        self.assertEqual(self.path.read_bytes(), b"changed")

    def test_preserve_changes_and_reject_invalid_json(self):
        modified = hook.definition(self.script)
        modified["hooks"][0]["timeout"] = 10
        conflict = json.dumps({"hooks": {hook.EVENT: [modified]}}).encode()
        for raw in (conflict, b"{", b'{"hooks":[]}', b'{"hooks":{},"hooks":{}}',
                    b'{"hooks":{"SessionStart":[{}]}}', b'{"hooks":{"Stop":{}}}'):
            self.path.write_bytes(raw)
            for action in ("enable", "disable"):
                with self.assertRaises(ValueError):
                    hook.manage(kit, action)
            self.assertEqual(self.path.read_bytes(), raw)
        self.path.unlink()
        self.script.write_bytes(b"edited")
        with self.assertRaises(ValueError):
            hook.manage(kit, "enable")
        self.assertFalse(self.path.exists())
