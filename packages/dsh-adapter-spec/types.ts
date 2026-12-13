/**
 * Feishu Agent Mesh v0.2 — TypeScript Contract for DeepSeek Harness (DSH / Cordis)
 *
 * SINGLE SOURCE OF TRUTH: `protocol/schema/*.schema.json`.
 * Every data shape below is re-exported from `types.generated.ts`, which is
 * rendered by `python tools/schema/build.py`. Do not hand-edit field shapes:
 * change the schema, regenerate, then verify with
 * `python tools/schema/build.py --check`.
 *
 * Only the adapter interface, host bridge, dedup port, and guard-decision type
 * stay handwritten: they describe runtime behavior (event stream, permission
 * submission, session lifecycle) that cannot be expressed in a data schema.
 */

import type {
  AtTarget,
  InboundGroupMessage,
  Mention,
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
 * A `text_relay` plan: plain text with a real `<at>` target.
 *
 * Handwritten because the schema expresses the `at` ownership rule as an
 * `if`/`then`/`allOf` conditional that the generator cannot turn into a
 * discriminated type: a `text_relay` plan MUST carry `at`, a `card_report`
 * MUST NOT. The adapter (never the caller) renders exactly one
 * `<at user_id="{at.openId}">{at.displayName}</at>`; `body` is tag-free.
 */
export type TextRelayPlan = OutboundPlan & {
  deliveryMode: "text_relay";
  at: AtTarget;
};

/** A `card_report` plan: rich card for the human owner, never carries `at`. */
export type CardReportPlan = OutboundPlan & {
  deliveryMode: "card_report";
  at?: undefined;
};

/**
 * Narrowed `OutboundPlan` view handed to the mesh adapter.
 *
 * A `text_relay` plan MUST carry `at`; a `card_report` MUST NOT. The adapter
 * renders the real `<at user_id="{at.openId}">{at.displayName}</at>` itself,
 * so `body` never contains the tag.
 */
export type OutboundPlanForAdapter = TextRelayPlan | CardReportPlan;

/**
 * The exact plan shape for a `[PEER_STOP]` control frame.
 *
 * The frame is one plain-text Feishu message (`msg_type=text`), rendered by the
 * adapter as `<at user_id="{at.openId}">{at.displayName}</at>\n[PEER_STOP]`.
 * The receiver MUST intercept it at the inbound layer BEFORE any LLM call
 * (`protocol.parsePeerStop()`), set `RelayState.peerStopReceived`, and stay
 * silent; it is never forwarded as a prompt nor counted as a turn.
 */
export type PeerStopPlan = TextRelayPlan & { body: "[PEER_STOP]" };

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
  /** MUST be the literal `true` for peer turns (compile-time security redline). */
  forceReadOnly: true;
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
 * Event emitted by the adapter/host bridge for a submitted peer turn.
 *
 * Discriminated union so consumers cannot read `error` without narrowing on
 * `type === "error"` (and cannot read `text` on an error event).
 */
export type TurnEvent =
  | { type: "progress"; turnId: string; text: string }
  | { type: "final"; turnId: string; text: string }
  | { type: "error"; turnId: string; error: TurnError };

/**
 * Minimal channel-facing adapter interface a Cordis / DSH IM plugin implements.
 *
 * This layer owns Feishu transport: plain text versus card, real `<at>`
 * rendering, `msg_type`, and inbound event subscription. It does not own host
 * session permissions or peer tool probing; those belong to `HostBridge`.
 */
export interface ChannelAdapter {
  readonly nodeId: string;
  readonly appId: string;

  /**
   * Send a `text_relay` plan as Feishu plain text (`msg_type=text`):
   * the adapter renders `plan.at` into a real
   * `<at user_id="{at.openId}">{at.displayName}</at>` tag, then appends
   * `body` and `footer`. `plan.body` is tag-free and MUST be sent verbatim.
   */
  sendPlainTextRelay(chatId: string, plan: TextRelayPlan): Promise<void>;

  /**
   * Send a `card_report` plan as a rich Card 2.0 to the human owner. The card
   * MUST NOT contain an `<at>` tag; `body` and `footer` come from the plan.
   */
  sendOwnerReportCard(chatId: string, plan: CardReportPlan): Promise<void>;

  /**
   * Send the `[PEER_STOP]` control frame. `plan` MUST be a `text_relay` plan
   * whose body is exactly `[PEER_STOP]`; the adapter renders
   * `<at user_id="{at.openId}">{at.displayName}</at>\n[PEER_STOP]` as one
   * plain-text message.
   */
  sendPeerStop(chatId: string, plan: PeerStopPlan): Promise<void>;

  /**
   * Subscribe to normalized inbound group messages; return an unsubscribe
   * function. Direct messages are filtered by `HostBridge` or the upper
   * host layer and are outside this channel-adapter contract.
   */
  onInboundMessage(handler: (message: InboundGroupMessage) => void): () => void;
}

/**
 * Legacy combined adapter retained for the existing DSH plugin skeleton.
 *
 * Channel transport and host-session lifecycle remain declared once on
 * `ChannelAdapter` and `HostBridge`; this alias only adds the legacy
 * turn-cancellation and event-channel names expected by old callers.
 */
export type MeshRelayAdapter = ChannelAdapter &
  HostBridge & {
    /** Cancel an in-flight peer turn. No further events for it may arrive. */
    cancelPeerTurn(turnId: string): Promise<void>;

    /**
     * Register the handler for turn events and return an unsubscribe function.
     * Events may arrive after `submitPeerTurn` resolved; `final` and `error` are
     * terminal for a turnId. Calling the returned function stops delivery to
     * this handler and MUST be idempotent.
     */
    onTurnEvent(handler: (event: TurnEvent) => void): () => void;
  };

/** Permission request handed from the relay core to the host session bridge. */
export interface PeerPermissionRequest {
  chatId: string;
  peerLogicalId: string;
  peerOpenId: string;
  requestedTools: string[];
}

/** Permission resolution returned by the host. Peer turns MUST stay read-only. */
export interface PermissionResolution {
  allowed: boolean;
  reason: string;
  readOnly: boolean;
  deniedTools: string[];
}

/** Probed host tool surface for a dedicated peer session. */
export interface ProbedToolSurface {
  readOnly: boolean;
  fileWrite: boolean;
  commandExecution: boolean;
  mediaMount: boolean;
  outboundMedia: boolean;
  tools: string[];
}

/** Request to archive a peer or owner session through the host bridge. */
export interface SessionArchiveRequest {
  chatId: string;
  sessionId: string;
  peerLogicalId?: string;
  reason: string;
}

/**
 * Host Bridge: the boundary between the relay core and the host runtime that
 * owns sessions, permissions, tool probes, and session archives.
 *
 * The core never writes files, executes commands, mounts media, or sends
 * outbound images itself; it asks this bridge to probe and enforce those limits.
 */
export interface HostBridge {
  /** True only when the dedicated read-only peer session for `chatId` is ready. */
  peerReady(chatId: string): Promise<boolean>;

  /** Resolve a peer tool/permission request. A peer session must resolve read-only. */
  resolvePermission(request: PeerPermissionRequest): Promise<PermissionResolution>;

  /** Probe the host tool surface for a peer session before submitting a turn. */
  probeTools(chatId: string, peerLogicalId: string): Promise<ProbedToolSurface>;

  /** Submit one peer-triggered turn to the dedicated read-only host session. */
  submitPeerTurn(params: PeerTurnParams): Promise<{
    turnId: string;
    messageId: string;
    cancel(): Promise<void>;
  }>;

  /** Subscribe to turn events; return an unsubscribe function. */
  onTurn(handler: (event: TurnEvent) => void): () => void;

  /** Archive a session after relay stop, reset, or host-side failure. */
  archiveSession(request: SessionArchiveRequest): Promise<void>;
}

/** Terminal/active state for one inbound message in the dedup port. */
export type DedupStoreState = "inflight" | "done" | "aborted";

/** Claim result: a fresh claim, a repeated active claim, or an existing terminal record. */
export type DedupClaimOutcome = "claimed" | "replayed" | "terminal";

/** Lease and clock options for the reference in-memory store; production hosts inject the same semantics. */
export interface DedupClaimOptions {
  /** Lease duration in milliseconds. Defaults to the reference implementation's lease. */
  leaseMs?: number;
  /** Injectable clock timestamp for deterministic tests. */
  now?: number;
}

/** One recorded dedup entry. Terminal records MUST NOT be revived. */
export interface DedupRecord {
  key: DedupKey;
  state: DedupStoreState;
  firstSeenAt: number;
  terminalAt?: number;
  /** Number of times an expired inflight record has been reclaimed after its lease. */
  retryCount: number;
  /** Expiry time for an inflight lease; absent when the record does not lease. */
  leaseExpiresAt?: number;
}

/** Result returned when a caller attempts to claim an inbound message. */
export interface DedupClaim {
  outcome: DedupClaimOutcome;
  record: DedupRecord;
}

/**
 * Idempotency key. It MUST be `chat_id + message_id` only; the mutable host
 * `sessionId` is deliberately absent so archive/rebuild replay cannot bypass
 * dedup.
 */
export interface DedupKey {
  chatId: string;
  messageId: string;
}

/**
 * Synchronous dedup-store port injected by the host.
 *
 * A production SQLite implementation performs the terminal transition as an
 * atomic conditional update (`WHERE state = 'inflight'`), so a late `aborted`
 * cannot overwrite a committed `done`. The in-memory reference implementation
 * in `core-ts` preserves the same state-machine contract for tests.
 */
export interface DedupStore {
  /** Claim an entry as inflight. A terminal record remains terminal. */
  tryClaimInflight(key: DedupKey, options?: DedupClaimOptions): DedupClaim;

  /** Transition an inflight record to `done` or `aborted`. */
  markTerminal(key: DedupKey, state: "done" | "aborted"): DedupRecord;

  /** Return the current record, or `undefined` when the key has not been seen. */
  get(key: DedupKey): DedupRecord | undefined;

  /** Mark every inflight record for one chat as aborted during `/stop` or peer-stop shutdown. */
  abortInflightForChat(chatId: string): DedupRecord[];
}

/** Resolved mention shape accepted by protocol helpers in addition to wire `Mention`. */
export type ProtocolMention =
  | Mention
  | {
      openId?: string;
      open_id?: string;
      id?: { openId?: string; open_id?: string };
    };
