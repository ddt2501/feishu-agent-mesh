import type { DedupClaimOptions, DedupKey } from "../../dsh-adapter-spec/types.js";
import { InMemoryDedupStore } from "../src/dedup-store.js";
import { deepEqual, equal, ok, throws } from "./assert.js";

const KEY_A = { chatId: "oc_group_demo", messageId: "om_message_a" };
const KEY_B = { chatId: "oc_other_group", messageId: "om_message_b" };
const LEASE_MS = 1_000;

function timestamp(step: number): number {
  return 1_000 + step * LEASE_MS;
}

export function dedupStoreContractTests(): void {
  {
    const store = new InMemoryDedupStore();
    const first = store.tryClaimInflight(KEY_A, { now: timestamp(0), leaseMs: LEASE_MS });

    equal(first.outcome, "claimed");
    equal(first.record.state, "inflight");
    equal(first.record.retryCount, 0);
    ok(first.record.leaseExpiresAt !== undefined);
    deepEqual(first.record.key, KEY_A);
    equal("sessionId" in first.record.key, false);

    const second = store.tryClaimInflight(KEY_A, { now: timestamp(0), leaseMs: LEASE_MS });
    equal(second.outcome, "replayed");
    equal(second.record.state, "inflight");

    const terminal = store.markTerminal(KEY_A, "done");
    equal(terminal.state, "done");
    equal(terminal.leaseExpiresAt, undefined);

    const afterTerminal = store.tryClaimInflight(KEY_A, { now: timestamp(2) });
    equal(afterTerminal.outcome, "terminal");
    equal(afterTerminal.record.state, "done");
  }

  {
    const store = new InMemoryDedupStore();
    store.tryClaimInflight(KEY_A, { now: timestamp(0), leaseMs: LEASE_MS });

    const firstExpired = store.tryClaimInflight(KEY_A, { now: timestamp(1), leaseMs: LEASE_MS });
    equal(firstExpired.outcome, "claimed");
    equal(firstExpired.record.retryCount, 1);

    const secondExpired = store.tryClaimInflight(KEY_A, { now: timestamp(2), leaseMs: LEASE_MS });
    equal(secondExpired.outcome, "claimed");
    equal(secondExpired.record.retryCount, 2);

    const capped = store.tryClaimInflight(KEY_A, { now: timestamp(3), leaseMs: LEASE_MS });
    equal(capped.outcome, "replayed");
    equal(capped.record.retryCount, 2);
  }

  {
    const store = new InMemoryDedupStore();
    store.tryClaimInflight(KEY_A, { now: timestamp(0) });
    store.tryClaimInflight(KEY_B, { now: timestamp(0) });
    store.markTerminal(KEY_B, "done");

    const aborted = store.abortInflightForChat(KEY_A.chatId);
    equal(aborted.length, 1);
    equal(aborted[0].state, "aborted");
    equal(store.get(KEY_B)?.state, "done");
  }

  {
    const store = new InMemoryDedupStore();
    throws(() => store.tryClaimInflight({ chatId: "", messageId: "om_x" }));
    throws(() => store.tryClaimInflight({ chatId: "oc_x", messageId: "   " }));

    const collisionA = store.tryClaimInflight({ chatId: "a\0b", messageId: "c" });
    const collisionB = store.tryClaimInflight({ chatId: "a", messageId: "b\0c" });
    ok(collisionA.record.key.messageId !== collisionB.record.key.messageId);
    ok(store.get({ chatId: "a\0b", messageId: "c" }));
    ok(store.get({ chatId: "a", messageId: "b\0c" }));
  }

  {
    const store = new InMemoryDedupStore();
    const claimed = store.tryClaimInflight(KEY_A);
    claimed.record.key.messageId = "om_tampered";

    const stored = store.get(KEY_A);
    equal(stored?.key.messageId, KEY_A.messageId);
  }

  {
    throws(() => new InMemoryDedupStore(0));
    throws(() => new InMemoryDedupStore(Number.NaN));
    const store = new InMemoryDedupStore(1);
    throws(() => store.tryClaimInflight(KEY_A, null as unknown as DedupClaimOptions));
    throws(() => store.tryClaimInflight(KEY_A, { now: null as unknown as number }));
    throws(() => store.tryClaimInflight(KEY_A, { leaseMs: null as unknown as number }));
  }

  {
    const store = new InMemoryDedupStore(1);
    store.tryClaimInflight(KEY_A, { now: timestamp(0) });
    throws(() => store.tryClaimInflight(KEY_B, { now: timestamp(0) }));
    ok(store.get(KEY_A)?.state === "inflight");

    store.markTerminal(KEY_A, "done");
    const claimB = store.tryClaimInflight(KEY_B, { now: timestamp(0) });
    equal(claimB.outcome, "claimed");
    equal(store.get(KEY_B)?.state, "inflight");
  }

  {
    const store = new InMemoryDedupStore(1);
    store.tryClaimInflight(KEY_A, { now: timestamp(0), leaseMs: LEASE_MS });
    store.tryClaimInflight(KEY_A, { now: timestamp(1), leaseMs: LEASE_MS });
    store.tryClaimInflight(KEY_A, { now: timestamp(2), leaseMs: LEASE_MS });
    const capped = store.tryClaimInflight(KEY_A, { now: timestamp(3), leaseMs: LEASE_MS });
    equal(capped.outcome, "replayed");

    const claimB = store.tryClaimInflight(KEY_B, { now: timestamp(3) });
    equal(claimB.outcome, "claimed");
  }

  {
    const store = new InMemoryDedupStore(2);
    store.tryClaimInflight(KEY_A, { now: timestamp(0) });
    store.tryClaimInflight(KEY_B, { now: timestamp(0) });
    store.markTerminal(KEY_A, "done");
    store.markTerminal(KEY_B, "aborted");
    const late = store.markTerminal(KEY_B, "done");
    equal(late.state, "aborted");
  }

  {
    const store = new InMemoryDedupStore();
    const claimed = store.tryClaimInflight(
      { ...KEY_A, sessionId: "session-x" } as DedupKey,
    );
    equal("sessionId" in claimed.record.key, false);
  }
}
