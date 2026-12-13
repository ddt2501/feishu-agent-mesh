/**
 * TypeScript reference-core relay state machine, symmetric with the mutable
 * `RelayState` behavior in `packages/core-py`. Wire data shapes remain owned
 * by `protocol/schema/*.schema.json`; this module only carries reference-core
 * validation and circuit-breaker transitions.
 */

import type { ParsedRelayFooter } from "./protocol.js";

const MIN_RELAY_MAX_TURNS = 1;
const MAX_RELAY_MAX_TURNS = 12;
const DEFAULT_RELAY_MAX_TURNS = 4;

export interface RelayStateInput {
  chatId: string;
  ownerOpenIds?: readonly string[];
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

function requireBoolean(fieldName: string, value: boolean): boolean {
  if (typeof value !== "boolean") {
    throw new Error(`${fieldName} must be a boolean, got ${typeof value}`);
  }
  return value;
}

function optionalDefinedBoolean(
  fieldName: string,
  value: boolean | null | undefined,
  fallback: boolean,
): boolean {
  if (value === null) {
    throw new Error(`${fieldName} must be a boolean, got null`);
  }
  return requireBoolean(fieldName, value ?? fallback);
}

function optionalDefinedString(fieldName: string, value: string | null | undefined, fallback: string): string {
  if (value === null) {
    throw new Error(`${fieldName} must be a string, got null`);
  }
  if (value === undefined) {
    return fallback;
  }
  if (typeof value !== "string") {
    throw new Error(`${fieldName} must be a string, got ${typeof value}`);
  }
  return value;
}

function requireNonEmptyString(fieldName: string, value: unknown): string {
  if (typeof value !== "string" || value.trim() === "") {
    throw new Error(`${fieldName} must be a non-empty string`);
  }
  return value.trim();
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

function normalizeOwnerOpenIds(ownerOpenIds: readonly string[] | undefined): string[] {
  if (ownerOpenIds === undefined) {
    return [];
  }
  if (!Array.isArray(ownerOpenIds)) {
    throw new Error("ownerOpenIds must be an array of strings");
  }
  return ownerOpenIds.map((id) => requireNonEmptyString("ownerOpenIds", id));
}

export class RelayStateMachine {
  readonly schemaVersion = "0.2" as const;
  readonly chatId: string;
  readonly ownerOpenIds: readonly string[];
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
    this.chatId = requireNonEmptyString("chatId", input.chatId);
    this.ownerOpenIds = normalizeOwnerOpenIds(input.ownerOpenIds);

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

    this.ownerActivated = optionalDefinedBoolean(
      "ownerActivated",
      input.ownerActivated,
      false,
    );
    this.relayEnabled = optionalDefinedBoolean("relayEnabled", input.relayEnabled, true);
    this.autoRelayEnabled = optionalDefinedBoolean(
      "autoRelayEnabled",
      input.autoRelayEnabled,
      false,
    );
    this.relayMaxTurns = relayMaxTurns;
    this.localTurnCount = localTurnCount;
    this.lastPeerTurn = lastPeerTurn;
    this.peerStopReceived = optionalDefinedBoolean(
      "peerStopReceived",
      input.peerStopReceived,
      false,
    );
    this.lastSpeakerLogicalId = optionalDefinedString(
      "lastSpeakerLogicalId",
      input.lastSpeakerLogicalId,
      "",
    );
    this.defaultPeerLogicalId = optionalDefinedString(
      "defaultPeerLogicalId",
      input.defaultPeerLogicalId,
      "",
    );
  }

  /** Owner-gated setter: auto relay can only enable when the read-only peer session is ready. */
  setAutoRelayEnabled(
    actorOpenId: string,
    enabled: boolean,
    readOnlySessionReady: boolean,
  ): boolean {
    const actor = requireNonEmptyString("actorOpenId", actorOpenId);
    if (!this.ownerOpenIds.includes(actor)) {
      throw new Error(
        `actor ${actor} is not an authorized owner for autoRelayEnabled`,
      );
    }
    const enabledBool = requireBoolean("enabled", enabled);
    const readyBool = requireBoolean("readOnlySessionReady", readOnlySessionReady);
    if (enabledBool && !readyBool) {
      throw new Error("cannot enable autoRelayEnabled before the read-only peer session is ready");
    }
    this.autoRelayEnabled = enabledBool;
    return this.autoRelayEnabled;
  }

  /** Fail-closed helper: disable auto relay on restart or config change. */
  resetOnRestartOrConfigChange(): void {
    this.autoRelayEnabled = false;
  }

  /** Record a verified `[PEER_STOP]`: freeze relay and fail-close auto relay. */
  markPeerStopReceived(): void {
    this.peerStopReceived = true;
    this.autoRelayEnabled = false;
  }

  /** Clear the peer stop flag after the next owner message. */
  clearPeerStop(): void {
    this.peerStopReceived = false;
  }

  /** Owner message after a command-free turn clears the peer-stop flag and breaker counters. */
  resetAfterOwnerMessage(isCommand: boolean): void {
    this.clearPeerStop();
    if (!isCommand) {
      this.localTurnCount = 0;
      this.lastPeerTurn = null;
    }
  }

  /** Owner `/stop`: pause relay, disable auto relay, and reset local reconciliation counters. */
  stopRelay(): void {
    this.relayEnabled = false;
    this.autoRelayEnabled = false;
    this.localTurnCount = 0;
    this.lastPeerTurn = null;
  }

  /** Record one peer turn and reconcile the observed peer footer when available. */
  recordPeerTurn(peerLogicalId: string, footer?: ParsedRelayFooter): PeerTurnRecord {
    const peerId = requireNonEmptyString("peerLogicalId", peerLogicalId);
    if (this.localTurnCount >= this.relayMaxTurns) {
      throw new Error(
        "circuit breaker already tripped: localTurnCount >= relayMaxTurns",
      );
    }

    if (footer) {
      const observedPeerTurn = Math.min(footer.turnIndex, this.relayMaxTurns);
      this.lastPeerTurn = Math.max(this.lastPeerTurn ?? 0, observedPeerTurn);
    }

    let nextTurn = this.localTurnCount + 1;
    if (footer && footer.turnIndex > nextTurn) {
      nextTurn = Math.min(footer.turnIndex, this.relayMaxTurns);
    }

    this.localTurnCount = nextTurn;
    this.lastSpeakerLogicalId = peerId;
    return {
      turnIndex: this.localTurnCount,
      isFinalTurn: this.localTurnCount >= this.relayMaxTurns,
    };
  }
}
