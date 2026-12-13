import { RelayStateMachine } from "../src/relay-state.js";
import { equal, throws } from "./assert.js";

const OWNER = "ou_owner";
const PEER = "ou_other_bot";

function state(overrides: Record<string, unknown> = {}): RelayStateMachine {
  return new RelayStateMachine({
    chatId: "oc_group_demo",
    ownerOpenIds: [OWNER],
    relayMaxTurns: 4,
    ...overrides,
  });
}

export function relayStateContractTests(): void {
  {
    const machine = state();
    throws(() => machine.setAutoRelayEnabled(PEER, true, true));
    throws(() => machine.setAutoRelayEnabled(OWNER, true, false));
    equal(machine.setAutoRelayEnabled(OWNER, true, true), true);
    equal(machine.autoRelayEnabled, true);
  }

  {
    throws(() => state({ relayEnabled: null }));
    throws(() => state({ ownerActivated: null }));
    throws(() => state({ localTurnCount: "three" }));
    throws(() => state({ relayMaxTurns: 0 }));
  }

  {
    const machine = state();
    const recorded = machine.recordPeerTurn(PEER, {
      turnIndex: 3,
      maxTurns: 4,
      peerTurn: null,
      messageId: null,
    });

    equal(recorded.turnIndex, 3);
    equal(machine.localTurnCount, 3);
    equal(machine.lastPeerTurn, 3);
    equal(machine.lastSpeakerLogicalId, PEER);
  }

  {
    const machine = state();
    machine.setAutoRelayEnabled(OWNER, true, true);

    machine.markPeerStopReceived();
    equal(machine.peerStopReceived, true);
    equal(machine.autoRelayEnabled, false);

    machine.stopRelay();
    equal(machine.relayEnabled, false);
    equal(machine.localTurnCount, 0);
    equal(machine.lastPeerTurn, null);
  }

  {
    const machine = state({ localTurnCount: 2, lastPeerTurn: 2, peerStopReceived: true });

    machine.resetAfterOwnerMessage(true);
    equal(machine.localTurnCount, 2);
    equal(machine.lastPeerTurn, 2);

    machine.resetAfterOwnerMessage(false);
    equal(machine.localTurnCount, 0);
    equal(machine.lastPeerTurn, null);
    equal(machine.peerStopReceived, false);
  }

  {
    const machine = state();
    machine.setAutoRelayEnabled(OWNER, true, true);
    machine.resetOnRestartOrConfigChange();
    equal(machine.autoRelayEnabled, false);
  }
}
