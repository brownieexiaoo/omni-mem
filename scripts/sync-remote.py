#!/usr/bin/env python3
"""Synchronize the private omni-mem Git repository without forcing updates."""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import fnmatch
import ipaddress
import json
import os
import socket
import subprocess
import sys
import urllib.parse
from pathlib import Path

sys.dont_write_bytecode = True
from omni_mem_core import resolve_root


class SyncError(Exception):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


def send_macos_notification(title: str, subtitle: str, body: str) -> None:
    script = (
        'on run argv\n'
        'display notification (item 3 of argv) with title (item 1 of argv) '
        'subtitle (item 2 of argv)\n'
        'end run'
    )
    try:
        subprocess.run(["/usr/bin/osascript", "-e", script, title, subtitle, body],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        pass


def log(args: argparse.Namespace, message: str) -> None:
    prefix = "[dry-run] " if args.dry_run else ""
    line = f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {prefix}{message}"
    print(line, flush=True)
    # launchd already redirects stdout to this file.
    if not os.path.samestat(os.fstat(1), os.fstat(args.log.fileno())):
        print(line, file=args.log, flush=True)


def _parse_scutil_proxy(output: str) -> tuple[dict[str, str], list[str]]:
    values: dict[str, str] = {}
    exceptions: list[str] = []
    in_exceptions = False
    for raw in output.splitlines():
        line = raw.strip()
        if line.startswith("ExceptionsList : <array>"):
            in_exceptions = True
            continue
        if in_exceptions:
            if line == "}":
                in_exceptions = False
                continue
            if " : " in line:
                _, _, item = line.partition(" : ")
                if item.strip():
                    exceptions.append(item.strip())
            continue
        if " : " in line:
            key, _, val = line.partition(" : ")
            values[key.strip()] = val.strip()
    return values, exceptions


def _host_bypassed(host: str, exceptions: list[str], exclude_simple: bool) -> bool:
    host_lower = host.strip("[]").rstrip(".").casefold()
    if not host_lower:
        return True
    if exclude_simple and "." not in host_lower and ":" not in host_lower:
        return True
    ip_obj = None
    try:
        ip_obj = ipaddress.ip_address(host_lower)
    except ValueError:
        pass
    for entry in exceptions:
        rule = entry.strip().rstrip(".").casefold()
        if not rule:
            continue
        if "/" in rule and ip_obj is not None:
            try:
                if ip_obj in ipaddress.ip_network(rule, strict=False):
                    return True
            except ValueError:
                pass
            continue
        if rule.startswith(".") and (host_lower == rule[1:] or host_lower.endswith(rule)):
            return True
        if fnmatch.fnmatchcase(host_lower, rule):
            return True
    return False


def inherit_macos_proxy(
    remote_url: str,
    env: dict[str, str] | None = None,
    scutil_output: str | None = None,
) -> None:
    target_env = os.environ if env is None else env
    parsed = urllib.parse.urlsplit(remote_url)
    if parsed.scheme.casefold() not in {"http", "https"} or not parsed.hostname:
        return
    has_all = bool(target_env.get("all_proxy") or target_env.get("ALL_PROXY"))
    has_http = has_all or bool(target_env.get("http_proxy") or target_env.get("HTTP_PROXY"))
    has_https = has_all or bool(target_env.get("https_proxy") or target_env.get("HTTPS_PROXY"))
    if has_http and has_https and has_all:
        return
    if scutil_output is None:
        if not Path("/usr/sbin/scutil").is_file():
            return
        try:
            result = subprocess.run(
                ["/usr/sbin/scutil", "--proxy"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, errors="replace", timeout=5, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return
        if result.returncode:
            return
        scutil_output = result.stdout
    values, exceptions = _parse_scutil_proxy(scutil_output)
    if _host_bypassed(parsed.hostname, exceptions, values.get("ExcludeSimpleHostnames") == "1"):
        return
    if not has_http and values.get("HTTPEnable") == "1" and values.get("HTTPProxy") and values.get("HTTPPort"):
        target_env["HTTP_PROXY"] = f"http://{values['HTTPProxy']}:{values['HTTPPort']}"
    if not has_https and values.get("HTTPSEnable") == "1" and values.get("HTTPSProxy") and values.get("HTTPSPort"):
        target_env["HTTPS_PROXY"] = f"http://{values['HTTPSProxy']}:{values['HTTPSPort']}"
    if not has_all and values.get("SOCKSEnable") == "1" and values.get("SOCKSProxy") and values.get("SOCKSPort"):
        target_env["ALL_PROXY"] = f"socks5h://{values['SOCKSProxy']}:{values['SOCKSPort']}"


def git(
    repo: Path,
    *command: str,
    check: bool = True,
    capture: bool = True,
    timeout: int | None = 60,
) -> subprocess.CompletedProcess:
    # Never forward Git diagnostics, remote URLs or hook output to the sync log.
    try:
        result = subprocess.run(
            ["git", *command], cwd=repo, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            text=True, errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise SyncError(f"git {command[0]} timed out; check network or proxy") from None
    if check and result.returncode:
        raise SyncError(f"git {command[0]} failed; check repository configuration and access")
    return result


def guard(repo: Path, *mode: str, message: str | None = None) -> None:
    result = subprocess.run(
        [sys.executable, str(repo / "scripts" / "secret-guard.py"), "--repo", str(repo), "--json", *mode],
        cwd=repo, input=message, stdin=subprocess.DEVNULL if message is None else None,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace",
    )
    if result.returncode:
        if result.returncode == 1:
            try:
                payload = json.loads(result.stdout)
            except ValueError:
                payload = None
            if isinstance(payload, dict) and payload.get("ok") is False and payload.get("findings"):
                raise SyncError(f"secret-guard {mode[0]} blocked sync; review locally", 4)
        raise SyncError(f"secret-guard {mode[0]} failed; check the guard installation")


def ref(repo: Path, name: str) -> str:
    return git(repo, "rev-parse", "--verify", "--quiet", name, check=False).stdout.strip()


def pending_changes(repo: Path) -> int:
    status = git(repo, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all").stdout
    # Neither autostash nor add -A can preserve an index-only version of a file.
    seen: set[str] = set()
    rows = [row for row in status.split("\0") if row]
    for row in rows:
        path = row[3:]
        if (row[0] not in " ?" and row[1] != " ") or path in seen:
            raise SyncError("partially staged changes; reconcile the index before syncing")
        seen.add(path)
    return len(rows)


def pull(args: argparse.Namespace, tracking: str) -> None:
    repo = args.repo
    upstream = f"refs/remotes/{tracking}"
    has_head = bool(ref(repo, "HEAD"))
    if has_head and git(repo, "rev-list", "--merges", "-1", f"{upstream}..HEAD").stdout:
        raise SyncError("local merge commits would be rewritten; local state preserved, merge manually", 3)
    pending_changes(repo)
    before = ref(repo, "refs/stash")
    # fetch_and_pull already fetched refs/remotes/<tracking>; run rebase locally with no network timeout.
    if has_head:
        result = git(repo, "rebase", "--autostash", upstream,
                     check=False, capture=False, timeout=None)
    else:
        result = git(repo, "merge", "--ff-only", upstream,
                     check=False, capture=False, timeout=None)
    if result.returncode:
        abort = git(repo, "rebase", "--abort", check=False, capture=False, timeout=None)
        if abort.returncode and any((repo / ".git" / m).exists() for m in ("rebase-merge", "rebase-apply")):
            log(args, "rebase --abort did not complete; check git status before retrying")
    # Git can return success even when reapplying the autostash conflicted.
    kept = ref(repo, "refs/stash") != before
    if kept:
        log(args, "autostash kept; inspect git stash list before resolving conflicts")
    if result.returncode or kept or git(repo, "ls-files", "--unmerged", timeout=None).stdout:
        raise SyncError("pull/rebase conflict or failure; sync stopped, inspect git status", 3)


def fetch_and_pull(args: argparse.Namespace, tracking: str) -> str | None:
    """Return the comparison ref, None for a new branch, or '' for an unseen dry-run tip."""
    repo, remote, branch = args.repo, args.remote, args.branch
    heads = git(repo, "ls-remote", "--heads", remote, f"refs/heads/{branch}").stdout
    if not heads:
        log(args, "remote branch does not exist yet; skipping pull")
        return None
    if args.dry_run:
        log(args, "would fetch remote branch")
        tip = heads.split()[0]
        if ref(repo, f"refs/remotes/{tracking}") != tip:
            if git(repo, "cat-file", "-e", tip, check=False).returncode:
                log(args, "remote tip not fetched; would pull --rebase --autostash if behind")
                return ""
            tracking = tip
    else:
        git(repo, "fetch", remote, branch, capture=False)
        if ref(repo, f"refs/remotes/{tracking}") != ref(repo, "FETCH_HEAD"):
            raise SyncError("fetch did not update the remote-tracking branch; check fetch refspec")
    if not ref(repo, "HEAD") or int(git(repo, "rev-list", "--count", f"HEAD..{tracking}").stdout):
        if args.dry_run:
            log(args, "would pull --rebase --autostash")
        else:
            pull(args, tracking)
    return tracking


def commit_changes(args: argparse.Namespace) -> bool:
    repo = args.repo
    count = pending_changes(repo)
    if not count:
        return False
    action = "auto-sync" if args.auto else "sync memory"
    message = f"chore(sync): {action} from {socket.gethostname()} {dt.date.today()}"
    if not args.auto and args.message is not None:
        message = args.message
    guard(repo, "--commit-msg", message=message)
    if args.dry_run:
        guard(repo, "--staged")
        log(args, f"{count} dirty file(s); would git add -A, check staged changes and commit")
        return True
    guard(repo, "--worktree")
    saved_tree = git(repo, "write-tree").stdout.strip()
    git(repo, "add", "-A")
    try:
        guard(repo, "--staged")
    except (SyncError, OSError):
        git(repo, "read-tree", saved_tree, check=False, capture=False)
        raise
    git(repo, "commit", "-m", message, capture=False)
    log(args, "committed local changes")
    return True


def _check_push_destination(repo: Path, remote: str, fetch_url: str) -> None:
    destinations = git(repo, "remote", "get-url", "--push", "--all", remote).stdout.splitlines()
    if len(destinations) != 1 or not destinations[0].strip():
        raise SyncError("sync requires exactly one private push destination; check remote configuration")
    if destinations[0] != fetch_url:
        raise SyncError("push destination must match the fetch URL; check remote configuration")


def sync(args: argparse.Namespace, git_dir: Path) -> str:
    repo, remote, branch = args.repo, args.remote, args.branch
    markers = ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD")
    if any((git_dir / marker).exists() for marker in markers) or git(repo, "ls-files", "--unmerged").stdout:
        raise SyncError("merge, rebase, cherry-pick or unresolved conflict in progress; resolve first", 3)
    if git(repo, "symbolic-ref", "-q", "HEAD", check=False).stdout.strip() != f"refs/heads/{branch}":
        raise SyncError("wrong branch or detached HEAD; switch to the requested branch first")
    if remote.startswith("-") or branch.startswith("-"):
        raise SyncError("invalid remote or branch name")
    remote_url_proc = git(repo, "remote", "get-url", remote, check=False)
    if remote_url_proc.returncode:
        if args.dry_run:
            guard(repo, "--worktree")
            return "remote not configured yet; worktree check passed; configure with git remote add"
        raise SyncError("remote not configured; use git remote add <name> <private-url> first")
    fetch_url = remote_url_proc.stdout.removesuffix("\n")
    if not args.pull_only:
        _check_push_destination(repo, remote, fetch_url)
    inherit_macos_proxy(fetch_url)
    # Even a pull-only rebase can persist local edits in an autostash.
    guard(repo, "--worktree")
    base = fetch_and_pull(args, f"{remote}/{branch}")
    if args.pull_only:
        return "pull-only complete; no commit or push"

    changed = commit_changes(args)
    has_head = bool(ref(repo, "HEAD"))
    if not has_head and not changed:
        return "no local commits; nothing to push"
    if base and has_head:
        outgoing = f"{base}..HEAD"
        if int(git(repo, "rev-list", "--count", outgoing).stdout):
            guard(repo, "--commits", outgoing)
        elif not (args.dry_run and changed):
            return "up to date, nothing to push"
    elif has_head:
        guard(repo, "--all-history")
    if args.dry_run:
        return "would push after checking outgoing commits" if base != "" else "would push if ahead after pull"
    if git(repo, "remote", "get-url", remote).stdout.removesuffix("\n") != fetch_url:
        raise SyncError("fetch URL changed during sync; check remote configuration")
    _check_push_destination(repo, remote, fetch_url)
    if git(repo, "push", "-u", remote, branch, check=False, capture=False).returncode:
        raise SyncError("push failed; local commits retained, check remote access and retry", 5)
    return "sync complete; pushed local commits"


def run(args: argparse.Namespace) -> str:
    repo = args.repo
    if git(repo, "rev-parse", "--show-toplevel").stdout.rstrip("\n") != str(repo):
        raise SyncError("--repo must be the Git worktree root")
    git_dir = repo / git(repo, "rev-parse", "--git-dir").stdout.rstrip("\n")
    with (git_dir / "omni-mem-sync.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SyncError("sync locked; another sync is already running", 6) from None
        return sync(args, git_dir)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, help="Git worktree root (default: omni-mem root)")
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--branch", default="main")
    parser.add_argument("--auto", action="store_true", help="Nightly sync; notify on errors")
    parser.add_argument("--pull-only", action="store_true", help="Fetch and rebase only")
    parser.add_argument("--dry-run", action="store_true", help="Check and print the plan without updating Git")
    parser.add_argument("-m", "--message", help="Manual sync commit message")
    parser.add_argument("--log-file", type=Path, default=Path("~/Library/Logs/omni-mem-sync.log"))
    parser.add_argument("--no-notify", action="store_true")
    parser.add_argument("--notify-on-error", action="store_true")
    parser.add_argument("--notify-always", action="store_true")
    args = parser.parse_args()
    os.environ.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", PYTHONDONTWRITEBYTECODE="1")
    code = 0
    try:
        path = resolve_root(args.log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as args.log:
            try:
                root = resolve_root(args.repo)
                if not root.is_dir():
                    if args.repo is not None or os.environ.get("OMNI_MEM_DIR") or (Path.home() / ".omni-mem").is_symlink():
                        raise SyncError("configured memory directory unavailable; check --repo, OMNI_MEM_DIR or mount")
                    root = Path(__file__).resolve().parent.parent
                args.repo = root
                message = run(args)
            except SyncError as exc:
                code, message = exc.code, str(exc)
            except (OSError, ValueError):
                code, message = 2, "cannot access repository or run sync commands"
            log(args, message)
    except (OSError, ValueError):
        code, message = 2, "cannot open or write sync log"
        print(message, file=sys.stderr)

    notify = args.notify_always or (code and (args.auto or args.notify_on_error))
    if notify and not args.no_notify and code != 6:
        if code == 4:
            send_macos_notification("omni-mem 同步拦截", "密钥守卫阻止提交", "请在本地运行密钥守卫检查后重试")
        elif code == 3:
            send_macos_notification("omni-mem 同步中止", "合并或变基需要人工处理", "已保留本地改动，请检查仓库状态")
        else:
            send_macos_notification("omni-mem 同步", "同步失败" if code else "同步完成", message)
    return code


if __name__ == "__main__":
    sys.exit(main())
