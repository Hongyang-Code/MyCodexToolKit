"""Read-only GPU evidence from this process. Optional framework imports run separately."""

import argparse
import csv
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def query(cmd, timeout=12):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                              check=False, timeout=timeout)
    except FileNotFoundError:
        return "missing", ""
    except PermissionError:
        return "denied", ""
    except subprocess.TimeoutExpired:
        return "timeout", ""
    except OSError:
        return "unavailable", ""
    if proc.returncode == 0 and proc.stdout.strip().lower() != "no devices were found":
        return "ok", proc.stdout
    message = (proc.stdout + proc.stderr).lower()
    for key, reason in [("permission", "denied"), ("access denied", "denied"),
                        ("no devices", "no_visible_devices"),
                        ("driver/library version mismatch", "driver_library_mismatch"),
                        ("communicate with the nvidia driver", "driver_inaccessible"),
                        ("nvml", "nvml_error")]:
        if key in message:
            return reason, ""
    return "command_failed", ""


def framework(name):
    code = {
        "torch": """
import json, torch
print(json.dumps(dict(version=str(torch.__version__), cuda_build=torch.version.cuda,
                      rocm_build=getattr(torch.version, 'hip', None),
                      available=torch.cuda.is_available(), count=torch.cuda.device_count())))
""",
        "tensorflow": """
import json, tensorflow as tf
devices = tf.config.list_physical_devices("GPU")
print(json.dumps(dict(version=tf.__version__, cuda_build=tf.sysconfig.get_build_info().get("cuda_version"),
                      available=bool(devices), count=len(devices))))
""",
    }[name]
    # Prevent a same-named file in the current working directory shadowing the framework.
    status, out = query([sys.executable, "-B", "-c",
                         "import sys; sys.path.pop(0) if sys.path[:1] == [''] else None\n" + code], 45)
    if status != "ok":
        return {"status": "import_or_probe_failed" if status == "command_failed" else status}
    try:
        return {"status": status, **json.loads(out.strip().splitlines()[-1])}
    except (ValueError, IndexError, TypeError):
        return {"status": "unexpected_output"}


def visibility(env, key):
    if key not in env:
        return "unset"
    value = env[key].strip().lower()
    if value in {"", "-1", "none", "void"}:
        return "masked"
    return "all" if value == "all" else "selected"


def collect(scope, frameworks):
    env = os.environ
    hints = set(scope)
    if any(key.startswith("CODEX_SANDBOX") for key in env):
        hints.add("sandbox")
    if (Path("/.dockerenv").is_file() or Path("/run/.containerenv").is_file()
            or env.get("container") or env.get("KUBERNETES_SERVICE_HOST")):
        hints.add("container")
    allocation = any(env.get(k) for k in ("SLURM_JOB_ID", "PBS_JOBID", "LSB_JOBID", "SGE_TASK_ID"))
    if allocation:
        hints.add("cluster")
    keys = ["index", "name", "driver_version", "memory.total", "memory.used", "memory.free", "utilization.gpu"]
    status, out = query(["nvidia-smi", "--query-gpu=" + ",".join(keys), "--format=csv,noheader,nounits"])
    cards = []
    if status == "ok":
        for row in csv.reader(out.splitlines(), skipinitialspace=True):
            if not row:
                continue
            if len(row) != len(keys) or not row[0].strip().isdigit():
                status = "unexpected_output"
                break
            cards.append(dict(zip(keys, (x.strip() for x in row))))
        if not cards and status == "ok":
            status = "no_visible_devices"
    processes = None
    if cards:
        p_status, rows = query(["nvidia-smi", "--query-compute-apps=pid",
                                "--format=csv,noheader,nounits"])
        if p_status == "ok" and all(x.strip().isdigit() for x in rows.splitlines() if x.strip()):
            processes = len({s.strip() for s in rows.splitlines() if s.strip()})
    nvcc, version = query(["nvcc", "--version"])
    match = re.search(r"release\s+([\d.]+)", version)
    return {
        "context_hints": sorted(hints), "job_env": allocation,
        "cuda_visible_devices": visibility(env, "CUDA_VISIBLE_DEVICES"),
        "nvidia_visible_devices": visibility(env, "NVIDIA_VISIBLE_DEVICES"),
        "nvidia_smi": status, "gpus": cards, "visible_compute_process_count": processes,
        "nvcc": match.group(1) if match else ("unexpected_output" if nvcc == "ok" else nvcc),
        "frameworks": {name: framework(name) for name in frameworks},
    }


def assess(report):
    clues = []
    scope = report["context_hints"]
    if "cluster" in scope and not report["job_env"]:
        clues.append("verify_scheduler_allocation")
    if report["cuda_visible_devices"] == "masked":
        clues.append("cuda_visibility_masked")
    if report["nvidia_visible_devices"] == "masked":
        clues.append("runtime_mask_hint")
    if report["gpus"]:
        clues.append("nvidia_devices_visible_to_management_tool")
        if report["visible_compute_process_count"] or any(
                card["utilization.gpu"].isdigit() and int(card["utilization.gpu"]) > 0
                for card in report["gpus"]):
            clues.append("activity_detected_ownership_unknown")
    else:
        if "container" in scope:
            clues.append("verify_container_mapping")
        if "sandbox" in scope or report["nvidia_smi"] == "denied":
            clues.append("verify_sandbox_or_permissions")
        if report["nvidia_smi"] in {"driver_library_mismatch", "driver_inaccessible", "nvml_error"}:
            clues.append("check_driver_and_runtime_access")
        clues.append("host_inventory_unknown")
    for name, data in report["frameworks"].items():
        if data["status"] != "ok":
            clues.append(name + "_probe_inconclusive")
        elif data["available"]:
            clues.append(name + "_gpu_visible")
        elif name == "torch" and not (data.get("cuda_build") or data.get("rocm_build")):
            clues.append("torch_without_cuda_or_rocm")
        else:
            clues.append(name + "_gpu_unavailable")
    return clues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", action="append", choices=["sandbox", "container", "cluster"],
                        default=[], help="known execution context; repeat if nested")
    parser.add_argument("--framework", action="append", choices=["torch", "tensorflow"],
                        default=[], help="probe an already installed framework in this Python")
    args = parser.parse_args()
    report = collect(args.scope, args.framework)
    report["clues"] = assess(report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
