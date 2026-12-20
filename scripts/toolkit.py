"""MyCodexToolKit: bootstrap, guide maintenance and isolated project checkout."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
GUIDES = tuple(f"guides/{n}.md" for n in ("project", "experiment", "knowledge", "skills"))
MANAGER = "mycodextoolkit/toolkit.py"
STATE = "mycodextoolkit/state.json"
PROJECT = "CodexDir/MyCodexToolKit"
FILES = (*GUIDES, MANAGER)
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def config_home():
    path = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    require(path.is_absolute() and path.parent != path, "请使用绝对路径设置 CODEX_HOME，不能使用磁盘根目录")
    return path.resolve()


def encoded(data):
    return (json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def safe(root, rel):
    """Disallow symlink/junction escapes even when a final path doesn't yet exist."""
    path = root
    for part in Path(rel).parts:
        require(part not in ("..", ".", "") and not Path(part).anchor, "路径无效")
        path = path / part
        if os.path.lexists(path):
            info = path.lstat()
            require(not stat.S_ISLNK(info.st_mode) and
                    not getattr(info, "st_file_attributes", 0) & 1024,
                    f"不能使用链接或目录联接 {rel}")
    return path


def read(path):
    if not path.exists():
        return None
    require(path.is_file(), f"{path.name} 不是普通文件")
    return path.read_bytes()


def write(path, data):
    if read(path) == data:
        return
    if data is None:
        path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
        require(read(path) == data, f"{path.name} 写入后核验失败")
    finally:
        tmp.unlink(missing_ok=True)


def git(path, *args):
    env = {k: v for k, v in os.environ.items() if k not in {
        "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"}}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_LITERAL_PATHSPECS="1")
    if args[0] == "check-ignore":
        env.pop("GIT_LITERAL_PATHSPECS")
    p = subprocess.run(["git", "-C", str(path), *args], env=env, capture_output=True, timeout=120)
    if p.returncode:
        raise ValueError(f"git {args[0]} 失败，请检查来源、网络、权限和版本。不会自动重试或重置工作区")
    return p.stdout.decode("utf-8").strip()


def source_url(url):
    if re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+", url, flags=re.ASCII):
        require(not any(p in (".", "..") for p in url.split("/")), "来源路径无效")
        return url
    # A local Git mirror can be explicitly selected for offline deployments.
    path = Path(url)
    require(not url.startswith(("//", "\\\\")) and path.is_absolute(), "请指定无凭据 GitHub HTTPS 地址或本地镜像绝对路径")
    return str(path.resolve())


def head(repo):
    return git(repo, "rev-parse", "--verify", "HEAD")


def check_source(repo, url):
    require(safe(repo, ".git").is_dir(), "目标不是独立 Git 仓库，拒绝接管")
    require(Path(git(repo, "rev-parse", "--show-toplevel")).resolve() == repo.resolve(),
            "Git 工作树与目标不一致")
    sources = [git(repo, "config", "--get-all", "remote.origin.url"),
               git(repo, "remote", "get-url", "origin")]
    require(all("\n" not in item and source_url(item) == url for item in sources),
            "origin 来源不同，停止操作")


def clone(parent, name, url, ref=None):
    args = ["clone", "--quiet", "--no-local"]
    if ref:
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]*", ref), "版本名无效")
        args.extend(["--branch", ref])
    git(parent, *args, "--", url, name)
    repo = parent / name
    check_source(repo, url)
    return repo


def manifest(repo):
    data = {}
    for name in FILES:
        path = "scripts/toolkit.py" if name == MANAGER else name
        raw = safe(repo, path).read_bytes()
        require(raw.decode("utf-8").strip(), f"{path} 为空")
        data[name] = raw
    return data


def hashes(data):
    return {key: digest(raw) for key, raw in data.items()}


def distribution(repo):
    info = json.loads(safe(repo, "release.json").read_bytes())
    files = manifest(repo)
    require(info["sha256"] == hashes(files), "发布文件损坏或有本地修改，请核对 release.json")
    return files, info["version"]


def skill_index(repo):
    index = {}
    for entry in sorted(safe(repo, "skills").glob("*/SKILL.md")):
        name = entry.parent.name
        require(SLUG.fullmatch(name) and len(name) <= 64, f"技能目录命名错误 {name}")
        body = safe(repo, f"skills/{name}/SKILL.md").read_text(encoding="utf-8")
        match = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", body)
        require(match and match[1] == name and body[match.end():].strip(),
                f"{name} 需要单行 name 与 description 及非空正文")
        desc = match[2].strip().strip("\"'")
        require(desc and len(desc) <= 1024, f"{name} description 无效")
        index[name] = {"description": desc, "path": f"skills/{name}/SKILL.md"}
    require(index, "没有 Skill")
    return encoded(index)


def validate_index(repo, name=None):
    index = json.loads(safe(repo, "skills/index.json").read_bytes())
    require(isinstance(index, dict) and index, "索引为空")
    if name:
        require(name in index, "索引中没有此 Skill，请检查拼写或当前项目的版本")
    for key in ([name] if name else index):
        rel = f"skills/{key}/SKILL.md"
        require(SLUG.fullmatch(key) and index[key]["path"] == rel and safe(repo, rel).is_file(),
                "技能索引或入口损坏")
    return index


@contextmanager
def locked(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.mkdir()
    except FileExistsError:
        raise ValueError("另一次操作可能还在进行，先确认其状态再处理锁目录") from None
    try:
        yield
    finally:
        path.rmdir()


def installed(home):
    raw = read(safe(home, STATE))
    if raw is None:
        return None
    state = json.loads(raw)
    require(isinstance(state, dict) and set(state["sha256"]) == set(FILES)
            and state["repo"] == source_url(state["repo"])
            and isinstance(state["version"], str), "配置损坏，停止写入")
    return state


def snapshot(home):
    return {rel: read(safe(home, rel)) for rel in (*FILES, STATE)}


def changes(current, state):
    return [name for name in FILES if current[name] is None or
            digest(current[name]) != state["sha256"][name]]


def backup(home, before):
    tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = safe(home, f"mycodextoolkit/backups/{tag}")
    target.mkdir(parents=True, mode=0o700)
    present = {name: data for name, data in before.items() if data is not None}
    for name, data in present.items():
        write(target / name, data)
    write(target / "hashes.json", encoded(hashes(present)))
    print("已保存原文件", tag)


def apply(home, before, after):
    if before == after:
        print("内容一致，未改动")
        return
    if any(value is not None for value in before.values()):
        backup(home, before)
    require(snapshot(home) == before, "操作期间本地内容变化，已停止")
    written = []
    try:
        for rel, value in after.items():
            if before[rel] != value:
                written.append(rel)
                write(safe(home, rel), value)
        require(snapshot(home) == after, "安装校验失败")
    except BaseException:
        for rel in reversed(written):
            write(safe(home, rel), before[rel])
        raise


def deploy(home, repo, url, replace=False, preview=False):
    files, version = distribution(repo)
    if preview:
        state = installed(home)
        before = snapshot(home)
        print("目标", home, "版本", version, "来源冲突", bool(state and state["repo"] != url))
        for name, data in files.items():
            print(name, "新增" if before[name] is None else "一致" if before[name] == data
                  else "可更新" if state and digest(before[name]) == state["sha256"][name] else "本地冲突")
        return
    with locked(safe(home, "mycodextoolkit/install.lock")):
        state = installed(home)
        before = snapshot(home)
        if state:
            require(url == state["repo"], "已配置其他来源，不自动切换")
        conflicts = [key for key in FILES if before[key] not in (None, files[key]) and
                     (not state or digest(before[key]) != state["sha256"][key])]
        require(replace or not conflicts,
                f"保留本地改动，未安装。请先比较 {', '.join(conflicts)}，同意备份并替换才用 --replace")
        files[STATE] = encoded({"repo": url, "version": version, "sha256": hashes(files)})
        apply(home, before, files)
    print(f"指南 {version} 校验通过，位置 {home / 'guides'}")
    remind_entry(home)


def remind_entry(home):
    if (home / "AGENTS.override.md").is_file() and (home / "AGENTS.override.md").stat().st_size:
        print("发现 AGENTS.override.md，请核对其中是否包含指南入口")
    elif not (home / "AGENTS.md").is_file():
        print("缺少全局 AGENTS.md，请按 README 启用指南入口")
    else:
        print("全局 AGENTS.md 保持原样，请核对是否已按 README 设置四份指南的入口")


def restore(home, tag, replace):
    require(re.fullmatch(r"\d{8}T\d{12}Z", tag), "备份编号无效")
    with locked(safe(home, "mycodextoolkit/install.lock")):
        base = safe(home, f"mycodextoolkit/backups/{tag}")
        info = json.loads(safe(base, "hashes.json").read_bytes())
        saved = snapshot(base)
        present = {key: value for key, value in saved.items() if value is not None}
        require(info and info == hashes(present), "备份校验失败")
        current = snapshot(home)
        if not replace:
            state = installed(home)
            require(state and not changes(current, state), "当前文件存在变化，请检查后用 --replace 备份并恢复")
        apply(home, current, saved)
        print("已恢复备份", tag)


def parent_git(root):
    for here in (root, *root.parents):
        if os.path.lexists(here / ".git"):
            require(Path(git(root, "rev-parse", "--show-toplevel")).resolve() == here,
                    "不能确认父仓库根目录")
            return here


def protect(root, allow_write):
    parent = parent_git(root)
    if parent is None:
        return
    rel = (root / PROJECT).relative_to(parent).as_posix()
    require(not git(parent, "ls-files", "--", rel), "父仓库已经跟踪工具库，保留暂存区并停止")

    def ignored():
        return check_ignore(parent, rel)

    if ignored():
        return
    require(allow_write, "父仓库尚未排除工具库，获准后使用 project --exclude")
    path = Path(git(parent, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
    common = Path(git(parent, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    require(path == safe(common, "info/exclude") and common == common.resolve(), "Git 排除文件位置异常")
    require(not any(ch in rel for ch in "\r\n\\"), "目录名无法安全写入 Git 排除文件")
    rule = "/" + re.sub(r"([*?\[\]])", r"\\\1", rel) + "/"
    original = read(path)
    data = (original or b"") + ("\n" + rule + "\n").encode()
    require(read(path) == original, "本地排除文件已改变")
    write(path, data)
    try:
        require(ignored(), "排除未生效，请核对项目 .gitignore")
    except BaseException:
        if read(path) == data:
            write(path, original)
        raise


def check_ignore(parent, rel):
    try:
        return bool(git(parent, "check-ignore", "--", rel + "/"))
    except ValueError:
        return False


def project(root, source, *, name=None, readonly=False, exclude=False, update=False, ref=None):
    require(root.is_dir(), "项目不存在，请给出已确认的项目根目录")
    root = root.absolute()
    require(root == root.resolve() and root != root.parent, "请使用真实项目路径，拒绝链接或磁盘根目录")
    for folder in (root, *root.parents):
        require(not ((folder / "skills/index.json").exists() and (folder / "scripts/toolkit.py").exists()),
                "请给出使用工具的项目根，不能嵌套安装")
    require(not (readonly and (exclude or update or ref)), "只读模式不能修改配置、下载或升级")
    require(not os.path.lexists(safe(root, "CodexDir") / ".git") and
            not os.path.lexists(root / "CodexDir/CodexDir/.project-context.json"),
            "CodexDir 属于另一个项目，请先核对项目根")
    if name:
        require(SLUG.fullmatch(name) and len(name) <= 64, "Skill 名称错误")
    dest = safe(root, PROJECT)
    if dest.exists():
        check_source(dest, source)
        require(update or not ref, "已有副本，切换版本请先确认并加 --update")
    else:
        require(not readonly, "只读模式没有可用副本，未创建任何文件")
    protect(root, exclude)
    if not dest.exists():
        dest.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".toolkit-") as temp:
            staged = clone(Path(temp), "kit", source, ref)
            validate_index(staged, name)
            require(not os.path.lexists(dest), "目标已出现，保留现有内容")
            staged.rename(dest)
    elif update:
        require(not git(dest, "status", "--porcelain", "--untracked-files=all"),
                "本地有修改或未跟踪文件，请先保存或合并")
        branch = git(dest, "branch", "--show-current")
        require(branch in ("", "main"), "保留本地分支，请检查分支后手动合并")
        git(dest, "fetch", "--quiet", "origin", "--tags")
        if ref:
            require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]*", ref), "请指定已发布的标签")
            target = git(dest, "rev-parse", "--verify", f"refs/tags/{ref}" + "^{commit}")
        else:
            target = git(dest, "rev-parse", "--verify", "refs/remotes/origin/main")
        git(dest, "merge-base", "--is-ancestor", "HEAD", target)
        listing = json.loads(git(dest, "show", target + ":skills/index.json"))
        require(listing and (not name or name in listing), "目标版本索引无效或没有此 Skill")
        for key, row in listing.items():
            entry = f"skills/{key}/SKILL.md"
            require(SLUG.fullmatch(key) and row["path"] == entry and
                    git(dest, "ls-tree", target, "--", entry).startswith("100644 blob"),
                    "目标版本入口不完整")
        git(dest, "merge", "--ff-only", "--no-overwrite-ignore", target)
    dirty = git(dest, "status", "--porcelain", "--untracked-files=all")
    require(not dirty, "工具库含本地修改，请先检查差异再使用，不自动覆盖")
    index = validate_index(dest, name)
    print("项目版本", head(dest))
    print(dest / (index[name]["path"] if name else "skills/index.json"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_subparsers(dest="action", required=True)
    install = modes.add_parser("install", help="从已确认的本地检出或远端安装")
    install.add_argument("--repo", help="明确指定一个远端地址或本地镜像，默认使用当前源码库的 origin")
    update = modes.add_parser("update", help="更新全局指南和管理工具")
    for cmd in (install, update):
        cmd.add_argument("--ref", help="Git 分支或标签")
        cmd.add_argument("--preview", action="store_true")
        cmd.add_argument("--replace", action="store_true", help="已确认备份并替换本地修改")
    modes.add_parser("check", help="离线核验已安装版本")
    rollback = modes.add_parser("restore", help="恢复指定本机备份")
    rollback.add_argument("tag")
    rollback.add_argument("--replace", action="store_true")
    use = modes.add_parser("project", help="在指定项目查找或按需获取一次")
    use.add_argument("root", type=Path)
    use.add_argument("--skill")
    use.add_argument("--read-only", action="store_true")
    use.add_argument("--exclude", action="store_true", help="授权仅在 Git 本地排除文件中补充工具库路径")
    use.add_argument("--update", action="store_true")
    use.add_argument("--ref", help="首次使用或更新到指定发布标签")
    idx = modes.add_parser("index", help="检查或重建索引与发布清单")
    idx.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    if args.action == "index":
        items = {"skills/index.json": skill_index(ROOT),
                 "release.json": encoded({"version": "1.0.0", "sha256": hashes(manifest(ROOT))})}
        for path, data in items.items():
            if args.write:
                write(safe(ROOT, path), data)
            require(read(safe(ROOT, path)) == data, f"{path} 过期，请运行 index --write")
        print("索引和发布文件一致")
        return
    home = config_home()
    if args.action == "restore":
        return restore(home, args.tag, args.replace)
    state = installed(home)
    if args.action == "install":
        if args.repo:
            url = source_url(args.repo)
        else:
            url = source_url(git(ROOT, "remote", "get-url", "origin"))
            check_source(ROOT, url)
            if not args.ref:
                return deploy(home, ROOT, url, args.replace, args.preview)
    else:
        require(state, "没有安装记录，请先按 README 安装")
        url = state["repo"]
        if args.action == "check":
            changed = changes(snapshot(home), state)
            print("本机版本", state["version"], home, "备份", safe(home, "mycodextoolkit/backups"))
            require(not changed, "缺失或已修改 " + ", ".join(changed))
            print("全部文件一致")
            remind_entry(home)
            return
        if args.action == "project":
            require(not changes(snapshot(home), state), "本机配置不完整或已修改，请先 check 并核对")
            return project(args.root, url, name=args.skill, readonly=args.read_only,
                           exclude=args.exclude, update=args.update, ref=args.ref)
    with tempfile.TemporaryDirectory() as temp:
        repo = clone(Path(temp), "kit", url, args.ref)
        deploy(home, repo, url, args.replace, args.preview)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print("操作中止", "Git 超时" if isinstance(error, subprocess.TimeoutExpired) else error,
              file=sys.stderr)
        sys.exit(1)
