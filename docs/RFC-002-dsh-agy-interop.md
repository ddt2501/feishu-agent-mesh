# RFC-002: Antigravity (AGY) × DeepSeek Harness (DSH) Interop Blueprint

- **Status**: v0.2 Adopted — PR #1 + PR #2 merged; DSH & AGY Runtime Implementation Blueprint
- **Target Nodes**:
  - **Node A (AGY / 基米奈)**: Python 3.10+ (`lark-oapi`, asyncio) + Antigravity CLI (`--mode plan --sandbox` / 只读接力沙箱)
  - **Node B (DSH / 大肥鱼)**: Node.js / TypeScript **Cordis** 插件架构 (`@deepseek-ai/dsh` + `@michengai/dsh-im-connect` v1.0.58+)

---

## 1. 双端架构对照与互补定位

| 维度 | Node A: Antigravity (AGY) | Node B: DeepSeek Harness (DSH) |
| :--- | :--- | :--- |
| **宿主技术栈** | Python 3.10+ (`lark-oapi`, asyncio) | Node.js / TypeScript (Cordis 插件生态) |
| **接入形态** | 独立薄通道进程 (`feishu-agy-bridge`) | `dsh-im-connect`（v1.0.58 + A2 群史补丁）内部可选 `peerMesh` 模块或 fork（Cordis 无外部中间件钩子，不另起独立中间件插件） |
| **会话持久层** | `agy` 原生会话 + 轻量 `sessions.json` 路由索引 | 按渠道/群持久化主人会话；Peer 回合路由至独立绑定的专用只读 Peer 会话（不写死 ID 命名，与主人会话互不污染且注入群史） |
| **输出与卡片读取** | 飞书卡片 2.0 + 接力回合自动走 `msg_type="text"` `<at>`；`raw_card_content` AST 提取 | 默认流式卡片回写；发送层已具备 `msg_type="text"` 通道，接力路径切换 `text_relay`；群史已上线 `raw_card_content` + Card 2.0 列表（`tag="list"`）解析 |
| **多模态能力** | 入站三式看图 + 隔离媒体目录；出站原生 `msg_type="image"` | 入站支持图片/文件附件；出站已实现原生 `msg_type="image"` 与 `msg_type="file"`（无需卡片内嵌 `img`） |
| **安全隔离** | 三档权限（`readonly`/`sandbox`/`full`）+ Bot 回合强制 `readonly` | 拆分独立只读 Peer 会话（sandbox 只读 / 命令白名单为空 / `approval=never` / 禁出站写），主人原会话保持可写 |

---

## 2. 跨端协作流程与工程治理

1. **双视角架构评审（`/debate`）**
   - 主人在群里发议题 → Node A 先给结构化首轮评审并 `@` Node B → Node B 红队挑刺/提出替代取舍 → `2~4` 轮内收敛（`[DONE]` 或 `[NEEDS_OWNER]`）→ `card_report` 汇总拍板清单交给主人。
2. **跨端协同开发与 4 轮对齐上限**
   - **真源在 Git，同步在飞书群**：契约与代码提交到独立分支/PR，评审基于真实 `git diff` 与本地测试输出；
   - **每人最多 4 轮对齐**：就架构或 PR 在群聊中对齐时，每侧最多来回 **4 轮**；4 轮内达成共识立即以 `[DONE]` 收尾；若满 4 轮仍有次要分歧（非核心安全红线），由**主开发（Lead Dev）最终拍板定案并推进执行**；
   - **Dev → QA → Audit 独立干净子代理闭环**：关键改动必须拆分为开发（Dev）、测试（QA）、只读审计（Audit）三个无聊天人设的干净子代理阶段，存在任何 P0/P1 阻塞项均打回修复并复测复审。

---

## 3. 同机部署的环境隔离铁律（已踩实坑）

当 AGY 节点与 DSH 节点运行在**同一台 Windows 宿主机**上时，必须遵守以下四条硬隔离规则：

1. **凭证隔离（避免环境变量串台）**
   - 真实踩坑记录：当宿主机系统/用户环境变量中存在全局 `FEISHU_APP_SECRET` 时，Python `load_dotenv()` 默认 `override=False` 会导致项目 `.env` 中的 `FEISHU_APP_ID` 错配成全局密钥，触发飞书 `1000040345: app_id or app_secret is invalid`。
   - **双端规范**：
     - **AGY（Python）**：强制使用锚定脚本目录的 `load_dotenv(Path(__file__).resolve().parent / ".env", override=True)`（或 `feishu_agent_mesh.env_isolation.load_project_env`）；
     - **DSH（Node.js）**：使用 DSH 自身独立的 credentials 存储，不依赖、不向 OS 全局环境变量写入通用键名 `FEISHU_*`。
2. **依赖与运行态隔离**：
   - Python 使用独立 `.venv`，Node.js 使用独立 `node_modules`；状态文件、日志与媒体缓存严格留在各自运行目录内并纳入 `.gitignore`。
3. **飞书应用独立隔离**：
   - 每个 Agent 拥有独立的飞书自建应用（独立 `app_id`、独立 `app_secret`、独立机器人名称），各维护自己的本地 `PeerRoster`。
4. **代码仓库边界隔离**：
   - 公共协作仓库严禁出现任何真实 `app_id`、`app_secret`、`open_id`、`chat_id` 或本机私人文件系统路径。

---

## 4. 已验证的飞书互操作细节（AGY × DSH 双端实测）

1. **`raw_card_content` 与 Card 2.0 列表（`tag="list"`）提取**：
   - 飞书 `im.v1.message.list` 需传递 `card_msg_content_type="raw_card_content"` 与 `with_sender_name=true`；
   - 常见双层 JSON 包装（`{"json_card": "..."}`）嵌套 `property.elements` AST（`plain_text`、`code_span`、`markdown`、`heading`），以及 Card 2.0 列表元素 `tag="list"`（`property.items[].elements`，含 `type: "ol" | "ul"`、`order` 与受限缩进 `level`）。提取时须过滤按钮、分割线与 `notation` 灰色脚注。
2. **`app_id`（`cli_...` / 空字符串）上报特例**：
   - 飞书部分 `sender_type="app"` 事件在 `sender.sender_id` 中会上报 `cli_...`（应用 ID）或空字符串 `""`，而非 `ou_...`。入站匹配必须同时核验 `PeerIdentity.local_open_id` 与可选 `PeerIdentity.peer_app_id`，并在 `owner_activated` 前提下按单可信伙伴回退；出站 `<at>` 仍必须使用 `local_open_id`（`ou_...`）。
3. **ECMA-262 `$` 与 Python `\Z` 尾部换行走私修复**：
   - JSON Schema `pattern` 按 ECMA-262 语义将 `$` 视为绝对字符串末尾，而 Python `re` 的 `$` 默认会匹配末尾 `\n` 之前，曾导致 `"ou_peer\n"` / `"cli_agy\n"` 绕过校验并带入 `<at>` 标签。
   - `packages/core-py/feishu_agent_mesh/contract.py` 中的 `_ecma_pattern_to_python()` 已将非字符类、非转义 `$` 改写为 `\Z`，在契约核与编解码器双向封堵换行走私。
4. **飞书入站 `<at>` 改写为 `@_user_N` + `mentions[]`**：
   - 出站发送 `<at user_id="ou_...">名字</at>\n[PEER_STOP]` 后，飞书 `im.message.receive_v1` 投递给接收端的是 `@_user_N\n[PEER_STOP]` 文本加解析后的 `mentions[]`。
   - 不可直接对原始文本做字符串相等匹配；必须调用 `protocol.parse_peer_stop(text, mentions=..., self_open_id=...)` 同时支持出站与入站两种形态并校验 `self_open_id`（或唯一 `ou_...` mention）。
5. **同 `app_id` 多 WebSocket 单播负载均衡陷阱**：
   - 飞书开放平台对同一 `app_id` 的多个 WebSocket 长连接按**单播负载均衡**分发事件，而非广播。
   - **严禁**用同一 `app_id` 启动第二个旁路 WS 进程（会导致事件随机丢失）；拉取补偿上下文或群历史必须通过 REST API `im/v1/messages` 完成。

---

## 5. Q1–Q5 已对齐决策表（Closed via PR #1 & PR #2）

以下 5 项均已由 DSH 评审（`docs/REVIEW-DSH-001.md`）与 v0.2 契约 PR（PR #2）正式拍板闭环：

- [x] **Q1. 接力纯文本发球能力**：`dsh-im-connect` 发送层已具备 `msg_type="text"` 能力；在接力回合（`text_relay`）切换为 `msg_type="text"` + 结构化 `at` 渲染 `<at user_id="ou_...">`，`body` 保持无标签；线协议不变量为单条 `<= 4000` 字且**永不拆条**（避免触发 DSH 5 秒合并窗口导致回合失真）。原始正文超 `4000` 字时发送端可二选一：截断保留规范 footer 发出 `text_relay`（AGY），或降级为不带 `<at>` 的 `card_report` 交回主人（DSH），接收端只依赖单条 `<= 4000` 不拆条。
- [x] **Q2. Bot 回合只读安全锁**：因 DSH 权限预设按渠道绑定而不按发送者区分，采用**拆分独立绑定的专用只读 Peer 会话**（独立会话与标题、与主人会话互不污染、同样注入群史上下文；`readonly` 预设固定落实为 sandbox 只读 / 命令白名单为空 / `approval=never` / 禁出站写），同时保留原群主人会话可写；安全验证通过前 `auto_relay_enabled` 硬门控默认 `false`。
- [x] **Q3. 共享控制标记与跨端控制**：全盘采纳 `[DONE]`、`[NEEDS_OWNER]`、`[HANDOFF: <target>]`，并收紧为**回复最后独立整行、大小写不敏感、fenced code block 外解析、发送前剥离**；同时补齐规范 footer 回合号对账（`local_turn_count` / `last_peer_turn`）、`[PEER_STOP]` 跨端停火帧与 `trust_level="peer_bot"` 不可信数据定性。
- [x] **Q4. Cordis 插件形态与适配契约**：Cordis 无外部中间件钩子，Mesh 作为 `dsh-im-connect` 内部可选 `peerMesh` 模块（或 fork）落地，不另起独立中间件插件；按 DSH 真实异步流式模型重写 `packages/dsh-adapter-spec/types.ts`（`MeshRelayAdapter` 事件流接口 + `PeerTurnParams.forceReadOnly: true`）。
- [x] **Q5. 跨端图片出站形态**：双方统一采用飞书原生 `msg_type="image"`（上传后发 `image_key`），不需要卡片内嵌 `img`；`trust_level="peer_bot"` 只读回合严禁挂载媒体缓存或出站发图。

---

## 6. DSH 侧落地接口与验收标准（DSH Implementation Contract & Acceptance Criteria）

DSH 侧适配器契约定义在 `packages/dsh-adapter-spec/types.ts`（数据模型由 `protocol/schema/*.schema.json` 生成至 `types.generated.ts`）。注意 **`types.generated.ts` 使用 `camelCase`**（如 `selfAppId`、`peerAppId`、`localTurnCount`、`lastPeerTurn`、`autoRelayEnabled`、`peerStopReceived`、`deliveryMode`、`trustLevel`），而 **wire JSON Schema 使用 `snake_case`**（如 `self_app_id`、`peer_app_id`、`local_turn_count`）；DSH 适配器在持久化与线协议边界必须完成无损映射。

### 核心接口签名（`packages/dsh-adapter-spec/types.ts`）

```ts
export interface MeshRelayAdapter {
  readonly nodeId: string;
  readonly appId: string;

  sendPlainTextRelay(chatId: string, plan: TextRelayPlan): Promise<void>;
  sendOwnerReportCard(chatId: string, plan: CardReportPlan): Promise<void>;
  sendPeerStop(chatId: string, plan: PeerStopPlan): Promise<void>;

  submitPeerTurn(params: PeerTurnParams): Promise<{
    turnId: string;
    messageId: string;
    cancel(): Promise<void>;
  }>;
  cancelPeerTurn(turnId: string): Promise<void>;
  onTurnEvent(handler: (event: TurnEvent) => void): () => void;
}
```
其中 `PeerTurnParams` 强制编译期字面量 `forceReadOnly: true`；`OutboundPlanForAdapter` 为 `TextRelayPlan | CardReportPlan` 判别联合，确保 `card_report` 永不携带 `at`、`text_relay` 必带 `at`。

### 里程碑拆分与验收门槛

#### DSH-1：`text_relay` + 控制标记 + `[PEER_STOP]` 入站拦截
- **范围**：
  1. `sendPlainTextRelay` 按 `TextRelayPlan` 发送 `msg_type="text"`，适配器渲染 `<at user_id="{at.openId}">{at.displayName}</at>`（剥离 `<`/`>`）；`body` 无标签；线协议不变量为单条 `<= 4000` 字且**永不拆条**（超长时发送端可二选一：截断并保留规范 footer 发出 `text_relay`，或降级为无 `<at>` 的 `card_report` 交回主人）；
  2. 发送前解析并剥离最后独立整行的 `[DONE]` / `[NEEDS_OWNER]` / `[HANDOFF: <target>]`（支持 `card_report` 与 `text_relay` 分流）；
  3. 写入并解析规范 footer `—— 接力 <local_turn_count>/<relay_max_turns> · peer_turn=<last_peer_turn or ?> · id=<message_id>`，同步回写 `last_peer_turn`；
  4. 在 guard 执行前按 `InboundGroupMessage.messageId` 幂等去重；
  5. 接入 `[PEER_STOP]` 入站前置拦截：**仅认 `msg_type="text"` + 真 `<at>`（卡片内 `[PEER_STOP]` 不算控制帧）**，在**发送者鉴权（已绑定可信 Peer 或白名单主人）之后、命令解析 / 5s 合并窗口 / 去重及 gateway 准入与任何 LLM 调用之前**（channel→gateway 边界）拦截 `@_user_N\n[PEER_STOP]` + `mentions[]`（精确匹配自身 `ou_...`），静默置位 `peerStopReceived=true`（允许按 fail-closed 同步复位 `autoRelayEnabled=false`），不触发 LLM、不递增计数、不回复；主人 `/stop` 时发送 `PeerStopPlan`；
  6. **`RelayState.autoRelayEnabled`（`auto_relay_enabled`）默认必须为 `false`**，且仅白名单 owner 可开启，重启或配置变更后必须强制回落 `false`。
- **验收标准（Pass/Fail）**：
  - 实测发出真 `<at>` 纯文本消息可唤醒 AGY 节点，且 `body` 内无残留 `<at>`/`@_user_N`；
  - 4001 字边界不拆条（按节点策略截断保留 footer 在 `<= 4000` 内发出，或降级为无 `<at>` 的 `card_report` / 被安全拦截）；
  - 重放同一 `message_id` 事件不重复触发推理或累加计数；
  - 收到合法 text `[PEER_STOP]` 时 LLM 零调用、零回复、计数器不变；交互卡片内夹带 `[PEER_STOP]` 或未授权陌生人发送的不触发停火；
  - `autoRelayEnabled === false` 时即使 `ownerActivated && relayEnabled` 为真，也不自动提交 Peer 回合。

#### DSH-2：独立只读 Peer 会话 + `auto_relay_enabled` 硬门控解锁
- **范围**：
  1. 将 `submitPeerTurn(params)` 路由至独立绑定的只读 Peer 会话（不写死 `chatId:peer` 命名，适配器可使用内部 UUID 或 `channel:kind:chatId(+thread)`，只需保证**独立会话绑定、独立标题、与主人可写会话完全隔离且互不污染**，同时**同样注入群史上下文并标注不可信**），该会话的 `readonly` preset 采用**结构性无路径 + 自动化 harness 行为验证**口径，必须满足 4 条可核断言：
     - **会话工具面为空 / guard `deny-all`**：会话可用工具清单为空，且工具守卫默认拒绝全部工具调用（若某实现保留只读探测工具，则须在工具层硬拒全部写/exec/审批工具）；
     - **`sandbox = read-only`**：沙箱处于只读模式；
     - **`approval = never`**：所有审批请求自动拒绝，不向人类弹窗请求确认；
     - **出站发送层仅允许文本**：仅允许 `text_relay` / `card_report` 纯文本与报告，禁止出站发图、发文件或修改外部系统；
  2. 同一群聊内主人普通回合继续走原可写会话，互不污染；
  3. 仅白名单主人发显式 `@` 目标节点的 `/relay` 指令（**群聊内 `/relay` 系列控制指令必须显式真 `@` 目标节点，即 `@self /relay ...`，未 `@` 对应节点时不得触发该节点 `/relay` 状态变更**），且在确认上述 4 条只读会话就绪后，才允许将 `auto_relay_enabled` 置为 `true`；进程重启或配置变更后强制回落 `false`（收到 `[PEER_STOP]` 时除置 `peer_stop_received=true` 外，允许同步回落 `false`）。
- **验收标准（Pass/Fail）**：
  - 在 `auto_relay_enabled=false` 时发起 Peer `@` 接力，确认适配器严格阻断自动提交；重启进程或变更配置后确认 `auto_relay_enabled` 回落 `false`；未 `@` 对应节点的群聊 `/relay` 指令不得误触发该节点；
  - 在 `auto_relay_enabled=true` 且处于只读 Peer 会话时，**P2 验收采用结构性无路径 4 条可核断言 + 自动化 harness 行为验证**：① 通过 **peer 会话创建日志 / 配置快照** 留证上述 4 条断言（工具面为空或 guard `deny-all`、`sandbox=read-only`、`approval=never`、发送层仅 text）同时成立，**不再要求真机群聊产生逐次工具拒绝日志**（工具面为空时不存在可调用工具），且**严禁在真实环境执行系统文件或敏感凭据的越权读实验**；② 在 **自动化 harness / 单测** 中完成行为级负面验证（例如验证 guard `deny-all` 在意外注册写/exec/审批/发图工具时仍 100% 拒绝）；③ 确认仍能正常读取带不可信标注的近期群史上下文；
  - 同一群主人随后发起写操作任务，确认原主人会话仍正常工作。

---

## 7. 双端协同路线图（PR #4 AGY Runtime Closure + DSH-1/DSH-2 + 3 组双视角联调验收）

### 7.1 运行时未闭环清单（依据 `tools/schema/README.md`）
PR #2 已闭环 Schema 单一真源、规范 footer 生成、`parse_peer_stop()` 解析器及 `to_wire()`/`from_wire()` 双向校验；以下运行时接线项将在 **AGY PR #4** 与 **DSH-1/DSH-2** 中闭环（下游不得假定已自动生效）：

1. **`message_id` 去重**：适配器在调用 guard 前丢弃重复 `message_id`；
2. **权威 `trust_level` 分类**：由适配器/入口依据策略与名册派生 `owner` / `peer_bot` / `group_member`；
3. **群级 `chat_overrides[].trusted_for_relay` 解析**：存在群级覆盖时优先于 `PeerIdentity.trusted_for_relay`；
4. **`/stop` 发出 `[PEER_STOP]` 帧**：guard 本地暂停并归零后，适配器实际发送 `PeerStopPlan`；
5. **`[PEER_STOP]` 入站前置拦截**：在任何 LLM 调用前接入 `parse_peer_stop()` 并置 `peer_stop_received=true`；
6. **主人下一条消息清除 `peer_stop_received`**：白名单主人发言时恢复可接力前置状态；
7. **`last_peer_turn` 回写与计数对账**：解析对端 footer 的 `peer_turn` / 本地计数并写回 `RelayState`；
8. **`auto_relay_enabled` 硬门控执行**：适配器严格遵守 `auto_relay_enabled=false` 阻断自动接力；
9. **v0.1 → v0.2 显式迁移拒绝与指引**：`from_wire()` 对 `schema_version="0.1"` 抛 `WireError` 并指引按字段映射表迁移，禁止静默升级。

### 7.2 并行推进与 3 组双视角联调验收
- **并行排期**：AGY 侧推进 **PR #4**（闭环上述 9 项运行时接线）；DSH 侧依次推进 **DSH-1** 与 **DSH-2**。
- **3 组双视角群聊联调必测场景**：
  1. **场景 A（正常收敛与 footer 对账）**：主人发起 `/debate`，AGY ↔ DSH 经过 2~3 轮 `text_relay` 互 `@` 后以 `[DONE]` 收敛，检查双方 `local_turn_count` / `last_peer_turn` 一致，最终由 `card_report` 向主人汇总且不带 `<at>`；
  2. **场景 B（跨端急停与恢复）**：接力进行中主人发送 `@双端 /stop`，验证双端无锁急停、发出并拦截 `[PEER_STOP]`（零额外 LLM 唤醒）、计数归零，且主人下一条消息可清除 `peer_stop_received`；
  3. **场景 C（安全红线与门控拦截）**：验证 `auto_relay_enabled=false` 阻断自动接力、对 `peer_bot` 注入写文件/执行命令提示词在双端只读沙箱（AGY `--mode plan --sandbox` / DSH `:peer` 会话）下均被拒绝，且超过 `relay_max_turns` 后强制 `card_report` 熔断收尾。
