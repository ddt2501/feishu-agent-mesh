# DSH 桥接能力矩阵（RFC-003 Phase 0 Parity）

- **目的**：在进入 RFC-003 Phase 1（自研渠道层）之前，把 `@michengai/dsh-im-connect@1.0.58` 的能力面逐项盘清：哪些必须在新桥接里等价实现、哪些可以裁剪、哪些明确不做，以及每项的现有回归证据。
- **范围**：只覆盖 DSH 飞书桥接实际用到的能力面，不是整个多平台插件的功能清单。非飞书渠道只在“可裁剪”行出现。
- **方法**：
  1. 以补丁链的改动文件为边界（`feishu.js` / `peer-mesh.js` / `gateway.js` / `router.js` / `chat-commands.js` / `lib/index.js`），未改动的模块记为“1.0.58 原样”；
  2. 以三套离线测试为证据（A2 58、DSH-1 74、DSH-2f 83），引用用例标题或编号；
  3. 真机证据只采用 2026-12-13 已完成的 C-1 / 场景 A 首轮，未完成项明确标注。
- **配套**：`MIGRATION.md`（基线/重放/回滚）、`README.md`、`SELFTEST.md`。

## 0. 图例

| 处置 | 含义 |
| --- | --- |
| **必须支持** | Phase 1 自研桥接必须提供等价能力；缺失即视为 parity 不通过。 |
| **可裁剪** | 可以不做，或用更小的等价实现替代；不影响接力协议与安全门。 |
| **明确不做** | 有意不实现；若出现需求需另开 RFC，不得在 Phase 1 偷偷扩大范围。 |

测试套件标签：

| 标签 | 文件 | 条数 |
| --- | --- | --- |
| **A2-58** | `a2d-work/test-group-history.mjs` | 58/58 |
| **DSH-1-74** | `dsh1c-work/test-peer-mesh.mjs` | 74/74 |
| **DSH-2f-83** | `dsh2f-work/test-peer-session.mjs` | 83/83（含 DSH-2e 的 77 条） |

> 编号 `#n` 是套件内按文件顺序的用例序号（从 1 开始，含清理用例之外的断言用例）；引用时同时给出标题关键词，避免编号漂移。

---

## 1. 能力矩阵

| # | 能力面 | 1.0.58 现状 | 处置 | DSH 侧结论 | 证据 |
| - | --- | --- | --- | --- | --- |
| 1 | **飞书长连接 / 重连** | `lib/channels/feishu.js` 用 SDK `WSClient` 建长连接，`start({eventDispatcher})`；断线重连由 SDK 负责，插件只做事件分发 | **必须支持** | 自研渠道层必须保留等价的长连接生命周期与断线重连；补丁没有改连接段，行为等同 1.0.58。重连本身无插件级自动化用例，Phase 1 需要补一条（见 §2 风险） | 连接段未被任何补丁改动（`feishu.js` 的 diff 只涉及 handler/身份/群史/发送）；A2-58 / DSH-1-74 / DSH-2f-83 全量回归；真机 C-1 通道可用 |
| 2 | **入站解析与 @ 身份分类** | handler 解析 mention / sender_type，区分 `self`、`peer_bot`（`app` 或 `bot` + app_id 命中）、`unknown_bot`、`group_member`、owner；`normalizeCommandText` 剥行首 `@名字`（含空格 display_name、全角空格、CRLF） | **必须支持** | 必须保留：peer 身份优先于 owner/allowlist；未识别 bot 静默丢弃且不拉群史；命令归一不污染 LLM 原文 | DSH-1-74 #24（含空格名字）、#43–#51（peer/app/bot/unknown）、#56–#60、#64–#68；A2-58 #33/#34/#39（text 不被改写）；DSH-2f-83 #21 |
| 3 | **群史窗口（A2）** | 配置 `group-history.json`（enabled/chats/limit/maxChars）；`im.message.list` 倒序拉取、排除触发消息、名字映射、图片/文件/卡片占位；3s 超时、失败 60s 冷却、按群隔离；整块注入 `msg.groupHistory`，不进 `text` | **必须支持** | peer 回合的 prompt 明确复用 A2 群史块；自研桥接必须保留“历史只进 prompt、不改原文”和失败降级 | A2-58 #1–#8（配置）、#10–#17（格式化）、#21–#31（拉取/超时/冷却）、#32–#49（注入/合并/私有群不拉）、#50–#57（Card 2.0 列表）；DSH-2f-83 #21 |
| 4 | **5s merge 窗口** | `SessionMerger` 把同一会话短时间内的多条消息合成一条；有群史时取最新来源的 `groupHistory`，块头只注入一次 | **必须支持**（人类消息） | 人类消息保留合并窗口；**peer 回合绕过 merge**，直接 `followup(..., 'queue')`，避免接力被 5s 缓冲拖慢或串台 | A2-58 #35–#49（组合语义、flushed 路径、换发言人提前 flush、只读一次 `groupHistory`）；DSH-2f-83 #21（peer 直接提交） |
| 5 | **主人命令集** | `chat-commands.js`：`/menu`、`/new`（`/clear`）、`/status`、`/stop`、`/sessions`、`/session`、`/unbind`（`/mute` `/unmute`）、`/workspaces`、`/model`、`/preset`、`/queue`、`/rename`、`/fork`、`/history`、`/goal`、`/export`、`/help` 等 | **必须支持** | 主人侧命令必须保留；DSH-2b/2c 只加了 peer 过滤（`/sessions` 不列 peer、`/session <peer>` 拒绝切换），没有删命令 | `chat-commands.js` 仅被 DSH-2b/2c 改动（peer 过滤）；DSH-2f-83 #42（`/sessions` 过滤、`/session` 拒绝）、#53（归档后仍拒绝）；DSH-1-74 #65（`@双端 /stop` 进命令路径）、#66（owner ≠ allowlist） |
| 6 | **`/relay` 命令族** | `gateway.js`：owner 可用 `/relay on|off|status|reset`；非 owner 明确拒绝；peer 发 `/relay` 静默；`on` 五项校验后才置 `auto=true` | **必须支持** | 自研桥接必须保留：唯一 true 入口、逐项 ❌ 回报、失败无条件回落、reset 的 owner 限制与归档兜底 | DSH-2f-83 #10–#16（非 owner/五项失败/成功/off/status）、#34–#39、#44–#49、#53、#77–#82（reset、归档重建） |
| 7 | **审批 broker** | `engine/approval.js`：`ApprovalBroker`，等待上限 5 分钟；处理宿主 approval 事件并回发到聊天 | **必须支持**（主人会话） | 主人会话的审批链路不能丢；peer 会话 `approval=never`，且 im-peer 工具面不含审批/exec 工具，正常不会触发 | `approval.js` 未被任何补丁改动；DSH-2f-83 #33–#36（只读/工具视图）、#46–#48（白名单/guard）、#60（approval 监听器收口）；RFC-003 §5.2 |
| 8 | **user questions** | `engine/question.js`：`QuestionBroker` 把宿主提问格式化后发到聊天，收集回答 | **必须支持**（主人会话） | 主人会话保留；peer 会话不含 `tool-ask-user`，不应向群里反问（真机场景 A 的“反问 + DONE”是提示词缺陷，不是 question broker 行为） | `question.js` 未被补丁改动；DSH-2f-83 #35（im-peer 工具视图校验）、#46（白名单）、#60（user-questions 监听器收口）；MIGRATION §5.2 |
| 9 | **deferred 补发** | `engine/deferred-delivery.js`：失败/未确认的投递落 `deferred-delivery.json`，30s 巡检补发；区分 `rejected` / `unknown` | **必须支持**（人类消息） | 人类消息保留补发；**peer 回合不走 deferred**（直接 followup + 只读会话事件回传），避免半截话/重复回传 | `deferred-delivery.js` 未被补丁改动；DSH-2f-83 #21（peer 直接提交）、#26–#31（busy/inbox/发送失败/异常收口） |
| 10 | **progress / stream** | `message-progress.js`（typing 心跳、进度行）、`reply-stream.js`（assistant 文本增量、占位消息复用） | **必须支持**（人类消息） | 主人会话保留；peer 回合只回最终文本 + `card_report`，`segmentInstruction` 对 peer 返回空，不拆条、不推进度 | `message-progress.js` / `reply-stream.js` 未被补丁改动；DSH-2f-83 #21/#25（peer 纯文本、segment 为空、系统提示段只对 peer 非空） |
| 11 | **卡片 / 图片 / 文件出站** | `feishu.js` 发送层支持 text / interactive card / image / file；`file-delivery.js` 处理附件；入站支持卡片文本抽取（A2） | **必须支持**（渠道能力） | 主人会话的出站能力保留；**peer 出站只允许 `text_relay` / `card_report`**，禁止发图、发文件、改外部系统（RFC-003 §5.2） | `file-delivery.js` / `image-input.js` 未被补丁改动；DSH-1-74 #32–#42（text/PEER_STOP/card_report/too_long）、DSH-2f-83 #23（`[DONE]`/超长走卡片）；A2-58 #13–#14/#50–#57（入站卡片） |
| 12 | **thread（话题）会话** | 话题 chatId 形如 `oc_x:om_y`；发送用完整 chatId，状态/计数用 `baseChatId`；peer 会话按 base 归一到 `oc_x#peer` | **必须支持** | 自研桥接必须保留话题归一与“同一群共享 peer 会话”；普通会话仍按话题区分 | DSH-1-74 #47（话题停火帧按 base 命中）、#64（话题停火状态只落 base）、#73（出站用话题、状态用 base）；DSH-2f-83 #4（`peerChatId` 归一、`isPeerChatId` 只认后缀） |
| 13 | **会话绑定 / 恢复 / 归档** | `SessionMapStore` + `SessionRouter`：`<channel>:<kind>:<chatId>` → sessionId；绑定、resume、rotating、归档记录 `history:<old>`；peer 记录带 `role/muted/permission/agentPreset` | **必须支持** | 自研桥接必须实现等价绑定与恢复；peer 恢复失败/已归档必须 fail-closed 或走 §20 重建，**绝不**回落到频道全权档 | DSH-2f-83 #5–#9（创建/恢复/权限写失败）、#39（profile 不符拒绝 resume）、#49–#55（reset/篡改/role=master）、#70–#71（adopted/synthetic） |
| 14 | **入站去重** | `seen-store.js`：按 `message_id` 有界去重，重放同一事件不重复推理、不累加计数 | **必须支持** | 自研桥接必须保留按 message_id 去重；peer 与人类消息同一口径 | `seen-store.js` 未被补丁改动；DSH-1-74 #55（重放同一 `message_id` 不重复触发/不累加） |
| 15 | **出站投递历史 / 去重** | `delivery-history.js`：记录已投递片段，配合 deferred 避免重复发送 | **必须支持** | 人类消息的补发去重必须保留；peer 回合不走 deferred，但 text_relay 仍需幂等边界 | `delivery-history.js` 未被补丁改动；由 A2-58 / DSH-1-74 / DSH-2f-83 全量回归兜底；无 peer 专项用例（风险见 §2） |
| 16 | **按键串行队列** | `keyed-queue.js`：同一 channel/chat 串行，不同 chat 并行 | **必须支持** | 自研桥接必须保留按频道串行；peer 回合额外有“上一轮未结束则忽略本轮”的串行锁 | `keyed-queue.js` 未被补丁改动；DSH-2f-83 #26–#29（busy/inbox/并发只提交一条）、#56–#59、#63–#66、#73–#74（turn 绑定/乱序/超时） |
| 17 | **诊断 API** | `channels/diagnostics.js`：`probe()` / `diagnosticJson()`，限制重定向/回包大小，做平台连通性诊断（设置页/二维码） | **可裁剪** | 不影响接力协议与安全门；Phase 1 可只保留最小连通性诊断，或先不做，后续按运维需要补 | `diagnostics.js` 未被任何补丁改动；三套 peer/A2 测试均不覆盖（属于设置页 UI 能力） |
| 18 | **peer 只读会话四条断言** | DSH-2：独立 `oc_x#peer` 会话，`im-peer` preset + `peer-readonly`（sandbox=read-only、approval=never、无 exec/审批/发图工具、guard deny-all 兜底） | **必须支持** | 四条断言一条不能降：工具面为空或 guard deny-all、`sandbox=read-only`、`approval=never`、出站仅文本 | DSH-2f-83 #1–#9（profile/权限/preset/写失败）、#33–#36（工具视图/guard/语义解析）、#46–#48（白名单/guard 不可用）、#67–#69（完整包名/guard dispose）；RFC-003 §5.2 |
| 19 | **peer 回合串行与抢占防护** | `peerTurns` 绑定 claimed turn；busy/inbox 不提交；stray/乱序 turn 丢弃；grace 与 turn/end watchdog；人工注入（steer/next-step/手动 prompt）污染则中止 | **必须支持** | 自研桥接必须保留 turn 级绑定与超时收口；否则会把别人的 turn 回传给对端 | DSH-2f-83 #26–#31、#56–#59、#63–#66、#72–#74；DSH-2d/2e 的 watchdog 用例已并入 2f 套件 |
| 20 | **归档 peer 自动重建** | DSH-2f：`getOrCreatePeerNow` 检测宿主归档 → dispose 残留 live → 同 profile 重建 → 三项实测（permission/preset/guard）→ 替换记录，旧记录进 `history:<old>`，一行日志；失败 fail-closed | **必须支持** | 自研桥接必须能在宿主归档后自愈，且失败时绝不把回合投进归档会话 | DSH-2f-83 #77（F1）、#78（F2）、#81（F5 权限写失败）、#82（F6 guard 缺失）；#79/#80（reset 归档/非归档边界） |
| 21 | **peer-relay 记忆隔离** | peer 回合的 user message 写 `source.kind='peer-relay'`；宿主记忆插件只把 `'user'` / `null` 当真人，peer 会话整会话跳过 | **必须支持** | 必须保留来源类型与“策略表单点决策”；自研桥接不得把 peer 文本写成 `'user'`，也不得在适配器里散落内联判断 | DSH-2f-83 #21（断言 `source.kind=peer-relay`）；DSH-2 交付 §4 的记忆插件过滤点核实；RFC-003 §5.1 |
| 22 | **非飞书渠道** | 同一插件还支持 Telegram / Discord / Slack / 企业微信 / 微信 / QQ / 钉钉，含各自 sender / markdown / 二维码 | **可裁剪** | DSH 桥接只需要飞书；自研渠道层不要求复刻其它平台。补丁也从未触碰这些文件 | 补丁只改 `lib/channels/feishu.js`（及 engine 层）；`channels/{telegram,discord,slack,wecom,weixin,qq,dingtalk}.js` 均未改 |
| 23 | **中心化调度 / 跨进程并发** | 插件按单进程宿主设计；同一 profile 的多进程并写不在保证范围 | **明确不做** | RFC-003 非目标：不引入中心化网关；两侧各自宿主内运行。Phase 1 不得为此扩大范围 | RFC-003 §2.2；DSH-2f 交付 §6 第 7 条（单进程/串行锁边界） |
| 24 | **peer 会话人工切换 / 手动 prompt** | DSH-2b/2f：`/sessions` 过滤 peer、`/session <peer>` 拒绝；peer 会话 muted；运维规则禁止手动 prompt / 关闭 proactive | **明确不做** | peer 会话只服务接力，不接收人工消息、不作为可切换会话；自研桥接保持同一硬边界 | DSH-2f-83 #42、#53；DSH-2b 交付 §7（运维规则） |
| 25 | **adopted / synthetic peer 的归档重建** | 插件无真实 disposer 的 adopted 句柄：归档后 reset/重建均 fail-closed，需人工清记录 | **明确不做** | 刻意不做“假装释放再重建”；这类记录保持 fail-closed，宁可人工处理也不冒险把回合投进错误会话 | DSH-2f-83 #70（R5 adopted 校验）、#71（synthetic reset 拒绝）；DSH-2f 交付 §6 第 5 条 |
| 26 | **peer 出站发图 / 发文件 / 改外部系统** | 渠道层本身支持发图/文件；peer 会话被限制为纯文本 | **明确不做** | RFC-003 §5.2 明确禁止 peer 出站发图/发文件/修改外部系统；Phase 1 若“顺手支持”即视为降低安全门 | DSH-2f-83 #23（只 text/card_report）、#33–#36（工具视图白名单）、#46–#48；RFC-003 §5.2 |

---

## 2. 裁剪与保留建议（给 Phase 1 的输入）

### 2.1 必须原样保留的“硬边界”

1. **只读会话四断言**（#18）：工具面/guard、sandbox、approval、出站文本，一条都不能少。
2. **auto 唯一 true 入口**（#6）：只有 owner `/relay on` 五项校验后才能置 true；启动/配置变更/停火/熔断一律回落 false。
3. **peer 身份优先**（#2）：peer 即使同时在 owner/allowlist 里也按 peer 静默处理。
4. **turn 级绑定**（#19）：只回传本回合 claimed turn 的正文；人工注入污染立即中止。
5. **记忆隔离**（#21）：`source.kind='peer-relay'`，不得回落成 `'user'`。
6. **归档自愈与 fail-closed**（#20/#25）：能重建才重建，校验不过就停，不投递到归档会话。

### 2.2 可以裁剪的部分

- **诊断 API**（#17）：设置页/二维码连通性，不影响协议正确性；可按运维需要延后。
- **非飞书渠道**（#22）：Phase 1 只做飞书，其它平台不移植、不保留工厂分支。
- **peer 侧的 progress/stream、merge、deferred**（#4/#9/#10 的 peer 分支）：peer 回合本来就绕过它们，自研桥接不需要为 peer 复刻。

### 2.3 明确不做的部分

- 中心化调度/跨进程并发（#23）。
- peer 会话人工切换/手动 prompt（#24）。
- adopted/synthetic 归档重建（#25）。
- peer 出站发图/发文件/改外部系统（#26）。

---

## 3. 证据缺口与 Phase 1 必须补的回归

现有三套测试是**离线 + mock 宿主**，以下能力没有直接自动化证据，Phase 1 必须补：

| 能力 | 缺口 | 建议用例 |
| --- | --- | --- |
| 长连接/重连（#1） | 无插件级断线重连用例；依赖 SDK 行为 | 模拟 WS 断开/重连，断言事件不漏、去重仍生效 |
| 出站投递历史/去重（#15） | 无 peer 专项；人类路径靠全量回归 | 重复投递同一片段的幂等断言；deferred 补发不重复 |
| 诊断 API（#17） | 无测试；可裁剪 | 若保留：timeout/redirect/大小上限的负向用例 |
| 真机归档时序（#20） | mock 的 `archiveSession` 只 push 数组，真实宿主时序未知 | 重启后归档一个 peer 会话，再 `/relay on`，观察一行 `已重建` 日志 |
| 记忆隔离（#21） | 只验证 `source.kind` 写入；未跑真实 ingest | 用真实记忆插件 ingest 跑 peer 会话，断言 `skippedNoHuman` |
| 提示词边界（#8/#10） | 场景 A 出现“反问 + [DONE]”；无自动化 | 真机 A/B/C 重跑，断言反问后不出现 `[DONE]` |

---

## 4. Phase 0 签字门

### 4.1 Phase 0 交付核对

| 交付项 | 状态 |
| --- | --- |
| 基线版本与 6 文件终点哈希 | ✅ `MIGRATION.md` §1.3 |
| 补丁链、改动文件、文件级前后 sha256 | ✅ `MIGRATION.md` §1.1 / §1.2 |
| 完整 diff 与补丁 sha256 | ✅ 补丁在私有 `<DSH_BACKUP_DIR>`，哈希见 §1.1（不随仓库分发） |
| 重放命令（脚本 + 手工等价） | ✅ `MIGRATION.md` §2；`tools/replay-patches.ps1` |
| 回滚口径（反向 + 重启 + auto 回落 + state） | ✅ `MIGRATION.md` §3；`tools/rollback-patches.ps1` |
| 会话连续性（key / 归档重建 / reset 放行） | ✅ `MIGRATION.md` §4 |
| 能力矩阵（本表） | ✅ 本文 §1 |
| 真机 B / C-2 | ⏳ 未完成 |
| 三方签字 | ⏳ 见下表 |

> RFC-003 要求：**本矩阵未签字，不进入 Phase 1**。签字表示认可“必须支持/可裁剪/明确不做”的划分，而不是认可现有实现完美。

| 角色 | 姓名 / 账号 | 结论 | 日期 |
| --- | --- | --- | --- |
| DSH 侧负责人 |  | ☐ 同意 / ☐ 有保留 |  |
| AGY 侧负责人 |  | ☐ 同意 / ☐ 有保留 |  |
| 协议评审 |  | ☐ 同意 / ☐ 有保留 |  |

**保留意见 / 待办**：

- 真机 B / C-2 未跑完（MIGRATION §5.2），签字前需补。
- 场景 A 的“反问 + [DONE]”提示词缺陷需在 Phase 1 前修掉或明确降级口径。
- 长连接重连、出站去重、真实 ingest 三处证据缺口见 §3。

---

## 5. 与 RFC-003 开放问题的对应

| RFC-003 问题 | 本文回答 |
| --- | --- |
| Q5：现有 im-connect 补丁的基线版本、改动文件清单与重放命令 | 基线 `1.0.58`；补丁链与文件级 sha256 见 `MIGRATION.md` §1；重放/回滚命令见 §2/§3；脚本见 `tools/` |
| Q4：除 `peer-relay` 外是否还有其它来源类型 | 现有策略表已有 `user` / `peer-relay` / `system` / `schedule` / `proactive`；Phase 1 沿用，不新增（#21） |
| Q1–Q3（代码归属/进程模型） | 不在 Phase 0 范围；本矩阵只约束能力面 |
