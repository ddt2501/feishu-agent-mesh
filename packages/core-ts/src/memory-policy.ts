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
  readonly allow: boolean;
  readonly reason: string;
}

function deny(reason: string): MemoryPolicyDecision {
  return Object.freeze({ allow: false, reason });
}

function allow(): MemoryPolicyDecision {
  return Object.freeze({
    allow: true,
    reason: "owner human message may enter memory ingest",
  });
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export class MemoryDualLockPolicy {
  decide(input: MemoryIngestInput | null | undefined): MemoryPolicyDecision {
    if (!isRecord(input)) {
      return deny("memory ingest input must be an object; unknown input is denied before write");
    }

    if (
      input.role !== undefined &&
      input.role !== "owner" &&
      input.role !== "member"
    ) {
      return deny("unregistered role is denied by the role dual lock before source-kind evaluation");
    }

    if (typeof input.sourceKind !== "string") {
      return deny("source kind must be a string; unknown source kind is denied before write");
    }

    if (input.sourceKind === "user" && input.trustLevel === "owner") {
      return allow();
    }

    if (input.sourceKind === "user") {
      return deny(
        "non-owner user source kind is denied; only trust_level=owner human messages are allowed",
      );
    }

    return deny(`source kind "${input.sourceKind}" is denied by the memory source policy`);
  }
}
