# omni-mem 方案设计（v2.1）

> 本地优先、纯标准 Markdown、零笔记软件绑定的跨 Agent 个人记忆与工作底座。
> 优先服务 **Antigravity、Codex、Pi、omp、OpenCode** 五大主力工具，其余工具按标准 `AGENTS.md` 自然兼容。

---

## 一、核心原则

1. **纯标准 Markdown，不绑定任何笔记软件**：不使用 Obsidian 专有语法（无 `[[wikilink]]`、无特定 frontmatter/MOC 依赖），任意编辑器、终端或笔记软件均可直接读写。
2. **干净起盘，不背历史包袱**：不迁移旧工具探索期遗留的碎规则，只沉淀当下确认有效的偏好与打法。
3. **代码与数据分离，单机 5 大主力 Agent 共用一份记忆**：公开代码仓（`omni-mem`，入口 `~/.local/share/omni-mem`）与纯 Markdown 个人记忆库（推荐目录 `omni-mem-vault`，入口 `~/.omni-mem`）彻底解耦；支持 **macOS / Linux** 单机使用，五个主力工具共用同一份总入口 `~/.omni-mem/AGENTS.md` 与同一个共享操作 Skill，并保持 Codex / omp 原生记忆关闭，避免多套记忆打架。
4. **平时零维护，正式规则人审把关**：日常仅在过写入门禁时记收件箱；正式画像与手册的增删改须用户点头，旧条移入变更记录或冷库，永不硬删。

---

## 二、目录结构（代码与数据分离）

omni-mem 采用**代码仓、纯 Markdown 记忆库、本地缓存**三层解耦布局，升级代码不触碰个人记忆，私有产物不污染任一仓库：

- **公开代码仓**：`omni-mem/`，统一入口软链 `~/.local/share/omni-mem -> <code-repo>`
- **私有记忆库**：推荐目录 `omni-mem-vault/`（独立的本地纯 Markdown 目录或私有 Git 仓库），统一入口软链 `~/.omni-mem -> <vault-dir>`，由 `bootstrap.py --init-vault` 基于 `templates/vault/` 初始化
- **本地只读缓存**：`~/.cache/omni-mem/`，默认存放私有静态看板 `~/.cache/omni-mem/dashboard/index.html`

```text
~/.local/share/omni-mem/        # 公开代码仓入口（只含代码、Skill、模板与文档）
├── templates/vault/            # 纯 Markdown 记忆库初始化骨架（AGENTS.md 等）
├── skills/omni-mem/SKILL.md    # 跨 5 大主力 Agent 的共享操作 Skill
├── scripts/                    # Python 3.9+ 标准库脚本（零外部依赖）
│   ├── bootstrap.py            # 代码/数据分离接入、--init-vault、--dry-run、--uninstall
│   ├── doctor.py               # 只读健康检查（库结构、软链、钩子与客户端配置）
│   ├── omni_mem_core.py        # 共享 SSOT 解析、阈值判定、血缘分析与遥测核心
│   ├── omni_mem_mcp.py         # 本地只读 stdio MCP 网关（omni-mem-mcp）
│   ├── build_dashboard.py      # 静态看板构建（默认输出 ~/.cache/omni-mem/dashboard/index.html）
│   ├── weekly-check.py         # 周体检预检（macOS 可发 osascript 提醒）
│   ├── secret-guard.py         # 敏感路径与凭据检查
│   └── launchd/                # macOS 周体检定时任务模板
├── dashboard/                  # 看板模板（template.html）与脱敏演示页（demo.html）
├── demo/vault/                 # 30 天脱敏合成演示库
├── docs/                       # 架构文档、看板企划与流程图
└── .githooks/                  # Git 本地防泄漏钩子

~/.omni-mem/                    # 私有纯 Markdown 记忆库入口（纯数据，不含业务脚本）
├── AGENTS.md                   # 唯一总入口（≤ 3 KB / ≤ 80 行）：路由地图 + 开工/收工协议 + 写入门禁
├── profile.md                  # 个人画像、跨任务偏好（PREF-XX）与硬红线（SEC-XX）
├── ledger.md                   # 活跃项目台账（含不可变 project_key、路径、状态与下一步）
├── playbooks/                  # 按任务分的手册（<PREFIX>-XX，区分[公共常识]与[私产偏好]）
├── inbox.md                    # 情景收件箱（过写入门禁才记 INB-YYYYMMDD-NN 结构化条目，≤ 5 行）
├── weekly/                     # 每周体检与蒸馏提案（待晋升 / 待压缩 / 待遗忘结构化提案表）
├── archive/                    # 冷库（不自动加载，保留原 ID / project_key 与流转日期）
│   ├── inbox-YYYY-MM.md
│   ├── ledger-archive.md
│   ├── retired-rules.md
│   └── changelog/
└── telemetry/                  # [Phase 2] 只追加遥测事件流（gitignored，AGENTS.md 永不加载）

~/.cache/omni-mem/              # 本地缓存产物（不进入代码仓或记忆库）
└── dashboard/
    └── index.html              # 本地私有静态看板默认输出路径
```

---

## 三、五大主力 Agent 统一接入

推荐使用代码仓内置的 `scripts/bootstrap.py` 统一完成初始化与接入，并通过 `scripts/doctor.py` 做只读验收：

- **初始化与接入**：`python3 scripts/bootstrap.py --code-root . --vault ~/.omni-mem --init-vault`（先加 `--dry-run` 预览所有变更，随时可用 `--uninstall` 撤回接入配置而不删除记忆库数据）。
- **只读体检**：`python3 scripts/doctor.py` 检查记忆库结构、`~/.local/share/omni-mem` 与 `~/.omni-mem` 软链、共享 Skill 链接、Git 钩子及各客户端 MCP 配置。
- **双根指向契约**：各客户端的全局 `AGENTS.md` 指向数据入口 `~/.omni-mem/AGENTS.md`；共享操作 Skill（`~/.agents/skills/omni-mem/`）与本地 stdio MCP 脚本均指向代码入口 `~/.local/share/omni-mem/`。

| 工具 | 全局总入口（统一软链至 `~/.omni-mem/AGENTS.md`） | 共享操作 Skill（`~/.agents/skills/omni-mem/` → `~/.local/share/omni-mem/skills/omni-mem/`） | 原生记忆处理 | Phase 2 本地 stdio MCP 接入（`omni-mem-mcp`） |
|---|---|---|---|---|
| **Antigravity** | `~/.gemini/config/AGENTS.md`（保持旧 `~/.gemini/GEMINI.md` 为空） | `~/.gemini/config/skills.json` 增加 `{"path": "~/.agents/skills"}` | 无面向用户的原生记忆 | `~/.gemini/config/mcp_config.json`（Ask 模式下配 allow 策略 + `eager: true`） |
| **Codex** | `~/.codex/AGENTS.md` | 原生读取 `~/.agents/skills` | 保持 `[features] memories` 关闭 | `~/.codex/config.toml`（标准本地 stdio MCP 块） |
| **Pi** | `~/.pi/agent/AGENTS.md`（不向项目上层重复建软链） | 原生读取 `~/.agents/skills` | 无原生记忆 | `~/.pi/agent/mcp.json`（配置 `exposure: "direct"` 直接暴露工具） |
| **omp** | `~/.omp/agent/AGENTS.md` | 原生读取 `~/.agents/skills` | 保持 `memory.backend = off` | `~/.omp/agent/mcp.json`（daemon-hosted，`timeout` 单位为毫秒 `ms`） |
| **OpenCode** | `~/.config/opencode/AGENTS.md` | 原生读取 `~/.agents/skills` | 无原生记忆 | `~/.config/opencode/opencode.json`（配置 `codemode: false` + `pool: true`） |

> **体积硬约束**：Antigravity 单条规则上限 `24 KB`，Codex 全局加项目指令合计上限 `32 KB`。因此 `AGENTS.md` 严控在 `≤ 3 KB` 只做路由，正文文件全部按需渐进加载。
>
> **可选客户端钩子参考（非 Phase 2 必需）**：Phase 2 以单个本地只读 stdio MCP 作为跨端读取与遥测主通道，无需强制维护 5 套私有钩子。若后续按需补充会话生命周期事件或草稿辅助，各端已核实的钩子入口为：Antigravity `hooks.json` 使用 `PostToolUse`（配合 `SessionStart` / `Stop`）；Codex 支持 `PreToolUse` / `PostToolUse`（及会话级钩子）；Pi 使用 `~/.pi/agent/extensions/`（`session_start` / `session_before_compact` / `session_shutdown`）；omp 扫描 `~/.omp/agent/hooks/pre/` 与 `hooks/post/` 目录；OpenCode V2 插件通过 `ctx.session.hook` 接管上下文压缩。

---

## 四、三条运转闭环

### 1. 每次干活（按需加载 + 写入门禁）
1. 任一主力 Agent 启动自动读 `AGENTS.md` → 按需加载 `profile.md`、`ledger.md` 和对应 1 本 `playbook`。
2. 查 `ledger.md` 定位原项目路径；每条台账绑定不可变项目键（`project_key`），后续项目改名或迁入冷库时键名保持不变，以维系跨文件血缘。项目有自己的 `AGENTS.md` 时以项目规则优先，产出留在原目录。
3. 收工（或触发 `omni-mem` Skill）先过**写入门禁**：仅当出现「纠错 / 新偏好 / 阶段推进 / 新断点」四类信号之一，才向 `inbox.md` 追加 1 条结构化记录，并按需更新 `ledger.md`；无增量则跳过写入。
   - **锁定条目语法**：每条分配唯一编号 `INB-YYYYMMDD-NN`，记录来源 `agent` 与不可变 `project_key`；采用「首行单行主记录 + 可选缩进补充行」写法（整条 ≤ 5 行），末尾标注本次命中的全局规则 ID（无则记「无」）。

### 2. 每周体检（蒸馏 + 压缩 + 软遗忘）
1. 定时或手动触发体检（配合 `scripts/weekly-check.py` 预检）：校验 `ledger.md` 路径、检查体积/条数阈值、按 `活跃:YYYY-MM-DD` 与收件箱最新命中日期取较晚值扫描低频规则。
2. 生成 `weekly/YYYY-MM-DD.md` 结构化提案，统一采用下方标准提案表模板列出：**待晋升（inbox → 手册/画像）**、**待压缩（超阈值文件瘦身）**、**待遗忘（60～90 天未命中规则）**，每行显式携带来源 `INB-` 编号、规则 ID 或 `project_key` 与审批结论列：

   ```markdown
   ## 待晋升
   | 提案ID | 来源ID | 建议去向 | 建议规则ID | 规则摘要 | 结论 |
   | --- | --- | --- | --- | --- | --- |

   ## 待压缩
   | 提案ID | 目标对象 | 当前指标 | 建议动作 | 结论 |
   | --- | --- | --- | --- | --- |

   ## 待遗忘
   | 提案ID | 原文件 | 规则ID | 末次活跃 | 建议去向 | 结论 |
   | --- | --- | --- | --- | --- | --- |
   ```

   `结论` 枚举固定为 `待确认`、`已批准`、`已跳过`、`延后`；同时附带「路径异常与待刷新活跃日期」清单。
3. 用户逐条点头确认后落盘：更新正式文件（精确到 `YYYY-MM-DD`），并按标准归档格式迁入 `archive/inbox-YYYY-MM.md`（主行末追加 `| 处理：YYYY-MM-DD <去向>`）、`archive/ledger-archive.md`、`archive/retired-rules.md` 或 `archive/changelog/`，保留原 ID、项目键与流转日期。

### 3. 长期方向沉淀
素材、草稿与数据复盘留在原项目或任意顺手的笔记工具中；仅把跨项目、跨工具通用的打法与避坑经 `inbox.md` → 周体检 → 用户点头，沉淀进 `playbooks/`。

---

## 五、阈值压缩与软遗忘机制（可按运行情况动态调参）

### 1. 阈值触发压缩

| 文件 | 初始阈值 | 触发动作 |
|---|---|---|
| `AGENTS.md` | **> 3 KB**（或 > 80 行） | 体检报红，细节必须下沉到 `profile.md` / `playbooks/` |
| `inbox.md` | **≥ 15 条** 或 **≥ 6 KB** | 提前触发蒸馏与去重，处理完归档至 `archive/inbox-YYYY-MM.md` |
| 单本 `playbooks/*.md` | **≥ 12 KB** 或 **≥ 30 条活跃规则** | 同类合并 / 拆本；文末变更记录超过 10 条时提议迁出旧条，经用户批准后移入 `archive/changelog/` |
| `ledger.md` | **活跃项 > 12 个** 或 **> 45 天无推进** | 提示将已完结或停滞项迁入 `archive/ledger-archive.md` |

### 2. 低频/陈旧软遗忘（移出热路径，永不硬删）

- **全局规则 ID 命名空间**：正式规则按作用域统一编号且全局唯一——`SEC-XX`（`profile.md` 跨项目硬红线）、`PREF-XX`（`profile.md` 跨任务协作偏好）、`<PREFIX>-XX`（各 `playbooks/*.md` 按手册独立前缀划分）。
- **轻量热度标签**：每条正式规则末尾附 `[生效:YYYY-MM-DD | 活跃:YYYY-MM-DD]`（精确到日，支撑 60～90 天衰减计算）；Phase 1 由 Agent 收工记账附带命中 ID，周体检统一刷新 `活跃` 日期，Phase 2 接入只读遥测后补充静默命中刷新。
- **`[常驻]` 豁免保护**：`profile.md` 中的基本信息（身份事实）、跨项目硬红线（`SEC-XX`）及标记 `[常驻]` 的规则永不参与衰减；普通 `PREF-XX` 偏好参与衰减。
- **三段生命周期**：
  - **活跃**：60 天内新增/命中，或标有 `[常驻]` → 正常按需加载。
  - **待遗忘候选**：连续 **60～90 天** 未命中 → 进入周体检「待遗忘清单」，由用户决定保留（刷新日期）、合并或遗忘。
  - **冷归档**：确认遗忘后移入 `archive/retired-rules.md`（保留原规则 ID、内容、生效与退役日期），不再进入日常上下文；保留 Git 历史与冷库可追溯。

---

## 六、分期演进路线

- **Phase 1（纯文本底座，立即可用）**：克隆公开代码仓 `omni-mem` → 运行 `python3 scripts/bootstrap.py --code-root . --vault ~/.omni-mem --init-vault`（基于 `templates/vault/` 初始化独立纯 Markdown 记忆库，建立 `~/.local/share/omni-mem`、`~/.omni-mem` 与 `~/.agents/skills/omni-mem` 软链并接通 5 个主力工具，支持 `--dry-run` 与 `--uninstall`）→ 运行 `python3 scripts/doctor.py` 与 `python3 scripts/weekly-check.py --dry-run` 验收（严禁触碰 `.env` 与密钥）。
- **Phase 2（双支柱并行演进，零外部重依赖）**：
  1. **支柱一｜零依赖只读静态看板 + 30 天合成演示库**：抽离共享 SSOT 解析模块 `scripts/omni_mem_core.py`，由 `scripts/weekly-check.py` 与静态看板数据构建器共用同一套解析口径；私有静态看板默认输出至 `~/.cache/omni-mem/dashboard/index.html`（不污染代码仓或记忆库），配套无个人隐私的 30 天合成演示库（`demo/vault/`），支持本地/演示一键切换（详见 [监控看板企划](./dashboard-concept.md)）。
  2. **支柱二｜零依赖本地只读 `omni-mem-mcp` 统一网关**：以单个本地 stdio MCP 服务（`~/.local/share/omni-mem/scripts/omni_mem_mcp.py`）替代分散的私有钩子适配，作为五大主力 Agent 统一的只读记忆入口与遥测采集点——提供 **5 个只读工具**（`get_profile`、`get_ledger`、`list_playbooks`、`get_playbook`、`search_memory`）及可选的显式规则确认工具 **`ack_rules`**，调用时静默向 `~/.omni-mem/telemetry/events-YYYY-MM.jsonl` 追加事件。未来引入本地混合检索（BM25 + 向量 + Rerank，索引随时可删可重建）时，直接无缝下沉至 `search_memory` 背后，客户端配置与调用契约零改动。

### Phase 2 遥测契约（双轨分层与观测边界）

- **静默读取盲区与幸存者偏差**：Phase 1 仅在触发写入门禁写 `inbox.md` 时顺带记录 `命中：规则 ID`。当规则足够有效、Agent 静默读取并严格遵守而未触发写门禁时，收件箱不会留下任何记录——导致纯靠 `inbox.md` 统计命中率存在幸存者偏差（越常伴随纠错的规则反而显得越活跃）。
- **双轨隔离原则**：纯 Markdown 继续作为唯一事实源（Truth Layer）；Phase 2 由 `omni-mem-mcp`（及可选客户端钩子）向 `telemetry/events-YYYY-MM.jsonl`（Telemetry Layer，按月切分、append-only）追加日志。`telemetry/` 纳入 `.gitignore`，**`AGENTS.md` 永不加载该目录**，且严禁记录 `.env`、密钥、令牌或认证状态，避免污染 Agent 上下文与 Git 历史。
- **JSONL 事件字段契约**：每行一个 JSON 对象，锁定字段如下：
  - `event_id`（全局唯一事件 ID，用于幂等去重与血缘追溯）
  - `ts`（ISO-8601 时间戳）、`agent`（客户端标识）、`session`（会话 ID）、`project`（不可变 `project_key`）
  - `event`（枚举：`session_start` | `read` | `hit` | `write` | `promote` | `retire`；其中 `session_start` 标记已覆盖会话起点，`read` 仅记录经 MCP 或可选钩子发生的文件/检索读取而不推断单条规则被执行，`hit` 仅记录 `ack_rules`、收工记账或可选钩子对规则 ID 的显式引用与确认）
  - `tool`（可选，触发该事件的 MCP 工具名，如 `get_profile` / `get_ledger` / `list_playbooks` / `get_playbook` / `search_memory` / `ack_rules`；非 MCP 来源可省略或为空）
  - `file`（相关文件路径）、`rules`（涉及规则 ID 列表）、`signal`（写入信号，非写事件可为空）、`inbox_id`（关联 `INB-YYYYMMDD-NN`，无则为空）
- **观测边界与 `missing != zero` 原则**：
  - `omni-mem-mcp` 只能诚实记录**显式工具读取（`read`）与显式规则确认（`ack_rules` / `hit`）**；它**无法捕获**由客户端启动时自动注入的 `AGENTS.md`，也无法捕获全程未调用任何 MCP 工具的**零读取会话（zero-read sessions）**（后者仅在额外接入可选客户端钩子补发 `session_start` 时可见）。
  - 严守 **`missing != zero`**：当遥测流缺失、某客户端未接入或某窗口无事件时，明确标记为「未覆盖 / 无遥测数据」，绝不把缺失折算或渲染为 `0%` 命中率或「零使用」。
  - **指标统计口径**：文件加载覆盖率与显式规则命中率均仅针对可观测的已覆盖会话计算（分别以覆盖会话数、加载该文件的覆盖会话数为分母），并在看板旁显式标明覆盖范围与客户端边界。

---

## 附图与关联文档

- 监控看板企划：[dashboard-concept.md](./dashboard-concept.md)

### 整体架构

![五个 Agent 通过统一入口访问本地记忆库，按需定位项目并使用只读服务](./omni-mem-v2-architecture.png)

### 三条运转闭环

![日常读写、周体检与规则维护之间的关系](./omni-mem-v2-loops.png)
