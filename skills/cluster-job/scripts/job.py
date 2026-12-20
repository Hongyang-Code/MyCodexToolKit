"""Plan and manage a single reviewed Slurm batch script or permitted tmux run."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys


def execute(cmd, cwd, **options):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, check=False, text=True,
                          errors="replace", timeout=25, **options)


def check_plain(path):
    # Reparse points include Windows junctions, even on Python without is_junction().
    if path.is_symlink() or (path.exists() and getattr(path.lstat(), "st_file_attributes", 0) & 1024):
        raise ValueError("linked_path")


def project_root(path):
    # Check the supplied path before resolve() can hide an alias to another project.
    raw = path.absolute()
    for item in (*reversed(raw.parents), raw):
        check_plain(item)
    return raw.resolve(strict=True)


def check_subdirectory(path):
    check_plain(path)
    if (path / ".git").exists() or (path / "CodexDir" / ".project-context.json").exists():
        raise ValueError("nested_project_boundary")


def state_dir(project, run_id):
    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,63}", run_id):
        raise ValueError("invalid_run_id")
    if not project.is_dir() or project == project.parent:
        raise ValueError("invalid_project")
    jobs = project / "CodexDir" / "jobs"
    dest = jobs / run_id
    for path in (jobs.parent, jobs, dest):
        check_subdirectory(path)
        if path.exists() and not path.is_dir():
            raise ValueError("expected_directory")
    return dest


def reserve(project, dest):
    jobs = dest.parent
    git = shutil.which("git")
    if any((p / ".git").exists() for p in (project, *project.parents)):
        if not git:
            raise ValueError("git_required_to_verify_local_state")
        result = execute([git, "ls-files", "-z", "--", "CodexDir/jobs/"], project)
        if result.stdout or result.returncode:
            raise ValueError("tracked_receipts_or_git_error")
    jobs.mkdir(parents=True, mode=0o700, exist_ok=True)
    ignore = jobs / ".gitignore"
    check_plain(ignore)
    try:
        with ignore.open("x", encoding="utf-8") as f:
            f.write("*\n")
    except FileExistsError:
        if ignore.read_text(encoding="utf-8").strip() != "*":
            raise ValueError("existing_jobs_ignore_conflict")
    try:
        dest.mkdir(mode=0o700)
    except FileExistsError:
        raise ValueError("run_id_reserved_check_status") from None


def save(dest, record):
    temp = dest / ("receipt-" + secrets.token_hex(6) + ".tmp")
    with temp.open("x", encoding="utf-8") as f:
        json.dump(record, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(dest / "receipt.json")


def binding(project):
    # Avoid storing a username, host or absolute project path in the receipt.
    user = str(os.getuid()) if hasattr(os, "getuid") else os.environ.get("USERNAME", "")
    return hashlib.sha256(f"{socket.gethostname()}\0{user}\0{project}".encode()).hexdigest()


def owner():
    import pwd
    return pwd.getpwuid(os.getuid()).pw_name


def project_file(project, filename):
    path = project / filename
    if project not in path.parents or any(
            part.casefold() in ("codexdir", ".git", "..") for part in path.relative_to(project).parts):
        raise ValueError("expected_project_file")
    directory = project
    for part in path.relative_to(project).parts[:-1]:
        directory = directory / part
        check_subdirectory(directory)
    check_plain(path)
    return path


def submit(args, project, dest):
    script = project_file(project, args.script).resolve(strict=True)
    if not script.is_file() or project not in script.parents:
        raise ValueError("script_must_be_a_project_file")
    if args.backend == "tmux" and not args.tmux_allowed:
        raise ValueError("verify_site_allows_tmux")
    if "%" in str(project) and args.backend == "slurm":
        raise ValueError("slurm_filename_expansion_in_project_path")
    if dest.exists():
        raise ValueError("run_id_reserved_check_status")
    payload = script.read_bytes()
    payload.decode("utf-8")
    if b"\0" in payload or not payload.strip():
        raise ValueError("expected_nonempty_text_script")
    digest = hashlib.sha256(payload).hexdigest()
    plan = {"backend": args.backend, "run_id": args.run_id, "script_sha256": digest,
            "log": f"CodexDir/jobs/{args.run_id}/run.log"}
    if args.execute is None:
        return {**plan, "state": "plan_only"}
    if args.execute != digest:
        raise ValueError("script_changed_or_unreviewed")
    if args.backend == "slurm":
        if any(key.startswith("SBATCH_") or key == "SLURM_CLUSTERS" for key in os.environ):
            raise ValueError("review_scheduler_environment_overrides")
        if re.search(rb"(?m)^\s*#SBATCH\b.*(?:--(?:array|clusters|wrap)\b|(?:^|\s)-[aM])", payload):
            raise ValueError("only_single_local_slurm_job_supported")
    tool = "sbatch" if args.backend == "slurm" else "tmux"
    if not shutil.which(tool):
        raise ValueError("submission_command_unavailable")
    token = "mct-" + secrets.token_hex(8)
    if args.backend == "tmux":
        sessions = execute(["tmux", "list-sessions", "-F", "#{session_name}"], project)
        if sessions.returncode and not any(msg in sessions.stderr.lower()
                                           for msg in ("no server running", "no such file or directory")):
            raise ValueError("cannot_verify_tmux_sessions")
        if token in sessions.stdout.splitlines():
            raise ValueError("tmux_session_exists")
    record = {**plan, "binding": binding(project), "token": token, "state": "submission_unknown",
              "attempt_utc": datetime.now(timezone.utc).isoformat()}
    reserve(project, dest)
    save(dest, record)
    log = str(dest / "run.log")
    if args.backend == "slurm":
        # Use the checked bytes, not a second read of a potentially changed file.
        cmd = ["sbatch", "--parsable", "--job-name=" + token, "--chdir=" + str(project),
               "--output=" + log, "--error=" + log, "--open-mode=append"]
        run = execute(cmd, project, input=payload.decode("utf-8"))
        match = re.fullmatch(r"([1-9]\d*)(?:;[^\s;]+)?", run.stdout.strip())
        if run.returncode == 0 and match:
            record.update(state="submitted", job_id=match[1])
    else:
        # Feed a frozen copy to bash and keep the exit status after the session disappears.
        snap = dest / "entry.sh"
        snap.write_bytes(payload)
        body = ('bash "$1" >"$2" 2>&1; rc=$?; printf "%s\\n" "$rc" > "$3"; exit "$rc"')
        cmd = ["tmux", "new-session", "-d", "-s", token, "-c", str(project),
               "sh", "-c", body, "job", str(snap), log, str(dest / "exit-code")]
        run = execute(cmd, project)
        if run.returncode == 0:
            record["state"] = "submitted"
    save(dest, record)
    return record


def load(project, dest):
    path = dest / "receipt.json"
    check_plain(path)
    record = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(record, dict) or record.get("binding") != binding(project)
            or record.get("run_id") != dest.name or record.get("backend") not in ("slurm", "tmux")
            or not re.fullmatch("mct-[a-f0-9]{16}", str(record.get("token")))
            or "job_id" in record and not re.fullmatch("[1-9][0-9]*", str(record["job_id"]))):
        raise ValueError("invalid_or_foreign_receipt")
    return record


def matching_row(proc, record, user):
    if proc.returncode:
        return None
    rows = [line.strip().split("|") for line in proc.stdout.splitlines() if line.strip()]
    if len(rows) != 1:
        return None
    row = rows[0]
    if (len(row) not in (4, 5) or not re.fullmatch("[1-9][0-9]*", row[0])
            or row[1:3] != [record["token"], user] or not row[3]
            or record.get("job_id", row[0]) != row[0]):
        return None
    return row


def inspect_job(project, dest, record, cancel_id=None, expected=()):
    token = record["token"]
    result = {"run_id": dest.name, "backend": record["backend"], "token": token,
              "state": "unknown", "log": f"CodexDir/jobs/{dest.name}/run.log"}
    if expected:
        paths = [project_file(project, filename) for filename in expected]
        result["missing_or_empty"] = [i for i, path in enumerate(paths, 1)
                                      if not path.is_file() or path.stat().st_size == 0]
    if record["backend"] == "tmux":
        if cancel_id is not None:
            raise ValueError("review_tmux_pane_before_interrupting")
        code = dest / "exit-code"
        check_plain(code)
        if code.is_file():
            value = code.read_text(encoding="ascii").strip()
            if value.isdigit() and int(value) <= 255:
                result.update(state="exited", exit_code=int(value))
        else:
            run = execute(["tmux", "has-session", "-t", "=" + token], project)
            if run.returncode == 0:
                result["state"] = "session_present"
        return result

    if "SLURM_CLUSTERS" in os.environ or any(k.startswith("SCANCEL_") for k in os.environ):
        raise ValueError("review_scheduler_environment_overrides")
    user = owner()
    live = execute(["squeue", "--local", "--noheader", "--user=" + user,
                    "--job-name=" + token, "--format=%i|%j|%u|%T"], project)
    row = matching_row(live, record, user)
    if cancel_id is not None:
        if not row or row[0] != cancel_id or record.get("job_id") != cancel_id:
            raise ValueError("cannot_verify_cancel_target")
        cancel = execute(["scancel", "--user=" + user, "--job-name=" + token, cancel_id], project)
        if not cancel.returncode:
            result.update(state="cancel_requested", job_id=cancel_id)
        return result
    if row:
        result.update(state=row[3], job_id=row[0], source="squeue")
    elif "job_id" in record:
        result.update(job_id=record["job_id"])
        history = execute(["sacct", "-X", "-n", "-P", "--user=" + user, "-j", record["job_id"],
                           "--format=JobIDRaw,JobName%64,User%64,State,ExitCode"], project)
        row = matching_row(history, record, user)
        if row and len(row) == 5:
            result.update(state=row[3], exit_code=row[4], source="sacct")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    for action in ("submit", "status", "cancel"):
        p = subs.add_parser(action)
        p.add_argument("--project", type=Path, required=True)
        p.add_argument("--run-id", required=True, help="stable ID unique to this project and run")
        if action == "submit":
            p.add_argument("--backend", choices=["slurm", "tmux"], required=True)
            p.add_argument("--script", type=Path, required=True, help="UTF-8 script relative to project")
            p.add_argument("--tmux-allowed", action="store_true", help="site allows this execution")
            p.add_argument("--execute", metavar="REVIEWED_SHA256", help="omit to preview without writes")
        if action == "cancel":
            p.add_argument("--confirm-job-id", required=True, help="explicitly authorized Slurm job ID")
        if action == "status":
            p.add_argument("--expect-file", action="append", type=Path, default=[],
                           help="repeat to check nonempty project output files, in argument order")
    args = parser.parse_args()
    try:
        if os.name != "posix" and (args.action != "submit" or args.execute is not None):
            raise ValueError("run_on_target_posix_system")
        project = project_root(args.project)
        dest = state_dir(project, args.run_id)
        if args.action == "submit":
            result = submit(args, project, dest)
        else:
            result = inspect_job(project, dest, load(project, dest), getattr(args, "confirm_job_id", None),
                                 getattr(args, "expect_file", []))
    except subprocess.TimeoutExpired:
        result = {"error": "timeout_check_original_job_do_not_resubmit"}
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        result = {"error": type(exc).__name__, "next": "check_paths_permissions_and_original_job"}
    except ValueError as exc:
        result = {"error": str(exc)}
    print(json.dumps(result, indent=2))
    return int("error" in result or bool(result.get("missing_or_empty"))
               or result.get("state") in ("unknown", "submission_unknown"))


if __name__ == "__main__":
    sys.exit(main())
