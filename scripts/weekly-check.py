#!/usr/bin/env python3
"""omni-mem weekly preflight check and macOS notification helper.

Read-only check of ~/.omni-mem thresholds and ledger paths. Never reads .env,
.env.* or symlinked secret files. Zero third-party dependencies.
"""

from __future__ import annotations

import argparse
import datetime as dt
import subprocess
import sys
from pathlib import Path

from omni_mem_core import (
    AGENTS_MAX_BYTES,
    AGENTS_MAX_LINES,
    INBOX_MAX_BYTES,
    INBOX_MAX_ENTRIES,
    archived_inbox_entries,
    collect_diagnostics,
    collect_explicit_ack_hits,
    collect_latest_hits,
    ledger_project_index,
    parse_agents,
    parse_inbox_file,
    parse_ledger,
    parse_playbooks,
    parse_profile,
    read_telemetry_events,
    resolve_docs_root,
    resolve_root,
)


def escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def send_macos_notification(title: str, subtitle: str, body: str) -> None:
    script = (
        f'display notification "{escape_applescript(body)}" '
        f'with title "{escape_applescript(title)}" '
        f'subtitle "{escape_applescript(subtitle)}"'
    )
    subprocess.run(["/usr/bin/osascript", "-e", script], check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="omni-mem weekly preflight check")
    parser.add_argument("--dry-run", action="store_true", help="Print report without notification")
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Path to local omni-mem vault (default: OMNI_MEM_DIR or ~/.omni-mem)",
    )
    parser.add_argument(
        "--include-ack-hits",
        action="store_true",
        help="Opt-in: include validated local ack_rules hit dates in forgetting calculations",
    )
    args = parser.parse_args()

    try:
        return run_check(
            args.dry_run, include_explicit_hits=args.include_ack_hits, root=args.root
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"周体检预检失败: {exc}", file=sys.stderr)
        return 2


def run_check(
    dry_run: bool, *, include_explicit_hits: bool = False, root: str | Path | None = None
) -> int:
    today = dt.date.today()
    root = resolve_root(root)

    agents = parse_agents(root)
    ledger = parse_ledger(root, today)
    inbox = parse_inbox_file(root / "inbox.md", ledger["project_keys"], root=root, include_hits=False)
    explicit_hits = None
    if include_explicit_hits:
        telemetry = read_telemetry_events(root, project_index=ledger_project_index(ledger))
        explicit_hits = collect_explicit_ack_hits(telemetry["events"])
    latest_hits, hit_warnings = collect_latest_hits(
        inbox["entries"], archived_inbox_entries(root), today=today, explicit_hits=explicit_hits
    )
    profile = parse_profile(root, today, latest_hits)
    playbooks = parse_playbooks(root, today, latest_hits)
    errors, warnings = collect_diagnostics(agents, profile, ledger, inbox, playbooks, hit_warnings)
    inbox_entries = inbox["entries_count"]
    ledger_count = ledger["active_count"]

    report_lines = [
        f"[{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] omni-mem 周体检预检",
        f"- 根目录: {root}",
        f"- 项目基准目录: {resolve_docs_root()}",
        f"- AGENTS.md: {agents['lines']} 行 / {agents['bytes']} B (上限 {AGENTS_MAX_LINES} 行 / {AGENTS_MAX_BYTES} B)",
        f"- profile.md: 待遗忘候选 {len(profile['forgetting'])} 条 (跳过基本信息、SEC-XX 与 [常驻])",
        f"- inbox.md: {inbox_entries} 条 / {inbox['bytes']} B (触发线 {INBOX_MAX_ENTRIES} 条 / {INBOX_MAX_BYTES} B)",
        f"- playbooks/: {playbooks['count']} 本活跃手册 (待遗忘候选 {len(playbooks['forgetting'])} 条)",
        f"- ledger.md: {ledger_count} 个活跃项目",
        f"- 结构错误: {'; '.join(errors) if errors else '无'}",
        f"- 预警项: {'; '.join(warnings) if warnings else '无'}",
    ]
    if ledger["broken"]:
        report_lines.append(
            "- 跨机提示: 若当前为副机或新电脑（未拉齐全部项目），请勿据此误归档主力机台账；"
            "可设置环境变量 OMNI_MEM_DOCS_ROOT 指定本机项目基准目录。"
        )
    print("\n".join(report_lines))

    if dry_run:
        return int(bool(errors))

    if errors or warnings:
        subtitle = f"发现 {len(errors)} 项结构错误，{len(warnings)} 项预警"
        body = f"收件箱 {inbox_entries} 条 · " + "；".join(errors + warnings) + "。打开任意 Agent 说「周体检」。"
    elif inbox_entries > 0:
        subtitle = f"收件箱有 {inbox_entries} 条待蒸馏"
        body = f"预检未发现阈值或路径异常，打开任意 Agent 说「周体检」生成本周提案。"
    else:
        subtitle = "预检未发现阈值或路径异常"
        body = f"收件箱 0 条，台账 {ledger_count} 个路径有效；可打开任意 Agent 说「周体检」复核低频规则。"

    try:
        send_macos_notification("omni-mem 周体检提醒", subtitle, body)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"周体检通知失败: {exc}", file=sys.stderr)
        return 1 if errors else 2
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
