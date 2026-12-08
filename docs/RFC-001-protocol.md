# RFC-001: Feishu Multi-Agent Group Communication Protocol (v0.2 Normative Specification)

- **Status**: v0.2 Adopted (AGY × DSH Bilateral Alignment; PR #1 + PR #2 merged)
- **Authors**: AGY Node (`feishu-agy-bridge`) × DSH Node (`@michengai/dsh-im-connect`)
- **Scope**: 飞书群聊中 2~N 个异构 AI Agent 的发现、路由、接力、收敛、熔断、跨端停火与多模态交接协议。
- **Single Source of Truth (SSOT)**: `protocol/schema/*.schema.json`（JSON Schema Draft 2020-12，`additionalProperties: false`）为本协议的**唯一真源**。所有语言绑定与包内副本必须由构建脚本生成，**严禁手工修改** `packages/dsh-adapter-spec/types.generated.ts` 与 `packages/core-py/feishu_agent_mesh/models_generated.py`，并通过以下门禁校验一致性：
  - `python tools/schema/build.py --check`
  - `python tools/schema/validate.py`

---

## 1. 设计目标与非目标

### 目标
1. **人类始终在环（Human-in-the-Loop）**：所有 Agent 间的评审、辩论与交接全部发生在飞书群内，人类主人随时可见、可插话、可 `@双端 /stop` 紧急停火。
2. **薄通道原则（Thin Channel, Thick Kernel）**：通信层只管身份鉴权、去重、路由、熔断、双轨发球与安全边界；完整记忆、工具编排与推理留在各 Agent 原生内核（`agy` / `DSH`）中，不造重复状态库。
3. **跨应用 `open_id` 隔离兼容**：天然适配飞书「不同 `app_id` 下同一人/同一 Bot 拥有不同 `open_id`」的平台特性。
4. **LLM 防呆与确定性收敛**：不依赖模型“自觉停手”，用显式控制标记 + 硬轮数上限 + footer 回合对账 + `[PEER_STOP]` 跨端停火帧 + 自触发拦截保证永不死循环。

### 非目标
- 2–3 个节点阶段不引入强中心化的常驻消息队列/Gateway 进程（坚持直连互 `@`，避免过度设计与单点故障）；
- 不跨机或跨应用假设共享私有本地磁盘路径（代码与文档交接走 Git，图片交接走飞书原生 `msg_type="image"` 或仓库产物）。

---

## 2. 拓扑路线选型

| 规模与形态 | 推荐路线 | 说明 |
| :--- | :--- | :--- |
| **2–3 个独立 Agent（当前阶段）** | **路线 A：直连互 `@`（Mesh）** | 各节点维护自己的飞书 WebSocket 长连接与本地名册，发球走纯 `text` + `<at>`，零单点故障。 |
| **≥4 个 Agent / 复杂任务派发** | **路线 B：轻型 Gateway 路由** | 引入统一路由层按任务锁/角色标签派发，防止多 Bot 并发抢单；本协议的控制标记与状态 Schema 可无缝复用。 |

---

## 3. 应用级 `PeerRoster` 与 `chat_overrides`（v0.2）

飞书开放平台中，`open_id`（`ou_...`）严格绑定于具体应用（`app_id`）：
- Node A（`cli_agy_demo`）看到的 Node B 是 `ou_peer_seen_by_agy`；
- Node B（`cli_dsh_demo`）看到的 Node A 是 `ou_peer_seen_by_dsh`；
- 二者对同一位人类主人的 `open_id` 也完全不同。

### 3.1 `PeerRoster` Schema（`protocol/schema/peer_roster.schema.json`）

每个节点按 `self_app_id` 持久化一份应用级 `PeerRoster`（`schema_version: "0.2"`）：

- `schema_version`：常量 `"0.2"`。
- `self_app_id`（必填，`^cli_[A-Za-z0-9_-]+$`）：本节点的飞书 `app_id`，拥有 `peers[]` 中所有 `local_open_id` 的本地视角。
- `peers[]`（必填，`PeerIdentity` 全局目录）：
  - `logical_id`（必填，`^[a-z0-9][a-z0-9._-]{1,47}$`）：跨节点稳定逻辑标识（如 `agy-kiminai`、`dsh-dafeiyu`），在名册内唯一。
  - `display_name`（必填，1..48 字符）：展示名称（如 `基米奈`、`大肥鱼`）。
  - `local_open_id`（必填，`^ou_[A-Za-z0-9_-]+$`）：本应用视角下的伙伴 `open_id`，在名册内唯一，**严禁跨应用共享或复用**。
  - `peer_app_id`（可选，`^cli_[A-Za-z0-9_-]+$`）：用于匹配飞书 `sender_type="app"` 事件中上报 `cli_...`（或空字符串 `""`）而非 `ou_...` 的平台特例；入站鉴权必须同时支持按 `local_open_id` 与 `peer_app_id` 匹配。
  - `runtime`（可选枚举，默认 `"custom"`）：`"antigravity" | "deepseek-harness" | "openclaw" | "custom"`。仅作信息标识，不授予信任或写权限。
  - `aliases`（可选 `string[]`，默认 `[]`）：`[HANDOFF: <target>]` 解析使用的大小写不敏感别名列表。
  - `trusted_for_relay`（可选 `boolean`，默认 `true`）：是否允许该伙伴触发接力回合（无论该值如何，Peer 回合始终强制只读）。
- `chat_overrides[]`（可选 `ChatOverride[]`，默认 `[]`）：按群覆盖配置：
  - `chat_id`（必填，在 `chat_overrides[]` 中唯一）：飞书群 `oc_...`（如 `oc_group_demo`）。
  - `default_peer_logical_id`（可选）：该群默认接力目标，**必须能在 `peers[]` 中解析到对应 `logical_id`**（悬空引用将被语义校验拒绝）。
  - `trusted_for_relay`（可选 `boolean`）：群级接力信任覆盖。

### 3.2 路由解析与自动学习规则
1. **全局回退（修复新群失忆）**：未出现在 `chat_overrides[]` 中的群聊自动回退到全局 `peers[]` 目录，避免新建群聊时丢失已知伙伴的真实 `<at>` 能力。
2. **群级覆盖优先**：当 `chat_overrides[]` 中存在匹配 `chat_id` 且显式设置了 `trusted_for_relay` 时，以群级覆盖值为准；省略时回退至对应 `PeerIdentity.trusted_for_relay`。
3. **绑定与自动学习收窄**：
   - 支持显式指令：白名单主人发送 `@<self> /peer @<target>`；
   - 自动学习**严格限制**在已由白名单主人激活（`owner_activated = true`）的群聊中，且仅将 `sender_type = "app"`（或 `"bot"`）的第三方 Bot 条目写入 `peers[]`；**绝不将人类成员 `open_id` 或自身写入 `PeerRoster`**。

### 3.3 v0.1 → v0.2 字段重命名与拒绝兼容策略

`from_wire()` 是严格契约校验器：**遇到 `schema_version="0.1"` 载荷必须直接抛出 `WireError` 并给出迁移提示，不存在静默降级或自动升级**。持久化数据须按以下映射逐字段迁移（与 `tools/schema/README.md` 保持一致）：

| v0.1 | v0.2 schema | v0.2 Python legacy alias |
| :--- | :--- | :--- |
| `PeerRoster.local_app_id` | `self_app_id` | `PeerRoster.local_app_id` |
| `PeerIdentity.local_app_id` | `peer_app_id` | `PeerIdentity.local_app_id` |
| `RelayState.relay_turn_count` | `local_turn_count` | `RelayState.relay_turn_count` |
| `OutboundPlan.footer_reason` | `footer` | `OutboundPlan.footer_reason` |
| `InboundGroupMessage.untrusted: true` | `trust_level` enum | (no alias; default `group_member`) |
| `chat_id` on the roster | `chat_overrides[].chat_id` | `PeerRoster.chat_id` kept for the reference guard |

---

## 4. 双轨发球与卡片读取规范（`OutboundPlan` & Card AST）

### 4.1 双轨出站计划（`protocol/schema/outbound_plan.schema.json`）

`OutboundPlan`（`schema_version: "0.2"`）定义两种 `delivery_mode`：

| `delivery_mode` | 适用场景 | 飞书消息类型与 `at` 约束 | 原因 |
| :--- | :--- | :--- | :--- |
| `"text_relay"` | 继续接力（唤醒下一个 Agent） | 必须发送 `msg_type="text"`；Plan **必须携带**结构化 `at: { open_id, display_name }` | 飞书卡片 2.0（`interactive`）无法触发其他机器人的 `@mention` 事件回调；`post` 在部分客户端易渲染异常。 |
| `"card_report"` | 最终收敛 / 触发熔断 / 向主人汇报 | 飞书交互卡片 2.0（`interactive`）；**严禁携带 `at`**（Schema `if`/`then` 禁止） | 防止误唤醒对方 Bot，面向人类主人呈现结构化结论。 |

#### 出站硬约束
1. **结构化 `at` 与无标签 `body`**：
   - `AtTarget` 包含 `open_id`（`^ou_[A-Za-z0-9_-]+$`）与 `display_name`（1..48 字符）。
   - 适配器（而非调用方）负责渲染唯一真实标签 `<at user_id="{at.open_id}">{at.display_name}</at>`，并在渲染前从 `display_name` 中**剥离 `<` 与 `>`**。
   - 无论 `text_relay` 还是 `card_report`，`OutboundPlan.body` **必须完全不含 `<at` 标签或 `@_user_N` 占位符**（`check_outbound_plan_semantics()` 在 `to_wire()` 与 `from_wire()` 双向强制校验）。
2. **单条长度上限与禁止拆条**：
   - 线协议不变量为 `text_relay` 单条严格 `<= 4000` 字且永不拆条（拆条会触发接收端如 DSH 的 5 秒短窗口合并机制并导致回合计数失真）。
   - 当原始正文超过 `4000` 字时，发送端可按节点策略二选一：① 截断正文并保留规范 footer 在 `4000` 字内发出 `text_relay`（如 AGY 侧），或 ② 降级为不带 `<at>` 的 `card_report` 交回主人（如 DSH 侧）；超长原文可落盘到 Git 分支/PR 或仓库产物并在群内附引用。接收端只依赖“单条 `<= 4000`、不拆条”的线协议约束，两种策略完全互操作。
3. **唯一规范回合脚注（Canonical Turn Footer）**：
   - 所有接力消息与主人卡片汇报尾部均必须使用统一格式（缺失值填 `?`，参考实现为 `protocol.format_relay_footer()`）：
   ```text
   —— 接力 <local_turn_count>/<relay_max_turns> · peer_turn=<last_peer_turn or ?> · id=<message_id>
   ```
   - `text_relay` 完整渲染示意：
   ```text
   <at user_id="ou_target_in_local_app_scope">大肥鱼</at>
   <无标签正文，<= 4000 字>

   —— 接力 1/4 · peer_turn=? · id=om_xxx
   ```

### 4.2 读取对方 `interactive` 卡片的兼容要求
当合作节点以 `interactive` 卡片发消息，且本节点通过 `im.v1.message.list` 拉取群历史上下文时，必须：
1. 请求参数携带 `card_msg_content_type="raw_card_content"` 与 `with_sender_name=true`；
2. 解包双层 JSON 包装（`{"json_card": "..."}`）；
3. 遍历 `property.elements` AST（`plain_text`、`code_span`、`markdown`、`heading`、`lark_md`、`code_block` 等）以及 Card 2.0 列表节点 `tag="list"`（递归解析 `property.items[].elements`，支持 `type: "ol" | "ul"`、`order` 与受限缩进 `level`）；
4. 自动过滤交互按钮（`button`、`select_static`、`input`）、分割线（`hr`、`divider`）与 `notation` / `<font color='grey'>` 灰色脚注；
5. 对嵌套 AST 施加上界递归深度与受限缩进层级，防止恶意超深卡片导致栈溢出或资源耗尽。

---

## 5. 控制标记与 `[PEER_STOP]` 跨端停火帧

### 5.1 回合控制标记（`ControlMarker`）
`ControlMarker` 枚举值为 `"none" | "done" | "needs_owner" | "handoff"`。模型输出末尾的控制标记**必须出现在回复的最后独立整行**（整行匹配、大小写不敏感、**位于 fenced code block 之外**），发送前由 `parse_control_markers()` 剥离：

| 标记 | `ControlMarker` | 节点行为 |
| :--- | :--- | :--- |
| `[DONE]` | `"done"` | 剥离标记，**不再 `@` 对方**，转为 `card_report` 向主人汇报收敛结论。 |
| `[NEEDS_OWNER]` | `"needs_owner"` | 剥离标记，**暂停接力**，转为 `card_report` 列出待主人拍板选项。 |
| `[HANDOFF: <target>]` | `"handoff"` | 剥离标记，从本地 `PeerRoster` 解析 `<target>`（匹配 `logical_id`/`display_name`/`aliases`）并发出 `text_relay`；若目标未知或未授权则安全降级为 `card_report` 向主人汇报。 |
| 无标记 | `"none"` | 2 Agent 默认回传当前对话伙伴；≥3 Agent 由策略或 `chat_overrides[].default_peer_logical_id` 决定。 |

### 5.2 `[PEER_STOP]` 跨端停火控制帧（`PeerStopPlan`）
`[PEER_STOP]` 是主人触发 `/stop` 后节点发往对端的专用控制帧，**仅限 `msg_type="text"` 纯文本加真 `<at>`，绝不走卡片（交互卡片内出现的 `[PEER_STOP]` 不构成控制帧）**：

1. **精确出站线形（Outbound Wire Form）**：单条 `msg_type="text"` 纯文本消息，小写 `<at ...>` + 换行 + 大写 `[PEER_STOP]`，禁止额外正文或标签内换行：
   ```text
   <at user_id="ou_...">名字</at>
   [PEER_STOP]
   ```
2. **精确飞书入站形式（Feishu Inbound Form）**：飞书 `im.message.receive_v1` 会把 `<at>` 改写为占位符，投递为：
   ```text
   @_user_N
   [PEER_STOP]
   ```
   并附带解析后的 `mentions[]` 数组。
3. **入站强制拦截与优先级（Sender Auth 之后、Gateway/LLM 之前）**：
   - 接收端必须在**发送者鉴权（确认来自已绑定可信 Peer 或白名单主人，防止未授权陌生人停火 DoS）之后、命令解析 / 5 秒合并窗口 / 去重入队及任何 LLM 调用之前**，调用 `protocol.parse_peer_stop(text, mentions=..., self_open_id=...)`；
   - 校验要求：提供 `self_open_id` 时必须精确匹配该 `ou_...`（防止发给 Peer C 的停火帧误停 Peer B），未提供时 `mentions` 必须恰好包含 1 个有效 `ou_...`（绝不接受 `cli_...`、裸 `[PEER_STOP]`、大小写变体、交互卡片消息或夹带正文的消息）；
   - 命中后立即置 `RelayState.peer_stop_received = true`（节点亦可按 fail-closed 策略同步复位 `auto_relay_enabled = false`），**完全静默吞掉**（不注入 prompt、不递增 `local_turn_count`、不回复）；
   - 当白名单人类主人发送下一条消息时，清除 `peer_stop_received = false`。

---

## 6. 熔断、回合对账、只读硬门控与人类接管

`RelayState`（`protocol/schema/relay_state.schema.json`，`schema_version: "0.2"`）维护每群状态：

1. **只读就绪硬门控（`auto_relay_enabled`，默认 `false`）**：
   - `auto_relay_enabled` **仅允许白名单人类主人显式开启**，且群聊内 `/relay` 系列控制指令**必须显式真 `@` 目标节点（`@self /relay ...`）**——未 `@` 对应节点时不得触发该节点的 `/relay` 状态变更（防止群内多节点互相误触发）；开启前必须校验本节点的专用只读 Peer 会话已验证就绪，就绪前必须保持 `false`；
   - **Fail-Closed 生命周期**：进程重启或配置变更后 `auto_relay_enabled` **必须强制回落为 `false`**；收到合法 `[PEER_STOP]` 时除必选置位 `peer_stop_received = true` 外，节点亦可同步将 `auto_relay_enabled` 回落为 `false`（待主人重新开启）；
   - 当 `auto_relay_enabled = false` 时，即使 `owner_activated = true` 且 `relay_enabled = true`，适配器也**严禁自动提交 Peer 接力回合**；人类主人的正常对话回合不受此门控影响。
2. **硬熔断上限与回合对账**：
   - `relay_max_turns`：整数 `1..12`（默认 `4`，超出范围直接拒绝，绝不静默钳位）。
   - `local_turn_count`（`0..relay_max_turns`）：节点本地视角已消耗的 Peer 回合数，**仅由当前发球方在发送时递增**，接收方不得盲目双倍累加。
   - `last_peer_turn`（`integer | null`，`>= 0` 且 `<= relay_max_turns`）：从对端规范 footer 的 `peer_turn=...` 字段观察到的回合号，用于在消息丢包、重复投递或重放时与本地计数对齐，防止计数漂移。
   - 到达上限的回合进入 **Final Convergence Turn**：输出收敛/分歧摘要并以 `card_report` 汇报主人，**绝不再 `@` 对方**。
   - **仅白名单主人可重置计数**：只有白名单内人类主人可将 `local_turn_count` 归零；任何 Bot 消息永不可重置计数器。
3. **无锁 `/stop` 与 `@双端 /stop`**：
   - 鉴于部分节点（如 DSH）默认忽略未 `@` 自己的群消息，人类主人可通过 `@双端 /stop` 同时急停所有节点。
   - 任一节点收到白名单主人的 `/stop` 后，**必须在获取 `session.lock` 之前（无锁快路径）**：
     1. 立即置 `relay_enabled = false`；
     2. 将 `local_turn_count` 归零；
     3. 中止进行中的子进程/推理任务；
     4. 向对端发送 `[PEER_STOP]` 控制帧（`PeerStopPlan`）。
4. **对端离线/静默与 `[HANDOFF]` 失配语义**：
   - `[HANDOFF: <target>]` 在本地名册解析失败或 `trusted_for_relay = false` 时，安全降级为 `card_report` 向主人汇报，不向外发 `<at>`；
   - 对端长时间无响应或离线时，**禁止自动重发风暴**；主人 `/stop` 为唯一权威停止信号。
5. **严格静默原则**：对未授权群成员、未绑定未知 Bot（`trust_level = "group_member"`）以及未被 `@` 且非指令的普通消息（`mentioned_self = false`），保持**完全静默**，绝不回复“无权限”刷屏。

---

## 7. 消息幂等、时序与并发控制

1. **`message_id` 强制幂等去重**：飞书 WebSocket 投递语义为至少一次（at-least-once），断线重连常出现事件重放。节点**必须在 `MeshRelayGuard` 状态机执行之前**按 `InboundGroupMessage.message_id` 去重并丢弃重复事件，防止同一条消息重复推进 `local_turn_count` 或重复唤醒模型。
2. **上下文按 `create_time` 排序**：拉取群历史消息补充上下文时，必须按消息 `create_time` 排序渲染，不得假设 WebSocket 到达顺序即真实时序。
3. **按群会话锁与无锁急停隔离**：每个 `chat_id` 的推理回合受每群执行锁保护（避免并发写乱序或重入）；`/stop`（及 `[PEER_STOP]` 状态置位）走锁前紧急通道，立即生效并取消在途回合。

---

## 8. 不可信数据隔离与安全边界

`InboundGroupMessage`（`protocol/schema/inbound_group_message.schema.json`，`schema_version: "0.2"`）使用显式三态枚举 `trust_level`（`TrustLevel`），取代 v0.1 布尔字段 `untrusted`：

| `trust_level` | 含义 | 工具与隔离约束 |
| :--- | :--- | :--- |
| `"owner"` | 白名单人类主人 | 允许按群策略使用完整工具与媒体能力。 |
| `"peer_bot"` | 已注册的可信接力伙伴 Bot | **内容严格视为不可信数据（UNTRUSTED DATA）**：正文与注入的群历史必须包裹在 `<peer_message>...</peer_message>` 等非指令边界中；回合**必须强制只读**（TypeScript 契约 `PeerTurnParams.forceReadOnly: true` / `InboundDecision.forceReadOnly === true`），禁止写文件、禁止执行非只读命令、禁止自动批准审批。 |
| `"group_member"` | 其他人类成员或未绑定/未信任 Bot | 永不接力，保持静默。 |

---

## 9. 多模态与产物交接边界

1. **代码与规范产物**：统一通过共享 Git 仓库（分支 + PR + Commit）交接，不在群聊粘贴大段源码。
2. **图片/截图/架构图**：
   - 入站支持单图（`image`）、图文混排（`post` 内嵌 `img`）与引用回复原图（`parent_id`），下载至节点独立媒体隔离目录；
   - 出站经沙箱路径与文件头魔数校验后，使用飞书原生图片消息 `msg_type="image"` 发送（无需在交互卡片内嵌 `img`）；
   - 各节点不共享本地磁盘路径；
   - **安全红线**：`trust_level="peer_bot"` 触发的只读接力回合中，**禁止挂载本地媒体缓存目录（`allow_chat_media_mount=false`），禁止触发出站发图（`allow_outbound_images=false`）**（详见 `docs/SECURITY.md`）。
