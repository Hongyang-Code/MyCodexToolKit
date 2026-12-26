"""MyCodexToolKit: bootstrap, guide maintenance and isolated project checkout."""
import argparse
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import difflib
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time

if os.name == "nt":
    import msvcrt
else:
    import fcntl

ROOT = Path(__file__).resolve().parents[1]
GUIDES = tuple(f"guides/{n}.md" for n in ("project", "experiment", "knowledge", "skills"))
MANAGER = "mycodextoolkit/toolkit.py"
STATE = "mycodextoolkit/state.json"
PROJECT = "CodexDir/MyCodexToolKit"
VERSION = "1.1.0"
AGENTS = "AGENTS.md"
HOOK = "mycodextoolkit/session_hook.py"
LEGACY = (*GUIDES, MANAGER)
SOURCES = {**{n: n for n in GUIDES}, HOOK: "scripts/session_hook.py",
           AGENTS: "templates/AGENTS.md", MANAGER: "scripts/toolkit.py"}
FILES = tuple(SOURCES)
PENDING = "mycodextoolkit/pending.json"
TAG = re.compile(r"\d{8}T\d{12}Z")
SEPARATOR = b"\n\n<!-- MyCodexToolKit: managed instructions -->\n"
LANGUAGE = "Always respond in Chinese-simplified"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def config_home():
    path = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    require(path.is_absolute() and path.parent != path, "请使用绝对路径设置 CODEX_HOME，不能使用磁盘根目录")
    # Check the selected directory before resolving any links.
    require(".." not in path.parts, "配置目录请使用规范绝对路径")
    safe(Path(path.anchor), path.relative_to(path.anchor))
    return path.resolve()


def parse(data):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "JSON 字段重复，保留配置")
        return result
    return json.loads(data, object_pairs_hook=unique)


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
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    require(stat.S_ISREG(info.st_mode), f"{path.name} 不是普通文件")
    return path.read_bytes()


def write(path, data, *, expected=..., committed=None):
    current = read(path)
    if expected is not ...:
        require(current == expected, f"{path.name} 已发生变化，保留新内容")
    if current == data:
        return
    if data is None:
        path.unlink()
        if committed is not None:
            committed.append(path)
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
        if path.name == "exclude" and current is not None and os.name != "nt":
            tmp.chmod(stat.S_IMODE(path.stat().st_mode))
        if expected is not ...:
            require(read(path) == expected, f"{path.name} 已发生变化，保留新内容")
        tmp.replace(path)
        if committed is not None:
            committed.append(path)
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
    require(source_url(git(parent, "ls-remote", "--get-url", url)) == url, "Git 地址重写，请核对来源")
    args = ["clone", "--quiet", "--no-local", "--no-recurse-submodules"]
    if ref:
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]*", ref), "版本名无效")
        args.extend(["--branch", ref])
    git(parent, *args, "--", url, name)
    repo = parent / name
    check_source(repo, url)
    if ref and re.fullmatch(r"v\d+\.\d+\.\d+", ref):
        require(head(repo) == git(repo, "rev-parse", "--verify", f"refs/tags/{ref}" + "^{commit}"),
                "分支与发布标签不一致")
    return repo


def manifest(repo):
    data = {}
    for name in FILES:
        path = SOURCES[name]
        source = safe(repo, path)
        require(source.is_file(), f"缺少 {path}，不能生成或安装完整发布包")
        raw = source.read_bytes()
        require(raw.decode("utf-8").strip(), f"{path} 为空")
        data[name] = raw
    return data


def hashes(data):
    return {key: digest(raw) for key, raw in data.items()}


def distribution(repo):
    info = parse(safe(repo, "release.json").read_bytes())
    require(isinstance(info, dict) and isinstance(info.get("version"), str) and info["version"], "发布版本无效")
    files = manifest(repo)
    require(info["sha256"] == hashes(files), "发布文件损坏或有本地修改，请核对 release.json")
    if re.fullmatch(r"\d+\.\d+\.\d+", info["version"]):
        require(f'VERSION = "{info["version"]}"'.encode() in files[MANAGER].splitlines(),
                "清单与管理脚本版本不一致")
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
def locked(path, *, timeout=180, readonly=False):
    """Lock a stable file, never the file being replaced. Close releases even on exit.

    Never unlink the lock file: concurrent waiters must keep referring to the same inode.
    Read-only commands may join an existing lock, but never create one.
    """
    if readonly and not path.exists():
        yield
        return
    if not readonly:
        path.parent.mkdir(parents=True, exist_ok=True)
    require(not path.exists() or path.is_file(), "锁路径异常，请核对旧版锁目录或文件")
    with path.open("rb" if readonly else "a+b") as stream:
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"等待 {path.name} 超时，请检查其他操作，勿删除锁文件") from error
                time.sleep(min(0.05, remaining))
        yield


def installed(home):
    raw = read(safe(home, STATE))
    if raw is None:
        return None
    state = parse(raw)
    require(isinstance(state, dict) and isinstance(state.get("sha256"), dict)
            and isinstance(state.get("repo"), str) and state["repo"] == source_url(state["repo"])
            and isinstance(state.get("version"), str) and state["version"]
            and all(isinstance(h, str) and re.fullmatch("[a-f0-9]{64}", h)
                    for h in state["sha256"].values()), "配置损坏，停止写入")
    keys = set(state["sha256"])
    if keys == set(LEGACY):
        require(state["version"] in ("1.0.0", "1.0.1"), "无法识别的旧版清单")
    else:
        require(keys == set(FILES) and "baseline" in state and
                (state["baseline"] is None or TAG.fullmatch(str(state["baseline"]))),
                "配置缺项或版本未知，保留现有文件")
        require(state.keys() <= {"repo", "version", "sha256", "baseline", "appended", "record_sha256"}
                and type(state.get("appended", False)) is bool
                and state.get("record_sha256") == record_hash(state), "安装记录损坏，保留本地配置")
        if state.get("appended"):
            prefix = original_files(home, state)[AGENTS]
            require(prefix and SEPARATOR not in prefix, "缺少合并前的原始指令，请核对备份")
    return state


def record_hash(state):
    return digest(encoded({k: v for k, v in state.items() if k != "record_sha256"}))


def snapshot(home):
    return {rel: read(safe(home, rel)) for rel in (*FILES, STATE)}


def changes(current, state):
    return [name for name, expected in state["sha256"].items()
            if current[name] is None or digest(current[name]) != expected]


def backup(home, before, tag):
    target = safe(home, f"mycodextoolkit/backups/{tag}")
    target.mkdir(parents=True, mode=0o700)
    present = {name: data for name, data in before.items() if data is not None}
    for name, data in present.items():
        write(safe(target, name), data, expected=None)
    write(target / "hashes.json", encoded(hashes(present)), expected=None)
    write(target / "layout.json", encoded(list(before)), expected=None)
    require(saved_snapshot(home, tag) == before, "备份回读失败")
    print("已保存原文件", tag)


def saved_snapshot(home, tag):
    require(isinstance(tag, str) and TAG.fullmatch(tag), "备份编号无效")
    base = safe(home, f"mycodextoolkit/backups/{tag}")
    info = parse(safe(base, "hashes.json").read_bytes())
    saved = snapshot(base)
    present = {key: value for key, value in saved.items() if value is not None}
    require(info and info == hashes(present), "备份校验失败")
    layout = read(safe(base, "layout.json"))
    if layout is None:
        # Backups produced by 1.0.x did not own AGENTS.md or the optional hook.
        require(set(info) <= set((*LEGACY, STATE)), "备份缺少清单")
        return {k: saved[k] for k in (*LEGACY, STATE)}
    require(parse(layout) == list(saved), "备份清单不匹配")
    return saved


def next_tag():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def fingerprints(files):
    return {k: None if v is None else digest(v) for k, v in files.items()}


def require_idle(home):
    require(read(safe(home, PENDING)) is None, "发现中断的操作，请先用 recover 核验并回滚")


def recover(home):
    with home_lock(home):
        path = safe(home, PENDING)
        raw = read(path)
        require(raw is not None, "没有待恢复的操作")
        log = parse(raw)
        current = snapshot(home)
        tag = log["backup"]
        saved = saved_snapshot(home, tag) if tag is not None else dict.fromkeys(current)
        require(fingerprints(saved) == log["before"] and set(saved) == set(current), "恢复清单损坏")
        now = fingerprints(current)
        if now != log["after"]:
            for name in now:
                require(now[name] in (log["before"][name], log["after"][name]),
                        f"{name} 又有编辑，停止自动恢复")
            for name in reversed(current):
                write(safe(home, name), saved[name], expected=current[name])
            require(snapshot(home) == saved, "回滚未完成，保留恢复记录")
        write(path, None, expected=raw)
        print("已核验并结束中断操作，请重新检查安装状态")


def apply(home, before, after, tag=None):
    require_idle(home)
    if before == after:
        print("内容一致，未改动")
        return
    require(set(before) == set(after), "文件范围变化，停止操作")
    if any(value is not None for value in before.values()):
        tag = tag or next_tag()
        backup(home, before, tag)
    require(snapshot(home) == before, "操作期间本地内容变化，已停止")
    path = safe(home, PENDING)
    journal = encoded({"backup": tag, "before": fingerprints(before), "after": fingerprints(after)})
    write(path, journal, expected=None)
    written = []
    try:
        for rel, value in after.items():
            if before[rel] != value:
                write(safe(home, rel), value, expected=before[rel], committed=written)
        require(snapshot(home) == after, "安装校验失败")
    except BaseException:
        for target in reversed(written):
            rel = target.relative_to(home).as_posix()
            if read(safe(home, rel)) == after[rel]:
                write(target, before[rel], expected=after[rel])
        if snapshot(home) == before:
            write(path, None, expected=journal)
        raise
    write(path, None, expected=journal)


def home_lock(home, readonly=False):
    require(not os.path.lexists(safe(home, "mycodextoolkit/install.lock")),
            "发现旧版安装锁目录，请先核对旧操作和备份")
    return locked(safe(home, "mycodextoolkit/config.lock"), readonly=readonly)


def shadowed(home):
    return bool((read(safe(home, "AGENTS.override.md")) or b"").decode("utf-8-sig").strip())


def describe_diff(name, old, new):
    # Report exact changed ranges, never private lines from a user's configuration.
    lines = difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False)
    for op, a, b, x, y in lines.get_opcodes():
        if op != "equal":
            print(f"{name} {op} 本地第 {a+1} 行起 {b-a} 行，发布版第 {x+1} 行起 {y-x} 行")


def original_files(home, state):
    original = dict.fromkeys((*FILES, STATE))
    if state.get("baseline"):
        original.update(saved_snapshot(home, state["baseline"]))
        if original[STATE] is not None:
            # A migration removes the old managed files, not the user's prior rules.
            previous = parse(original[STATE])
            require(set(previous["sha256"]) == set(LEGACY), "初始备份不是旧版安装")
            for key, h in previous["sha256"].items():
                if original[key] is not None and digest(original[key]) == h:
                    original[key] = None
            original[STATE] = None
    return original


def plan(home, before, state, files, append_agents=False):
    owned = state["sha256"] if state else {}
    template = files[AGENTS]
    require(SEPARATOR not in template, "模板中不应包含本地合并标记")
    if state and state.get("appended"):
        prefix = original_files(home, state)[AGENTS]
        require(prefix and SEPARATOR not in prefix, "缺少合并前的原始指令，请核对备份")
        files[AGENTS] = prefix + SEPARATOR + template
    conflicts = []
    for name, data in files.items():
        old = before[name]
        if old is None or old == data or digest(old) == owned.get(name):
            continue
        if name == AGENTS and name not in owned:
            local = old.decode("utf-8-sig").strip()
            if (not local or local == template.decode("utf-8-sig").strip()
                    or (local.rstrip(".").casefold() == LANGUAGE.casefold()
                        and re.search(r"简体中文|中文简体|Chinese[- ]simplified|Simplified Chinese",
                                      template.decode(), re.I))):
                continue
            if append_agents:
                require(SEPARATOR not in old and template.strip() not in old,
                        "发现已有指令块，不重复追加")
                files[name] = old + SEPARATOR + template
                continue
        conflicts.append(name)
        describe_diff(name, old, data)
    return conflicts


def deploy(home, repo, url, replace=False, preview=False, ref=None, *, append_agents=False, repair=False):
    with home_lock(home, preview):
        require_idle(home)
        state = installed(home)
        if state:
            # GitHub accepts both HTTPS forms. Preserve the old spelling for project remotes.
            previous = state["repo"]
            require(previous == url or (url.startswith("https://github.com/") and
                    previous.removesuffix(".git") == url.removesuffix(".git")),
                    "已配置其他来源，不自动切换")
            url = previous
        blocked = shadowed(home)
        if blocked:
            print("AGENTS.override.md 遮蔽全局指令，请先在本机核对并处理，保留该文件")
            require(preview, "检测到覆盖规则，保留本地配置")
        if repair:
            require(state and AGENTS in state["sha256"], "旧安装请使用新版本的一键命令迁移")
            ref = "v" + state["version"].removeprefix("v")
        if repo is None:
            with tempfile.TemporaryDirectory() as temp:
                files, version = distribution(clone(Path(temp), "kit", url, ref))
        else:
            files, version = distribution(repo)
        if ref and re.fullmatch(r"v\d+\.\d+\.\d+", ref):
            require(ref == "v" + version, "发布标签与版本不一致")
        before = snapshot(home)
        conflicts = plan(home, before, state, files, append_agents)
        if repair:
            require(version == state["version"] and hashes(files) == state["sha256"],
                    "修复来源与安装记录不同，已停止")
        if preview:
            print("目标", home, "版本", version)
            for name, data in files.items():
                print(name, "新增" if before[name] is None else "一致" if before[name] == data
                      else "本地冲突" if name in conflicts else "可更新")
            return
        require(not conflicts or (replace and AGENTS not in conflicts),
                f"保留本地改动，未安装。先比较 {', '.join(conflicts)}。"
                "请本机核对差异并手工合并。仅首次接管且确认规则兼容时可用 --append-agents 保留原文再追加。"
                "其他文件确认备份替换才用 --replace")
        tag = next_tag() if any(v is not None for v in before.values()) else None
        baseline = state["baseline"] if state and "baseline" in state else tag
        record = {"repo": url, "version": version, "sha256": hashes(files), "baseline": baseline}
        if SEPARATOR in files[AGENTS]:
            record["appended"] = True
        record["record_sha256"] = record_hash(record)
        files[STATE] = encoded(record)
        apply(home, before, files, tag)
    print(f"全局配置 {version} 校验通过，位置 {home}。请开启新会话，已有项目副本未改动。")


def require_hook_disabled(home):
    settings = read(safe(home, "hooks.json")) or b""
    require(b"--mycodextoolkit-session-start" not in settings
            and b"mycodextoolkit/session_hook.py" not in settings.replace(b"\\\\", b"/"),
            "请先用 session_hook.py disable 停用钩子，并核对自定义 hooks.json")


def uninstall(home, preview):
    with home_lock(home, preview):
        require_idle(home)
        state = installed(home)
        require(state and AGENTS in state["sha256"], "需要完整的安装记录")
        require_hook_disabled(home)
        before = snapshot(home)
        modified = [name for name in changes(before, state) if before[name] is not None]
        require(not modified, f"保留已编辑文件 {', '.join(modified)}，请先手工核对")
        after = original_files(home, state)
        if preview:
            for key in after:
                if before[key] != after[key]:
                    print("移除" if after[key] is None else "还原", key)
            return
        apply(home, before, after)
        print("已卸载，保留历史备份、锁和所有项目副本")


def restore(home, tag, replace):
    with home_lock(home):
        require_idle(home)
        saved = saved_snapshot(home, tag)
        current = snapshot(home)
        if not replace:
            state = installed(home)
            require(state and not changes(current, state), "当前文件存在变化，请检查后用 --replace 备份并恢复")
            for key in (AGENTS, HOOK):
                if key not in state["sha256"] and key in saved and current[key] not in (None, saved[key]):
                    raise ValueError(f"{key} 为非托管内容，请先核对并明确是否用 --replace 备份恢复")
        # Old snapshots do not cover files introduced later. Restore those from
        # the baseline instead of deleting untracked instructions.
        if AGENTS not in saved:
            state = installed(home)
            prior = original_files(home, state) if state and AGENTS in state["sha256"] else current
            saved = {**prior, **saved}
        if current[HOOK] != saved[HOOK]:
            require_hook_disabled(home)
        apply(home, current, saved)
        print("已恢复备份", tag)


def parent_git(root):
    for here in (root, *root.parents):
        if os.path.lexists(here / ".git"):
            require(Path(git(root, "rev-parse", "--show-toplevel")).resolve() == here,
                    "不能确认父仓库根目录")
            return here


def common_dir(parent):
    common = parent / git(parent, "rev-parse", "--git-common-dir")
    require(common.is_dir() and common == common.resolve(), "Git 公共目录位置异常")
    return common


def protect(root, allow_write):
    parent = parent_git(root)
    if parent is None:
        return
    rel = (root / PROJECT).relative_to(parent).as_posix()
    common = common_dir(parent)
    with locked(safe(common, "mycodextoolkit/exclude.lock"), timeout=30, readonly=not allow_write):
        path = parent / git(parent, "rev-parse", "--git-path", "info/exclude")
        require(path == safe(common, "info/exclude"), "Git 排除文件位置异常")
        require(not git(parent, "ls-files", "--", rel), "父仓库已经跟踪工具库，保留暂存区并停止")
        original = read(path)
        if check_ignore(parent, rel):
            return
        require(allow_write, "父仓库尚未排除工具库，获准后使用 project --exclude")
        require(not any(ch in rel for ch in "\r\n"), "目录名无法安全写入 Git 排除文件")
        rule = ("/" + re.sub(r"([\\*?\[\]])", r"\\\1", rel) + "/").encode()
        raw = original or b""
        require(rule not in raw.splitlines(), "已有排除规则未生效，请核对项目 .gitignore")
        newline = b"\r\n" if raw.endswith(b"\r\n") else b"\n"
        data = raw + (newline if raw and not raw.endswith(b"\n") else b"") + rule + newline
        written = []
        try:
            write(path, data, expected=original, committed=written)
            require(check_ignore(parent, rel), "排除未生效，请核对项目 .gitignore")
        except BaseException:
            if written and read(path) == data:
                write(path, original, expected=data)
            raise


def check_ignore(parent, rel):
    try:
        return bool(git(parent, "check-ignore", "--", "./" + rel + "/"))
    except ValueError:
        return False


def project(root, source, *, name=None, readonly=False, exclude=False, update=False, ref=None, initial_ref=None):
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
    # Hold only the project lock during network I/O. Stage under Git metadata so
    # git add cannot pick up a partial clone, even after an interrupted download.
    parent = parent_git(root)
    if parent is not None:
        key = digest(root.relative_to(parent).as_posix().casefold().encode())[:24]
        lock = safe(common_dir(parent), f"mycodextoolkit/project-{key}.lock")
    else:
        # Use the same lock across profiles. A plain project may later become a Git repo.
        key = digest(os.path.normcase(str(root)).encode())
        lock = safe(Path(tempfile.gettempdir()).resolve(), f"mycodextoolkit-{key}.lock")
    with locked(lock, readonly=readonly):
        # Choose a default only for the initial clone, after acquiring the per-project lock.
        if not (readonly or update or ref or os.path.lexists(safe(root, PROJECT))):
            ref = initial_ref
        checkout(root, source, name, readonly, exclude, update, ref,
                 lock.parent if parent is not None else safe(root, "CodexDir"))


def checkout(root, source, name, readonly, exclude, update, ref, staging):
    dest = safe(root, PROJECT)
    if dest.exists():
        check_source(dest, source)
        if ref and not update:
            require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]*", ref), "版本名无效")
            require(head(dest) == git(dest, "rev-parse", "--verify", ref + "^{commit}"),
                    "已有副本，切换版本请先确认并加 --update")
    else:
        require(not readonly, "只读模式没有可用副本，未创建任何文件")
    protect(root, exclude)
    if not dest.exists():
        dest.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=staging, prefix=".toolkit-") as temp:
            staged = clone(Path(temp), "kit", source, ref)
            validate_index(staged, name)
            protect(root, False)
            require(not os.path.lexists(dest), "目标已出现，保留现有内容")
            try:
                staged.rename(dest)
            except OSError as error:
                if error.errno == errno.EXDEV or getattr(error, "winerror", None) == 17:
                    raise ValueError("Git 公共目录与项目跨卷，无法原子移动副本，未安装") from error
                raise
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
        require(not git(dest, "status", "--porcelain", "--untracked-files=all"),
                "下载期间本地有修改，暂停更新")
        protect(root, False)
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
    install.add_argument("--append-agents", action="store_true", help="确认与原文兼容后，在现有个人指令下追加完整模板")
    modes.add_parser("check", help="离线核验已安装版本")
    modes.add_parser("status", help="离线查看安装、缺失项和备份")
    modes.add_parser("recover", help="核验中断记录并回滚未完成的写入")
    repair = modes.add_parser("repair", help="仅从已安装版本补回缺失文件")
    repair.add_argument("--preview", action="store_true")
    remove = modes.add_parser("uninstall", help="还原原有规则，移除未修改的托管内容")
    remove.add_argument("--preview", action="store_true")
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
        parent = parent_git(ROOT)
        guard = (locked(safe(common_dir(parent), "mycodextoolkit/index.lock"), readonly=not args.write)
                 if parent else nullcontext())
        with guard:
            require(f"配套发布标签 `v{VERSION}`" in safe(ROOT, SOURCES[AGENTS]).read_text(encoding="utf-8"),
                    "请同步模板的配套发布标签和管理程序版本")
            items = {"skills/index.json": skill_index(ROOT),
                     "release.json": encoded({"version": VERSION, "sha256": hashes(manifest(ROOT))})}
            for path, data in items.items():
                if args.write:
                    write(safe(ROOT, path), data)
                require(read(safe(ROOT, path)) == data, f"{path} 过期，请运行 index --write")
            print("索引和发布文件一致")
        return
    home = config_home()
    if args.action == "recover":
        return recover(home)
    if args.action == "uninstall":
        return uninstall(home, args.preview)
    if args.action == "restore":
        return restore(home, args.tag, args.replace)
    with home_lock(home, readonly=True):
        require_idle(home)
        state = installed(home)
        if args.action == "status":
            print("配置目录", home, "版本", state["version"] if state else "未安装")
            if state:
                for name in changes(snapshot(home), state):
                    print("缺失或有本地改动", name)
                if AGENTS not in state["sha256"]:
                    print("旧版清单，请用新版本一键命令迁移")
            backups = safe(home, "mycodextoolkit/backups")
            if backups.is_dir():
                print("可用备份", *(p.name for p in sorted(backups.iterdir()) if TAG.fullmatch(p.name)))
            if shadowed(home):
                print("AGENTS.override.md 遮蔽全局指令")
            return
        if args.action in ("check", "project"):
            require(state, "没有安装记录，请先按 README 安装")
            changed = changes(snapshot(home), state)
    if args.action == "repair":
        require(state, "没有安装记录，请重新使用一键命令")
        return deploy(home, None, state["repo"], preview=args.preview, repair=True)
    if args.action == "install":
        if args.repo:
            url = source_url(args.repo)
        else:
            url = source_url(git(ROOT, "remote", "get-url", "origin"))
            check_source(ROOT, url)
            if not args.ref:
                return deploy(home, ROOT, url, args.replace, args.preview, append_agents=args.append_agents)
    else:
        require(state, "没有安装记录，请先按 README 安装")
        url = state["repo"]
        if args.action == "check":
            print("本机版本", state["version"], home, "备份", safe(home, "mycodextoolkit/backups"))
            require(not changed, "缺失或已修改 " + ", ".join(changed))
            require(AGENTS in state["sha256"], "旧版清单，请用新版本一键命令迁移")
            require(not shadowed(home), "AGENTS.override.md 遮蔽全局指令，未启用")
            print("全部文件一致")
            return
        if args.action == "project":
            require(not changed, "本机配置不完整或已修改，请先 check 并核对")
            return project(args.root, url, name=args.skill, readonly=args.read_only,
                           exclude=args.exclude, update=args.update, ref=args.ref,
                           initial_ref="v" + state["version"].removeprefix("v"))
    deploy(home, None, url, args.replace, args.preview, args.ref,
           append_agents=getattr(args, "append_agents", False))


if __name__ == "__main__":
    # Redirected pipes can default to a legacy code page on Windows.
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print("操作中止", "Git 超时" if isinstance(error, subprocess.TimeoutExpired) else error,
              file=sys.stderr)
        sys.exit(1)
