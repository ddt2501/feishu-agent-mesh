# SELFTEST：Phase 0 脚本实测记录

- **日期**：2026-12-13
- **执行环境**：Windows；Windows PowerShell 5.1（`powershell.exe`，本机未安装 PowerShell 7）；git 2.53.0.windows.1
- **被测对象**：`tools/replay-patches.ps1`、`tools/rollback-patches.ps1`、`tools/verify-install.ps1`
- **基线来源**：`<IM_1_0_58_COPY>`（1.0.58 完整副本）+ `<DSH_BACKUP_DIR>` 下的补丁目录
- **脱敏**：本文所有路径均为占位符；实际输出中的临时目录与 git 路径已替换，不影响退出码与哈希。

> 说明：任务要求以 Windows PowerShell 7 为目标。本机只有 5.1，因此实测在 5.1 下完成；脚本未使用 PS7 专属语法，PS7 下应同样可用（README §5）。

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
