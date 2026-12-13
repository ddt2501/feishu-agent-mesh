# SELFTEST：Phase 0 脚本实测记录

- **日期**：2026-12-13
- **轮次**：第一轮 = 原始交付（§1–§13）；第二轮 = 审计修复（5×P1 + 4×P2）后复测（§14）
- **执行环境**：Windows；Windows PowerShell 5.1（`powershell.exe` 5.1.26100.9818，本机未安装 PowerShell 7）；git 2.53.0.windows.1
- **被测对象**：`tools/replay-patches.ps1`、`tools/rollback-patches.ps1`、`tools/verify-install.ps1`
- **基线来源**：`<IM_1_0_58_COPY>`（1.0.58 完整副本）+ `<DSH_BACKUP_DIR>` 下的补丁目录
- **脱敏**：本文所有路径均为占位符；实际输出中的临时目录与 git 路径已替换，不影响退出码与哈希。

> 说明：任务要求以 Windows PowerShell 7 为目标。本机只有 5.1，因此实测在 5.1 下完成；脚本未使用 PS7 专属语法，**但在 7.x 下未实测**（README §5）。

---

## 1. 测试方法

对每个场景：

1. 新建 `<TEMP_DIR>\<case>`，把 `<IM_1_0_58_COPY>` 完整复制进去；
2. 调用脚本（独立 `powershell.exe` 进程），记录 stdout/stderr 与 `$LASTEXITCODE`；
3. 用 `verify-install.ps1` 独立复核目标检查点；
4. 负向用例只验证退出码与失败信息，不修改正式目录。

---

## 2. T1：完整重放 1.0.58 → DSH-2f

命令：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools/replay-patches.ps1 `
  -Base <TEMP_DIR>\phase0-final\replay `
  -BackupRoot <DSH_BACKUP_DIR> `
  -To DSH-2f
```

实测输出（节选；`git:` 行已替换为占位符）：

```text
== replay-patches: im-connect 1.0.58 -> DSH-2f
git: <GIT_EXE>
package: @michengai/dsh-im-connect@1.0.58

Plan: 7 step(s)
  [1/7] DSH-1c  <- dsh1c-work/patch-full-vs-baseline.diff
         patch sha256: A75EA3610B2D0759B99AB582A428C9C80143D77EC36EF2B624651688D88FFBBC [OK]
         apply ok; 6/6 file hashes match DSH-1c
  [2/7] DSH-2  <- dsh2-work/patch.diff
         patch sha256: 4E2F05CAA581FEDB50ECA90AA5BB08AA9C2A6DDC7ED5ED588F1C70C29C080B7C [OK]
         apply ok; 6/6 file hashes match DSH-2
  [3/7] DSH-2b  <- dsh2b-work/patch.diff
         patch sha256: 93B2D7CC2DE4FC4EF542CEE982F7D17D59625BD570DAB0006735E13C941FF135 [OK]
         apply ok; 6/6 file hashes match DSH-2b
  [4/7] DSH-2c  <- dsh2c-work/patch.diff
         patch sha256: 0D5ED7230F22DF9EFC8AE0C6C558CEB69480FE1634DDD9BD100313B86F7032C9 [OK]
         apply ok; 6/6 file hashes match DSH-2c
  [5/7] DSH-2d  <- dsh2d-work/patch.diff
         patch sha256: 512252E53A1D0A555F2D892440A3F9EACD552F142BC79F4BA60C3012A05A916A [OK]
         apply ok; 6/6 file hashes match DSH-2d
  [6/7] DSH-2e  <- dsh2e-work/patch.diff
         patch sha256: A7E0C95E29916757327A01D61D60B62A33A17148A65B630ED0E8561E158B3024 [OK]
         apply ok; 6/6 file hashes match DSH-2e
  [7/7] DSH-2f  <- dsh2f-work/patch.diff
         patch sha256: 851F43D83DABC7569C7D52CBFDB8316A5A4F61E1ED37142264D7913E88F75D33 [OK]
         apply ok; 6/6 file hashes match DSH-2f

Replay complete: 1.0.58 -> DSH-2f
Final SHA-256:
  OK   lib/engine/peer-mesh.js         B5D0FB8C72E3E6FE463AC82D845AD28FC787F4B0119A6BC1470D6D09EE772CCB
  OK   lib/engine/router.js            32954C6AE7C41565A6CE570327B3067ECCCC778F51F51381574B82C1D50D02DE
  OK   lib/engine/gateway.js           86C05887985EFA14FF44DF8D0712E11DEFBB526E13784CD5305C6CFD618FEC8E
  OK   lib/engine/chat-commands.js     B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA
  OK   lib/channels/feishu.js          E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3
  OK   lib/index.js                    E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930

Next: restart DSH so the new plugin code is loaded.
```

**退出码：0。**

## 3. T2：独立校验 DSH-2f

命令：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools/verify-install.ps1 `
  -PluginDir <TEMP_DIR>\phase0-final\replay -Expected DSH-2f
```

输出：

```text
== verify-install: expected DSH-2f ==
dir: <TEMP_DIR>\phase0-final\replay
package: @michengai/dsh-im-connect@1.0.58

  OK          lib/engine/peer-mesh.js
  OK          lib/engine/router.js
  OK          lib/engine/gateway.js
  OK          lib/engine/chat-commands.js
  OK          lib/channels/feishu.js
  OK          lib/index.js

RESULT: OK (all expected hashes match)
```

**退出码：0。**

## 4. T3：反向回滚 DSH-2f → 1.0.58

命令：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools/rollback-patches.ps1 `
  -Base <TEMP_DIR>\phase0-final\replay `
  -BackupRoot <DSH_BACKUP_DIR> `
  -From DSH-2f
```

实测输出（节选）：

```text
== rollback-patches: DSH-2f -> 1.0.58

Plan: 7 reverse step(s)
  [1/7] -DSH-2f  <- dsh2f-work/patch.diff  [OK]
         reverse ok; 6/6 file hashes match DSH-2e
  [2/7] -DSH-2e  <- dsh2e-work/patch.diff  [OK]
         reverse ok; 6/6 file hashes match DSH-2d
  [3/7] -DSH-2d  <- dsh2d-work/patch.diff  [OK]
         reverse ok; 6/6 file hashes match DSH-2c
  [4/7] -DSH-2c  <- dsh2c-work/patch.diff  [OK]
         reverse ok; 6/6 file hashes match DSH-2b
  [5/7] -DSH-2b  <- dsh2b-work/patch.diff  [OK]
         reverse ok; 6/6 file hashes match DSH-2
  [6/7] -DSH-2  <- dsh2-work/patch.diff  [OK]
         reverse ok; 6/6 file hashes match DSH-1c
  [7/7] -DSH-1c  <- dsh1c-work/patch-full-vs-baseline.diff  [OK]
         reverse ok; 6/6 file hashes match 1.0.58

Rollback complete: pristine 1.0.58 hashes verified; lib/engine/peer-mesh.js is absent.
```

**退出码：0。**

回滚后校验：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools/verify-install.ps1 `
  -PluginDir <TEMP_DIR>\phase0-final\replay -Expected 1.0.58
```

```text
  ABSENT-OK   lib/engine/peer-mesh.js
  OK          lib/engine/router.js
  OK          lib/engine/gateway.js
  OK          lib/engine/chat-commands.js
  OK          lib/channels/feishu.js
  OK          lib/index.js

RESULT: OK (all expected hashes match)
```

**退出码：0。**

## 5. T4：A2 历史检查点（可选分支）

命令与退出码：

| 步骤 | 命令 | 退出码 |
| --- | --- | --- |
| 重放 A2 | `replay-patches.ps1 -Base <PLUGIN_COPY> -BackupRoot <DSH_BACKUP_DIR> -To A2` | **0** |
| 校验 A2 | `verify-install.ps1 -PluginDir <PLUGIN_COPY> -Expected A2` | **0** |
| 回滚 A2 | `rollback-patches.ps1 -Base <PLUGIN_COPY> -BackupRoot <DSH_BACKUP_DIR> -From A2` | **0** |
| 回滚后校验 | `verify-install.ps1 -PluginDir <PLUGIN_COPY> -Expected 1.0.58` | **0** |

A2 重放输出中的关键行：

```text
  [1/1] A2  <- a2d-work/patch-full-vs-baseline.diff
         patch sha256: 4EB1BBF9FFB1E3E9B3EEAB61DC20C916EF94B684EBA6A27F2D48A7A1E7E2C2B3 [OK]
         apply ok; 6/6 file hashes match A2
```

A2 校验输出：

```text
  ABSENT-OK   lib/engine/peer-mesh.js
  OK          lib/engine/router.js
  OK          lib/engine/gateway.js
  OK          lib/engine/chat-commands.js
  OK          lib/channels/feishu.js
  OK          lib/index.js
```

## 6. T5：dsh1c 全量直接打 pristine 1.0.58（关键结论）

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools/replay-patches.ps1 `
  -Base <TEMP_DIR>\phase0-partial -BackupRoot <DSH_BACKUP_DIR> -To DSH-1c
```

输出（节选）：

```text
Plan: 1 step(s)
  [1/1] DSH-1c  <- dsh1c-work/patch-full-vs-baseline.diff
         patch sha256: A75EA3610B2D0759B99AB582A428C9C80143D77EC36EF2B624651688D88FFBBC [OK]
         apply ok; 6/6 file hashes match DSH-1c

Replay complete: 1.0.58 -> DSH-1c
```

**退出码：0。** 结论：`dsh1c full` 可以**直接**应用在 pristine 1.0.58 上，不需要先打 A2；产物 6 文件哈希与 `dsh1c-work/post` 实测值一致。

对照：A2-only 状态上应用 `dsh2-work/patch.diff` 的 `--check` 失败，错误为：

```text
error: lib/engine/peer-mesh.js: No such file or directory
error: patch failed: lib/engine/gateway.js:16
error: lib/engine/gateway.js: patch does not apply
```

## 7. T6：DryRun

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools/replay-patches.ps1 `
  -Base <TEMP_DIR>\phase0-partial -BackupRoot <DSH_BACKUP_DIR> -To DSH-2f -DryRun
```

输出末尾：

```text
[7/7] DSH-2f  <- dsh2f-work/patch.diff
         patch sha256: 851F43D83DABC7569C7D52CBFDB8316A5A4F61E1ED37142264D7913E88F75D33 [OK]

Dry run: no files were modified.
```

**退出码：0。** 文件未被修改（随后 `verify-install -Expected DSH-1c` 仍为 0）。

## 8. T7：负向路径

| 场景 | 命令 | 实际结果 |
| --- | --- | --- |
| Base 不是 pristine 1.0.58 | `replay-patches.ps1 -Base <DSH-1c_COPY> -To DSH-2f` | 退出码 **3**；列出 `unexpected file present: lib/engine/peer-mesh.js` 与 3 个哈希不符 |
| 强行跳过基线检查后补丁被拒 | 同上，加 `-Force` | 退出码 **5**；`error: patch failed: lib/channels/feishu.js:1` / `patch does not apply`，并打印回滚提示 |
| 校验错检查点 | `verify-install.ps1 -PluginDir <DSH-1c_COPY> -Expected DSH-2f` | 退出码 **1**；逐文件 `MISMATCH`（`feishu.js` 恰好相同，显示 `OK`） |
| 回滚 `-From` 与当前态不符 | `rollback-patches.ps1 -Base <DSH-1c_COPY> -From DSH-2f` | 退出码 **3**；拒绝回滚，列出不一致文件与当前哈希 |

> `<DSH-1c_COPY>` 指已经打到 DSH-1c 的临时副本（由 T5 生成）。

## 9. T8：实际安装目录校验

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools/verify-install.ps1 `
  -PluginDir <IM_INSTALL_DIR> -Expected DSH-2f
```

```text
== verify-install: expected DSH-2f ==
dir: <IM_INSTALL_DIR>
package: @michengai/dsh-im-connect@1.0.58

  OK          lib/engine/peer-mesh.js
  OK          lib/engine/router.js
  OK          lib/engine/gateway.js
  OK          lib/engine/chat-commands.js
  OK          lib/channels/feishu.js
  OK          lib/index.js

RESULT: OK (all expected hashes match)
```

**退出码：0。** 与任务给出的 6 个最终哈希逐一相同。

`-Json` 模式同样退出 **0**，报告 `"ok": true`。

## 10. T9：最终哈希比对（任务给定 vs 实测）

| 文件 | 任务给定 / 期望 | 重放自测实测 | 一致 |
| --- | --- | --- | --- |
| `lib/engine/peer-mesh.js` | `B5D0FB8C72E3E6FE463AC82D845AD28FC787F4B0119A6BC1470D6D09EE772CCB` | 同左 | ✅ |
| `lib/engine/router.js` | `32954C6AE7C41565A6CE570327B3067ECCCC778F51F51381574B82C1D50D02DE` | 同左 | ✅ |
| `lib/engine/gateway.js` | `86C05887985EFA14FF44DF8D0712E11DEFBB526E13784CD5305C6CFD618FEC8E` | 同左 | ✅ |
| `lib/engine/chat-commands.js` | `B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA` | 同左 | ✅ |
| `lib/channels/feishu.js` | `E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3` | 同左 | ✅ |
| `lib/index.js` | `E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930` | 同左 | ✅ |

## 11. T10：行尾 / BOM

对 1.0.58 副本、DSH-2f 产物与 8 个补丁逐字节统计：

| 对象 | CRLF | LF-only | BOM |
| --- | --- | --- | --- |
| `lib/engine/router.js`（1.0.58） | 0 | 877 | 无 |
| `lib/engine/router.js`（DSH-2f） | 0 | 1603 行量级 | 无 |
| `dsh1c-work/patch-full-vs-baseline.diff` | 0 | 2064 | 无 |
| `dsh2f-work/patch.diff` | 0 | 176 | 无 |

结论：必须使用 `git -c core.autocrlf=false apply -p1`；本次全部重放在该参数下通过。

对照（故意不带 `-c`）：本机 `git config --system core.autocrlf` 为 `true`，对同一份 pristine 1.0.58 执行 `git apply -p1 dsh1c full` 仍然 **exit 0**，但产物三个文件全部变成 CRLF（`feishu.js` 1812 行、`gateway.js` 2273 行、`peer-mesh.js` 818 行），哈希与 DSH-1c 不符。因此 `-c core.autocrlf=false` 是硬要求，不是习惯。

## 12. T11：脱敏自检

对交付目录与仓库 `migrations/phase0-dsh-bridge/` 的所有 `.md` / `.ps1` 做 grep（大小写不敏感）：

| 检查项 | 命中数 |
| --- | --- |
| 本机用户名 | 0 |
| 用户目录 / 工作区绝对路径 | 0 |
| 系统缓存目录路径 | 0 |
| 真实平台标识（长 ID） | 0 |
| 密钥字段名 | 0 |
| 其它盘符绝对路径 | 0 |
| Unix 用户目录路径 | 0 |

> 说明：测试夹具与文档里的 `oc_x` 是占位符，不是真实 chat id；已单独确认没有真实长 ID。

## 13. 结论

1. 三份脚本在真实 1.0.58 副本上完整跑通：**重放 7 步、回滚 7 步，全部 exit 0**。
2. 终点 6 文件哈希与任务给定值**逐字节一致**；回滚后 `peer-mesh.js` 被删除，其余 5 文件回到 1.0.58 哈希。
3. 仓库内 `migrations/phase0-dsh-bridge/tools/` 的副本重复了 T1/T2/T3，退出码分别为 `0/0/0`。
4. A2 分支可独立重放/回滚；`dsh1c full` 可直接打 pristine 1.0.58。
5. 负向路径退出码符合设计：`3`（基线/当前态不符）、`5`（补丁被拒）、`1`（校验不符）。
6. 本包未发现 CRLF 依赖：所有相关文件 LF、无 BOM；`core.autocrlf=false` 是硬要求。
7. 已知限制：本机用 Windows PowerShell 5.1 实测，未在 PowerShell 7 下复跑；脚本未用 PS7 专属语法。

---

## 14. 第二轮：审计修复（5×P1 + 4×P2）后复测

- **触发**：PR #6 审计意见（5 项 P1 + 4 项 P2）。
- **环境**：同第一轮（Windows PowerShell 5.1.26100.9818；git 2.53.0.windows.1；无 PowerShell 7）。
- **方法**：所有用例都在 `<TEMP_DIR>` 下的 1.0.58 副本上跑，独立 `powershell.exe -NoProfile -File` 进程；用 `$LASTEXITCODE` 判定；需要“坏补丁”的用例把补丁目录复制到 `<TEMP_DIR>` 下的假 `<DSH_BACKUP_DIR>` 再篡改，绝不改动真实备份。
- **脱敏**：命令行与实际输出中的临时路径、git 路径统一替换为占位符；哈希与退出码原样保留。

### 14.1 本轮改动与验证目标

| 审计项 | 修复内容 | 对应验证 |
| --- | --- | --- |
| **P1-1** 补丁校验 fail-open | 补丁 sha256 改为**默认 fail-closed**（apply 前 exit 2）；仅 `-SkipPatchChecksum`（或 `-Force`）可跳过；新增每步「是否动了 6 文件清单以外的文件」检查，覆盖“篡改补丁改别的文件仍 exit 0”的洞 | §14.5 用例 1–3、7 |
| **P1-2** git 顶层逃逸 | 调用 git 前设子进程 `GIT_CEILING_DIRECTORIES = <-Base 的父目录>`；断言 `git rev-parse --show-toplevel` 不存在或等于 `-Base`；追加 `-c core.eol=lf -c core.symlinks=false` | §14.6 |
| **P1-3** 失败回滚提示错误 | `exit 6` 时明确提示「`-Base` 已被该步部分/完整修改」，给出两条恢复路径（整包恢复 / `git apply -R` 该步后再回退）；第 1 步失败不再提示「没有成功补丁」 | §14.5 用例 2–3 |
| **P1-4** PARITY 门禁缺失 | 新增 #27–#31（`/relay` @ 门禁、`[PEER_STOP]`、`DedupStore` 键与三态、空闲轮换、出站洁净度/4000）；§2.4 记忆策略差距；§3.3 场景 B / C-2 / 无串台用例；§3.4 Phase 1 退出清单 | 文档审阅 |
| **P1-5** 真机基线过时 | `MIGRATION.md` §5.2 与 `PARITY.md` §3.2 更新为 2026-12-13 双端四段实测（C-1 / A 重测 / B / C-2 + 主人可写回归）；退出清单列出归档自愈边角、反问+`[DONE]` persona 缺陷、DSH-2 R4/R3/R1/B1 | 文档审阅 |
| **P2-1** cmd.exe 外壳 | 去掉 `cmd.exe /d /c`，改为 `& git @args 2>&1`；参数以数组传递 | §14.7 |
| **P2-2** PS 5.1 细节 | `Get-Content -Raw -Encoding UTF8`；`.ProviderPath`；`Get-FileHash` IO 异常 → exit 2；`Test-Path` 去掉 `-PathType Leaf`；删未用变量 | §14.7 |
| **P2-3** 回滚措辞 | 三处改为「1.0.58 不加载 `peer-mesh-state.json`、不会自动写回 `auto=false`；回滚前先 `/relay off`」（脚本结尾提示 + MIGRATION §0/§3.1/§3.3 + README §3.2） | §14.3 输出、文档审阅 |
| **P2-4** README 细节 | 跨引用 `MIGRATION.md` §2.5；GNU patch fallback 加 `--binary`；注明实测 PS 5.1、PS7 未实测 | §14.8 |

### 14.2 T12：三脚本语法检查（Parser）

```powershell
[System.Management.Automation.Language.Parser]::ParseFile(<file>, [ref]$tokens, [ref]$errors)
```

```text
replay-patches.ps1: PARSE OK
rollback-patches.ps1: PARSE OK
verify-install.ps1: PARSE OK
```

三个脚本随后都以 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File` 实跑（非仅解析）。

### 14.3 T13：完整重放 / 回滚回归（修复后）

重放（7 步，节选；每步新增一条“changed, all expected”）：

```text
== replay-patches: im-connect 1.0.58 -> DSH-2f
git: <GIT_EXE>
git: no enclosing work tree visible from -Base (good).
package: @michengai/dsh-im-connect@1.0.58

Plan: 7 step(s)
  [1/7] DSH-1c  <- dsh1c-work/patch-full-vs-baseline.diff
         patch sha256: A75EA3610B2D0759B99AB582A428C9C80143D77EC36EF2B624651688D88FFBBC [OK]
         may touch: lib/channels/feishu.js, lib/engine/gateway.js, lib/engine/peer-mesh.js
         apply ok; 6/6 file hashes match DSH-1c; 3 file(s) changed, all expected
  ...
  [7/7] DSH-2f  <- dsh2f-work/patch.diff
         patch sha256: 851F43D83DABC7569C7D52CBFDB8316A5A4F61E1ED37142264D7913E88F75D33 [OK]
         may touch: lib/engine/router.js
         apply ok; 6/6 file hashes match DSH-2f; 1 file(s) changed, all expected

Replay complete: 1.0.58 -> DSH-2f
Final SHA-256:
  OK   lib/engine/peer-mesh.js         B5D0FB8C72E3E6FE463AC82D845AD28FC787F4B0119A6BC1470D6D09EE772CCB
  OK   lib/engine/router.js            32954C6AE7C41565A6CE570327B3067ECCCC778F51F51381574B82C1D50D02DE
  OK   lib/engine/gateway.js           86C05887985EFA14FF44DF8D0712E11DEFBB526E13784CD5305C6CFD618FEC8E
  OK   lib/engine/chat-commands.js     B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA
  OK   lib/channels/feishu.js          E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3
  OK   lib/index.js                    E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930
```

**退出码 0。** 随后 `verify-install -Expected DSH-2f` **退出码 0**（6/6 OK）。

回滚（7 步，节选）：

```text
== rollback-patches: DSH-2f -> 1.0.58
git: <GIT_EXE>
git: no enclosing work tree visible from -Base (good).

Plan: 7 reverse step(s)
  [1/7] -DSH-2f  <- dsh2f-work/patch.diff
         patch sha256: 851F43D83DABC7569C7D52CBFDB8316A5A4F61E1ED37142264D7913E88F75D33 [OK]
         may touch: lib/engine/router.js
         reverse ok; 6/6 file hashes match DSH-2e; 1 file(s) changed, all expected
  ...
  [7/7] -DSH-1c  <- dsh1c-work/patch-full-vs-baseline.diff
         reverse ok; 6/6 file hashes match 1.0.58; 3 file(s) changed, all expected

Rollback complete: pristine 1.0.58 hashes verified; lib/engine/peer-mesh.js is absent.

Manual follow-up (state is never deleted by this script):
  2. 1.0.58 does not read peer-mesh-state.json: it does NOT load the file
     and it does NOT rewrite auto_relay_enabled to false by itself.
     Run /relay off (and /relay reset per peer chat) BEFORE rolling back;
     otherwise the stale state file stays on disk until you delete it.
```

**退出码 0。** 回滚后 `verify-install -Expected 1.0.58`：5 个 `OK` + `ABSENT-OK`，**退出码 0**。

A2 分支（本轮补测）：`-To A2` 重放 **退出码 0**（`apply ok; 6/6 file hashes match A2; 2 file(s) changed, all expected`），`-From A2` 回滚 **退出码 0**。

### 14.4 T14：DryRun

`replay-patches.ps1 -To DSH-2f -DryRun` **退出码 0**，打印 7 步计划与每份补丁的 `[OK]`，末尾 `Dry run: no files were modified.`；随后 `verify-install -Expected 1.0.58` 仍 **退出码 0**（未被改动）。

### 14.5 T15：负向路径（fail-closed / exit 5 / exit 6）

| # | 场景 | 实际结果 |
| - | --- | --- |
| 1 | 篡改 `dsh2f-work/patch.diff`（追加一个创建 `lib/evil-extra.txt` 的 hunk，sha 变为 `EA83…A7C3`），默认重放 | **退出码 2**；`Patch checksum mismatch (fail-closed; nothing was applied)`，一次都不 apply；随后 `verify-install -Expected 1.0.58` **退出码 0**（`-Base` 一个字节未改） |
| 2 | 同一篡改补丁 + `-SkipPatchChecksum` | **退出码 6**；6 文件哈希其实**匹配** DSH-2f，但输出 `unexpected change outside DSH-2f: added lib/evil-extra.txt`——第一轮“只校验 6 个 JS 文件”的洞被堵住 |
| 3 | 同上（用例 2）的失败提示 | 打印 `-Base is now PARTIALLY or COMPLETELY modified by DSH-2f` + `Do not assume the previous checkpoint (DSH-2e) is on disk`，并给出 Recovery A（整包恢复）/ Recovery B（`git apply -R` 该步 + `-From DSH-2e`） |
| 4 | 第 1 步 apply 成功但哈希不符（把 `dsh1c` 补丁换成 A2 全量补丁 + `-SkipPatchChecksum`） | **退出码 6**；提示不再出现「No patch has been applied successfully」，而是 `…modified by DSH-1c` / `Do not assume the previous checkpoint (1.0.58) is on disk`；Recovery B 正确写成「撤销第 1 步后回到 1.0.58，无需再回滚」 |
| 5 | 在 A2 状态上 `-Force -To DSH-2f`（第 1 步补丁被拒） | **退出码 5**；git 错误为纯文本（`error: patch failed: …`），**无** PS 5.1 的 `At line … CategoryInfo` 噪声；回滚提示为「没有成功补丁，恢复 1.0.58 副本」（`git apply` 全或无，磁盘未改） |
| 6 | `rollback-patches.ps1 -From DSH-2f` 但 `-Base` 实际是 A2 | **退出码 3**；逐个列出不符文件并打印当前哈希，拒绝回滚 |
| 7 | 回滚时补丁被篡改（真实 DSH-2f 目录 + 篡改补丁目录） | **退出码 2**；`Patch checksum mismatch (fail-closed; nothing was applied)`，未反向任何一步 |
| 8 | 回滚 + `-SkipPatchChecksum`，反向补丁会删掉清单外文件（`lib/evil-extra.txt`） | **退出码 6**；`unexpected change outside -DSH-2f: deleted lib/evil-extra.txt`，并打印 `expected state DSH-2e` 的恢复提示 |

### 14.6 T16：Git 仓库隔离（P1-2）

对照组（**不加** ceiling，模拟修复前的行为）：在 `outer` 仓库的 `outer/sub/base`（一份 1.0.58 副本）里执行

```text
git -c core.autocrlf=false apply -p1 --check <DSH_BACKUP_DIR>\dsh1c-work\patch-full-vs-baseline.diff
control check exit=0
control: peer-mesh.js created? False
```

结论：git 在仓库子目录里按**仓库根**解释补丁路径，`--check` 成功但实际什么都不写——静默失败，正是本项要消除的不确定行为。

修复后（同样的 base，走脚本）：

```text
== replay-patches: im-connect 1.0.58 -> DSH-2f
git: <GIT_EXE>
git: no enclosing work tree visible from -Base (good).
...
Replay complete: 1.0.58 -> DSH-2f
```

**退出码 0**；随后在父仓 `outer` 检查：

```text
porcelain:
?? sub/
diff:
parent keep.txt: parent-repo-file
repo-root lib exists? False
base peer-mesh.js exists? True
```

即：父仓唯一变化是**未跟踪的 `sub/` 目录**（测试副本本身），`git diff` 为空，父仓文件未被改写，补丁全部落在 `-Base` 内。

拒绝路径（断言生效）：把 `-Base` 做成指向仓库根的 junction（`<TEMP_DIR>\linkrepo` → `<TEMP_DIR>\reposub2`，后者是 `git init` 过的仓库）：

```text
== replay-patches: im-connect 1.0.58 -> DSH-2f
git: <GIT_EXE>

FAILED: git resolved a work tree above -Base:
    top-level: <TEMP_DIR>/reposub2
    -Base:     <TEMP_DIR>\linkrepo
refusing to run: applying patches here would rewrite files outside -Base. …
```

**退出码 2**，不是静默继续。

补充实测：`GIT_CEILING_DIRECTORIES` 在本机 Git for Windows 2.53 上按单条 Windows 绝对路径设置即可生效（盘符冒号未破坏解析）；`ceiling = -Base 的父目录` 时，`git rev-parse --show-toplevel` 在“父目录是仓库根”的情况下会失败（被 ceiling 阻断），在“`-Base` 自己是仓库根”的情况下返回 `-Base`（允许）。

### 14.7 T17：PS 5.1 兼容点与 git 调用方式

| 检查点 | 实测 |
| --- | --- |
| `Get-Content -Raw -Encoding UTF8` 读 `package.json` | 正常：`package: @michengai/dsh-im-connect@1.0.58` |
| `.ProviderPath` 解析 `-Base` / `-BackupRoot` / `-PluginDir` | 正常，含尾随分隔符路径（`TrimStart` 归一） |
| `Get-FileHash` IO 异常 → exit 2 | 用独占句柄锁住 `lib/index.js` 后跑 `verify-install`：**退出码 2**，`cannot read/hash file: … because it is being used by another process` |
| `Test-Path` 去掉 `-PathType Leaf` | 6 文件校验/缺失判定行为不变；同名目录会走哈希失败 → exit 2，而不是被当成“文件不存在” |
| 未用变量 | 删除 `Write-CurrentHashes` 的未用 `-Stage` / `$expected`；`Set-StrictMode -Version Latest` 下全流程无未定义变量报错 |
| 直接 `& git @args 2>&1`（无 `cmd.exe`） | 三个脚本实测通过；失败时 git 消息为纯文本（见 §14.5 用例 5）；脚本里无 `cmd.exe` 调用（仅注释提到该词） |
| PS 5.1 原生 stderr 包装成 `ErrorRecord` | 只取 `[string]$item`（错误消息），不再 `Out-String` 输出 `CategoryInfo` 噪声 |
| 子进程环境变量隔离 | `GIT_CEILING_DIRECTORIES` 在 `Invoke-Git` 内设置、`finally` 恢复；每次调用都是独立 `powershell.exe` 进程，父进程环境不受影响 |

### 14.8 T18：脱敏与引用自检

对 `migrations/phase0-dsh-bridge/` 下全部 `.md` / `.ps1` 做 grep（大小写不敏感）：

| 检查项 | 命中数 |
| --- | --- |
| 本机用户名（3 字母账号名） | 0 |
| Windows 用户目录（盘符 + Users） | 0 |
| 任意 Windows 盘符绝对路径 | 0 |
| Unix / macOS 用户目录 | 0 / 0 |
| 真实 `open_id`（`ou_` + ≥10 位） | 0 |
| 真实 `chat_id`（`oc_` + ≥10 位） | 0 |
| `cli_` 应用标识（≥10 位） | 0 |
| `app_secret` / `access_token` / `bearer` 赋值 | 0 |
| `.ps1` 中的非 ASCII 字节 | 0（三个脚本均为纯 ASCII） |

另外确认 README 的跨引用可解析：`MIGRATION.md` §1.1 / §2.5 / §2.7 / §3.3、`PARITY.md` #27–#31 / §3.3 / §3.4 均存在对应小节。

### 14.9 结论（第二轮）

1. **P1-1 已闭环**：篡改补丁默认 exit 2 且零写入；放行时也会因“清单外文件被改”exit 6——第一轮仅校验 6 个 JS 文件的漏洞已堵。
2. **P1-2 已闭环**：外层仓库子目录场景下补丁只落在 `-Base` 内，父仓 `git diff` 为空；外来工作树被断言拒绝（exit 2）。
3. **P1-3 已闭环**：`exit 6` 的提示与实际磁盘状态一致（“已被该步部分/完整修改”），两条恢复路径与第 1 步特例都正确。
4. **P1-4 / P1-5 已闭环（文档）**：`PARITY.md` 增补 #27–#31、§2.4、§3.2–§3.4；`MIGRATION.md` §5.2/§5.4 更新四段实测与 Phase 1 退出清单。
5. **P2 全部落地**：无 `cmd.exe`；`-Encoding UTF8` / `.ProviderPath` / IO→exit 2 / 无 `-PathType Leaf` / 删未用变量；回滚措辞已改正；README 交叉引用与 `--binary` 已补。
6. **回归**：完整重放 7 步、回滚 7 步、A2 分支、DryRun、三份脚本语法检查全部通过，终点 6 文件哈希与第一轮逐字节一致。
7. **未实测**：PowerShell 7（本机未安装）；Linux/macOS（`pwsh`）；GNU `patch -p1 --binary` 手工 fallback；真实 DSH 安装目录（本轮全部在 `<TEMP_DIR>` 副本上跑）。
