import { RelayStateMachine } from "../src/index.js";

function assertTrue(condition: boolean, message: string): void {
  if (!condition) {
    throw new Error(message);
  }
}

function assertFalse(condition: boolean, message: string): void {
  if (condition) {
    throw new Error(message);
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

export function relayStateContractTests(): void {
  const state = new RelayStateMachine({ chatId: "oc_group_demo" });

  assertTrue(state.autoRelayEnabled === false, "autoRelayEnabled must default to false");
  assertTrue(state.relayEnabled === true, "relayEnabled must default to true");
  assertTrue(state.localTurnCount === 0, "localTurnCount must default to zero");
  assertTrue(state.peerStopReceived === false, "peerStopReceived must default to false");

  state.autoRelayEnabled = true;
  state.resetOnRestartOrConfigChange();
  assertFalse(state.autoRelayEnabled, "restart/config change must fail closed");

  const capped = new RelayStateMachine({ chatId: "oc_group_demo", relayMaxTurns: 2 });
  const first = capped.recordPeerTurn("peer-a");
  const second = capped.recordPeerTurn("peer-a");
  assertTrue(first.turnIndex === 1, "first turn index is one");
  assertFalse(first.isFinalTurn, "first turn is not final");
  assertTrue(second.turnIndex === 2 && second.isFinalTurn, "second turn is final");

  assertThrows(
    () => new RelayStateMachine({ chatId: "oc_group_demo", relayMaxTurns: 13 }),
    "relayMaxTurns above 12 must be rejected",
  );
  assertThrows(
    () =>
      new RelayStateMachine({
        chatId: "oc_group_demo",
        relayMaxTurns: 2,
        localTurnCount: 3,
      }),
    "localTurnCount above relayMaxTurns must be rejected",
  );
  assertThrows(
    () =>
      new RelayStateMachine({
        chatId: "oc_group_demo",
        relayMaxTurns: 2,
        lastPeerTurn: 3,
      }),
    "lastPeerTurn above relayMaxTurns must be rejected",
  );
}

void relayStateContractTests;
