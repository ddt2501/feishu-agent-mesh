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

import type {
  AtTarget,
  OutboundPlan,
  PeerIdentity,
} from "./types.generated.js";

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
 * Narrowed `OutboundPlan` view handed to the mesh adapter.
 *
 * Handwritten because the schema expresses the `at` ownership rule as an
 * `if`/`then`/`allOf` conditional that the generator cannot turn into a
 * discriminated type: a `text_relay` plan MUST carry `at`, a `card_report`
 * MUST NOT. The adapter renders the real
 * `<at user_id="{at.openId}">{at.displayName}</at>` from `at`; `body` never
 * contains the tag.
 */
export type OutboundPlanForAdapter =
  | (OutboundPlan & { deliveryMode: "text_relay"; at: AtTarget })
  | (OutboundPlan & { deliveryMode: "card_report"; at?: undefined });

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
  /** Abort/timeout budget for one peer turn, in milliseconds. */
  timeoutMs?: number;
  /**
   * Cancellation token. Aborting it MUST cancel the in-flight turn and stop
   * emitting events for it.
   */
  cancelToken?: AbortSignal;
}

/**
 * Structured failure detail carried by a terminal `error` event.
 */
export interface TurnError {
  /** Stable machine-readable code, e.g. `"peer_turn_timeout"`. */
  code: string;
  /** Human-readable message safe to show in an owner card. */
  message: string;
  /** True when retrying the same turn may succeed. */
  retriable?: boolean;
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
  /** MUST be present when `type === "error"`; absent otherwise. */
  error?: TurnError;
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
   * only relay transport. The adapter builds `textWithAtTag` from
   * `OutboundPlanForAdapter` (`at` + `body` + footer); the plan's `body` never
   * contains the tag itself.
   */
  sendPlainTextRelay(chatId: string, textWithAtTag: string): Promise<void>;

  /**
   * Send the plain-text `[PEER_STOP]` control frame carrying a real `<at>` to
   * the peer. The receiver MUST intercept it at the inbound layer before any
   * LLM call, set `RelayState.peerStopReceived`, and stay silent; it is never
   * forwarded as a prompt.
   */
  sendPeerStop(chatId: string, at: AtTarget): Promise<void>;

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
  submitPeerTurn(params: PeerTurnParams): Promise<{
    turnId: string;
    messageId: string;
    /** Cancel this turn; equivalent to `cancelPeerTurn(turnId)`. */
    cancel(): Promise<void>;
  }>;

  /** Cancel an in-flight peer turn. No further events for it may arrive. */
  cancelPeerTurn(turnId: string): Promise<void>;

  /**
   * Register the single handler for turn events. Events may arrive after
   * `submitPeerTurn` resolved; `final` and `error` are terminal for a turnId.
   */
  onTurnEvent(handler: (event: TurnEvent) => void): void;
}
