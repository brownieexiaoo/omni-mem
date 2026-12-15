#!/usr/bin/env python3
"""Check Git snapshots or local files without displaying matching content."""

from __future__ import annotations

import argparse
import codecs
import errno
import json
import os
import re
import stat
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

try:
    from omni_mem_core import is_forbidden_name as _core_forbidden_name
except ImportError:
    _core_forbidden_name = None

MAX_BYTES = 5 * 1024 * 1024
MAX_LINK_BYTES = 4096
LARGE_FILE_ALLOWLIST = {"docs/omni-mem-promo.mp4"}
FORBIDDEN_NAMES = {
    ".aws", ".docker", ".env", ".envrc", ".git", ".git-credentials", ".gnupg",
    ".kube", ".netrc", ".npmrc", ".pypirc", ".ssh", "auth.json",
    "credentials.json", "credentials.yaml", "credentials.yml",
    "id_dsa", "id_ecdsa", "id_ed25519", "id_rsa",
}
FORBIDDEN_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks")
# Match literal values, not a call or a string concatenation in source code.
_ASSIGNMENT = (
    r"""["']?\s*(?:=(?!=)|:)\s*"""
    r"""(?:(?:"([^"]+)"|'([^']+)')(?!\s*\+\s*["'])"""
    r"""|(?![\w.]+\(\s*$)([^\s"'`,;]+))"""
)
RULES = {
    "private_key_block": re.compile(r"-----BEGIN (?:(?:RSA|EC|DSA|OPENSSH|PGP|ENCRYPTED) )?PRIVATE KEY(?: BLOCK)?-----"),
    "openai_key": re.compile(
        r"sk-(?:(?:proj|live|test|svcacct)-([A-Za-z0-9_-]{20,})|"
        r"(?!ant-|proj-|live-|test-|svcacct-)([A-Za-z0-9_-]{20,}))"
    ),
    "anthropic_key": re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    "github_token": re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"),
    "aws_access_key": re.compile(r"(?:AKIA|ASIA)[A-Z0-9]{16}"),
    "google_api_key": re.compile(r"AIza[A-Za-z0-9_-]{35}"),
    "slack_token": re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    "huggingface_token": re.compile(r"hf_[A-Za-z0-9]{20,}"),
    "stripe_key": re.compile(r"[sr]k_live_[A-Za-z0-9]{16,}"),
    "jwt_token": re.compile(r"eyJ[A-Za-z0-9_-]{7,}(?:\.[A-Za-z0-9_-]{10,}){2}"),
    "bearer_token": re.compile(r"\bBearer\s+([A-Za-z0-9._~+/-]+=*)", re.I),
    "dsn_with_password": re.compile(
        r"\b(?:postgres(?:ql)?|mysql|mariadb|rediss?|mongodb(?:\+srv)?|amqps?)://"
        r"[^:/@\s]+:([^@/\s]{6,})@[^/\s?#]+", re.I
    ),
    "http_with_password": re.compile(
        r"\bhttps?://[^:/@\s?#]+:([^@/\s?#]+)@[^/\s?#]+", re.I
    ),
    "password_assignment": re.compile(
        r"(?:\b|_)(?:password|passwd|pwd)" + _ASSIGNMENT, re.I
    ),
    "generic_secret_assignment": re.compile(
        r"(?:\b|_)(?:api[-_]?key|secret[-_]?(?:access[-_]?)?key|client[-_]?secret|webhook[-_]?secret|"
        r"(?:secret|access|refresh|auth|bearer)[-_]?token|private[-_]?key|token|secret)" + _ASSIGNMENT, re.I
    ),
}
PLACEHOLDER_RE = re.compile(
    r"(?:your|example|sample|placeholder|dummy)(?:[-_](?:api[-_]key|key|token|secret|password)(?:[-_]here)?)?"
    r"|changeme|redacted|x{3,}|\*{3,}|<[\w.-]+>|\$\{[A-Za-z_]\w*\}|\{\{\s*[\w.]+\s*\}\}", re.I
)


def _local_artifact(path: Path) -> bool:
    parts = path.as_posix().casefold().split("/")
    if "telemetry" in parts:
        return path.as_posix() != "demo/vault/telemetry/events-2026-12.jsonl"
    if "dashboard" in parts and parts[-1].endswith((".html", ".json")):
        return path.as_posix() not in {"dashboard/template.html", "dashboard/demo.html"}
    return any(
        part in {".bootstrap", ".omni-mem-state", ".omni-mem-local"}
        or re.fullmatch(r"\.?(?:omni-mem[-.])?bootstrap[-_.](?:state|manifest)(?:\.json)?", part)
        for part in parts
    )


def forbidden(path: Path) -> bool:
    for part in path.parts:
        name = part.casefold()
        if (
            (_core_forbidden_name is not None and _core_forbidden_name(part))
            or name in FORBIDDEN_NAMES
            or name.startswith(".env.")
            or name.endswith(FORBIDDEN_SUFFIXES)
        ):
            return True
    return False


def diverse(value: str) -> bool:
    return any(c.isdigit() for c in value) or (
        any(c.islower() for c in value) and any(c.isupper() for c in value)
    )


def content_rules(line: str) -> Iterator[str]:
    if len(line) < 5:  # Three-letter name, separator and one character.
        return
    for rule, pattern in RULES.items():
        for match in pattern.finditer(line):
            if rule == "openai_key" and not diverse(match[match.lastindex]):
                continue
            if rule in {"bearer_token", "dsn_with_password", "http_with_password",
                        "password_assignment", "generic_secret_assignment"}:
                value = match[match.lastindex]
                if PLACEHOLDER_RE.fullmatch(value):
                    continue
                if rule == "bearer_token" and len(value) < 24:
                    continue
                if rule == "generic_secret_assignment" and (
                    len(value) < 16 or not (diverse(value) or any(c in value for c in "+/="))
                ):
                    continue
            yield rule
            break


def git(root: Path, *args: str) -> bytes:
    # Git diagnostics can quote input or blob data. Only propagate failure status.
    return subprocess.run(
        ["git", "--no-replace-objects", "--literal-pathspecs", *args], cwd=root,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
    ).stdout


def default_root() -> Path:
    try:
        return Path(os.fsdecode(git(Path.cwd(), "rev-parse", "--show-toplevel").removesuffix(b"\n")))
    except (FileNotFoundError, subprocess.CalledProcessError):
        return Path(__file__).resolve().parent.parent


def paths(raw: bytes) -> Iterator[Path]:
    for name in raw.split(b"\0"):
        if name:
            yield Path(os.fsdecode(name))


def changed_paths(root: Path, commit: str | None) -> Iterator[Path]:
    # Treat renames as delete/add; T also catches regular-file -> symlink changes.
    command = ("diff-tree", "--no-commit-id", "-r", "--root", "-m") if commit else ("diff", "--cached")
    raw = git(root, *command, "--name-status", "-z", "--no-renames", "--diff-filter=ACMRT",
              *([commit] if commit else []), "--")
    fields = raw.split(b"\0")
    for i in range(1, len(fields), 2):
        yield Path(os.fsdecode(fields[i]))


def entry(root: Path, path: Path, commit: str | None) -> tuple[bytes, str] | None:
    if commit:
        raw = git(root, "ls-tree", "-z", commit, "--", str(path))
    else:
        raw = git(root, "ls-files", "-s", "-z", "--", str(path))
    metadata, _, name = raw.partition(b"\0")[0].partition(b"\t")
    if name != os.fsencode(path):
        return None  # Missing path or implicit directory in the index.
    mode, _, oid = metadata.split()
    return mode, oid.decode("ascii") if commit else f":0:{path}"


def blob(root: Path, obj: str, commit: str | None) -> bytes:
    if commit:
        return git(root, "cat-file", "-p", obj)
    return git(root, "show", "--no-textconv", obj, "--")


def push_commits(root: Path, remote_name: str | None = None) -> Iterator[str]:
    if remote_name and remote_name.startswith("-"):
        raise ValueError("Invalid remote name")
    for line in sys.stdin:
        if not line.strip():
            continue
        _, local, _, remote = line.split()
        for oid in (local, remote):
            if not re.fullmatch(r"[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?", oid):
                raise ValueError("Invalid push input")
        if not local.strip("0"):
            continue
        if not remote.strip("0"):
            known = []
            if remote_name:
                known = git(
                    root, "for-each-ref", "--format=%(objectname)", f"refs/remotes/{remote_name}/"
                ).decode("ascii").splitlines()
            if known:
                revisions = git(root, "rev-list", local, "--not", *known)
            else:
                revisions = git(root, "rev-list", local)
        else:
            revisions = git(root, "rev-list", f"{remote}..{local}")
        yield from revisions.decode("ascii").splitlines()


@contextmanager
def parent_fd(root: Path, path: Path) -> Iterator[int]:
    """Pin each directory without following links, including replaced tracked directories."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor or root, flags)
    try:
        for part in path.parent.parts:
            if part == path.anchor:
                continue
            if part == "..":
                raise ValueError("Unsafe parent path")
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


class Guard:
    def __init__(self, root: Path, max_bytes: int):
        self.root = root
        self.max_bytes = max_bytes
        self.findings: list[dict] = []
        self.commit: str | None = None

    def report(self, path: Path, rule: str, reason: str, line: int = 1) -> None:
        name = str(path)
        if any(content_rules(name)):
            name = "[redacted]"
        finding = {"path": name, "line": line, "rule_id": rule, "reason": reason}
        if self.commit:
            finding["commit"] = self.commit
        self.findings.append(finding)

    def check_metadata(self, path: Path, size: int) -> bool:
        blocked = forbidden(path)
        if blocked:
            self.report(path, "forbidden_filename", "Forbidden path component")
        if _local_artifact(path):
            self.report(path, "local_artifact", "Local-only file")
            blocked = True
        for rule in content_rules(str(path)):
            self.report(path, rule, "Possible exposed credential in path")
            blocked = True
        if size > self.max_bytes and path.as_posix() not in LARGE_FILE_ALLOWLIST:
            self.report(path, "large_file", "File exceeds size limit")
            blocked = True
        return not blocked

    def check_text(self, path: Path, text: str) -> None:
        if "omni-mem-snapshot/v1" in text and re.search(r'"source_label"\s*:\s*"local"', text):
            self.report(path, "local_artifact", "Local dashboard export")
        for number, line in enumerate(text.splitlines(), 1):
            for rule in content_rules(line):
                self.report(path, rule, "Possible exposed credential", number)

    def check_content(self, path: Path, data: bytes) -> None:
        if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
            text = data.decode("utf-32", errors="replace")
        elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            text = data.decode("utf-16", errors="replace")
        elif b"\0" in data:
            return
        else:
            text = data.decode("utf-8", errors="replace")
        self.check_text(path, text)

    def link_safe(self, path: Path, target: Path, *, disk: bool) -> bool:
        # Resolve each hop in the same snapshot, never via the checkout for Git blobs.
        current = (self.root / path).parent
        if not target.is_absolute() and not current.is_relative_to(self.root):
            return False
        hops = 0
        while True:
            if forbidden(target):
                return False
            if target.is_absolute():
                if not target.is_relative_to(self.root):
                    return False
                current, target = self.root, target.relative_to(self.root)
            for index, part in enumerate(target.parts):
                if part == "..":
                    current = current.parent
                    if not current.is_relative_to(self.root):
                        return False
                    continue
                candidate = current / part
                if disk:
                    try:
                        link = os.readlink(candidate)
                    except OSError as exc:
                        if exc.errno not in {errno.ENOENT, errno.EINVAL, errno.ENOTDIR}:
                            raise
                        current = candidate
                        continue
                else:
                    item = entry(self.root, candidate.relative_to(self.root), self.commit)
                    if not item or item[0] != b"120000":
                        current = candidate
                        continue
                    if int(git(self.root, "cat-file", "-s", item[1])) > MAX_LINK_BYTES:
                        return False
                    link = os.fsdecode(blob(self.root, item[1], self.commit))
                hops += 1
                if hops > 40 or not link or "\0" in link:
                    return False
                target = Path(link, *target.parts[index + 1:])
                break
            else:
                return current.is_relative_to(self.root)

    def scan_disk(self, path: Path, *, tracked: bool = False) -> None:
        if path.is_relative_to(self.root):
            path = path.relative_to(self.root)
        try:
            with parent_fd(self.root, path) as parent:
                info = os.lstat(path.name, dir_fd=parent)
                allowed = self.check_metadata(path, info.st_size)
                if stat.S_ISLNK(info.st_mode):
                    if allowed:
                        target = Path(os.readlink(path.name, dir_fd=parent))
                        if not self.link_safe(path, target, disk=True):
                            self.report(path, "unsafe_symlink", "Forbidden or external link target")
                elif allowed and stat.S_ISREG(info.st_mode):
                    if info.st_nlink != 1:
                        self.report(path, "unsafe_hardlink", "File has multiple links")
                        return
                    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                    fd = os.open(path.name, flags, dir_fd=parent)
                    try:
                        opened = os.fstat(fd)
                        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
                            self.report(path, "unsafe_path", "File replaced before read")
                            return
                        if opened.st_nlink != 1:
                            self.report(path, "unsafe_hardlink", "File link count changed")
                            return
                        data = os.read(fd, info.st_size + 1)
                    finally:
                        os.close(fd)
                    if len(data) != info.st_size:
                        raise ValueError("File changed during scan")
                    self.check_content(path, data)
                elif allowed and not (tracked and stat.S_ISDIR(info.st_mode)):
                    raise ValueError("Not a regular file")
        except FileNotFoundError:
            if not tracked:
                raise
        except OSError as exc:
            if exc.errno not in {errno.ENOTDIR, errno.ELOOP}:
                raise
            self.report(path, "unsafe_symlink", "Unsafe parent path")

    def scan_snapshot(self, commit: str | None = None, *, entire_tree: bool = False) -> None:
        self.commit = commit
        if entire_tree and commit:
            names = paths(git(self.root, "ls-tree", "-r", "--name-only", "-z", commit))
        else:
            names = changed_paths(self.root, commit)
        for path in dict.fromkeys(names):
            item = entry(self.root, path, commit)
            if item is None:
                raise ValueError("Missing Git entry")
            mode, obj = item
            if mode == b"160000":  # Gitlink, not a file blob.
                continue
            size = int(git(self.root, "cat-file", "-s", obj))
            allowed = self.check_metadata(path, size)
            if mode == b"120000" and allowed:
                # A Git symlink is a blob, potentially much larger than a valid OS link.
                data = blob(self.root, obj, commit) if size <= MAX_LINK_BYTES else b""
                if not data or b"\0" in data or not self.link_safe(path, Path(os.fsdecode(data)), disk=False):
                    self.report(path, "unsafe_symlink", "Forbidden or external link target")
            elif allowed:
                self.check_content(path, blob(self.root, obj, commit))

    def scan(self, args: argparse.Namespace) -> None:
        if args.files:
            base = args.repo.absolute() if args.repo else self.root
            for path in args.files:
                if path.is_relative_to(base):
                    path = path.relative_to(base)
                self.scan_disk(path)
        elif args.worktree:
            names = git(self.root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
            for path in paths(names):
                self.scan_disk(path, tracked=True)
        elif args.commit_msg:
            self.check_text(
                Path("[commit message]"),
                sys.stdin.buffer.read().decode("utf-8", errors="replace"),
            )
        elif args.pre_push:
            for commit in dict.fromkeys(push_commits(self.root, args.remote)):
                self.scan_snapshot(commit)
        elif args.commits is not None or args.all_history:
            rev = "HEAD" if args.all_history else args.commits
            commits = git(self.root, "rev-list", "--end-of-options", rev, "--").decode("ascii").splitlines()
            for index, commit in enumerate(commits):
                self.scan_snapshot(commit, entire_tree=args.all_history and index == 0)
        else:
            self.scan_snapshot()


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse's default error strings echo user input.
        if "--json" in sys.argv:
            print(json.dumps({"ok": False, "error": "Invalid arguments", "findings": []}))
            self.exit(2)
        super().error("Invalid arguments; see --help")


def main() -> int:
    parser = Parser(description="Check for sensitive paths, secrets and oversized files")
    parser.add_argument("--repo", type=Path, help="Repository root")
    parser.add_argument("--remote", help="Destination remote name for --pre-push")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES, help="File size limit (default: 5 MiB)")
    parser.add_argument("--json", action="store_true", help="Emit a redacted JSON report")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--staged", action="store_true", help="Check staged changes (default)")
    modes.add_argument("--worktree", action="store_true", help="Check tracked and non-ignored untracked files")
    modes.add_argument("--commit-msg", action="store_true", help="Read a Git commit message from stdin")
    modes.add_argument("--commits", metavar="RANGE", help="Check changes in a Git revision range")
    modes.add_argument("--pre-push", action="store_true", help="Read Git pre-push updates from stdin")
    modes.add_argument("--all-history", action="store_true", help="Check HEAD and its entire history")
    modes.add_argument("--files", type=Path, nargs="+", help="Check files on disk, relative to the repo")
    args = parser.parse_args()
    if args.max_bytes < 0:
        parser.error("Invalid size")
    try:
        guard = Guard((args.repo or default_root()).resolve(strict=True), args.max_bytes)
        guard.scan(args)
    except (OSError, ValueError, RuntimeError, OverflowError, subprocess.CalledProcessError):
        if args.json:
            print(json.dumps({"ok": False, "error": "Scan failed", "findings": []}))
        else:
            print("secret-guard: scan failed; check repository, revisions and file access", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps({"ok": not guard.findings, "findings": guard.findings}))
    else:
        for item in guard.findings:
            prefix = f"{item['commit']}:" if "commit" in item else ""
            name = json.dumps(item["path"], ensure_ascii=False)[1:-1]
            print(f"{prefix}{name}:{item['line']}: {item['rule_id']}: {item['reason']}")
    return int(bool(guard.findings))


if __name__ == "__main__":
    raise SystemExit(main())
