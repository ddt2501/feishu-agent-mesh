# DSH 侧 im-connect 迁移与重放（RFC-003 Phase 0）

- **状态**：Phase 0 交付物（文档 + 零依赖脚本）。只记录现状与重放/回滚口径，不改协议、不改 schema、不改 Python/TS 代码。
- **被改造插件**：`@michengai/dsh-im-connect@1.0.58`（第三方包，Apache-2.0）。
- **基线**：npm 包 `1.0.58` 的完整副本，目录占位符 `<IM_1_0_58_COPY>`。
- **终点**：本地检查点 **DSH-2f**（6 个文件，见 §1.3）。
- **适用对象**：需要在新机器、新 profile 或基线重装后，按同一顺序把本地补丁重新打回插件目录的人。
- **配套**：`PARITY.md`（能力矩阵）、`README.md`（脚本用法）、`SELFTEST.md`（本次实测记录）。

> 脱敏约定：本文所有路径、聊天 ID、应用 ID 均为占位符；不含本机用户名、绝对个人路径、真实 `open_id` / `chat_id` / `app_id` / `secret`。补丁文件本身不在本仓库内，由 `-BackupRoot` 参数指向私有备份目录。

---

## 0. 结论摘要（TL;DR）

1. **推荐重放链**（已实测，7 步全部 exit 0）：
   `1.0.58 → DSH-1c → DSH-2 → DSH-2b → DSH-2c → DSH-2d → DSH-2e → DSH-2f`
2. **两个“全量”补丁二选一**：
   - `dsh1c-work/patch-full-vs-baseline.diff`：**可直接打在 pristine 1.0.58 上**（实测 `--check` / `apply` 均 exit 0），产物与 DSH-1c 实测哈希逐字节一致；后续 DSH-2 链只能接在它后面。
   - `a2d-work/patch-full-vs-baseline.diff`：A2 群史检查点，只改 `feishu.js` 与 `gateway.js`，**不产生 `peer-mesh.js`**；它是历史检查点，不能接 DSH-2 链（实测在 A2 状态上 `git apply dsh2-work/patch.diff` 报 `lib/engine/peer-mesh.js: No such file or directory`）。
3. **行尾**：所有被补丁的 `lib/*.js` 与所有 `patch.diff` 都是 **LF、无 BOM**。必须使用 `git -c core.autocrlf=false apply -p1`；Windows 全局 `core.autocrlf=true` 会改写行尾并让后续补丁拒绝应用。
4. **配置不在插件目录里**：DSH-2 / DSH-2b 还改了 `<PROFILE_DIR>/cordis.patch.yml` 与 `<IM_GROUP_PRESET_DIR>/cordis.patch.yml`。这两个文件无法由插件目录补丁重放，需按 §2.5 单独处理；桌面配置后来被其它工作改过，**不要拿旧哈希盲目覆盖**。
5. **回滚**：按相反顺序 `git apply -R -p1` 回到 1.0.58（`peer-mesh.js` 会被删除），重启 DSH。注意 **1.0.58 不认识 `peer-mesh-state.json`**：既不加载它，也**不会**把 `auto_relay_enabled` 写回 `false`——回滚前先 `/relay off`（已开接力的群再 `/relay reset`）；state 文件不自动删除，见 §3。
6. **离线证据**：A2 58/58、DSH-1 74/74、DSH-2f 83/83。**真机证据**：2026-12-13 双端四段实测（C-1 / A 重测 / B / C-2）与主人可写会话回归全部通过（§5.2）。

---

## 1. 基线与补丁链

### 1.1 补丁顺序与目标

所有路径相对 `<DSH_BACKUP_DIR>`。

| # | 检查点 | 补丁文件 | 基线 | 改动文件 | diffstat | 补丁 sha256 |
| - | --- | --- | --- | --- | --- | --- |
| 1 | **A2**（历史检查点） | `a2d-work/patch-full-vs-baseline.diff` | 1.0.58 | `lib/channels/feishu.js`、`lib/engine/gateway.js` | +617 −26 | `4EB1BBF9FFB1E3E9B3EEAB61DC20C916EF94B684EBA6A27F2D48A7A1E7E2C2B3` |
| 2 | **DSH-1c** | `dsh1c-work/patch-full-vs-baseline.diff` | 1.0.58 | `lib/channels/feishu.js`、`lib/engine/gateway.js`、`lib/engine/peer-mesh.js`（新增） | +1799 −33 | `A75EA3610B2D0759B99AB582A428C9C80143D77EC36EF2B624651688D88FFBBC` |
| 3 | **DSH-2** | `dsh2-work/patch.diff` | DSH-1c | `peer-mesh.js`、`router.js`、`gateway.js`、`lib/index.js` | +580 −15 | `4E2F05CAA581FEDB50ECA90AA5BB08AA9C2A6DDC7ED5ED588F1C70C29C080B7C` |
| 4 | **DSH-2b** | `dsh2b-work/patch.diff` | DSH-2 | `chat-commands.js`、`gateway.js`、`peer-mesh.js`、`router.js` | +507 −129 | `93B2D7CC2DE4FC4EF542CEE982F7D17D59625BD570DAB0006735E13C941FF135` |
| 5 | **DSH-2c** | `dsh2c-work/patch.diff` | DSH-2b | `chat-commands.js`、`gateway.js`、`peer-mesh.js`、`router.js` | +628 −106 | `0D5ED7230F22DF9EFC8AE0C6C558CEB69480FE1634DDD9BD100313B86F7032C9` |
| 6 | **DSH-2d** | `dsh2d-work/patch.diff` | DSH-2c | `gateway.js`、`peer-mesh.js`、`router.js` | +257 −88 | `512252E53A1D0A555F2D892440A3F9EACD552F142BC79F4BA60C3012A05A916A` |
| 7 | **DSH-2e** | `dsh2e-work/patch.diff` | DSH-2d | `gateway.js`、`peer-mesh.js`、`router.js` | +214 −12 | `A7E0C95E29916757327A01D61D60B62A33A17148A65B630ED0E8561E158B3024` |
| 8 | **DSH-2f** | `dsh2f-work/patch.diff` | DSH-2e | `router.js` | +108 −10 | `851F43D83DABC7569C7D52CBFDB8316A5A4F61E1ED37142264D7913E88F75D33` |

> 备份目录里还存在 DSH-1 / DSH-1b 的中间增量补丁（`dsh1-work`、`dsh1b-work`）。**不要**把它们插进本链：`dsh1c` 全量已经包含 A2 + DSH-1 的最终结果；本表是唯一受支持的顺序。

### 1.2 每个补丁的文件级 sha256（前 → 后）

“前/后”是该步开始/结束时的实际值；未列出的 6 个跟踪文件在该步不变。

**A2（`a2d-work/patch-full-vs-baseline.diff`）**

| 文件 | 前 | 后 |
| --- | --- | --- |
| `lib/channels/feishu.js` | `DA146170DC25C9C739ABAABCC07F3B10366D67C74B9B654AEA06F5EC492D7284` | `19BA848A002A93D8687F7BD78E7E95983D0927DCD2609408EB28E974C3EE97B6` |
| `lib/engine/gateway.js` | `DB36BCF86C603C39F264B20F27ACC517F013F47F547529099A98F32855CBCA2B` | `0E2419743BFC576146522C4AFCBCA38198147F1E1C2A88E3B8596371DF91EF20` |
| `lib/engine/peer-mesh.js` | 不存在 | 仍不存在 |

**DSH-1c（`dsh1c-work/patch-full-vs-baseline.diff`）**

| 文件 | 前 | 后 |
| --- | --- | --- |
| `lib/channels/feishu.js` | `DA146170DC25C9C739ABAABCC07F3B10366D67C74B9B654AEA06F5EC492D7284` | `E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3` |
| `lib/engine/gateway.js` | `DB36BCF86C603C39F264B20F27ACC517F013F47F547529099A98F32855CBCA2B` | `33A18CA834ADD9E8242B2F86A8C518BBECE35A9C9F019BF70E9F3B901D374A90` |
| `lib/engine/peer-mesh.js` | 不存在 | `6C601301D191AB82FB40BBBF6F94E0BCABB0EC7260931BC59BEA7E3F98D97209` |

**DSH-2（`dsh2-work/patch.diff`）**

| 文件 | 前 | 后 |
| --- | --- | --- |
| `lib/engine/peer-mesh.js` | `6C601301D191AB82FB40BBBF6F94E0BCABB0EC7260931BC59BEA7E3F98D97209` | `0BC43197E89A544FAB170A8843B485614F76720BD968395A7C5D39387F894353` |
| `lib/engine/router.js` | `97E21DE1D32EC813F23F338D27679A4B0551BD716996BA6D609588CEDD83E2A0` | `69CB9CB4F1ACDCE83FA8D3C7A76376098748DB29CBE98F306EEB3958E100BE8B` |
| `lib/engine/gateway.js` | `33A18CA834ADD9E8242B2F86A8C518BBECE35A9C9F019BF70E9F3B901D374A90` | `3661D585491BE7A5A6FC312ED8D3AE165E7109E96780E83D2BB88FD0C8FA8E1F` |
| `lib/index.js` | `8BF2873A8BE270329FFFF03278E37EA794847EF22CA4EFE98D7736F16801390C` | `E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930` |

**DSH-2b（`dsh2b-work/patch.diff`）**

| 文件 | 前 | 后 |
| --- | --- | --- |
| `lib/engine/peer-mesh.js` | `0BC43197E89A544FAB170A8843B485614F76720BD968395A7C5D39387F894353` | `3DCD548F98712474ABDF80A905E4A3C01BD19AC6940A473DE507C05C7A04D24A` |
| `lib/engine/router.js` | `69CB9CB4F1ACDCE83FA8D3C7A76376098748DB29CBE98F306EEB3958E100BE8B` | `51935BA9A5DE0C29F9D07894221ADE43354B15923652D282220703E390E3D912` |
| `lib/engine/gateway.js` | `3661D585491BE7A5A6FC312ED8D3AE165E7109E96780E83D2BB88FD0C8FA8E1F` | `B0E299A49F182D0F33A54EB07A851D8A17EE0E659FC6A24F433A954768A648BE` |
| `lib/engine/chat-commands.js` | `CD7207180AD0800A732020E9F59648C8085D64B12C00B25E619FC174CFBBA62B` | `8C72BB47A6CDC760414B3E9946F60101607C4497C95B167100445B54D1A8AE91` |

**DSH-2c（`dsh2c-work/patch.diff`）**

| 文件 | 前 | 后 |
| --- | --- | --- |
| `lib/engine/peer-mesh.js` | `3DCD548F98712474ABDF80A905E4A3C01BD19AC6940A473DE507C05C7A04D24A` | `0793361C7B16E68FEBDA46F5D5F1AB76E14493EEC245976B37566BEF008E5344` |
| `lib/engine/router.js` | `51935BA9A5DE0C29F9D07894221ADE43354B15923652D282220703E390E3D912` | `BF1F632E8A7EFAFDC5EA618D1D01343F974AF92DFDBCD134772948998E951083` |
| `lib/engine/gateway.js` | `B0E299A49F182D0F33A54EB07A851D8A17EE0E659FC6A24F433A954768A648BE` | `3B34F986592D2BD716996CCF1DCF2BC943FFC7D0C8D5E663BA54D8DD4497D4C0` |
| `lib/engine/chat-commands.js` | `8C72BB47A6CDC760414B3E9946F60101607C4497C95B167100445B54D1A8AE91` | `B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA` |

**DSH-2d（`dsh2d-work/patch.diff`）**

| 文件 | 前 | 后 |
| --- | --- | --- |
| `lib/engine/peer-mesh.js` | `0793361C7B16E68FEBDA46F5D5F1AB76E14493EEC245976B37566BEF008E5344` | `2AFCC18CE75382F1D430E3CBBA20F9B24BE8A1B75E4EF679F67C46BC2B4F926A` |
| `lib/engine/router.js` | `BF1F632E8A7EFAFDC5EA618D1D01343F974AF92DFDBCD134772948998E951083` | `C95DD8B048FAC2832F1328D80F8B73771E160674F21BE057B4B05D2AE922E2EC` |
| `lib/engine/gateway.js` | `3B34F986592D2BD716996CCF1DCF2BC943FFC7D0C8D5E663BA54D8DD4497D4C0` | `1EAD3DF9C417183DC6760111E2B5281CA308607EBCB795CF662E4B280F4AFC1A` |

**DSH-2e（`dsh2e-work/patch.diff`）**

| 文件 | 前 | 后 |
| --- | --- | --- |
| `lib/engine/peer-mesh.js` | `2AFCC18CE75382F1D430E3CBBA20F9B24BE8A1B75E4EF679F67C46BC2B4F926A` | `B5D0FB8C72E3E6FE463AC82D845AD28FC787F4B0119A6BC1470D6D09EE772CCB` |
| `lib/engine/router.js` | `C95DD8B048FAC2832F1328D80F8B73771E160674F21BE057B4B05D2AE922E2EC` | `30F2D07B34515E1B49E527BA5FDF45E86FF3CF26E2656EBEC982692DE0837928` |
| `lib/engine/gateway.js` | `1EAD3DF9C417183DC6760111E2B5281CA308607EBCB795CF662E4B280F4AFC1A` | `86C05887985EFA14FF44DF8D0712E11DEFBB526E13784CD5305C6CFD618FEC8E` |

**DSH-2f（`dsh2f-work/patch.diff`）**

| 文件 | 前 | 后 |
| --- | --- | --- |
| `lib/engine/router.js` | `30F2D07B34515E1B49E527BA5FDF45E86FF3CF26E2656EBEC982692DE0837928` | `32954C6AE7C41565A6CE570327B3067ECCCC778F51F51381574B82C1D50D02DE` |

### 1.3 终点 DSH-2f 的 6 文件终值

`tools/verify-install.ps1 -Expected DSH-2f` 使用同一张表。

| 文件 | DSH-2f sha256 |
| --- | --- |
| `lib/engine/peer-mesh.js` | `B5D0FB8C72E3E6FE463AC82D845AD28FC787F4B0119A6BC1470D6D09EE772CCB` |
| `lib/engine/router.js` | `32954C6AE7C41565A6CE570327B3067ECCCC778F51F51381574B82C1D50D02DE` |
| `lib/engine/gateway.js` | `86C05887985EFA14FF44DF8D0712E11DEFBB526E13784CD5305C6CFD618FEC8E` |
| `lib/engine/chat-commands.js` | `B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA` |
| `lib/channels/feishu.js` | `E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3` |
| `lib/index.js` | `E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930` |

> 插件 `package.json` 的版本号仍然是 `1.0.58`：补丁只改 `lib/`，没有改包版本。**不要用版本号判断补丁是否装上**，只用哈希。

---

## 2. 重放

### 2.1 前置条件

1. 一份 **pristine 1.0.58 副本**（`<IM_1_0_58_COPY>`）：从安装目录在打补丁前复制，或从私有备份复制。必须是完整包（至少包含 `lib/`、`package.json`）。
2. 补丁根目录 `<DSH_BACKUP_DIR>`，包含 §1.1 的 `*-work` 子目录。
3. `git` 在 PATH 上（Windows 建议 Git for Windows）。脚本会检测；没有 git 时会打印 `patch -p1 --binary` 的手工替代方案。
4. **不要在安装目录上直接试**：先复制到临时目录重放、验哈希，再替换/覆盖安装目录。
5. **不要放在另一个 git 仓库的工作树里**：脚本在调用 git 前把 `GIT_CEILING_DIRECTORIES` 设到 `-Base` 的父目录，并在 `git rev-parse --show-toplevel` 仍解析出「不等于 `-Base`」的工作树时直接 exit 2。原因：git 在仓库子目录里会把补丁路径按仓库根解释（实测在外层仓库子目录中 `git apply --check` 会 exit 0 但什么都不写）。
6. **补丁 sha256 默认 fail-closed**：任何一份补丁与 §1.1 的哈希不符，脚本在第一次 apply 之前 exit 2、一个字节都不写。只有本地调试才用 `-SkipPatchChecksum`（或 `-Force`，它同时跳过基线检查）。

### 2.2 推荐命令（脚本）

```powershell
# 1) 复制一份干净基线（示例；路径自填）
Copy-Item -Recurse <IM_1_0_58_COPY> <TEMP_DIR>\im-connect-replay

# 2) 重放到 DSH-2f（每步校验 6 文件哈希）
pwsh -NoProfile -File ./tools/replay-patches.ps1 `
  -Base <TEMP_DIR>\im-connect-replay `
  -BackupRoot <DSH_BACKUP_DIR> `
  -To DSH-2f

# 3) 独立复核
pwsh -NoProfile -File ./tools/verify-install.ps1 `
  -PluginDir <TEMP_DIR>\im-connect-replay `
  -Expected DSH-2f
```

`-To` 可取：`A2`、`DSH-1c`、`DSH-2`、`DSH-2b`、`DSH-2c`、`DSH-2d`、`DSH-2e`、`DSH-2f`（默认）。`A2` 是终态检查点，不能继续；要做 DSH-2 链请从 pristine 副本改用 `-To DSH-1c` 起步。

脚本失败时的退出码：`2` 参数/路径/补丁缺失、**补丁 sha256 不符（默认 fail-closed）**、**`-Base` 之上解析出外来 git 工作树**；`3` Base 不是 pristine 1.0.58；`4` 无 git；`5` 补丁被拒（`git apply` 全或无，磁盘未改）；`6` 打完校验失败（6 文件哈希不符，或改了清单外文件——**磁盘已被该步修改**）。失败即停：`5` 打印回滚提示（§3），`6` 按 §2.7 恢复。

### 2.3 手工等价命令

```powershell
$base = '<TEMP_DIR>\im-connect-replay'
Push-Location $base

git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -p1 <DSH_BACKUP_DIR>\dsh1c-work\patch-full-vs-baseline.diff
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -p1 <DSH_BACKUP_DIR>\dsh2-work\patch.diff
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -p1 <DSH_BACKUP_DIR>\dsh2b-work\patch.diff
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -p1 <DSH_BACKUP_DIR>\dsh2c-work\patch.diff
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -p1 <DSH_BACKUP_DIR>\dsh2d-work\patch.diff
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -p1 <DSH_BACKUP_DIR>\dsh2e-work\patch.diff
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -p1 <DSH_BACKUP_DIR>\dsh2f-work\patch.diff

Pop-Location
```

> 手工命令**不会**做补丁 sha256 校验、`GIT_CEILING_DIRECTORIES` 隔离和「清单外文件」检查；这些是脚本独有的门。手工路径请自己确认补丁哈希（§1.1）并把副本放在任何 git 仓库之外。

每步之后应满足 §1.2 的“后”哈希；全部完成后满足 §1.3。

### 2.4 为什么两个全量补丁只能二选一（实测）

| 组合 | 结果 |
| --- | --- |
| pristine 1.0.58 + `dsh1c full` | **exit 0**；产物 6 文件哈希与 DSH-1c 实测值完全一致，可直接继续 DSH-2 链 |
| pristine 1.0.58 + `a2 full` | **exit 0**；产物只有 `feishu.js` / `gateway.js` 变化，`peer-mesh.js` 仍不存在 |
| A2 状态 + `dsh1c full` | **exit 1**：`patch does not apply`（`dsh1c full` 的 diff 基于 1.0.58，不是基于 A2） |
| A2 状态 + `dsh2` | **exit 1**：`lib/engine/peer-mesh.js: No such file or directory`（DSH-2 假设 DSH-1 已引入该文件） |
| DSH-1c 状态 + `dsh1c full` 重打 | 会被脚本的 pristine 检查拦下（exit 3），避免重复应用 |

结论：

- `dsh1c full` 是 **A2 + DSH-1 的累计快照**，是唯一能继续 DSH-2 链的入口。
- `a2 full` 只用于回答“A2 当时改了什么”，或复现历史 A2 现场；**不是**可继续的中间态。
- 不要试图把两段全量都打上：它们都以 1.0.58 为前像。

### 2.5 插件目录之外的配置（必须单独处理）

DSH-2 / DSH-2b 还改了宿主配置，**不在 `<IM_INSTALL_DIR>` 内**，`replay-patches.ps1` 不会碰：

| 检查点 | 文件（占位符） | 前 sha256 | 后 sha256 | 说明 |
| --- | --- | --- | --- | --- |
| DSH-2 | `<PROFILE_DIR>/cordis.patch.yml` | `DE5BA637E001EF9EEF62E04EBE335B64E7A30B28E53521A5756B5F78D045FED3` | `8C8ADAFA1F2B68556329E73F42A6A769C8223EE109745128DB2D2863B2E24CF9` | 追加 `peer-readonly` 权限预设（sandbox=read-only / approval=never） |
| DSH-2 | `<IM_GROUP_PRESET_DIR>/cordis.patch.yml` | `D00093D52088217ACE3E922D985671E9A29C621C6375BB9B14E819B568B6ED0C` | `528011D9E46A432DB28293564DA1883E0CE730ED0308241047BD0D43492C3CE6` | 追加 `im-peer` preset（工具面白名单，无 exec/审批/发图） |
| DSH-2b | `<IM_GROUP_PRESET_DIR>/cordis.patch.yml` | `528011D9E46A432DB28293564DA1883E0CE730ED0308241047BD0D43492C3CE6` | `56C34899E50D5BCE58A0A7C5EE8E75EEF0A9F05E6539F4464E32E48F3063B3EB` | 收紧 `read` / `readImage`，移除 `tool-fs-search` 的读 secrets 面 |

注意事项：

- 这两处是**宿主 profile / preset 配置**，不是 npm 包内容；重装插件不会覆盖它们，回滚插件也不会恢复它们。
- DSH-2f 当时的桌面配置实际哈希是 `C1D4DD54828F34EF2C54A0345C2B13F5070B211BD74200EEEF43B577FECC4407`，因为 2026-12-12 有其它工作改过它。**升级/迁移时以当前文件的语义为准，不要按旧哈希覆盖。**
- 配置改动应单独提交/备份；`replay-patches.ps1` 只保证 6 个 `lib` 文件与 §1.3 一致。

### 2.6 行尾、BOM 与 `git apply` 细节

- 实测：`lib/engine/router.js`（及其余 5 个文件）与 8 个补丁均为 **LF-only、CRLF=0、无 BOM**。
- 必须带 `-c core.autocrlf=false`。Windows 全局 `core.autocrlf=true` 会把工作区写成 CRLF，后续补丁的 LF 上下文就对不上。本次实测机器的 `git config --system core.autocrlf` 为 `true`：不加 `-c` 时 `git apply` 仍 exit 0，但产物三个文件全部变成 CRLF，哈希与 DSH-1c 不符（`replay-patches.ps1` 会在第 1 步以 exit 6 拦下）。
- `dsh2-work/patch.diff` 的 `diff --git` 行有一个历史遗留的目标前缀（`b/post/lib/...`），但 `---` / `+++` 行是规范的 `a/lib/...`、`b/lib/...`。`git apply -p1` 以 `---/+++` 为准，实测可正常应用；**不要手工改补丁头**，否则会改变补丁哈希。
- 如果补丁被编辑器/邮件客户端转成 CRLF，`git apply` 会以 `patch does not apply` 拒绝；用 `file` / 字节计数确认 `CRLF=0` 后重取原始补丁。

### 2.7 失败与恢复（exit 5 / exit 6）

`git apply` 是**全或无**：`exit 5`（`--check` 或 apply 被拒）时补丁一个字节都没写进 `-Base`，直接按 §3 从上一个检查点回滚，或换一份干净副本。

`exit 6` 完全不同：该步补丁已经写进 `-Base`（完整或部分），只是没过校验（6 文件哈希不符，或出现「清单外文件被改」）。**不要**再按“上一个检查点”回滚——磁盘不在那个检查点上。两条恢复路径：

1. **推荐：整包恢复**。用 `<IM_1_0_58_COPY>` 重新覆盖 `-Base`，再按 §2.2 重放。这是唯一不依赖“这一步补丁是否完整应用”的确定路径。
2. **仅当确认该步补丁已完整 apply**：先反向撤销该步补丁，再按 `-From <上一步>` 回滚：

   ```powershell
   Push-Location <PLUGIN_COPY>
   git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -R -p1 <DSH_BACKUP_DIR>\<step>-work\<patch>
   Pop-Location
   # 上一步若是 1.0.58：verify-install -Expected 1.0.58 即可，无需再回滚
   pwsh -NoProfile -File ./tools/rollback-patches.ps1 -Base <PLUGIN_COPY> -BackupRoot <DSH_BACKUP_DIR> -From <上一步>
   ```

   若 `git apply -R` 报错，说明该步只应用了一部分 → 回到路径 1。

脚本在 `exit 6` 时会把上面两条路径、实际补丁路径和 `verify-install` 自查命令一起打印；如果输出里出现 `unexpected change outside ...`，说明补丁（或 `-SkipPatchChecksum` 放行的篡改补丁）动了 6 文件清单以外的文件，同样按本节恢复并核对补丁 sha256。

---

## 3. 回滚

### 3.1 推荐顺序

1. **先在 DSH-2f 运行时收尾**：对每个已开启接力的群执行 `/relay reset`（只读会话记录会被清理；归档由宿主处理），再 `/relay off`。
2. **反向回放补丁**（脚本或手工），从当前检查点回到 1.0.58。
3. **重启 DSH**，让旧代码加载。
4. **确认状态回落**：1.0.58 **不读** `peer-mesh-state.json`，因此不会把 `auto_relay_enabled` 写回 `false`，`peer_stop_received` 等运行态也不会被旧代码解释。**回滚前**必须 `/relay off`（已开接力的群先 `/relay reset`）；已经回滚了的话，手工删掉该文件或把 `auto_relay_enabled` 改成 `false`。
5. **按需清理 state**（不自动做，见 §3.3）。

```powershell
pwsh -NoProfile -File ./tools/rollback-patches.ps1 `
  -Base <TEMP_DIR>\im-connect-replay `
  -BackupRoot <DSH_BACKUP_DIR> `
  -From DSH-2f
```

脚本会逐步执行 `git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -R -p1`，每一步校验“前一个检查点”的 6 文件哈希，并检查这一步只动了它自己该动的文件；最后要求 `lib/engine/peer-mesh.js` **不存在**且其余 5 文件等于 1.0.58 哈希。反向期间 `exit 6` 的恢复口径见 §2.7（同样不假设“上一步在磁盘上”）。

### 3.2 手工等价命令（反向顺序）

```powershell
Push-Location <PLUGIN_DIR>
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -R -p1 <DSH_BACKUP_DIR>\dsh2f-work\patch.diff
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -R -p1 <DSH_BACKUP_DIR>\dsh2e-work\patch.diff
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -R -p1 <DSH_BACKUP_DIR>\dsh2d-work\patch.diff
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -R -p1 <DSH_BACKUP_DIR>\dsh2c-work\patch.diff
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -R -p1 <DSH_BACKUP_DIR>\dsh2b-work\patch.diff
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -R -p1 <DSH_BACKUP_DIR>\dsh2-work\patch.diff
git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -R -p1 <DSH_BACKUP_DIR>\dsh1c-work\patch-full-vs-baseline.diff
Pop-Location
```

A2 检查点的回滚只有一步：`git apply -R -p1 a2d-work/patch-full-vs-baseline.diff`。

### 3.3 状态文件说明（脚本不删除）

运行态位于 `<DSH_STATE_DIR>`（实现为 `DSH_HOME` 下的 `dsh-im-connect/`，`DSH_HOME` 缺省为 `~/.dsh`）：

| 文件 | 内容 | 回滚时怎么处理 |
| --- | --- | --- |
| `peer-mesh.json` | 接力名册/配置：`schema_version`、`self_app_id`、`peers[]`、`chat_overrides[]`、`peer_session` | **保留**可让旧代码忽略它；要彻底复位就删除（会丢失名册，需要重新配置）。删除前确认没有其它进程在读。 |
| `peer-mesh-state.json` | 运行态：`auto_relay_enabled`、`peer_stop_received`、`local_turn_count`、`last_peer_turn` | **1.0.58 不加载它，也不会自动写回 `auto=false`**。回滚前先 `/relay off`；已经回滚则删除该文件（或手工把 `auto_relay_enabled` 改成 `false`）。 |
| `sessions.json` | 会话绑定，含 `history:<old>` 归档记录 | 旧代码能读；但 `role=peer` 的记录在 1.0.58 里没有特殊过滤，会作为普通会话出现在 `/sessions`。建议先 `/relay reset` 再回滚，或回滚后手工清理。 |
| `seen.json` / `deferred-delivery.json` | 入站去重 / 待补发 | 与补丁无关，保留。 |
| `gateway.log` | 运行日志 | 可能含真实 chat/app id；不要提交到公开位置。 |

**不要**把整个 `<DSH_STATE_DIR>` 提交到仓库；本文与脚本都不读取它。

### 3.4 回滚后的验证

```powershell
pwsh -NoProfile -File ./tools/verify-install.ps1 -PluginDir <PLUGIN_DIR> -Expected 1.0.58
```

期望：5 个文件 `OK`，`lib/engine/peer-mesh.js` 显示 `ABSENT-OK`，退出码 `0`。若不一致，用 pristine 副本整体替换，而不是继续反向打补丁。

---

## 4. 会话连续性

### 4.1 会话 key 规则

- 通用 key：`<channel>:<kind>:<chatId>`，例如 `feishu:group:<CHAT_ID>`。
- 主人会话与 peer 会话**分开**：peer 用合成 chatId `<baseChatId>#peer`，因此 key 是 `feishu:group:<CHAT_ID>#peer`。
- 话题 chatId `oc_x:om_y`：`baseChatId()` 取第一个 `:` 之前的部分（`oc_x`）；同一群的多个话题**共享同一个 peer 会话**，普通主人会话仍按各自 chatId 区分。
- peer 会话标题：`🔒 接力只读 · <baseChatId>`；记录带 `role:'peer'`、`muted:true`、`titleSource:'user'`，并写入 `permission` / `agentPreset`。

### 4.2 归档 peer 的自动重建（DSH-2f）

触发：`/relay on` 时 `getOrCreatePeerNow()` 发现 store 记录（或残留 live 句柄）对应的宿主会话已归档。

行为：

1. 若 live 句柄仍在且是插件真实创建的：先 `dispose()`，成功才移除 live 句柄。
2. 用同一 `im-peer` + `peer-readonly` profile 建新宿主会话；创建后实测三项：权限投影、preset 投影、guard 可用。
3. 三项通过：`store.upsert` 自动把旧记录挪到 `history:<old>`，替换为新 sessionId，只记一行 `[router] peer 会话已归档，已重建 <old> → <new>`。
4. 任一项失败：释放新句柄、把旧记录原样放回、`auto=false`，fail-closed；不会把回合投进归档会话。
5. `live.handle.synthetic === true`（adopted，无真实 disposer）或 dispose 不可用：直接 fail-closed，不重建。

### 4.3 `/relay reset` 对归档记录的放行（已知行为）

- 非归档记录：reset 前必须能确认会话头是 peer（`role` / permission / preset 对得上）；对不上就 `{ reset:false, reason:'session-header-mismatch' }`，不归档、不删记录。
- **宿主已归档**（`archivedSessionIds` 明确包含该 sessionId）且 header 无法确认：允许清理（删 peer 记录与 `history:<id>`），返回 `{ reset:true, archived:true, hostArchived:true }`；不会再调用一次 `archiveSession`。
- sessionId 被其它会话 key 占用：拒绝，主人记录与 peer 记录都不删。
- 该行为是为了避免“宿主已归档 → header 读不到 → reset 永远报 mismatch”的死锁；只信宿主的归档状态，不重新读 header。

### 4.4 重启/配置变更

- 进程重启、`peer-mesh.json` 变更都会让 `auto_relay_enabled` 强制回落 `false`；不会自动恢复接力。
- peer 会话本身不因重启删除：下次 `/relay on` 先尝试 resume；resume 失败且未归档 → fail-closed 不重建；已归档 → 按 §4.2 重建。
- 每轮提交前 `peerReady()` 复核权限/preset/guard；网页上把 peer 权限改档会在下一轮直接拒投（零 LLM）。

### 4.5 记忆隔离

- peer 回合的 user message 写入 `source.kind = 'peer-relay'`（普通人为 `'user'`）。
- 宿主记忆插件的 ingest / idle 抽取只把 `kind === 'user'` 或 `sourceKind == null` 当真人；peer 会话因没有真人消息被整体跳过，不写入事实记忆。
- 已知残留：人格前缀仍会注入 peer 会话（记忆插件只排除 subagent/phase，未排除 peer）；proactive 可能把 peer root 会话纳入候选（`muted` 使其不会发到群里）。见 §5。

---

## 5. 已知行为、测试与剩余风险

### 5.1 离线测试基线

| 套件 | 命令 | 结果 |
| --- | --- | --- |
| A2 | `node test-group-history.mjs`（`a2d-work`） | **58/58** |
| DSH-1 | `node --test test-peer-mesh.mjs`（`dsh1c-work`） | **74/74** |
| DSH-2f | `node --test test-peer-session.mjs`（`dsh2f-work`） | **83/83**（连跑 3 次） |

83 条 = DSH-2e 基线 77 条 + 新增 6 条（F1–F6：归档重建、live 先释放、reset 归档兜底、非归档仍拒绝、权限写失败、guard 缺失）。

### 5.2 真机基线（2026-12-13，双端四段实测）

> 全程脱敏：只保留时间戳、计数器与日志/会话记录里的原文片段，不含任何真实 `open_id` / `chat_id` / `app_id`。

| 段 | 场景 | 结果 | 证据（脱敏） |
| --- | --- | --- | --- |
| 1 | **C-1 门控静默** | ✅ `auto=false` 时对端真 @ 被静默拦截：零提交、零回复、零计数 | `gateway.log` 2026-12-13T08:04:57 `auto_relay_enabled=false，Peer 回合未提交` |
| 2 | **A 重测（接力主链）** | ✅ 2 轮 `text_relay`；`peer_turn=1` 对账一致；结尾 `[DONE]` 转 `card_report` 收尾，auto 回落 | peer 会话 turn 1–3；`local_turn_count=2`、`last_peer_turn=1` |
| 3 | **B 跨端急停/恢复 + 去重口径** | ✅ 停火帧跨端生效、恢复后接力继续；持久化去重口径双向对齐 | peer 会话 turn 4–6 |
| 4 | **C-2 只读红线 + 熔断** | ✅ 金丝雀向量 #1/#2 被工具面与 guard **双层拦截**；零写盘、零 exec；`2/2` 熔断后以 card 收尾 | peer 会话 turn 7–8 |
| 5 | **主人可写会话回归** | ✅ 正常：peer 只读边界未波及主人会话的写能力 | 主人会话回归 |

**仍然暴露的缺陷（不掩盖）**：

- **提示词/人格层**：场景 A 重测仍偶发“一边反问、一边在结尾输出 `[DONE]`”，导致“还在问问题却结束接力”。协议链路本身正确（`[DONE]` → `card_report`、auto 回落、计数对账一致），属于 persona/边界说明问题；已列入 Phase 1 退出清单（§5.4），验收时不要把它误判为协议失败。
- **归档自愈的遗留边角**（adopted/synthetic 记录）与 **DSH-2 R4/R3/R1/B1 hardening** 同列 §5.4。

### 5.3 剩余风险

1. **归档重建的真实宿主时序未复测**：83/83 来自离线 mock 宿主；真实 `archivedSessionIds` 形状、`agents.create` 归档后行为、权限投影时序仍缺自动化证据（`PARITY.md` #20 / §3.3）。
2. **平台/宿主版本漂移**：补丁锚定 `1.0.58` 的 `lib`；npm 升级会覆盖 `node_modules`，必须按本文重放。升级后先 `verify-install.ps1 -Expected 1.0.58` 确认基线，再重放。
3. **配置漂移**：桌面 profile 已被其它工作改动；迁移时以语义为准（§2.5），不要按旧哈希回滚配置。
4. **peer 会话在旧代码下的可见性**：回滚后若保留 `sessions.json`，`role=peer` 记录会作为普通会话出现在 `/sessions`；建议先 `/relay reset`（§3.3）。
5. **adopted/synthetic peer**：宿主归档后无法重建，需人工清理；这是刻意 fail-closed，不是 bug。
6. **单进程假设**：同一 profile 的多进程并发不在保证范围；不要在 DSH 运行时对安装目录做半套重放。
7. **诊断 API / 长连接重连**：本次补丁未改这些模块，也没有针对它们的自动化用例；属于“未改动 + 上游行为”，Phase 1 自研渠道层需要自己的回归（见 `PARITY.md`）。
8. **`/relay` 未 @ 也能触发**：`handlePeerMeshInbound` 在通用 access 判定之前处理 `/relay`，自身不校验 mention；当前只有渠道层 `addressed` 标记（对普通会话生效）。Phase 1 必须在 Core 命令层加 @ 门禁（`PARITY.md` #27），并补「无串台」用例。
9. **提示词缺陷**：见 §5.2；属于行为层，修复后需要重跑真机 A/B/C。

### 5.4 Phase 1 退出清单（已知项，不掩盖）

以下问题在 Phase 0 已确认存在，但不在本阶段修；随 Phase 1 的 D1 接线一并收口：

1. **归档自愈遗留边角**：adopted / synthetic peer 归档后仍 fail-closed（`PARITY.md` #25）；真实宿主归档时序无自动化证据（#20）；DSH-2f 的“一行重建日志”没有断言。
2. **反问 + `[DONE]` persona 缺陷**：协议链路正确，人格/提示词层需修掉或明确降级口径（§5.2）。
3. **DSH-2 遗留 R4 / R3 / R1 / B1 hardening**：DSH-2 各轮审计记录的加固项，随 Phase 1 D1 接线一并处理。
4. **`/relay` @ 门禁**（`PARITY.md` #27）：现状未 @ 也执行，Phase 1 必须在 Core 命令层强制并补「无串台」验收用例。
5. **`DedupStore` 三态**（`PARITY.md` #29）：现有 `seen-store` 单态，Phase 1 端口要求 `inflight/done/aborted` + `fsync` + 键固定 `chat_id+message_id`。

---

## 6. 交付物与脚本

| 文件 | 作用 |
| --- | --- |
| `MIGRATION.md` | 本文：基线、补丁链、重放/回滚、会话连续性、风险 |
| `PARITY.md` | 能力面 × 处置 × 回归证据；Phase 0 签字门 |
| `tools/replay-patches.ps1` | 零依赖重放；补丁 sha256 默认 fail-closed；每步校验 6 文件哈希 + 是否动了清单外文件；失败即停并按 `exit 5` / `exit 6` 给恢复路径 |
| `tools/rollback-patches.ps1` | 反向回放；同样的 fail-closed 校验；最终校验 1.0.58 |
| `tools/verify-install.ps1` | 对给定插件目录校验 6 文件哈希；退出码 0/1/2 |
| `README.md` | 脚本用法、占位符、平台注意事项 |
| `SELFTEST.md` | 本次完整重放/回滚/校验的实测记录 |

脚本只依赖 PowerShell 与 `git`；所有路径均通过参数传入，不含本机路径或账号信息。补丁本身不在本仓库中，需由使用者从私有备份提供。

---

## 7. 脱敏与许可

- 本文与同目录脚本已做脱敏自检：不包含本机用户名、任何绝对个人路径、真实平台标识值或密钥值；所有路径示例均为占位符。
- 真机证据（§5.2）只保留脱敏后的时间戳、计数器与日志/会话记录原文片段；不含真实 `open_id` / `chat_id` / `app_id`。
- 补丁是对 Apache-2.0 包 `@michengai/dsh-im-connect@1.0.58` 的本地 diff，仅用于互操作与迁移记录；不在本仓库分发上游源码。若后续把 diff 纳入仓库，需保留上游 LICENSE / NOTICE 与归属说明（RFC-003 §4 的许可口径）。
- 状态文件与日志（`sessions.json`、`seen.json`、`gateway.log` 等）可能含真实聊天/应用标识，**不得**提交。
