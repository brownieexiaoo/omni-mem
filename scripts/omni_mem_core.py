"""Shared parsers and telemetry for the omni-mem Markdown vault (stdlib only)."""

from __future__ import annotations

import datetime as dt
import errno
import fcntl
import json
import math
import os
import re
import stat
from collections import Counter, defaultdict, deque
from contextlib import contextmanager
from itertools import chain
from pathlib import Path

AGENTS_MAX_BYTES = 3072
AGENTS_MAX_LINES = 80
INBOX_MAX_ENTRIES = 15
INBOX_MAX_BYTES = 6144
PLAYBOOK_MAX_BYTES = 12288
PLAYBOOK_MAX_RULES = 30
PLAYBOOK_MAX_CHANGELOG = 10
RULE_FORGET_DAYS = 60
RULE_APPROACHING_DAYS = 45
LEDGER_MAX_ACTIVE = 12
LEDGER_STALE_DAYS = 45

VALID_AGENTS = {"antigravity", "codex", "pi", "omp", "opencode", "manual", "other"}
_SIGNALS = ("纠错", "新偏好", "阶段推进", "新断点")
VALID_SIGNALS = set(_SIGNALS)
VALID_TELEMETRY_EVENTS = {"read", "hit", "write", "promote", "retire", "session_start"}

DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_INBOX_ID = r"INB-\d{8}-\d{2}"
_INBOX_ID_RE = re.compile(_INBOX_ID)
_INBOX_REFERENCE_RE = re.compile(rf"({_INBOX_ID})(?:`?\s*(?:至|到|[–—~～])\s*`?({_INBOX_ID}))?")
CANONICAL_INBOX_RE = re.compile(
    rf"^-\s+({_INBOX_ID})\s*\|\s*(\d{{4}}-\d{{2}}-\d{{2}})\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*命中[：:]\s*(.+?)\s*$"
)
LEGACY_INBOX_RE = re.compile(r"^\s*-\s+(?:(INB-\S+)|(\d{4}-\d{2}-\d{2}))\b")
DISPOSITION_RE = re.compile(r"\s*\|\s*处理[：:]\s*(\d{4}-\d{2}-\d{2})\s+(.+?)\s*$")
CONTINUATION_RE = re.compile(r"^(?: {2,}|\t+)\s*[-*+]\s+(.+)")
HIT_SEGMENT_RE = re.compile(r"命中[：:]\s*(.+?)\s*$")
HIT_RULE_ID_RE = re.compile(r"\b([A-Z][A-Z0-9_-]*-\d{2,})\b")
RULE_MARKER_RE = re.compile(r"\[生效:(\d{4}-\d{2}-\d{2})\s*\|\s*活跃:(\d{4}-\d{2}-\d{2})\]")
LEGACY_RULE_MARKER_RE = re.compile(r"\[生效:\d{4}-\d{2}\s*\|\s*活跃:\d{4}-\d{2}\]")
_FENCE_RE = re.compile(r"(`{3,}|~{3,})(.*)")
_HEADING_RE = re.compile(r"##\s+(.+?)(?:\s+#+)?$")
_CHANGELOG_RE = re.compile(r"变更记录\b")
RULE_DECL_RE = re.compile(r"^\s*-\s+\*\*([A-Z][A-Z0-9_-]*-\d{2,})\*\*")
META_TAG_PATTERN = r"(?:`\[[^`\]]+\]`|\[[^\]]+\])"
TRAILING_META_BLOCK_RE = re.compile(rf"(?:{META_TAG_PATTERN}(?:\s*{META_TAG_PATTERN})*)\s*$")
META_TAG_TOKEN_RE = re.compile(r"`\[([^`\]]+)\]`|\[([^\]]+)\]")
CHANGELOG_ITEM_RE = re.compile(r"^\s*-\s+")
PROFILE_EXEMPT_SECTIONS = {"基本信息", "跨项目硬红线", "变更记录"}

_SECRET_NAMES = {
    ".aws", ".docker", ".envrc", ".git", ".git-credentials", ".gnupg", ".kube", ".netrc",
    ".npmrc", ".pypirc", ".ssh", "auth.json", "credentials.json", "credentials.yaml",
    "credentials.yml", "id_dsa", "id_ecdsa", "id_ed25519", "id_rsa",
}
_SECRET_SUFFIXES = (".key", ".pem", ".p12", ".pfx")
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def is_forbidden_name(name: str) -> bool:
    lower = name.casefold()
    return (
        lower == ".env" or lower.startswith(".env.")
        or lower in _SECRET_NAMES or lower.endswith(_SECRET_SUFFIXES)
    )


def _checked_path(path: Path) -> Path:
    """Resolve links one hop at a time, never traversing a forbidden component."""
    path = Path(path).expanduser().absolute()
    if any(map(is_forbidden_name, path.parts)):
        raise ValueError("Forbidden memory path")
    parts = deque(path.parts[1:])
    current = Path(path.anchor)
    links = 0
    while parts:
        part = parts.popleft()
        if part == "..":
            current = current.parent
            continue
        candidate = current / part
        try:
            link = Path(os.readlink(candidate))
        except OSError as exc:
            if exc.errno not in {errno.EINVAL, errno.ENOENT, errno.ENOTDIR}:
                raise
            current = candidate
            continue
        links += 1
        if links > 40 or any(map(is_forbidden_name, link.parts)):
            raise ValueError("Unsafe memory path")
        if link.is_absolute():
            current = Path(link.anchor)
            link_parts = link.parts[1:]
        else:
            link_parts = link.parts
        parts.extendleft(reversed(link_parts))
    return current


def resolve_root(root_override: str | Path | None = None) -> Path:
    if root_override is None:
        root_override = os.environ.get("OMNI_MEM_DIR") or Path.home() / ".omni-mem"
    try:
        return _checked_path(Path(root_override))
    except (OSError, ValueError, RuntimeError):
        raise ValueError("Unsafe memory root") from None


def resolve_code_root(code_override: str | Path | None = None) -> Path:
    if code_override is None:
        code_override = (
            os.environ.get("OMNI_MEM_CODE_DIR") or Path(__file__).resolve().parent.parent
        )
    try:
        return _checked_path(Path(code_override))
    except (OSError, ValueError, RuntimeError):
        raise ValueError("Unsafe code root") from None


def is_forbidden_path(path: str | Path) -> bool:
    try:
        _checked_path(Path(path))
    except (OSError, ValueError, RuntimeError):
        return True
    return False


@contextmanager
def _directory_fd(path: Path):
    fd = os.open(path.anchor, _DIRECTORY_FLAGS)
    try:
        for part in path.parts[1:]:
            child = os.open(part, _DIRECTORY_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _is_within_root(resolved: Path, root: str | Path) -> bool:
    try:
        resolved_root = _checked_path(Path(root))
    except (OSError, ValueError, RuntimeError):
        return False
    return resolved == resolved_root or resolved.is_relative_to(resolved_root)


def is_safe_regular_stat(info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def safe_read_bytes(path: str | Path, *, root: str | Path | None = None) -> bytes | None:
    try:
        resolved = _checked_path(Path(path))
        if resolved == resolved.parent:
            return None
        if root is not None and not _is_within_root(resolved, root):
            return None
        with _directory_fd(resolved.parent) as parent_fd:
            fd = os.open(resolved.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
            with os.fdopen(fd, "rb") as stream:
                if is_safe_regular_stat(os.fstat(stream.fileno())):
                    return stream.read()
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def safe_read_text(path: str | Path, *, root: str | Path | None = None) -> str | None:
    raw = safe_read_bytes(path, root=root)
    return None if raw is None else raw.decode("utf-8", errors="replace")


def resolve_docs_root(root: str | Path | None = None) -> Path:
    if root is not None:
        return Path(root).expanduser()
    value = os.environ.get("OMNI_MEM_DOCS_ROOT", "").strip()
    return Path(value).expanduser() if value else Path.home() / "my-docs"


def resolve_project_path(raw_path: str, root: str | Path | None = None) -> Path:
    """Resolve a ledger cell relative to its project base (by default ~/my-docs)."""
    cleaned = raw_path.strip().strip("`")
    if cleaned.startswith(("~/", "/")):
        return Path(cleaned).expanduser()
    return resolve_docs_root(root) / cleaned


def _files(directory: Path, pattern: str, *, root: str | Path | None = None,
           errors: list[str] | None = None) -> list[Path]:
    try:
        resolved = _checked_path(directory)
        if root is not None and not _is_within_root(resolved, root):
            raise ValueError("Unsafe directory")
        with _directory_fd(resolved) as fd:
            names = os.listdir(fd)
    except (OSError, ValueError, RuntimeError) as exc:
        if errors is not None and (not isinstance(exc, FileNotFoundError) or directory.is_symlink()):
            errors.append(f"{directory.name}/ 目录不可读或不安全")
        return []
    paths = []
    for name in sorted(names):
        if not Path(name).match(pattern):
            continue
        if is_forbidden_name(name):
            if errors is not None:
                errors.append(f"{directory.name}/ 存在禁止读取的文件名")
            continue
        paths.append(directory / name)
    return paths


def _iso_date(value: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat(value) if isinstance(value, str) and DATE_RE.fullmatch(value) else None
    except ValueError:
        return None


def _table_cells(line: str) -> list[str] | None:
    stripped = line.strip()
    if not stripped.startswith("|") or not stripped.endswith("|"):
        return None
    cols, buf = [], []
    escaped = False
    for ch in stripped[1:-1]:
        if escaped:
            buf.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
            buf.append(ch)
        elif ch == "|":
            cols.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if escaped:
        return None  # The final pipe was escaped, not a table boundary.
    cols.append("".join(buf).strip())
    return cols


def _separator(cols: list[str]) -> bool:
    return all(set(cell) <= {"-", ":"} for cell in cols)


def _unquote(value: str) -> str:
    return value.strip().strip("`")


def parse_agents(root: Path) -> dict:
    raw = safe_read_bytes(Path(root) / "AGENTS.md", root=root)
    lines = len(raw.decode("utf-8", errors="replace").splitlines()) if raw is not None else 0
    size = len(raw) if raw is not None else 0
    warnings = []
    if size > AGENTS_MAX_BYTES or lines > AGENTS_MAX_LINES:
        warnings.append(f"AGENTS.md 超限 ({lines}行/{size}B)")
    return {"exists": raw is not None, "lines": lines, "bytes": size, "warnings": warnings}


def _rule_metadata(line: str) -> tuple[str, list[str], dt.date | None, dt.date | None]:
    meta = TRAILING_META_BLOCK_RE.search(line)
    if not meta:
        return line, [], None, None
    block = meta.group()
    tags = [a or b for a, b in META_TAG_TOKEN_RE.findall(block)]
    dates = RULE_MARKER_RE.findall(block)
    effective, active = map(_iso_date, dates[-1]) if dates else (None, None)
    return line[:meta.start()], tags, effective, active


def _effective_active(active: dt.date | None, hit: dt.date | None) -> dt.date | None:
    return max(active, hit) if active and hit else active or hit


def _rule_activity(active: dt.date | None, hit: dt.date | None, today: dt.date, permanent: bool):
    latest = _effective_active(active, hit)
    idle = (today - latest).days if latest else None
    if permanent:
        status = "permanent"
    elif active is not None and idle >= RULE_FORGET_DAYS:
        status = "forgetting"
    elif active is not None and idle >= RULE_APPROACHING_DAYS:
        status = "approaching"
    else:
        status = "active"
    return latest, idle, status


def _forgetting_message(rule_id: str, source_name: str, idle_days: int) -> str:
    return f"{rule_id}({source_name}, {idle_days}天)"


def check_rule_forgetting(
    line: str,
    lineno: int,
    source_name: str,
    fallback_stem: str,
    today: dt.date,
    hits_map: dict[str, dt.date],
    *,
    explicit_rule_id: str | None = None,
) -> str | None:
    _, tags, _, active = _rule_metadata(line)
    if active is None or "常驻" in tags:
        return None
    match = RULE_DECL_RE.match(line)
    if not match or match[1].startswith("SEC-"):
        return None
    rule_id = explicit_rule_id or match[1]
    _, idle_days, status = _rule_activity(active, hits_map.get(rule_id), today, permanent=False)
    if status == "forgetting":
        return _forgetting_message(rule_id, source_name, idle_days)
    return None


def _formal_rule(line: str, lineno: int, file: str, rule_id: str, today: dt.date,
                 hits: dict[str, dt.date], *, exempt: bool = False) -> dict:
    body, tags, effective, active = _rule_metadata(line)
    latest, idle, status = _rule_activity(active, hits.get(rule_id), today, exempt or "常驻" in tags)
    source = next((tag.removeprefix("源自:").strip() for tag in tags if tag.startswith("源自:")), None)
    body = RULE_DECL_RE.sub("", body, count=1).strip(" \t:：")
    return {
        "id": rule_id, "file": file, "line": lineno, "text": body, "tags": tags,
        "status": status, "effective_date": effective.isoformat() if effective else None,
        "active_date": active.isoformat() if active else None,
        "effective_active_date": latest.isoformat() if latest else None,
        "idle_days": idle, "source_inb_id": source,
    }


def iter_markdown_lines(lines):
    """Yield original line numbers and level-two headings outside fenced examples."""
    fence = ""
    for lineno, line in enumerate(lines, 1):
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence) and not stripped.strip(fence[0]):
                fence = ""
            continue
        opener = _FENCE_RE.fullmatch(stripped)
        if opener and not (opener[1][0] == "`" and "`" in opener[2]):
            fence = opener[1]
            continue
        heading = _HEADING_RE.fullmatch(stripped)
        yield lineno, line, heading[1] if heading else None


def parse_rule_document(lines: list[str], file: str, today: dt.date,
                        latest_hits: dict[str, dt.date] | None = None) -> dict:
    """Parse active declarations up to the first changelog, retaining source positions."""
    profile = file == "profile.md"
    info, rules, forgetting = [], [], []
    hits = latest_hits or {}
    section = ""
    changelog_items = legacy_dates = 0
    for lineno, line, heading in iter_markdown_lines(lines):
        if heading is not None:
            if _CHANGELOG_RE.match(section):
                break
            section = heading
            continue
        if _CHANGELOG_RE.match(section):
            if CHANGELOG_ITEM_RE.match(line):
                changelog_items += 1
            continue
        if profile and section == "基本信息":
            if CHANGELOG_ITEM_RE.match(line):
                info.append(CHANGELOG_ITEM_RE.sub("", line, count=1))
            continue
        decl = RULE_DECL_RE.match(line)
        if not decl:
            continue
        rule_id = decl[1]
        exempt = rule_id.startswith("SEC-") or (
            profile and (section in PROFILE_EXEMPT_SECTIONS or not rule_id.startswith("PREF-"))
        )
        rule = _formal_rule(line, lineno, file, rule_id, today, hits, exempt=exempt)
        rules.append(rule)
        if any(LEGACY_RULE_MARKER_RE.fullmatch(f"[{tag}]") for tag in rule["tags"]):
            legacy_dates += 1
        if rule["status"] == "forgetting":
            forgetting.append(_forgetting_message(rule_id, Path(file).name, rule["idle_days"]))
    return {"rules": rules, "basic_info": info, "forgetting": forgetting,
            "legacy_dates": legacy_dates, "changelog_items": changelog_items}


def index_active_rules(profile: dict, playbooks: dict) -> dict[str, list[dict]]:
    by_id = defaultdict(list)
    for rule in chain(profile["rules"], playbooks["rules"]):
        by_id[rule["id"]].append(rule)
    return by_id


def parse_profile(root: Path, today: dt.date, latest_hits: dict[str, dt.date] | None) -> dict:
    raw = safe_read_bytes(Path(root) / "profile.md", root=root)
    lines = raw.decode("utf-8", errors="replace").splitlines() if raw is not None else []
    parsed = parse_rule_document(lines, "profile.md", today, latest_hits)
    warnings = []
    legacy_dates = parsed["legacy_dates"]
    if legacy_dates:
        warnings.append(f"profile.md 有 {legacy_dates} 条规则仍用月级日期（需改为 YYYY-MM-DD）")
    return {
        "exists": raw is not None, "bytes": len(raw) if raw is not None else 0, "lines": len(lines),
        **parsed, "warnings": warnings,
    }


def read_playbook(root: Path, filename: str) -> bytes | None:
    try:
        directory = resolve_root(root) / "playbooks"
        path = _checked_path(directory / filename)
    except (OSError, ValueError, RuntimeError):
        return None
    if not path.is_relative_to(directory) or path.suffix != ".md" or path.name.casefold() == "readme.md":
        return None
    return safe_read_bytes(path, root=directory)


def parse_playbooks(root: Path, today: dt.date, latest_hits: dict[str, dt.date] | None) -> dict:
    files, rules, forgetting, warnings = [], [], [], []
    errors = []
    for path in _files(Path(root) / "playbooks", "*.md", root=root, errors=errors):
        if path.name.lower() == "readme.md":
            continue
        file = f"playbooks/{path.name}"
        raw = read_playbook(root, path.name)
        if raw is None:
            errors.append(f"{file} 不可读或不安全")
            continue
        lines = raw.decode("utf-8", errors="replace").splitlines()
        parsed = parse_rule_document(lines, file, today, latest_hits)
        rules.extend(parsed["rules"])
        forgetting.extend(parsed["forgetting"])
        rule_count = len(parsed["rules"])
        legacy_dates = parsed["legacy_dates"]
        changelog_items = parsed["changelog_items"]
        file_warnings = []
        if len(raw) >= PLAYBOOK_MAX_BYTES or rule_count >= PLAYBOOK_MAX_RULES:
            file_warnings.append(f"手册 {path.name} 建议压缩 ({rule_count}条/{len(raw)/1024:.1f}KB)")
        if changelog_items > PLAYBOOK_MAX_CHANGELOG:
            file_warnings.append(f"手册 {path.name} 变更记录>{PLAYBOOK_MAX_CHANGELOG}条")
        if legacy_dates:
            file_warnings.append(f"手册 {path.name} 有 {legacy_dates} 条规则仍用月级日期（需改为 YYYY-MM-DD）")
        warnings.extend(file_warnings)
        files.append({
            "file": file, "bytes": len(raw), "lines": len(lines), "rule_count": rule_count,
            "changelog_items": changelog_items, "legacy_dates": legacy_dates, "warnings": file_warnings,
        })
    return {"count": len(files), "files": files, "rules": rules, "forgetting": forgetting,
            "warnings": warnings, "errors": errors}


def parse_ledger(root: Path, today: dt.date, check_paths: bool = True) -> dict:
    raw = safe_read_bytes(Path(root) / "ledger.md", root=root)
    project_keys = set()
    projects, broken, stale, missing_date, warnings = [], [], [], [], []
    for line in raw.decode("utf-8", errors="replace").splitlines() if raw is not None else ():
        cols = _table_cells(line)
        if not cols or len(cols) < 6 or cols[0] == "项目名" or _separator(cols):
            continue
        name, path, entry, current_status, next_step, last_updated = cols[:6]
        project_keys.add(name)
        path_ok = None
        if check_paths:
            try:
                path_ok = _checked_path(resolve_project_path(path)).exists()
            except (OSError, ValueError, RuntimeError):
                path_ok = False
            if not path_ok:
                broken.append(name)
        match = DATE_RE.search(last_updated)
        updated = _iso_date(match.group(1)) if match else None
        idle_days = (today - updated).days if updated else None
        is_stale = idle_days is not None and idle_days > LEDGER_STALE_DAYS
        if is_stale:
            stale.append(name)
        if updated is None:
            missing_date.append(name)
        status = "broken" if path_ok is False else "missing-date" if updated is None else "stale" if is_stale else "ok"
        projects.append({
            "project_key": name, "path": _unquote(path), "entry": _unquote(entry),
            "current_status": current_status, "next_step": next_step,
            "last_updated": updated.isoformat() if updated else None, "idle_days": idle_days,
            "status": status, "file": "ledger.md",
        })
    if len(projects) > LEDGER_MAX_ACTIVE:
        warnings.append(f"台账活跃项过多 ({len(projects)}个)")
    if broken:
        warnings.append("失效路径: " + "、".join(broken))
    if stale:
        warnings.append(f"停滞>{LEDGER_STALE_DAYS}天: " + "、".join(stale))
    if missing_date:
        warnings.append("待确认推进日期: " + "、".join(missing_date))
    return {
        "exists": raw is not None, "bytes": len(raw) if raw is not None else 0, "active_count": len(projects),
        "project_keys": project_keys, "projects": projects, "broken": broken, "stale": stale,
        "missing_date": missing_date, "warnings": warnings,
    }


def collect_latest_hits(
    inbox_entries, archived_entries, *, today=None, explicit_hits=None,
) -> tuple[dict[str, dt.date], list[str]]:
    """Use record dates only. Explicit rule-to-date overrides are strictly opt-in."""
    today = today or dt.date.today()
    latest, seen, warnings = {}, {}, []

    def apply(date, rules, source):
        day = date if type(date) is dt.date else _iso_date(date)
        if day is None:
            return
        if day > today:
            warnings.append(f"{source} 记录日期在未来 ({day})，已忽略")
            return
        for rule_id in rules:
            if rule_id not in latest or day > latest[rule_id]:
                latest[rule_id] = day

    def collect(entries, default_file):
        for entry in entries:
            file = entry.get("file") or default_file
            location = f"{file}:L{entry.get('line', '?')}"
            inb_id = entry.get("id")
            if inb_id:
                first_file, first_location = seen.setdefault(inb_id, (file, location))
                if first_file != file:
                    warnings.append(f"收件箱跨文件重复 ID: {inb_id} ({first_location}, {location})")
            apply(entry.get("date"), entry["rule_ids"], location)

    collect(inbox_entries, "inbox.md")
    collect(archived_entries, "archive/inbox-*.md")
    if explicit_hits is not None:
        for rule_id, date in explicit_hits.items():
            apply(date, (rule_id,), rule_id)
    return latest, warnings


def parse_inbox_file(
    path: Path,
    known_projects: set[str] | None = None,
    archived: bool = False,
    *,
    root: str | Path | None = None,
    include_hits: bool = True,
) -> dict:
    path = Path(path)
    raw = safe_read_bytes(path, root=root)
    entries, unknown_projects, warnings = [], [], []
    seen_ids = defaultdict(list)
    legacy_or_bad = 0
    current = None
    for lineno, original in enumerate(raw.decode("utf-8", errors="replace").splitlines() if raw is not None else (), 1):
        disposition_match = DISPOSITION_RE.search(original) if archived else None
        line = original[:disposition_match.start()] if disposition_match else original
        canonical = CANONICAL_INBOX_RE.match(line)
        legacy = None if canonical else LEGACY_INBOX_RE.match(line)
        if canonical:
            inb_id, date_str, agent, project, signal, summary, hit_str = (v.strip() for v in canonical.groups())
            entry_date = _iso_date(date_str)
            if agent not in VALID_AGENTS or signal not in VALID_SIGNALS:
                legacy_or_bad += 1
            if entry_date is None:
                legacy_or_bad += 1
            if known_projects is not None and project != "global" and project not in known_projects:
                unknown_projects.append(f"{project}(L{lineno})")
        elif legacy:
            legacy_or_bad += 1
            inb_id = legacy.group(1) or ""
            date_match, hit_match = DATE_RE.search(line), HIT_SEGMENT_RE.search(line)
            entry_date = _iso_date(date_match.group(1)) if date_match else None
            hit_str = hit_match.group(1) if hit_match else ""
            agent = project = signal = ""
            summary = line.strip().removeprefix("-").strip()
        else:
            continuation = CONTINUATION_RE.match(original) if current is not None else None
            wrapped = current and current["details"] and original.startswith(("    ", "\t")) and original.strip()
            if continuation or wrapped:
                if current["raw_text"].count("\n") < 4:  # Head and children share a five-line limit.
                    if continuation:
                        current["details"].append(continuation.group(1))
                    else:
                        current["details"][-1] += "\n" + original.strip()
                    current["raw_text"] += "\n" + original
            else:
                current = None
            continue
        if inb_id:
            seen_ids[inb_id].append(lineno)
        hits = HIT_RULE_ID_RE.findall(hit_str)
        current = {
            "id": inb_id, "date": entry_date.isoformat() if entry_date else None,
            "agent": agent, "project": project, "signal": signal, "summary": summary, "rule_ids": hits,
            "raw_text": original, "details": [], "line": lineno, "archived": archived,
            "file": f"archive/{path.name}" if archived else path.name,
            "disposition_date": disposition_match.group(1) if disposition_match else None,
            "disposition": disposition_match.group(2) if disposition_match else None,
        }
        entries.append(current)
    size = len(raw) if raw is not None else 0
    if not archived and (len(entries) >= INBOX_MAX_ENTRIES or size >= INBOX_MAX_BYTES):
        warnings.append(f"收件箱达阈值 ({len(entries)}条/{size/1024:.1f}KB)")
    if legacy_or_bad:
        warnings.append(f"收件箱有 {legacy_or_bad} 条旧格式/字段不完整（需补全 INB- 编号、agent 或规范信号）")
    duplicates = [f"{inb_id}({','.join(f'L{n}' for n in lines)})"
                  for inb_id, lines in seen_ids.items() if len(lines) > 1]
    if duplicates:
        warnings.append("收件箱存在重复 ID: " + "、".join(duplicates))
    if unknown_projects:
        warnings.append("收件箱存在未登记项目键: " + "、".join(unknown_projects))
    return {
        "exists": raw is not None, "bytes": size, "entries_count": len(entries), "entries": entries,
        "latest_hits": collect_latest_hits(entries, ())[0] if include_hits else {}, "warnings": warnings,
    }


ARCHIVED_INBOX_RE = re.compile(r"inbox-\d{4}-(?:0[1-9]|1[0-2])\.md")


def collect_explicit_ack_hits(events: list[dict]) -> dict[str, dt.date]:
    """Extract latest validated calendar hit date per rule from explicit ack_rules events."""
    latest: dict[str, dt.date] = {}
    for event in events:
        if event.get("event") != "hit":
            continue
        day = _iso_date((event.get("ts") or "")[:10])
        if day is None:
            continue
        for rule_id in event.get("rules") or ():
            if rule_id not in latest or day > latest[rule_id]:
                latest[rule_id] = day
    return latest


def archived_inbox_entries(root: Path):
    for path in _files(Path(root) / "archive", "inbox-*.md", root=root):
        if ARCHIVED_INBOX_RE.fullmatch(path.name):
            yield from parse_inbox_file(path, archived=True, root=root, include_hits=False)["entries"]


def parse_all_archives(root: Path) -> dict:
    archive = Path(root) / "archive"
    inbox_entries = list(archived_inbox_entries(root))
    retired_rules, archived_projects = [], []
    retired_file = "archive/retired-rules.md"
    for lineno, line in enumerate((safe_read_text(archive / "retired-rules.md", root=root) or "").splitlines(), 1):
        if not line.startswith("- "):
            continue
        cells = [cell.strip() for cell in line[2:].split("|", 4)]
        if len(cells) != 5 or _iso_date(cells[0]) is None:
            continue
        retired_date, original_file, rule_id, reason, text = cells
        body, tags, effective, active = _rule_metadata(text)
        source = next((tag.removeprefix("源自:").strip() for tag in tags if tag.startswith("源自:")), None)
        retired_rules.append({
            "id": _unquote(rule_id), "file": _unquote(original_file), "archive_file": retired_file,
            "line": lineno, "status": "retired", "retired_date": retired_date, "reason": reason,
            "text": RULE_DECL_RE.sub("", body, count=1).strip(" \t:："), "tags": tags,
            "effective_date": effective.isoformat() if effective else None,
            "active_date": active.isoformat() if active else None,
            "effective_active_date": active.isoformat() if active else None,
            "idle_days": None, "source_inb_id": source,
        })
    for line in (safe_read_text(archive / "ledger-archive.md", root=root) or "").splitlines():
        cols = _table_cells(line)
        if not cols or len(cols) < 5 or cols[0] == "项目名" or _separator(cols):
            continue
        name, path, archive_date, reason, final_status = cols[:5]
        archived_projects.append({
            "project_key": name, "path": _unquote(path), "archived_date": _unquote(archive_date),
            "reason": reason, "final_status": final_status, "status": "archived", "file": "archive/ledger-archive.md",
        })
    return {"inbox_entries": inbox_entries, "retired_rules": retired_rules, "archived_projects": archived_projects}


_WEEKLY_FIELDS = {
    "提案ID": "id", "来源ID": "source_id", "建议去向": "destination", "建议规则ID": "rule_id",
    "规则摘要": "summary", "结论": "conclusion", "目标对象": "target", "当前指标": "metric",
    "建议动作": "action", "原文件": "file", "规则ID": "rule_id", "末次活跃": "last_active",
}


def parse_weekly_reviews(root: Path) -> list[dict]:
    reviews = []
    for path in reversed(_files(Path(root) / "weekly", "????-??-??.md", root=root)):
        if _iso_date(path.stem) is None:
            continue
        text = safe_read_text(path, root=root)
        if text is None:
            continue
        review = {"date": path.stem, "filename": path.name, "trigger_note": "",
                  "promotions": [], "compressions": [], "forgettings": []}
        fields, table = [], None
        in_trigger = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith(">"):
                note = stripped[1:].strip()
                trigger = re.match(r"^\**触发(?:原因)?[：:]\**\s*(.*)$", note)
                if trigger:
                    review["trigger_note"] = trigger.group(1)
                    in_trigger = True
                elif in_trigger:
                    review["trigger_note"] += "\n" + note
            else:
                in_trigger = False
            cols = _table_cells(line)
            if not cols:
                fields, table = [], None
                continue
            if cols[0] == "提案ID":
                fields = [_WEEKLY_FIELDS.get(col, col) for col in cols]
                table = ("promotions" if "来源ID" in cols else "compressions" if "目标对象" in cols
                         else "forgettings" if "原文件" in cols else None)
                continue
            if table and len(cols) == len(fields) and not _separator(cols):
                row = {key: col.replace(r"\|", "|") for key, col in zip(fields, cols)}
                for key in ("id", "source_id", "rule_id", "conclusion", "file", "target", "last_active"):
                    if key in row:
                        row[key] = _unquote(row[key])
                if row["id"] not in {"", "—", "-", "无"}:
                    review[table].append(row)
        reviews.append(review)
    return reviews


_PATH_WORD_RE = re.compile(r"""[^\s/\\`"'<>:;,|=()\[\]{}!?]+""")
_CREDENTIAL_RE = re.compile(
    r"\b(?:Bearer\s+\S+|(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[\w-]{12,}"
    r"|(?:AKIA|ASIA)[A-Z0-9]{16}|eyJ[\w-]+\.[\w-]+\.[\w-]+)"
    r"|(?:api[-_ ]?key|(?:secret[-_ ]?)?access[-_ ]?key(?:[-_ ]?id)?|private[-_ ]?key"
    r"|password|passwd|pwd|token|secret|authorization|cookie|auth[-_ ]?state)['\"]?\s*[:=]\s*\S+"
    r"|://[^/\s:@]+:[^/\s@]*@|-----BEGIN [^-]*PRIVATE KEY-----",
    re.IGNORECASE,
)
_TIMESTAMP_RE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"
)
_TELEMETRY_FIELDS = {"event_id", "ts", "agent", "event", "file", "project", "project_key",
                     "signal", "inbox_id", "session", "tool", "confidence"}


def _unsafe_telemetry_value(value: str) -> bool:
    return bool(_CREDENTIAL_RE.search(value)) or any(
        is_forbidden_name(word.rstrip(".")) for word in _PATH_WORD_RE.findall(value)
    )


def _unsafe_telemetry_file(root: Path, file: str) -> bool:
    if not file:
        return False
    if "\\" in file or "://" in file or ".." in Path(file).parts or file.startswith("~"):
        return True
    try:
        path = _checked_path(root / file)
        if path == root or not path.is_relative_to(root):
            return True
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False  # History can reference a carrier that no longer exists.
        if file == "playbooks/":
            return not stat.S_ISDIR(info.st_mode)
        return not is_safe_regular_stat(info)
    except (OSError, ValueError, RuntimeError):
        return True


def ledger_project_index(ledger: dict) -> dict[str, str | None]:
    """A repeated key, even with identical spelling, is ambiguous."""
    index = {}
    for row in ledger["projects"]:
        key = row["project_key"]
        folded = key.casefold()
        index[folded] = None if folded in index else key
    return index


def normalize_telemetry_record(record: object, *, root: Path, project_index=None, file_cache=None) -> dict:
    if not isinstance(record, dict) or record.keys() - _TELEMETRY_FIELDS - {"rules"}:
        raise ValueError("Invalid telemetry fields")
    rules = record.get("rules", [])
    if not isinstance(rules, list) or not all(isinstance(rule, str) for rule in rules):
        raise ValueError("Telemetry rules must be a list of strings")
    for key, value in record.items():
        if key != "rules" and not isinstance(value, str):
            raise ValueError("Telemetry fields must be strings")
    if not record.get("event_id", "").strip():
        raise ValueError("Missing telemetry event ID")
    ts = record.get("ts", "")
    if not _TIMESTAMP_RE.fullmatch(ts):
        raise ValueError("Invalid telemetry timestamp")
    try:
        dt.datetime.fromisoformat(ts[:19])
    except ValueError:
        raise ValueError("Invalid telemetry timestamp") from None
    signal = record.get("signal")
    if (record.get("agent") not in VALID_AGENTS or record.get("event") not in VALID_TELEMETRY_EVENTS
            or signal and signal not in VALID_SIGNALS):
        raise ValueError("Unknown telemetry agent, event, or signal")
    if any(_unsafe_telemetry_value(v) for k, v in record.items() if k != "rules") or any(
        map(_unsafe_telemetry_value, rules)
    ):
        raise ValueError("Forbidden telemetry content")
    file = record.get("file", "")
    if file_cache is None or file not in file_cache:
        if _unsafe_telemetry_file(root, file):
            raise ValueError("Forbidden telemetry file reference")
        if file_cache is not None:
            file_cache.add(file)
    project = record.get("project", "").strip()
    alias = record.get("project_key", "").strip()
    if project and alias and project.casefold() != alias.casefold():
        raise ValueError("Conflicting telemetry project keys")
    project = project or alias
    if project:
        if project_index is None:
            project_index = ledger_project_index(parse_ledger(root, dt.date.today(), check_paths=False))
        # Historical records may refer to a project that has since been archived.
        project = project_index.get(project.casefold(), project)
        if not project or _unsafe_telemetry_value(project):
            raise ValueError("Ambiguous or unsafe telemetry project")
    normalized = record.copy()
    normalized.pop("project_key", None)
    normalized["project"] = project
    normalized["event_id"] = record["event_id"].strip()
    return normalized


def read_telemetry_events(root: Path, *, project_index=None) -> dict:
    root = resolve_root(root)
    files, events = [], []
    seen = set()
    safe_files = set()
    malformed = 0
    for path in _files(root / "telemetry", "events-*.jsonl", root=root):
        raw = safe_read_bytes(path, root=root)
        if raw is None:
            continue
        files.append(f"telemetry/{path.name}")
        for line in raw.splitlines():
            if not line.strip():
                continue
            try:
                if project_index is None:
                    project_index = ledger_project_index(parse_ledger(root, dt.date.today(), check_paths=False))
                event = normalize_telemetry_record(json.loads(line), root=root, project_index=project_index,
                                                   file_cache=safe_files)
            except (ValueError, RecursionError):
                malformed += 1
                continue
            event_id = event["event_id"]
            if event_id in seen:
                continue
            seen.add(event_id)
            events.append(event)
    return {"files": files, "events": events, "malformed_lines": malformed}


def append_telemetry_event(
    root: Path, *, agent: str, event: str, file: str = "", rules: list[str] | None = None,
    project: str = "", signal: str = "", inbox_id: str = "", session: str = "", tool: str = "",
    confidence: str = "high", project_key: str | None = None,
) -> dict:
    root = resolve_root(root)
    now = dt.datetime.now().astimezone()
    record = normalize_telemetry_record({
        "event_id": f"{now:%Y%m%d%H%M%S%f}-{os.getpid()}-{os.urandom(8).hex()}",
        "ts": now.isoformat(), "agent": agent, "event": event, "file": file,
        "rules": [] if rules is None else rules, "project": project, "signal": signal,
        "project_key": "" if project_key is None else project_key,
        "inbox_id": inbox_id, "session": session, "tool": tool, "confidence": confidence,
    }, root=root)
    line = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    try:
        with _directory_fd(root) as root_fd:
            try:
                os.mkdir("telemetry", 0o700, dir_fd=root_fd)
            except FileExistsError:
                pass
            tele_fd = os.open("telemetry", _DIRECTORY_FLAGS, dir_fd=root_fd)
            try:
                fd = os.open(
                    f"events-{now:%Y-%m}.jsonl",
                    os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                    0o600, dir_fd=tele_fd,
                )
                with os.fdopen(fd, "a+b") as stream:
                    fcntl.flock(stream, fcntl.LOCK_EX)
                    if not is_safe_regular_stat(os.fstat(stream.fileno())):
                        raise ValueError("Unsafe telemetry destination")
                    if stream.seek(0, os.SEEK_END):
                        stream.seek(-1, os.SEEK_END)
                        if stream.read(1) != b"\n":
                            line = b"\n" + line  # Keep a previous partial record isolated.
                    stream.write(line)
                    stream.flush()
                    os.fsync(stream.fileno())
            finally:
                os.close(tele_fd)
    except OSError as exc:
        raise OSError(exc.errno, "Cannot append telemetry event") from None
    return record


_SEARCH_WORD_RE = re.compile(r"[\u3400-\u9fff]+|[^\W\u3400-\u9fff]+(?:-[^\W\u3400-\u9fff]+)*")
_CJK_RE = re.compile(r"[\u3400-\u9fff]")


def _search_tokens(text: str):
    for word in _SEARCH_WORD_RE.findall(text):
        if _CJK_RE.match(word) and len(word) > 1:
            yield from (word[i:i + 2] for i in range(len(word) - 1))
        else:
            yield word


def _search_documents(root: Path, include_archive: bool):
    today = dt.date.today()
    profile = parse_profile(root, today, None)
    playbooks = parse_playbooks(root, today, None)
    ledger = parse_ledger(root, today, check_paths=False)
    inbox = parse_inbox_file(root / "inbox.md", root=root, include_hits=False)
    archives = parse_all_archives(root) if include_archive else None

    for rules, kind in ((profile["rules"], "rule"), (playbooks["rules"], "rule"),
                        (archives["retired_rules"] if archives else (), "retired_rule")):
        for rule in rules:
            yield (kind, rule["id"], rule["id"], rule.get("archive_file") or rule["file"],
                   rule["text"], [rule["id"]])
    for projects, kind in ((ledger["projects"], "project"),
                           (archives["archived_projects"] if archives else (), "archived_project")):
        for project in projects:
            body = " ".join(project[key] for key in ("path", "entry", "current_status", "next_step",
                                                     "reason", "final_status") if key in project)
            yield (kind, project["project_key"], project["project_key"], project["file"], body, [])
    for entries, kind in ((inbox["entries"], "inbox"),
                          (archives["inbox_entries"] if archives else (), "archived_inbox")):
        for entry in entries:
            title = " · ".join(filter(None, (entry["id"], entry["project"], entry["signal"])))
            body = " ".join(filter(None, (entry["summary"], *entry["details"], entry["disposition"])))
            yield (kind, entry["id"], title or entry["file"], entry["file"], body, entry["rule_ids"])


def _snippet(text: str, query: str, terms: tuple[str, ...]) -> str:
    text = " ".join(text.split())
    if len(text) <= 180:
        return text
    folded = text.casefold()
    match = folded.find(query)
    if match < 0:
        match = min((pos for term in terms if (pos := folded.find(term)) >= 0), default=0)
    start = max(0, match - 40)
    end = start + 180
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def search_memory(root: Path, query: str, include_archive: bool = False, limit: int = 10) -> list[dict]:
    query = " ".join(query.casefold().split())
    terms = tuple(dict.fromkeys(_search_tokens(query)))
    if not terms or limit <= 0:
        return []
    docs, frequencies = [], Counter()
    total_length = 0
    for doc in _search_documents(Path(root), include_archive):
        _, _, title, file, body, rule_ids = doc
        text = " ".join((title, file, *rule_ids, body)).casefold()
        tokens = Counter(_search_tokens(text))
        length = sum(tokens.values())
        counts = {term: tokens[term] or int(term in text) for term in terms}
        frequencies.update(term for term, count in counts.items() if count)
        docs.append((doc, text, length, counts))
        total_length += length
    average_length = total_length / len(docs) if total_length else 1
    weights = {
        term: math.log1p((len(docs) - count + 0.5) / (count + 0.5))
        for term, count in frequencies.items()
    }
    results = []
    for doc, text, length, counts in docs:
        norm = 1.2 * (0.25 + 0.75 * length / average_length)
        score = sum(weights[term] * 2.2 * count / (count + norm)
                    for term, count in counts.items() if count)
        if not score:
            continue
        kind, id_, title, file, body, rule_ids = doc
        score += (2.0 if query in title.casefold() else 0.0) + (1.0 if query in text else 0.0)
        results.append((score, kind, id_, title, file, body, rule_ids))
    results.sort(key=lambda result: (-result[0], result[4], result[2], result[3]))
    return [
        {"kind": kind, "id": id_, "title": title, "source_file": file,
         "snippet": _snippet(body, query, terms), "score": round(score, 6), "rule_ids": rule_ids}
        for score, kind, id_, title, file, body, rule_ids in results[:limit]
    ]


_PROPOSAL_STATUS = {"已批准": "approved", "已跳过": "skipped", "待确认": "pending", "延后": "pending"}


def _proposals(weekly: list[dict]):
    for review in weekly:
        for kind in ("promotions", "compressions", "forgettings"):
            for row in review[kind]:
                yield kind, {"date": review["date"], "key": f"{review['date']}/{row['id']}",
                             "status": _PROPOSAL_STATUS.get(row.get("conclusion"), "pending"), **row}


def _source_ids(raw: str | None) -> list[str]:
    if not raw:
        return []
    ids = _INBOX_ID_RE.findall(raw)
    if ids:
        return list(dict.fromkeys(ids))
    parts = [part.strip(" `") for part in re.split(r"[,，、;；]+", raw)]
    return list(dict.fromkeys(part for part in parts if part and part not in {"—", "-", "无"}))


def _link_entries(entries: list[dict], rules: list[dict], proposals: list[tuple[str, dict]]) -> list[dict]:
    by_source, promoted_rules = defaultdict(list), defaultdict(list)
    entry_ids = sorted({entry["id"] for entry in entries if entry["id"]})
    for kind, proposal in proposals:
        if kind == "promotions" and proposal.get("source_id"):
            for source_id in _source_ids(proposal["source_id"]):
                by_source[source_id].append(proposal)
                if proposal["status"] == "approved" and proposal.get("rule_id"):
                    promoted_rules[source_id].append(proposal["rule_id"])
        elif kind == "compressions":
            sources = set()
            for first, last in _INBOX_REFERENCE_RE.findall(proposal.get("action", "")):
                if last:
                    sources.update(id_ for id_ in entry_ids if first <= id_ <= last)
                else:
                    sources.add(first)
            for source_id in sources:
                by_source[source_id].append(proposal)
    for rule in rules:
        for source_id in _source_ids(rule.get("source_inb_id")):
            promoted_rules[source_id].append(rule["id"])
    for entry in entries:
        entry["linked_proposals"] = by_source.get(entry["id"], [])
        entry["linked_rules"] = list(dict.fromkeys(entry["rule_ids"] + promoted_rules.get(entry["id"], [])))
    return sorted(entries, key=lambda entry: (entry["date"] or "", entry["id"]), reverse=True)


def _rule_outcome(file: str) -> str | None:
    if "profile.md" in file:
        return "profile"
    if "playbooks/" in file:
        return "playbooks"
    return None


def _metabolism_flow(entries: list[dict], rules: list[dict], proposals: list[tuple[str, dict]],
                     ledger: list[dict]) -> dict:
    edges = defaultdict(dict)
    edge_items = defaultdict(set)

    def add(source: str, target: str, status: str, item_key: str, *ids: str):
        if item_key:
            edge_items[source, target, status].add(item_key)
        edges[source, target, status].update(dict.fromkeys(filter(None, ids)))

    linked_approvals = set()
    for kind, proposal in proposals:
        sources = _source_ids(proposal.get("source_id"))
        evidence = (*sources, proposal["key"])
        status = proposal["status"]
        if kind == "promotions":
            if sources:
                add("inbox", "weekly", status, proposal["key"], *evidence)
            outcome = _rule_outcome(proposal.get("destination", ""))
            if outcome:
                add("weekly", outcome, status, proposal["key"], *evidence)
                if status == "approved":
                    for source_id in sources:
                        linked_approvals.add((source_id, proposal.get("rule_id")))
        elif kind == "forgettings":
            add("weekly", "retired", status, proposal["key"], proposal["key"], proposal.get("rule_id", ""))
        elif "archive/" in proposal.get("action", "") or "归档" in proposal.get("action", ""):
            add("weekly", "archive", status, proposal["key"], proposal["key"])

    for entry in entries:
        entry_id, signal, archived = entry["id"], entry["signal"], entry["archived"]
        if signal in VALID_SIGNALS:
            add(signal, "inbox", "archived" if archived else "pending", entry_id, entry_id)
        if archived:
            add("inbox", "archive", "archived", entry_id, entry_id)
        if "台账" in (entry["disposition"] or ""):
            add("inbox", "ledger", "approved", entry_id, entry_id)
        for proposal in entry["linked_proposals"]:
            if "action" in proposal:
                add("inbox", "weekly", proposal["status"], proposal["key"], entry_id, proposal["key"])
    for rule in rules:
        sources = _source_ids(rule.get("source_inb_id"))
        outcome = _rule_outcome(rule["file"])
        if sources and outcome and rule["status"] != "retired":
            unlinked = [source_id for source_id in sources if (source_id, rule["id"]) not in linked_approvals]
            if unlinked:
                add("inbox", outcome, "approved", rule["id"], *unlinked, rule["id"])
    archived_count = sum(entry["archived"] for entry in entries)
    return {
        "signals": [{"id": signal, "label": signal,
                     "count": sum(entry["signal"] == signal for entry in entries)} for signal in _SIGNALS],
        "buffers": [{"id": "inbox", "label": "收件箱", "count": len(entries) - archived_count},
                    {"id": "weekly", "label": "周体检提案", "count": len(proposals)}],
        "outcomes": [
            {"id": "profile", "label": "画像规则", "count": sum(
                rule["file"] == "profile.md" and rule["status"] != "retired" for rule in rules)},
            {"id": "playbooks", "label": "手册规则", "count": sum(
                rule["file"].startswith("playbooks/") and rule["status"] != "retired" for rule in rules)},
            {"id": "ledger", "label": "活跃台账", "count": sum(project["status"] != "archived" for project in ledger)},
            {"id": "archive", "label": "收件箱归档", "count": archived_count},
            {"id": "retired", "label": "退役规则与项目", "count": (
                sum(rule["status"] == "retired" for rule in rules)
                + sum(project["status"] == "archived" for project in ledger))},
        ],
        "edges": [{"source": source, "target": target, "status": status,
                   "count": len(edge_items[source, target, status]) or len(ids),
                   "evidence_ids": list(ids)}
                  for (source, target, status), ids in sorted(edges.items())],
    }


def _usage_flow(root: Path, events: list[dict], rules: list[dict], projects: list[dict]) -> tuple[dict, dict]:
    clients, carriers, targets, edges = (defaultdict(Counter) for _ in range(4))
    edge_event_ids: dict[tuple[str, str], dict[str, None]] = defaultdict(dict)
    rule_files = {rule["id"]: rule["file"] for rule in rules}
    project_keys = {project["project_key"] for project in projects}
    file_labels = {}
    recorded_events = []
    loads = hits = 0

    for event in events:
        ev_id = event["event_id"]
        agent, action = event.get("agent"), event.get("event")
        if isinstance(agent, str) and agent:
            clients[agent]["total"] += 1
        raw_file = event.get("file") or ""
        if raw_file and raw_file not in file_labels:
            path = Path(raw_file).expanduser()
            file_labels[raw_file] = str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
        file = file_labels.get(raw_file, "")
        actual_file = "" if file in {"", "rules"} else file
        rule_ids_raw = event.get("rules")
        rule_ids = sorted({rid for rid in rule_ids_raw if isinstance(rid, str) and rid}) if isinstance(rule_ids_raw, list) else []
        project = event.get("project") if isinstance(event.get("project"), str) else ""

        recorded_events.append({
            "id": ev_id,
            "ts": event.get("ts") or "",
            "agent": agent or "",
            "event": action or "",
            "file": actual_file or file,
            "rules": rule_ids,
            "project": project,
            "tool": event.get("tool") or "",
            "confidence": event.get("confidence") or "high",
        })

        if action == "read":
            loads += 1
            if actual_file:
                carriers[actual_file]["read"] += 1
            if isinstance(agent, str) and agent:
                clients[agent]["read"] += 1
                if actual_file:
                    key = (f"client:{agent}", f"file:{actual_file}")
                    edges[key]["read"] += 1
                    edge_event_ids[key][ev_id] = None
        if action != "hit":
            continue
        hits += 1
        if isinstance(agent, str) and agent:
            clients[agent]["hit"] += 1
        linked: list[tuple[str, str]] = []
        rule_carriers: list[str] = []
        for rid in rule_ids:
            resolved_carrier = rule_files.get(rid) or actual_file
            if resolved_carrier:
                rule_carriers.append(resolved_carrier)
            linked.append((f"rule:{rid}", resolved_carrier))
        if project and project in project_keys:
            if actual_file:
                linked.append((f"project:{project}", actual_file))
            elif rule_carriers:
                for carrier in dict.fromkeys(rule_carriers):
                    linked.append((f"project:{project}", carrier))
            else:
                linked.append((f"project:{project}", "ledger.md"))
        hit_carriers = {carrier for _, carrier in linked if carrier}
        if actual_file:
            hit_carriers.add(actual_file)
        for carrier in sorted(hit_carriers):
            carriers[carrier]["hit"] += 1
            if isinstance(agent, str) and agent:
                key = (f"client:{agent}", f"file:{carrier}")
                edges[key]["hit"] += 1
                edge_event_ids[key][ev_id] = None
        seen_targets: set[str] = set()
        for target, carrier in linked:
            if target not in seen_targets:
                targets[target]["hit"] += 1
                seen_targets.add(target)
            if carrier:
                key = (f"file:{carrier}", target)
                edges[key]["hit"] += 1
                edge_event_ids[key][ev_id] = None

    observed_files = {f for f in file_labels.values() if f and f != "rules"} | set(carriers.keys())
    usage = {
        "has_telemetry": bool(events),
        "clients": [{"id": f"client:{name}", "label": name, "agent": name,
                     "total_events": counts["total"], "read_events": counts["read"], "hit_events": counts["hit"]}
                    for name, counts in sorted(clients.items())],
        "carriers": [{"id": f"file:{file}", "label": file, "file": file,
                      "read_events": counts["read"], "hit_events": counts["hit"]}
                     for file, counts in sorted(carriers.items())],
        "targets": [{"id": id_, "kind": id_.split(":", 1)[0], "label": id_.split(":", 1)[1],
                     "hit_events": counts["hit"]} for id_, counts in sorted(targets.items())],
        "edges": [{"source": source, "target": target, "read_events": counts["read"], "hit_events": counts["hit"],
                   "event_ids": list(edge_event_ids[(source, target)])}
                  for (source, target), counts in sorted(edges.items())],
        "events": recorded_events,
    }
    coverage = {
        "has_telemetry": bool(events), "total_events": len(events), "read_events": loads, "hit_events": hits,
        "clients_observed": len(clients), "files_observed": len(observed_files),
        "note": ("仅统计接入遥测的客户端；读取不等于命中。" if events
                 else "暂无遥测；Markdown 记录无法反映静默读取。"),
    }
    return usage, coverage


def _weekly_clock(today: dt.date, now: dt.datetime) -> tuple[dt.date, int, float]:
    current = now.replace(tzinfo=None) if today == now.date() else dt.datetime.combine(today, dt.time())
    sunday = today + dt.timedelta(days=(6 - today.weekday()) % 7)
    cutoff = dt.datetime.combine(sunday, dt.time(22))
    week = dt.timedelta(days=7)
    if current >= cutoff:
        cutoff += week
    pace = (current - (cutoff - week)) / week
    return cutoff.date(), (cutoff.date() - today).days, max(0.0, min(1.0, pace))


def _redact(value, root_display: str):
    if isinstance(value, str):
        return value.replace(root_display, "[redacted]")
    if isinstance(value, dict):
        return {key: _redact(item, root_display) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item, root_display) for item in value]
    return value


def collect_diagnostics(agents, profile, ledger, inbox, playbooks, hit_warnings):
    required = (("AGENTS.md", agents), ("profile.md", profile), ("ledger.md", ledger), ("inbox.md", inbox))
    errors = [f"{file} 缺少、不可读或不安全" for file, parsed in required if not parsed["exists"]]
    errors.extend(playbooks["errors"])
    for rule_id, matches in index_active_rules(profile, playbooks).items():
        if len(matches) > 1:
            locations = ", ".join(f"{r['file']}:L{r['line']}" for r in matches)
            errors.append(f"活跃规则 ID 重复: {rule_id} ({locations})")
    warnings = agents["warnings"] + profile["warnings"] + inbox["warnings"] + hit_warnings + playbooks["warnings"]
    forgetting = profile["forgetting"] + playbooks["forgetting"]
    if forgetting:
        warnings.append(f"待遗忘候选(≥{RULE_FORGET_DAYS}天未命中): " + "、".join(forgetting))
    warnings.extend(ledger["warnings"])
    return errors, warnings


def build_snapshot(root: Path, today: dt.date | None = None, source_label: str = "local",
                   check_paths: bool = True, redact_root: bool = False,
                   include_explicit_hits: bool = False) -> dict:
    root = resolve_root(root)
    now = dt.datetime.now().astimezone()
    today = now.date() if today is None else today
    agents = parse_agents(root)
    ledger = parse_ledger(root, today, check_paths)
    inbox = parse_inbox_file(root / "inbox.md", ledger["project_keys"], root=root, include_hits=False)
    archives = parse_all_archives(root)
    telemetry = read_telemetry_events(root, project_index=ledger_project_index(ledger))
    explicit_hits = collect_explicit_ack_hits(telemetry["events"]) if include_explicit_hits else None
    hits, hit_warnings = collect_latest_hits(
        inbox["entries"], archives["inbox_entries"], today=today, explicit_hits=explicit_hits
    )
    profile = parse_profile(root, today, hits)
    playbooks = parse_playbooks(root, today, hits)
    weekly = parse_weekly_reviews(root)
    proposals = list(_proposals(weekly))
    active_rules = profile["rules"] + playbooks["rules"]
    for rule in archives["retired_rules"]:
        last_active = _effective_active(_iso_date(rule["active_date"]), hits.get(rule["id"]))
        if last_active:
            rule["effective_active_date"] = last_active.isoformat()
            rule["idle_days"] = (today - last_active).days
    rules = active_rules + archives["retired_rules"]
    projects = ledger["projects"] + archives["archived_projects"]
    entries = _link_entries(inbox["entries"] + archives["inbox_entries"], rules, proposals)
    usage, coverage = _usage_flow(root, telemetry["events"], rules, ledger["projects"])
    if telemetry["malformed_lines"]:
        coverage["note"] += f" 已跳过 {telemetry['malformed_lines']} 条无效遥测记录。"

    sizes = (
        ("agents", "AGENTS.md", agents["bytes"]), ("profile", "profile.md", profile["bytes"]),
        ("playbooks", "playbooks/", sum(file["bytes"] for file in playbooks["files"])),
        ("ledger", "ledger.md", ledger["bytes"]), ("inbox", "inbox.md", inbox["bytes"]),
    )
    hot_bytes = sum(size for _, _, size in sizes)
    permanent = sum(rule["status"] == "permanent" for rule in active_rules)
    approaching = sum(rule["status"] == "approaching" for rule in active_rules)
    forgetting = profile["forgetting"] + playbooks["forgetting"]
    pending = sum(proposal["status"] == "pending" for _, proposal in proposals)
    errors, warnings = collect_diagnostics(agents, profile, ledger, inbox, playbooks, hit_warnings)
    # Existing dashboard clients display only pulse.warnings.
    warnings = errors + warnings
    sunday, countdown, pace = _weekly_clock(today, now)
    snapshot = {
        "schema_version": "omni-mem-snapshot/v1",
        "meta": {"generated_at": now.isoformat(), "today": today.isoformat(), "source_label": source_label,
                 "root_display": "[redacted]" if redact_root else str(root), "coverage": coverage},
        "hero": {
            "hot_bytes": hot_bytes,
            # Only carriers with a byte threshold contribute to this reference line.
            "hot_limit_ref_bytes": AGENTS_MAX_BYTES + INBOX_MAX_BYTES + PLAYBOOK_MAX_BYTES * playbooks["count"],
            "segments": [{"key": key, "label": label, "bytes": size, "share": size / hot_bytes if hot_bytes else 0.0}
                         for key, label, size in sizes],
            "active_rules_total": len(active_rules), "permanent_rules": permanent,
            "decayable_rules": len(active_rules) - permanent, "approaching_count": approaching,
            "forgetting_count": len(forgetting), "attention_count": len(warnings) + approaching + pending,
        },
        "pulse": {
            "status": "attention" if warnings or pending or approaching else "healthy",
            "last_weekly_date": weekly[0]["date"] if weekly else None, "next_sunday_iso": sunday.isoformat(),
            "next_weekly_countdown": countdown, "pending_proposals_count": pending, "warnings": warnings,
            "errors": errors,
        },
        "thresholds": {
            "agents": {**agents, "max_bytes": AGENTS_MAX_BYTES, "max_lines": AGENTS_MAX_LINES},
            "inbox": {"exists": inbox["exists"], "bytes": inbox["bytes"], "entries_count": inbox["entries_count"],
                      "warnings": inbox["warnings"], "max_bytes": INBOX_MAX_BYTES, "max_entries": INBOX_MAX_ENTRIES,
                      "weekly_pace_ratio": pace},
            "ledger": {"exists": ledger["exists"], "bytes": ledger["bytes"], "active_count": ledger["active_count"],
                       "broken": ledger["broken"], "stale": ledger["stale"], "missing_date": ledger["missing_date"],
                       "warnings": ledger["warnings"], "max_active": LEDGER_MAX_ACTIVE, "stale_days": LEDGER_STALE_DAYS},
            "playbooks": [{**file, "max_bytes": PLAYBOOK_MAX_BYTES, "max_rules": PLAYBOOK_MAX_RULES,
                           "max_changelog": PLAYBOOK_MAX_CHANGELOG} for file in playbooks["files"]],
            "rule_decay": [
                {"id": rule["id"], "file": rule["file"], "line": rule["line"],
                 "status": rule["status"], "idle_days": rule["idle_days"],
                 "effective_active_date": rule["effective_active_date"], "approaching_days": RULE_APPROACHING_DAYS,
                 "forget_days": RULE_FORGET_DAYS} for rule in active_rules if rule["status"] != "permanent"
            ],
        },
        "metabolism_flow": _metabolism_flow(entries, rules, proposals, projects),
        "usage_flow": usage, "entries": entries, "weekly": weekly, "rules": rules, "ledger": projects,
    }
    return _redact(snapshot, str(root)) if redact_root and root != root.parent else snapshot
