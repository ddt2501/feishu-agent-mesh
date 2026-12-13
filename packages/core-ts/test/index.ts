import { dedupStoreContractTests } from "./dedup-store.test.js";
import { memoryPolicyContractTests } from "./memory-policy.test.js";
import { protocolContractTests } from "./protocol.test.js";
import { relayStateContractTests } from "./relay-state.test.js";

protocolContractTests();
relayStateContractTests();
dedupStoreContractTests();
memoryPolicyContractTests();
