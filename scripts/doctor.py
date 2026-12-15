#!/usr/bin/env python3
"""Read-only checks for an omni-mem vault and its local client installation."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
import bootstrap
import omni_mem_core as core
from omni_mem_mcp import DEFAULT_PROTOCOL, SERVER_NAME


def check_vault(root: Path, errors: list[str], warnings: list[str]) -> None:
    today = dt.date.today()
    agents = core.parse_agents(root)
    ledger = core.parse_ledger(root, today, check_paths=False)
    inbox = core.parse_inbox_file(root / "inbox.md", ledger["project_keys"], root=root, include_hits=False)
    hits, hit_warnings = core.collect_latest_hits(inbox["entries"], core.archived_inbox_entries(root), today=today)
    profile = core.parse_profile(root, today, hits)
    playbooks = core.parse_playbooks(root, today, hits)
    problems, advice = core.collect_diagnostics(agents, profile, ledger, inbox, playbooks, hit_warnings)
    # Diagnostics can include private project keys and filenames. Only report fixed labels and counts.
    for name, result in (("AGENTS.md", agents), ("profile.md", profile), ("ledger.md", ledger), ("inbox.md", inbox)):
        if not result["exists"]:
            errors.append(f"{name}: missing, unsafe or unreadable")
    if playbooks["errors"]:
        errors.append(f'playbooks: {len(playbooks["errors"])} unsafe or unreadable entries')
    if any(len(entries) > 1 for entries in core.index_active_rules(profile, playbooks).values()):
        errors.append("duplicate active rule IDs in profile or playbooks")
    if problems and not errors:
        errors.append(f"vault: {len(problems)} structural errors")
    if advice:
        warnings.append(f"vault: {len(advice)} advisories; see weekly-check.py --dry-run")


def check_links(home: Path, root: Path, code_root: Path, errors: list[str], warnings: list[str]) -> None:
    local = home / ".omni-mem"
    installed = os.path.lexists(local)
    if not installed:
        warnings.append("~/.omni-mem: not installed")
    elif (core.is_forbidden_path(local) or core.resolve_root(local) != root or not local.is_dir()
          or local.lstat().st_uid != os.getuid()):
        errors.append("~/.omni-mem: wrong target or owner")
    if root.stat().st_uid != os.getuid():
        errors.append("vault: not owned by the current user")

    code_link = home / bootstrap.CODE_LINK
    code_installed = os.path.lexists(code_link)
    if not code_installed:
        warnings.append("~/.local/share/omni-mem: not installed")
    elif (core.is_forbidden_path(code_link) or core.resolve_root(code_link) != code_root
          or not code_link.is_dir() or code_link.lstat().st_uid != os.getuid()):
        errors.append("~/.local/share/omni-mem: wrong target or owner")

    skill = home / bootstrap.SHARED
    if not os.path.lexists(skill) and not skill.parent.is_symlink():
        (errors if (installed or code_installed) else warnings).append("shared Skill: not installed")
    elif (not (skill.is_symlink() or skill.parent.is_symlink()) or core.is_forbidden_path(skill)
          or core.resolve_root(skill) != code_root / bootstrap.SKILL or not skill.is_file()):
        errors.append("shared Skill: broken or foreign link")

    if not (root / ".git").exists():
        warnings.append("core.hooksPath: standalone vault, no local Git checkout")
    else:
        try:
            hooks = bootstrap.hooks_path(root)
        except RuntimeError:
            errors.append("core.hooksPath: unreadable or ambiguous local setting")
        else:
            if hooks is None:
                warnings.append("core.hooksPath: not configured locally")
            else:
                expected_dir = code_root / ".githooks"
                hooks_target = bootstrap.expand_for_home(hooks, home)
                if not hooks_target.is_absolute():
                    hooks_target = root / hooks_target
                if (core.is_forbidden_path(hooks_target)
                        or core.resolve_root(hooks_target) != expected_dir
                        or not (expected_dir / "pre-commit").is_file()
                        or (expected_dir / "pre-commit").is_symlink()):
                    errors.append("core.hooksPath: expected hooks resolving to code_root/.githooks with pre-commit")

    if root != code_root and (os.path.lexists(root / "scripts") or os.path.lexists(root / ".githooks")):
        warnings.append("vault: separated vault still contains scripts/ or .githooks/")


def configured_command(client: str, text: str) -> tuple[str, list[str]]:
    if client == "codex":
        name, _, fields, args = bootstrap.codex_fields(text)
        if not name or "command" not in fields:
            raise ValueError
        return (bootstrap.toml_string(text[slice(*fields["command"])]),
                [bootstrap.toml_string(token.group()) for token in args])
    _, servers, name = bootstrap.json_server(client, text)
    if name not in servers:
        raise ValueError
    return bootstrap.mcp_args(client, servers[name])


def check_client(client: str, home: Path, root: Path, code_root: Path, errors: list[str]) -> None:
    config = home / bootstrap.CLIENT_FILES[client]
    entry = config.parent / "AGENTS.md"
    try:
        bootstrap.check_parent(home, entry)
        if entry.is_symlink():
            valid = core.resolve_root(entry) == root / "AGENTS.md" and entry.is_file()
        else:
            text = bootstrap.read_text(entry) or ""
            span = bootstrap.managed_span(text)
            valid = span and text[slice(*span)] == bootstrap.BLOCK
        if not valid:
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        errors.append(f"{client}: missing or incorrect AGENTS.md link or managed block")
    try:
        bootstrap.check_parent(home, config)
        text = bootstrap.read_text(config)
        if text is None:
            raise ValueError
        command, args = configured_command(client, text)
        if not bootstrap.interpreter_exists(command):
            raise ValueError
        if not args or not Path(args[0]).is_absolute() or core.resolve_root(args[0]) != code_root / bootstrap.SCRIPT:
            raise ValueError
        if not (code_root / bootstrap.SCRIPT).is_file():
            raise ValueError
        if "--agent" in args and args[args.index("--agent") + 1:][:1] != [client]:
            raise ValueError
        if "--root" in args and (args[-1] == "--root" or core.resolve_root(args[args.index("--root") + 1]) != root):
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        errors.append(f"{client}: invalid MCP configuration, Python interpreter or script path")


def smoke_mcp(home: Path, root: Path) -> bool:
    # Never execute a command from a client config or from a supplied data directory.
    server = Path(__file__).resolve().with_name(bootstrap.SCRIPT.name)
    if server.is_symlink() or not server.is_file() or core.is_forbidden_path(server):
        return False
    requests = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": DEFAULT_PROTOCOL,
         "capabilities": {}, "clientInfo": {"name": "doctor", "version": "1"}}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
        {"id": 3, "method": "tools/call", "params": {"name": "get_profile", "arguments": {}}},
    ]
    wire = "".join(json.dumps({"jsonrpc": "2.0", **request}) + "\n" for request in requests)
    result = subprocess.run([sys.executable, "-B", "-s", str(server), "--root", str(root), "--no-telemetry"],
                            input=wire.encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
                            env={"HOME": str(home), "PATH": os.defpath, "PYTHONUTF8": "1"})
    if result.returncode:
        raise RuntimeError("MCP process failed")
    try:
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        if [r["id"] for r in replies] != [1, 2, 3] or any(r["jsonrpc"] != "2.0" for r in replies):
            return False
        info, listing, profile = [r["result"] for r in replies]
        return (info["serverInfo"]["name"] == SERVER_NAME and info["protocolVersion"] == DEFAULT_PROTOCOL
                and any(tool["name"] == "get_profile" for tool in listing["tools"])
                and not profile.get("isError")
                and isinstance(json.loads(profile["content"][0]["text"])["markdown"], str))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return False


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--root", type=Path, help="Vault to inspect (defaults to OMNI_MEM_DIR or HOME/.omni-mem)")
    parser.add_argument("--code-root", type=Path, default=Path(__file__).resolve().parent.parent,
                        help="Code repository root (defaults to this repository)")
    parser.add_argument("--clients", default="auto", help="auto or CSV: " + ",".join(bootstrap.CLIENT_FILES))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    errors, warnings = [], []
    status = 0
    try:
        home = core.resolve_root(args.home)
        clients = bootstrap.clients_for(home, args.clients)
        code_root = core.resolve_root(args.code_root)
        env_vault = os.environ.get("OMNI_MEM_DIR", "").strip()
        root = core.resolve_root(args.root or env_vault or home / ".omni-mem")
        if not code_root.is_dir():
            errors.append("code root: missing or not a directory")
        if not root.is_dir():
            errors.append("vault: missing or not a directory")
        if root.is_dir() and code_root.is_dir():
            check_vault(root, errors, warnings)
            check_links(home, root, code_root, errors, warnings)
            for client in clients:
                check_client(client, home, root, code_root, errors)
            if not smoke_mcp(home, root):
                errors.append("MCP stdio: initialize, tools/list or get_profile failed")
        status = int(bool(errors))
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError):
        errors.append("invalid paths, client selection or local runtime failure")
        status = 2
    if args.json:
        print(json.dumps({"ok": status == 0, "errors": errors, "warnings": warnings}, ensure_ascii=False))
    else:
        for message in warnings:
            print(f"[warning] {message}")
        for message in errors:
            print(f"[error] {message}")
        if not status:
            print("[ok] Vault diagnostics and MCP stdio: initialize, tools/list, get_profile")
    return status


if __name__ == "__main__":
    sys.exit(main())
