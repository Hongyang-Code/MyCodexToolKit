"""Opt-in probe of Codex app-server's skill list. No model turn or remote login."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile
import threading


def probe(directory):
    home = directory / "profile"
    home.mkdir()
    project = directory / "project"
    skill_root = project / "CodexDir/MyCodexToolKit/skills"
    sources = Path(__file__).resolve().parents[1] / "skills"
    shutil.copytree(sources, skill_root, ignore=shutil.ignore_patterns("__pycache__"))
    expected = {p.parent.name for p in sources.glob("*/SKILL.md")}
    env = dict(os.environ, CODEX_HOME=str(home), HOME=str(home), USERPROFILE=str(home))
    proc = subprocess.Popen(["codex", "app-server", "--listen", "stdio://"],
                            cwd=project, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=env)
    timer = threading.Timer(35, proc.kill)
    timer.start()

    def send(method, params, ident=None):
        msg = {"method": method, "params": params}
        if ident:
            msg["id"] = ident
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()
        if ident:
            for line in proc.stdout:
                response = json.loads(line)
                if response.get("id") == ident:
                    if "error" in response:
                        raise RuntimeError(response["error"].get("code"))
                    return response["result"]
            raise RuntimeError("Codex app-server stopped or timed out")

    try:
        send("initialize", {"clientInfo": {"name": "kit_probe", "title": "Skill probe",
                                            "version": "1.0.0"},
                            "capabilities": {"experimentalApi": True}}, 1)
        send("initialized", {})
        for i, mode in enumerate(["default", "extra", "standard"], 2):
            args = {"cwds": [str(project)], "forceReload": True}
            if mode == "extra":
                args["perCwdExtraUserRoots"] = [{"cwd": str(project),
                                                 "extraUserRoots": [str(skill_root)]}]
            if mode == "standard":
                skill_root.rename(project / "staging")
                (project / ".agents").mkdir()
                (project / "staging").rename(project / ".agents/skills")
            data = send("skills/list", args, i)["data"][0]
            matches = {s["name"] for s in data["skills"] if s["enabled"] and
                       Path(s["path"]).resolve().is_relative_to(project)}
            print(mode, len(matches), "/", len(expected), "errors", len(data.get("errors", [])))
            if mode == "standard" and matches != expected:
                raise RuntimeError(f"Standard location missing {sorted(expected - matches)}")
    finally:
        timer.cancel()
        proc.stdin.close()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        probe(Path(directory).resolve())
