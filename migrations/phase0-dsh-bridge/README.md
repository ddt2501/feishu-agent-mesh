# RFC-003 Phase 0：DSH 侧 im-connect 迁移包

这个目录记录 `@michengai/dsh-im-connect@1.0.58` 上的本地 peer-mesh 补丁链，并提供三份零依赖 PowerShell 脚本：**重放**、**回滚**、**校验**。

- `MIGRATION.md`：基线、补丁链、文件级 sha256、重放/回滚口径、会话连续性、已知风险。
- `PARITY.md`：能力面 × 必须支持 / 可裁剪 / 明确不做 × 回归证据；Phase 0 签字门。
- `SELFTEST.md`：本包脚本在一个临时目录里完整重放、回滚、校验的实测记录。
- `tools/`：三份脚本。

> 本目录只加文档与脚本：不改协议 schema，不改 Python/TS，不包含补丁文件本身，也不包含任何真实账号、聊天 ID 或本机路径。

## 1. 占位符

| 占位符 | 含义 |
| --- | --- |
| `<IM_1_0_58_COPY>` | 一份未打补丁的 `@michengai/dsh-im-connect@1.0.58` 完整副本 |
| `<IM_INSTALL_DIR>` / `<IM_CONNECT_DIR>` | 实际安装目录（`node_modules/@michengai/dsh-im-connect`） |
| `<PLUGIN_COPY>` | 你准备重放/回滚的插件目录副本（脚本会原地修改它） |
| `<DSH_BACKUP_DIR>` | 补丁根目录，内含 `a2d-work`、`dsh1c-work`、`dsh2-work` … `dsh2f-work` |
| `<DSH_STATE_DIR>` | 插件运行态目录；实现为 `DSH_HOME/dsh-im-connect`，`DSH_HOME` 缺省 `~/.dsh` |
| `<PROFILE_DIR>` | DSH profile 目录（含 `cordis.patch.yml`） |
| `<IM_GROUP_PRESET_DIR>` | `im-group` preset 目录（含 `cordis.patch.yml`） |
| `<CHAT_ID>` | 飞书群 chat id |
| `<TEMP_DIR>` | 任意临时目录 |

脚本没有任何内置的绝对路径；所有路径都从参数进入。

## 2. 环境要求

- **PowerShell**：本包实测环境是 **Windows PowerShell 5.1**（见 `SELFTEST.md`）；**PowerShell 7 未实测**。脚本没有使用 PS7 专属语法（无三元、无 `??`），在 7.x 下应可直接运行，但请先用 `-DryRun` 自检。
- **git**：唯一外部依赖。需要支持 `git apply -p1` 与 `-c core.autocrlf=false`。没有 git 时，`replay-patches.ps1` 会打印 `patch -p1 --binary` 的手工替代方案；`fc /b` 只能比较字节，不能打补丁。
- **补丁文件**：本仓库不包含。请从私有备份 `<DSH_BACKUP_DIR>` 提供，并确认补丁 sha256 与 `MIGRATION.md` §1.1 一致。脚本默认对补丁 sha256 **fail-closed**：任何一份补丁对不上就在第一次 apply 之前 exit 2。
- **`-Base` 的位置**：**不要**把副本放在另一个 git 仓库的工作树里重放/回滚。脚本会在调用 git 前把 `GIT_CEILING_DIRECTORIES` 指向 `-Base` 的父目录，并在 git 仍解析出「不等于 `-Base` 的工作树」时直接拒绝（exit 2）。否则 git 会按外层仓库的根来解释补丁路径（实测：在外层仓库子目录里 `git apply --check` 会 exit 0 但什么都不写）。

## 3. 快速开始

> 以下命令默认在 `migrations/phase0-dsh-bridge/`（即本目录）下执行；`./tools/...` 是相对路径。`pwsh` 换成 `powershell.exe` 亦可（本包就是按 5.1 实测的）。

### 3.1 重放到 DSH-2f

```powershell
# 1) 准备一份干净基线
Copy-Item -Recurse <IM_1_0_58_COPY> <PLUGIN_COPY>

# 2) 重放（每步校验 6 个文件的 sha256 + 是否动了清单外的文件）
pwsh -NoProfile -File ./tools/replay-patches.ps1 `
  -Base <PLUGIN_COPY> `
  -BackupRoot <DSH_BACKUP_DIR> `
  -To DSH-2f

# 3) 独立复核
pwsh -NoProfile -File ./tools/verify-install.ps1 `
  -PluginDir <PLUGIN_COPY> `
  -Expected DSH-2f
```

`-To` 可选：`A2`、`DSH-1c`、`DSH-2`、`DSH-2b`、`DSH-2c`、`DSH-2d`、`DSH-2e`、`DSH-2f`（默认）。

- `-To A2` 只用于复现历史 A2 检查点，**不能**继续 DSH-2 链。
- 要从中间检查点继续，请用干净副本重新重放；脚本不做“从已打补丁目录续打”。

> **插件目录之外的宿主配置不在脚本范围内**：DSH-2 / DSH-2b 还改过 `<PROFILE_DIR>/cordis.patch.yml` 与 `<IM_GROUP_PRESET_DIR>/cordis.patch.yml`。重放/回滚脚本只保证 6 个 `lib` 文件，这两处必须按 `MIGRATION.md` §2.5 单独处理（不要按旧哈希盲目覆盖）。

### 3.2 回滚到 1.0.58

```powershell
pwsh -NoProfile -File ./tools/rollback-patches.ps1 `
  -Base <PLUGIN_COPY> `
  -BackupRoot <DSH_BACKUP_DIR> `
  -From DSH-2f

pwsh -NoProfile -File ./tools/verify-install.ps1 `
  -PluginDir <PLUGIN_COPY> `
  -Expected 1.0.58
```

回滚后重启 DSH。**注意**：1.0.58 不认识 `peer-mesh-state.json`，既不会加载它，也**不会**把 `auto_relay_enabled` 自动写回 `false`；回滚前请先对每个群 `/relay off`（已开接力的群再 `/relay reset`），否则旧代码会留着那份过期状态。`peer-mesh.json` / `peer-mesh-state.json` / `sessions.json` **不会**被脚本删除，处理建议见 `MIGRATION.md` §3.3。

宿主配置同理不在脚本范围内（`MIGRATION.md` §2.5）：回滚插件不会把 `cordis.patch.yml` 里的 `peer-readonly` / `im-peer` 预设撤掉，需要按 §2.5 自行处理。

### 3.3 只校验安装目录

```powershell
pwsh -NoProfile -File ./tools/verify-install.ps1 `
  -PluginDir <IM_INSTALL_DIR> `
  -Expected DSH-2f
```

输出每个文件的 `OK` / `MISMATCH` / `MISSING` / `ABSENT-OK` / `UNEXPECTED`；`-Json` 可输出机器可读报告。

## 4. 脚本参数与退出码

### `tools/replay-patches.ps1`

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `-Base` | 是 | pristine 1.0.58 副本目录（原地修改；不能在其它 git 工作树里） |
| `-BackupRoot` | 是 | 补丁根目录 |
| `-To` | 否 | 目标检查点，默认 `DSH-2f` |
| `-DryRun` | 否 | 只校验基线与补丁，打印计划，不落盘 |
| `-Force` | 否 | 受控恢复用：同时跳过“Base 是否 pristine 1.0.58”检查**和**补丁 sha256 检查（不会让已打补丁的目录续打） |
| `-SkipPatchChecksum` | 否 | 仅跳过补丁 sha256 检查（本地调试用）；每步“清单外文件”检查仍然生效 |

退出码：`0` 成功；`2` 参数/路径/补丁缺失、**补丁 sha256 不符（默认 fail-closed）**、**git 在 `-Base` 之上解析出外来工作树**；`3` Base 不是 pristine 1.0.58；`4` 找不到 git；`5` `git apply` 拒绝补丁（全或无，磁盘未改）；`6` 打完校验失败（哈希不符或改了清单外文件，**磁盘已被该步修改**）。

### `tools/rollback-patches.ps1`

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `-Base` | 是 | 当前已打补丁的插件目录（原地修改；不能在其它 git 工作树里） |
| `-BackupRoot` | 是 | 补丁根目录 |
| `-From` | 否 | 当前检查点，默认 `DSH-2f` |
| `-DryRun` | 否 | 只校验当前状态，打印反向计划 |
| `-Force` | 否 | 同时跳过“Base 是否等于 `-From`”检查与补丁 sha256 检查 |
| `-SkipPatchChecksum` | 否 | 仅跳过补丁 sha256 检查（本地调试用）；反向期间“清单外文件”检查仍然生效 |

退出码：`0` 成功回滚到 1.0.58；`2` 参数/路径/补丁缺失、补丁 sha256 不符（fail-closed）、外来工作树；`3` Base 与 `-From` 不符；`4` 找不到 git；`5` `git apply -R` 拒绝；`6` 回滚后校验失败（磁盘已被该步反向修改）。

### `tools/verify-install.ps1`

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `-PluginDir` | 是 | 安装目录或任意含 `lib/index.js` 的插件副本（只读） |
| `-Expected` | 否 | `1.0.58` / `A2` / `DSH-1c` / … / `DSH-2f`，默认 `DSH-2f` |
| `-Json` | 否 | 输出 JSON 报告 |

退出码：`0` 全部匹配；`1` 有 mismatch/missing/unexpected；`2` 路径/用法错误或文件读/哈希失败。

## 5. 平台注意事项

- **Windows PowerShell 5.1**：本包实测环境（`SELFTEST.md`）。脚本本身是 ASCII，不受 5.1 默认 ANSI 读取影响；文件读取显式 `-Encoding UTF8`。
- **PowerShell 7**：**未实测**。脚本未使用 PS7 专属语法；`-NoProfile -File` 的调用方式相同。首次使用请先 `-DryRun`。
- **git 调用方式**：直接 `& git @args 2>&1`，不再经过 `cmd.exe /d /c`。参数以数组逐个传递，路径含空格/引号无需手工转义；PS 5.1 会把原生 stderr 包装成错误记录，脚本只取消息文本，不会把 `CategoryInfo` 噪声当补丁错误。
- **仓库隔离**：调用 git 前设置子进程 `GIT_CEILING_DIRECTORIES = <-Base 的父目录>`；若 `git rev-parse --show-toplevel` 仍返回不等于 `-Base` 的路径，直接 exit 2。`-Base` 本身是仓库根是允许的。
- **git 参数**：`-c core.autocrlf=false -c core.eol=lf -c core.symlinks=false`。补丁与目标文件都是 LF；如果补丁被转成 CRLF，会出现 `patch does not apply`。
- **Linux / macOS（pwsh）**：脚本检测到非 Windows 时同样走 `& git @args`；路径分隔符用 `[IO.Path]::DirectorySeparatorChar`。请用系统 `git`，并保持 `core.autocrlf=false`（未实测）。
- **不要在 DSH 运行时对安装目录做半套重放**：先复制到临时目录重放并校验，再整体替换；替换后重启 DSH。
- **`-Force` / `-SkipPatchChecksum` 的边界**：它们只跳过检查，不会让脚本变聪明；在错误状态上强行重放仍会以 `git apply` 失败告终，而跳过补丁 sha256 等于放弃“补丁没被篡改”的唯一保证。只用于本地调试/受控恢复。

## 6. 故障排查

| 现象 | 处理 |
| --- | --- |
| `Patch checksum mismatch (fail-closed ...)`，exit 2 | 补丁文件被改过或取错版本；按 `MIGRATION.md` §1.1 重新取原始补丁。只有在本地调试、且明确知道自己在做什么时才加 `-SkipPatchChecksum` / `-Force`。 |
| `git resolved a work tree above -Base`，exit 2 | 副本在另一个仓库的工作树里。把副本移出该仓库，或让 `-Base` 本身成为仓库根（`git init` 后的根目录）。 |
| `-Base is not a pristine 1.0.58 copy`，exit 3 | 用干净副本；或先 `rollback-patches.ps1`；确认没有把 DSH-1c/DSH-2 的目录当基线 |
| `patch does not apply`，exit 5 | 检查行尾（应 LF）、补丁顺序、Base 是否真的是 1.0.58；用 `-DryRun` 先看计划。`git apply` 是全或无，此时磁盘未被修改 |
| 打完哈希不符，exit 6 | **不要再按「上一步」回滚**：磁盘已经被该步部分或完整修改。① 首选从干净 1.0.58 备份整包恢复；② 只有确认该步补丁已完整 apply 时，才先用 `git apply -R` 反向撤销该步补丁，再按脚本打印的 `-From <上一步>` 回滚。详见 `MIGRATION.md` §2.7 |
| exit 6 里出现 `unexpected change outside ...` | 补丁动了 6 文件清单以外的文件（典型是被篡改的补丁，或 `-SkipPatchChecksum` 放行的补丁）。同样按上一条恢复，并核对补丁 sha256 |
| `git was not found on PATH` | 安装 Git for Windows / portable git；或按脚本提示用 `patch -p1 --binary` 手工应用（手工路径不做校验与仓库隔离） |
| 回滚后 `/sessions` 里还能看到 peer 会话 | 回滚前先 `/relay reset`；或回滚后手工清理 `sessions.json` 里的 `role=peer` 记录 |
| 回滚后接力仍是开的 | 1.0.58 不读 `peer-mesh-state.json`，不会自动写回 `auto=false`。回滚前先 `/relay off`；已回滚就手工删掉或改 `peer-mesh-state.json` 的 `auto_relay_enabled` |
| 安装目录校验 `MISMATCH` | 说明补丁没装全或被 npm 升级覆盖；按 `MIGRATION.md` 重放，不要只看 `package.json` 版本（它仍是 1.0.58） |

## 7. 隐私与许可

- 本目录文档与脚本已脱敏：不含本机用户名、任何绝对个人路径、真实平台标识值或密钥值；所有路径示例均为占位符。
- 不要在 issue/PR 里粘贴 `sessions.json`、`seen.json`、`gateway.log` 或 `peer-mesh.json`；它们可能含真实聊天/应用标识。
- 补丁是对 Apache-2.0 包 `@michengai/dsh-im-connect@1.0.58` 的本地 diff；本仓库不分发上游源码。若后续把 diff 纳入仓库，需保留上游 `LICENSE` / `NOTICE` 与归属说明。
- 协议部分（`protocol/`、`packages/`）的许可见仓库根目录 `LICENSE`。
