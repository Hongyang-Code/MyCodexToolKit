"""Temporary local projects and simulated backends. No SSH, scheduler or device required."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SKILLS = Path(__file__).resolve().parents[1] / "skills"


def script(skill, name):
    spec = importlib.util.spec_from_file_location(name, SKILLS / skill / "scripts" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


probe = script("server-connect", "probe")
gpu = script("gpu-check", "gpu")
job = script("cluster-job", "job")


def completed(stdout="", code=0, stderr=""):
    return subprocess.CompletedProcess(["mock"], code, stdout, stderr)


class RuntimeTests(unittest.TestCase):
    def test_local_probe_excludes_private_values(self):
        with patch.object(probe.os, "environ", {"SSH_CONNECTION": "sensitive-value", "SLURM_JOB_ID": "private-id"}):
            data = probe.inspect_runtime()
        self.assertTrue(data["ssh_hint"])
        self.assertIn("slurm", data["job_env"])
        self.assertNotIn("sensitive-value", json.dumps(data))
        self.assertNotIn("private-id", json.dumps(data))

    def test_ssh_rejects_options_and_hides_errors(self):
        with patch.object(probe.subprocess, "run") as run:
            for alias in ["", "-oProxyCommand=bad", "a b", "a;id", "abc@demo"]:
                with self.assertRaises(ValueError):
                    probe.remote_probe(alias)
            run.assert_not_called()
            run.return_value = completed(b"", 255, b"private-information: Host key verification failed.")
            self.assertEqual(probe.remote_probe("lab-demo"), {"error": "host_key_check_failed"})
            command = run.call_args.args[0]
            self.assertIn("-oStrictHostKeyChecking=yes", command)
            self.assertIn("-oBatchMode=yes", command)
            self.assertEqual(command[-2], "lab-demo")

    def test_ssh_timeout_no_retry_and_valid_response(self):
        with patch.object(probe.subprocess, "run", side_effect=subprocess.TimeoutExpired("ssh", 25)) as run:
            self.assertEqual(probe.remote_probe("lab-demo")["error"], "ssh_timeout")
            run.assert_called_once()
        sample = probe.inspect_runtime()
        with patch.object(probe.subprocess, "run", return_value=completed(json.dumps(sample).encode())):
            self.assertEqual(probe.remote_probe("lab-demo"), sample)


class GpuTests(unittest.TestCase):
    def test_no_device_message_is_distinct_from_missing_command(self):
        for code in (0, 6):
            with patch.object(gpu.subprocess, "run", side_effect=[
                    completed("No devices were found\n", code), FileNotFoundError()]):
                report = gpu.collect([], [])
                self.assertEqual(report["nvidia_smi"], "no_visible_devices")
                self.assertEqual(report["nvcc"], "missing")
                self.assertIn("host_inventory_unknown", gpu.assess(report))

    def test_sandbox_denied_does_not_imply_no_hardware(self):
        with patch.object(gpu, "query", return_value=("denied", "")):
            clues = gpu.assess(gpu.collect(["sandbox"], []))
        self.assertIn("verify_sandbox_or_permissions", clues)
        self.assertIn("host_inventory_unknown", clues)

    def test_cluster_container_masks_driver(self):
        with patch.object(gpu.os, "environ", {"CUDA_VISIBLE_DEVICES": "", "NVIDIA_VISIBLE_DEVICES": "none"}), \
                patch.object(gpu, "query", return_value=("driver_inaccessible", "")):
            clues = gpu.assess(gpu.collect(["cluster", "container"], []))
        self.assertTrue({"verify_scheduler_allocation", "verify_container_mapping", "runtime_mask_hint",
                         "cuda_visibility_masked", "check_driver_and_runtime_access"} <= set(clues))

    def test_busy_gpu_and_cpu_only_torch(self):
        samples = [("ok", "0, GPU, 1.2, 4000, 200, 3750, 0\n"), ("ok", "132\n132\n"), ("missing", "")]
        with patch.object(gpu, "query", side_effect=samples), patch.object(
                gpu, "framework", return_value={"status": "ok", "available": False, "cuda_build": None}):
            report = gpu.collect([], ["torch"])
        self.assertEqual(report["visible_compute_process_count"], 1)
        self.assertEqual(report["gpus"][0]["memory.free"], "3750")
        self.assertEqual(report["nvcc"], "missing")
        self.assertIn("activity_detected_ownership_unknown", gpu.assess(report))
        self.assertIn("torch_without_cuda_or_rocm", gpu.assess(report))
        self.assertNotIn("host_inventory_unknown", gpu.assess(report))

    def test_corrupt_output_or_timeout_is_inconclusive(self):
        with patch.object(gpu, "query", side_effect=[("ok", "bad row"), ("ok", "release 12.3, V12.3"),
                                                    ("timeout", "")]):
            report = gpu.collect([], ["torch"])
        self.assertEqual(report["nvidia_smi"], "unexpected_output")
        self.assertEqual(report["nvcc"], "12.3")
        self.assertIn("torch_probe_inconclusive", gpu.assess(report))


class JobTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name).resolve()
        self.script = self.project / "train.sh"
        self.script.write_bytes(b"#!/bin/bash\nprintf 'test'\n")
        self.args = argparse.Namespace(backend="slurm", run_id="trial01", script=Path("train.sh"),
                                       execute=None, tmux_allowed=False)
        self.dest = job.state_dir(self.project, self.args.run_id)
        env = patch.object(job.os, "environ", dict(os.environ))
        env.start()
        self.addCleanup(env.stop)
        for key in list(os.environ):
            if key.startswith(("SBATCH_", "SCANCEL_")) or key == "SLURM_CLUSTERS":
                del os.environ[key]
        self.args.execute = job.submit(self.args, self.project, self.dest)["script_sha256"]

    def mock_submit(self, side_effect):
        with patch.object(job.shutil, "which", return_value="mock"), patch.object(
                job, "execute", side_effect=side_effect):
            return job.submit(self.args, self.project, self.dest)

    def test_preview_wrong_paths_and_modified_script(self):
        self.assertFalse(self.dest.parent.exists())
        for key in ["../other", "", "id 1", "a/b", "x.y"]:
            with self.assertRaises(ValueError):
                job.state_dir(self.project, key)
        self.script.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "script_changed"):
            self.mock_submit([])
        self.args.script = Path(__file__).resolve()
        with self.assertRaisesRegex(ValueError, "project_file"):
            self.mock_submit([])
        self.assertFalse(self.dest.exists())

    def test_project_alias_and_script_alias_are_rejected(self):
        actual = self.project / "real"
        actual.mkdir()
        (actual / "train.sh").write_bytes(self.script.read_bytes())
        alias = self.project / "alias"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(actual), str(alias))
        else:
            alias.symlink_to(actual, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "linked_path"):
            job.project_root(alias)
        self.args.script = Path("alias/train.sh")
        with self.assertRaisesRegex(ValueError, "linked_path"):
            self.mock_submit([])
        self.assertFalse(self.dest.parent.exists())
        self.assertFalse((actual / "CodexDir").exists())

    def test_child_project_boundary_blocks_parent_but_allows_child_preview(self):
        for name, marker in (("repo", ".git"), ("configured", "CodexDir/.project-context.json")):
            child = self.project / name
            target = child / marker
            target.parent.mkdir(parents=True)
            target.write_text("{}", encoding="utf-8")
            (child / "scripts").mkdir()
            (child / "scripts/train.sh").write_bytes(self.script.read_bytes())
            self.args.script = Path(name) / "scripts/train.sh"
            with self.assertRaisesRegex(ValueError, "nested_project_boundary"):
                self.mock_submit([])
            target_args = argparse.Namespace(**vars(self.args))
            target_args.script = Path("scripts/train.sh")
            target_args.execute = None
            plan = job.submit(target_args, child, job.state_dir(child, "trial01"))
            self.assertEqual(plan["state"], "plan_only")
        self.assertFalse(self.dest.parent.exists())

    def test_ssh_loss_recovery_and_no_duplicate(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self.mock_submit(subprocess.TimeoutExpired("sbatch", 25))
        record = job.load(self.project, self.dest)
        self.assertEqual(record["state"], "submission_unknown")
        with self.assertRaisesRegex(ValueError, "run_id_reserved"):
            self.mock_submit([])
        with patch.object(job, "owner", return_value="self"), patch.object(
                job, "execute", return_value=completed(f"17|{record['token']}|self|RUNNING\n")) as run:
            result = job.inspect_job(self.project, self.dest, record)
            self.assertEqual(result["job_id"], "17")
            self.assertEqual(result["state"], "RUNNING")
            self.assertEqual(run.call_args.args[0][0], "squeue")
            with self.assertRaisesRegex(ValueError, "cancel_target"):
                job.inspect_job(self.project, self.dest, record, "17")

    def test_queue_history_and_no_false_success(self):
        rec = self.mock_submit([completed("17;cluster\n")])
        with patch.object(job, "owner", return_value="self"), patch.object(
                job, "execute", side_effect=[completed(), completed(f"17|{rec['token']}|self|FAILED|1:0\n"),
                                             completed(), completed()]):
            result = job.inspect_job(self.project, self.dest, rec)
            self.assertEqual((result["source"], result["state"], result["exit_code"]), ("sacct", "FAILED", "1:0"))
            self.assertEqual(job.inspect_job(self.project, self.dest, rec)["state"], "unknown")

    def test_successful_exit_is_separate_from_output_evidence(self):
        rec = self.mock_submit([completed("17\n")])
        (self.project / "valid").write_text("demo", encoding="utf-8")
        (self.project / "empty").touch()
        with patch.object(job, "owner", return_value="self"), patch.object(
                job, "execute", side_effect=[completed(), completed(f"17|{rec['token']}|self|COMPLETED|0:0\n")]):
            report = job.inspect_job(self.project, self.dest, rec, expected=["valid", "empty", "missing"])
            self.assertEqual(report["state"], "COMPLETED")
            self.assertEqual(report["missing_or_empty"], [2, 3])
        with self.assertRaisesRegex(ValueError, "project_file"):
            job.inspect_job(self.project, self.dest, rec, expected=["../other"])

    def test_cancel_only_confirmed_owned_active_job(self):
        rec = self.mock_submit([completed("17\n")])
        token = rec["token"]
        for row, target in [(f"17|{token}|other|RUNNING", "17"), ("17|other|self|RUNNING", "17"),
                            (f"17|{token}|self|RUNNING", "18"), (f"18|{token}|self|RUNNING", "17")]:
            with patch.object(job, "owner", return_value="self"), patch.object(
                    job, "execute", return_value=completed(row)) as run:
                with self.assertRaisesRegex(ValueError, "cancel_target"):
                    job.inspect_job(self.project, self.dest, rec, target)
                run.assert_called_once()
        with patch.object(job, "owner", return_value="self"), patch.object(
                job, "execute", side_effect=[completed(f"17|{token}|self|RUNNING"), completed()]) as run:
            self.assertEqual(job.inspect_job(self.project, self.dest, rec, "17")["state"], "cancel_requested")
            self.assertEqual(run.call_args.args[0], ["scancel", "--user=self", "--job-name=" + token, "17"])

    def test_tmux_requires_site_permission_checks_sessions_and_persists_exit(self):
        self.args.backend = "tmux"
        with self.assertRaisesRegex(ValueError, "verify_site"):
            self.mock_submit([])
        self.args.tmux_allowed = True
        with patch.object(job.shutil, "which", return_value="mock"), patch.object(
                job, "execute", side_effect=[completed("other-session"), completed()]) as run:
            rec = job.submit(self.args, self.project, self.dest)
            self.assertEqual([c.args[0][:2] for c in run.call_args_list],
                             [["tmux", "list-sessions"], ["tmux", "new-session"]])
        with patch.object(job, "execute", side_effect=[completed(), completed(code=1)]):
            self.assertEqual(job.inspect_job(self.project, self.dest, rec)["state"], "session_present")
            self.assertEqual(job.inspect_job(self.project, self.dest, rec)["state"], "unknown")
        (self.dest / "exit-code").write_text("1\n", encoding="ascii")
        self.assertEqual(job.inspect_job(self.project, self.dest, rec)["exit_code"], 1)
        with self.assertRaisesRegex(ValueError, "review_tmux"):
            job.inspect_job(self.project, self.dest, rec, "17")

    def test_foreign_receipt_and_conflicting_ignore(self):
        self.dest.parent.mkdir(parents=True)
        ignore = self.dest.parent / ".gitignore"
        ignore.write_text("custom", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "ignore_conflict"):
            self.mock_submit([])
        self.assertEqual(ignore.read_text(encoding="utf-8"), "custom")
        ignore.write_text("*\n", encoding="utf-8")
        self.mock_submit([completed("17")])
        with patch.object(job, "binding", return_value="another-host"):
            with self.assertRaisesRegex(ValueError, "foreign"):
                job.load(self.project, self.dest)

    def test_local_git_exclusion_and_tracked_refusal(self):
        def git(*args):
            return subprocess.run(["git", *args], cwd=self.project, capture_output=True, check=True).stdout

        git("init", "--quiet")
        job.reserve(self.project, self.dest)
        (self.dest / "run.log").write_text("demo", encoding="utf-8")
        self.assertEqual(git("status", "--porcelain", "--", "CodexDir/jobs"), b"")
        git("add", "-f", "CodexDir/jobs/trial01/run.log")
        with self.assertRaisesRegex(ValueError, "tracked_receipts"):
            job.reserve(self.project, job.state_dir(self.project, "trial02"))

    def test_cli_invalid_script_and_empty_digest(self):
        cmd = [sys.executable, "-B", job.__file__, "submit", "--project", str(self.project),
               "--run-id", "demo", "--backend", "slurm", "--script"]
        bad = subprocess.run(cmd + ["missing.sh"], capture_output=True, check=False)
        self.assertNotEqual(bad.returncode, 0)
        self.assertEqual(json.loads(bad.stdout)["error"], "FileNotFoundError")
        preview = subprocess.run(cmd + ["train.sh"], capture_output=True, check=True)
        self.assertEqual(json.loads(preview.stdout)["state"], "plan_only")
        no_digest = subprocess.run(cmd + ["train.sh", "--execute", ""], capture_output=True, check=False)
        self.assertNotEqual(no_digest.returncode, 0)
        self.assertFalse(self.dest.parent.exists())


if __name__ == "__main__":
    unittest.main()
