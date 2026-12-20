"""Collect non-identifying runtime hints locally or via a known SSH alias."""

import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys


def inspect_runtime():
    env = os.environ
    jobs = {"slurm": "SLURM_JOB_ID", "pbs": "PBS_JOBID", "lsf": "LSB_JOBID",
            "sge": "SGE_TASK_ID"}
    commands = ("ssh", "tmux", "sbatch", "squeue", "sacct", "srun", "qstat",
                "qsub", "bjobs", "bsub", "nvidia-smi", "nvcc", "rocminfo")
    return {
        "os": platform.system(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "python_env": "conda" if env.get("CONDA_PREFIX") else
                      "venv" if sys.prefix != sys.base_prefix else "other",
        "ssh_hint": bool(env.get("SSH_CONNECTION") or env.get("SSH_CLIENT")),
        "container_hint": any(Path(f).is_file() for f in ("/.dockerenv", "/run/.containerenv"))
                          or bool(env.get("container") or env.get("KUBERNETES_SERVICE_HOST")),
        "wsl_hint": "microsoft" in platform.release().lower() or bool(env.get("WSL_DISTRO_NAME")),
        "sandbox_hint": any(key.startswith("CODEX_SANDBOX") for key in env),
        "job_env": [name for name, key in jobs.items() if env.get(key)],
        "commands": [cmd for cmd in commands if shutil.which(cmd)],
    }


def remote_probe(alias):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", alias):
        raise ValueError("invalid_alias")
    # A fixed command and trusted local script avoid interpolating user input in a shell.
    cmd = ["ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
           "-oConnectTimeout=10", "-oClearAllForwardings=yes", "-oForwardAgent=no",
           "-oForwardX11=no", "-oPermitLocalCommand=no", "-oUpdateHostKeys=no",
           alias, "python3 -B -I -"]
    try:
        run = subprocess.run(cmd, input=Path(__file__).read_bytes(), capture_output=True,
                             timeout=25, check=False)
    except FileNotFoundError:
        return {"error": "ssh_client_missing"}
    except subprocess.TimeoutExpired:
        return {"error": "ssh_timeout"}
    except OSError:
        return {"error": "ssh_client_unavailable"}
    if run.returncode:
        message = run.stderr.decode(errors="replace").lower()
        for pattern, reason in (("host key", "host_key_check_failed"),
                                ("host identification has changed", "host_key_check_failed"),
                                ("permission denied", "access_denied"),
                                ("could not resolve", "name_resolution_failed"),
                                ("connection refused", "connection_refused"),
                                ("timed out", "ssh_timeout")):
            if pattern in message:
                return {"error": reason}
        return {"error": "ssh_or_remote_python_failed", "exit": run.returncode}
    try:
        result = json.loads(run.stdout)
        if not isinstance(result, dict) or set(result) != set(inspect_runtime()):
            raise ValueError
    except (ValueError, UnicodeError):
        return {"error": "unexpected_remote_output"}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh", metavar="ALIAS", help="approved host alias from OpenSSH config")
    args = parser.parse_args()
    try:
        result = remote_probe(args.ssh) if args.ssh is not None else inspect_runtime()
    except ValueError:
        parser.error("use one configured SSH alias, without credentials or options")
    print(json.dumps(result, indent=2))
    return int("error" in result)


if __name__ == "__main__":
    sys.exit(main())
