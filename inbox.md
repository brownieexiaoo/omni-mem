# 情景收件箱

仅当出现**纠错、新偏好、阶段推进、新断点**之一时追加一条（最多 5 行），标注命中的规则 ID，无则记「无」。无信号不写；不记录秘密或认证状态。

累计 ≥15 条或文件 ≥6 KB 时提前蒸馏、去重；用户确认后，将已处理条目移入 `archive/inbox-YYYY-MM.md`。

格式：`- INB-YYYYMMDD-NN | YYYY-MM-DD | <agent> | <project> | <信号> | <事实与续接动作> | 命中：<ID列表或无>`

`agent` 取 `antigravity`、`codex`、`pi`、`omp`、`opencode`、`manual` 或 `other`；`project` 用 `ledger.md` 的项目键或 `global`。多条命中 ID 用英文逗号加空格（`, `）分隔；摘要中不写裸 `|`，补充细节另起缩进子条目 `  - ...`。
