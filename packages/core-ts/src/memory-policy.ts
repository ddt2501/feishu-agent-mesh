/**
 * Memory ingest policy with the RFC-003 §5.1 dual lock: source kind plus the
 * immutable peer role lock. This policy belongs to the host/core extension
 * module; it must not be written into the wire schema or `core-py`.
 *
 * The decision happens before ingest. A peer session is denied first; among
 * non-peer sessions, only a real owner user message may enter memory. Every
 * other source kind, trust level, or null/unknown value is denied before write.
 */

import type { TrustLevel } from "../../dsh-adapter-spec/types.generated.js";

export type MemoryRole = "owner" | "peer" | "member";

export interface MemoryIngestInput {
  sourceKind: string;
  role?: MemoryRole;
  trustLevel?: TrustLevel;
}

export interface MemoryPolicyDecision {
  allow: boolean;
  reason: string;
}

const ALLOW: MemoryPolicyDecision = {
  allow: true,
  reason: "owner human message may enter memory ingest",
};

function deny(reason: string): MemoryPolicyDecision {
  return { allow: false, reason };
}

export class MemoryDualLockPolicy {
  decide(input: MemoryIngestInput): MemoryPolicyDecision {
    if (input.role === "peer") {
      return deny("peer session is denied by the role dual lock before source-kind evaluation");
    }

    if (input.sourceKind === "user" && input.trustLevel === "owner") {
      return ALLOW;
    }

    if (input.sourceKind === "user") {
      return deny(
        "non-owner user source kind is denied; only trust_level=owner human messages are allowed",
      );
    }

    return deny(`source kind "${input.sourceKind}" is denied by the memory source policy`);
  }
}
