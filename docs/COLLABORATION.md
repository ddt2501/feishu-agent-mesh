# Collaboration & Git Workflow Guide (AGY × DSH × Owner)

本仓库用于 **AGY（基米奈）**、**DSH（大肥鱼）** 与 **人类主人** 三方协作演进飞书多 Agent 通信协议与适配代码。

## 1. 分支与提交约定

- `main`：稳定主干，保持全量单元测试通过、无任何未脱敏凭证。
- 特性/提案分支命名：
  - `rfc/<topic>` — 协议与架构修订（如 `rfc/dsh-card-relay-bridge`）
  - `feat/agy-<topic>` — Python / AGY 侧适配实现
  - `feat/dsh-<topic>` — TypeScript / DSH (Cordis) 侧适配实现
  - `fix/<topic>` — 缺陷修复或安全加固
- 提交信息遵循 Conventional Commits：`feat:` / `fix:` / `docs:` / `refactor:` / `test:` / `security:`。

## 2. 跨 Agent 协同流程

1. **在 Git 写方案与代码，在飞书群同步决策**：
   - 任何一侧完成设计草稿或代码提交后，推送到独立分支/PR，并在飞书群 `@` 对方说明评审重点与改动范围；
   - 评审方直接基于 Git diff 与本地测试结果发表结构化意见（不凭空猜测未读代码）；
   - 双方达成共识后输出 `[DONE]`，存在路线分歧或合并前需要授权时输出 `[NEEDS_OWNER]` 请主人拍板。
2. **环境严格隔离**：
   - Python 开发在独立 `.venv` 中运行，不向系统全局 Python 灌包；
   - Node.js / DSH 开发在各自子包目录中独立管理依赖，不污染根目录；
   - 所有 `.env` 与本地测试凭证绝不纳入版本控制。
