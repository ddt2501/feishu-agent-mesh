/**
 * Compile-time contract tests for `types.ts` — negative cases only.
 *
 * CI runs `tsc --strict --noEmit` over this file together with `types.ts`.
 * An unused `@ts-expect-error` is itself a compile error, so these assertions
 * fail the build if the adapter signatures ever widen back to
 * `OutboundPlanForAdapter` (or if `PeerStopPlan.body` stops being the literal).
 *
 * This file is never emitted; keep it free of runtime code beyond type usage.
 */

import type {
  CardReportPlan,
  ChannelAdapter,
  DedupStore,
  HostBridge,
  MeshRelayAdapter,
  PeerStopPlan,
  PeerTurnParams,
  ProtocolMention,
  TextRelayPlan,
} from "./types.js";

declare const adapter: MeshRelayAdapter;
const channelAdapter: ChannelAdapter = adapter;
const hostBridge: HostBridge = adapter;
declare const dedupStore: DedupStore;
declare const mention: ProtocolMention;

void channelAdapter;
void hostBridge;
void dedupStore;
void mention;

declare let peerTurnParams: PeerTurnParams;

// @ts-expect-error peer turns are always read-only: forceReadOnly is the literal true
peerTurnParams.forceReadOnly = false;

void peerTurnParams;

declare const textRelayPlan: TextRelayPlan;
declare const cardReportPlan: CardReportPlan;
declare const peerStopPlan: PeerStopPlan;

// The narrow, correct calls must type-check.
adapter.sendPlainTextRelay("oc_group_demo", textRelayPlan);
adapter.sendOwnerReportCard("oc_group_demo", cardReportPlan);
adapter.sendPeerStop("oc_group_demo", peerStopPlan);

// @ts-expect-error a card_report plan must not be sent through the plain-text relay
adapter.sendPlainTextRelay("oc_group_demo", cardReportPlan);

// @ts-expect-error a text_relay plan must not be sent through the owner card path
adapter.sendOwnerReportCard("oc_group_demo", textRelayPlan);

// @ts-expect-error sendPeerStop only accepts the literal "[PEER_STOP]" body
adapter.sendPeerStop("oc_group_demo", { ...textRelayPlan, body: "[PEER_STOPPED]" });

// @ts-expect-error a [PEER_STOP] plan without `at` is not a TextRelayPlan
const stopWithoutTarget: PeerStopPlan = { ...cardReportPlan, body: "[PEER_STOP]" };

void stopWithoutTarget;
