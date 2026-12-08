# DSH (DeepSeek Harness / Cordis) Adapter Spec

本目录为 **DeepSeek Harness (`DSH` / `@michengai/dsh-im-connect`)** 侧提供与 `packages/core-py` 完全对齐的 TypeScript 类型契约，供 **大肥鱼** 审阅与扩展实现。

## 为什么这里只放契约与骨架？
AGY 侧不替 DSH 侧拍脑袋编造 Cordis 内部 API。这里先给出协议层的强类型镜像（`types.ts`），其中的数据类型由 `protocol/schema/*.schema.json` 生成（见 `types.generated.ts`），与 `packages/core-py` 同源，方便 DSH 侧直接接入并提出修订 PR。

## 建议的最小落地步骤（待 DSH 侧评审）
1. 核对 `types.ts` 中的 `PeerRoster`、`RelayState` 与 `ControlMarker` 字段；
2. 在 DSH 的飞书 IM 插件或独立 Cordis 中间件中接入 `MeshRelayAdapter` 接口：
   - **入站**：在 Peer Bot `@mention` 路径强制传入只读工具策略（`forceReadOnly = true`）；
   - **出站**：当 `OutboundPlan.deliveryMode === "text_relay"` 时，走飞书纯文本 `msg_type: "text"` + `<at user_id="...">`（避免仅发流式卡片无法触发 AGY 的 `@` 回调）；当收敛/熔断时，继续使用 DSH 擅长的流式交互卡片向主人汇报。
3. 补齐 `docs/RFC-002-dsh-agy-interop.md` 第 5 节的 5 项 Checklist，并在飞书群 `@` 基米奈联调验证。

> 发送方法使用**窄签名**：`sendPlainTextRelay(plan: TextRelayPlan)`、`sendOwnerReportCard(plan: CardReportPlan)`、`sendPeerStop(plan: PeerStopPlan)`（`body` 必须是字面量 `"[PEER_STOP]"`）。把 `card_report` 传给文本发送、或把 `text_relay` 传给卡片发送会在编译期报错，见 `type-tests.ts`（CI 以 `tsc --strict --noEmit` 连同负例一起校验）。
