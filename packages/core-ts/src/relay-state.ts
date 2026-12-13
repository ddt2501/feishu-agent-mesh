/**
 * TypeScript reference-core relay state machine, symmetric with the mutable
 * `RelayState` behavior in `packages/core-py`. Wire data shapes remain owned
 * by `protocol/schema/*.schema.json`; this module only carries reference-core
 * validation and circuit-breaker transitions.
 */

const MIN_RELAY_MAX_TURNS = 1;
const MAX_RELAY_MAX_TURNS = 12;
const DEFAULT_RELAY_MAX_TURNS = 4;

export interface RelayStateInput {
  chatId: string;
  ownerActivated?: boolean;
  relayEnabled?: boolean;
  relayMaxTurns?: number;
  localTurnCount?: number;
  lastPeerTurn?: number | null;
  autoRelayEnabled?: boolean;
  peerStopReceived?: boolean;
  lastSpeakerLogicalId?: string;
  defaultPeerLogicalId?: string;
}

export interface PeerTurnRecord {
  turnIndex: number;
  isFinalTurn: boolean;
}

function requireBoolean(fieldName: string, value: boolean | undefined): boolean {
  if (typeof value !== "boolean") {
    throw new Error(`${fieldName} must be a boolean, got ${typeof value}`);
  }
  return value;
}

function isInteger(value: number): boolean {
  return typeof value === "number" && Number.isFinite(value) && Math.floor(value) === value;
}

function requireNonNegativeInt(fieldName: string, value: number): number {
  if (typeof value !== "number" || !isInteger(value) || value < 0) {
    throw new Error(`${fieldName} must be a non-negative integer, got ${value}`);
  }
  return value;
}

export class RelayStateMachine {
  readonly schemaVersion = "0.2" as const;
  readonly chatId: string;
  ownerActivated: boolean;
  relayEnabled: boolean;
  autoRelayEnabled: boolean;
  relayMaxTurns: number;
  localTurnCount: number;
  lastPeerTurn: number | null;
  peerStopReceived: boolean;
  lastSpeakerLogicalId: string;
  defaultPeerLogicalId: string;

  constructor(input: RelayStateInput) {
    const relayMaxTurns = input.relayMaxTurns ?? DEFAULT_RELAY_MAX_TURNS;
    if (
      typeof relayMaxTurns !== "number" ||
      !isInteger(relayMaxTurns) ||
      relayMaxTurns < MIN_RELAY_MAX_TURNS ||
      relayMaxTurns > MAX_RELAY_MAX_TURNS
    ) {
      throw new Error(
        `relayMaxTurns must be between ${MIN_RELAY_MAX_TURNS} and ${MAX_RELAY_MAX_TURNS}, got ${relayMaxTurns}`,
      );
    }

    const localTurnCount = requireNonNegativeInt(
      "localTurnCount",
      input.localTurnCount ?? 0,
    );
    if (localTurnCount > relayMaxTurns) {
      throw new Error(
        `localTurnCount ${localTurnCount} exceeds relayMaxTurns ${relayMaxTurns}`,
      );
    }

    const lastPeerTurn = input.lastPeerTurn ?? null;
    if (lastPeerTurn !== null) {
      requireNonNegativeInt("lastPeerTurn", lastPeerTurn);
      if (lastPeerTurn > relayMaxTurns) {
        throw new Error(
          `lastPeerTurn ${lastPeerTurn} exceeds relayMaxTurns ${relayMaxTurns}`,
        );
      }
    }

    this.chatId = input.chatId;
    this.ownerActivated = requireBoolean("ownerActivated", input.ownerActivated ?? false);
    this.relayEnabled = requireBoolean("relayEnabled", input.relayEnabled ?? true);
    this.autoRelayEnabled = requireBoolean(
      "autoRelayEnabled",
      input.autoRelayEnabled ?? false,
    );
    this.relayMaxTurns = relayMaxTurns;
    this.localTurnCount = localTurnCount;
    this.lastPeerTurn = lastPeerTurn;
    this.peerStopReceived = requireBoolean(
      "peerStopReceived",
      input.peerStopReceived ?? false,
    );
    this.lastSpeakerLogicalId = input.lastSpeakerLogicalId ?? "";
    this.defaultPeerLogicalId = input.defaultPeerLogicalId ?? "";
  }

  /** Fail-closed helper: disable auto relay on restart or config change. */
  resetOnRestartOrConfigChange(): void {
    this.autoRelayEnabled = false;
  }

  /** Clear the peer stop flag after the next owner message. */
  clearPeerStop(): void {
    this.peerStopReceived = false;
  }

  /** Record one peer turn and return whether this turn reached the breaker cap. */
  recordPeerTurn(peerLogicalId: string): PeerTurnRecord {
    if (this.localTurnCount >= this.relayMaxTurns) {
      throw new Error(
        "circuit breaker already tripped: localTurnCount >= relayMaxTurns",
      );
    }
    this.localTurnCount += 1;
    this.lastSpeakerLogicalId = peerLogicalId;
    return {
      turnIndex: this.localTurnCount,
      isFinalTurn: this.localTurnCount >= this.relayMaxTurns,
    };
  }
}
