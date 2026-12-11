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
    RULE_FORGET_DAYS,
    check_rule_forgetting as check_rule_forgetting,
    parse_agents,
    parse_inbox_file,
    parse_ledger,
    parse_playbooks,
    parse_profile,
    resolve_root,
)


def check_agents(root: Path) -> tuple[int, int, list[str]]:
    data = parse_agents(root)
    return data["lines"], data["bytes"], data["warnings"]


def check_profile(
    root: Path, today: dt.date, latest_hits: dict[str, dt.date] | None = None
) -> tuple[list[str], list[str]]:
    data = parse_profile(root, today, latest_hits)
    return data["forgetting"], data["warnings"]


def check_inbox(
    root: Path, known_projects: set[str] | None = None
) -> tuple[int, int, dict[str, dt.date], list[str]]:
    data = parse_inbox_file(root / "inbox.md", known_projects, root=root)
    return data["entries_count"], data["bytes"], data["latest_hits"], data["warnings"]


def check_playbooks(
    root: Path, today: dt.date, latest_hits: dict[str, dt.date] | None = None
) -> tuple[int, list[str], list[str]]:
    data = parse_playbooks(root, today, latest_hits)
    return data["count"], data["forgetting"], data["warnings"]


def check_ledger(root: Path, today: dt.date) -> tuple[int, set[str], list[str]]:
    data = parse_ledger(root, today)
    return data["active_count"], data["project_keys"], data["warnings"]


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
    args = parser.parse_args()

    today = dt.date.today()
    root = resolve_root()

    agents_lines, agents_bytes, w_agents = check_agents(root)
    ledger_count, project_keys, w_ledger = check_ledger(root, today)
    inbox_entries, inbox_bytes, latest_hits, w_inbox = check_inbox(root, project_keys)
    profile_forgetting, w_profile = check_profile(root, today, latest_hits)
    pb_count, pb_forgetting, w_pb = check_playbooks(root, today, latest_hits)

    all_forgetting = profile_forgetting + pb_forgetting
    w_forgetting = (
        [f"待遗忘候选(≥{RULE_FORGET_DAYS}天未命中): " + "、".join(all_forgetting)]
        if all_forgetting
        else []
    )
    warnings = w_agents + w_profile + w_inbox + w_pb + w_forgetting + w_ledger

    report_lines = [
        f"[{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] omni-mem 周体检预检",
        f"- 根目录: {root}",
        f"- AGENTS.md: {agents_lines} 行 / {agents_bytes} B (上限 {AGENTS_MAX_LINES} 行 / {AGENTS_MAX_BYTES} B)",
        f"- profile.md: 待遗忘候选 {len(profile_forgetting)} 条 (跳过基本信息、SEC-XX 与 [常驻])",
        f"- inbox.md: {inbox_entries} 条 / {inbox_bytes} B (触发线 {INBOX_MAX_ENTRIES} 条 / {INBOX_MAX_BYTES} B)",
        f"- playbooks/: {pb_count} 本活跃手册 (待遗忘候选 {len(pb_forgetting)} 条)",
        f"- ledger.md: {ledger_count} 个活跃项目",
        f"- 预警项: {'; '.join(warnings) if warnings else '无'}",
    ]
    print("\n".join(report_lines))

    if warnings:
        subtitle = f"发现 {len(warnings)} 项待处理"
        body = f"收件箱 {inbox_entries} 条 · " + "；".join(warnings) + "。打开任意 Agent 说「周体检」。"
    elif inbox_entries > 0:
        subtitle = f"收件箱有 {inbox_entries} 条待蒸馏"
        body = f"预检未发现阈值或路径异常，打开任意 Agent 说「周体检」生成本周提案。"
    else:
        subtitle = "预检未发现阈值或路径异常"
        body = f"收件箱 0 条，台账 {ledger_count} 个路径有效；可打开任意 Agent 说「周体检」复核低频规则。"

    if not args.dry_run:
        send_macos_notification("omni-mem 周体检提醒", subtitle, body)

    return 0


if __name__ == "__main__":
    sys.exit(main())
