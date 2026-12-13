import type { MemoryIngestInput } from "../src/memory-policy.js";
import { MemoryDualLockPolicy } from "../src/index.js";
import { equal, notEqual, throws } from "./assert.js";

export function memoryPolicyContractTests(): void {
  const policy = new MemoryDualLockPolicy();

  const ownerUser = policy.decide({ sourceKind: "user", role: "owner", trustLevel: "owner" });
  equal(ownerUser.allow, true);

  const peerRole = policy.decide({ sourceKind: "user", role: "peer", trustLevel: "owner" });
  equal(peerRole.allow, false);

  const groupMember = policy.decide({
    sourceKind: "user",
    role: "member",
    trustLevel: "group_member",
  });
  equal(groupMember.allow, false);

  const peerRelay = policy.decide({ sourceKind: "peer-relay", role: "peer" });
  equal(peerRelay.allow, false);

  const unknownTrust = policy.decide({ sourceKind: "user", role: "member" });
  equal(unknownTrust.allow, false);

  const unknownRoles: unknown[] = [
    "PEER",
    "peer ",
    "unknown",
    null,
    123,
  ];
  for (const role of unknownRoles) {
    const denied = policy.decide({
      sourceKind: "user",
      role: role as MemoryIngestInput["role"],
      trustLevel: "owner",
    });
    equal(denied.allow, false);
  }

  const nonStringSource = policy.decide({
    sourceKind: 123 as unknown as string,
    role: "owner",
    trustLevel: "owner",
  });
  equal(nonStringSource.allow, false);

  const nullInput = policy.decide(null);
  equal(nullInput.allow, false);
  const undefinedInput = policy.decide(undefined);
  equal(undefinedInput.allow, false);
  const arrayInput = policy.decide([] as unknown as MemoryIngestInput);
  equal(arrayInput.allow, false);

  const firstDeny = policy.decide({ sourceKind: "peer-relay" });
  const secondDeny = policy.decide({ sourceKind: "peer-relay" });
  notEqual(firstDeny, secondDeny);
  throws(() => {
    (firstDeny as unknown as Record<string, unknown>).allow = true;
  });
}
