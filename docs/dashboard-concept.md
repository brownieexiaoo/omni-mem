# omni-mem 监控看板企划文档

> 只读本地记忆透镜与代谢观测台：以极低认知负荷看清「记忆如何被各 Agent 调用、哪些规则在生效或衰减、收件箱是否顺畅蒸馏」，同时严守纯文本单一事实源底线。

---

## 一、企划定位与底线

- **只读本地透镜（Pure Read-Only Local Lens）**：看板只读取 `~/.omni-mem/`（或合成演示库）下的标准 Markdown 文件与 Phase 2 `omni-mem-mcp` 产出的只追加（append-only）JSONL 遥测流，不做常驻写库或隐式改写。
- **纯 Markdown 单一事实源，零数据库锁定**：所有正式规则、台账与收件箱仍以本地 Markdown 为唯一权威；看板与 `scripts/weekly-check.py` 共用同一份无依赖 SSOT 解析核心 `scripts/omni_mem_core.py`，任何生成的静态快照均可随时删除重建，不引入 SQLite 或外部服务强绑定。
- **安全红线与开源分仓隔离**：与 `AGENTS.md` / `SEC-01` 保持一致——解析器、MCP 网关与看板严禁读取、索引或展示 `.env`、`.env.*`、API 密钥、令牌、密码及任何认证状态。看板内置 `Demo Mode`（30 天隐私脱敏合成演示库）与 `Local Vault`（本地真实库）切换；**对外开源发布时，必须将框架、看板与合成演示库拆分为独立干净仓库，与私人真实库物理隔离，绝不混用同一 Git 历史**。

---

## 二、视觉语言与 UX 纪律

保留**低对比度深石板灰遥测美学（Low-Contrast Dark Slate Telemetry）**，并吸收 `token-monitor` 路线中克制、诚实的信息密度与交互纪律，把注意力留给异常信号而非装饰性图表：

- **深石板灰基底 + 细腻 `1px` 边框**：用低饱和深灰层级与 `1px` 细线划分信息区块，避免强反差卡片堆叠。
- **等宽对齐数字（Tabular Numerals）**：体量（KB）、条数、天数与日期统一使用 `tabular-nums`，保证纵向扫视整齐可比。
- **克制的彩色微条形图与解剖色带（Micro-Bars & Anatomy Ribbon）**：占比、阈值水位与衰减进度用窄幅微条形图和单行色带表达，不滥用大面积渐变或炫技动效。
- **常态静默、异常显影（Quiet When Healthy）**：处于健康区间时保持低噪冷静；仅在逼近压缩阈值、台账路径失效、规则进入 60–90 天软遗忘区间或收件箱出现重复「纠错」滞留时高亮提示。
- **`0.12` 退隐聚焦与静态幽灵空态**：流向图点选血缘路径时，无关节点与连线统一退隐至 `0.12` 透明度（dim alpha）；当遥测流缺失时呈现**静态、无闪烁（non-shimmer）的幽灵空态**并明确标注「无遥测数据」，杜绝骨架屏闪烁伪装加载中，严守 `missing != zero`。
- **统一右侧源码证据抽屉**：流向图节点/连线与下方列表共享同一只读右侧抽屉，点选即直达对应 Markdown 原文片段、规则 ID / `INB-` / `project_key` 血缘与遥测依据，不另起弹窗打断主视线。

---

## 三、4-Band 精简 MVP 布局与 v1 范围边界

v1 摒弃信息过载的多卡仪表盘堆砌，收敛为 **4-Band 精简纵向布局**（顶部内置 `Demo Mode` / `Local Vault` 数据源切换与快照时间）：

| Band | 模块定位 | 核心组件与数据呈现 |
| --- | --- | --- |
| **Band 1** | **Hero 记忆体量与覆盖全景** | **双主读数（Dual Readout）**：热路径总字节 + 活跃规则总数，并列展示 `omni-mem-mcp` 覆盖窗口内的显式读取与规则确认读数（无遥测时显示 `—`）；下方紧接**载体解剖色带（Carrier Anatomy Ribbon）**切分各 Markdown 载体占比，顶部配**覆盖范围徽章（Coverage Badge）**标明当前模式（Demo/Local）、已接入客户端与观测口径 |
| **Band 2** | **脉搏与健康阈值（Pulse & Health）** | 最近周体检日期、`scripts/weekly-check.py` 预检结论与待审提案数；四组硬阈值水位（`AGENTS.md` 3 KB / 80 行、`inbox.md` 15 条 / 6 KB、单本手册 12 KB / 30 条 / 10 条变更、`ledger.md` 12 项 / 45 天停滞）配**周节拍刻度标记（Weekly Pace Tick Marker）**对照周体检周期判断增速是否过快；并列展示 **60–90 天软遗忘倒计时（Decay Countdown）**（区分 `[常驻]` 豁免项） |
| **Band 3** | **双模式三列 SVG 贝塞尔流向图** | 原生 SVG 三次贝塞尔曲线绘制，顶部一键切换「调用流向」与「代谢流向」；支持**点击高亮完整上下游血缘**（非关联元素统一降至 `0.12` dim alpha）；遥测缺失时，「调用流向」展示**静态非闪烁幽灵空态**并提示接入 `omni-mem-mcp`，「代谢流向」基于纯 Markdown 血缘直接可用（详见第四节） |
| **Band 4** | **实时工作台 + 统一右侧详情抽屉** | 单一标签页工作台承载 **Entries（收件箱与变更流）**、**Rules（正式规则表）**、**Ledger（活跃与归档项目台账）**三视图，支持按 Agent、信号类型、命名空间与健康状态过滤；点击任意行或 Band 3 节点，均在**统一右侧详情抽屉**中展开只读源码证据、跨文件血缘与关联遥测记录 |

### v1 范围裁剪与诚实性约束

为防止看板走向「数字虚荣」或破坏纯文本只读底线，v1 明确执行以下裁剪与约束：

1. **砍掉 8 卡 KPI 快照条**：v1 不再堆砌 8 栏重复计数卡片；核心体量、覆盖范围与异常水位已由 Band 1 双主读数与 Band 2 阈值条完整承接。
2. **移除误导性的「蒸馏转化率 %」**：单条收件箱记录在周体检中往往同时触发台账更新、规则晋升与月度归档，三类去向存在语义重叠，强行折算单一转化率百分比必然失真；代谢视图改为展示各去向的真实独立计数与重复「纠错」滞留警示。
3. **暂缓可写审批抽屉（Defer Writable Approval Drawer）**：v1 保持 100% 只读定位，右侧抽屉只负责源文证据与血缘溯源；涉及修改 Markdown 的周体检审批抽屉延后至后续阶段，且未来落地时仍须严格遵守人工逐条确认与写入门禁。
4. **内置 `Demo Mode` / `Local Vault` 双模式切换**：开箱即可在 30 天合成演示库上体验完整 4-Band 交互与流向诊断，切回 Local Vault 即零成本观测本人真实 `~/.omni-mem/`。
5. **开源发布严格分仓**：对外开源时必须将通用框架、`omni_mem_core.py`、`omni-mem-mcp`、静态看板与合成演示库拆进独立干净仓库，彻底剥离个人私人记忆库与历史记录。

---

## 四、核心亮点——双模式三列流向图

Band 3 的三列 SVG 贝塞尔流向图是看板的视觉与诊断中枢，顶部提供一键切换：**模式 1「调用流向」**观察「谁通过 MCP 读了什么、确认了哪些规则」，**模式 2「代谢流向」**观察「经历如何经收件箱沉淀或退场」。

### 模式 1：调用流向（`Agent 客户端 → 记忆载体/手册 → 规则 ID / 活跃项目`）

- **三列结构**：
  - 左列：主力 Agent 客户端（Antigravity、Codex、Pi、omp、OpenCode 及其他接入 `omni-mem-mcp` 的客户端）。
  - 中列：记忆载体（`profile.md`、`ledger.md`、各本 `playbooks/*.md` 等可经 MCP 显式读取的文件）。
  - 右列：具体规则 ID（`SEC-XX` / `PREF-XX` / `<PREFIX>-XX`）与活跃项目（`project_key`）。
- **核心视觉与交互编码**：
  - **SVG 贝塞尔连线与衰减编码**：近期经 `omni-mem-mcp` 产生显式读取/确认的连线呈清晰实线；60–90 天未命中规则降暗并转为虚线提醒；`[常驻]` 规则保留稳定标识，不参与衰减。
  - **节点底部微条形图**：在载体与规则节点底部嵌入微条形图，编码各客户端的显式调用占比，直观发现「某客户端长期未读某本手册」。
  - **点击血缘高亮（`0.12` dim alpha）+ 证据抽屉**：点击任一节点或连线，高亮其完整上下游链路，其余非关联元素降至 `0.12` 透明度，同时在统一右侧详情抽屉中展开对应 Markdown 源文与遥测事件证据。
  - **静态非闪烁幽灵空态**：尚未接入 `omni-mem-mcp` 或 `telemetry/events-YYYY-MM.jsonl` 为空时，不伪造调用线也不播放 shimmer 动画，而是以静态幽灵拓扑说明「尚未采集到 MCP 遥测流」，严守 `missing != zero`。

### 模式 2：代谢流向（`触发信号 → inbox / weekly → 晋升 / 更新台账 / 归档 / 退居`）

- **三列结构**：
  - 左列：写入门禁四类触发信号（`纠错`、`新偏好`、`阶段推进`、`新断点`）。
  - 中列：缓冲与审阅节点（`inbox.md` 待蒸馏池、`weekly/YYYY-MM-DD.md` 周体检提案）。
  - 右列：四大去向（晋升至 `profile.md` / `playbooks/`、更新 `ledger.md`、月度归档至 `archive/inbox-YYYY-MM.md`、退居 `archive/retired-rules.md` 或 `archive/ledger-archive.md`）。
- **核心诊断能力**：
  - **纯 Markdown 立即可用**：无需等待遥测流，直接由 `omni_mem_core.py` 解析 `INB-` 编号、`weekly/` 提案表与 `archive/` 归档行生成真实血缘。
  - **重复「纠错」滞留显影**：同一项目或同类问题反复产生「纠错」信号却长期滞留在 `inbox.md` 未蒸馏时，连线与信号节点主动高亮，提示「经验尚未提炼成正式规则」。
  - **去向独立计数（替代失真转化率）**：由于一条收件箱记录可能同时更新台账、晋升正式规则并归档入冷库，代谢流向分别呈现各去向的真实独立计数与重叠流转路径，不强行汇总为单一「蒸馏转化率 %」。

---

## 五、关键架构洞察——静默读取盲区、MCP 观测边界与双轨制数据分层

### 1. 静默读取盲区与幸存者偏差（Survivorship Bias）

在 Phase 1 纯文本流程中，规则命中（`命中：规则 ID`）附带在 `inbox.md` 条目中——也就是**只有触发「纠错 / 新偏好 / 阶段推进 / 新断点」写入门禁时才会留下记录**。

这会带来明显的**静默读取盲区（Silent-Read Blind Spot）与幸存者偏差**：

- 一条写得足够好的规则，Agent 在开工时读取并严格遵守，整个任务顺利结束、无需触发写入门禁——结果这条最有效的规则在 `inbox.md` 中反而**零命中记录**。
- 相反，一条频繁伴随踩坑或边界不清的规则，因为经常触发「纠错」写进收件箱，在纯 `inbox.md` 统计下反而显得「活跃度极高」。

因此，Phase 1 的 `inbox.md` 命中统计只能反映「伴随增量事件出现的显性引用」，不能直接等同于真实读取与遵守频次。

### 2. 双轨制数据分层与诚实的 MCP 观测边界

为在不破坏纯文本底座、也不维护 5 套脆弱私有钩子的前提下缓解静默读取盲区，Phase 2 引入清晰的双轨分层：

- **真相层（Truth Layer — 纯 Markdown）**：`AGENTS.md`、`profile.md`、`ledger.md`、`playbooks/`、`inbox.md`、`weekly/`、`archive/`。面向人类与 Agent，直接阅读编辑、Git 托管、人审把关，是唯一事实源。
- **遥测层（Telemetry Layer — 只追加 JSONL）**：`telemetry/events-YYYY-MM.jsonl`（按月切分，append-only）。主要由本地只读 **`omni-mem-mcp` 统一网关**在响应工具调用时后台静默追加（各客户端原生钩子仅作可选补充），**纳入 `.gitignore` 且严禁被 `AGENTS.md` 加载**。

双轨制同时要求严格守住**观测边界与 `missing != zero` 诚实性**：

- **事件语义边界**：`session_start` 标记已覆盖会话起点；`read` 仅表示某会话通过 `omni-mem-mcp`（或可选钩子）显式读取了对应文件或检索结果，不推断单条规则被执行；`hit` 必须来自可观测的显式规则信号（`ack_rules` 显式确认、收工记账引用或可选钩子事件）。
- **明确盲区披露**：`omni-mem-mcp` 只追踪**显式 MCP 工具读取与显式规则确认**，**不追踪**客户端启动时自动注入的 `AGENTS.md`，也**不追踪**全程未调用任何 MCP 工具的**零读取会话（zero-read sessions）**（除非额外启用可选客户端钩子补发 `session_start`）。
- **指标口径与 `missing != zero`**：
  - **文件加载覆盖率** = `已覆盖会话中产生该文件 read 事件的会话数 / 可观测的已覆盖会话总数`。
  - **显式规则命中率** = `已覆盖会话中显式产出该规则 hit 事件的会话数 / 已加载该规则所在文件的已覆盖会话数`。
  - 当遥测文件不存在、某客户端未配置 MCP 或统计窗口无事件时，Hero 读数显示 `—`、Band 3 调用流向保持静态非闪烁幽灵空态，绝不把缺失折算成 `0%` 或「规则无人使用」，并在 Band 1 覆盖范围徽章中明确标出客户端与会话边界。

---

## 六、分期落地路线、共享 SSOT 核心与锁定契约摘要

### 分期落地路线（对齐 Phase 2 双支柱架构）

1. **共享 SSOT 解析核心（`scripts/omni_mem_core.py`）**
   - 零外部依赖的纯标准库 Python 解析器，统一实现 Markdown 骨架解析、规则 ID/热度提取、四组硬阈值水位判定、60–90 天衰减倒计时、`INB-` / `weekly/` / `archive/` 跨文件血缘解析与 `telemetry/events-YYYY-MM.jsonl` 聚合。
   - `scripts/weekly-check.py` 与静态看板数据构建器共同依赖此单一事实源，彻底杜绝预检脚本与看板指标口径分叉。
2. **Phase 2 支柱一：零依赖只读静态看板 + 30 天合成演示库（`demo/vault/`）**
   - 由 `omni_mem_core.py` 生成静态只读快照，驱动 4-Band 深石板灰静态页面，内置 `Demo Mode`（30 天合成隐私脱敏库）与 `Local Vault`（本地 `~/.omni-mem/`）一键切换。
   - 无需任何后端服务或数据库；未接入遥测时即可完整使用体量全景、周节拍阈值、衰减倒计时、代谢流向、三合一工作台与右侧源码证据抽屉，「调用流向」呈现诚实的静态幽灵空态。
3. **Phase 2 支柱二：本地只读 `omni-mem-mcp` 遥测流接入**
   - 五大主力客户端（Antigravity、Codex、Pi、omp、OpenCode）经原生本地 stdio MCP 接入同一个只读 `omni-mem-mcp`（5 个只读工具：`get_profile`、`get_ledger`、`list_playbooks`、`get_playbook`、`search_memory` + 可选 `ack_rules`）。
   - 工具调用自动向 `telemetry/events-YYYY-MM.jsonl` 追加结构化事件，点亮 Band 1 覆盖徽章、Band 3 调用流向 SVG 图与右侧抽屉中的遥测调用证据；未来本地混合检索（BM25 + 向量 + Rerank）直接无缝下沉至 `search_memory` 背后，看板与客户端零破坏升级。
4. **后续演进（v1 之外，暂缓与发布治理）**
   - **可视化周体检审批抽屉（暂缓）**：未来按需在右侧抽屉扩展 `weekly/YYYY-MM-DD.md` 对比审批流，仍严格受写入门禁与人工逐条批准约束，绝不静默改写正式画像或手册。
   - **开源分仓发布**：对外开源时将通用框架、`scripts/omni_mem_core.py`、`omni-mem-mcp`、静态看板与 `demo/vault/` 拆分至独立干净仓库，与私人记忆库彻底隔离。

### 锁定契约摘要（Schema Contract）

为让手工/脚本流程、`scripts/omni_mem_core.py`、`omni-mem-mcp` 与静态看板共享同一套结构约定，以下契约保持锁定：

| 维度 | 锁定契约 |
| --- | --- |
| **全局规则 ID 命名空间** | `SEC-XX`（`profile.md` 跨项目硬红线）、`PREF-XX`（`profile.md` 跨任务协作偏好）、`<PREFIX>-XX`（各 `playbooks/*.md` 按手册前缀划分，全局唯一） |
| **规则时间标记** | 统一精确到日：`[生效:YYYY-MM-DD \| 活跃:YYYY-MM-DD]`（`[常驻]` 规则免衰减但仍可保留生效/复核日期） |
| **`inbox.md` 条目格式** | 分配全局唯一条目 ID `INB-YYYYMMDD-NN` 并记录来源 `agent`；采用「首行单行主记录 + 可选缩进补充行」语法（单条总计 ≤ 5 行），关联 `project_key`、信号类型与命中规则 ID |
| **`ledger.md` 项目键** | 每行绑定不可变 `project_key`，展示名、路径或状态变更及迁入冷库时保持键名不变，确保跨文件血缘不断裂 |
| **`weekly/` 与 `archive/` 血缘模板** | `weekly/YYYY-MM-DD.md` 使用结构化提案表（待晋升 / 待压缩 / 待遗忘）携带 `INB-` 编号、规则 ID、`project_key` 与 `结论`；`archive/inbox-YYYY-MM.md` 保留原 `INB-` 主行并追加 `处理：YYYY-MM-DD <去向>`；`archive/ledger-archive.md` 与 `archive/retired-rules.md` 保留原 ID、项目键与流转日期 |
| **Phase 2 JSONL 遥测流** | 路径 `telemetry/events-YYYY-MM.jsonl`（gitignored，`AGENTS.md` 永不加载），主要由 `omni-mem-mcp` 追加（可选钩子补充）；每行一个 JSON 对象，字段：`event_id`、`ts`、`agent`、`session`、`project`、`event`（`session_start` \| `read` \| `hit` \| `write` \| `promote` \| `retire`）、`tool`（可选 MCP 工具名）、`file`、`rules`、`signal`、`inbox_id`。仅追踪显式工具读取与规则确认（不含自动注入 `AGENTS.md` 或零读取会话），严守 `missing != zero` |
