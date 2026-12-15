#!/usr/bin/env python3
"""Connect an omni-mem code repo and Markdown vault to local agents on macOS or Linux."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import dataclass, field
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from typing import Callable
from xml.parsers.expat import ExpatError
from xml.sax.saxutils import escape

sys.dont_write_bytecode = True
from omni_mem_core import is_forbidden_name, is_forbidden_path, resolve_root, safe_read_bytes
from omni_mem_mcp import CLIENT_CONFIG, SERVER_NAME, TOOLS

CLIENT_FILES = {client: Path(path[2:]) for client, path in CLIENT_CONFIG.items()}
EXISTING_NAMES = (SERVER_NAME, "omni-mem")
CODE_LINK = Path(".local/share/omni-mem")
SKILL = Path("skills/omni-mem/SKILL.md")
SHARED = Path(".agents") / SKILL
SKILLS = Path(".gemini/config/skills.json")
MANIFEST = Path(".config/omni-mem/bootstrap-manifest.json")
MANIFEST_SCHEMA_VERSION = 2
SCRIPT = Path("scripts/omni_mem_mcp.py")
VAULT_TEMPLATE = Path("templates/vault")
WEEKLY = "weekly-check"
JOBS = {WEEKLY: Path(f"Library/LaunchAgents/local.omni-mem.{WEEKLY}.plist")}
START = "<!-- omni-mem:start -->"
END = "<!-- omni-mem:end -->"
BLOCK = f"{START}\n请先读取并遵循 `~/.omni-mem/AGENTS.md` 中的共享记忆规则。\n{END}"
DOCS = "OMNI_MEM_DOCS_ROOT"


def clients_for(home: Path, selection: str) -> list[str]:
    if selection == "auto":
        return [name for name, path in CLIENT_FILES.items() if os.path.lexists(home / path.parent)]
    names = dict.fromkeys(name.strip() for name in selection.split(","))
    if not names.keys() <= CLIENT_FILES.keys():
        raise ValueError("--clients must be auto or a subset of " + ",".join(CLIENT_FILES))
    return list(names)


def expand_for_home(raw: str, home: Path | None) -> Path:
    if home is not None:
        if raw == "~":
            return home
        if raw.startswith("~/"):
            return home / raw[2:]
    return Path(raw).expanduser()


def load_guard():
    path = Path(__file__).resolve().with_name("secret-guard.py")
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError
        spec = importlib.util.spec_from_file_location("_omni_mem_secret_guard", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        rules = module.content_rules
        list(rules(""))
    except Exception:
        raise RuntimeError("cannot load secret-guard.py; no changes made") from None

    def check(text: str) -> None:
        config_secret = re.compile(
            r"""(?:^\s*|[{,]\s*)["']?(?:[A-Za-z0-9_-]*[_-])?(?:api[-_]?key|secret[-_]?(?:access[-_]?)?key|"""
            r"""client[-_]?secret|webhook[-_]?secret|(?:secret|access|refresh|auth|bearer)[-_]?token|"""
            r"""private[-_]?key|password|passwd|pwd|authorization|cookie|token|secret)["']?\s*"""
            r"""(?:=(?!=)|:)\s*(?:(?:"([^"]+)"|'([^']+)')|([^\s"'`,;{}[\]]+))""",
            re.I,
        )
        placeholder = module.PLACEHOLDER_RE
        for line in text.splitlines():
            if any(rules(line)):
                raise RuntimeError("inline credentials detected; refusing to modify or back up input")
            for match in config_secret.finditer(line):
                value = next((group for group in match.groups() if group is not None), "")
                if value and not placeholder.fullmatch(value) and value.casefold() not in {"true", "false", "null", "none"}:
                    raise RuntimeError("inline credentials detected; refusing to modify or back up input")

    return check


def check_parent(base: Path, path: Path) -> None:
    parent = base
    for part in path.parent.relative_to(base).parts:
        parent /= part
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            raise RuntimeError(f"unsafe parent for {path.name}")


def check_creatable_dir(path: Path) -> None:
    for candidate in (path, *path.parents):
        if os.path.lexists(candidate):
            if candidate.is_symlink() or not candidate.is_dir():
                raise RuntimeError(f"unsafe parent for {path.name}")
            return


def read_text(path: Path) -> str | None:
    if path.is_symlink() or is_forbidden_path(path):
        raise RuntimeError(f"unsafe file: {path.name}")
    if not os.path.lexists(path):
        return None
    raw = safe_read_bytes(path, root=path.parent)
    if raw is None:
        raise RuntimeError(f"expected an independent regular file: {path.name}")
    return raw.decode("utf-8")


def unique_json(text: str):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise RuntimeError("duplicate JSON key")
        return result

    return json.loads(text, object_pairs_hook=unique)


def formatted(data) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def managed_span(text: str) -> tuple[int, int] | None:
    markers = re.findall(r"omni-mem\s*:\s*(?:start|end)", text, re.I)
    if not markers:
        return None
    matches = list(re.finditer(rf"(?m)^(?:{START}|{END})(?=\r?$)", text))
    if len(markers) != 2 or [m.group() for m in matches] != [START, END]:
        raise RuntimeError("malformed or duplicate omni-mem markers in AGENTS.md")
    return matches[0].start(), matches[1].end()


def merge_managed_agents(text: str) -> str:
    span = managed_span(text)
    if span:
        return text[:span[0]] + BLOCK + text[span[1]:]
    separator = "" if not text or text.endswith("\n") else "\n"
    return text + separator + BLOCK + "\n"


def merge_skills(text: str | None, home: Path) -> str:
    data = unique_json(text) if text is not None else {}
    if isinstance(data, dict):
        key = "entries" if "entries" in data or "skills" not in data else "skills"
        skills = data.setdefault(key, [])
    else:
        skills = data
    if not isinstance(skills, list):
        raise RuntimeError("expected a skills list")
    for item in skills:
        entry = item.get("path") if isinstance(item, dict) else item
        if entry in ("~/.agents/skills", str(home / ".agents/skills")):
            return text
    skills.append({"path": "~/.agents/skills"})
    return formatted(data)


def script_can_migrate(
    old: Path,
    code_script: Path | None,
    home: Path | None,
    vault_root: Path | None,
    migrate_from: tuple[Path, ...],
) -> bool:
    if is_forbidden_path(old):
        return False
    old_resolved = resolve_root(old)
    candidates: set[Path] = set()
    if code_script is not None:
        candidates.add(code_script)
        if old.exists() and code_script.exists() and old.samefile(code_script):
            return True
    if home is not None:
        legacy = home / ".omni-mem" / SCRIPT
        if old == legacy:
            return True
        if not is_forbidden_path(legacy):
            candidates.add(resolve_root(legacy))
    if vault_root is not None:
        candidates.add(vault_root / SCRIPT)
    for root in migrate_from:
        candidates.add(root / SCRIPT)
        if root.name == SCRIPT.name:
            candidates.add(root)
    return old_resolved in candidates


def json_server(client: str, text: str | None):
    data = unique_json(text) if text is not None else {}
    key = "mcp" if client == "opencode" else "mcpServers"
    if not isinstance(data, dict) or not isinstance(data.setdefault(key, {}), dict):
        raise RuntimeError(f"expected an object with a {key} object")
    servers = data[key]
    names = [name for name, cfg in servers.items() if name in EXISTING_NAMES or
             (isinstance(cfg, dict) and SCRIPT.name in json.dumps(cfg))]
    if len(names) > 1 or (names and not isinstance(servers[names[0]], dict)):
        raise RuntimeError("ambiguous omni-mem MCP configuration")
    return data, servers, names[0] if names else SERVER_NAME


def mcp_args(client: str, entry: dict) -> tuple[str, list[str]]:
    command = entry.get("command", "")
    args = entry.get("args", [])
    if client == "opencode":
        if not isinstance(command, list) or not command:
            raise RuntimeError("expected an OpenCode command array")
        command, *args = command
    if not isinstance(command, str) or not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise RuntimeError("invalid MCP command or args")
    return command, args


def merge_json(
    client: str,
    text: str | None,
    script: str,
    docs: str | None,
    *,
    code_script: Path | None = None,
    home: Path | None = None,
    vault_root: Path | None = None,
    migrate_from: tuple[Path, ...] = (),
) -> str:
    data, servers, name = json_server(client, text)
    current = servers.get(name, {})
    entry = dict(current)
    args = mcp_args(client, entry)[1] if entry else []
    if args and not args[0].startswith("-"):
        old = expand_for_home(args[0], home)
        if old.name != SCRIPT.name or is_forbidden_path(old):
            raise RuntimeError(f"conflict: unexpected {client} script")
        if args[0] != script:
            if not script_can_migrate(old, code_script, home, vault_root, migrate_from):
                if old.exists() or "--agent" not in args:
                    raise RuntimeError(f"conflict: missing or different {client} checkout")
        args = args[1:]
    if any(Path(a).name == SCRIPT.name for a in args) or args.count("--agent") > 1:
        raise RuntimeError("ambiguous MCP arguments")
    if "--agent" not in args:
        args = [*args, "--agent", client]
    elif args[-1] == "--agent":
        args = [*args, client]
    if client == "opencode":
        entry["command"] = [sys.executable, script, *args]
        defaults = {"type": "local", "enabled": True, "codemode": False, "pool": True}
    else:
        entry.update(command=sys.executable, args=[script, *args])
        defaults = {
            "antigravity": {"tools": {tool: {"eager": True} for tool in TOOLS}},
            "pi": {"exposure": "direct"},
            "omp": {"type": "stdio", "timeout": 30000},
        }[client]
    for key, value in defaults.items():
        entry.setdefault(key, value)
    if docs:
        env_key = "environment" if client == "opencode" else "env"
        existing_env = entry.get(env_key, {})
        if not isinstance(existing_env, dict):
            raise RuntimeError("invalid MCP environment")
        entry[env_key] = {**existing_env, DOCS: docs}
    if entry == current:
        return text
    servers[name] = entry
    return formatted(data)


# Only edit string tokens in the managed tables. Unknown declarations that could
# alias these keys are conflicts, not a reason to append a second definition.
STRING = r'''(?:"(?:[^"\\\n]|\\.)*"|'[^'\n]*')'''
TRIVIA = r"(?:\s|#[^\r\n]*)*"
ARRAY = rf"\[{TRIVIA}(?:{STRING}{TRIVIA}(?:,{TRIVIA}{STRING}{TRIVIA})*(?:,{TRIVIA})?)?\]"
HEADER = re.compile(r"(?m)^[ \t]*(\[\[?[^\n]+?\]\]?)[ \t]*(?:#.*)?\r?$")
TABLE = re.compile(r"""^\[\s*["']?mcp_servers["']?\s*\.\s*["']?(omni-mem(?:-mcp)?)["']?(?:\s*\.\s*["']?(env)["']?)?\s*\]$""")


def toml_string(token: str) -> str:
    return token[1:-1] if token.startswith("'") else json.loads(token)


def interpreter_exists(command: str) -> bool:
    if not re.fullmatch(r"python(?:3(?:\.\d+)?)?", Path(command).name) or is_forbidden_path(command):
        return False
    resolved = shutil.which(command)
    return bool(resolved and not is_forbidden_path(resolved) and Path(resolved).is_file())


def codex_fields(text: str):
    try:
        import tomllib
    except ImportError:  # Python 3.9/3.10: use the bounded parser below.
        pass
    else:
        tomllib.loads(text)
    if re.search(r'''(?m)^[ \t]*(?:["']?mcp_servers["']?\s*[.=]|["']?omni-mem(?:-mcp)?["']?\s*[.=])''', text):
        raise RuntimeError("ambiguous dotted or inline Codex MCP table")
    headers = list(HEADER.finditer(text))
    sections = {}
    name = None
    for index, header in enumerate(headers):
        title = header[1]
        match = TABLE.fullmatch(title)
        if not match:
            if "mcp_servers" in title and "omni-mem" in title:
                raise RuntimeError("ambiguous Codex MCP table")
            continue
        key = match[2] or "main"
        if key in sections or (name and match[1] != name):
            raise RuntimeError("duplicate Codex MCP table")
        name = match[1]
        end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
        sections[key] = (header.end(), end)
    if "env" in sections and "main" not in sections:
        raise RuntimeError("orphan Codex MCP environment")
    fields = {}
    for section, (start, end) in sections.items():
        keys = ("command", "args", "env") if section == "main" else (DOCS,)
        for key in keys:
            prefix = re.compile(rf'''(?m)^[ \t]*["']?{key}["']?[ \t]*([.=])[ \t]*''')
            matches = list(prefix.finditer(text, start, end))
            if not matches:
                continue
            if len(matches) > 1 or matches[0][1] != "=":
                raise RuntimeError("duplicate or ambiguous Codex field")
            if key == "env":
                if "env" in sections:
                    raise RuntimeError("ambiguous Codex environment")
                inline = re.compile(r"\{([^\r\n]*)\}[ \t]*(?:#.*)?\r?$", re.M).match(text, matches[0].end(), end)
                if not inline:
                    raise RuntimeError("invalid inline Codex environment")
                fields[key] = inline.span(1)
                assignment = re.compile(rf'''[ \t]*(["']?[\w-]+["']?)[ \t]*=[ \t]*({STRING})[ \t]*(,|$)''')
                pos = 0
                while inline[1][pos:].strip():
                    pair = assignment.match(inline[1], pos)
                    if not pair:
                        raise RuntimeError("unsupported inline Codex environment")
                    if pair[1].strip("\"'") == DOCS:
                        if DOCS in fields:
                            raise RuntimeError("duplicate Codex docs root")
                        fields[DOCS] = (inline.start(1) + pair.start(2), inline.start(1) + pair.end(2))
                    pos = pair.end()
                continue
            pattern = ARRAY if key == "args" else STRING
            value = re.compile(rf"({pattern})[ \t]*(?:#.*)?\r?$", re.M).match(text, matches[0].end(), end)
            if not value:
                raise RuntimeError("invalid managed Codex value")
            fields[key] = value.span(1)
    args = []
    if "args" in fields:
        args = [m for m in re.compile(rf"{STRING}|#[^\n]*").finditer(text, *fields["args"])
                if not m.group().startswith("#")]
    return name, sections, fields, args


def merge_codex(
    text: str,
    script: str,
    code_script: Path,
    docs: str | None,
    *,
    home: Path | None = None,
    vault_root: Path | None = None,
    migrate_from: tuple[Path, ...] = (),
) -> str:
    name, sections, fields, tokens = codex_fields(text)
    quote = lambda value: json.dumps(value, ensure_ascii=False)
    if not name:
        if SCRIPT.name in text:
            raise RuntimeError("conflict: unrecognized Codex MCP table")
        separator = "" if not text else "\n" if text.endswith("\n") else "\n\n"
        text += (f"{separator}[mcp_servers.{SERVER_NAME}]\ncommand = {quote(sys.executable)}\n"
                 f'args = [{quote(script)}, "--agent", "codex"]\nrequired = false\n')
        if docs:
            text += f"[mcp_servers.{SERVER_NAME}.env]\n{DOCS} = {quote(docs)}\n"
        return text

    args = [toml_string(t.group()) for t in tokens]
    if args.count("--agent") > 1 or ("--agent" in args and args[args.index("--agent") + 1:][:1] != ["codex"]):
        raise RuntimeError("conflict: ambiguous Codex --agent")
    edits = []
    additions = []
    if "command" not in fields:
        additions.append(f"command = {quote(sys.executable)}")
    else:
        command = toml_string(text[slice(*fields["command"])])
        if not re.fullmatch(r"python(?:3(?:\.\d+)?)?", Path(command).name):
            raise RuntimeError("conflict: unexpected Codex command")
        if not interpreter_exists(command):
            edits.append((*fields["command"], quote(sys.executable)))
    if any(Path(a).name == SCRIPT.name for a in args[1:]):
        raise RuntimeError("conflict: ambiguous Codex script")
    if args and not args[0].startswith("-"):
        old = expand_for_home(args[0], home)
        if old.name != SCRIPT.name or is_forbidden_path(old):
            raise RuntimeError("conflict: unexpected Codex script")
        if args[0] != script:
            # A stale path is repairable only for an identifiable managed or migrated entry.
            if not script_can_migrate(old, code_script, home, vault_root, migrate_from):
                if old.exists() or "--agent" not in args:
                    raise RuntimeError("conflict: missing or different Codex checkout")
            edits.append((*tokens[0].span(), quote(script)))
    elif "args" in fields:
        pos = fields["args"][0] + 1
        edits.append((pos, pos, quote(script) + (", " if args else "")))
    else:
        additions.append(f'args = [{quote(script)}, "--agent", "codex"]')
    if "args" in fields and "--agent" not in args:
        pos = tokens[-1].end() if tokens else fields["args"][0] + 1
        edits.insert(0, (pos, pos, ', "--agent", "codex"'))
    if additions:
        pos = sections["main"][0]
        edits.append((pos, pos, "\n" + "\n".join(additions)))
    if docs:
        if DOCS in fields:
            edits.append((*fields[DOCS], quote(docs)))
        elif "env" in fields:
            pos = fields["env"][1]
            separator = ", " if text[slice(*fields["env"])].strip() else ""
            edits.append((pos, pos, f"{separator}{DOCS} = {quote(docs)}"))
        elif "env" in sections:
            pos = sections["env"][0]
            edits.append((pos, pos, f"\n{DOCS} = {quote(docs)}"))
        else:
            text += f"\n[mcp_servers.{name}.env]\n{DOCS} = {quote(docs)}\n"
    for start, end, value in sorted(edits, key=lambda edit: edit[0], reverse=True):
        text = text[:start] + value + text[end:]
    return text


def hooks_path(repo: Path) -> str | None:
    if not (repo / ".git").exists():
        raise RuntimeError("not a Git checkout (use --skip-hooks to skip)")
    result = subprocess.run(["git", "-C", str(repo), "config", "--local", "--null", "--get-all", "core.hooksPath"],
                            capture_output=True)
    if result.returncode == 1:
        return None
    if result.returncode or result.stdout.count(b"\0") != 1:
        raise RuntimeError("cannot determine a unique local core.hooksPath")
    return result.stdout[:-1].decode("utf-8")


def set_hooks(repo: Path, value: str | None) -> None:
    args = ["--unset", "core.hooksPath"] if value is None else ["core.hooksPath", value]
    subprocess.run(["git", "-C", str(repo), "config", "--local", *args], check=True, capture_output=True)


def expected_hooks_path(code_root: Path, vault_root: Path, home: Path, *, version: int = MANIFEST_SCHEMA_VERSION) -> str:
    if version == 1 or code_root == vault_root:
        return ".githooks"
    return str(home / CODE_LINK / ".githooks")


def launchctl(action: str, path: Path) -> bool:
    domain = f"gui/{os.getuid()}"
    args = [domain, str(path)] if action == "bootstrap" else [f"{domain}/{path.stem}"]
    return subprocess.run(["launchctl", action, *args], capture_output=True, check=action != "print").returncode == 0


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def owned_paths(
    code_root: Path,
    vault_root: Path,
    home: Path,
    *,
    version: int = MANIFEST_SCHEMA_VERSION,
) -> dict[Path, tuple[Path, ...] | None]:
    root = home / ".omni-mem"
    code_link = home / CODE_LINK
    skill_base = root if version == 1 else code_link
    targets: dict[Path, tuple[Path, ...] | None] = {
        root: (vault_root,),
        home / SHARED: (skill_base / SKILL,),
        (home / SHARED).parent: ((skill_base / SKILL).parent,),
        home / SKILLS: None,
    }
    if version >= 2:
        targets[code_link] = (code_root,)
    for file in CLIENT_FILES.values():
        targets[home / file] = None
        targets[home / file.parent / "AGENTS.md"] = (root / "AGENTS.md",)
    targets.update({home / path: None for path in JOBS.values()})
    return targets


def load_manifest(
    code_root: Path,
    vault_root: Path,
    home: Path,
    *,
    migrate_from: tuple[Path, ...] = (),
    uninstall: bool = False,
) -> tuple[dict, int, Path, Path]:
    path = home / MANIFEST
    check_parent(home, path)
    if path.is_relative_to(code_root) or path.is_relative_to(vault_root):
        raise RuntimeError("bootstrap state must live outside code and vault directories")
    raw = read_text(path)
    if raw is None:
        fresh = {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "code_root": str(code_root),
            "vault_root": str(vault_root),
            "paths": {},
        }
        return fresh, MANIFEST_SCHEMA_VERSION, code_root, vault_root
    st = path.stat()
    if stat.S_IMODE(st.st_mode) != 0o600 or st.st_uid != os.getuid():
        raise RuntimeError("unsafe bootstrap manifest permissions")
    data = unique_json(raw)
    if not isinstance(data, dict) or not isinstance(data.get("paths"), dict):
        raise RuntimeError("invalid manifest")
    schema_version = data.get("schema_version")
    if schema_version in (None, 1) and isinstance(data.get("repo"), str):
        loaded_version = 1
        manifest_code = Path(data["repo"])
        manifest_vault = Path(data["repo"])
    elif (schema_version == MANIFEST_SCHEMA_VERSION
          and isinstance(data.get("code_root"), str)
          and isinstance(data.get("vault_root"), str)):
        loaded_version = MANIFEST_SCHEMA_VERSION
        manifest_code = Path(data["code_root"])
        manifest_vault = Path(data["vault_root"])
    else:
        raise RuntimeError("invalid manifest or unsupported schema version")
    same_roots = manifest_code == code_root and manifest_vault == vault_root
    if not same_roots:
        if uninstall:
            raise RuntimeError("invalid manifest or different checkout")
        code_ok = manifest_code == code_root or manifest_code in migrate_from
        vault_ok = manifest_vault == vault_root or manifest_vault in migrate_from
        if not (code_ok and vault_ok):
            raise RuntimeError("invalid manifest or different checkout")
    targets = owned_paths(manifest_code, manifest_vault, home, version=loaded_version)
    for key, item in data["paths"].items():
        target = Path(key)
        if target not in targets or not isinstance(item, dict):
            raise RuntimeError("unknown manifest target")
        kind = item.get("kind")
        allowed_links = targets[target]
        if kind == "link":
            if not allowed_links or item.get("target") not in {str(t) for t in allowed_links}:
                raise RuntimeError("invalid managed link")
        elif not (kind == "file" and allowed_links is None or
                  kind == "agents" and target.name == "AGENTS.md"):
            raise RuntimeError("invalid managed action")
        if "backup" in item:
            if "previous_target" in item:
                raise RuntimeError("invalid managed action")
            backup = Path(item["backup"])
            if backup.parent != target.parent or not re.fullmatch(re.escape(target.name) + r"\.bak\.[\d-]+", backup.name):
                raise RuntimeError("invalid backup path")
        if "previous_target" in item:
            prev = item["previous_target"]
            if (kind != "link" or not isinstance(prev, str) or not prev
                    or any(is_forbidden_name(part) for part in Path(prev).parts)):
                raise RuntimeError("invalid previous link target")
    if not uninstall:
        upgraded = {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "code_root": str(code_root),
            "vault_root": str(vault_root),
            "paths": data["paths"],
        }
        if "hooks" in data:
            upgraded["hooks"] = data["hooks"]
        return upgraded, loaded_version, manifest_code, manifest_vault
    return data, loaded_version, manifest_code, manifest_vault


def collect_starter_entries(template_root: Path) -> tuple[list[Path], list[tuple[Path, bytes]]]:
    dirs: list[Path] = []
    files: list[tuple[Path, bytes]] = []

    def walk(current: Path) -> None:
        for entry in sorted(current.iterdir(), key=lambda p: p.name):
            rel = entry.relative_to(template_root)
            if is_forbidden_name(entry.name) or is_forbidden_path(entry):
                raise RuntimeError(f"unsafe starter template: {rel}")
            info = entry.lstat()
            if stat.S_ISLNK(info.st_mode):
                raise RuntimeError(f"unsafe starter symlink: {rel}")
            if stat.S_ISDIR(info.st_mode):
                dirs.append(rel)
                walk(entry)
            elif stat.S_ISREG(info.st_mode):
                if info.st_nlink != 1:
                    raise RuntimeError(f"unsafe starter hardlink: {rel}")
                raw = safe_read_bytes(entry, root=template_root)
                if raw is None:
                    raise RuntimeError(f"unsafe starter file: {rel}")
                files.append((rel, raw))
            else:
                raise RuntimeError(f"unsupported starter entry: {rel}")

    walk(template_root)
    return dirs, files


@dataclass
class Change:
    path: Path
    before: str | Path | None
    after: str | Path | None
    backup: Path | None = None
    mode: int = 0o600
    unload: bool = False
    load: bool = False


def atomic_write(path: Path, value: str | Path | None, mode: int = 0o600) -> None:
    if value is None:
        path.unlink()
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        new = Path(staging) / path.name
        if isinstance(value, Path):
            new.symlink_to(value)
        else:
            new.write_bytes(value.encode())
            new.chmod(mode)
        new.replace(path)


@dataclass
class Plan:
    code_root: Path
    vault_root: Path
    home: Path
    manifest: dict
    guard: Callable[[str], None]
    migrate_from: tuple[Path, ...] = ()
    loaded_version: int = MANIFEST_SCHEMA_VERSION
    loaded_code: Path | None = None
    loaded_vault: Path | None = None
    vault_dirs: list[Path] = field(default_factory=list)
    vault_files: list[tuple[Path, bytes]] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    hooks: tuple[str | None, str | None] | None = None
    conflicts: list[str] = field(default_factory=list)

    def ensure_outside_roots(self, path: Path) -> None:
        if path.is_relative_to(self.code_root) or path.is_relative_to(self.vault_root):
            raise RuntimeError("refusing to write local state inside code or vault directory")

    def current(self, path: Path) -> str | None:
        check_parent(self.home, path)
        self.ensure_outside_roots(path)
        text = read_text(path)
        if text is not None:
            self.guard(text)
        return text

    def add(self, path: Path, old: str | Path | None, new: Path | str, *, load=False) -> None:
        self.ensure_outside_roots(path)
        if isinstance(new, str):
            self.guard(new)
        changed = new != old
        loaded = load and launchctl("print", path)
        if not changed and (not load or loaded):
            return
        if loaded and old is None:
            raise RuntimeError("cannot restore an existing LaunchAgent without its plist")
        paths = self.manifest["paths"]
        record = paths.setdefault(str(path), {})
        change = Change(path, old, new, unload=loaded, load=load)
        if isinstance(old, str):
            change.mode = stat.S_IMODE(path.stat().st_mode) & 0o777
        if record:
            if record.get("kind") == "link":
                if not isinstance(old, Path) or str(old) != record.get("target"):
                    raise RuntimeError(f"conflict: edited managed link {path.name}")
            elif not isinstance(old, str) or digest(old) != record.get("hash"):
                raise RuntimeError(f"conflict: edited managed file {path.name}")
        if isinstance(old, str) and changed and (not record or record.get("load_only")):
            stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            change.backup = path.with_name(f"{path.name}.bak.{stamp}")
            if os.path.lexists(change.backup):
                raise RuntimeError("backup collision")
            record.update(backup=str(change.backup), backup_hash=digest(old), mode=change.mode)
        if isinstance(new, Path):
            if isinstance(old, Path) and not record:
                record["previous_target"] = str(old)
            record.update(kind="link", target=str(new))
        else:
            record.update(kind="file", hash=digest(new))
            if path.name == "AGENTS.md":
                record.update(kind="agents", block_hash=digest(BLOCK), had_block=bool(managed_span(old or "")))
        if load:
            record.setdefault("was_loaded", loaded)
            if not changed and "owned_plist" not in record:
                record["load_only"] = True
        if path.relative_to(self.home) in JOBS.values() and changed:
            record["owned_plist"] = True
            record.pop("load_only", None)
        self.changes.append(change)

    def can_migrate_symlink(self, path: Path, raw_link: Path, resolved: Path, *, migrate_rel: Path | None = None) -> bool:
        root = self.home / ".omni-mem"
        record = self.manifest["paths"].get(str(path))
        if record and record.get("kind") == "link" and str(raw_link) == record.get("target"):
            return True
        if migrate_rel in (SKILL, SKILL.parent):
            legacy = root / migrate_rel
            if raw_link == legacy:
                return True
            if not is_forbidden_path(legacy) and resolved == resolve_root(legacy):
                return True
            if resolved == self.vault_root / migrate_rel:
                return True
        if migrate_rel == SCRIPT:
            legacy = root / SCRIPT
            if raw_link == legacy:
                return True
            if not is_forbidden_path(legacy) and resolved == resolve_root(legacy):
                return True
            if resolved == self.vault_root / SCRIPT:
                return True
        for origin in self.migrate_from:
            if resolved == origin:
                return True
            if migrate_rel is not None and resolved == origin / migrate_rel:
                return True
        return False

    def link(self, path: Path, target: Path, source: Path, *, migrate_rel: Path | None = None) -> None:
        check_parent(self.home, path)
        if path.is_symlink():
            raw_link = Path(os.readlink(path))
            record = self.manifest["paths"].get(str(path))
            if raw_link == target:
                if record and (record.get("kind") != "link" or record.get("target") != str(target)):
                    raise RuntimeError(f"conflict: edited managed link {path.name}")
                return
            if is_forbidden_path(path):
                raise RuntimeError(f"conflict: foreign symlink {path.name}")
            if record:
                if record.get("kind") == "link" and str(raw_link) == record.get("target"):
                    self.add(path, raw_link, target)
                    return
                raise RuntimeError(f"conflict: edited managed link {path.name}")
            resolved = resolve_root(path)
            legacy_skill = migrate_rel in (SKILL, SKILL.parent) and raw_link == self.home / ".omni-mem" / migrate_rel
            if resolved == source and not legacy_skill:
                return
            if self.can_migrate_symlink(path, raw_link, resolved, migrate_rel=migrate_rel):
                self.add(path, raw_link, target)
                return
            raise RuntimeError(f"conflict: foreign symlink {path.name}")
        if path == source:
            return
        self.ensure_outside_roots(path)
        if path in (self.home / ".omni-mem", self.home / CODE_LINK) and os.path.lexists(path):
            label = "~/.omni-mem" if path == self.home / ".omni-mem" else f"~/{CODE_LINK}"
            raise RuntimeError(f"conflict: {label} is not a checkout directory or link")
        old = self.current(path)
        if old is not None and path.name == "AGENTS.md":
            self.add(path, old, merge_managed_agents(old))
        else:
            self.add(path, old, target)

    def apply(self, dry_run: bool) -> None:
        for directory in self.vault_dirs:
            print("[dry-run]" if dry_run else "[plan]", directory)
        for dest, _ in self.vault_files:
            print("[dry-run]" if dry_run else "[plan]", dest)
        for change in self.changes:
            print("[dry-run]" if dry_run else "[plan]", change.path)
        if self.hooks:
            print("[dry-run]" if dry_run else "[plan]", "core.hooksPath")
        if not (self.vault_dirs or self.vault_files or self.changes or self.hooks):
            return
        state = self.home / MANIFEST
        manifest = formatted(self.manifest) if self.manifest["paths"] or "hooks" in self.manifest else None
        if manifest:
            self.guard(manifest)
        if dry_run:
            return
        with ExitStack() as rollback:
            for directory in self.vault_dirs:
                verify_preimage(directory, None)
                ensure_directory(directory, rollback)
            for dest, raw in self.vault_files:
                check_parent(self.vault_root, dest)
                verify_preimage(dest, None)
                ensure_directory(dest.parent, rollback)
                fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                rollback.callback(dest.unlink)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(raw)
            for change in self.changes:
                path = change.path
                check_parent(self.home, path)
                verify_preimage(path, change.before)
                ensure_directory(path.parent, rollback)
                if change.backup:
                    fd = os.open(change.backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    rollback.callback(change.backup.unlink)
                    with os.fdopen(fd, "wb") as stream:
                        os.fchmod(stream.fileno(), 0o600)
                        stream.write(change.before.encode())
                if change.unload:
                    launchctl("bootout", path)
                    rollback.callback(launchctl, "bootstrap", path)
                if change.before != change.after:
                    mode = path.stat().st_mode & 0o777 if isinstance(change.before, str) else 0o600
                    atomic_write(path, change.after, change.mode)
                    rollback.callback(atomic_write, path, change.before, mode)
                if change.load:
                    launchctl("bootstrap", path)
                    rollback.callback(launchctl, "bootout", path)
            if self.hooks:
                if hooks_path(self.vault_root) != self.hooks[0]:
                    raise RuntimeError("conflict: core.hooksPath changed after preflight")
                set_hooks(self.vault_root, self.hooks[1])
                rollback.callback(set_hooks, self.vault_root, self.hooks[0])
            if manifest is not None or os.path.lexists(state):
                ensure_directory(state.parent, rollback)
                atomic_write(state, manifest)
            rollback.pop_all()


def verify_preimage(path: Path, expected: Path | str | None) -> None:
    if expected is None:
        if os.path.lexists(path):
            raise RuntimeError(f"conflict: {path.name} created after preflight")
    elif isinstance(expected, Path):
        if not path.is_symlink() or Path(os.readlink(path)) != expected:
            raise RuntimeError(f"conflict: {path.name} changed after preflight")
    else:
        if read_text(path) != expected:
            raise RuntimeError(f"conflict: {path.name} changed after preflight")


def ensure_directory(path: Path, rollback: ExitStack) -> None:
    if not path.is_dir():
        ensure_directory(path.parent, rollback)
        path.mkdir(mode=0o700)
        rollback.callback(path.rmdir)


def resolve_roots(args: argparse.Namespace) -> tuple[Path, Path, Path]:
    home = resolve_root(args.home)
    if home.exists() and not home.is_dir():
        raise RuntimeError("not a home directory")
    default_code = Path(__file__).resolve().parent.parent
    if args.vault is not None:
        vault_root = resolve_root(args.vault)
        code_root = resolve_root(args.code_root if args.code_root is not None else default_code)
    elif args.repo is not None:
        repo_path = resolve_root(args.repo)
        vault_root = repo_path
        if args.code_root is not None:
            code_root = resolve_root(args.code_root)
        elif (repo_path / "AGENTS.md").is_file() and (repo_path / SCRIPT).is_file():
            code_root = repo_path
        else:
            code_root = resolve_root(default_code)
    else:
        env_vault = os.environ.get("OMNI_MEM_DIR", "").strip()
        vault_root = resolve_root(env_vault or home / ".omni-mem")
        code_root = resolve_root(args.code_root if args.code_root is not None else default_code)
    return home, code_root, vault_root


def new_plan(args: argparse.Namespace, *, uninstall: bool = False) -> Plan:
    guard = load_guard()
    home, code_root, vault_root = resolve_roots(args)
    if not code_root.is_dir():
        raise RuntimeError("not a code directory")
    if vault_root.exists() and not vault_root.is_dir():
        raise RuntimeError("vault path is not a directory")
    if not uninstall and not args.init_vault and not vault_root.is_dir():
        raise RuntimeError("not a vault directory")
    migrate_from = tuple(dict.fromkeys(resolve_root(p) for p in args.migrate_from))
    manifest, loaded_version, loaded_code, loaded_vault = load_manifest(
        code_root, vault_root, home, migrate_from=migrate_from, uninstall=uninstall,
    )
    return Plan(
        code_root=code_root,
        vault_root=vault_root,
        home=home,
        manifest=manifest,
        guard=guard,
        migrate_from=migrate_from,
        loaded_version=loaded_version,
        loaded_code=loaded_code,
        loaded_vault=loaded_vault,
    )


def plan_init_vault(plan: Plan) -> set[Path]:
    code_root, vault_root = plan.code_root, plan.vault_root
    template_root = code_root / VAULT_TEMPLATE
    check_parent(code_root, template_root)
    if template_root.is_symlink() or not template_root.is_dir() or is_forbidden_path(template_root):
        raise RuntimeError(f"missing or unsafe starter templates: {VAULT_TEMPLATE}")
    starter_dirs, starter_files = collect_starter_entries(template_root)
    if not vault_root.exists():
        check_creatable_dir(vault_root)
        plan.vault_dirs.append(vault_root)
    for rel_dir in starter_dirs:
        dest_dir = vault_root / rel_dir
        check_parent(vault_root, dest_dir)
        if os.path.lexists(dest_dir):
            if dest_dir.is_symlink() or not dest_dir.is_dir():
                raise RuntimeError(f"unsafe vault directory: {rel_dir}")
            continue
        plan.vault_dirs.append(dest_dir)
    planned_files: set[Path] = set()
    for rel_file, raw in starter_files:
        dest = vault_root / rel_file
        check_parent(vault_root, dest)
        if os.path.lexists(dest):
            continue
        plan.vault_files.append((dest, raw))
        planned_files.add(dest)
    return planned_files


def plan_install(args: argparse.Namespace) -> Plan:
    plan = new_plan(args, uninstall=False)
    home, code_root, vault_root = plan.home, plan.code_root, plan.vault_root
    root = home / ".omni-mem"
    code_link = home / CODE_LINK
    clients = clients_for(home, args.clients)
    jobs = [WEEKLY] if args.install_launchd else []
    docs = str(args.docs_root.expanduser()) if args.docs_root else None
    planned_vault_files = plan_init_vault(plan) if args.init_vault else set()

    has_vault_git = (vault_root / ".git").exists()
    code_sources = [SKILL, Path("scripts/secret-guard.py")]
    if clients and not args.no_mcp:
        code_sources.append(SCRIPT)
    if args.install_launchd:
        code_sources.append(Path("scripts/weekly-check.py"))
    if not args.skip_hooks and has_vault_git:
        code_sources.append(Path(".githooks/pre-commit"))
    for source in code_sources:
        path = code_root / source
        check_parent(code_root, path)
        if path.is_symlink() or not path.is_file() or is_forbidden_path(path):
            raise RuntimeError(f"missing or unsafe source: {source}")

    vault_agents = vault_root / "AGENTS.md"
    if vault_agents not in planned_vault_files:
        check_parent(vault_root, vault_agents)
        if vault_agents.is_symlink() or not vault_agents.is_file() or is_forbidden_path(vault_agents):
            raise RuntimeError("missing or unsafe source: AGENTS.md")

    plan.link(code_link, code_root, code_root)
    plan.link(root, vault_root, vault_root)

    same_manifest_vault = plan.loaded_vault == vault_root
    if not args.skip_hooks and has_vault_git:
        desired_hooks = expected_hooks_path(code_root, vault_root, home)
        current = hooks_path(vault_root)
        if current != desired_hooks:
            if "hooks" in plan.manifest:
                prev_installed = expected_hooks_path(
                    plan.loaded_code or code_root,
                    plan.loaded_vault or vault_root,
                    home,
                    version=plan.loaded_version,
                )
                if same_manifest_vault and current == prev_installed:
                    plan.hooks = current, desired_hooks
                elif not same_manifest_vault:
                    if current:
                        plan.guard(current)
                    plan.hooks = current, desired_hooks
                    plan.manifest["hooks"] = current
                else:
                    raise RuntimeError("conflict: core.hooksPath changed since installation")
            else:
                if current:
                    plan.guard(current)
                plan.hooks = current, desired_hooks
                plan.manifest["hooks"] = current
        elif "hooks" in plan.manifest and not same_manifest_vault:
            plan.manifest.pop("hooks", None)
    elif "hooks" in plan.manifest and not same_manifest_vault:
        plan.manifest.pop("hooks", None)

    skill = home / SHARED
    if skill.parent.is_symlink():
        if str(skill) in plan.manifest["paths"]:
            raise RuntimeError("conflict: managed skill directory changed")
        plan.link(skill.parent, (code_link / SKILL).parent, (code_root / SKILL).parent, migrate_rel=SKILL.parent)
    else:
        plan.link(skill, code_link / SKILL, code_root / SKILL, migrate_rel=SKILL)

    for client in clients:
        config = home / CLIENT_FILES[client]
        plan.link(config.parent / "AGENTS.md", root / "AGENTS.md", vault_root / "AGENTS.md", migrate_rel=Path("AGENTS.md"))
        if client == "antigravity":
            old = plan.current(home / SKILLS)
            plan.add(home / SKILLS, old, merge_skills(old, home))
        if not args.no_mcp:
            old = plan.current(config)
            script = str(code_link / SCRIPT)
            new = (
                merge_codex(
                    old or "", script, code_root / SCRIPT, docs,
                    home=home, vault_root=vault_root, migrate_from=plan.migrate_from,
                )
                if client == "codex"
                else merge_json(
                    client, old, script, docs,
                    code_script=code_root / SCRIPT, home=home, vault_root=vault_root, migrate_from=plan.migrate_from,
                )
            )
            plan.add(config, old, new)

    for job in jobs:
        path = home / JOBS[job]
        template = code_root / "scripts/launchd" / f"{path.name}.template"
        check_parent(code_root, template)
        text = read_text(template)
        if not text:
            raise RuntimeError(f"missing launchd template: {template.name}")
        rendered = (
            text.replace("__OMNI_MEM_CODE_DIR__", escape(str(code_link)))
            .replace("__OMNI_MEM_DIR__", escape(str(root)))
            .replace("__HOME__", escape(str(home)))
        )
        try:
            plist = plistlib.loads(rendered.encode())
        except (ValueError, plistlib.InvalidFileException, ExpatError):
            raise RuntimeError("invalid LaunchAgent template") from None
        expected = code_link / "scripts/weekly-check.py"
        if (not isinstance(plist, dict) or plist.get("Label") != path.stem or
                plist.get("ProgramArguments", [])[:2] != ["/usr/bin/python3", str(expected)]):
            raise RuntimeError("incorrect LaunchAgent label or program")
        if docs:
            plist.setdefault("EnvironmentVariables", {})[DOCS] = docs
            rendered = plistlib.dumps(plist, sort_keys=False).decode()
        plan.add(path, plan.current(path), rendered, load=sys.platform == "darwin" and not args.no_load)
    return plan


def restore_change(plan: Plan, path: Path, item: dict) -> Change:
    check_parent(plan.home, path)
    plan.ensure_outside_roots(path)
    if item["kind"] == "link":
        if not path.is_symlink() or os.readlink(path) != item["target"]:
            raise RuntimeError("managed link changed")
        current: str | Path = Path(item["target"])
    else:
        current_text = plan.current(path)
        if current_text is None:
            raise RuntimeError("managed file missing")
        current = current_text
    previous: str | Path | None = None
    if item["kind"] == "link" and "previous_target" in item:
        previous = Path(item["previous_target"])
    if "backup" in item:
        backup = Path(item["backup"])
        previous = plan.current(backup)
        if (previous is None or digest(previous) != item["backup_hash"]
                or stat.S_IMODE(backup.stat().st_mode) != 0o600):
            raise RuntimeError("backup changed")
    if isinstance(current, str) and digest(current) != item["hash"]:
        if item["kind"] != "agents":
            raise RuntimeError("managed file edited")
        span = managed_span(current)
        if not span or digest(current[slice(*span)]) != item["block_hash"]:
            raise RuntimeError("managed block edited")
        original = managed_span(previous) if isinstance(previous, str) else None
        prefix, suffix = current[:span[0]], current[span[1]:]
        if original and isinstance(previous, str):
            previous = prefix + previous[slice(*original)] + suffix
        else:
            if isinstance(previous, str) and previous and not previous.endswith("\n") and prefix == previous + "\n" and not suffix.strip("\r\n"):
                prefix = previous
            previous = prefix + suffix.removeprefix("\n")
    change = Change(path, current, current if item.get("load_only") else previous, mode=item.get("mode", 0o600))
    if "was_loaded" in item and path.relative_to(plan.home) in JOBS.values() and sys.platform == "darwin":
        change.unload = launchctl("print", path)
        change.load = item["was_loaded"]
    return change


def plan_uninstall(args: argparse.Namespace) -> Plan:
    if args.init_vault:
        raise RuntimeError("--init-vault cannot be combined with --uninstall")
    plan = new_plan(args, uninstall=True)
    paths = plan.manifest["paths"]
    for key in reversed(list(paths)):
        try:
            plan.changes.append(restore_change(plan, Path(key), paths[key]))
        except (OSError, ValueError, RuntimeError):
            plan.conflicts.append(key)
        else:
            del paths[key]
    if "hooks" in plan.manifest:
        expected = expected_hooks_path(
            plan.code_root, plan.vault_root, plan.home, version=plan.loaded_version,
        )
        if (plan.vault_root / ".git").exists():
            try:
                current = hooks_path(plan.vault_root)
            except (OSError, RuntimeError, subprocess.SubprocessError):
                plan.conflicts.append("core.hooksPath")
            else:
                if current == expected:
                    plan.hooks = expected, plan.manifest.pop("hooks")
                else:
                    plan.conflicts.append("core.hooksPath")
        else:
            plan.conflicts.append("core.hooksPath")
    return plan


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code-root", type=Path, help="Code repository root (defaults to this repository)")
    parser.add_argument("--vault", type=Path, help="Markdown vault root (defaults to OMNI_MEM_DIR or HOME/.omni-mem)")
    parser.add_argument("--repo", type=Path, help="Backwards-compatible checkout or vault path")
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--init-vault", action="store_true", help="Create missing vault directory and copy missing starter files")
    parser.add_argument("--migrate-from", type=Path, action="append", default=[],
                        help="Allow migrating existing symlinks and MCP configs from an old checkout path")
    parser.add_argument("--docs-root", type=Path, help="Persist OMNI_MEM_DOCS_ROOT in LaunchAgents and MCP configs")
    parser.add_argument("--dry-run", action="store_true", help="Print planned actions without changes")
    parser.add_argument("--uninstall", action="store_true", help="Restore unchanged entries owned by this installation")
    parser.add_argument("--clients", default="auto", help="auto (existing directories) or CSV: " + ",".join(CLIENT_FILES))
    parser.add_argument("--no-mcp", action="store_true", help="Skip MCP configuration")
    parser.add_argument("--skip-hooks", action="store_true", help="Leave core.hooksPath unchanged")
    parser.add_argument("--install-launchd", action="store_true", help="Install the weekly check LaunchAgent")
    parser.add_argument("--no-load", action="store_true", help="Render LaunchAgents without loading them")
    args = parser.parse_args(argv)
    try:
        plan = plan_uninstall(args) if args.uninstall else plan_install(args)
        plan.apply(args.dry_run)
        for path in plan.conflicts:
            print(f"[conflict] preserved changed or unsafe entry: {path}", file=sys.stderr)
        return int(bool(plan.conflicts))
    except RuntimeError as exc:
        print(f"[error] {exc}", file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, plistlib.InvalidFileException):
        print("[error] unsafe or invalid configuration, or local operation failed", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
