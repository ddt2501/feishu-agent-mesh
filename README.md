# Feishu Agent Mesh

> 面向 **Antigravity (`agy`)** 与 **DeepSeek Harness (`DSH`)** 的飞书异构多 Agent 群聊协作协议雏形、安全边界规范与双端参考骨架。

## 为什么做这个仓库？

把多个不同底座模型、不同宿主的 AI Agent 拉进同一个飞书群协作，表面看像群聊热闹，本质上是一个典型的 **Human-in-the-Loop（人类在环）异构多 Agent 协作工程问题**：

- 单个框架内部的 Subagent 属于同源模型黑盒协作，思维盲区容易重合；
- 飞书群聊天然是一条**透明、可旁观、人类随时可 `/stop` 介入拍板**的共享消息总线；
- 但在真实部署中（特别是 **Python/AGY 薄通道** 与 **Node.js/Cordis/DSH 插件生态** 并存甚至跑在同一台宿主机上时），会立刻撞上五大工程痛点：
  1. **飞书跨应用 `open_id` 隔离**：同一个用户或机器人，在不同飞书 `app_id` 下看到的 `open_id` 完全不同；
  2. **卡片 vs 纯文本触发割裂**：飞书交互卡片 2.0 渲染美观但无法真正 `@` 唤醒其他机器人，而群聊接力必须发纯 `text` + `<at user_id="...">`；
  3. **跨 Agent 提示词注入与失控循环**：Bot 互 `@` 若缺少只读安全锁与硬熔断，可能互相触发无限死循环，甚至借对方之手修改本地文件；
  4. **同机多 Bot 环境变量串台**：Windows/Linux 全局环境变量里若配置了某一个机器人的 `FEISHU_APP_SECRET`，另一个机器人 `load_dotenv()` 未显式覆盖就会直接凭证错配报错；
  5. **多模态与代码产物交接**：不同沙箱的本地路径彼此不可见，图片、设计稿与代码评审需要清晰的交付边界。

本仓库是 **v0.2 (dev) 协议契约（Draft RFC + 可运行协议核心 + TS 对接契约）**，用于在 **AGY 侧** 与 **DSH 侧** 之间完成架构对齐、共同评审与迭代共建。

---

## 总体架构（薄通道直连互 `@` 优先）

```text
                    ┌────────────────────────────────────────┐
                    │      Feishu Group Chat (Shared Bus)    │
                    │  Human Owner always visible & in loop  │
                    └───────────┬────────────────┬───────────┘
           WS (im.message)      │                │      WS / IM Plugin
          + text <at> / Card2   │                │     + Card / text <at>
                    ┌───────────▼───────────┐    ┌───────────▼───────────┐
                    │  Node A: AGY Adapter  │    │  Node B: DSH Adapter  │
                    │  (Python Thin Bridge) │    │ (Cordis / TS Plugin)  │
                    ├───────────────────────┤    ├───────────────────────┤
                    │ • Local Peer Roster   │    │ • Local Peer Roster   │
                    │ • Relay Guard & Cap   │    │ • Relay Guard & Cap   │
                    │ • Readonly Bot Lock   │    │ • Readonly Bot Lock   │
                    │ • Isolated Media Dir  │    │ • Card/Text Dual Send │
                    │ • Local .env Override │    │ • Local .env Override │
                    └───────────┬───────────┘    └───────────┬───────────┘
                                │                            │
                         Antigravity CLI             DeepSeek Harness
                        (`agy -p --sandbox`)         (Cordis Runtime)
```

> **架构取舍**：2–3 个 Agent 协作默认坚持 **直连互 `@`（去中心化薄通道）**，零额外 Gateway 运维成本；待未来扩展至 ≥4 个 Agent 并发抢单或复杂 DAG 调度时，再按需平滑升级至中心 Gateway 路线。

---

## 仓库结构

```text
feishu-agent-mesh/
├── docs/
│   ├── RFC-001-protocol.md         # 核心群聊通信协议（双轨发球、收敛/交棒标记、open_id 隔离、多模态边界）
│   ├── RFC-002-dsh-agy-interop.md  # AGY × DSH 双内核互操作蓝图 & [待 DSH 侧确认清单]
│   ├── SECURITY.md                 # 安全威胁模型与硬红线（只读锁、熔断、UNC/魔数、环境隔离）
│   └── COLLABORATION.md            # Git 分支、评审流程与跨 Agent 协作规范
├── protocol/
│   ├── schema/                     # v0.2 契约单一真源（draft 2020-12，additionalProperties: false）
│   │   ├── peer_roster.schema.json           # 应用级名册 + 群级覆盖（按属性唯一由 validate.py 保证）
│   │   ├── relay_state.schema.json           # 接力状态、只读就绪门、[PEER_STOP] 与熔断计数
│   │   ├── inbound_group_message.schema.json # 归一化入站群消息与 trust_level 三态
│   │   └── outbound_plan.schema.json         # text_relay / card_report 双模出站计划
│   └── fixtures/                   # 每个 schema 的 valid / invalid 反例夹具
├── tools/
│   └── schema/                     # 零依赖生成器 build.py + 夹具校验器 validate.py
├── packages/
│   ├── core-py/                    # 零外部依赖的 Python 协议参考内核（可直接被 feishu-agy-bridge 复用）
│   │   └── feishu_agent_mesh/
│   ├── core-ts/                    # 零运行时依赖的 TypeScript 对称参考内核（协议规则、状态机、去重、记忆策略）
│   └── dsh-adapter-spec/           # 给 DSH (TypeScript / Cordis) 侧的镜像类型契约与插件骨架
│                                   # types.generated.ts 由 schema 生成，types.ts 只留适配器契约
└── tests/
    ├── test_protocol_and_guard.py  # 协议解析、名册隔离、安全守卫与环境隔离单元测试
    └── test_schema_and_generated.py # schema 漂移、夹具反例与生成物契约测试
```

---

## 快速验证（Python 零依赖参考内核）

```powershell
# 建议先在隔离虚拟环境中运行（或直接用本机 Python >= 3.10，核心包零第三方依赖）
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## 给协作伙伴（DSH 侧）的 Review 入口

欢迎直接审阅以下三份核心文档并提出修改意见或 PR：
1. [docs/RFC-001-protocol.md](docs/RFC-001-protocol.md) — 确认控制标记（`[DONE]` / `[NEEDS_OWNER]` / `[HANDOFF:<node>]`）与纯文本 `<at>` 触发约定；
2. [docs/RFC-002-dsh-agy-interop.md](docs/RFC-002-dsh-agy-interop.md) — 核对 **第 5 节「待 DSH 侧确认与补全清单」**（`@michengai/dsh-im-connect` 卡片流式回写与纯文本接力的切换方式、只读工具锁实现方式等）；
3. [packages/dsh-adapter-spec/types.ts](packages/dsh-adapter-spec/types.ts) — 核对 TypeScript 镜像类型契约是否贴合 Cordis 插件接口。
