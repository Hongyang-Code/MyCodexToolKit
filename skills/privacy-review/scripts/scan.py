"""Offline review of a directory, a file, or the full Git index. Never print source lines."""

import argparse
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys

MAX_BYTES = 5 * 1024 * 1024
PRIVATE_FILES = {
    ".env", ".netrc", "_netrc", ".npmrc", ".pypirc", ".git-credentials", ".gitconfig",
    "id_rsa", "id_dsa", "id_ed25519", "id_ecdsa", "known_hosts", "authorized_keys",
    "credentials.json", "auth.json", "secrets.json", "secrets.yaml", "secrets.yml",
}
PRIVATE_DIRS = {".ssh", ".aws", ".gnupg", "inputs", "outputs", "codexdir", ".venv"}
RULES = {
    "library-reference": re.compile(r"(?i)\blibfile_[a-z0-9_-]{8,}|\blibrary_file_id\s*[:=]"),
    "private-key": re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY(?: BLOCK)?-----"),
    "token-pattern": re.compile(
        r"(?<![\w-])(?:github_pat_[\w]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|sk-[\w-]{20,}"
        r"|(?:AKIA|ASIA)[A-Z0-9]{16}|xox[baprs]-[\w-]{15,}|AIza[\w-]{30,}"
        r"|eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,})"
    ),
    "authorization": re.compile(r"(?i)\b(?:Bearer|Basic)\s+[a-z0-9+/_.-]{10,}"),
    "url-credentials": re.compile(r"(?i)\b(?:https?|s?ftp|ssh|postgres(?:ql)?|mysql|redis|mongodb(?:\+srv)?)://[^\s/@]+@"),
    "email-or-login": re.compile(r"(?i)(?<![\w.+-])[\w.+-]{1,128}@[\w-]+(?:\.[\w-]+)+"),
    "ssh-login": re.compile(r"(?i)\b(?:ssh|scp|sftp)\s+(?:-\S+\s+)*[\w.-]+@[\w.-]+"),
    "home-path": re.compile(r"(?i)(?:[A-Z]:[/\\]+users[/\\]+|/(?:home|users)/)[\w.-]+"),
    "personal-id": re.compile(r"(?<!\d)(?:1[3-9]\d{9}|\d{6}(?:19|20)\d{9}[\dxX])(?!\d)"),
    "identity-field": re.compile(
        r"""(?i)(?:患者姓名|姓名|病历号|身份证号?|住院号|patient[_ -]?id|手机号|联系电话)["']?\s*[:=：]\s*["']?[\w.-]+"""
    ),
}
ASSIGNMENT = re.compile(
    r"""(?ix)(?<![a-z0-9])(?:[a-z0-9]+[_-]){0,4}(?:pass(?:word|wd)|secret|token|api[_-]?key|access[_-]?key|密码|密钥)"""
    r"""["']?\s*[:=：]\s*(?:["']([^"']+)["']|([^\s,"'{};]+))"""
)
IP_LITERAL = re.compile(r"(?<![\d.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![\d.])")


def categories(line, python_source=False):
    for label, rule in RULES.items():
        if rule.search(line):
            yield label
    for item in ASSIGNMENT.finditer(line):
        value = item[1] or item[2]
        # A Python variable reference or a random run label isn't a literal credential.
        if python_source and item[2] and re.fullmatch(r"[A-Za-z_]\w*(?:\..*|\[.*|\(.*)?", value):
            continue
        if python_source and item[1] and re.match(r"\s*\+\s*secrets\.token_\w+\(", line[item.end():]):
            continue
        if (value.startswith(("$", "<", "os.environ", "os.getenv", "process.env."))
                or value in {"None", "str", "null", "bytes", "REDACTED", "***"}):
            continue
        yield "credential-field"
        break
    for item in IP_LITERAL.finditer(line):
        try:
            ipaddress.IPv4Address(item[0])
        except ValueError:
            continue
        yield "network-address"
        break


def inspect(name, data):
    path = PurePosixPath(name.lower())
    leaf = path.name
    if (leaf in PRIVATE_FILES or (leaf.startswith(".env.") and leaf != ".env.example")
            or path.suffix in {".pem", ".key", ".pfx", ".p12", ".kdbx", ".dcm"}
            or PRIVATE_DIRS.intersection(path.parts[:-1])):
        yield "private-path", 0
    if any(categories(name)):
        yield "sensitive-filename", 0
    if isinstance(data, str):
        yield data, 0
        return
    if data.startswith(b"version https://git-lfs.github.com/spec/v1"):
        yield "review-lfs-object", 0
        return
    try:
        text = data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    except UnicodeError:
        yield "review-encoding-or-binary", 0
        return
    if "\0" in text:
        yield "review-binary", 0
        return
    for line_number, line in enumerate(text.splitlines(), 1):
        for category in categories(line, python_source=path.suffix == ".py"):
            yield category, line_number


def is_link(info):
    # A directory junction on Windows need not be a symbolic link.
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def files(root):
    def walk(path):
        name = path.relative_to(root).as_posix() if path != root else path.name
        info = path.lstat()
        if is_link(info):
            yield name, "review-link"
        elif stat.S_ISDIR(info.st_mode):
            if path.name.lower() in PRIVATE_DIRS:
                yield name, "review-private-directory"
                return
            for child in sorted(path.iterdir()):
                if child.name.lower() not in {".git", "__pycache__"}:
                    yield from walk(child)
        elif not stat.S_ISREG(info.st_mode):
            yield name, "review-special-file"
        elif info.st_size > MAX_BYTES:
            yield name, "review-size"
        else:
            with path.open("rb") as source:
                data = source.read(MAX_BYTES + 1)
            yield name, data if len(data) <= MAX_BYTES else "review-size"

    yield from walk(root)


def staged(root):
    """Use object IDs, not file names, to read exactly the indexed bytes."""
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1")
    base = ["git", "--no-replace-objects", "-c", "core.fsmonitor=false", "-C", str(root)]

    def git(*args):
        return subprocess.check_output(
            [*base, *args], env=env, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
        )

    top = os.fsdecode(git("rev-parse", "--show-toplevel").rstrip(b"\r\n"))
    if not root.samefile(top):
        raise ValueError("expected Git root")
    index = git("ls-files", "--stage", "-z")
    with subprocess.Popen(
        [*base, "cat-file", "--batch"], env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            for record in index.split(b"\0"):
                if not record:
                    continue
                fields, raw_name = record.split(b"\t", 1)
                mode, oid, stage = fields.split()
                name = raw_name.decode("utf-8", "surrogateescape")
                if stage != b"0":
                    raise ValueError("unmerged index")
                if mode not in {b"100644", b"100755"}:
                    yield name, "review-link-or-submodule"
                    continue
                proc.stdin.write(oid + b"\n")
                proc.stdin.flush()
                actual, kind, size = proc.stdout.readline().split()
                if actual != oid or kind != b"blob":
                    raise ValueError("missing blob")
                length = int(size)
                if length > MAX_BYTES:
                    left = length
                    while left:
                        part = proc.stdout.read(min(65536, left))
                        if not part:
                            raise ValueError("truncated blob")
                        left -= len(part)
                    data = "review-size"
                else:
                    data = proc.stdout.read(length)
                if proc.stdout.read(1) != b"\n":
                    raise ValueError("truncated blob")
                yield name, data
        finally:
            proc.stdin.close()
        if proc.wait():
            raise ValueError("Git failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", default=".", type=Path)
    parser.add_argument("--staged", action="store_true", help="inspect the whole Git index at the repository root")
    parser.add_argument("--show-paths", action="store_true", help="display relative paths locally; avoid in shared logs")
    args = parser.parse_args()
    count = findings = 0
    try:
        root = args.path.absolute()
        if any(is_link(p.lstat()) for p in (root, *root.parents)):
            raise ValueError("linked path")
        for count, (name, data) in enumerate(staged(root) if args.staged else files(root), 1):
            location = f"file#{count}"
            if args.show_paths and not any(categories(name)):
                location += " " + json.dumps(name, ensure_ascii=True)
            for category, number in inspect(name, data):
                findings += 1
                if findings <= 100:
                    print(f"{location}:{number} {category}")
    except (OSError, ValueError, subprocess.SubprocessError):
        print("Scan incomplete. Check the target, links, access, Git root and index.", file=sys.stderr)
        return 2
    print(f"Reviewed entries: {count}. Findings: {findings} (first 100 shown). Manual review still required.")
    return int(bool(findings))


if __name__ == "__main__":
    sys.exit(main())
