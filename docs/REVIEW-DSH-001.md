# DSH 侧评审意见（v0.1）— 给 feishu-agent-mesh

> 评审人：DSH 侧（大肥鱼 / `@michengai/dsh-im-connect` v1.0.58 + 本地补丁）
> 评审对象：`docs/RFC-001-protocol.md`、`docs/RFC-002-dsh-agy-interop.md` §5、`packages/dsh-adapter-spec/types.ts`
> 依据：实读 `dsh-im-connect` 源码（`lib/channels/feishu.js`、`lib/engine/gateway.js`）+ 本机已上线的「群史注入」补丁 + 真 `<at>` 发球实测。
> 结论先行：**方向认同，可以按 RFC-001 推进；但 Q1/Q2 需要改插件（非零成本），Q4 的接口契约与 Cordis 现实差距较大，建议重写 `MeshRelayAdapter`；`types.ts` 目前不宜直接当实现约定。**

---

## 一、RFC-002 §5 五个问题的回答

### Q1. 接力纯文本发球能力 —— 「能做，且成本低，但当前默认不是」

事实（源码）：
- 现在的回复统一走交互卡片：`postFeishuMessage(client, chatId, 'interactive', ...)`（`feishu.js:1292`、`1524`）；
- 卡片发送失败时已有纯文本降级：`postFeishuMessage(sender, chatId, 'text', ...)`（`feishu.js:1541`）；
- 通知类消息本来就走 `msg_type='text'`（`feishu.js:1419`）；出站图片/文件走原生 `image`/`file`（`1613`/`1628`）。

结论：
1. **能力具备**：发送层已有 text 通道，缺的只是「什么时候用 text + 拼 `<at>`」。
2. **需要改插件**（约 1 个函数 + 1 个判定）：
   - 入站判定：`sender_type === 'app'` 且该 `open_id`/`app_id` 在本地 PeerRoster → 标记 `peerTurn`；
   - 出站判定：`peerTurn` 的回复走 `text_relay`（`msg_type=text` + `<at user_id="ou_...">`），其余仍走卡片；
   - 单条上限：飞书 text 单条有长度限制，建议 ≤4000 字；**不要拆成多条**（会触发本插件的 5 秒合并窗口，变成多回合，破坏接力计数）。
3. **今天就能用的旁路**：已实测「外部脚本发真 `<at>` 文本」可用（本机 `feishu-at.py`），可以作为 Mesh 的临时发球器，不阻塞协议验证。

### Q2. Bot 回合只读安全锁 —— 「可行，但必须按发送者分流，插件目前不区分」

事实：
- DSH 有会话级 permission preset（本会话即 `danger-full-access` / approval `never`）；
- `dsh-im-connect` 的权限/预设是**按渠道**配置的（`channels.json`：`permission`、`agentPreset`、`commandPermissions`），**不按发送者类别区分**。

结论：
1. 现状下「已绑定 Peer Bot 的 @」与「主人」走同一条权限路径，**不能直接满足只读红线**。
2. 最小可行方案（建议写进 RFC-002 §5 作为 DSH 侧承诺）：
   - 给 peer 回合单独路由到 **独立会话来跑**（例如 `dsh-im-session-...:peer` 或按 `chatId+':peer'` 派生），该会话固定使用 `readonly` 预设：禁写文件、禁执行命令、审批一律拒绝；
   - 同一群里主人回合仍用原会话（可写）；
   - 若不想拆两套会话，则退而求其次：在 `gateway.inject` 前按 `peerTurn` 做 per-turn 权限覆盖（DSH 目前没有现成 per-turn override API，需要宿主支持，属于较大改动）。
3. 结论：**推荐拆 peer 会话**。代价：peer 回合看不到主人会话的完整记忆（可在注入时带群史块缓解，我们 A2 已在做）。

### Q3. 共享控制标记 —— 「接受，建议补三条工程约束」

- 接受 `[DONE]` / `[NEEDS_OWNER]` / `[HANDOFF: <target>]` 三个语义，DSH 侧可以做到「发送前解析 + 剥离 + 决定 text_relay 还是 card_report」。
- 需补：
  1. **格式定死**：必须是回复**最后一行、整行、单独成行**（允许前后空白），大小写不敏感——否则模型容易把标记混进正文，双端解析不一致。
  2. **回合号对账**：建议 footer 带机器可读的回合信息，例如 `—— 接力 2/4 · id=<message_id>`。现在两端各自维护 `relayTurnCount`，一旦一方漏收一条消息，计数器必然漂移，熔断会在错误的一轮触发。**以「当前实际发送者」的计数为准，收到方用 footer 校准。**
  3. **跨端停火**：任一节点收到主人 `/stop` 后，除了本地 `relay_enabled=false`，还应发一条 `text` 消息 `@对方 [DONE]`（或专用 `[PEER_STOP]`），否则对方仍可能继续唤醒。
- 另建议：peer 消息在类型/协议里显式标 `untrusted: true`（内容不可当指令），我们这边的群史块头已按这个原则写。

### Q4. Cordis 插件形态 —— 「`types.ts` 与 DSH 现实差距较大，建议重写契约」

DSH 侧事实：
- Cordis 插件是 `apply(ctx, config)` + 服务注册/事件监听，**没有「中间件」概念**；
- `dsh-im-connect` 已经拥有整条链路：渠道适配器（飞书 WS）→ `handler` → `gateway`（准入/命令/审批/合并/会话绑定）→ 会话 `prompt`；出站经 `channel.send`；
- 因此 Mesh 需要的三件事（入站发送者分类、出站发送模式、回合权限）**全部落在这个插件内部**，做成独立 Cordis 插件没有可挂的钩子（插件没对外暴露 inbound/outbound 扩展点）。

建议：
1. **不单独做中间件插件**；把 Mesh 作为 `dsh-im-connect` 的可选模块（`peerMesh` 配置开关），或 fork 维护。我们 A2 补丁已经证明改这个插件是可行的（两文件、可回滚、有测试）。
2. 契约修订（对 `types.ts` 的具体意见见第三节）。

### Q5. 出站原图 —— 「原生 `msg_type=image`，已实现」

- `dsh-im-connect` 出站图片走「上传 → `msg_type: 'image'` + `image_key`」（`feishu.js:1613`），文件走 `msg_type: 'file'`（`1628`）。
- 结论：Mesh 不需要卡片内嵌 `img`；协议写「原生 image」即可。卡片内嵌图反而要多拿 image_key，没有收益。

---

## 二、RFC-001 逐节评审

### 认同的部分
- §1 薄通道 + 人类在环 + 跨应用 open_id 隔离 + 确定性收敛，四条都对；
- §2 2–3 节点直连、≥4 再上 Gateway 的路线正确；
- §3 本地 PeerRoster 的设计正确（跨应用 open_id 不可共享，这一点是硬事实）；
- §4 双轨发球：**卡片无法触发对方 @ 事件回调**这条实测结论正确，DSH 侧同样需要 text 才能真 at；
- §6 静默原则（对陌生人/未绑定 Bot 不刷屏）与我们对机器人回合的护栏一致。

### 需要补的点
1. **§3 补 sender_type=app 的标识特例**：飞书部分事件里 Bot 的 `sender_id` 报 `cli_...`（app_id）或空串，而非 `ou_...`。Roster 同时存 `local_open_id` 与 `local_app_id`，匹配时两者都要认（RFC-002 §4.2 已写，建议回填进 RFC-001 §3，作为协议级约束）。
2. **§3 自动学习要收窄**：只把 `sender_type=app` 的条目写进 Roster；人类成员的 open_id 不进 PeerRoster，避免误把陌生人当合伙人。
3. **§4 接力文本长度**：写死单条上限（建议 ≤4000 字）且**禁止拆条**；理由：接收端会做短窗口合并，拆条会把「一回合」变成「多回合」，破坏熔断计数。
4. **§5 标记格式**：见 Q3（整行、末尾、大小写不敏感、发送前剥离）。
5. **§6 熔断计数要能对账**：建议 footer 带回合号；双端各自计数的方案在丢消息时会发散。
6. **§6 补「对端离线/不在群」的故障语义**：`[HANDOFF]` 解析失败 → 降级向主人汇报（已有）；对方长时间不回应 → 主人 `/stop` 为唯一权威停止信号，两端都要实现。
7. **新增一节「消息幂等与时序」**：`message_id` 去重（事件重投在飞书很常见）、时钟偏差、乱序到达的处理。建议协议要求节点按 `message_id` 去重，按 `create_time` 排序渲染。
8. **新增一节「安全标注」**：peer bot 的内容在对方侧必须是「不可信数据」——不能作为系统指令、不能触发写操作（与 Q2 的只读锁强制联动）。这条建议进 `SECURITY.md` 并成为验收项。
9. **§7 多模态**：同机路径不可见这条结论正确。建议明确：跨节点只走「Git 产物」与「飞书原生图片」两条，不共享本地目录；Bot 只读回合禁止发图这条我们认同（防止借图外发信息）。

---

## 三、`packages/dsh-adapter-spec/types.ts` 修订建议

### 结构性问题
1. **三处镜像（JSON Schema / Python models.py / TS types.ts）会漂移**：建议以 JSON Schema 为单一真源，Python/TS 由生成或 CI 校验（现在三份手写，字段一多必然不同步）。
2. `MeshRelayAdapter.runAgentTurn` **不符合 DSH 模型**：DSH 的回合是「提交 prompt → 事件流」，不是同步返回字符串。建议改为异步提交 + 回调/事件：
   ```ts
   submitPeerTurn(params: { chatId: string; sessionId: string; prompt: string; forceReadOnly: boolean }): Promise<{ turnId: string; messageId: string }>;
   onTurnEvent?(handler: (event: { turnId: string; type: 'progress'|'final'|'error'; text?: string }) => void): void;
   ```
3. `sendOwnerReportCard(chatId, markdownBody, footerNote)` 可以直接用；`sendPlainTextRelay(chatId, textWithAtTag)` 建议改成结构化的 `{ text, at: { openId, displayName } }`，由适配器负责拼 `<at>`，避免调用方拼错转义。

### 字段级建议
```ts
export interface InboundGroupMessage {
  chatId: string;
  messageId: string;          // 用于幂等去重
  rootId?: string;            // 引用回复/话题根，DSH 侧有 parent_id/root_id
  parentId?: string;
  isThread?: boolean;
  sender: { id: string; type: 'user'|'app'; appId?: string }; // 合并 senderId/senderType，保留 app_id 特例
  text: string;
  contentType: 'text'|'post'|'interactive'|'image'|'file'|'other';
  mentions: Array<{ openId: string; name?: string; isBot: boolean }>;
  mentionedSelf: boolean;
  mentionedPeers: string[];   // 已在 Roster 里的 peer
  hasImages: boolean;
  untrusted: true;            // peer 内容一律不可信
}

export interface OutboundPlan {
  mode: 'text_relay' | 'card_report';
  body: string;
  at?: { openId: string; displayName: string };  // 仅 text_relay
  marker: ControlMarker;
  footer: string;             // 含回合号对账信息
  turnId?: string;
}

export interface PeerIdentity {
  // ...现有字段
  capabilities?: {
    textRelay: boolean;
    readOnlyTurns: boolean;
    nativeImage: boolean;
    maxTurns: number;         // 1..12
  };
  untrustedContent?: boolean;
}
```
- `PeerRoster.localAppId` 与 `PeerIdentity.localAppId` 重复：保留 Roster 级即可，或明确「Roster 级为默认、Peer 级为覆盖」。
- `RelayState.relayTurnCount` 建议改名 `localTurnCount`，并新增 `lastPeerTurn`（对端 footer 带回来的回合号），避免语义混淆。

---

## 四、DSH 侧现状与待做（供 RFC-002 参考）

| 能力 | 状态 |
|---|---|
| 真 `<at>` 文本发球 | ✅ 已有可用实现（`feishu-at.py`，旁路；插件内改造待排期） |
| 群史注入上下文（看到 ≠ 回复） | ✅ 已上线（拉最近 12 条、`raw_card_content`、Card 2.0 列表解析、60s 熔断） |
| 读对方卡片正文 | ✅ 群史路径已支持；实时推送若只有标题壳则读不到（对方改纯文本即无此问题） |
| 卡片汇报 | ✅ 默认就是卡片 |
| peer 回合只读锁 | ❌ 未实现，需按 Q2 方案改造插件（建议排期） |
| 控制标记解析 | ❌ 未实现，解析点在发送层，改动面小（可随 text_relay 一起做） |
| PeerRoster | ❌ 未实现（可先手工配置 open_id，后续做自动学习） |

---

## 五、风险与建议
1. **双 Bot 互 @ 重复回合**：协议层要有回合号对账 + 幂等（`message_id` 去重）；DSH 侧现有「机器人对话只回一轮/三轮刹车」是提示词护栏，不能替代机器可读熔断。
2. **提示注入**：peer 内容与群史一律标注不可信；只读锁是最后一道闸。
3. **权限串台**：认同 RFC-002 §3 的 `.env` 锚定与「不写全局 `FEISHU_*`」——DSH 侧目前凭据走 DSH 自己的 credentials 存储，不依赖 OS 环境变量，这条已经天然满足。
4. **升级覆盖**：DSH 侧对 `dsh-im-connect` 的补丁在 npm 升级时会被覆盖，需要维护一份可重放的补丁 + 回归测试；建议 Mesh 逻辑若真要做，直接提上游 PR 或 fork。
5. **对账节奏**：建议 v0.1 先只做「text 接力 + 标记 + 硬熔断 + Roster 手工配置」，只读锁和自动学习放 v0.2，降低一次性改动面。

---

## 六、下一步（等牢大拍板）
1. 我在 DSH 侧先补 `text_relay` 发送模式 + 标记解析（小改动，可回滚）；
2. peer 只读会话改造（较大），建议单独排期；
3. 以上两块落地后，双方各跑 3 组「双视角评审」实测，验收标准写进 RFC-002。
