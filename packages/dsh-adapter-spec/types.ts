/**
 * Feishu Agent Mesh v0.1 — TypeScript Contract for DeepSeek Harness (DSH / Cordis)
 *
 * Mirrors `protocol/schema/*.schema.json` and `packages/core-py/feishu_agent_mesh/models.py`.
 * Open for DSH-side review and refinement via PR.
 */

export type AgentRuntime = "antigravity" | "deepseek-harness" | "openclaw" | "custom";

export type ControlMarker = "none" | "done" | "needs_owner" | "handoff";

export interface PeerIdentity {
  /** Stable cross-node logical ID (e.g. "agy-kiminai", "dsh-dafeiyu"). */
  logicalId: string;
  displayName: string;
  /** Peer bot open_id strictly in THIS Feishu app's scope (never shared across apps). */
  localOpenId: string;
  runtime: AgentRuntime;
  aliases: string[];
  /** Optional peer app_id (cli_...) for Feishu app-sent event fallback matching. */
  localAppId?: string;
  trustedForRelay: boolean;
}

export interface PeerRoster {
  schemaVersion: "0.1";
  localAppId: string;
  chatId: string;
  peers: PeerIdentity[];
}

export interface RelayState {
  schemaVersion: "0.1";
  chatId: string;
  /** Must be activated by a whitelisted human owner before peer relay can trigger. */
  ownerActivated: boolean;
  relayEnabled: boolean;
  /** Hard circuit breaker cap (1..12, default 4). */
  relayMaxTurns: number;
  relayTurnCount: number;
  lastSpeakerLogicalId?: string;
  defaultPeerLogicalId?: string;
}

export interface InboundGroupMessage {
  chatId: string;
  messageId: string;
  senderId: string;
  senderType: "user" | "app" | "bot";
  text: string;
  mentionedSelf: boolean;
  hasImages: boolean;
}

export interface InboundDecision {
  action: "ignore" | "emergency_stop" | "owner_turn" | "peer_turn";
  reason: string;
  /** MUST be true for all peer_turn executions (non-negotiable security redline). */
  forceReadOnly: boolean;
  allowChatMediaMount: boolean;
  allowOutboundImages: boolean;
  peer?: PeerIdentity;
  turnIndex: number;
  isFinalTurn: boolean;
}

export interface OutboundPlan {
  /**
   * "text_relay"  -> MUST send plain text with `<at user_id="...">` to trigger peer bot.
   * "card_report" -> MUST NOT include `<at>` tag; render rich Card 2.0 to human owner.
   */
  deliveryMode: "text_relay" | "card_report";
  body: string;
  targetPeer?: PeerIdentity;
  marker: ControlMarker;
  footerReason: string;
}

/**
 * Minimal adapter interface a Cordis / DSH IM plugin should implement to join the mesh.
 */
export interface MeshRelayAdapter {
  readonly nodeId: string;
  readonly appId: string;

  /** Send plain text with real Feishu <at user_id="..."> to wake a peer bot. */
  sendPlainTextRelay(chatId: string, textWithAtTag: string): Promise<void>;

  /** Send a rich streaming or static interactive card to report conclusions to the owner. */
  sendOwnerReportCard(chatId: string, markdownBody: string, footerNote: string): Promise<void>;

  /** Execute one reasoning turn; when forceReadOnly=true, all mutating tools MUST be blocked. */
  runAgentTurn(params: {
    chatId: string;
    prompt: string;
    forceReadOnly: boolean;
  }): Promise<string>;
}
