# omni-mem

当你同时使用 **Antigravity、Codex、Pi、omp、OpenCode** 等多个 Coding Agent 时，最常见的问题是上下文割裂：换一个工具就要重新交代项目路径、当前进度、个人协作偏好和之前踩过的坑；而各家自带的原生记忆彼此不互通，还容易悄悄塞满上下文或写入低价值噪音。

**omni-mem** 是一套本地优先、纯标准 Markdown、零外部依赖的跨 Agent 个人记忆与工作底座：

- **纯标准 Markdown，零软件绑定**：不使用 Obsidian 双链或专有语法，也不依赖数据库或云服务；任意编辑器、终端和 Agent 都能直接读写。
- **一源多端，按需渐进加载**：所有主力 Agent 共用 `~/.omni-mem/AGENTS.md` 与同一个操作 Skill，项目文件与产出留在原目录，避免多套记忆打架。
- **零外部依赖**：配套的周体检预检脚本、本地只读 stdio MCP 服务和静态观测看板全部基于 Python 3 标准库实现。
- **人工把关与软遗忘**：日常经写入门禁缓冲到收件箱；正式画像与手册的增删改必须由你逐条确认；长期未命中的规则移入冷库，绝不硬删。

---

## 演示与在线看板

https://github.com/user-attachments/assets/f269aa51-6c89-4716-829b-053b9b3d63e9

> 58 秒项目概览短片（1080p 有声）· 克隆仓库后也可直接用本地播放器打开 [`docs/omni-mem-promo.mp4`](docs/omni-mem-promo.mp4)。

- **在线体验只读看板**：[https://brownieexiaoo.github.io/omni-mem/dashboard/demo.html](https://brownieexiaoo.github.io/omni-mem/dashboard/demo.html)（基于脱敏的 30 天合成库 [`demo/vault/`](demo/vault/) 构建，纯前端零后端请求）
- **离线本地打开**：仓库内置同一份单文件 HTML [`dashboard/demo.html`](dashboard/demo.html)（GitHub 文件页仅展示源码，克隆后可直接在本地浏览器打开）：

```bash
# macOS
open dashboard/demo.html

# Linux
xdg-open dashboard/demo.html
```

看板采用 4-Band 只读布局，可直观查看热路径体量、四组硬阈值水位、60–90 天衰减倒计时、双模式三列流向图（调用流向 / 代谢流向）以及点击直达原文的只读源码抽屉。

---

## 核心工作流与架构

![omni-mem 整体架构](docs/omni-mem-v2-architecture.png)

![omni-mem 三条运转闭环](docs/omni-mem-v2-loops.png)

### 1. 开工：三步按需加载

`AGENTS.md` 严控在 **≤ 3 KB 且 ≤ 80 行**，只做路由，不堆正文：

1. **启动只读总入口**：需要身份或偏好时再读 `profile.md`，跨项目硬红线（`SEC-XX`）始终生效。
2. **查台账定位项目**：续接或查找项目时读取 `ledger.md`，再到原项目目录读其入口；项目自带的 `AGENTS.md` 优先于全局非红线默认规则。
3. **最多加载 1 本手册**：确定当前任务后，按需从 `playbooks/` 读取 1 本相关手册；没有则跳过。接入本地 `omni-mem-mcp` 后，优先通过 MCP 工具按需读取。

### 2. 收工：四信号写入门禁

不是每次对话都记账。只有出现以下四类信号之一时，才向 `inbox.md` 追加 **1 条** 结构化记录（连同缩进补充最多 5 行），并附上本次命中的规则 ID（无则记 `无`）：

- **纠错**：纠正了 Agent 的错误理解、做法或边界。
- **新偏好**：确认了值得跨任务复用的新协作偏好。
- **阶段推进**：项目达成了实际进展，需要同步更新 `ledger.md`。
- **新断点**：任务暂停时的关键现场与下一步续接动作。

四类信号都没有时直接跳过，不写收件箱、不动台账；新增项目行前必须先询问你。

### 3. 周体检、压缩阈值与软遗忘

定期通过 `omni-mem` Skill 执行周体检（可配合 `scripts/weekly-check.py` 预检），对照以下阈值做压缩与清理：

| 对象 | 正常范围 | 超限动作 |
| --- | --- | --- |
| `AGENTS.md` | ≤ 3 KB 且 ≤ 80 行 | 体检报红，细节下沉到 `profile.md` 或 `playbooks/` |
| `inbox.md` | < 15 条且 < 6 KB | 提前蒸馏去重，已处理条目按月移入 `archive/inbox-YYYY-MM.md` |
| 单本 `playbooks/*.md` | < 12 KB 且 < 30 条活跃规则 | 同类合并或拆本；文末变更记录超 10 条时旧条迁入 `archive/changelog/` |
| `ledger.md` | 活跃项 ≤ 12 个且距最近推进 ≤ 45 天 | 提议将已完结或停滞项迁入 `archive/ledger-archive.md` |

- **软遗忘机制**：每条正式规则带有 `[生效:YYYY-MM-DD | 活跃:YYYY-MM-DD]` 标签。连续 **60–90 天** 未命中的规则进入「待遗忘」候选；`profile.md` 中的身份事实、`SEC-XX` 硬红线以及标记 `[常驻]` 的规则永不衰减。
- **人工审批门禁**：周体检提案统一写入 `weekly/YYYY-MM-DD.md`，按「待晋升」「待压缩」「待遗忘」三张表列出候选与结论列。只有经过你逐条明确批准，Agent 才会修改 `profile.md`、`playbooks/`、刷新活跃日期或归档至 `archive/`（退役规则保留在 `archive/retired-rules.md`，永不硬删）。

---

## 快速上手

**运行环境**：macOS / Linux + Python 3.9+（核心脚本依赖 POSIX `fcntl` 与目录文件描述符 `dir_fd`，暂不支持原生 Windows；Linux 下运行 `scripts/weekly-check.py` 请加 `--dry-run`，因为桌面提醒调用 macOS `osascript`）。

### 第一步：初始化私有本地目录并建立 `~/.omni-mem` 软链

请将日常使用的真实记忆库放在独立的本地目录（如 `~/omni-mem`）或新建的**私有仓库**中。克隆模板后先进入目录并剥离公开模板的 Git 历史与远端（或改关联你自己的私有仓库），再填写 `profile.md` 与 `ledger.md`，避免误把个人数据推到公开仓库或公共 fork；创建 `ln -s` 软链前，如目标路径已有文件或目录，请先备份或移走：

```bash
# 仅在克隆与进入目录都成功后，再剥离公开模板远端并初始化为独立本地仓库
git clone https://github.com/brownieexiaoo/omni-mem.git ~/omni-mem && cd ~/omni-mem && rm -rf .git && git init

# 若 ~/.omni-mem 已存在，请先备份后再建立软链
ln -s ~/omni-mem ~/.omni-mem
```

> 环境变量 `OMNI_MEM_DIR` 仅用于覆盖脚本（周检、看板、MCP）默认的记忆库根目录；按第三步通过 `~/.omni-mem/...` 软链接入 Agent 时，仍需保留 `~/.omni-mem` 软链（或改将第三步软链直接指向你的自定义目录）。此外，`OMNI_MEM_DIR` 不改变 `ledger.md` 相对路径默认的 `~/my-docs/` 基准（建议直接在台账中写 `~/...` 或绝对路径）。

### 第二步：初始化 `profile.md` 与 `ledger.md`

1. 编辑 [`profile.md`](profile.md)：按需填写「基本信息」中的角色、协作方式、语言与时区；跨任务协作偏好（`PREF-XX`）可从空起步，后续经周体检逐步沉淀；保留跨项目硬红线 `SEC-01`。
2. 编辑 [`ledger.md`](ledger.md)：登记你当前活跃的项目路径、项目内入口、当前状态与下一步。
   - **路径规则**：本地路径可直接写 `~/...` 或绝对路径；如果填写相对路径，脚本与约定会默认以 `~/my-docs/` 为基准解析（即使设置了 `OMNI_MEM_DIR` 亦如此）。
   - **不可变项目键**：第一列「项目名」是 `inbox.md`、归档和遥测引用的唯一 `project_key`，建档后不要改名（如需展示别名，写在「当前状态」列）。

### 第三步：接入五大主力 Agent

先将共享操作 Skill 软链到 `~/.agents/skills/omni-mem`（若目录不存在请先 `mkdir -p ~/.agents/skills`）：

```bash
mkdir -p ~/.agents/skills
ln -s ~/.omni-mem/skills/omni-mem ~/.agents/skills/omni-mem
```

再将各客户端的全局入口统一软链到 `~/.omni-mem/AGENTS.md`（改动前请先备份已有文件）：

| 工具 | 全局 `AGENTS.md` 软链目标 | 共享 Skill 接入 | 额外注意事项 |
| --- | --- | --- | --- |
| **Antigravity** | `~/.gemini/config/AGENTS.md` | 在 `~/.gemini/config/skills.json` 加入 `{"path": "~/.agents/skills"}` | 保持旧 `~/.gemini/GEMINI.md` 为空 |
| **Codex** | `~/.codex/AGENTS.md` | 原生读取 `~/.agents/skills` | 保持 `[features] memories` 关闭 |
| **Pi** | `~/.pi/agent/AGENTS.md` | 原生读取 `~/.agents/skills` | 不向项目上层目录重复建软链 |
| **omp** | `~/.omp/agent/AGENTS.md` | 原生读取 `~/.agents/skills` | 保持 `memory.backend = off` |
| **OpenCode** | `~/.config/opencode/AGENTS.md` | 原生读取 `~/.agents/skills` | — |

例如创建软链（按你实际使用的工具执行对应行）：

```bash
ln -s ~/.omni-mem/AGENTS.md ~/.gemini/config/AGENTS.md
ln -s ~/.omni-mem/AGENTS.md ~/.codex/AGENTS.md
ln -s ~/.omni-mem/AGENTS.md ~/.pi/agent/AGENTS.md
ln -s ~/.omni-mem/AGENTS.md ~/.omp/agent/AGENTS.md
ln -s ~/.omni-mem/AGENTS.md ~/.config/opencode/AGENTS.md
```

完成以上三步即可进入日常使用：开工时各 Agent 自动按 `AGENTS.md` 路由加载；收工或需要做周体检时，直接让 Agent 按 `omni-mem` Skill 记账或生成周体检提案。

---

## 可选进阶能力（Phase 2，零外部依赖）

以下能力全部基于 Python 3.9+ 标准库（macOS / Linux），不影响纯 Markdown 底座的独立运行。

### 1. 本地只读 stdio MCP 网关（`scripts/omni_mem_mcp.py`）

通过单个本地 stdio MCP 服务（服务名 `omni-mem-mcp`）为五大客户端提供统一的记忆读取入口，并在响应工具调用时静默向 `telemetry/events-YYYY-MM.jsonl` 追加遥测事件（可用 `--no-telemetry` 关闭），缓解纯收件箱统计带来的静默读取盲区。

内置 6 个工具（均不修改任何 Markdown 文件）：

| 工具名 | 作用 |
| --- | --- |
| `get_profile` | 读取完整 `profile.md` 或指定分节（`all` / `basic` / `preferences` / `redlines`）及正式规则 ID |
| `get_ledger` | 列出活跃项目台账，或按精确 `project_key`（不区分大小写）查询单个项目 |
| `list_playbooks` | 列出所有手册文件名、短码、体积与规则 ID 摘要（不展开正文） |
| `get_playbook` | 按文件名或 stem 读取指定手册正文及正式规则 ID |
| `search_memory` | 检索结构化规则、台账项目与收件箱条目并返回排序后的匹配片段（不检索任意自由正文段落；可选 `include_archive` 与 `limit`） |
| `ack_rules` | 校验规则 ID 合法性并可选写入显式命中遥测事件；绝不编辑 Markdown |

使用内置配置生成器输出各客户端的配置片段：

```bash
# 查看五大主力客户端的完整 MCP 配置片段
python3 scripts/omni_mem_mcp.py --print-config all

# 也可只打印单个客户端：antigravity | codex | pi | omp | opencode
python3 scripts/omni_mem_mcp.py --print-config codex
```

对应配置文件路径：

- Antigravity：`~/.gemini/config/mcp_config.json`（Ask 模式下需在策略中放行 `omni-mem-mcp`）
- Codex：`~/.codex/config.toml`
- Pi：`~/.pi/agent/mcp.json`
- omp：`~/.omp/agent/mcp.json`
- OpenCode：`~/.config/opencode/opencode.json`

### 2. 本地观测看板（`scripts/build_dashboard.py`）

看板与预检脚本共享 [`scripts/omni_mem_core.py`](scripts/omni_mem_core.py) 解析核心，严格只读，不引入外部 CDN 或远程字体：

```bash
# 1) 生成本地静态看板（输出至 dashboard/index.html，内置 Local Vault / Demo Mode 切换）
python3 scripts/build_dashboard.py

# 2) 启动本地只读实时刷新服务（仅绑定 127.0.0.1，默认端口 8765）
python3 scripts/build_dashboard.py --serve --port 8765

# 3) 仅基于 demo/vault/ 生成零本地隐私的纯演示页
python3 scripts/build_dashboard.py --demo-only --out dashboard/demo.html
```

### 3. 周体检预检脚本（`scripts/weekly-check.py`）

只读检查 `AGENTS.md` / `inbox.md` / `playbooks/` / `ledger.md` 的阈值、项目路径有效性以及待遗忘规则候选：

```bash
# 仅在终端打印预检报告（不发送系统通知）
python3 scripts/weekly-check.py --dry-run
```

省略 `--dry-run` 时会调用 macOS `osascript` 发送一条本地桌面提醒，方便搭配 `launchd` 每周执行；在 Linux 上请始终使用 `--dry-run`。

---

## 仓库目录结构

```text
.
├── .gitignore                       # 默认忽略密钥、telemetry/ 与本地生成的私有看板
├── LICENSE                          # MIT 开源许可证
├── AGENTS.md                        # 全局唯一入口（≤ 3 KB / ≤ 80 行）：路由与协议
├── README.md                        # 项目说明文档
├── profile.md                       # 个人画像、跨任务偏好（PREF-XX）与硬红线（SEC-01）
├── ledger.md                        # 活跃项目台账（不可变 project_key、路径、状态与下一步）
├── inbox.md                         # 情景收件箱（四信号写入门禁，INB-YYYYMMDD-NN）
├── playbooks/
│   └── README.md                    # 任务手册规范与新建模板（冷启动 0–2 本，按需创建）
├── weekly/
│   └── .gitkeep                     # 周体检提案存放目录（weekly/YYYY-MM-DD.md）
├── archive/                         # 冷库，从不自动加载
│   ├── changelog/
│   │   └── .gitkeep                 # 手册超 10 条历史变更记录归档目录
│   ├── inbox-archive.md             # 收件箱按月归档说明与索引
│   ├── ledger-archive.md            # 已完结或停滞项目台账冷库
│   └── retired-rules.md             # 经确认退役/软遗忘的规则冷库
├── skills/
│   └── omni-mem/
│       └── SKILL.md                 # 跨 5 大 Agent 的收工记账、周体检与归档操作 Skill
├── scripts/                         # Python 3 标准库脚本（零外部依赖）
│   ├── omni_mem_core.py             # 共享 SSOT 解析、阈值判定、血缘分析与遥测核心
│   ├── omni_mem_mcp.py              # 本地只读 stdio MCP 网关（omni-mem-mcp，6 个工具）
│   ├── build_dashboard.py           # 静态只读 HTML 看板构建与本地 loopback 实时服务
│   └── weekly-check.py              # 周体检预检与 macOS 通知辅助脚本
├── dashboard/
│   ├── template.html                # 4-Band 深石板灰看板模板
│   └── demo.html                    # 基于 demo/vault/ 预构建的离线演示看板
├── demo/
│   └── vault/                       # 30 天脱敏合成演示库（零真实个人隐私）
│       ├── AGENTS.md
│       ├── profile.md
│       ├── ledger.md
│       ├── inbox.md
│       ├── playbooks/
│       │   ├── engineering-workflow.md
│       │   └── prompt-eval.md
│       ├── weekly/
│       │   ├── 2026-11-22.md
│       │   └── 2026-12-06.md
│       ├── archive/
│       │   ├── inbox-2026-11.md
│       │   ├── inbox-2026-12.md
│       │   ├── ledger-archive.md
│       │   └── retired-rules.md
│       └── telemetry/
│           └── events-2026-12.jsonl
└── docs/
    ├── architecture.md              # 完整架构设计与锁定契约（v2.1）
    ├── dashboard-concept.md         # 监控看板企划、视觉纪律与遥测观测边界
    ├── omni-mem-promo.mp4           # 58 秒项目概览宣传短片（1080p 有声）
    ├── omni-mem-promo-poster.png    # 宣传短片封面图
    ├── omni-mem-v2-architecture.png # 整体架构图
    └── omni-mem-v2-loops.png        # 三条运转闭环图
```

---

## 安全与隐私红线

- **硬红线 `SEC-01`**：绝不读取或存储 `.env`、`.env.*`、API 密钥、令牌、密码或认证状态，也不得将其写入收件箱、提案、归档、遥测或备份；任何项目级规则都不能覆盖这条限制。[`scripts/omni_mem_core.py`](scripts/omni_mem_core.py) 在代码层同样拦截敏感文件名、密钥后缀及穿越敏感路径的软链接。
- **真实库务必私有**：请将日常使用的 `~/.omni-mem/` 保持在本地或独立私有仓库中，切勿将包含真实路径、项目记录或个人偏好的记忆库直接提交到公开仓库。
- **本地产物默认忽略**：[`.gitignore`](.gitignore) 已默认忽略 `telemetry/`（仅显式放行脱敏夹具 `demo/vault/telemetry/events-2026-12.jsonl`）、`/dashboard/index.html` 与 `/dashboard/snapshot.json`，避免本地遥测日志和含真实数据的私有看板意外入库。

---

## 延伸阅读

- [架构设计与锁定契约（docs/architecture.md）](docs/architecture.md)：完整了解设计原则、五大客户端接入细节、锁定语法契约与 Phase 2 遥测边界。
- [监控看板企划文档（docs/dashboard-concept.md）](docs/dashboard-concept.md)：深入了解 4-Band 信息架构、双模式流向图、静默读取盲区以及 `missing != zero` 观测原则。

---

## 许可证

本项目采用 [MIT License](LICENSE) 开源。
