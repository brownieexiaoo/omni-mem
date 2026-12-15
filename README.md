# omni-mem

**目前仅支持 macOS** · Python 3.9+ · Git 2.28+

[本地快速上手](#local-setup) · [用自己的私有 Git 仓库同步多台 Mac](docs/multi-device-sync.md) · [在线看板](https://brownieexiaoo.github.io/omni-mem/dashboard/demo.html)

当你同时使用 **Antigravity、Codex、Pi、omp、OpenCode** 等多个 Coding Agent 时，最常见的问题是上下文割裂：换一个工具就要重新交代项目路径、当前进度、个人协作偏好和之前踩过的坑；而各家自带的原生记忆彼此不互通，还容易悄悄塞满上下文或写入低价值噪音。

**omni-mem** 是一套本地优先、基于标准 Markdown 的跨 Agent 个人记忆与工作底座：

- **纯标准 Markdown，零软件绑定**：不使用 Obsidian 双链或专有语法，也不依赖数据库或云服务；任意编辑器、终端和 Agent 都能直接读写。
- **同一台 Mac 上的 Agent 共用一份记忆**：所有主力 Agent 共用 `~/.omni-mem/AGENTS.md` 与同一个操作 Skill，项目文件与产出留在原目录，避免多套记忆打架。
- **多台 Mac 共享记忆**：用自己的私有 Git 仓库同步画像、台账、收件箱和手册。可手动同步，也可按需开启[收工自动同步](docs/multi-device-sync.md#wrap-up)，或设置登录时只拉取、每晚 23:00 兜底拉取并推送。[跟着指南接入第二台 Mac →](docs/multi-device-sync.md)
- **无需安装第三方 Python 包**：配套的周体检预检脚本、本地只读 stdio MCP 服务和静态观测看板全部基于 Python 3 标准库实现。
- **人工把关与软遗忘**：日常经写入门禁缓冲到收件箱；正式画像与手册的增删改必须由你逐条确认；长期未命中的规则移入冷库，绝不硬删。

---

## 演示与在线看板

https://github.com/user-attachments/assets/f269aa51-6c89-4716-829b-053b9b3d63e9

> 58 秒项目概览短片（1080p 有声）· [原片在公开仓库中](https://github.com/brownieexiaoo/omni-mem/blob/HEAD/docs/omni-mem-promo.mp4)，下方初始化命令会跳过这个大文件。

- **在线体验只读看板**：[https://brownieexiaoo.github.io/omni-mem/dashboard/demo.html](https://brownieexiaoo.github.io/omni-mem/dashboard/demo.html)（基于脱敏的 30 天合成库 [`demo/vault/`](demo/vault/) 构建，纯前端零后端请求）
- **离线本地打开**：仓库内置同一份单文件 HTML [`dashboard/demo.html`](dashboard/demo.html)（GitHub 文件页仅展示源码，克隆后可直接在本地浏览器打开）：

```bash
open dashboard/demo.html
```

看板采用 4-Band 只读布局，可直观查看热路径体量、四组硬阈值水位、60–90 天衰减倒计时、双模式三列流向图（调用流向 / 代谢流向）以及点击直达原文的只读源码抽屉。

---

## 换台 Mac，接着上次的进度做

在 MacBook 上用 Codex 记下项目断点，回到桌前换 Mac mini 用 OpenCode 继续。两台机器各自读取本地 Markdown，通过你控制的**独立私有 Git 仓库**交换更新。不启用同步也能完整使用本地记忆。

| 什么时候 | 做什么 |
| --- | --- |
| 不想手动配置 | [交给你的 Agent 一步步配置](docs/multi-device-sync.md#agent-setup)：建好空私仓后复制提示词，推送与自动同步前仍由你确认 |
| 首次搭建 | [从空私仓开始](docs/multi-device-sync.md#first-mac)，或[迁移已有记忆](docs/multi-device-sync.md#migrate) |
| 换机前 | 在当前 Mac 执行 `python3 ~/.omni-mem/scripts/sync-remote.py --repo ~/.omni-mem`，等推送成功 |
| 换机后 | [第一次接入](docs/multi-device-sync.md#second-mac)后，开工前执行 `python3 ~/.omni-mem/scripts/sync-remote.py --repo ~/.omni-mem --pull-only` |
| 明确收工时（可选） | [逐机启用收工自动同步](docs/multi-device-sync.md#wrap-up)：说「收工吧」后由 Agent 同步全部改动；日常编辑不触发，默认关闭 |
| 定时兜底（可选） | [逐机启用 macOS 定时任务](docs/multi-device-sync.md#automation)：登录时只拉取，每晚 23:00 兜底拉取、提交并推送（与收工开关互相独立） |

同步按 Git 提交进行，不是实时协同编辑。完整同步会纳入库内**全部已跟踪改动和未被忽略的新文件**；开启收工同步后，即使本次无新增记账也会同步积累的改动，若本次不想同步可直接说明跳过。只在你信任的私仓启用；项目代码、客户端设置和本地遥测留在各自的 Mac 上。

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

四类信号都没有时直接跳过，不写收件箱、不动台账；新增项目行前必须先询问你。若本机按[收工自动同步指南](docs/multi-device-sync.md#wrap-up)显式绑定了私有远端，明确说「收工吧」后 Agent 会在记账完毕（即使本次无新增记账）时执行一次完整同步，日常编辑不触发、默认关闭，用户要求本次不同步时跳过。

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

**目前仅支持 Mac。** 后台同步使用 macOS 的 `launchd`，桌面提醒使用 `osascript`。本地双副本同步验证环境为 macOS 27.2.1、Python 3.11.2、Git 2.52.0；尚未确定最低 macOS 版本。Linux 和 Windows 暂不支持。

<a id="agent-install"></a>

### 快捷方式：交给你的 Agent 安装

如果你已经在使用 Antigravity、Codex、Pi、omp 或 OpenCode，不必自己逐条敲命令，可以直接把下面这段提示词发给 Agent，让它一步步帮你完成本地安装与客户端接入：

> 请按 `https://github.com/brownieexiaoo/omni-mem` 的 README「快速上手」帮我在这台 Mac 完成 omni-mem 本地安装与接入：
> 1. 先检查本机 `python3`（≥ 3.9）、`git`（≥ 2.28）以及 `~/omni-mem`、`~/.omni-mem` 是否已存在；若已存在请先停止并汇报，不要覆盖已有内容。
> 2. 按「第一步」将公开模板干净导出到 `~/omni-mem`（不继承公开仓库历史与远端、跳过演示视频）并建立 `~/.omni-mem` 软链。
> 3. 检测本机已安装的客户端（Antigravity / Codex / Pi / omp / OpenCode），在改动任何已有全局 `AGENTS.md`、Skill 或可选 `omni-mem-mcp` 配置前，先备份原文件并列出变更清单，等我确认后再执行接入。
> 4. 完成后运行 `python3 ~/.omni-mem/scripts/weekly-check.py --dry-run` 验收，并引导我初始化 `profile.md` 和 `ledger.md`。
> **全程严禁读取或存储 `.env`、密钥、令牌或认证状态；本次仅做本地安装，暂不关联远端仓库，也不开启自动同步。**

本地装好后如需多台 Mac 同步，再接着用[交给 Agent 配置多设备同步](docs/multi-device-sync.md#agent-setup)；如果你更习惯手动执行，直接按下面三步操作。

<a id="local-setup"></a>

### 第一步：建立独立的本地记忆库

需要 Python 3.9+ 和 Git 2.28+，可用 `python3 --version` 与 `git --version` 检查。

**首次安装用下面的默认路径。** 如果你[已有本地记忆](docs/multi-device-sync.md#migrate)或[要接入另一台 Mac](docs/multi-device-sync.md#second-mac)，请走对应流程，避免新旧记忆混在一起。

在终端执行下面这段命令。它把公开模板下载到临时目录，只导出文件，不继承公开仓库的历史或远端，并跳过超过同步上限的演示视频。目标目录或软链已存在时会停止。

```bash
(
  set -e
  vault="$HOME/omni-mem"
  entry="$HOME/.omni-mem"
  if [ -e "$entry" ] || [ -L "$entry" ]; then
    echo "~/.omni-mem 已存在，请按迁移指南操作。"
    exit 1
  fi
  src=$(mktemp -d)
  git clone --depth 1 https://github.com/brownieexiaoo/omni-mem.git "$src"
  git -C "$src" archive -o "$src/template.tar" HEAD -- . ':(exclude)docs/omni-mem-promo.mp4'
  mkdir "$vault"
  tar -xf "$src/template.tar" -C "$vault"
  git -C "$vault" init -b main
  ln -s "$vault" "$entry"
)
```

成功后，`~/.omni-mem` 指向 `~/omni-mem`。在终端执行 `cd ~/.omni-mem`，后续相对路径均从这里开始。只用本地记忆就继续第二步；想同步到云端，请先[创建自己的空私仓并完成首推](docs/multi-device-sync.md#first-mac)。

> 环境变量 `OMNI_MEM_DIR` 仅用于覆盖脚本（周检、看板、MCP 和未传 `--repo` 的手动同步）默认的记忆库根目录；按第三步通过 `~/.omni-mem/...` 软链接入 Agent 时，仍需保留 `~/.omni-mem` 软链（或改将第三步软链直接指向你的自定义目录）。此外，`OMNI_MEM_DIR` 不改变 `ledger.md` 相对路径默认的 `~/my-docs/` 基准（建议直接在台账中写 `~/...` 或绝对路径）。

<a id="profile"></a>

### 第二步：初始化 `profile.md` 与 `ledger.md`

1. 编辑 [`profile.md`](profile.md)：按需填写「基本信息」中的角色、协作方式、语言与时区；跨任务协作偏好（`PREF-XX`）可从空起步，后续经周体检逐步沉淀；保留跨项目硬红线 `SEC-01`。
2. 编辑 [`ledger.md`](ledger.md)：登记你当前活跃的项目路径、项目内入口、当前状态与下一步。
   - **路径规则**：本地路径可直接写 `~/...` 或绝对路径；如果填写相对路径，脚本与约定会默认以 `~/my-docs/` 为基准解析（即使设置了 `OMNI_MEM_DIR` 亦如此）。
   - **不可变项目键**：第一列「项目名」是 `inbox.md`、归档和遥测引用的唯一 `project_key`，建档后不要改名（如需展示别名，写在「当前状态」列）。

<a id="clients"></a>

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

以下能力全部基于 Python 3.9+ 标准库（macOS），不影响纯 Markdown 底座的独立运行。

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

省略 `--dry-run` 时会调用 macOS `osascript` 发送一条本地桌面提醒，方便搭配 `launchd` 每周执行。

---

## 仓库目录结构

```text
.
├── .githooks/                       # 检查暂存区、提交说明和待推送历史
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
├── scripts/                         # Python 3 标准库脚本
│   ├── sync-remote.py               # 私有 Git 仓库拉取、提交与推送
│   ├── secret-guard.py              # 敏感路径、常见凭据模式与单文件大小检查
│   ├── install-sync.py              # 安装与卸载 macOS 登录和夜间同步任务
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
    ├── multi-device-sync.md         # 首台建仓、旧库迁移、第二台接入与自动同步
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
- **本地产物默认忽略**：[`.gitignore`](.gitignore) 已默认忽略 `telemetry/`（仅显式放行脱敏夹具 `demo/vault/telemetry/events-2026-12.jsonl`）、`/dashboard/index.html` 与 `/dashboard/snapshot.json`，避免本地遥测日志和含真实数据的私有看板意外入库；接入已有私仓或启用自动同步前，请按[多 Mac 同步指南](docs/multi-device-sync.md#migrate)确认规则生效且本地产物未被追踪。

---

## 延伸阅读

- [多 Mac 私有 Git 同步指南](docs/multi-device-sync.md)：从首次推送、[收工自动同步](docs/multi-device-sync.md#wrap-up)到定时任务、冲突恢复与停用。
- [架构设计与锁定契约（docs/architecture.md）](docs/architecture.md)：完整了解设计原则、五大客户端接入细节、锁定语法契约与 Phase 2 遥测边界。
- [监控看板企划文档（docs/dashboard-concept.md）](docs/dashboard-concept.md)：深入了解 4-Band 信息架构、双模式流向图、静默读取盲区以及 `missing != zero` 观测原则。

---

## 许可证

本项目采用 [MIT License](LICENSE) 开源。
