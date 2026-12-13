/**
 * In-memory reference implementation of the Core `DedupStore` port.
 *
 * The host production implementation injects a single-writer store behind the
 * same contract from `dsh-adapter-spec`. A production SQLite implementation
 * performs terminal transitions atomically with `WHERE state = 'inflight'`,
 * so a late `aborted` cannot overwrite a committed `done`.
 */

import type {
  DedupKey,
  DedupRecord,
  DedupStore,
} from "../../dsh-adapter-spec/types.js";

function recordKey(key: DedupKey): string {
  return `${key.chatId}\0${key.messageId}`;
}

function copyRecord(record: DedupRecord): DedupRecord {
  return {
    ...record,
    key: { ...record.key },
  };
}

export class InMemoryDedupStore implements DedupStore {
  private readonly records: Record<string, DedupRecord> = {};

  tryClaimInflight(key: DedupKey): DedupRecord {
    const existing = this.get(key);
    if (existing) {
      return existing;
    }

    const record: DedupRecord = {
      key: { ...key },
      state: "inflight",
      firstSeenAt: Date.now(),
    };
    this.records[recordKey(key)] = record;
    return copyRecord(record);
  }

  markTerminal(key: DedupKey, state: "done" | "aborted"): DedupRecord {
    const existing = this.get(key);
    if (!existing) {
      throw new Error(`DedupStore record not found for ${recordKey(key)}`);
    }
    if (existing.state !== "inflight") {
      throw new Error(`Cannot ${state} a ${existing.state} DedupStore record`);
    }

    const record: DedupRecord = {
      ...existing,
      state,
      terminalAt: Date.now(),
    };
    this.records[recordKey(key)] = record;
    return copyRecord(record);
  }

  get(key: DedupKey): DedupRecord | undefined {
    const existing = this.records[recordKey(key)];
    return existing ? copyRecord(existing) : undefined;
  }
}
