# omni-mem

让同一台电脑上的多个 Coding Agent 共用一份本地 Markdown 记忆，换个工具也能接着上次的进度做。

**支持 macOS / Linux** · Python 3.9+ · Git 2.28+

[本地快速上手](#local-setup) · [在线看板](https://brownieexiaoo.github.io/omni-mem/dashboard/demo.html)

<p align="center">
  <img src="assets/readme/01-agent-handoff.webp" width="760" alt="Codex 标出未完成的任务，OpenCode 从同一本工作簿接手。">
</p>

## 为什么需要 omni-mem？

在 **Antigravity、Codex、Pi、omp、OpenCode** 之间切换时，各工具的原生记忆彼此不通。项目在哪、做到哪一步、之前踩过什么坑，你往往得重新交代一遍。omni-mem 让 Agent 按需查阅这些信息，不必把整段对话塞进上下文。

- **纯标准 Markdown，零软件绑定**：不使用 Obsidian 双链或专有语法，也不依赖数据库或云服务；任意编辑器、终端和 Agent 都能直接读写。
- **代码与记忆彻底分离，单机多 Agent 共用一份记忆**：公开代码仓（`omni-mem`，入口 `~/.local/share/omni-mem`）与纯 Markdown 私有记忆库（推荐目录 `omni-mem-vault`，入口 `~/.omni-mem`）解耦；同一台 macOS / Linux 上的主力 Agent 共用 `~/.omni-mem/AGENTS.md` 与同一个操作 Skill，项目文件与产出留在原目录，升级代码不触碰个人记忆。
- **无需安装第三方 Python 包**：配套的周体检预检脚本、本地只读 stdio MCP 服务和静态观测看板全部基于 Python 3 标准库实现。
- **人工把关与软遗忘**：日常只把有用的变化记入收件箱。正式画像与手册的增删改须由你逐条确认；长期未命中的规则经你批准后归档，不硬删。

<img src="assets/readme/before-after.webp" width="100%" alt="接入前，五个 Agent 的上下文各自独立；接入后，它们通过同一个 AGENTS.md 入口按需读取偏好、项目进度和手册。">

---

## 演示与在线看板

https://github.com/user-attachments/assets/f269aa51-6c89-4716-829b-053b9b3d63e9

> 58 秒项目概览短片（1080p 有声）· [原片在公开仓库中](https://github.com/brownieexiaoo/omni-mem/blob/HEAD/docs/omni-mem-promo.mp4)。

- **在线体验只读看板**：[https://brownieexiaoo.github.io/omni-mem/dashboard/demo.html](https://brownieexiaoo.github.io/omni-mem/dashboard/demo.html)（基于脱敏的 30 天合成库 [`demo/vault/`](demo/vault/) 构建，纯前端零后端请求）
- **离线本地打开**：仓库内置同一份单文件 HTML [`dashboard/demo.html`](dashboard/demo.html)（GitHub 文件页仅展示源码，克隆后可直接在本地浏览器打开）：

```bash
open dashboard/demo.html
```

看板采用 4-Band 只读布局，可直观查看热路径体量、四组硬阈值水位、60–90 天衰减倒计时、双模式三列流向图（调用流向 / 代谢流向）以及点击直达原文的只读源码抽屉。

---

## 核心工作流与架构

### 1. 开工：三步按需加载

<p align="center">
  <img src="assets/readme/02-on-demand.webp" width="560" alt="小黑从整面书架中只抽出当前任务需要的一页。">
</p>

`AGENTS.md` 严控在 **≤ 3 KB 且 ≤ 80 行**，只做路由，不堆正文：

1. **启动只读总入口**：需要身份或偏好时再读 `profile.md`，跨项目硬红线（`SEC-XX`）始终生效。
2. **查台账定位项目**：续接或查找项目时读取 `ledger.md`，再到原项目目录读其入口；项目自带的 `AGENTS.md` 优先于全局非红线默认规则。
3. **最多加载 1 本手册**：确定当前任务后，按需从 `playbooks/` 读取 1 本相关手册；没有则跳过。接入本地 `omni-mem-mcp` 后，优先通过 MCP 工具按需读取。

### 2. 收工：四信号写入门禁

<p align="center">
  <img src="assets/readme/03-memory-gate.webp" width="560" alt="从大量对话中筛出值得记入收件箱的变化。">
</p>

不是每次对话都记账。只有出现以下四类信号之一时，才向 `inbox.md` 追加 **1 条** 结构化记录（连同缩进补充最多 5 行），并附上本次命中的规则 ID（无则记 `无`）：

- **纠错**：纠正了 Agent 的错误理解、做法或边界。
- **新偏好**：确认了值得跨任务复用的新协作偏好。
- **阶段推进**：项目达成了实际进展，需要同步更新 `ledger.md`。
- **新断点**：任务暂停时的关键现场与下一步续接动作。

四类信号都没有时直接跳过，不写收件箱、不动台账；新增项目行前必须先询问你。

### 3. 周体检、压缩阈值与软遗忘

<p align="center">
  <img src="assets/readme/08-weekly-checkup.webp" width="560" alt="小黑用听诊器检查塞满纸条的记忆簿，看看哪些记录需要整理。">
</p>

定期通过 `omni-mem` Skill 执行周体检（可配合 `scripts/weekly-check.py` 预检），对照以下阈值做压缩与清理：

| 对象 | 正常范围 | 超限动作 |
| --- | --- | --- |
| `AGENTS.md` | ≤ 3 KB 且 ≤ 80 行 | 体检报红，细节下沉到 `profile.md` 或 `playbooks/` |
| `inbox.md` | < 15 条且 < 6 KB | 提前蒸馏去重，已处理条目按月移入 `archive/inbox-YYYY-MM.md` |
| 单本 `playbooks/*.md` | < 12 KB 且 < 30 条活跃规则 | 同类合并或拆本；文末变更记录超 10 条时旧条迁入 `archive/changelog/` |
| `ledger.md` | 活跃项 ≤ 12 个且距最近推进 ≤ 45 天 | 提议将已完结或停滞项迁入 `archive/ledger-archive.md` |

- **软遗忘机制**：每条正式规则带有 `[生效:YYYY-MM-DD | 活跃:YYYY-MM-DD]` 标签。连续 **60–90 天** 未命中的规则进入「待遗忘」候选；`profile.md` 中的身份事实、`SEC-XX` 硬红线以及标记 `[常驻]` 的规则永不衰减。
- **人工审批门禁**：周体检提案统一写入 `weekly/YYYY-MM-DD.md`，按「待晋升」「待压缩」「待遗忘」三张表列出候选与结论列。只有经过你逐条明确批准，Agent 才会修改 `profile.md`、`playbooks/`、刷新活跃日期或归档至 `archive/`（退役规则保留在 `archive/retired-rules.md`，永不硬删）。

[查看完整架构图与三条运转闭环](docs/architecture.md#整体架构)

---

## 快速上手

**环境要求与平台支持**：需要 **Python 3.9+**（零第三方依赖）与 **Git 2.28+**，完整支持 **macOS 与 Linux**（Windows 暂不支持）。其中核心脚本、本地只读 MCP、静态看板、`bootstrap.py`、`doctor.py` 和 `weekly-check.py --dry-run` 均跨 macOS / Linux 运行；仅周体检的桌面弹窗提醒（`osascript`）与 `launchd` 定时任务模板为 macOS 专属。

<img src="assets/readme/storage.webp" width="100%" alt="升级只更新公开代码仓。私有记忆库独立存放，台账按路径指向项目原目录，代码和产出留在原处。">

- **公开代码仓（`omni-mem`）**：存放脚本、Skill、看板与模板，接入后由 `~/.local/share/omni-mem` 统一指向。
- **私有记忆库（推荐目录 `omni-mem-vault`，入口 `~/.omni-mem`）**：只存放你的纯 Markdown 记忆文件与冷库，与代码仓完全独立。

<a id="agent-install"></a>

### 快捷方式：交给你的 Agent 安装

如果你已经在使用 Antigravity、Codex、Pi、omp 或 OpenCode，不必自己逐条敲命令，可以直接把下面这段提示词发给 Agent，让它一步步帮你完成本地安装与客户端接入：

> 请按 `https://github.com/brownieexiaoo/omni-mem` 的 README「快速上手」帮我在这台机器完成 omni-mem 本地安装与接入：
> 1. 先检查本机 `python3`（≥ 3.9）、`git`（≥ 2.28）以及 `~/.local/share/omni-mem`、`~/.omni-mem` 是否已存在；若已有记忆库请先停止并汇报，不要覆盖已有内容。
> 2. 克隆公开代码仓 `omni-mem`（例如到 `~/omni-mem`），先运行 `python3 scripts/bootstrap.py --code-root . --vault ~/.omni-mem --init-vault --dry-run` 预览将要初始化的记忆库、软链与客户端配置变更，等我确认后再去掉 `--dry-run` 执行接入。
> 3. 完成后运行 `python3 scripts/doctor.py` 与 `python3 scripts/weekly-check.py --dry-run` 验收，并引导我初始化 `~/.omni-mem/profile.md` 和 `~/.omni-mem/ledger.md`。
> **全程严禁读取或存储 `.env`、密钥、令牌或认证状态；本次仅做本地安装。**

如果你更习惯手动执行，直接按下面三步操作。

<a id="local-setup"></a>

### 第一步：克隆代码仓并初始化独立的私有记忆库

先确认 `python3 --version`（≥ 3.9）与 `git --version`（≥ 2.28），然后克隆公开代码仓 `omni-mem`，通过 `scripts/bootstrap.py` 预览并初始化独立的纯 Markdown 私有记忆库与客户端接入：

```bash
# 1) 克隆公开代码仓（路径可自定义）
git clone https://github.com/brownieexiaoo/omni-mem.git ~/omni-mem
cd ~/omni-mem

# 2) 先用 --dry-run 预览所有变更（不写入磁盘，不覆盖已有记忆）
python3 scripts/bootstrap.py --code-root . --vault ~/.omni-mem --init-vault --dry-run

# 3) 确认无误后执行初始化与客户端接入
python3 scripts/bootstrap.py --code-root . --vault ~/.omni-mem --init-vault
```

- 如需将私有记忆库实体放在其他目录（例如 `~/omni-mem-vault`），先将其指向或直接把 `--vault ~/omni-mem-vault` 传给 `bootstrap.py`，由其建立 `~/.omni-mem` 统一入口；如已有现成的私有记忆库，省略 `--init-vault` 即可直接接入而不覆盖已有文件。
- 如果想用 Git 管理私有记忆库（做历史回退或私有备份），先执行 `git -C ~/.omni-mem init` 再重跑一次 `bootstrap.py`（无需 `--init-vault`）即可自动为私库挂上仓外 `.githooks/` 安全钩子；通过 `--init-vault` 新建的私库已自带 `.gitignore`，**若是接入已有私库（省略了 `--init-vault`），请先将 [`templates/vault/.gitignore`](templates/vault/.gitignore) 复制或合并到 `~/.omni-mem/.gitignore` 再执行 `git add`**，以免把本机 `telemetry/` 或敏感文件纳入暂存区被钩子拦截。
- 随时可安全回滚接入配置（仅撤回 `bootstrap.py` 创建的软链与客户端配置，**不会删除**你的私有记忆库文件）：

```bash
python3 scripts/bootstrap.py --uninstall
```

- 安装完成后，运行只读体检与周体检预检验收：

```bash
python3 scripts/doctor.py
python3 scripts/weekly-check.py --dry-run
```

> 环境变量 `OMNI_MEM_DIR` 可覆盖脚本默认读取的私有记忆库路径（默认 `~/.omni-mem`），代码仓入口默认指向 `~/.local/share/omni-mem`（可在运行 `bootstrap.py` 时通过 `--code-root` 指定）。此外，`OMNI_MEM_DIR` 不改变 `ledger.md` 相对路径默认的 `~/my-docs/` 基准（建议直接在台账中写 `~/...` 或绝对路径）。

<a id="profile"></a>

### 第二步：初始化 `~/.omni-mem/profile.md` 与 `~/.omni-mem/ledger.md`

<p align="center">
  <img src="assets/readme/12-project-ledger.webp" width="560" alt="小黑用图钉标出上次停下的位置，项目台账记录路径、进度和下一步。">
</p>

1. 编辑 `~/.omni-mem/profile.md`：按需填写「基本信息」中的角色、协作方式、语言与时区；跨任务协作偏好（`PREF-XX`）可从空起步，后续经周体检逐步沉淀；保留跨项目硬红线 `SEC-01`。
2. 编辑 `~/.omni-mem/ledger.md`：登记你当前活跃的项目路径、项目内入口、当前状态与下一步。
   - **路径规则**：本地路径可直接写 `~/...` 或绝对路径；如果填写相对路径，脚本与约定会默认以 `~/my-docs/` 为基准解析（即使设置了 `OMNI_MEM_DIR` 亦如此）。
   - **不可变项目键**：第一列「项目名」是 `inbox.md`、归档和遥测引用的唯一 `project_key`，建档后不要改名（如需展示别名，写在「当前状态」列）。

<a id="clients"></a>

### 第三步：五大主力 Agent 接入说明

`scripts/bootstrap.py` 会自动检测本机已安装的客户端，将共享操作 Skill 软链至 `~/.local/share/omni-mem/skills/omni-mem`，将各客户端的全局入口关联至 `~/.omni-mem/AGENTS.md`，并按需写入本地 `omni-mem-mcp` 配置。如果你选择手动维护或核对配置，可对照下表：

```bash
mkdir -p ~/.agents/skills
ln -s ~/.local/share/omni-mem/skills/omni-mem ~/.agents/skills/omni-mem
```

| 工具 | 全局 `AGENTS.md` 入口（指向 `~/.omni-mem/AGENTS.md`） | 共享 Skill 接入 | 额外注意事项 |
| --- | --- | --- | --- |
| **Antigravity** | `~/.gemini/config/AGENTS.md` | 在 `~/.gemini/config/skills.json` 加入 `{"path": "~/.agents/skills"}` | 保持旧 `~/.gemini/GEMINI.md` 为空 |
| **Codex** | `~/.codex/AGENTS.md` | 原生读取 `~/.agents/skills` | 保持 `[features] memories` 关闭 |
| **Pi** | `~/.pi/agent/AGENTS.md` | 原生读取 `~/.agents/skills` | 不向项目上层目录重复建软链 |
| **omp** | `~/.omp/agent/AGENTS.md` | 原生读取 `~/.agents/skills` | 保持 `memory.backend = off` |
| **OpenCode** | `~/.config/opencode/AGENTS.md` | 原生读取 `~/.agents/skills` | — |

完成以上三步即可进入日常使用：开工时各 Agent 自动按 `~/.omni-mem/AGENTS.md` 路由加载；收工或需要做周体检时，直接让 Agent 按 `omni-mem` Skill 记账或生成周体检提案。

---

## 可选进阶能力（Phase 2，零外部依赖）

以下能力全部基于 **Python 3.9+ 标准库（macOS / Linux）**，不影响纯 Markdown 底座的独立运行。

### 1. 本地只读 stdio MCP 网关（`scripts/omni_mem_mcp.py`）

通过单个本地 stdio MCP 服务（服务名 `omni-mem-mcp`）为五大客户端提供统一的记忆读取入口，并在响应工具调用时静默向 `~/.omni-mem/telemetry/events-YYYY-MM.jsonl` 追加遥测事件（可用 `--no-telemetry` 关闭），缓解纯收件箱统计带来的静默读取盲区。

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

看板与预检脚本共享 [`scripts/omni_mem_core.py`](scripts/omni_mem_core.py) 解析核心，严格只读，不引入外部 CDN 或远程字体。私有静态看板默认输出到 **`~/.cache/omni-mem/dashboard/index.html`**，不会污染代码仓或私有记忆库：

```bash
# 1) 生成本地静态看板（默认输出至 ~/.cache/omni-mem/dashboard/index.html，内置 Local Vault / Demo Mode 切换）
python3 scripts/build_dashboard.py

# 2) 启动本地只读实时刷新服务（仅绑定 127.0.0.1，默认端口 8765）
python3 scripts/build_dashboard.py --serve --port 8765

# 3) 仅基于 demo/vault/ 生成零本地隐私的纯演示页
python3 scripts/build_dashboard.py --demo-only --out dashboard/demo.html
```

### 3. 健康检查与周体检预检（`scripts/doctor.py` / `scripts/weekly-check.py`）

只读检查双仓软链、客户端接入状态以及 `AGENTS.md` / `inbox.md` / `playbooks/` / `ledger.md` 的阈值、项目路径有效性与待遗忘规则候选：

```bash
# 检查记忆库结构、双仓软链、Git 钩子与客户端配置
python3 scripts/doctor.py

# 仅在终端打印周体检预检报告（不发送系统通知，macOS / Linux 通用）
python3 scripts/weekly-check.py --dry-run
```

在 macOS 上省略 `--dry-run` 时会调用 `osascript` 发送一条本地桌面提醒，可配合 `scripts/launchd/local.omni-mem.weekly-check.plist.template` 每周自动执行。

---

## 目录结构（代码与数据分离）

### 1. 公开代码仓：`omni-mem/`（统一入口 `~/.local/share/omni-mem`）

```text
omni-mem/
├── .githooks/                       # 检查暂存区、提交说明和待推送历史
├── .github/workflows/ci.yml         # 持续集成测试工作流
├── .gitignore                       # 默认忽略密钥、telemetry/ 与本地缓存产物
├── LICENSE                          # MIT 开源许可证
├── README.md                        # 项目说明文档
├── templates/
│   └── vault/                       # 纯 Markdown 私有记忆库初始化骨架（bootstrap.py --init-vault 来源）
│       ├── .gitignore               # 私库默认忽略规则（排除 telemetry/ 与敏感文件）
│       ├── AGENTS.md                # 全局唯一入口模板（≤ 3 KB / ≤ 80 行）
│       ├── profile.md               # 个人画像、偏好（PREF-XX）与硬红线（SEC-01）模板
│       ├── ledger.md                # 活跃项目台账模板
│       ├── inbox.md                 # 情景收件箱模板
│       ├── playbooks/README.md      # 任务手册规范与新建模板
│       ├── weekly/.gitkeep          # 周体检提案目录
│       └── archive/                 # 冷库模板（changelog/、inbox-archive、ledger-archive、retired-rules）
├── skills/
│   └── omni-mem/
│       └── SKILL.md                 # 跨 5 大 Agent 的收工记账、周体检与归档操作 Skill
├── scripts/                         # Python 3.9+ 标准库脚本
│   ├── bootstrap.py                 # 初始化私有记忆库、建立双仓软链与接入五大客户端（支持 --dry-run / --uninstall）
│   ├── doctor.py                    # 只读健康检查（库结构、软链、钩子与客户端配置）
│   ├── secret-guard.py              # 敏感路径、常见凭据模式与单文件大小检查
│   ├── omni_mem_core.py             # 共享 SSOT 解析、阈值判定、血缘分析与遥测核心
│   ├── omni_mem_mcp.py              # 本地只读 stdio MCP 网关（omni-mem-mcp，6 个工具）
│   ├── build_dashboard.py           # 静态只读 HTML 看板构建与本地 loopback 实时服务
│   ├── weekly-check.py              # 周体检预检与 macOS 通知辅助脚本
│   ├── launchd/
│   │   └── local.omni-mem.weekly-check.plist.template
│   └── tests/                       # 单元测试套件
├── dashboard/
│   ├── template.html                # 4-Band 深石板灰看板模板
│   └── demo.html                    # 基于 demo/vault/ 预构建的离线演示看板
├── demo/
│   └── vault/                       # 30 天脱敏合成演示库（零真实个人隐私）
├── assets/readme/                   # README 手绘插画与技术图表（WebP）
└── docs/
    ├── architecture.md              # 完整架构设计与锁定契约（v2.1）
    ├── dashboard-concept.md         # 监控看板企划、视觉纪律与遥测观测边界
    ├── omni-mem-promo.mp4           # 58 秒项目概览宣传短片（1080p 有声）
    ├── omni-mem-promo-poster.png    # 宣传短片封面图
    ├── omni-mem-v2-architecture.png # 整体架构图
    └── omni-mem-v2-loops.png        # 三条运转闭环图
```

### 2. 私有记忆库：`omni-mem-vault/`（统一入口 `~/.omni-mem`）与本地缓存

```text
~/.omni-mem/                         # 纯 Markdown 记忆库（不含业务脚本，独立版本管理）
├── AGENTS.md                        # 唯一总入口（≤ 3 KB / ≤ 80 行）
├── profile.md                       # 个人画像、跨任务偏好（PREF-XX）与硬红线（SEC-01）
├── ledger.md                        # 活跃项目台账（不可变 project_key、路径、状态与下一步）
├── inbox.md                         # 情景收件箱（四信号写入门禁，INB-YYYYMMDD-NN）
├── playbooks/                       # 按需新建的任务手册
├── weekly/                          # 每周体检提案（weekly/YYYY-MM-DD.md）
├── archive/                         # 冷库（不自动加载：inbox-YYYY-MM、ledger-archive、retired-rules、changelog/）
└── telemetry/                       # 本地只读 MCP 追加的遥测事件流（gitignored）

~/.cache/omni-mem/
└── dashboard/
    └── index.html                   # 默认生成的本地私有静态看板（不进入代码仓或记忆库）
```

---

## 安全与隐私红线

<p align="center">
  <img src="assets/readme/13-sensitive-data.webp" width="560" alt="小黑把钥匙拦在记忆簿外，提醒你不要记录敏感信息。">
</p>

- **硬红线 `SEC-01`**：绝不读取或存储 `.env`、`.env.*`、API 密钥、令牌、密码或认证状态，也不得将其写入收件箱、提案、归档、遥测或备份；任何项目级规则都不能覆盖这条限制。[`scripts/omni_mem_core.py`](scripts/omni_mem_core.py) 在代码层同样拦截敏感文件名、密钥后缀及穿越敏感路径的软链接。
- **真实库务必私有**：请将日常使用的 `~/.omni-mem/` 保留在本地，切勿将包含真实路径、项目记录或个人偏好的记忆库提交到公开仓库。
- **本地产物默认隔离与忽略**：私有静态看板默认生成在 `~/.cache/omni-mem/dashboard/index.html`，不写入代码仓或私有记忆库；[`.gitignore`](.gitignore) 同时默认忽略 `telemetry/`（仅显式放行脱敏夹具 `demo/vault/telemetry/events-2026-12.jsonl`）、`/dashboard/index.html` 与 `/dashboard/snapshot.json`。已有库请确认这些本地产物未被 Git 跟踪；忽略规则不会移除已跟踪的文件。
- **本地敏感信息检查**：在代码仓或私有记忆库根目录运行 `python3 ~/.local/share/omni-mem/scripts/secret-guard.py --worktree` 检查工作区。确认没有其他自定义 Git 钩子后，可用 `git config --local core.hooksPath ~/.local/share/omni-mem/.githooks`（在代码仓内可直接用 `.githooks`）启用随附的钩子，分别检查暂存区、提交说明和待推送历史。

---

## 常见问题

**如何清理旧版 `launchd` 同步任务？** 在安装过任务的 Mac 上，以原用户身份在终端执行：

1. 卸载夜间任务：`launchctl bootout "gui/$(id -u)/local.omni-mem.sync-nightly"`。
2. 卸载登录任务：`launchctl bootout "gui/$(id -u)/local.omni-mem.sync-login"`。
3. 确认两项均已卸载或未加载后，执行 `rm -f ~/Library/LaunchAgents/local.omni-mem.sync-{nightly,login}.plist`。
4. 如曾设置收工绑定，可执行 `git -C ~/.omni-mem config --local --unset-all omni-mem.wrapUpRemote` 清除。

---

## 延伸阅读

- [架构设计与锁定契约（docs/architecture.md）](docs/architecture.md)：完整了解设计原则、五大客户端接入细节、锁定语法契约与 Phase 2 遥测边界。
- [监控看板企划文档（docs/dashboard-concept.md）](docs/dashboard-concept.md)：深入了解 4-Band 信息架构、双模式流向图、静默读取盲区以及 `missing != zero` 观测原则。

---

## 致谢 / Acknowledgements

感谢以下开源 Skill 的作者，让 omni-mem 的设计理念能够以更直观、有趣的方式呈现。

- **手绘插画** · [Ian Xiaohei Illustrations](https://github.com/helloianneo/ian-xiaohei-illustrations) by [Ian](https://github.com/helloianneo)<br>
  README 中的小黑系列插画，采用了 Ian 独特的手绘视觉风格。

- **技术图表** · [Diagram Design](https://github.com/cathrynlavery/diagram-design) by [Cathryn Lavery](https://github.com/cathrynlavery)<br>
  用于绘制架构对比图、工作流程图等技术图表。

- **项目宣传视频** · [Video Shotcraft](https://github.com/Vincentwei1021/video-shotcraft) by [Vincentwei1021](https://github.com/Vincentwei1021)<br>
  用于项目介绍短片的制作与音乐节拍同步。

感谢每一位愿意将自己的创作方法开源、分享给社区的作者。

---

## 许可证

本项目采用 [MIT License](LICENSE) 开源。
