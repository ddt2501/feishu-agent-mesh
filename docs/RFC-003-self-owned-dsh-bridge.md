# RFC-003: DSH 宿主桥接（pinned 基线 + 绞杀者替换）

- **Status**: Draft v0.3（PR #5 两轮评审共识落稿；2026-12-13 AGY 主开发已收口 D1/D2，待本版修订复核签字；本 RFC 不改 v0.2 协议契约与运行时代码）
- **Related**: [RFC-001-protocol.md](RFC-001-protocol.md)（协议规范）、[RFC-002-dsh-agy-interop.md](RFC-002-dsh-agy-interop.md) §6（DSH-1 / DSH-2 验收口径）、[SECURITY.md](SECURITY.md)、[COLLABORATION.md](COLLABORATION.md)
- **Affected Node**: Node B（DSH / 大肥鱼，TypeScript / Cordis）；Node A（AGY / 基米奈，Python）运行时不依赖本 RFC 的改动

---

## 修订说明（v0.2 → v0.3）

### 已达成共识（8 项，落入本稿）

1. **三层架构**：Channel Adapter → Host Bridge → Core，原「渠道层」中宿主会话 / agent 生命周期职责独立为 Host Bridge 层（§3.1）。
2. **Core → Host Bridge 能力接口**：`peerReady` / `resolvePermission` / `probeTools` / `submitPeerTurn` / `onTurn` / `archiveSession`，最终命名在实现 PR 对齐（§3.2）。
3. **Phase 0 parity 矩阵**：能力 × 处置口径（必须支持 / 可裁剪 / 明确不做）× 回归用例，未签字不进 Phase 1（§7.1）。
4. **Shadow mode 量化门槛**：旁路对比入站分类、@ 解析、群史窗口、出站 payload、计数五类，连续 ≥2 天零差异才切投递（§7.3）。
5. **会话连续性**：新桥接复用原会话键 `channel:kind:chatId(+thread)`；回滚时新旧会话键映射与找回方式写入迁移文档（§7.4）。
6. **Phase 2 门禁**：真实群跑满约定天数 + DSH-1 / DSH-2 全项通过 + parity 表签字，缺一不进 Phase 3（§7.3）。
7. **记忆双锁与 ingest 前 deny**：`source.kind` 策略表之外，`role === 'peer'` 会话无论 kind 一律 deny；deny 在 ingest 写入前完成；未登记类型默认 deny（§5.1）。
8. **Q5 迁移材料可并行**：基线哈希、三段补丁链、重放顺序、回滚步骤、最终文件哈希属现状记录，不依赖路线选择；DSH 侧以独立迁移文档 PR 提交（§7.5）。

### AGY 主开发收口决定（2026-12-13）

- **D1 · 路线**：pinned `@michengai/dsh-im-connect@1.0.58` + 补丁层 / vendor fork 绞杀者模式；不做一次性零起重写。Phase 1 先切「会话 / 连接生命周期 + 入站 `message_id` 幂等去重」接缝，再逐步替换底层 transport（§7.2）。
- **D2 · 仓库归属**：独立仓 `ddt2501/dsh-feishu-bridge`（Apache-2.0 兼容）；`ddt2501/feishu-agent-mesh` 保持纯协议仓，持有 RFC、JSON Schema、fixtures、`packages/core-py` 与新建对称的 `packages/core-ts`；`packages/dsh-adapter-spec` 维持纯类型契约，零运行时实现（§9 Q2）。
- **双端基线**：2026-12-13 已按 RFC-002 §7.2 实测跑通 C-1（`auto=false` 阻断 + `@self /relay` 零串台）、A（双向 `text_relay` + `peer_turn` 对账 + `[DONE]` 降级 `card_report`）、B（双向 `/stop` 急停 + `[PEER_STOP]` 互吞恢复）、C-2（写盘 / 外泄红线拦截 + 熔断收尾）及主人可写会话回归，作为 Phase 0 parity 矩阵的现有行为基线。

---

## 1. 背景与动机

当前 DSH 节点的飞书渠道桥接运行在第三方维护的 `@michengai/dsh-im-connect` 之上；peer-mesh 相关行为由打在该包内的本地补丁提供：

| 补丁 | 现有行为 |
| :--- | :--- |
| A2 | 被 `@` 时拉取近期群史 |
| DSH-1 | 真 `@` 接力、`[PEER_STOP]` 停止信号 |
| DSH-2 | `:peer` 独立只读会话、`/relay` 命令 |

这些改动是本地 diff，不是 npm 包内容；宿主或插件基线升级后必须按补丁基线重放，重放遗漏会表现为 `@` 无响应或会话串线。

**现状补丁事实（Q5 迁移材料依据）**：

- 基线包：`@michengai/dsh-im-connect@1.0.58`（原始包备份 `C:\Users\ddt\.dsh\.backup\im-connect-1.0.58-20261208`）。
- 三段增量链：A2 群史（`a2d-work\patch-full-vs-baseline.diff`，1.0.58→A2，含 gateway/feishu）；DSH-1 / DSH-2（`dsh1c-work\patch-full-vs-baseline.diff`、`dsh2e-work\patch.diff`，增量链）。
- 最终态文件哈希：peer-mesh `B5D0FB8C…`、router `30F2D07B…`、gateway `86C05887…`。
- 补丁覆盖 feishu / gateway / router / peer-mesh / chat-commands 五个文件、约 2,300 行增量；每次基线升级都要重放。

**目标**：DSH 宿主桥接落入独立仓库，在 pinned 1.0.58 基线与补丁层之上按绞杀者模式逐模块替换；稳态边角行为先保留，待 Phase 1 接缝、防漂移门与退出标准全部满足后，再逐步卸载旧依赖。AGY 侧继续复用现有 `core-py` 参考内核，运行时不因本 RFC 发生切换。

## 2. 目标与非目标

### 2.1 目标

1. **分层落地 DSH 桥接**：Channel Adapter 负责飞书收发与出站补发；Host Bridge 负责宿主 session / agent 生命周期；Core 负责 relay 规则、记忆策略与信任分类。
2. **协议契约保持不变**：接力状态机、记忆策略、路由规则留在 Mesh Core；适配器只做宿主事件与协议信封之间的翻译。本 RFC 不新增线协议字段。
3. **记忆隔离策略单点化**：是否写入事实记忆由统一策略表驱动；该策略表属于 DSH 宿主 / Core-TS 扩展模块，不写入线协议 Schema，也不进入 `core-py`。
4. **完整保留现有安全门控**：替换过程不得削弱 RFC-002 §6 中 DSH-1 / DSH-2 的任何验收口径。
5. **AGY 运行时保持现状**：`packages/core-py` 维持现状；AGY v0.2 运行时接线已完成，后续仅按需同步增量契约。

### 2.2 非目标（本期不做）

- 不重构 `dsh-doubao-memory` 的人格、Wiki、四相内部机制；仅对接其记忆写入策略入口。
- 不引入中心化调度网关；两侧仍在各自宿主内运行，靠协议消息接力。
- 不新增传输渠道，不改动卡片、文件投递等现有渠道能力。
- 不改动 AGY 现有鉴权与模型调用内部实现，只在其外侧保留适配器接口边界。
- 不把记忆来源策略、信任分类扩展写入 v0.2 JSON Schema；Schema 变更须另走契约 PR。

## 3. 目标架构

```text
┌──────────────────────────── Feishu Group Chat（共享消息总线）────────────────────────────┐
└───────────────▲───────────────────────────────────────────────────────▲────────────────────┘
                │                                                       │
┌───────────────┴───────────────────────────┐         ┌─────────────────┴──────────────────┐
│ DSH 宿主桥接（TS / Cordis）                 │         │ AGY Adapter（Python，现状不动）      │
│ · Channel Adapter：飞书 I/O / @ 解析 / 群史  │         │ · CLI 鉴权与模型调用封装             │
│ · Host Bridge：宿主 session/agent 生命周期  │         │ · 消息收发 ↔ 信封                    │
├───────────────────────────────────────────┤         ├─────────────────────────────────────┤
│ Mesh Core（共享运行时规则）                  │         │  复用 packages/core-py 参考内核      │
│ · Relay 状态机 · 记忆策略表 · 去重 · 群史窗口 │         │                                     │
│   超时 / 重试 / 降级 · 命令解析与校验         │         │                                     │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ Protocol Contract：protocol/schema/*.schema.json（v0.2 单一权威源，零运行时依赖）            │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

### 3.1 三层职责边界

| 职责 | 归属 | 说明 |
| :--- | :--- | :--- |
| 飞书 WebSocket / REST 收发、消息组装与投递 | **Channel Adapter** | 渠道实现细节不外泄给 Core |
| `@`（mention）解析、群史窗口读取 | **Channel Adapter** | 翻译为协议上下文后上交 Core |
| 出站补发去重缓存、按键串行队列、诊断、断线补发 | **Channel Adapter** | 入站幂等与出站补发去重分开：出站缓存归 Adapter |
| DSH 宿主 session/agent 创建与恢复、权限 / 预设解析、turn 绑定与事件对账（claimed / turn start / turn end）、工具面探测、审批 broker、user questions、deferred delivery、progress 流、thread sessions、卡片 / 图片 / 文件出站、`/menu` / `/preset` / `/model` 等命令 | **Host Bridge** | 宿主会话 / agent 生命周期，既不是飞书渠道细节，也不是纯协议规则；通过 §3.2 能力接口与 Core 交互 |
| 普通会话与只读 Peer 会话的宿主映射、权限写失败 fail-closed | **Host Bridge** | 宿主会话能力声明与降级路径由 Host Bridge 上报 |
| Relay 概念状态（`initiated` / `relaying` / `stopped`） | **Core** | 纯规则判定；持久化与线协议字段严格使用 v0.2 `RelayState`，概念状态名不替代协议字段 |
| 入站 `message_id` 幂等判定 | **Core** | 经 `DedupStore` 端口统一裁决（§7.2）；不放入 Adapter 出站缓存 |
| 来源类型与信任等级 → 记忆写入决策 | **Core** | 策略表单点维护；适配器不自行决定某来源是否入库 |
| 命令解析与校验（`/relay`、停止信号等） | **Core** | 渠道层向 Core 透传 `msg_type` 与 `mentions[]`（飞书入站会将 `<at>` 改写为 `@_user_N` + `mentions[]`）；不在渠道侧解析命令语义 |
| `[PEER_STOP]` 拦截优先级 | **Core** | 位于发送者鉴权之后、合并窗口 / 串行队列之前（对齐 RFC-001 §5.2） |
| 信任分类规则 | **Core** | 适配器提供身份与名册输入，分类判定由 Core 规则完成 |

### 3.2 Core → Host Bridge 能力接口

Core 不直接触碰宿主会话 API，所有宿主能力经 Host Bridge 接口调用；接口契约写进 adapter spec，最终方法命名在实现 PR 对齐：

| 接口 | 职责 |
| :--- | :--- |
| `peerReady()` | 探测宿主侧 peer 会话是否可建立、工具面是否就绪 |
| `resolvePermission()` | 按 `agentPreset + permissionPreset` 解析 peer 会话权限，权限写失败 fail-closed |
| `probeTools()` | 探测宿主可用工具面，供 Core 判定只读 / 写能力边界 |
| `submitPeerTurn()` | 向 peer 会话提交一轮回合，返回 turn 句柄 |
| `onTurn()` | 订阅 turn 事件（claimed / start / end），按 `requestId` 对账回合 |
| `archiveSession()` | 会话归档与恢复，供回滚与重连使用 |

## 4. 复用边界与许可证

`im-connect` 作为已验证的设计参考；接口形状可以参照，源码不直接拷贝到自研模块。按 D1 决定，pinned 1.0.58 基线以 vendor fork / 补丁层方式保留，fork 内必须保留 Apache-2.0 原始 `LICENSE` / `NOTICE`；后续绞杀者替换的模块不引用旧包运行时代码。

| 参考结构（成熟设计） | 新桥接归属 | 复用性质 |
| :--- | :--- | :--- |
| 渠道适配器接口与生命周期（注册 / 启停 / 注销） | Channel Adapter 接口与工厂 | 借鉴职责边界与状态划分 |
| 渠道工厂注册模式 | 自有工厂，按平台 / 宿主注册适配器 | 借鉴工厂模式，不复制实现 |
| 会话绑定与 agent 调用时机（binding / follow-up / handle） | Host Bridge 会话桥接模块 | 借鉴绑定关系与调用时机，对接宿主 API |
| 会话记录与会话键设计 | 自有会话记录与会话键 | 借鉴键设计与恢复约定 |
| 有界去重存储、按键串行队列、mention 策略、诊断、补发存储 | 自有对应模块（按需裁剪） | 借鉴模块结构，避免重复踩坑 |

## 5. 记忆与会话隔离

### 5.1 记忆写入策略

**第一层：`source.kind` 策略表**

| `source.kind` | 写入决策 | 说明 |
| :--- | :--- | :--- |
| `user` | allow（仅限 owner） | 仅经 Core 鉴权为 `trust_level === 'owner'` 的人类发言可进入事实记忆抽取；群内未授权成员必须 deny |
| `peer-relay` | deny | 接力会话内可见，但不入库 |
| `system` | deny | 系统消息不入库 |
| `schedule` | deny | 定时触发消息不入库 |
| `proactive` | deny | 主动推送消息不入库 |
| 未登记类型 | deny（默认安全） | 新来源类型未登记前一律拒绝 |

现有 v0.2 Schema 与 `core-py` 只维护三态 `trust_level`：`owner` / `peer_bot` / `group_member`。飞书群普通成员在事件上同样是 `sender_type="user"`，不能据此写入记忆；`group_member` / `group-member` 未授权发言一律 deny。

**第二层：会话角色双锁**

`source.kind` 是生产方自报，存在被误标为 `user` 的风险。Core 侧额外加一道角色锁：`role === 'peer'` 的会话无论 `kind` 为何，一律 deny。

**deny 时机**：所有 deny 判定发生在 ingest 写入前（写入前过滤），不是抽取后丢弃。

**策略表归属**：记忆写入策略表属于 DSH 宿主 / Core-TS 扩展模块；不强求写入线协议 Schema 或 `core-py`。`source.kind`（来源身份）与 Peer 会话只读标记相互分离，互不覆盖。

### 5.2 只读 Peer 会话断言（沿用 RFC-002 DSH-2 口径，不降低）

1. 会话工具面为空，或 guard `deny-all`（若保留只读探测工具，须在工具层硬拒全部写 / exec / 审批工具）；
2. `sandbox = read-only`；
3. `approval = never`；
4. 出站发送层仅允许文本（`text_relay` / `card_report`），禁止出站发图、发文件或修改外部系统。

上述断言通过 Peer 会话创建日志 / 配置快照留证；行为级负面验证在 harness / 单元测试中完成（例如意外注册写、exec、审批、发图工具时 guard 仍 100% 拒绝）。

## 6. 协议契约影响

- 本 RFC **不新增 Schema 字段**，不改写 `protocol/schema/*.schema.json`。
- 后续若确需补充渠道能力声明或来源类型枚举，必须以 Schema 为单一权威源，通过 `tools/schema/build.py` 重新生成 TS / Python 模型；`types.generated.ts` 为生成物，禁止手改，适配器契约仅写在 `packages/dsh-adapter-spec/types.ts`。
- 适配器在持久化与线协议边界完成 camelCase ↔ snake_case 无损映射（口径同 RFC-002 §6）。
- Relay 概念状态名与 v0.2 `RelayState` 持久化 / 线协议字段分开；实现不得用概念名替代协议枚举。

## 7. 迁移与回滚路线

### 7.1 Phase 0 · 盘点与 parity 矩阵

记录现有补丁涉及文件、基线版本、完整 diff 与重放命令，写入迁移文档；并产出 **parity 能力矩阵**，逐项标注处置口径与回归用例：

| 能力项（示例） | 处置口径（必须支持 / 可裁剪 / 明确不做） | 回归用例 |
| :--- | :--- | :--- |
| 长连接 / 重连 | 待矩阵签字 | 待补 |
| merge 窗口 | 待矩阵签字 | 待补 |
| 命令全家桶（`/relay`、`/menu`、`/preset`、`/model` 等） | 待矩阵签字 | 待补 |
| 审批 broker / user questions | 待矩阵签字 | 待补 |
| deferred 补发 / progress 流 | 待矩阵签字 | 待补 |
| 卡片 / 图片 / 文件出站 | 待矩阵签字 | 待补 |
| thread sessions | 待矩阵签字 | 待补 |
| 模型 / 预设切换、`/sessions`、空闲轮换、诊断 API | 待矩阵签字 | 待补 |

2026-12-13 双端实测基线（C-1、A、B、C-2、主人可写会话回归）作为矩阵「现有实现行为」一列的取证依据。矩阵未签字不进入 Phase 1。

### 7.2 Phase 1 · D1 路线：pinned 基线 + 绞杀者替换

**路线**：将 `im-connect@1.0.58` pin 进自有 fork / vendor 层，保留 LICENSE / NOTICE 与补丁层；先解耦会话 store 与 transport 单例，替换顺序为：

1. 会话 / 连接生命周期接缝；
2. 入站 `message_id` 幂等去重接缝；
3. 再逐步替换底层 transport；
4. 稳态边角功能（审批、卡片、线程会话等）后置替换。

**三道防漂移校验门**：

1. **导出符号契约**：upstream 公开导出符号（如 `sessionStoreFactory` / DI token）存在性与签名契约单测；加载阶段失败或异常 store 必须 fail-closed 拒启。
2. **基线快照与完整性**：`im-connect@1.0.58` API surface 快照 diff + tarball integrity + 补丁基线哈希门。
3. **CI 补丁可重放**：CI 在干净 checkout 上强制全量补丁 `0 reject` apply；出现 reject 即阻塞并转人工评审。

**Phase 1 六项硬退出标准**：

1. fake store 驱动全量单测，不建立真实连接；
2. 入站幂等单测 + 一次真实重连实测；
3. 归档自动重建与三项校验失败回滚，且无孤儿 agent；
4. `/relay reset` 在「stat 缺失 + live 未知」时改回 fail-closed；
5. 干净 checkout `0 reject` apply + 哈希固化 CI；
6. 契约测试与 surface 快照门全绿。

**`DedupStore` 端口口径**：

- **主幂等键**：Core 主幂等键固定为 `chat_id + message_id`；严禁绑定易变的宿主 `session_id`，防止会话归档重建期间重放消息穿透去重。
- **部署形态**：鉴于飞书同 `app_id` 单播限制（RFC-002 §4.5），节点严格单实例部署。Core 通过极薄同步 `DedupStore` 端口由 DSH 宿主注入本地单写者 SQLite（WAL，禁用 NFS）。
- **状态**：`inflight` / `done` / `aborted` 三态；辅以短 `boot_time` 水位粗筛，水位不做最终裁决。
- **竞态与中止语义**：`WHERE state = 'inflight'` 原子条件更新保证已提交 `done` 永不被晚到 `aborted` 覆盖；`/stop` 与 `[PEER_STOP]` 同步将 `inflight` 及待处理队列落 `aborted`，`fsync` 后再销毁上下文；tombstone 仅针对单条 `message_id`；意外崩溃按租约重试 ≤ 2 次后转 `[NEEDS_OWNER]` 告警。
- **边界拆分**：卡片 / 非消息事件如需按 `event_id` 去重，放在 Adapter 外层短期表，与 Core 去重端口分离。

### 7.3 Phase 2 · 切换宿主桥接（shadow mode + 门禁）

- **Shadow mode 旁路对比**：新桥接先只旁路记录、不投递，与旧桥接对比五类项——入站分类、@ 解析、群史窗口、出站 payload、计数；连续 ≥2 天零差异才允许切投递。
- **Phase 2 门禁（三项缺一不进 Phase 3）**：
  1. 真实群跑满约定天数；
  2. DSH-1 / DSH-2 全项通过；
  3. parity 表签字。
- 旧渠道包在签字确认前保留可用。

### 7.4 会话连续性与回滚口径

- **会话键复用**：新桥接复用原会话键 `channel:kind:chatId(+thread)`，避免切换后新建会话 ID 与旧 `sessions.json` 映射不同导致丢绑定。
- **回滚映射**：回滚到旧包时，新旧会话键映射与找回方式写入迁移文档；回滚后接力状态复位：`auto_relay_enabled = false`，不自动恢复自动接力。
- 各宿主的状态文件、日志、媒体缓存严格隔离在各自运行目录。
- 补丁基线、文件清单与重放命令是 Phase 0 的必交付项；缺失则不进入 Phase 2。

### 7.5 Q5 迁移材料可并行

基线哈希、三段补丁链、重放顺序、回滚步骤、最终文件哈希属于现状记录，不依赖路线选择（fork 或自研都需要这份基线材料）。DSH 侧可独立提交迁移文档 PR，范围限定为迁移 / 回滚文档与补丁产物，不改 Schema、契约与运行时代码，并与本 RFC 修订避免同文件冲突。

### 7.6 Phase 3 · 下线旧依赖

Phase 2 门禁满足、稳态运行验收通过后，卸载 im-connect 旧包，移除遗留配置；迁移与回滚步骤归档。

## 8. 验收标准（继承现有门禁，不削弱）

- 实测发出真 `<at>` 纯文本消息可唤醒对端节点，`body` 内无残留 `<at>` / `@_user_N`；单条 ≤ 4000 字且永不拆条。
- 群内 `/relay` 系列指令必须显式真 `@` 目标节点（`@self /relay ...`）；未 @ 对应节点不得误触发（对齐 RFC-001 / RFC-002 `1cb1966`）。
- 重放同一 `message_id` 事件不重复触发推理，不累加计数；Core 幂等键为 `chat_id + message_id`，不绑定宿主 `session_id`。
- 合法文本 `[PEER_STOP]` 命中时 LLM 零调用、零回复、计数器不变；交互卡片内夹带或未授权陌生人发送的停止帧不触发停火；拦截顺序为发送者鉴权之后、合并窗口 / 串行队列之前。
- `auto_relay_enabled === false` 时，即使主人已激活且接力开关就绪，也阻断自动 Peer 回合提交；进程重启或配置变更后强制回落 `false`。
- Peer 会话满足 §5.2 四条只读断言，并留证；负面行为由自动化测试验证。
- Shadow mode 五类对比连续 ≥2 天零差异；Phase 2 门禁三项齐全。
- 契约夹具（valid / invalid）保持原样；`build.py --check`、`validate.py`、Python 单测、`tsc --strict --noEmit` 全部 exit 0。

## 9. 开放问题与收口状态

| # | 问题 | 状态与结论 |
| :--- | :--- | :--- |
| Q1 | TS 中继 Core 置于新 `packages/core-ts`，还是留在 `dsh-adapter-spec` 内分模块 | **已采纳**：新建 `packages/core-ts`，与 `core-py` 对称，类型由 `protocol/schema` 生成；`dsh-adapter-spec` 保持纯契约，不放运行时 |
| Q2 / D2 | DSH 宿主桥接独立仓库的名称与归属 | **已拍板**：`ddt2501/dsh-feishu-bridge`（Apache-2.0 兼容），承载 DSH 宿主桥接实现、README 与协议版本矩阵；协议仓只放 RFC、Schema、fixtures、`core-py`、`core-ts` |
| Q3 | AGY 进程模型（常驻 / 短进程）与会话是否落盘；是否存在群外、后台、跨会话接力触发 | **已答复**：常驻薄通道 Python 进程（单 WS 长连接）+ 按需拉起短生命周期 `agy -p ... --resume` 子进程；Peer 回合强制 `--mode plan --sandbox`；轻量路由索引落盘本地，进程重启强制 `auto_relay_enabled = false`；无群外、后台或跨会话自动接力触发。AGY v0.2 接线已完成，48/48 单测通过 |
| Q4 | 除 `peer-relay` 外是否还有其他来源类型需要进入策略表 | **已采纳**：保留来源类型枚举扩展位，未登记类型默认 deny |
| Q5 | 现有 im-connect 补丁的基线版本、改动文件清单与重放命令 | **已采纳**：基线 `1.0.58` + 三段增量链记入迁移文档，DSH 侧独立迁移文档 PR 可并行（§7.5） |
| D1 | vendor fork 过渡路线 vs 自研直写 | **已拍板**：pinned `1.0.58` + 补丁层 / vendor fork 绞杀者模式；接缝顺序、防漂移门与退出标准见 §7.2 |

## 10. 后续 PR 顺序

1. 本 RFC 文档修订（docs-only，不改 Schema / Python / TS 实现代码）；
2. 契约澄清或补充（仅当评审确认存在必要字段缺口）；
3. DSH Adapter spec 拆分：Channel Adapter / Host Bridge / Core 边界与能力接口，以及 `core-ts` 类型契约；
4. DSH 宿主桥接实现（独立仓 `ddt2501/dsh-feishu-bridge`，按 §7.2 D1 路线启动）；
5. AGY 侧增量契约同步（运行时接线已完成，仅按需补契约对齐）；
6. 跨端契约测试矩阵 + 迁移 / 回滚文档。
