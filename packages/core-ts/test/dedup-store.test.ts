import type { DedupKey } from "../../dsh-adapter-spec/types.js";
import { InMemoryDedupStore } from "../src/index.js";

function assertTrue(condition: boolean, message: string): void {
  if (!condition) {
    throw new Error(message);
  }
}

function assertEqual<T>(actual: T, expected: T, message: string): void {
  if (actual !== expected) {
    throw new Error(`${message}: expected ${String(expected)}, got ${String(actual)}`);
  }
}

function assertThrows(builder: () => void, message: string): void {
  try {
    builder();
  } catch {
    return;
  }
  throw new Error(message);
}

export function dedupStoreContractTests(): void {
  const store = new InMemoryDedupStore();
  const keyA: DedupKey = { chatId: "oc_group_demo", messageId: "om_message_a" };

  const claimed = store.tryClaimInflight(keyA);
  assertEqual(claimed.state, "inflight", "first claim starts inflight");

  const done = store.markTerminal(keyA, "done");
  assertEqual(done.state, "done", "inflight record can finish done");

  assertThrows(
    () => store.markTerminal(keyA, "aborted"),
    "late aborted terminal transition must not overwrite done",
  );

  const sameMessageOtherChat: DedupKey = {
    chatId: "oc_other_group",
    messageId: "om_message_a",
  };
  assertTrue(
    store.get(sameMessageOtherChat) === undefined,
    "dedup key includes chatId; same messageId in another chat is independent",
  );

  assertThrows(
    () => store.markTerminal({ chatId: "oc_missing", messageId: "om_missing" }, "done"),
    "marking an unknown record must throw",
  );
}

void dedupStoreContractTests;
