/**
 * In-memory reference implementation of the Core `DedupStore` port.
 *
 * The host production implementation injects a single-writer store behind the
 * same contract from `dsh-adapter-spec`. A production SQLite implementation
 * performs terminal transitions atomically with `WHERE state = 'inflight'`,
 * so a late `aborted` cannot overwrite a committed `done`.
 */

import type {
  DedupClaim,
  DedupClaimOptions,
  DedupKey,
  DedupRecord,
  DedupStore,
} from "../../dsh-adapter-spec/types.js";

const DEFAULT_LEASE_MS = 30_000;
const MAX_RECLAIM_COUNT = 2;
const MAX_RECORDS = 1000;

function requireNonEmptyString(field: string, value: unknown): string {
  if (typeof value !== "string" || value.trim() === "") {
    throw new Error(`${field} must be a non-empty string`);
  }
  return value.trim();
}

function sanitizeKey(key: DedupKey): DedupKey {
  return {
    chatId: requireNonEmptyString("chatId", key.chatId),
    messageId: requireNonEmptyString("messageId", key.messageId),
  };
}

function recordKey(key: DedupKey): string {
  // JSON encoding prevents NUL-delimiter collisions such as ("a\0b", "c")
  // versus ("a", "b\0c").
  return JSON.stringify([key.chatId, key.messageId]);
}

function copyRecord(record: DedupRecord): DedupRecord {
  return {
    ...record,
    key: { ...record.key },
  };
}

export class InMemoryDedupStore implements DedupStore {
  private readonly records = new Map<string, DedupRecord>();

  constructor(private readonly maxRecords: number = MAX_RECORDS) {}

  tryClaimInflight(key: DedupKey, options: DedupClaimOptions = {}): DedupClaim {
    const sanitized = sanitizeKey(key);
    const now = options.now ?? Date.now();
    const leaseMs = options.leaseMs ?? DEFAULT_LEASE_MS;
    if (!Number.isFinite(leaseMs) || leaseMs < 0) {
      throw new Error("leaseMs must be a finite non-negative number");
    }
    if (!Number.isFinite(now) || now < 0) {
      throw new Error("now must be a finite non-negative timestamp");
    }

    const storageKey = recordKey(sanitized);
    const existing = this.records.get(storageKey);
    if (existing) {
      const copied = copyRecord(existing);
      if (existing.state !== "inflight") {
        return { outcome: "terminal", record: copied };
      }

      const expired =
        existing.leaseExpiresAt !== undefined && now >= existing.leaseExpiresAt;
      if (!expired || existing.retryCount >= MAX_RECLAIM_COUNT) {
        return { outcome: "replayed", record: copied };
      }

      const renewed: DedupRecord = {
        ...existing,
        retryCount: existing.retryCount + 1,
        leaseExpiresAt: now + leaseMs,
      };
      this.records.set(storageKey, renewed);
      return { outcome: "claimed", record: copyRecord(renewed) };
    }

    const record: DedupRecord = {
      key: sanitized,
      state: "inflight",
      firstSeenAt: now,
      retryCount: 0,
      leaseExpiresAt: now + leaseMs,
    };
    this.records.set(storageKey, record);
    this.evictOldRecords();
    return { outcome: "claimed", record: copyRecord(record) };
  }

  markTerminal(key: DedupKey, state: "done" | "aborted"): DedupRecord {
    const sanitized = sanitizeKey(key);
    const existing = this.get(sanitized);
    if (!existing) {
      throw new Error(`DedupStore record not found for ${recordKey(sanitized)}`);
    }
    if (existing.state !== "inflight") {
      throw new Error(`Cannot ${state} a ${existing.state} DedupStore record`);
    }

    const record: DedupRecord = {
      ...existing,
      state,
      terminalAt: Date.now(),
      leaseExpiresAt: undefined,
    };
    this.records.set(recordKey(sanitized), record);
    return copyRecord(record);
  }

  get(key: DedupKey): DedupRecord | undefined {
    const sanitized = sanitizeKey(key);
    const existing = this.records.get(recordKey(sanitized));
    return existing ? copyRecord(existing) : undefined;
  }

  abortInflightForChat(chatId: string): DedupRecord[] {
    const sanitizedChatId = requireNonEmptyString("chatId", chatId);
    const aborted: DedupRecord[] = [];
    for (const [storageKey, record] of this.records) {
      if (record.key.chatId !== sanitizedChatId || record.state !== "inflight") {
        continue;
      }
      const terminal: DedupRecord = {
        ...record,
        state: "aborted",
        terminalAt: Date.now(),
        leaseExpiresAt: undefined,
      };
      this.records.set(storageKey, terminal);
      aborted.push(copyRecord(terminal));
    }
    return aborted;
  }

  private evictOldRecords(): void {
    while (this.records.size > this.maxRecords) {
      const oldestKey = this.records.keys().next().value;
      if (oldestKey === undefined) {
        break;
      }
      this.records.delete(oldestKey);
    }
  }
}
