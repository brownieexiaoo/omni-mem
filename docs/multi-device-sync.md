# 用私有 Git 仓库在多台 Mac 之间同步记忆

每台 Mac 都保留完整的本地记忆库。下面以 GitHub 为例：第一台 Mac 把记忆推到你自己的私仓，其他 Mac 从同一仓库拉取。**不需要自建服务器，也不需要把真实记忆交给公开项目。**

| 你的情况 | 从这里开始 |
| --- | --- |
| 不想手动敲命令 | [交给你的 Agent 一步步配置](#agent-setup) |
| 第一次安装 | [准备空私仓和第一台 Mac](#first-mac) |
| 已有本地记忆或独立私仓 | [保留原库，迁移或直接接入](#migrate) |
| 私仓已有记忆，想接入另一台 Mac | [克隆私仓并验证双向同步](#second-mac) |
| 已能手动同步 | [启用收工自动同步](#wrap-up) · [安装定时任务](#automation) · [排障与停用](#recover) |

<a id="agent-setup"></a>

## 快捷方式：交给你的 Agent 一步步配置

不想自己逐条敲命令，可以直接让已接入本机的 Coding Agent 按本指南协助配置。人机分工如下：

- **你来做**：在 [GitHub 新建仓库](https://github.com/new)创建一个空的 **Private** 仓库（不要 Fork 公开模板、不要勾选 README / `.gitignore` / License），确认本机 SSH 已能免交互连通 GitHub（如 `ssh -T git@github.com`），并在**首次推送、开启收工自动同步或安装定时任务前**做人工确认。
- **Agent 来做**：检查本机环境与是否已有旧记忆、关联私仓、配置提交身份与 `.githooks`、核对 `.gitignore` 并运行敏感信息守卫与 `--dry-run` 预演；待你确认后再执行首次推送与可选的自动同步配置。

把下面对应场景的提示词发给 Agent 即可（先将整段 `git@github.com:YOUR-ACCOUNT/omni-mem-vault.git` 换成你自己的私有仓库 SSH 地址，**不要在对话中粘贴令牌、密码或私钥**）：

**第一台 Mac（首次搭建）**

> 请按 `docs/multi-device-sync.md` 帮我在这台 Mac 配置 omni-mem 多设备同步。我的私有仓库 SSH 地址是 `git@github.com:YOUR-ACCOUNT/omni-mem-vault.git`（我已在 GitHub 网页确认为空的 Private 仓库，且本机 SSH 已连通）。请先检查环境、本机是否已有本地记忆库（若已有旧记忆，请按已有库迁移流程处理，不要直接覆盖），完成远端关联、提交身份、`.githooks`、`.gitignore` 核对、`secret-guard.py` 扫描和 `--dry-run` 预演。**在执行首次推送、开启收工自动同步（`omni-mem.wrapUpRemote`）或安装 `launchd` 定时任务前，请先向我汇报检查结果并等待我的明确确认。**

**第二台 Mac（接入已有私仓）**

> 请按 `docs/multi-device-sync.md` 帮我把这台 Mac 接入我的 omni-mem 私有仓库 `git@github.com:YOUR-ACCOUNT/omni-mem-vault.git`（我已确认为 Private 仓库，且本机 SSH 已连通）。请先检查本机是否已有本地记忆（若已有旧记忆，请按第二台 Mac 的合并接入流程独立克隆并引导我审核合并，切勿用空模板覆盖私仓），完成后帮我核对远端地址、启用 `.githooks`、接入本机 Agent 并做预检与 `--pull-only` 验证。**在执行任何推送、开启收工自动同步（`omni-mem.wrapUpRemote`）或安装 `launchd` 定时任务前，请先汇报检查结果并等待我的明确确认。**

<a id="per-device"></a>

## 每台 Mac 都要准备

目前只支持 **macOS**。在终端运行 `sw_vers -productVersion`、`git --version` 和 `python3 --version`。本指南用 Git 2.28+、Python 3.9+，不需要安装 Python 包。最低 macOS 版本尚未验证。

同步脚本不会在终端询问密码。请在每台 Mac 上按 [GitHub 的 SSH 连接指引](https://docs.github.com/zh/authentication/connecting-to-github-with-ssh)完成授权，再按[官方步骤测试连接](https://docs.github.com/zh/authentication/connecting-to-github-with-ssh/testing-your-ssh-connection)：

```bash
ssh -T git@github.com
```

首次连接先核对主机指纹。看到自己的 GitHub 用户名和 `successfully authenticated` 即表示连接成功（此命令正常也会返回退出码 1）。只在本机操作，不要把密钥、令牌或认证输出写进记忆库。

<a id="first-mac"></a>

## 第一台 Mac：从空仓库开始

### 1. 创建空私仓，准备本地模板

1. 打开 [GitHub 新建仓库](https://github.com/new)，选择自己的账号，仓库名填 `omni-mem-vault`，可见性选 **Private**。不要 Fork 公开仓库。
2. **不要**添加 README、.gitignore 或许可文件。点 **Create repository**，确认仓库名旁显示 **Private**，在 Quick setup 里选 **SSH** 并复制地址。详见 [GitHub 建仓说明](https://docs.github.com/zh/repositories/creating-and-managing-repositories/creating-a-new-repository)。
3. 如果还没有本地库，按 [README 第一步](../README.md#local-setup) 导出模板。已做过这一步就直接继续。

<a id="connect"></a>

### 2. 关联自己的私仓

先执行 `cd ~/.omni-mem && git remote`，正常应**没有输出**。如果已有远端，先停下，按[已有库流程](#migrate)判断。将下面的 `YOUR-ACCOUNT` 换成自己的账号；若仓库名不同，直接用刚才复制的 SSH 地址。

```bash
git remote add origin git@github.com:YOUR-ACCOUNT/omni-mem-vault.git
```

<a id="per-mac"></a>

### 3. 设置提交身份，启用本机钩子

在记忆库根目录执行，每台 Mac 都要做一次。如果已经设置 Git 提交身份，可跳过前两行，否则请把示例姓名和邮箱换成自己的提交署名。

```bash
git config --local user.name "Your Name"
git config --local user.email "you@example.com"
git config --get core.hooksPath
```

最后一行没有输出或输出 `.githooks` 即可继续。若指向其他目录，或 `.git/hooks/` 中已装有自定义钩子，先人工整合，避免覆盖原有行为。

```bash
git config --local core.hooksPath .githooks
ls -l .githooks/pre-commit .githooks/commit-msg .githooks/pre-push
```

三行权限都应带 `x`。若缺少，确认文件来自可信模板后运行 `chmod +x .githooks/pre-commit .githooks/commit-msg .githooks/pre-push`。这三个钩子分别检查暂存区、提交说明和待推送的历史。推送新分支时会检查从分支顶端可达的全部提交，即使本机还留有旧远端的记录。

### 4. 核对目的地和内容，再首次推送

Git 提交会记录署名和邮箱，默认同步说明还包含主机名。完整同步会自动执行 `git add -A`：已跟踪文件的修改、删除和所有未被忽略的新文件都会提交。先确认记忆库内没有不应上传的内容。**脚本无法判断远端是不是 Private。** 在 GitHub 网页确认可见性。下面两条地址查询应各输出一行，分支为 `main`，且唯一的推送地址必须与拉取地址及刚复制的私仓 SSH 地址完全一致。若推送地址有多行，或与拉取地址不一致，脚本都会拒绝同步；先核实并修正远端配置，不要改用手动推送绕过检查。不要分享终端输出。

```bash
git remote get-url origin
git remote get-url --push --all origin
git branch --show-current
git ls-files --cached --others --exclude-standard
```

确认清单后执行检查和预演。任一步报错都先[排查](#recover)，不要继续推送。

```bash
python3 scripts/secret-guard.py --worktree &&
python3 scripts/sync-remote.py --repo . --dry-run
```

空私仓应提示远端分支尚不存在，并计划提交、推送。如果显示 `remote not configured`，回到第 2 步。预演会查询远端、创建本地锁并写日志，但不会提交、变基或推送。

```bash
python3 scripts/sync-remote.py --repo .
```

看到 `sync complete; pushed local commits` 后刷新 GitHub，确认 **Private**、分支 `main` 和模板文件都在。新用户接着按 [README 第二、三步](../README.md#profile)填写画像、台账并接入 Agent。再运行一次上面的同步命令，第二台 Mac 就能拿到你的实际记忆。

<a id="migrate"></a>

## 已有记忆：先判断是否需要迁移

**已经是独立私仓**：如果当前分支是 `main`、`origin` 已指向自己的私仓，且有 `scripts/sync-remote.py`、`scripts/secret-guard.py`、`scripts/install-sync.py` 和 `.githooks/`，不必重新初始化。在该库根目录先确认 `.gitignore` 对 `telemetry/`、`dashboard/index.html`、`dashboard/snapshot.json` 生效，且这些本地产物未被追踪（脱敏合成夹具 `demo/vault/telemetry/events-2026-12.jsonl` 为例外，可保留追踪）：

```bash
git check-ignore --no-index telemetry/ dashboard/index.html dashboard/snapshot.json
git ls-files --cached --others --exclude-standard -- telemetry/ dashboard/index.html dashboard/snapshot.json
```

第一条应列出全部 3 个路径，第二条应没有输出。否则先停止同步：

- 若忽略规则不完整，按[模板](../.gitignore)忽略整个 `telemetry/` 目录，而不只是某个月的日志，并补齐看板规则。第二条命令同时列出已跟踪文件和未被忽略的新文件。
- 补齐规则后重新检查。对仍被追踪的本地产物，确认本地有副本后用 `git rm --cached -- 文件路径` 逐个取消跟踪并提交。旧提交仍保留内容；若不应上传这些历史，请按下方流程另建干净快照。

确认无误后从[第 3 步](#per-mac)继续。若之前有提交，先用 `python3 scripts/secret-guard.py --all-history` 检查当前分支的可达历史；预演时已有远端分支是正常现象。

**只有本地文件、沿用公开历史，或想换成新版模板**：把旧库完整留在本机，另建干净快照。新库不继承旧提交，旧历史仍可在原库查阅。

1. 暂停旧库的定时任务和 Agent 写入，记下原目录和软链目标。按[第 1 步](#first-mac)新建空私仓。
2. 按 [README 第一步](../README.md#local-setup)导出到两个**未占用**的路径：把命令中的 `vault` 改为 `"$HOME/omni-mem-new"`，`entry` 改为 `"$HOME/.omni-mem-new"`。保留原入口不动。
3. 只手动合入已审核的画像、台账、收件箱、手册、周报和归档。自定义入口逐条合并，不要整目录拷贝旧库、旧 `.git`、配置、私有看板或遥测。检查 `.gitignore`、脚本与钩子仍来自新模板。
4. 从[第 2 步](#connect)继续，把这一步的 `cd ~/.omni-mem` 改为 `cd ~/omni-mem-new`。切换前同步命令始终显式传 `--repo .`，避免误操作旧库。
5. 在网页确认首推正确后，把旧的 `~/.omni-mem` 入口移至未占用的备份位置（若是实体目录，保留整个原目录），再将 `~/.omni-mem-new` 重命名为 `~/.omni-mem`。若曾设置 `OMNI_MEM_DIR`，取消或更新为新路径（含当前终端、shell 持久化配置与各客户端/MCP 配置），并检查各客户端指向新库。重装自动任务前，先运行 `--dry-run` 核对解析路径已指向新库。若切换失败，先停用新库任务，再恢复旧入口。

<a id="second-mac"></a>

## 第二台 Mac：只克隆自己的私仓

完成[每台 Mac 的准备](#per-device)后，按本机是否已有本地记忆分流：

### 本机尚无本地记忆（全新接入）

确认 `~/omni-mem` 和 `~/.omni-mem` 都没有被占用（包括失效软链）。替换 `YOUR-ACCOUNT` 后执行：

```bash
test ! -e ~/.omni-mem && test ! -L ~/.omni-mem &&
git clone --branch main git@github.com:YOUR-ACCOUNT/omni-mem-vault.git ~/omni-mem &&
ln -s ~/omni-mem ~/.omni-mem &&
cd ~/omni-mem
```

确认克隆成功后，核对 `origin` 的拉取与唯一推送地址完全一致并指向自己的私仓，检查仓库中的脚本与钩子可信，再执行[第 3 步：身份与钩子](#per-mac)。按 [README 第三步](../README.md#clients)接入本机 Agent，不需要重新填写画像和台账，然后执行预检与拉取：

```bash
unset OMNI_MEM_DIR
python3 ~/.omni-mem/scripts/weekly-check.py --dry-run
python3 ~/.omni-mem/scripts/sync-remote.py --repo ~/.omni-mem --pull-only
```

### 本机已存在本地记忆（合并接入）

保留原库与旧 `~/.omni-mem` 入口不动，暂停旧库的定时任务和 Agent 写入，**切勿用空模板覆盖私仓**：

1. **独立目录克隆**：将私仓克隆到未占用的新目录（替换 `YOUR-ACCOUNT`）：
   ```bash
   git clone --branch main git@github.com:YOUR-ACCOUNT/omni-mem-vault.git ~/omni-mem-sync &&
   cd ~/omni-mem-sync
   ```
2. **核对私仓目标与钩子**：用 `git remote get-url origin` 和 `git remote get-url --push --all origin` 确认拉取与唯一推送地址完全一致并指向自己的私仓（网页确认为 Private）；确认脚本与钩子可信后，执行[第 3 步：身份与钩子](#per-mac)。
3. **审核合并**：手动审核旧库中的画像、台账、收件箱、手册、周报和归档并合入 `~/omni-mem-sync`，不要拷贝旧 `.git`、凭据、本地配置、私有看板或 `telemetry/`。按[忽略规则检查](#migrate)确认本地产物未被追踪，再在该目录运行 `python3 scripts/secret-guard.py --worktree` 与 `python3 scripts/sync-remote.py --repo . --dry-run` / `python3 scripts/sync-remote.py --repo .`。
4. **切换入口**：确认远端同步成功后，将旧的 `~/.omni-mem` 移至未占用的备份位置，保留原来的实体目录，用 `ln -s ~/omni-mem-sync ~/.omni-mem` 将入口指向新库。此后请保留 `~/omni-mem-sync`。若设置过 `OMNI_MEM_DIR`，取消或更新持久化设置与客户端配置。下面的第一条命令会清除当前终端的旧路径，确保体检和同步都使用新入口。按 [README 第三步](../README.md#clients)核对本机 Agent 指向新入口，再运行：
   ```bash
   unset OMNI_MEM_DIR
   python3 ~/.omni-mem/scripts/weekly-check.py --dry-run
   python3 ~/.omni-mem/scripts/sync-remote.py --repo ~/.omni-mem --pull-only
   ```

**双向验收**：在首台 Mac 的记忆库根目录新建一个只含 `hello` 的 `sync-check.txt`，执行下方完整同步。第二台只拉取，确认看到该文件；删除这个测试文件并完整同步。首台再只拉取，文件应该消失。这样不用往正式记忆里写测试条目。

## 日常手动同步

下面是四种独立用法，按需要选一条。换机前先在旧机完整同步，成功后再在新机只拉取；尽量不要同时编辑同一份记忆。下面命令均显式传入 `--repo ~/.omni-mem`，避免受 `OMNI_MEM_DIR` 影响；若未传 `--repo` 且设置过 `OMNI_MEM_DIR`，该变量会覆盖默认根目录，目录不可用时同步会停止。

```bash
# 完整同步：守卫扫描 -> 拉取并 rebase -> 提交本地改动（无改动不建空提交）-> 推送
python3 ~/.omni-mem/scripts/sync-remote.py --repo ~/.omni-mem

# 自定义本次提交说明
python3 ~/.omni-mem/scripts/sync-remote.py --repo ~/.omni-mem -m "chore(sync): update ledger"

# 仅拉取远端更新，不提交也不推送本地未收尾改动
python3 ~/.omni-mem/scripts/sync-remote.py --repo ~/.omni-mem --pull-only

# 仅预演同步计划，不修改 Git 状态
python3 ~/.omni-mem/scripts/sync-remote.py --repo ~/.omni-mem --dry-run
```

---

<a id="wrap-up"></a>

## 启用收工自动同步（可选）

每台 Mac **默认关闭**。启用后，已接入新版 `AGENTS.md` 与 `omni-mem` Skill 的 Agent 会在你明确说「收工吧」并完成记账流程后，自动执行一次完整同步（`sync-remote.py --repo ~/.omni-mem`）。

- **触发边界**：日常编辑和普通对话不触发，**非实时同步**；即使本次没有新增记账，也会同步库内此前积累的未提交改动（完整同步执行 `git add -A`，包含全部已跟踪改动和未被忽略的新文件）。如果你明确说明本次不同步（如「收工吧，今天先不推」），Agent 会直接跳过。
- **与定时任务互相独立**：下文的登录只拉取与每晚 23:00 兜底是独立可选的 `launchd` 任务，安装、卸载 `launchd` 任务与收工自动同步开关互不影响。

### 前置条件

在绑定前，请先在这台 Mac 上逐项确认：

1. 已能成功执行手动同步（`python3 ~/.omni-mem/scripts/sync-remote.py --repo ~/.omni-mem`）。
2. 已在 GitHub 网页确认远端仓库为 **Private**（**禁止**绑定公开模板仓库或任何公共 fork）。
3. 已按[第 3 步](#per-mac)启用本机 `.githooks` 钩子。
4. 已按[忽略规则检查](#migrate)确认 `.gitignore` 对 `telemetry/`、`dashboard/index.html`、`dashboard/snapshot.json` 生效且本地产物未被追踪。
5. **旧库升级提示**：若本机使用较早版本的记忆库，请对照公开模板手工合并新版 `AGENTS.md` 中的收工同步说明及 `skills/omni-mem/SKILL.md` 对应步骤，**不要整文件覆盖**，避免覆盖个人规则与定制内容。

### 1. 启用（显式绑定私仓地址）

先核对 `origin` 的拉取与唯一推送地址完全一致、无内嵌凭据，且指向你自己的私仓 SSH 地址：

```bash
git -C ~/.omni-mem remote get-url --all origin
git -C ~/.omni-mem remote get-url --push --all origin
```

确认两条命令各输出一行、地址完全相同后，将该无凭据 SSH 地址显式绑定到本机仓库配置（替换 `YOUR-ACCOUNT` 和实际仓库名）：

```bash
git -C ~/.omni-mem config --local omni-mem.wrapUpRemote git@github.com:YOUR-ACCOUNT/omni-mem-vault.git
```

绑定地址必须与唯一的 `origin` 拉取及推送地址**完全相同**，不要填写含令牌/密码的 URL，也禁止指向公开模板或公共 fork；若不匹配，Agent 会拒绝自动同步。若使用 `~/.ssh/config` 自定义 Host 别名（支持连字符与下划线），请写为 `git@<alias>:...` 或 `ssh://<alias>/...`，不要省略 SCP 写法中的 `user@`。

### 2. 收工验收

1. 核对本机配置只返回一行，且与上面的 `origin` 拉取/推送地址逐字一致：
   ```bash
   git -C ~/.omni-mem config --local --get-all omni-mem.wrapUpRemote
   ```
2. 在已接入新版入口和 Skill 的 Agent 中明确说「收工吧」，确认记账结束（或无新增记账）后自动执行完整同步，并可用 `tail -n 10 ~/Library/Logs/omni-mem-sync.log` 或刷新私仓确认改动已推送（无改动时不会新建空提交）。
3. 如需验证跳过行为，可说「收工吧，本次不同步」，确认 Agent 不执行同步。

### 3. 更换私仓地址

先暂停自动任务，在网页确认新仓为 **Private**。更换 `origin` 后，旧绑定会阻止收工同步。以下命令只适用于已确认的目标，替换示例账号和仓库名后分步执行：

```bash
# 1) 更新 origin 并确认新仓为 Private、拉取与唯一推送地址一致且预演通过
git -C ~/.omni-mem remote set-url origin git@github.com:YOUR-ACCOUNT/NEW-VAULT.git
git -C ~/.omni-mem remote get-url --all origin
git -C ~/.omni-mem remote get-url --push --all origin
python3 ~/.omni-mem/scripts/sync-remote.py --repo ~/.omni-mem --dry-run
```

两条地址查询各输出一行且一致、预演通过后，再更新绑定并按需恢复定时任务：

```bash
git -C ~/.omni-mem config --local --replace-all omni-mem.wrapUpRemote git@github.com:YOUR-ACCOUNT/NEW-VAULT.git
```

### 4. 停用收工自动同步

在要关闭该功能的 Mac 上执行：

```bash
git -C ~/.omni-mem config --local --unset-all omni-mem.wrapUpRemote
```

停用后，说「收工吧」不再自动触发同步；仍可手动同步，且**不影响**已安装的 `launchd` 登录/23:00 定时任务。

---

<a id="automation"></a>

## 启用 macOS 自动同步（`launchd`）

登录只拉取与每晚 23:00 兜底是独立可选的 `launchd` 定时任务，可单独启用，也可与[收工自动同步](#wrap-up)配合使用，两者开关与卸载互不影响。

在每台 Mac 手动同步成功、确认只有可信人员能写入私仓，并按[忽略规则检查](#migrate)确认 `.gitignore` 对 `telemetry/`、`dashboard/index.html`、`dashboard/snapshot.json` 生效且本地产物未被追踪（保留 `demo/vault/telemetry/events-2026-12.jsonl` 夹具例外）后，再从登录桌面的终端执行。远端更新会带来脚本和钩子，后续会在本机运行。不要用 `sudo`。

```bash
cd ~/.omni-mem && python3 scripts/install-sync.py --dry-run
```

核对预览中的仓库路径和 Python 路径（迁移或设置过 `OMNI_MEM_DIR` 时务必确认路径指向目标库）。确认无误后安装，**加载时立即触发一次只拉取**：

```bash
python3 ~/.omni-mem/scripts/install-sync.py
launchctl list | grep local.omni-mem.sync
tail -n 10 ~/Library/Logs/omni-mem-sync.log
```

应看到以下两项任务。如果安装中途失败，安装器会回滚本次新增的任务和配置；若提示卸载失败、查询后台任务失败或存在归属不明的同名任务，安装器会停止。如果回滚时卸载失败，夜间任务可能仍在运行，请保留对应的 plist 以便重试卸载。先用 `launchctl list | grep local.omni-mem.sync` 与 `~/Library/LaunchAgents/` 下的对应 `.plist` 人工核对归属，再按[停用说明](#stop)处理。等首次拉取完成后，日志应出现 `pull-only complete`。

| 任务标识 | 触发时机 | 行为说明 |
| --- | --- | --- |
| `local.omni-mem.sync-login` | 登录桌面时 | 执行 `sync-remote.py --pull-only --notify-on-error`，只拉不推，出错时弹 macOS 通知 |
| `local.omni-mem.sync-nightly` | 每晚 `23:00` | 执行 `sync-remote.py --auto`，需要用户处于登录状态；无改动不建空提交；仅失败、冲突或守卫拦截时弹窗 |

安装生成的 `.plist` 会固定写入：

- **当前执行安装脚本的 Python 解释器绝对路径**
- **解析后的真实记忆库绝对路径**
- **统一日志路径**：`~/Library/Logs/omni-mem-sync.log`

> 移动或迁移库之前先在原路径[卸载任务](#stop)，切换完成并更新 `OMNI_MEM_DIR` 后，先用 `--dry-run` 核对路径再重新安装。同名任务属于其他库或归属不明时安装器会停止，需先人工核对。仅 Python 路径变化时，直接用新的解释器重新安装。

---

## 重要边界与风险说明

- **`git add -A` 的范围**：完整同步检测到改动时会执行 `git add -A`，将记忆库目录内所有已修改、已删除以及**未被 `.gitignore` 忽略的新文件**一并暂存提交。`.gitignore` 不会让已跟踪文件自动停止同步。请保持 `.gitignore` 完整（默认忽略 `telemetry/`、`/dashboard/index.html`、`/dashboard/snapshot.json`），不要在 `~/omni-mem` 目录中随手存放无关文件、临时导出或凭据。
- **`5 MiB` 单文件体积上限**：`secret-guard.py` 与 `.githooks` 默认拦截超过 `5 MiB` 的单文件，防止视频、压缩包或大体积二进制文件进入 Git 历史。
- **`--dry-run` 会联网、加锁并写日志**：`--dry-run` 不会修改本地分支、暂存区、提交历史或远端仓库，但**仍会联网**调用 `git ls-remote` 探测远端分支、**仍会获取** `.git/omni-mem-sync.lock` 互斥锁（若已有同步在运行会立即退出），且**仍会向 `~/Library/Logs/omni-mem-sync.log` 追加 `[dry-run]` 日志**。
- **隐私与云端托管风险**：私有仓库仍托管在第三方云端 Git 服务上。`secret-guard.py` 与 `.githooks` 仅提供本地规则与模式守卫（拦截 `.env`、私钥后缀、常见 Token/私钥块及指向敏感目标的软链），无法 100% 识别所有自定义敏感文本。请始终遵守硬红线 `SEC-01`，绝不将密钥、令牌、密码或认证状态写入记忆库，也切勿误将私有仓库改为 Public。
- **跨机项目路径差异**：`ledger.md` 中的相对路径默认以 `~/my-docs/` 为基准（也可直接写 `~/...` 或绝对路径）。Git 只同步台账，不会克隆台账里的项目。尽量让两台 Mac 使用相同的相对目录结构。副机未克隆全部主力机项目时，`weekly-check.py` 提示部分路径缺失属正常现象，**切勿据此在副机误删或归档主力机台账中的活跃项目**。

---

<a id="recover"></a>

## 并发、冲突恢复、排障与停用

### 并发与安全保护

- **单实例互斥锁**：通过 `.git/omni-mem-sync.lock` 防止**同一工作副本**的手动同步与 `launchd` 任务并发写入（锁冲突退出码 `6`）。
- **绝不强推**：脚本永不使用 `--force`；若检测到未完成的 merge/rebase/cherry-pick、非 `main` 分支、同一文件存在半暂存改动，或本地未推送历史包含合并提交且与远端分叉，会直接中止等待人工处理。

### 同步冲突恢复步骤

只拉取时也会先检查工作区，避免把敏感改动存入 Git 临时记录。需要变基时脚本执行 `git rebase --autostash`；遇到冲突会尝试自动 `git rebase --abort` 并停止（退出码 `3`），本地改动保留在工作区或 `git stash list` 中。恢复步骤：

1. 进入 `~/.omni-mem`，运行 `git status` 与 `git stash list`，区分三种情况：
   - **变基已完成，但 `autostash` 回放产生冲突**（`git status` 显示未合并冲突标记，且 `git stash list` 保留了一条 autostash）：直接打开冲突文件手工解决并 `git add`（**不要再运行 `git pull --rebase`**）；确认 autostash 的修改已包含在解决结果中后，再按需清理 stash，切勿盲目再次 `git stash pop`。
   - **本地未推送历史含合并提交且与远端分叉**：脚本不会自动变基，也**不要**运行普通的 `git pull --rebase` 或 `git rebase`。确认工作区干净后，执行 `git fetch origin main` 与 `git merge origin/main` 手工合并；如有冲突，解决并 `git add` 后完成合并提交。
   - **线性历史变基已自动中止**（`git status` 无未合并冲突标记，且本地未推送提交不含合并提交）：确认本地未提交改动无误后，先妥善保存并提交本地改动，在干净工作区执行 `git pull --rebase origin main`，手工合并后用 `git add 文件名` 和 `git rebase --continue` 继续，或用 `git rebase --abort` 放弃本次变基；若 `git stash list` 有残留条目，核对后再决定是否恢复。
2. 若 Git 仍提示正在变基，先按提示完成或中止。两台 Mac 同日记账可能生成相同的 `INB-YYYYMMDD-NN`，即使 Git 自动合并成功也要检查：保留两条内容，为后一条换用当天未用序号并更新引用。
3. 解决完毕后，先预演再同步：

```bash
python3 ~/.omni-mem/scripts/sync-remote.py --repo ~/.omni-mem --dry-run
python3 ~/.omni-mem/scripts/sync-remote.py --repo ~/.omni-mem
```

### 失败排查

- **查看日志**（仅记录时间戳与脱敏摘要，不输出凭据或原始敏感内容）：

```bash
tail -n 50 ~/Library/Logs/omni-mem-sync.log
```

- **守卫拦截（退出码 `4`）**：在记忆库根目录运行 `python3 scripts/secret-guard.py --worktree` 定位文件与规则。若提示 `--commit-msg`，请改用不含敏感信息的提交说明。若问题已进入提交，运行 `python3 scripts/secret-guard.py --all-history` 复查；只删工作区文件无法清除历史，停止推送，先处理受影响的提交。
- **网络或认证失败**：本地记忆仍在，推送失败时已有提交也会保留。恢复连接后重新同步，不要强推。若手动成功而后台失败，检查 SSH 能否在不加载终端配置时免交互使用。单次远端 Git 命令超时为 60 秒。macOS 下 HTTP/HTTPS 远端会自动通过 `scutil --proxy` 继承系统代理，SSH 远端请在 `~/.ssh/config` 中单独配置代理。

<a id="stop"></a>

### 停用自动同步

等当前同步结束后，在要停用的 Mac 上执行：

```bash
python3 ~/.omni-mem/scripts/install-sync.py --uninstall
```

这会卸载该库的两个 `launchd` 用户任务，不删除本地记忆、钩子或云端仓库，也**不影响**本机的[收工自动同步](#wrap-up)开关。仍可手动同步；要恢复定时任务，重新运行安装命令。如需同时关闭收工自动同步，另执行 `git -C ~/.omni-mem config --local --unset-all omni-mem.wrapUpRemote`。
