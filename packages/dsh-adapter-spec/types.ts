/**
 * Feishu Agent Mesh v0.2 — TypeScript Contract for DeepSeek Harness (DSH / Cordis)
 *
 * SINGLE SOURCE OF TRUTH: `protocol/schema/*.schema.json`.
 * Every data shape below is re-exported from `types.generated.ts`, which is
 * rendered by `python tools/schema/build.py`. Do not hand-edit field shapes:
 * change the schema, regenerate, then verify with
 * `python tools/schema/build.py --check`.
 *
 * Only the adapter interface and the guard-decision type stay handwritten:
 * they describe DSH runtime behavior (event stream, submit semantics) that
 * cannot be expressed in a data schema.
 */

import type { PeerIdentity } from "./types.generated.js";

export type {
  AgentRuntime,
  AtTarget,
  ChatOverride,
  ContentType,
  ControlMarker,
  DeliveryMode,
  InboundGroupMessage,
  Mention,
  OutboundPlan,
  PeerIdentity,
  PeerRoster,
  RelayState,
  SenderType,
  TrustLevel,
} from "./types.generated.js";

/**
 * Guard verdict for an incoming group message.
 *
 * Handwritten because it is derived runtime state, not a wire payload.
 */
export interface InboundDecision {
  action: "ignore" | "emergency_stop" | "owner_turn" | "peer_turn";
  reason: string;
  /**
   * MUST be true for every `peer_turn` (non-negotiable security redline:
   * peer bot content is untrusted data and the turn must run read-only).
   */
  forceReadOnly: boolean;
  allowChatMediaMount: boolean;
  allowOutboundImages: boolean;
  peer?: PeerIdentity;
  turnIndex: number;
  isFinalTurn: boolean;
}

/**
 * Parameters for submitting one peer-triggered reasoning turn.
 *
 * Handwritten: this is a DSH-side runtime call, not a protocol payload.
 */
export interface PeerTurnParams {
  chatId: string;
  /**
   * Dedicated read-only peer session. DSH MUST route peer turns to a session
   * whose permission preset forbids file writes and command execution and
   * denies approvals, instead of reusing the owner's writable session.
   */
  sessionId: string;
  prompt: string;
  /** MUST be true for peer turns; the adapter MUST reject false here. */
  forceReadOnly: boolean;
  /** Inbound Feishu message_id, used for idempotency and footer reconciliation. */
  messageId?: string;
  /** Turn number observed in the sender's footer (`peer_turn=...`), if any. */
  peerTurn?: number;
}

/**
 * Event emitted by `MeshRelayAdapter.onTurnEvent` for a submitted peer turn.
 *
 * Handwritten: DSH turns are async event streams, not synchronous return
 * values, so this cannot be generated from a data schema.
 */
export interface TurnEvent {
  turnId: string;
  type: "progress" | "final" | "error";
  text?: string;
}

/**
 * Minimal adapter interface a Cordis / DSH IM plugin must implement to join
 * the mesh. Peer turns are asynchronous: submit returns immediately with ids
 * and progress/final/error arrive through the event callback.
 */
export interface MeshRelayAdapter {
  readonly nodeId: string;
  readonly appId: string;

  /**
   * Send plain text with a real Feishu `<at user_id="...">` tag to wake a peer
   * bot. Interactive cards do not trigger peer @ callbacks, so text is the
   * only relay transport.
   */
  sendPlainTextRelay(chatId: string, textWithAtTag: string): Promise<void>;

  /** Send a rich interactive card to report conclusions to the human owner. */
  sendOwnerReportCard(
    chatId: string,
    markdownBody: string,
    footerNote: string,
  ): Promise<void>;

  /**
   * Submit one peer-triggered turn. The adapter MUST route it to a read-only
   * session (`params.forceReadOnly === true`) and MUST NOT auto-submit when
   * `RelayState.autoRelayEnabled` is false.
   */
  submitPeerTurn(
    params: PeerTurnParams,
  ): Promise<{ turnId: string; messageId: string }>;

  /**
   * Register the single handler for turn events. Events may arrive after
   * `submitPeerTurn` resolved; `final` is terminal for a turnId.
   */
  onTurnEvent(handler: (event: TurnEvent) => void): void;
}
