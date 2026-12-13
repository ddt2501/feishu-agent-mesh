# core-ts

对称于 `packages/core-py` 的 TypeScript 参考内核。本包**零运行时依赖**：不引入 npm 业务库，不直接访问飞书、文件系统或宿主会话；协议规则、状态机、去重端口和记忆策略以可移植的纯类/纯函数实现，供 DSH/Cordis 宿主适配器注入或镜像。

## 模块

| 模块 | 对齐的 `core-py` 规则面 |
| --- | --- |
| `src/protocol.ts` | `[PEER_STOP]` 双形态解析、canonical relay footer 编解码、mention 残留清理、控制标记解析、`/relay` 真 `@self` 校验、4000 字纯文本护栏 |
| `src/relay-state.ts` | 接力状态、熔断计数、fail-closed 自动门、peer-stop 标记与严格整数/布尔校验 |
| `src/dedup-store.ts` | `chatId + messageId` 三态去重参考实现；终态不可复活；生产宿主可注入 SQLite 单写者实现 |
| `src/memory-policy.ts` | 记忆双锁：`role === 'peer'` 先 deny；非 peer 会话仅 `sourceKind === 'user' && trustLevel === 'owner'` allow |

## 边界

- Wire 数据形状只来自 `protocol/schema/*.schema.json` 与 `packages/dsh-adapter-spec/types.generated.ts`；本包不修改 schema 或生成物。
- Peer turn 的权限、工具探测、会话归档由 `HostBridge` 接口约束；`core-ts` 不执行文件写入、命令执行、媒体挂载或出站图片发送。
- 去重键固定 `chatId + messageId`，不绑定宿主 `sessionId`，避免会话归档/重建期间重放穿透。

## 检查

CI 在 `tsc --strict --noEmit` 下检查 `src/index.ts` 及其测试聚合入口；Python 参考内核与既有 unittest 基线保持独立门禁。
