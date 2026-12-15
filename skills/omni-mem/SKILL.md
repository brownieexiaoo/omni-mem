---
name: omni-mem
description: 用于收工记账、每周体检与蒸馏、规则压缩与软遗忘、项目台账更新。 Use for session wrap-up logging, weekly review and distillation, rule compaction and soft forgetting, and project ledger updates.
---

## 1. 适用场景与原则

- Antigravity、Codex、Pi、omp、OpenCode 共用此流程。`~/.omni-mem/` 是唯一记忆来源；从其中的 `AGENTS.md` 按需读取，项目资料与产出留在原目录。
- 记忆文件只用标准 Markdown，不用 Obsidian 双链、嵌入、专有属性或插件。修改 `profile.md`、`playbooks/` 或向 `archive/` 归档前，须获用户明确批准；软遗忘只移出常用上下文，不硬删。
- 写入或回显前严格脱敏：不记录密钥、令牌、密码、会话凭据或 `.env` 内容，也不把它们复制到提案或冷库。

## 2. 收工记账

1. 检查写入门禁：本次是否有**纠错、新偏好、阶段推进、新断点**？四类都没有就跳过第 2–4 步，不写收件箱、不动台账，仍按第 5 步判断是否同步；仅命中已有规则不算增量。
2. 有增量时，向 `~/.omni-mem/inbox.md` 追加至多一条记录。主记录固定为单行：

   ```markdown
   - INB-YYYYMMDD-NN | YYYY-MM-DD | <agent> | <project> | <信号> | <事实与续接动作> | 命中：<ID列表或无>
   ```

   - `<agent>` 只用小写：`antigravity`、`codex`、`pi`、`omp`、`opencode`、`manual`、`other`。
   - `<project>` 必须与 `ledger.md` 第 1 列的规范键完全一致；跨项目事项用 `global`。信号填写上一步的四类之一。
   - 多个规则 ID 用英文逗号加空格（`, `）分隔，无命中写 `无`。事实与续接动作中不要写裸 `|`。可用两个空格缩进的子项（`  - ...`）补充，连同主记录最多 5 行。
3. 按需更新 `~/.omni-mem/ledger.md` 中对应项目的原路径、状态、下一步和最近推进日期；只在实际推进时刷新推进日期。第 1 列是不可变的项目规范键，更新台账时不得改名。无匹配项目时先问用户，不擅自新增。
4. 追加后，若 `inbox.md` 已达 **≥15 条或 ≥6 KB**，提醒用户提前做周体检与蒸馏。
5. 仅当用户明确要求结束本次工作（如「收工吧」）且未要求不同步时，记账后、回复前执行下方门禁一次。即使本次没有新增记录，也要检查此前积累的改动。日常记账、讨论收工、仅生成提案或明确不同步时，不运行门禁或同步命令。

### 收工同步：默认仅本地

只有用户已人工确认目标是私有记忆仓，并在这台 Mac 的 `~/.omni-mem` 仓库用 `git config --local omni-mem.wrapUpRemote` 主动绑定其无凭据 SSH 地址，才允许自动同步。地址相同不能证明仓库私有；未确认、可见性存疑或目标是公开模板时禁止同步。未经用户明确要求与确认，Agent 不得自行开通、改绑或修改远端，绝不推送当前项目或公开模板。自定义 SSH Host 别名需使用 `git@<alias>:...` 或 `ssh://<alias>/...` 形式。

用 Bash 整段执行，不单独运行末行命令。子 shell 只在记忆库根目录操作；用末尾标记保留 Git 输出的换行，避免把多条地址误判为一条。检查只在本地进行，不打印或记录地址。

```bash
(
  set +x
  exec 3>&2 2>/dev/null
  skip() { echo '已跳过：未启用收工同步，仅保留本地改动'; exit 0; }
  stop() { echo '同步中止：请人工检查记忆库和私仓绑定'; exit 1; }
  capture() { "$@" && printf '.'; }

  [[ -n "${BASH_VERSION:-}" ]] || stop
  [[ $(uname -s) == Darwin ]] || skip
  unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
  cd -P ~/.omni-mem || stop
  [[ -e .git || -L .git ]] || skip
  [[ -d .git && ! -L .git ]] || stop
  root=$(git rev-parse --show-toplevel) || stop
  [[ "$root" == "$PWD" ]] || stop

  pin=$(capture git config --local --get-all omni-mem.wrapUpRemote) || {
    [[ $? == 1 ]] && skip
    stop
  }
  url=${pin%$'\n.'}
  ssh='^(ssh://([[:alnum:]_][[:alnum:]_.-]*@)?[[:alnum:]][[:alnum:]_.-]*(:[0-9]+)?/|[[:alnum:]_][[:alnum:]_.-]*@[[:alnum:]][[:alnum:]_.-]*:)[^[:space:]:][^[:space:]]*$'
  [[ "$url" =~ $ssh ]] || stop
  [[ "${url#ssh://}" == *//* || "$url" == *::* ]] && stop
  dots='(^|[/:])\.\.?($|/)'
  [[ "$url" =~ $dots ]] && stop
  lower=$(printf '%s' "$url" | tr '[:upper:]' '[:lower:]') || stop
  template='[/:]brownieexiaoo/omni-mem(\.git)?/*$'
  [[ "$lower" =~ $template ]] && stop
  fetch=$(capture git remote get-url --all origin) || stop
  push=$(capture git remote get-url --push --all origin) || stop
  [[ "$fetch" == "$pin" && "$push" == "$pin" ]] || stop

  python3 scripts/sync-remote.py --repo "$PWD" 2>&3 3>&-
)
```

- **跳过**：未启用时仅保留本地改动，不联网，不把跳过报成同步成功。
- **成功**：脚本退出码为 0 时，根据输出报告「已推送」「已是最新」或「无本地提交可推送」。
- **失败**：绑定为空、地址变化或不唯一、检查异常、脚本无法执行或返回非零时，报告同步中止或未确认成功及可确定的原因。保留本地改动，不强推、不绕过守卫。

## 3. 周体检与蒸馏

1. 核对 `~/.omni-mem/ledger.md` 中的原项目路径是否存在，列出失效路径，不猜测替换。检查阈值：

   | 对象 | 正常范围 |
   | --- | --- |
   | `AGENTS.md` | ≤3 KB（且 ≤80 行） |
   | `inbox.md` | <15 条且 <6 KB |
   | 每本手册 | <12 KB 且 <30 条活跃规则 |
   | `ledger.md` | 活跃项目 ≤12 个，距最近推进 ≤45 天 |

2. 规则 ID 全局唯一、退役后也不得复用，格式为 `SEC-XX`、`PREF-XX` 或 `<手册短码>-XX`。规则日期标记用 `[生效:YYYY-MM-DD | 活跃:YYYY-MM-DD]`；晋升的规则可附 `[源自:INB-YYYYMMDD-NN]`。
3. 依据 `inbox.md` 的命中 ID 与记录日期，列出规则 `活跃:YYYY-MM-DD` 的刷新项，以最新命中日期为准，不倒退；批准后统一写回。按刷新后的日期判定热度，把连续 60～90 天未命中的规则列为候选，已超 90 天仍未处理的继续列出。跳过 `[常驻]` 和 `profile.md` 中的规则，不对它们做遗忘评估。
4. 将提案写入 `~/.omni-mem/weekly/YYYY-MM-DD.md`，分别使用三张表，表头按以下顺序填写：

   - **待晋升**：提案ID / 来源ID / 建议去向 / 建议规则ID / 规则摘要 / 结论
   - **待压缩**：提案ID / 目标对象 / 当前指标 / 建议动作 / 结论
   - **待遗忘**：提案ID / 原文件 / 规则ID / 末次活跃 / 建议去向 / 结论

   结论只填`待确认`、`已批准`、`已跳过`或`延后`。同时列出路径异常与待刷新的活跃日期。
5. 提交提案后等待用户明确批准，只落实获批项。修改 `profile.md` 或 `playbooks/`（含活跃日期）、归档均不得先做。已批准遗忘的规则移入 `archive/retired-rules.md`；已处理的收件箱条目归入 `archive/inbox-YYYY-MM.md`，保留原 `INB-YYYYMMDD-NN`，并在主记录行末追加 ` | 处理：YYYY-MM-DD <去向>`。未处理的条目留在原处。

## 4. 台账与冷库维护

- 项目已完结或超过 45 天无推进时，提议把其台账行迁入 `~/.omni-mem/archive/ledger-archive.md`；活跃项目超过 12 个时优先列出这些候选。用户批准后，按「项目名 / 本地路径 / 归档日期 / 归档原因 / 最终状态与下一步」的表头顺序归档，保留原路径、状态和下一步。先写冷库，再从活跃台账移除，不移动项目文件。
- 已批准退役的规则写入 `~/.omni-mem/archive/retired-rules.md`，每条一行：`- YYYY-MM-DD | <原文件> | <规则ID> | <原因> | <原文>`。
- 单本手册文末变更记录超过 10 条时，提议将较旧记录迁出，保留最新 10 条。批准后迁入 `~/.omni-mem/archive/changelog/<playbook-name>.md`，保留原记录日期，每条一行：`- YYYY-MM-DD | <规则ID> | 动作 | <简述>`。
- 冷库不自动加载。
