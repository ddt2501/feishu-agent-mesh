import { MemoryDualLockPolicy } from "../src/index.js";

function assertTrue(condition: boolean, message: string): void {
  if (!condition) {
    throw new Error(message);
  }
}

export function memoryPolicyContractTests(): void {
  const policy = new MemoryDualLockPolicy();

  const ownerUser = policy.decide({ sourceKind: "user", role: "owner", trustLevel: "owner" });
  assertTrue(ownerUser.allow, "owner user message may enter memory ingest");

  const peerRole = policy.decide({ sourceKind: "user", role: "peer", trustLevel: "owner" });
  assertTrue(!peerRole.allow, "peer role lock denies before source-kind evaluation");

  const groupMember = policy.decide({
    sourceKind: "user",
    role: "member",
    trustLevel: "group_member",
  });
  assertTrue(!groupMember.allow, "group_member user message must be denied before ingest");

  const peerRelay = policy.decide({ sourceKind: "peer-relay", role: "peer" });
  assertTrue(!peerRelay.allow, "peer-relay source must be denied");

  const unknownTrust = policy.decide({ sourceKind: "user", role: "member" });
  assertTrue(!unknownTrust.allow, "null/unknown trust level must be denied");
}

void memoryPolicyContractTests;
