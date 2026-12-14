#!/usr/bin/env python3
"""Install or uninstall macOS launchd auto-sync LaunchAgents for omni-mem."""

from __future__ import annotations

import argparse
import errno
import os
import plistlib
import re
import stat
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from xml.parsers.expat import ExpatError

sys.dont_write_bytecode = True

STD_PATH = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin")
JOBS = (
    ("local.omni-mem.sync-nightly", ("--auto",), {"StartCalendarInterval": {"Hour": 23, "Minute": 0}}, False),
    ("local.omni-mem.sync-login", ("--pull-only", "--notify-on-error"), {}, True),
)
MAX_PLIST_BYTES = 1024 * 1024
LAUNCHCTL_NOT_FOUND = 113
_PY_NAME_RE = re.compile(r"python(?:\d+(?:\.\d+)*)?", re.IGNORECASE)
_PATH_RE = re.compile(r"^(?:\t|  |    )path\s*=\s*(.+?)\s*$", re.MULTILINE)
_ARGS_RE = re.compile(r"^(\t|  |    )arguments\s*=\s*\{(?:\r?\n(.*?))?\r?\n\1\}\s*$", re.MULTILINE | re.DOTALL)


def _run(cmd: list[str], *, env: dict[str, str] | None = None, capture: bool = False) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.PIPE if capture else subprocess.DEVNULL, text=True, errors="replace", env=env, check=False,
        )
    except FileNotFoundError:
        raise RuntimeError(f"{cmd[0]} is not available in PATH") from None
    except OSError as exc:
        raise RuntimeError(f"failed to run {cmd[0]}: {exc}") from None


def build_specs(repo: Path, home: Path, python_exe: str) -> list[tuple[str, Path, list[str], bytes]]:
    py_dir = Path(python_exe).parent
    entries = (str(py_dir), *STD_PATH) if py_dir.is_dir() else STD_PATH
    log_path = str(home / "Library/Logs/omni-mem-sync.log")
    base = {"EnvironmentVariables": {"PATH": ":".join(dict.fromkeys(entries))}, "StandardOutPath": log_path, "StandardErrorPath": log_path}
    sync_script, launch_dir, specs = str(repo / "scripts/sync-remote.py"), home / "Library/LaunchAgents", []
    for label, mode_args, extra, run_at_load in JOBS:
        tail = [sync_script, "--repo", str(repo), *mode_args]
        payload = {"Label": label, "ProgramArguments": [python_exe, *tail], **extra, **base, "RunAtLoad": run_at_load}
        specs.append((label, launch_dir / f"{label}.plist", tail, plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=False)))
    return specs


def check_install_prereqs(repo: Path) -> None:
    git_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return _run(["git", "-C", str(repo), *args], env=git_env, capture=True)
    if (top := git("rev-parse", "--show-toplevel")).returncode != 0 or top.stdout.rstrip("\r\n") != str(repo):
        raise RuntimeError(f"not a Git repository root: {repo}")
    if not (sync_script := repo / "scripts/sync-remote.py").is_file():
        raise RuntimeError(f"missing sync script: {sync_script}")
    if (br := git("symbolic-ref", "-q", "HEAD")).returncode != 0 or br.stdout.strip() != "refs/heads/main":
        raise RuntimeError("current branch must be 'main'; switch to main before installing")
    if (rm := git("remote")).returncode != 0 or "origin" not in {line.strip() for line in rm.stdout.splitlines()}:
        raise RuntimeError("Git remote 'origin' is not configured")
    if (hk := git("config", "--get", "core.hooksPath")).returncode not in (0, 1) or hk.stdout.rstrip("\r\n") != ".githooks":
        raise RuntimeError("Git core.hooksPath must be '.githooks'; run: git config core.hooksPath .githooks")
    for name in ("pre-commit", "commit-msg", "pre-push"):
        hook = repo / ".githooks" / name
        if not hook.is_file() or not os.access(hook, os.X_OK):
            raise RuntimeError(f"Git hook must exist and be executable: {hook}")


def _read_plist(path: Path) -> bytes | None:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return None
    except OSError as exc:
        msg = f"conflict: {path} is a symlink or directory" if exc.errno in (errno.ELOOP, errno.EISDIR) else f"cannot inspect {path}: {exc.strerror or exc}"
        raise RuntimeError(msg) from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_PLIST_BYTES:
            raise RuntimeError(f"conflict: {path} is not a regular plist file")
        with os.fdopen(fd, "rb") as handle:
            fd = -1
            return handle.read()
    finally:
        if fd >= 0:
            os.close(fd)


def _query_job(domain: str, label: str) -> str | None:
    proc = _run(["launchctl", "print", f"{domain}/{label}"], capture=True)
    if proc.returncode == 0:
        return proc.stdout
    err = (proc.stderr or "").casefold()
    # macOS prefixes even a missing service with "Bad request.".
    if proc.returncode == LAUNCHCTL_NOT_FOUND and "could not find service" in err:
        return None
    raise RuntimeError(f"launchctl print failed for {domain}/{label} (exit {proc.returncode})")


def inspect_job(domain: str, label: str, path: Path, tail: list[str], python_exe: str) -> tuple[bytes | None, bool]:
    def matches(prog: object) -> bool:
        if not isinstance(prog, list) or len(prog) != len(tail) + 1 or prog[1:] != tail or not isinstance(prog[0], str) or not prog[0]:
            return False
        exe = Path(prog[0])
        return exe.is_absolute() and (prog[0] == python_exe or bool(_PY_NAME_RE.fullmatch(exe.name)))

    if (raw := _read_plist(path)) is not None:
        try:
            data = plistlib.loads(raw)
        except (plistlib.InvalidFileException, ExpatError, ValueError, TypeError):
            raise RuntimeError(f"conflict: {path} is not a valid plist") from None
        if not isinstance(data, dict) or data.get("Label") != label or "Program" in data or not matches(data.get("ProgramArguments")):
            raise RuntimeError(f"conflict: {path} belongs to another repository or program")

    if (output := _query_job(domain, label)) is None:
        return raw, False
    if raw is None:
        raise RuntimeError(f"conflict: launchd job {label} is already loaded without a matching plist")
    if (pm := _PATH_RE.search(output)) is None:
        raise RuntimeError(f"conflict: cannot confirm plist path for loaded launchd job {label}")
    try:
        svc = Path(pm.group(1))
        same = svc.is_absolute() and ".." not in svc.parts and not svc.is_symlink() and svc.resolve() == path.resolve()
    except (OSError, RuntimeError):
        same = False
    if not same:
        raise RuntimeError(f"conflict: loaded launchd job {label} points to another plist")
    if (am := _ARGS_RE.search(output)) is None:
        raise RuntimeError(f"conflict: cannot confirm arguments for loaded launchd job {label}")
    if not matches([line.strip() for line in (am.group(2) or "").splitlines() if line.strip()]):
        raise RuntimeError(f"conflict: loaded launchd job {label} belongs to another repository or program")
    return raw, True


def write_plist(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Close the private staging file before replacing the plist. No directory
    # cleanup can then fail between the replacement and recording the write.
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".omni-mem-sync.", delete=False)
    staged = Path(tmp.name)
    try:
        with tmp:
            tmp.write(data)
        staged.replace(path)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def manage_sync(repo: Path, home: Path, python_exe: str, *, uninstall: bool, dry_run: bool) -> None:
    if sys.platform != "darwin":
        raise RuntimeError(f"unsupported platform '{sys.platform}': macOS is required")
    if not uninstall:
        check_install_prereqs(repo)
    domain, checked, errors = f"gui/{os.getuid()}", [], []
    for label, path, tail, rendered in build_specs(repo, home, python_exe):
        try:
            checked.append((label, path, rendered, *inspect_job(domain, label, path, tail, python_exe)))
        except RuntimeError as exc:
            errors.append(str(exc))
    if errors:
        raise RuntimeError("\n".join(errors))
    if not uninstall and not dry_run:
        (home / "Library/Logs").mkdir(parents=True, exist_ok=True)

    def bootout(label: str, *, announce: bool = False) -> None:
        if dry_run:
            print(f"[dry-run] launchctl bootout {domain}/{label}")
            return
        p = _run(["launchctl", "bootout", f"{domain}/{label}"])
        if p.returncode != 0:
            try:
                still_loaded = _query_job(domain, label) is not None
            except RuntimeError as exc:
                raise RuntimeError(f"launchctl bootout failed for {domain}/{label} (exit {p.returncode}); {exc}") from None
            if still_loaded:
                raise RuntimeError(f"launchctl bootout failed for {domain}/{label} (exit {p.returncode})")
        if announce:
            print(f"[unloaded] {domain}/{label}")

    def bootstrap(label: str, path: Path) -> None:
        proc = _run(["launchctl", "bootstrap", domain, str(path)])
        if proc.returncode:
            raise RuntimeError(f"launchctl bootstrap failed for {label} (exit {proc.returncode})")

    started: set[str] = set()
    written: set[str] = set()

    def restore_job(label: str, path: Path, previous: bytes | None, was_loaded: bool) -> None:
        # If bootout fails, keep the matching plist so uninstall can retry.
        if label in started:
            bootout(label)
        if label in written:
            if previous is None:
                path.unlink(missing_ok=True)
            else:
                write_plist(path, previous)
        # A failed write leaves the original plist in place. Reload it directly.
        if was_loaded:
            bootstrap(label, path)

    with ExitStack() as rollback:
        for label, path, rendered, raw, loaded in checked:
            if uninstall:
                if loaded:
                    bootout(label, announce=True)
                if raw is not None:
                    if not dry_run:
                        path.unlink(missing_ok=True)
                    print(f"[dry-run] remove {path}" if dry_run else f"[removed] {path}")
                elif not loaded:
                    print(f"[ok] not installed: {label}")
                continue

            if dry_run:
                print(rendered.decode("utf-8"), end="")
            if raw == rendered and loaded:
                print(f"[ok] launchctl {label}")
                continue
            if loaded:
                bootout(label)
            if dry_run:
                if raw != rendered:
                    print(f"[dry-run] write {path}")
                print(f"[dry-run] launchctl bootstrap {domain} {path}")
                continue

            rollback.callback(restore_job, label, path, raw, loaded)
            if raw != rendered:
                write_plist(path, rendered)
                written.add(label)
            bootstrap(label, path)
            started.add(label)
            print(f"[loaded] {domain}/{label}")
        rollback.pop_all()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install or uninstall macOS launchd auto-sync LaunchAgents.")
    parser.add_argument("--dry-run", action="store_true", help="Preview LaunchAgents and launchctl actions without changes.")
    parser.add_argument("--uninstall", action="store_true", help="Unload and remove only LaunchAgents owned by this repo.")
    args = parser.parse_args(argv)
    try:
        if sys.version_info < (3, 9) or not sys.executable:
            raise RuntimeError("Python 3.9+ with a valid sys.executable is required")
        manage_sync(Path(__file__).resolve().parent.parent, Path.home().absolute(), os.path.abspath(sys.executable), uninstall=args.uninstall, dry_run=args.dry_run)
    except (OSError, RuntimeError) as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
