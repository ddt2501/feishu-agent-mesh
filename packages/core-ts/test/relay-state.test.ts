import { RelayStateMachine } from "../src/relay-state.js";
import { equal, ok, throws } from "./assert.js";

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
    throws(() => state({ relayMaxTurns: null }));
    throws(() => state({ localTurnCount: null }));
    throws(() => state({ lastSpeakerLogicalId: "   " }));
  }

  {
    const machine = state({ ownerActivated: true });
    machine.setAutoRelayEnabled(OWNER, true, true);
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
    const closed = state({ ownerActivated: true });
    throws(() => closed.recordPeerTurn(PEER, {
      turnIndex: 1,
      maxTurns: 4,
      peerTurn: null,
      messageId: null,
    }));

    const badFooter = state({ ownerActivated: true });
    badFooter.setAutoRelayEnabled(OWNER, true, true);
    throws(() => badFooter.recordPeerTurn(PEER, {
      turnIndex: Number.NaN,
      maxTurns: 4,
      peerTurn: null,
      messageId: null,
    }));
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
    throws(() => machine.resetAfterOwnerMessage("false" as unknown as boolean));
  }

  {
    const machine = state();
    machine.setAutoRelayEnabled(OWNER, true, true);
    machine.resetOnRestartOrConfigChange();
    equal(machine.autoRelayEnabled, false);
  }

  {
    const machine = state({ ownerActivated: true });
    const snapshot = machine.snapshot();
    ok(!("ownerOpenIds" in snapshot));
    equal(snapshot.chatId, "oc_group_demo");
    equal(snapshot.ownerActivated, true);
    throws(() => {
      (snapshot as unknown as Record<string, unknown>).localTurnCount = 9;
    });
    equal(machine.toJSON().localTurnCount, 0);

    const restored = new RelayStateMachine({
      ...machine.snapshot(),
      ownerOpenIds: machine.ownerOpenIds,
    });
    equal(restored.lastSpeakerLogicalId, "");
    equal(restored.defaultPeerLogicalId, "");
  }

  {
    const emptyOwners = new RelayStateMachine({ chatId: "oc_group_demo" });
    ok(Object.isFrozen(emptyOwners.ownerOpenIds));
    throws(() => {
      (emptyOwners.ownerOpenIds as string[]).push(OWNER);
    });

    const provided = state();
    ok(Object.isFrozen(provided.ownerOpenIds));
  }
}
