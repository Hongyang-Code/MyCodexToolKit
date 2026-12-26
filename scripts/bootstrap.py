"""Fetch one published tag, verify the installer, then let it manage the profile."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from urllib.request import url2pathname

UPSTREAM = "https://github.com/Hongyang-Code/MyCodexToolKit"
GIT_OVERRIDES = {
    "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
}


def source_for(url):
    if url == UPSTREAM:
        return url + ".git"
    # The offline integration tests also use the toolkit's local mirror mode.
    parts = urlsplit(url)
    if parts.scheme == "file" and not (parts.netloc or parts.query or parts.fragment):
        path = Path(url2pathname(parts.path))
        if path.is_absolute():
            return path.resolve().as_posix()
    raise ValueError("请使用正式仓库地址或本地镜像")


def install(url, tag):
    if sys.version_info < (3, 10):
        raise ValueError("请安装 Python 3.10+ https://www.python.org/downloads/")
    if not shutil.which("git"):
        raise ValueError("缺少 Git，请安装 https://git-scm.com/downloads 或使用发行版软件包管理器安装 git")
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise ValueError("请使用正式发布的版本标签")
    source = source_for(url)
    env = {k: v for k, v in os.environ.items() if k not in GIT_OVERRIDES}
    env["GIT_TERMINAL_PROMPT"] = "0"

    with tempfile.TemporaryDirectory(prefix="codex-kit-") as directory:
        root = Path(directory).resolve()
        repo = root / "kit"

        def git(*args):
            result = subprocess.run(["git", *args], cwd=root, env=env,
                                    capture_output=True, timeout=180)
            if result.returncode:
                raise ValueError("Git 操作失败，请核对网络、仓库地址、标签和临时目录权限")
            return result.stdout.decode("utf-8").strip()

        if git("ls-remote", "--get-url", source) != source:
            raise ValueError("Git 重写了仓库地址，请核对 insteadOf 规则")
        git("clone", "--quiet", "--depth=1", "--no-local", "--no-recurse-submodules",
            "--branch", tag, "--", source, "kit")
        if (git("-C", "kit", "remote", "get-url", "origin") != source or
                git("-C", "kit", "rev-parse", "HEAD") !=
                git("-C", "kit", "rev-parse", "--verify", "refs/tags/" + tag + "^{commit}")):
            raise ValueError("仓库来源或发布标签不符")
        manifest = repo / "release.json"
        installer = repo / "scripts/toolkit.py"
        for path in (manifest, installer):
            if not path.is_file() or path.resolve() != path:
                raise ValueError("安装文件缺失或指向其他位置")
        info = json.loads(manifest.read_bytes())
        if (info["version"] != tag[1:] or
                hashlib.sha256(installer.read_bytes()).hexdigest() != info["sha256"]["mycodextoolkit/toolkit.py"]):
            raise ValueError("发布版本或安装脚本校验失败")
        for args in (("install", "--preview"), ("install",), ("check",)):
            result = subprocess.call([sys.executable, "-IB", "-X", "utf8", installer, *args],
                                     cwd=repo, env=env)
            if result:
                return result
        return 0


if __name__ == "__main__":
    try:
        sys.exit(install(*sys.argv[1:]))
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as exc:
        sys.exit("安装中止，" + str(exc))
