# Collaboration & Git Workflow Guide (AGY × DSH × Owner)

本仓库用于 **AGY（基米奈）**、**DSH（大肥鱼）** 与 **人类主人** 三方协作演进飞书多 Agent 通信协议与适配代码。

---

## 1. 分支与提交约定

- `main`：稳定主干，保持全量测试与契约门禁通过、无任何未脱敏凭证或私有本地路径。
- 特性/提案分支命名：
  - `rfc/<topic>` — 协议与架构修订（如 `rfc/v0.2-alignment`）
  - `feat/agy-<topic>` — Python / AGY 侧适配实现
  - `feat/dsh-<topic>` — TypeScript / DSH (Cordis) 侧适配实现
  - `fix/<topic>` — 缺陷修复或安全加固
- 提交信息遵循 Conventional Commits：`feat:` / `fix:` / `docs:` / `refactor:` / `test:` / `security:`。

---

## 2. 跨 Agent 协同流程与治理规则

1. **在 Git 写方案与代码，在飞书群同步决策**：
   - 任何一侧完成设计草稿或代码提交后，推送到独立分支/PR，并在飞书群 `@` 对方说明评审重点与改动范围；
   - 评审方直接基于真实 `git diff` 与本地测试输出发表结构化意见（不凭空猜测未读代码）。
2. **4 轮技术对齐上限与 Lead Dev 拍板规则**：
   - 双方在群聊中就架构或 PR 进行技术对齐时，**每人最多来回 4 轮**（先收敛分歧，禁止无休止拉扯）；
   - 4 轮内达成共识立即以 `[DONE]` 收尾；
   - 若满 4 轮仍有次要分歧（涉及核心安全红线除外），由本项目的**主开发（Lead Dev）最终拍板定案并推进执行**；需要人类授权时以 `[NEEDS_OWNER]` 交由主人拍板。
3. **Dev → QA → Audit 独立干净子代理闭环**：
   - 凡涉及代码功能开发、核心逻辑重构、协议/桥接改造、权限与安全边界修改，必须拆分为三个独立子代理阶段推进：**开发（Dev）→ 测试（QA）→ 只读审计（Audit）**；
   - 子代理保持零聊天人设、零闲聊历史污染，仅接收纯粹的技术目标、约束边界与验收标准；
   - **Audit 发现任何 P0 或 P1 阻塞项均禁止合入**，必须打回修复并重新执行测试与复审，直到 **0 阻塞项 + 全量门禁实跑通过**。

---

## 3. JSON Schema 单一真源（SSOT）工作流

`protocol/schema/*.schema.json` 是 v0.2 协议的**唯一真源**。**严禁手工修改**以下生成产物：
- `packages/dsh-adapter-spec/types.generated.ts`
- `packages/core-py/feishu_agent_mesh/models_generated.py`
- `packages/core-py/feishu_agent_mesh/schema/*.schema.json`

### 字段或协议变更标准流程
1. 修改 `protocol/schema/*.schema.json`（线协议字段使用 `snake_case`）；
2. 运行生成脚本同步双端绑定与包内 Schema 副本：
   ```powershell
   python tools/schema/build.py
   ```
3. 如需扩展运行时行为或边界夹具，同步更新手写薄层（`packages/dsh-adapter-spec/types.ts`、`models.py`、`wire.py`、`contract.py`）与 `protocol/fixtures/`；
4. 合入前必须全部通过以下 CI 门禁：
   ```powershell
   python tools/schema/build.py --check
   python tools/schema/validate.py
   python -m unittest discover -s tests -v
   npx -y -p typescript@5 tsc --strict --noEmit packages/dsh-adapter-spec/types.ts packages/dsh-adapter-spec/type-tests.ts
   ```

---

## 4. 环境严格隔离

- Python 开发在独立 `.venv` 中运行，不向系统全局 Python 灌包；
- Node.js / DSH 开发在各自子包目录中独立管理依赖，不污染仓库根目录；
- 所有 `.env`、运行态状态文件（`sessions.json`）、本地媒体缓存（`media/`）与测试凭证绝不纳入版本控制；公共仓库严禁出现真实 Feishu ID（`ou_` / `oc_` / `cli_` 真实哈希）、密钥或本机私人路径。
