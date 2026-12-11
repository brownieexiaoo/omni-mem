#!/usr/bin/env python3
"""Local stdio MCP access to the omni-mem vault."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from omni_mem_core import (
    HIT_RULE_ID_RE,
    LEGACY_RULE_MARKER_RE,
    RULE_DECL_RE,
    RULE_ID_RE,
    RULE_MARKER_RE,
    VALID_AGENTS,
    append_telemetry_event,
    is_forbidden_name,
    is_forbidden_path,
    parse_ledger,
    parse_playbooks,
    parse_profile,
    resolve_project_path,
    resolve_root,
    safe_read_text,
    search_memory,
)


SERVER_NAME = "omni-mem-mcp"
DEFAULT_PROTOCOL = "2024-11-05"
PROTOCOLS = {DEFAULT_PROTOCOL, "2025-03-26", "2025-06-18"}
CLIENT_CONFIG = {
    "antigravity": "~/.gemini/config/mcp_config.json",
    "codex": "~/.codex/config.toml",
    "pi": "~/.pi/agent/mcp.json",
    "omp": "~/.omp/agent/mcp.json",
    "opencode": "~/.config/opencode/opencode.json",
}
PROFILE_HEADINGS = {
    "basic": "基本信息",
    "preferences": "跨任务协作偏好",
    "redlines": "跨项目硬红线",
}
H2 = re.compile(r"^##\s+(.+?)\s*$")
PLAYBOOK_CHANGELOG = re.compile(r"^##\s+变更记录\b")


def tool(name, description, properties, *, required=(), read_only=True):
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object", "properties": properties, "required": list(required),
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": read_only, "destructiveHint": False, "openWorldHint": False},
    }


TOOLS = {
    entry["name"]: entry for entry in (
        tool("get_profile", "Read the vault profile or one section, with its formal rule IDs.", {
            "section": {"type": "string", "enum": ["all", *PROFILE_HEADINGS], "default": "all"},
        }),
        tool("get_ledger", "List active projects or look up one exact project key (case-insensitive).", {
            "project_key": {"type": "string", "default": ""},
        }),
        tool("list_playbooks", "List playbook files, short codes, sizes, and rule IDs without their contents.", {}),
        tool("get_playbook", "Read one playbook by filename or stem, with its formal rule IDs.", {
            "name": {"type": "string"},
        }, required=("name",)),
        tool("search_memory", "Search memory and return ranked hits with source files and snippets.", {
            "query": {"type": "string"},
            "include_archive": {"type": "boolean", "default": False},
            "limit": {"type": "integer", "minimum": 0, "default": 8},
        }, required=("query",)),
        tool("ack_rules", "Validate rule IDs and optionally record a telemetry hit; never edit Markdown.", {
            "rule_ids": {"type": "array", "items": {"type": "string"}},
            "project_key": {"type": "string", "default": ""},
            "note": {"type": "string", "default": "", "description": "Optional context; not stored."},
        }, required=("rule_ids",), read_only=False),
    )
}
JSON_TYPES = {"string": str, "boolean": bool, "integer": int, "array": list}


class ToolError(Exception):
    """An error safe to show to the tool caller."""


def valid_value(value, schema):
    if type(value) is not JSON_TYPES[schema["type"]]:
        return False
    if "enum" in schema:
        return value in schema["enum"]
    if "minimum" in schema:
        return value >= schema["minimum"]
    if "items" in schema:
        return all(valid_value(item, schema["items"]) for item in value)
    return True


def profile_section(markdown, heading):
    lines = markdown.splitlines(keepends=True)
    start = None
    for index, line in enumerate(lines):
        match = H2.match(line.strip())
        if not match:
            continue
        if start is not None:
            return "".join(lines[start:index]), start + 1, index
        if match[1] == heading:
            start = index
    if start is None:
        return "", 1, 0
    return "".join(lines[start:]), start + 1, len(lines)


def playbook_rule_ids(markdown):
    """Use the core's rule markers without loading other playbooks."""
    in_changelog = False
    ids = {}
    for line in markdown.splitlines():
        stripped = line.strip()
        if H2.match(stripped):
            in_changelog = bool(PLAYBOOK_CHANGELOG.match(stripped))
        if in_changelog:
            continue
        if RULE_MARKER_RE.search(line) or LEGACY_RULE_MARKER_RE.search(line):
            match = RULE_ID_RE.search(line)
        else:
            match = RULE_DECL_RE.match(line)
        if match:
            ids[match[1]] = None
    return list(ids)


def formal_playbook_rules(root, today):
    parsed = parse_playbooks(root, today, None)
    by_file = {}
    for rule in parsed["rules"]:
        # The parser also returns synthetic line IDs for legacy, unnamed rules.
        if HIT_RULE_ID_RE.fullmatch(rule["id"]):
            by_file.setdefault(rule["file"], {})[rule["id"]] = None
    return parsed["files"], by_file


class MemoryTools:
    def __init__(self, root, agent, session, telemetry):
        self.root = root
        self.agent = agent
        self.session = session
        self.telemetry = telemetry

    def log(self, tool_name, file, *, event="read", rules=None, project=""):
        if not self.telemetry:
            return False
        try:
            append_telemetry_event(
                self.root, agent=self.agent, session=self.session, event=event,
                file=file, rules=rules, project=project, tool=tool_name,
            )
        except (OSError, ValueError):
            # Never echo input or paths that the core's safety checks rejected.
            print(f"{SERVER_NAME}: telemetry event not recorded ({tool_name})", file=sys.stderr)
            return False
        return True

    def get_profile(self, section="all"):
        markdown = safe_read_text(self.root / "profile.md", root=self.root)
        if markdown is None:
            raise ToolError("Profile is missing or unsafe to read.")
        rules = parse_profile(self.root, dt.date.today(), None)["rules"]
        if section != "all":
            markdown, first, last = profile_section(markdown, PROFILE_HEADINGS[section])
            rules = (rule for rule in rules if first <= rule["line"] <= last)
        ids = list(dict.fromkeys(rule["id"] for rule in rules))
        self.log("get_profile", "profile.md", rules=ids)
        return {"markdown": markdown, "rule_ids": ids}

    def get_ledger(self, project_key=""):
        ledger = parse_ledger(self.root, dt.date.today(), check_paths=False)
        if not ledger["exists"]:
            raise ToolError("Ledger is missing or unsafe to read.")
        projects = [
            {**project, "resolved_path": str(resolve_project_path(project["path"]))}
            for project in ledger["projects"]
        ]
        if project_key:
            key = project_key.casefold()
            projects = [project for project in projects if project["project_key"].casefold() == key]
        self.log("get_ledger", "ledger.md", project=project_key)
        return {"path_base": "~/my-docs/", "projects": projects}

    def list_playbooks(self):
        files, rules = formal_playbook_rules(self.root, dt.date.today())
        playbooks = []
        for entry in files:
            file = entry["file"]
            ids = list(rules.get(file, ()))
            playbooks.append({
                "file": file, "short_code": ids[0].rsplit("-", 1)[0] if ids else "",
                "rule_count": entry["rule_count"], "bytes": entry["bytes"], "rule_ids": ids,
            })
        self.log("list_playbooks", "playbooks/")
        return {"playbooks": playbooks}

    def get_playbook(self, name):
        if not name or name in {".", ".."} or any(char in name for char in "/\\\0") or is_forbidden_name(name):
            raise ToolError("Use a single, non-forbidden playbook filename or stem.")
        filename = name if name.endswith(".md") else f"{name}.md"
        if filename.casefold() == "readme.md":
            raise ToolError("The playbook index is not a playbook; use list_playbooks.")
        directory = self.root / "playbooks"
        candidate = directory / filename
        if is_forbidden_path(candidate):
            raise ToolError("Unsafe playbook path.")
        try:
            path = resolve_root(candidate)
        except ValueError:
            raise ToolError("Unsafe playbook path.") from None
        if not path.is_relative_to(directory) or path.suffix != ".md":
            raise ToolError("Playbook must resolve to a Markdown file inside playbooks/.")
        markdown = safe_read_text(path, root=self.root)
        if markdown is None:
            raise ToolError("Playbook is missing or unsafe to read.")
        ids = playbook_rule_ids(markdown)
        file = f"playbooks/{filename}"
        self.log("get_playbook", file, rules=ids)
        return {"file": file, "markdown": markdown, "rule_ids": ids}

    def search_memory(self, query, include_archive=False, limit=8):
        hits = search_memory(self.root, query, include_archive=include_archive, limit=limit)
        ids = list(dict.fromkeys(rule_id for hit in hits for rule_id in hit["rule_ids"]))
        self.log("search_memory", "search", rules=ids)
        return {"hits": hits}

    def ack_rules(self, rule_ids, project_key="", note=""):
        today = dt.date.today()
        _, playbook_rules = formal_playbook_rules(self.root, today)
        known = {rule["id"]: rule["file"] for rule in parse_profile(self.root, today, None)["rules"]}
        for file, ids in playbook_rules.items():
            known.update(dict.fromkeys(ids, file))
        acknowledged, unknown, files = [], [], set()
        for rule_id in dict.fromkeys(rule_ids):
            if rule_id in known:
                acknowledged.append(rule_id)
                files.add(known[rule_id])
            else:
                unknown.append(rule_id)
        recorded = bool(acknowledged) and self.log(
            "ack_rules", next(iter(files)) if len(files) == 1 else "rules",
            event="hit", rules=acknowledged, project=project_key,
        )
        return {"acknowledged": acknowledged, "unknown": unknown, "recorded": recorded}

    def call(self, name, arguments):
        if not isinstance(name, str) or name not in TOOLS:
            raise ToolError("Unknown tool.")
        schema = TOOLS[name]["inputSchema"]
        properties = schema["properties"]
        if not isinstance(arguments, dict) or arguments.keys() - properties.keys():
            raise ToolError("Expected a tool argument object with only the listed fields.")
        for key in schema["required"]:
            if key not in arguments:
                raise ToolError(f"Missing required argument: {key}.")
        for key, value in arguments.items():
            if not valid_value(value, properties[key]):
                raise ToolError(f"Invalid value for argument: {key}.")
        return getattr(self, name)(**arguments)


def rpc_error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def dispatch(request, memory):
    if not isinstance(request, dict):
        return rpc_error(None, -32600, "Invalid request")
    request_id = request.get("id")
    if request_id is not None and type(request_id) not in (str, int):
        return rpc_error(None, -32600, "Invalid request ID")
    method = request.get("method")
    if request.get("jsonrpc") != "2.0" or not isinstance(method, str):
        return rpc_error(request_id, -32600, "Invalid request")
    if "id" not in request:
        return None
    params = request.get("params", {})
    if not isinstance(params, dict):
        return rpc_error(request_id, -32602, "Invalid params")
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {
            "protocolVersion": version if isinstance(version, str) and version in PROTOCOLS else DEFAULT_PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": "0.1.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": list(TOOLS.values())}
    elif method == "tools/call":
        try:
            data = memory.call(params.get("name"), params.get("arguments", {}))
            result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]}
        except ToolError as exc:
            result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    else:
        return rpc_error(request_id, -32601, "Method not found")
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def messages(stream):
    """Read MCP newline-delimited messages and legacy Content-Length frames."""
    while line := stream.readline():
        if not line.strip():
            continue
        header, _, _ = line.partition(b":")
        if header.lower() not in {b"content-length", b"content-type"}:
            yield line
            continue
        length = None
        while line.strip():
            field, _, value = line.partition(b":")
            if field.lower() == b"content-length":
                value = value.strip()
                try:
                    length = int(value) if value.isdigit() else None
                except ValueError:
                    length = None
            line = stream.readline()
        if length is None:
            yield b""
            continue
        try:
            body = stream.read(length)
        except OverflowError:
            yield b""
            return
        if len(body) != length:
            yield b""
            return
        yield body


def serve(memory):
    for raw in messages(sys.stdin.buffer):
        try:
            request = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            response = rpc_error(None, -32700, "Parse error")
        else:
            response = dispatch(request, memory)
        if response is not None:
            print(json.dumps(response, separators=(",", ":")), flush=True)


def print_config(client, *, root, session, telemetry):
    python = str(Path(sys.executable).resolve())
    script = str(Path(__file__).resolve())
    selected = CLIENT_CONFIG if client == "all" else (client,)
    for name in selected:
        args = [script, "--agent", name]
        if root is not None:
            args.extend(("--root", str(root)))
        if session is not None:
            args.extend(("--session", session))
        if not telemetry:
            args.append("--no-telemetry")
        header = f"{name}: {CLIENT_CONFIG[name]}"
        if client == "all":
            print(f"\n# {header}")
        else:
            print(header, file=sys.stderr)
        if name == "codex":
            print(f"[mcp_servers.{SERVER_NAME}]")
            print(f"command = {json.dumps(python, ensure_ascii=False)}")
            print(f"args = {json.dumps(args, ensure_ascii=False)}")
            print("required = false")
        elif name == "opencode":
            print(json.dumps({"mcp": {SERVER_NAME: {
                "type": "local", "command": [python, *args], "enabled": True,
                "codemode": False, "pool": True,
            }}}, indent=2, ensure_ascii=False))
        else:
            settings = {
                "antigravity": {"tools": {tool_name: {"eager": True} for tool_name in TOOLS}},
                "pi": {"exposure": "direct"},
                "omp": {"type": "stdio", "timeout": 30_000},
            }
            print(json.dumps({"mcpServers": {SERVER_NAME: {
                "command": python, "args": args, **settings[name],
            }}}, indent=2, ensure_ascii=False))
        if name == "antigravity":
            print(
                f"Antigravity Ask mode: allow {SERVER_NAME} in the MCP policy. "
                "If launching via a wrapper, use -- to separate its options from the server command.",
                file=sys.stderr,
            )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", default=os.environ.get("OMNI_MEM_AGENT", "other"))
    parser.add_argument("--root", metavar="PATH")
    parser.add_argument("--session", metavar="ID")
    parser.add_argument("--no-telemetry", action="store_true")
    parser.add_argument("--print-config", choices=(*CLIENT_CONFIG, "all"))
    args = parser.parse_args(argv)
    try:
        root = resolve_root(args.root) if args.root is not None or not args.print_config else None
    except ValueError:
        parser.error("unsafe memory root")
    if args.print_config:
        print_config(args.print_config, root=root, session=args.session, telemetry=not args.no_telemetry)
        return 0
    agent = args.agent.strip().casefold()
    if agent not in VALID_AGENTS:
        agent = "other"
    session = args.session if args.session is not None else f"mcp-{agent}-{dt.datetime.now():%Y%m%d%H%M%S}-{os.getpid()}"
    serve(MemoryTools(root, agent, session, telemetry=not args.no_telemetry))
    return 0


if __name__ == "__main__":
    sys.exit(main())
