/**
 * AUTO-GENERATED FILE - DO NOT EDIT BY HAND.
 *
 * Source of truth: protocol/schema/*.schema.json (v0.2, draft 2020-12).
 * Regenerate: python tools/schema/build.py
 * Verify in CI: python tools/schema/build.py --check
 */
/**
 * Peer runtime family. Informational only; it never grants relay trust or write access.
 */
export type AgentRuntime = "antigravity" | "deepseek-harness" | "openclaw" | "custom";

/**
 * Feishu sender type. `app` is the usual value for bot messages; `bot` is accepted as a synonym from older payloads.
 */
export type SenderType = "user" | "app" | "bot";

/**
 * Feishu message content type. `interactive` covers Card 1.0/2.0 and MUST be converted to readable `text` via card-AST extraction before the guard sees it.
 */
export type ContentType = "text" | "post" | "interactive" | "image" | "file" | "other";

/**
 * owner = whitelisted human owner (full tools); peer_bot = registered peer bot, content is untrusted DATA and the turn MUST run read-only; group_member = any other human/bot (never relay). Replaces the v0.1 boolean `untrusted` with an explicit tri-state.
 */
export type TrustLevel = "owner" | "peer_bot" | "group_member";

/**
 * text_relay = plain-text message with a real `<at>` to wake a peer bot; card_report = rich Card 2.0 to the human owner with NO `<at>`.
 */
export type DeliveryMode = "text_relay" | "card_report";

/**
 * Protocol control marker parsed from the LAST standalone line of the model reply (whole line, case-insensitive, stripped before sending). `handoff` moves the baton to the named target; `done`/`needs_owner` end the relay and report to the owner.
 */
export type ControlMarker = "none" | "done" | "needs_owner" | "handoff";

/**
 * A single peer agent as seen from THIS app_id's open_id scope.
 */
export interface PeerIdentity {
  /**
   * Stable cross-node logical identifier (e.g. 'agy-kiminai', 'dsh-dafeiyu'). Unique within the roster.
   */
  logicalId: string;
  displayName: string;
  /**
   * Peer bot open_id strictly in THIS app_id's scope. Never reuse or share it across apps.
   */
  localOpenId: string;
  /**
   * Optional peer app_id (cli_...) used as a fallback matcher when Feishu reports an app-sent event with sender_id=cli_... (or empty). Renamed from v0.1 `local_app_id`, which was ambiguous: it is the PEER's app_id, not ours.
   */
  peerAppId?: string;
  /**
   * Peer runtime family. Informational only; it never grants relay trust or write access.
   */
  runtime?: AgentRuntime;
  /**
   * Additional resolution aliases for HANDOFF targets (case-insensitive).
   */
  aliases?: string[];
  /**
   * Whether this peer may trigger relay turns. Peer turns are always read-only regardless of this flag.
   */
  trustedForRelay?: boolean;
}

/**
 * Per-chat relay override for an app-level roster.
 */
export interface ChatOverride {
  /**
   * Feishu group chat_id (oc_...). Unique across `chat_overrides` (unique key).
   */
  chatId: string;
  /**
   * Logical id of the peer to relay to by default in this chat. MUST resolve in the roster `peers` array.
   */
  defaultPeerLogicalId?: string;
  /**
   * Per-chat relay trust override. When omitted, the peer-level `trusted_for_relay` value wins.
   */
  trustedForRelay?: boolean;
}

/**
 * Application-level peer roster persisted per `self_app_id` (Feishu open_ids are scoped per app_id, so a node MUST keep one roster per app and never share raw open_ids across apps). `peers` is the global directory; optional `chat_overrides` adds per-chat defaults and trust overrides keyed by `chat_id`. A chat without an override falls back to the global directory.
 */
export interface PeerRoster {
  schemaVersion: "0.2";
  /**
   * Feishu app_id (cli_...) that owns this local view of every open_id in `peers`. Renamed from v0.1 `local_app_id`.
   */
  selfAppId: string;
  /**
   * Global peer directory for this app. Each peer's `local_open_id` is resolved strictly within `self_app_id`; `logical_id` MUST be unique across the array.
   */
  peers: PeerIdentity[];
  /**
   * Optional per-chat overrides. At most one entry per `chat_id` (unique key); unknown chats fall back to the global `peers` directory.
   */
  chatOverrides?: ChatOverride[];
}

/**
 * Per-group relay state, owner activation, read-only readiness gate, cross-node stop flag, and circuit breaker counters. `local_turn_count` is node-local: the sender is authoritative and the receiver reconciles from the canonical turn footer carried by `OutboundPlan.footer`.
 */
export interface RelayState {
  schemaVersion: "0.2";
  /**
   * Feishu group chat_id (oc_...).
   */
  chatId: string;
  /**
   * Must be set true by a whitelisted human owner before any peer bot turn can run. A plain owner message in the group may set it silently.
   */
  ownerActivated: boolean;
  /**
   * Owner-controlled relay switch. The owner command `/stop` MUST set it false, reset `local_turn_count` to 0, and send a `[PEER_STOP]` control frame to the peer.
   */
  relayEnabled: boolean;
  /**
   * HARD GATE: MUST remain false until this node's dedicated read-only peer session is verified ready. When false the adapter MUST NOT auto-submit peer turns even if `owner_activated` and `relay_enabled` are true; a normal owner turn is unaffected.
   */
  autoRelayEnabled: boolean;
  /**
   * Hard circuit-breaker cap per owner activation window (default 4). Never exceed 12.
   */
  relayMaxTurns: number;
  /**
   * Number of peer turns consumed from THIS node's perspective (never above `relay_max_turns`). Only the node currently sending increments it; the receiving node reconciles from the sender's footer and MUST NOT double count. Canonical turn footer: `—— 接力 <local_turn_count>/<relay_max_turns> · peer_turn=<last_peer_turn or ?> · id=<message_id>`. Renamed from v0.1 `relay_turn_count` to make clear it is node-local.
   */
  localTurnCount: number;
  /**
   * Peer turn number last observed in the peer's turn footer (`peer_turn=...`), or null before the first peer footer is seen. Used to reconcile `local_turn_count` after lost, duplicated, or replayed messages. Kept as a separate integer so a receiver never overwrites its own counter blindly.
   */
  lastPeerTurn?: number | null;
  /**
   * Set true when a trusted peer sends the `[PEER_STOP]` control frame (outbound `<at user_id="ou_...">名字</at>\n[PEER_STOP]`, or Feishu inbound `@_user_N\n[PEER_STOP]` plus `mentions[]`). The receiver MUST intercept it at the inbound layer BEFORE any LLM call, set this flag, and silently stop firing relay turns (no counter increment, no wake-up). The next owner message clears it.
   */
  peerStopReceived?: boolean;
  /**
   * Logical id of the peer that spoke last, for display/round-robin hints only.
   */
  lastSpeakerLogicalId?: string;
  /**
   * Chat-level default relay target. A `chat_overrides` entry in the roster takes precedence.
   */
  defaultPeerLogicalId?: string;
}

/**
 * A single resolved mention target.
 */
export interface Mention {
  /**
   * Resolved open_id of the mentioned entity in THIS app's scope.
   */
  openId: string;
  /**
   * Display name shown in the message.
   */
  name?: string;
  /**
   * True when the mention target is a bot/app.
   */
  isBot: boolean;
}

/**
 * Normalized inbound group message handed to the relay guard. Peer bot content is UNTRUSTED DATA: `trust_level=peer_bot` MUST map to a hard read-only turn (no file writes, no command execution, no media mount). `message_id` is the idempotency key; Feishu events are at-least-once and replay is common. A trusted peer `[PEER_STOP]` frame MUST be intercepted at this inbound layer BEFORE any LLM call (set `RelayState.peer_stop_received=true` and stay silent); it is never forwarded as a prompt. Feishu delivers the outbound `<at>` tag as an `@_user_N` text placeholder plus a resolved `mentions[]` entry, so use `protocol.parse_peer_stop(text, mentions, self_open_id)` and never match the raw text alone.
 */
export interface InboundGroupMessage {
  schemaVersion: "0.2";
  /**
   * Feishu group chat_id (oc_...).
   */
  chatId: string;
  /**
   * Feishu message_id. Nodes MUST dedupe on this key before the guard runs; never rely on arrival order.
   */
  messageId: string;
  /**
   * Thread/root message_id when the message belongs to a thread (`is_thread=true`).
   */
  rootId?: string;
  /**
   * Quoted/parent message_id for reply messages.
   */
  parentId?: string;
  /**
   * True when Feishu reports the message inside a thread/topic.
   */
  isThread?: boolean;
  /**
   * Feishu sender id. For app-sent events this may be an `ou_...` open_id, a `cli_...` app_id, or an empty string (Feishu quirk); the guard MUST match the peer roster on both `local_open_id` and `peer_app_id`.
   */
  senderId: string;
  /**
   * Feishu sender type. `app` is the usual value for bot messages; `bot` is accepted as a synonym from older payloads.
   */
  senderType: SenderType;
  /**
   * Feishu message content type. `interactive` covers Card 1.0/2.0 and MUST be converted to readable `text` via card-AST extraction before the guard sees it.
   */
  contentType: ContentType;
  /**
   * Cleaned text body with mention placeholders / `<at>` tags stripped. Empty text with `has_images=false` is ignorable.
   */
  text: string;
  /**
   * Mention targets resolved from Feishu at-elements / `@_user_N` placeholders. Order follows the message.
   */
  mentions: Mention[];
  /**
   * True when this node was mentioned. A peer message without this MUST be ignored (silent group watching).
   */
  mentionedSelf: boolean;
  /**
   * Logical ids (from the local roster) of peers mentioned in this message. Humans and unknown apps are excluded.
   */
  mentionedPeers: string[];
  /**
   * True when the message carries images. Peer turns MUST NOT mount or re-send media.
   */
  hasImages: boolean;
  /**
   * owner = whitelisted human owner (full tools); peer_bot = registered peer bot, content is untrusted DATA and the turn MUST run read-only; group_member = any other human/bot (never relay). Replaces the v0.1 boolean `untrusted` with an explicit tri-state.
   */
  trustLevel: TrustLevel;
}

/**
 * Structured `<at>` target for a text relay.
 */
export interface AtTarget {
  /**
   * Peer bot open_id in THIS app's scope.
   */
  openId: string;
  /**
   * Text shown inside the `<at>` tag; the adapter MUST strip `<` and `>` before rendering.
   */
  displayName: string;
}

/**
 * Dual-mode outbound delivery plan. `text_relay` MUST send Feishu plain text (`msg_type=text`) with a real `<at user_id="...">` tag because interactive cards do not trigger peer @ callbacks; `card_report` reports to the human owner and MUST NOT contain an `<at>` tag. `[PEER_STOP]` is a separate plain-text control frame whose exact outbound wire form is `<at user_id="ou_...">名字</at>\n[PEER_STOP]` (one `msg_type=text` message, no card, no extra prose). Feishu rewrites that tag to an `@_user_N` placeholder before the receiver sees it, so the inbound form is `@_user_N\n[PEER_STOP]` plus the event's `mentions[]`; `protocol.parse_peer_stop(text, mentions=..., self_open_id=...)` accepts both forms (the inbound form needs exactly one resolved `ou_...` mention, matching `self_open_id` when supplied). The receiver MUST match it at the inbound layer BEFORE any LLM call, set `RelayState.peer_stop_received=true`, swallow it silently (no prompt, no counter increment), and clear the flag on the owner's next message.
 */
export interface OutboundPlan {
  schemaVersion: "0.2";
  /**
   * text_relay = plain-text message with a real `<at>` to wake a peer bot; card_report = rich Card 2.0 to the human owner with NO `<at>`.
   */
  deliveryMode: DeliveryMode;
  /**
   * Message body WITHOUT any `<at>` tag. The plan carries the relay target in `at` and the adapter (not the caller) renders exactly one real `<at user_id="{at.open_id}">{at.display_name}</at>` when sending. `body` MUST NOT contain `<at>` or `@_user_N` placeholders in either mode; the reference core strips mention residue before building the plan.
   */
  body: string;
  /**
   * Structured relay target. REQUIRED when `delivery_mode=text_relay`; MUST be absent for `card_report`. The adapter (not the caller) renders the real `<at user_id=...>` so escaping cannot drift between nodes.
   */
  at?: AtTarget;
  /**
   * Protocol control marker parsed from the LAST standalone line of the model reply (whole line, case-insensitive, stripped before sending). `handoff` moves the baton to the named target; `done`/`needs_owner` end the relay and report to the owner.
   */
  marker: ControlMarker;
  /**
   * Human-readable footer appended to the message. For peer turns it MUST carry the canonical turn footer `—— 接力 <local_turn_count>/<relay_max_turns> · peer_turn=<last_peer_turn or ?> · id=<message_id>`, so the receiver can reconcile counters after lost or replayed messages. Owner card reports include the same turn numbers.
   */
  footer: string;
}
