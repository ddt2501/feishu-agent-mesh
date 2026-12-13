/**
 * Symmetric TypeScript reference core for the Feishu Agent Mesh v0.2 protocol.
 *
 * This package has zero runtime dependencies. Wire shapes come from
 * `dsh-adapter-spec`; the classes and functions below are portable reference
 * implementations that host adapters can inject or mirror.
 */

export * from "./protocol.js";
export * from "./relay-state.js";
export * from "./dedup-store.js";
export * from "./memory-policy.js";
