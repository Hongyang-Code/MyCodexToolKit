"""Optional Codex SessionStart hint. The event path never imports the manager."""
import json
import os
from pathlib import Path
import stat
import sys

EVENT = "SessionStart"
FLAG = "--mycodextoolkit-session-start"
SCRIPT = "mycodextoolkit/session_hook.py"
DESCRIPTION = "MyCodexToolKit SessionStart"
HINT = (
    "首次处理项目时按全局 AGENTS.md 和 guides/project.md 核对实际根、历史选择和配置有效性。"
    "独立子项目不继承父项目选择。已启用或拒绝不重复问，损坏不当作缺失。"
    "确无配置和明确选择时，即使只读也主动问 A 启用、B 不启用、C 本次跳过。"
    "普通非项目问答、明确免问和无人值守任务不问。本次跳过或未回答不代选、不追问、不阻塞原任务。"
    "只读不写入、下载、安装或改 Git。"
)


def kind(path):
    """Metadata only. Never read project text into the hook's developer context."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
        raise ValueError("不使用链接或目录联接")
    return info.st_mode


def probe():
    # Codex runs the command in the session cwd. Never follow paths from stdin.
    root = Path.cwd()
    for _ in range(8):
        folder = root / "CodexDir"
        mode = kind(folder)
        if mode is not None:
            if not stat.S_ISDIR(mode):
                raise ValueError
            mode = kind(folder / ".project-context.json")
            if mode is not None:
                if not stat.S_ISREG(mode):
                    raise ValueError
                return "发现候选项目配置，尚未验证内容及归属。"
        if root == root.parent or kind(root / ".git") is not None:
            break
        root = root.parent
    return "启动目录附近未见项目配置，须在实际项目核实。"


def session_start():
    try:
        event = json.loads(sys.stdin.buffer.read(65537))
    except (ValueError, RecursionError):
        return
    if not isinstance(event, dict) or event.get("hook_event_name") != EVENT or \
            event.get("source") not in ("startup", "clear"):
        return
    try:
        result = probe()
    except (OSError, ValueError):
        result = "项目配置探测未完成，请核查，不推断为首次使用。"
    print(json.dumps({"hookSpecificOutput": {"hookEventName": EVENT, "additionalContext": result + HINT}}))


def definition(script):
    # Pin the interpreter. An untrusted project must not implicitly supply Python modules.
    args = (str(Path(sys.executable).resolve()), str(script))
    if any(not text.isprintable() for text in args):
        raise ValueError("解释器或脚本路径含不可打印字符")
    if os.name == "nt":
        # PowerShell invocation. Reject ambiguous punctuation, including smart quotes.
        if any(any(char in text for char in "'\"‘’“”\u0060%&!|<>^") for text in args):
            raise ValueError("请使用不含 Shell 特殊字符的路径")
        command = f"& '{args[0]}' -IBS '{args[1]}' {FLAG}"
    else:
        from shlex import quote
        command = f"{quote(args[0])} -IBS {quote(args[1])} {FLAG}"
    return {"matcher": "^(startup|clear)$",
            "hooks": [{"type": "command", "command": command, "timeout": 2}]}


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("hooks.json 有重复键，未修改")
    return result


def parse(raw):
    if raw is None:
        return {"description": DESCRIPTION, "hooks": {}}
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        if not isinstance(doc, dict) or not isinstance(doc.get("hooks", {}), dict):
            raise ValueError
        for groups in doc.get("hooks", {}).values():
            if not isinstance(groups, list):
                raise ValueError
            for group in groups:
                if not isinstance(group, dict) or not isinstance(group.get("hooks"), list) or \
                        not all(isinstance(h, dict) for h in group["hooks"]):
                    raise ValueError
        json.dumps(doc, allow_nan=False)
    except (ValueError, RecursionError) as error:
        raise ValueError("hooks.json 格式异常，未修改，请先人工核对") from error
    return doc


def references_script(group):
    for handler in group["hooks"]:
        for key in ("command", "commandWindows", "command_windows"):
            command = handler.get(key)
            if isinstance(command, str) and (FLAG in command or SCRIPT in command.replace("\\", "/")):
                return True
    return False


def manage(kit, action):
    home = kit.config_home()
    with kit.home_lock(home, readonly=action == "status"):
        if action != "status":
            kit.require_idle(home)
        script = kit.safe(home, SCRIPT)
        path = kit.safe(home, "hooks.json")
        mode = kind(path)
        if mode is not None and not stat.S_ISREG(mode):
            raise ValueError("hooks.json 不是普通文件")
        raw = path.read_bytes() if mode is not None else None
        doc = parse(raw)
        events = doc.setdefault("hooks", {})
        groups = events.setdefault(EVENT, [])
        expected = definition(script)
        # Do not adopt a modified command, another interpreter or a duplicate registration.
        mentions = [group for entries in events.values() for group in entries
                    if references_script(group)]
        if mentions and (mentions != [expected] or expected not in groups):
            raise ValueError("发现重复、不同解释器或手改的会话钩子，保留现状，请核对 hooks.json")
        if action == "enable":
            state = kit.installed(home)
            if not state or not script.is_file() or \
                    state["sha256"].get(SCRIPT) != kit.digest(script.read_bytes()):
                raise ValueError("请先检查并修复已安装的会话脚本")
        if action == "status" or (action == "enable" and mentions) or (action == "disable" and not mentions):
            print("已注册，是否信任及执行请在 Codex 核对" if mentions else "未注册")
            return
        if action == "enable":
            groups.append(expected)
            data = kit.encoded(doc)
        else:
            original = {"description": DESCRIPTION, "hooks": {EVENT: [expected]}}
            groups.remove(expected)
            if not groups:
                del events[EVENT]
            # Delete only the byte-identical, entirely tool-generated file.
            data = None if raw == kit.encoded(original) else kit.encoded(doc)
        if raw is not None:
            backup = kit.safe(home, "mycodextoolkit/hook-backups/" + kit.digest(raw) + ".json")
            if kind(backup) is None:
                kit.write(backup, raw, expected=None)
            if not stat.S_ISREG(kind(backup) or 0) or backup.read_bytes() != raw:
                raise ValueError("备份核验失败，已停止")
        kit.write(path, data, expected=raw)
        print("已注册，请在 Codex 审查并信任该钩子" if action == "enable" else "已取消注册")


def main():
    if sys.argv[1:] == [FLAG]:
        return session_start()
    import argparse
    import importlib.util
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("enable", "disable", "status"))
    args = parser.parse_args()
    manager = Path(__file__).resolve().with_name("toolkit.py")
    if not stat.S_ISREG(kind(manager) or 0):
        raise ValueError("缺少同目录管理脚本")
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("toolkit", manager)
    kit = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = kit
    spec.loader.exec_module(kit)
    manage(kit, args.action)


if __name__ == "__main__":
    # Redirected pipes can default to a legacy code page on Windows.
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        print("操作中止", error, file=sys.stderr)
        sys.exit(1)
