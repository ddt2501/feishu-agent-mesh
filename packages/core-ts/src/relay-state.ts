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

export interface RelayStateSnapshot {
  readonly schemaVersion: "0.2";
  readonly chatId: string;
  readonly ownerActivated: boolean;
  readonly relayEnabled: boolean;
  readonly autoRelayEnabled: boolean;
  readonly relayMaxTurns: number;
  readonly localTurnCount: number;
  readonly lastPeerTurn: number | null;
  readonly peerStopReceived: boolean;
  readonly lastSpeakerLogicalId: string;
  readonly defaultPeerLogicalId: string;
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

function optionalDefinedString(
  fieldName: string,
  value: string | null | undefined,
  fallback: string,
): string {
  if (value === null) {
    throw new Error(`${fieldName} must be a string, got null`);
  }
  if (value === undefined) {
    return fallback;
  }
  if (typeof value !== "string") {
    throw new Error(`${fieldName} must be a string, got ${typeof value}`);
  }
  const trimmed = value.trim();
  if (value !== "" && trimmed === "") {
    throw new Error(`${fieldName} must not be blank`);
  }
  return trimmed;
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

function optionalDefinedInt(
  fieldName: string,
  value: number | null | undefined,
  fallback: number,
): number {
  if (value === null) {
    throw new Error(`${fieldName} must be an integer, got null`);
  }
  return requireNonNegativeInt(fieldName, value ?? fallback);
}

function normalizeOwnerOpenIds(ownerOpenIds: readonly string[] | undefined): readonly string[] {
  if (ownerOpenIds === undefined) {
    return Object.freeze([]);
  }
  if (!Array.isArray(ownerOpenIds)) {
    throw new Error("ownerOpenIds must be an array of strings");
  }
  return Object.freeze(
    ownerOpenIds.map((id) => requireNonEmptyString("ownerOpenIds", id)),
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export class RelayStateMachine {
  readonly schemaVersion = "0.2" as const;

  private readonly _chatId: string;
  private readonly _ownerOpenIds: readonly string[];
  private _ownerActivated: boolean;
  private _relayEnabled: boolean;
  private _autoRelayEnabled: boolean;
  private readonly _relayMaxTurns: number;
  private _localTurnCount: number;
  private _lastPeerTurn: number | null;
  private _peerStopReceived: boolean;
  private _lastSpeakerLogicalId: string;
  private _defaultPeerLogicalId: string;

  constructor(input: RelayStateInput) {
    if (!isRecord(input)) {
      throw new Error("RelayState input must be an object");
    }

    this._chatId = requireNonEmptyString("chatId", input.chatId);
    this._ownerOpenIds = normalizeOwnerOpenIds(input.ownerOpenIds);

    const relayMaxTurns = optionalDefinedInt(
      "relayMaxTurns",
      input.relayMaxTurns,
      DEFAULT_RELAY_MAX_TURNS,
    );
    if (relayMaxTurns < MIN_RELAY_MAX_TURNS || relayMaxTurns > MAX_RELAY_MAX_TURNS) {
      throw new Error(
        `relayMaxTurns must be between ${MIN_RELAY_MAX_TURNS} and ${MAX_RELAY_MAX_TURNS}, got ${relayMaxTurns}`,
      );
    }

    const localTurnCount = optionalDefinedInt(
      "localTurnCount",
      input.localTurnCount,
      0,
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

    this._ownerActivated = optionalDefinedBoolean(
      "ownerActivated",
      input.ownerActivated,
      false,
    );
    this._relayEnabled = optionalDefinedBoolean("relayEnabled", input.relayEnabled, true);
    this._autoRelayEnabled = optionalDefinedBoolean(
      "autoRelayEnabled",
      input.autoRelayEnabled,
      false,
    );
    this._relayMaxTurns = relayMaxTurns;
    this._localTurnCount = localTurnCount;
    this._lastPeerTurn = lastPeerTurn;
    this._peerStopReceived = optionalDefinedBoolean(
      "peerStopReceived",
      input.peerStopReceived,
      false,
    );
    this._lastSpeakerLogicalId = optionalDefinedString(
      "lastSpeakerLogicalId",
      input.lastSpeakerLogicalId,
      "",
    );
    this._defaultPeerLogicalId = optionalDefinedString(
      "defaultPeerLogicalId",
      input.defaultPeerLogicalId,
      "",
    );
  }

  get chatId(): string {
    return this._chatId;
  }

  get ownerOpenIds(): readonly string[] {
    return this._ownerOpenIds;
  }

  get ownerActivated(): boolean {
    return this._ownerActivated;
  }

  get relayEnabled(): boolean {
    return this._relayEnabled;
  }

  get autoRelayEnabled(): boolean {
    return this._autoRelayEnabled;
  }

  get relayMaxTurns(): number {
    return this._relayMaxTurns;
  }

  get localTurnCount(): number {
    return this._localTurnCount;
  }

  get lastPeerTurn(): number | null {
    return this._lastPeerTurn;
  }

  get peerStopReceived(): boolean {
    return this._peerStopReceived;
  }

  get lastSpeakerLogicalId(): string {
    return this._lastSpeakerLogicalId;
  }

  get defaultPeerLogicalId(): string {
    return this._defaultPeerLogicalId;
  }

  /** Owner-gated setter: auto relay can only enable when the read-only peer session is ready. */
  setAutoRelayEnabled(
    actorOpenId: string,
    enabled: boolean,
    readOnlySessionReady: boolean,
  ): boolean {
    const actor = requireNonEmptyString("actorOpenId", actorOpenId);
    if (!this._ownerOpenIds.includes(actor)) {
      throw new Error(
        `actor ${actor} is not an authorized owner for autoRelayEnabled`,
      );
    }
    const enabledBool = requireBoolean("enabled", enabled);
    const readyBool = requireBoolean("readOnlySessionReady", readOnlySessionReady);
    if (enabledBool && !readyBool) {
      throw new Error("cannot enable autoRelayEnabled before the read-only peer session is ready");
    }
    this._autoRelayEnabled = enabledBool;
    return this._autoRelayEnabled;
  }

  /** Fail-closed helper: disable auto relay on restart or config change. */
  resetOnRestartOrConfigChange(): void {
    this._autoRelayEnabled = false;
  }

  /** Record a verified `[PEER_STOP]`: freeze relay and fail-close auto relay. */
  markPeerStopReceived(): void {
    this._peerStopReceived = true;
    this._autoRelayEnabled = false;
  }

  /** Clear the peer stop flag after the next owner message. */
  clearPeerStop(): void {
    this._peerStopReceived = false;
  }

  /** Owner message after a command-free turn clears the peer-stop flag and breaker counters. */
  resetAfterOwnerMessage(isCommand: boolean): void {
    const commandBool = requireBoolean("isCommand", isCommand);
    this.clearPeerStop();
    if (!commandBool) {
      this._localTurnCount = 0;
      this._lastPeerTurn = null;
    }
  }

  /** Owner `/stop`: pause relay, disable auto relay, and reset local reconciliation counters. */
  stopRelay(): void {
    this._relayEnabled = false;
    this._autoRelayEnabled = false;
    this._localTurnCount = 0;
    this._lastPeerTurn = null;
  }

  /** Record one peer turn and reconcile the observed peer footer when available. */
  recordPeerTurn(peerLogicalId: string, footer?: ParsedRelayFooter): PeerTurnRecord {
    const peerId = requireNonEmptyString("peerLogicalId", peerLogicalId);
    if (!this._ownerActivated || !this._relayEnabled || this._peerStopReceived || !this._autoRelayEnabled) {
      throw new Error("peer turn gate is closed: owner activation, relay, auto-relay, and peer-stop must allow the turn");
    }
    if (this._localTurnCount >= this._relayMaxTurns) {
      throw new Error(
        "circuit breaker already tripped: localTurnCount >= relayMaxTurns",
      );
    }

    if (footer) {
      if (
        typeof footer.turnIndex !== "number" ||
        !isInteger(footer.turnIndex) ||
        footer.turnIndex < 0
      ) {
        throw new Error("footer.turnIndex must be a finite non-negative integer");
      }
      const observedPeerTurn = Math.min(footer.turnIndex, this._relayMaxTurns);
      this._lastPeerTurn = Math.max(this._lastPeerTurn ?? 0, observedPeerTurn);
    }

    let nextTurn = this._localTurnCount + 1;
    if (footer && footer.turnIndex > nextTurn) {
      nextTurn = Math.min(footer.turnIndex, this._relayMaxTurns);
    }

    this._localTurnCount = nextTurn;
    this._lastSpeakerLogicalId = peerId;
    return {
      turnIndex: this._localTurnCount,
      isFinalTurn: this._localTurnCount >= this._relayMaxTurns,
    };
  }

  /** Return a frozen wire-state snapshot without exposing the owner open-id list. */
  snapshot(): RelayStateSnapshot {
    return Object.freeze({
      schemaVersion: this.schemaVersion,
      chatId: this._chatId,
      ownerActivated: this._ownerActivated,
      relayEnabled: this._relayEnabled,
      autoRelayEnabled: this._autoRelayEnabled,
      relayMaxTurns: this._relayMaxTurns,
      localTurnCount: this._localTurnCount,
      lastPeerTurn: this._lastPeerTurn,
      peerStopReceived: this._peerStopReceived,
      lastSpeakerLogicalId: this._lastSpeakerLogicalId,
      defaultPeerLogicalId: this._defaultPeerLogicalId,
    });
  }

  toJSON(): RelayStateSnapshot {
    return this.snapshot();
  }
}
