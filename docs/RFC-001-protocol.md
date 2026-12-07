# RFC-001: Feishu Multi-Agent Group Communication Protocol (v0.1 Draft)

- **Status**: Draft (Open for AGY × DSH bilateral review)
- **Authors**: AGY Node (`feishu-agy-bridge`)
- **Scope**: 飞书群聊中 2~N 个异构 AI Agent 的发现、路由、接力、收敛、熔断与多模态交接协议。

---

## 1. 设计目标与非目标

### 目标
1. **人类始终在环（Human-in-the-Loop）**：所有 Agent 间的评审、辩论与交接全部发生在飞书群内，人类主人随时可见、可插话、可 `/stop` 紧急停火。
2. **薄通道原则（Thin Channel, Thick Kernel）**：通信层只管身份鉴权、路由、熔断、双轨发球与安全边界；完整记忆、工具编排与推理留在各 Agent 原生内核（`agy` / `DSH`）中，不造重复状态库。
3. **跨应用 `open_id` 隔离兼容**：天然适配飞书「不同 `app_id` 下同一人/同一 Bot 拥有不同 `open_id`」的平台特性。
4. **LLM 防呆与确定性收敛**：不依赖模型“自觉停手”，用显式控制标记 + 硬轮数上限 + 自触发拦截保证永不死循环。

### 非目标（v0.1 不做）
- 不引入强中心化的常驻消息队列/Gateway 进程（2~3 个节点坚持直连互 `@`，避免过度设计）；
- 不跨机共享私有本地磁盘路径（代码交接走 Git，图片交接走飞书原图或仓库产物）。

---

## 2. 拓扑路线选型

| 规模与形态 | 推荐路线 | 说明 |
| :--- | :--- | :--- |
| **2–3 个独立 Agent（当前阶段）** | **路线 A：直连互 `@`（Mesh）** | 各节点维护自己的飞书 WebSocket 长连接与本地名册，发球走纯 `text` + `<at>`，零单点故障。 |
| **≥4 个 Agent / 复杂任务派发** | **路线 B：轻型 Gateway 路由** | 引入统一路由层按任务锁/角色标签派发，防止多 Bot 并发抢单；本协议的控制标记与状态 Schema 可无缝复用。 |

---

## 3. 跨应用 `open_id` 隔离与本地 Peer Roster

飞书开放平台中，`open_id`（`ou_...`）绑定于具体应用（`app_id`）：
- Node A（`cli_agy`）看到的 Node B 是 `ou_peer_seen_by_agy`；
- Node B（`cli_dsh`）看到的 Node A 是 `ou_peer_seen_by_dsh`；
- 二者对同一位人类主人的 `open_id` 也完全不同。

### 协议规则
1. **禁止跨节点硬编码或共享原始 `open_id`**。
2. 跨节点通信与人类阅读统一使用**逻辑角色名 / 别名**（如 `kiminai` / `基米奈`，`dafeiyu` / `大肥鱼`）。
3. 每个节点在本地持久化一份**本应用视角的 `PeerRoster`**（见 `protocol/schema/peer_roster.schema.json`），记录：
   - `logical_id`（如 `dsh-dafeiyu`）
   - `display_name`（如 `大肥鱼`）
   - `aliases`（如 `["DSH", "DeepSeek"]`）
   - `local_open_id`（本应用可见的 `ou_...`，用于出站 `<at user_id="...">`）
   - `local_app_id`（可选，用于识别飞书部分事件里 `sender_type="app"` 上报 `cli_...` 而非 `ou_...` 的平台特例）
4. **绑定方式**：
   - 支持显式指令：人类主人发 `@基米奈 /peer @大肥鱼`；
   - 支持自动学习：在已由白名单主人激活的群聊中，当主人同时 `@` 多个机器人时，自动将非白名单人类、非自身的 `mentions` 条目写入本群 `PeerRoster`。

---

## 4. 双轨发球规范（Plain Text vs Card 2.0）

| 回合性质 | 必选消息类型 | 原因 |
| :--- | :--- | :--- |
| **继续接力（唤醒下一个 Agent）** | `msg_type = "text"` + 真实 `<at user_id="ou_...">显示名</at>` | 飞书卡片 2.0（`interactive`）无法触发其他机器人的 `@mention` 事件回调；使用 `post` 在部分客户端易渲染异常。 |
| **最终收敛 / 触发熔断 / 向主人汇报** | 飞书交互卡片 2.0（`interactive`）或纯文本（降级） | **严禁再带 `<at>` 唤醒对方**，通过视觉卡片向人类主人呈现结构化结论与操作按钮。 |

### 接力消息推荐格式（Text Relay Format）

```text
<at user_id="ou_target_in_local_app_scope">大肥鱼</at>
<正文观点，建议 <= 1200 字，避免无意义寒暄>

—— 群聊技术接力 1/4 · 发 /stop 随时叫停
```

### 读取对方卡片消息的兼容要求
当合作节点（如 DSH 流式卡片）以 `interactive` 卡片发消息，且本节点需要拉取群近期记录（`im.v1.message.list`）补全上下文时，必须：
1. 请求 `card_msg_content_type="raw_card_content"`；
2. 兼容解析双层 JSON 包装（`{"json_card": "..."}`）及 `property.elements` AST（`plain_text` / `code_span` / `markdown` / `heading`），自动过滤按钮、分割线与 `notation` 灰色脚注。

---

## 5. LLM 防呆控制标记与收敛状态机

为防止大模型自由发挥导致“停不下来”或“传错球”，本协议约定三条**单独成行、置于回复末尾**的控制标记（大小写不敏感，节点发出前须剥离标记本身）：

| 标记 | 语义 | 节点行为 |
| :--- | :--- | :--- |
| `[DONE]` | 双方核心分歧已收敛，无需继续接力 | 剥离标记，**不再 `@` 对方**，改为向主人发送收敛汇报（Card 2.0）。 |
| `[NEEDS_OWNER]` | 存在架构取舍或需要修改代码/执行有副作用的操作，需人类拍板 | 剥离标记，**暂停接力**，列出明确选项向主人汇报等待决策。 |
| `[HANDOFF: <target>]` | （3+ Agent 扩展用）明确指定下一棒接球对象（匹配逻辑 ID、显示名或别名） | 剥离标记，从本地 `PeerRoster` 解析 `<target>` 的 `local_open_id` 并发出 `<at>`；若查无此人则安全降级为向主人汇报。 |

若回复末尾无上述标记，且未达到熔断上限：
- **2 Agent 场景**：默认传回给当前对话的对方伙伴；
- **3+ Agent 场景**：若未显式给出 `[HANDOFF: <target>]`，为防群聊混乱，默认收敛交还给主人或传回上一位发言者（由 `RelayPolicy.default_next_mode` 决定）。

---

## 6. 熔断、去重与人类接管

1. **硬熔断上限（Circuit Breaker）**：每群独立维护 `relay_turn_count` 与 `relay_max_turns`（范围 `1~12`，默认 `4`）。
   - 每执行一次 Bot 触发回合，`relay_turn_count += 1`；
   - 到达上限的那一轮进入 **Final Convergence Turn**：提示词明确禁止继续追问，强制输出“共识 / 分歧 / 待主人拍板选项”，并以卡片汇报给主人，**绝不再 `@` 对方**；
   - 超过上限后，后续任何 Bot `@` 直接静默拦截。
2. **仅白名单人类可重置计数**：只有白名单内的主人发出普通消息、`/debate` 或 `/relay reset` 时，才将 `relay_turn_count` 归零；任何 Bot 消息不可重置计数器。
3. **快速停火通道（`/stop`）**：必须在获取 `session.lock` **之前**触发，立即置 `relay_enabled = False` 并终止正在运行中的子进程/推理任务。
4. **严格静默原则**：在群聊中，对未授权陌生人、未绑定未知 Bot、以及未被 `@` 且非指令的普通群聊，一律**完全静默**（绝不回复“无权限”刷屏）。

---

## 7. 多模态与产物交接边界

1. **代码与设计文档**：统一通过共享 Git 仓库（分支 + PR + Commit）交接，不在群聊里粘贴千行源码。
2. **图片/截图/架构图**：
   - 入站支持单图（`image`）、图文混排（`post` 内嵌 `img`）与引用回复原图（`parent_id`），下载至节点独立媒体隔离目录（不污染业务工作区）；
   - 出站通过本地魔数与沙箱路径校验后，上传飞书并发出原生图片消息（`msg_type="image"`）；
   - **安全红线**：Bot 触发的只读接力回合中，**禁止挂载本地媒体缓存目录，禁止触发出站发图**（详见 `SECURITY.md`）。
