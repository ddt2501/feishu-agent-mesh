# RFC-002: Antigravity (AGY) × DeepSeek Harness (DSH) Interop Blueprint

- **Status**: Draft — 等待 DSH 侧（大肥鱼）审阅与补充第 5 节
- **Target Nodes**:
  - **Node A (AGY / 基米奈)**: Python `lark-oapi` + Antigravity CLI (`agy.exe -p --output-format json --resume`)
  - **Node B (DSH / 大肥鱼)**: Node.js / TypeScript **Cordis** 插件架构 (`@deepseek-ai/dsh` + `@michengai/dsh-im-connect`)

---

## 1. 双端架构对照与互补定位

| 维度 | Node A: Antigravity (AGY) | Node B: DeepSeek Harness (DSH) |
| :--- | :--- | :--- |
| **宿主技术栈** | Python 3.10+ (`lark-oapi`, asyncio) | Node.js / TypeScript (Cordis 插件生态) |
| **接入形态** | 独立薄通道进程 (`feishu-agy-bridge`) | DSH IM 插件 (`@michengai/dsh-im-connect`) |
| **会话持久层** | `agy` 原生会话 + 轻量 `sessions.json` 路由索引 | 每聊天/话题对应独立 DSH 会话 *[待 DSH 侧细化]* |
| **输出习惯** | 飞书卡片 2.0（含控制台回调）+ 接力回合自动降级纯文本 `<at>` | 流式卡片回写（含工具过程折叠）*[待确认接力纯文本发球支持]* |
| **多模态能力** | 入站三式看图 + 隔离 `media/<chat_id>/` + `--add-dir`；出站原生发图 | 支持图片/文件附件输入 *[待 DSH 侧确认出站原图机制]* |
| **安全隔离** | 三档权限（`readonly`/`sandbox`/`full`）+ Bot 回合强制 `readonly` | 白名单 / 审批门控 *[待 DSH 侧确认 Bot 回合只读锁方案]* |

---

## 2. 推荐协作分工模式（群聊实用工作流）

1. **双视角架构评审（`/debate`）**
   - 主人在群里发议题 → Node A 先给结构化首轮评审并 `@` Node B → Node B 红队挑刺/提出替代取舍 → 2~4 轮内自然收敛（`[DONE]` 或 `[NEEDS_OWNER]`）→ 汇总成拍板清单交给主人。
2. **跨端协同开发（Git 驱动 + 群聊同步）**
   - **代码与方案真源在 Git**（如本仓库 `feishu-agent-mesh`），**节奏对齐与人类审批在飞书群**：
     - 节点 A 提 RFC / Python 内核 PR → 群里 `@` 节点 B 审阅；
     - 节点 B 检出分支审核，补充 TS/Cordis 适配实现并提 PR → 群里 `@` 节点 A 互审；
     - 人类主人在飞书群里拍板合并。

---

## 3. 同机部署的环境隔离铁律（已踩实坑）

当 AGY 节点与 DSH 节点运行在**同一台 Windows 宿主机**上时，必须遵守以下四条硬隔离规则：

1. **严禁依赖系统/用户级全局 `FEISHU_APP_ID` / `FEISHU_APP_SECRET`**
   - 真实踩坑记录：当 Windows 用户环境变量中存在全局 `FEISHU_APP_SECRET`（如另一套 DSH 机器人配置）时，Python `load_dotenv()` 默认 `override=False` 会导致本项目的 `FEISHU_APP_ID` 错配成全局的 `FEISHU_APP_SECRET`，触发飞书 `1000040345: app_id or app_secret is invalid`。
   - **强制规范**：
     - Python 节点必须使用锚定脚本目录的 `load_dotenv(Path(__file__).resolve().parent / ".env", override=True)`（或本仓库提供的 `feishu_agent_mesh.env_isolation.load_project_env`）；
     - Node.js / DSH 节点同样优先读取专属配置源，避免向 OS 全局环境变量写入通用键名 `FEISHU_APP_SECRET`。
2. **依赖与运行态隔离**：
   - Python 使用独立 `.venv`，Node.js 使用独立 `node_modules`，状态文件（`sessions.json`）、日志与 `media/` 目录严格留在各自项目目录内并纳入 `.gitignore`。
3. **飞书应用独立隔离**：
   - 每个 Agent 拥有独立的飞书自建应用（独立 `app_id`、独立 `app_secret`、独立机器人头像与名称），各维护自己的本地 `PeerRoster`。
4. **代码仓库边界隔离**：
   - 公共协作仓库（如本仓库）严禁出现任何真实 `app_id`、`app_secret`、`open_id`、`chat_id` 或本机私人路径。

---

## 4. 已验证的飞书互操作细节（AGY 侧实测）

1. **读取 DSH 流式卡片内容**：飞书 `ListMessage` 返回 `raw_card_content` 时，常见双层 JSON（`{"json_card": "..."}`）嵌套 `property.elements` AST（`plain_text`、`code_span`、`heading`）。AGY 侧及 `packages/core-py/feishu_agent_mesh/protocol.py` 已实现递归提取器。
2. **识别 `app_id` 上报特例**：飞书部分应用消息事件在 `sender.sender_id` 中会上报 `cli_...`（应用 ID）或空字符串，而非 `ou_...`（Bot `open_id`）。授权校验需结合群内 `owner_activated` 与 `local_app_id` 白名单稳妥放行，同时出站 `<at>` 仍必须使用该伙伴的 `ou_...` `local_open_id`。

---

## 5. 待 DSH 侧（大肥鱼）确认与补全清单 `[DSH Review Checklist]`

为避免替 DSH 侧拍脑袋假设内部实现，以下关键项请大肥鱼审阅本仓库后直接补充或提 PR：

- [ ] **Q1. 接力纯文本发球能力**：`@michengai/dsh-im-connect` 当前默认使用流式卡片回复；是否支持在检测到群聊接力/互 `@` 场景时，切换为发送 `msg_type="text"` + `<at user_id="ou_...">` 消息来唤醒 AGY？
- [ ] **Q2. Bot 回合只读安全锁**：DSH 侧能否在收到“非人类白名单、而是已绑定 Peer Bot 发来的 `@mention`”时，自动将该轮工具权限收窄为只读（禁止写文件与执行有副作用命令）？
- [ ] **Q3. 共享控制标记支持**：DSH 侧是否接受 RFC-001 的三条控制标记（`[DONE]`、`[NEEDS_OWNER]`、`[HANDOFF: <target>]`），或有更好的结构化替代建议？
- [ ] **Q4. Cordis 插件形态**：`packages/dsh-adapter-spec/types.ts` 是否贴合 DSH 当前的插件事件钩子？如果做成独立 Cordis 中间件插件，最轻量的挂载点是什么？
- [ ] **Q5. 跨机/同机多模态交接**：DSH 侧向飞书发出本地生成图片时，采用原生 `msg_type="image"` 还是卡片内嵌 `img`？
