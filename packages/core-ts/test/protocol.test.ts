import {
  checkTextRelaySize,
  cleanMentionText,
  formatRelayFooter,
  isRelayCommandToSelf,
  mentionResiduePresent,
  parseControlMarkers,
  parsePeerStop,
  parseRelayFooter,
  safeDisplayName,
  truncatePlainRelayBody,
} from "../src/index.js";
import { throws } from "./assert.js";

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

function assertEqual<T>(actual: T, expected: T, message?: string): void {
  if (actual !== expected) {
    throw new Error(`${message ?? "assertion failed"}: expected ${String(expected)}, got ${String(actual)}`);
  }
}

export function protocolContractTests(): void {
  const selfOpenId = "ou_self_bot";
  const outboundFrame = `<at user_id="${selfOpenId}">协作机器人</at>\n[PEER_STOP]`;

  assertTrue(parsePeerStop(outboundFrame, [], selfOpenId), "outbound peer-stop frame must parse");
  assertFalse(
    parsePeerStop(outboundFrame, [], "ou_other_bot"),
    "peer-stop frame addressed to another openId must be rejected",
  );

  const inboundFrame = "@_user_1\n[PEER_STOP]";
  const selfMention = [{ openId: selfOpenId }];
  assertTrue(
    parsePeerStop(inboundFrame, selfMention, selfOpenId),
    "inbound placeholder peer-stop frame with resolved self mention must parse",
  );
  assertFalse(
    parsePeerStop(inboundFrame, [{ openId: "ou_other_bot" }], selfOpenId),
    "inbound peer-stop mention for another peer must be rejected",
  );
  assertFalse(
    parsePeerStop("hello\n[PEER_STOP]", selfMention, selfOpenId),
    "prose before peer-stop marker must be rejected",
  );

  const footer = formatRelayFooter(2, 4, 1, "om_demo_message");
  const parsed = parseRelayFooter(footer);
  assertTrue(parsed !== null, "canonical footer must parse");
  assertEqual(parsed?.turnIndex, 2, "footer turn index");
  assertEqual(parsed?.maxTurns, 4, "footer max turns");
  assertEqual(parsed?.peerTurn, 1, "footer peer turn");
  assertEqual(parsed?.messageId, "om_demo_message", "footer message id");

  const missingFooter = formatRelayFooter(1, 4, null, null);
  const missingParsed = parseRelayFooter(missingFooter);
  assertTrue(missingParsed !== null, "footer with unknown peer turn and id must parse");
  assertEqual(missingParsed?.turnIndex, 1, "footer turn index remains present");
  assertEqual(missingParsed?.maxTurns, 4, "footer max turns remains present");
  assertEqual(missingParsed?.peerTurn, null, "missing footer peer turn");
  assertEqual(missingParsed?.messageId, null, "missing footer message id");

  const marker = parseControlMarkers("reply body\n[DONE]");
  assertEqual(marker.body, "reply body", "control marker body is cleaned");
  assertEqual(marker.marker, "done", "control marker parses DONE");

  assertTrue(
    isRelayCommandToSelf("@_user_1 /relay on", selfMention, selfOpenId),
    "/relay with resolved self mention must pass",
  );
  assertFalse(
    isRelayCommandToSelf("/relay on", [], selfOpenId),
    "/relay without a resolved mention must not pass self-mention gate",
  );
  assertFalse(
    isRelayCommandToSelf("@_user_1 /relay on", [{ openId: "ou_other_bot" }], selfOpenId),
    "/relay mentioning another peer must not pass self-mention gate",
  );

  assertTrue(
    mentionResiduePresent('<at user_id="ou_x">名字</at>'),
    "closed at tag counts as mention residue",
  );
  assertTrue(mentionResiduePresent("@_user_1"), "placeholder counts as mention residue");
  assertEqual(cleanMentionText("@_user_1 hello"), "hello", "mention placeholder is stripped");

  const smallGuard = checkTextRelaySize("body", "footer", 10);
  assertTrue(smallGuard.allowed, "small relay message must pass size guard");
  const oversizedGuard = checkTextRelaySize("body", "", 4000);
  assertFalse(oversizedGuard.allowed, "overhead above relay limit must fail size guard");
  assertEqual(oversizedGuard.maxBodyLength, 0, "oversized overhead leaves no body budget");

  const residue = '<at user_id="ou_x">名字</at>';
  assertTrue(mentionResiduePresent(residue), "first residue detection must pass");
  assertTrue(mentionResiduePresent(residue), "repeated residue detection must not fail open");

  assertEqual(
    cleanMentionText("@Bot @Bot hello", "Bot"),
    "hello",
    "repeated self mention names are cleaned",
  );
  const multiline = "line one\n\nline two\n  indented";
  assertEqual(cleanMentionText(multiline), multiline, "newlines and indentation are preserved");
  assertEqual(parseControlMarkers(null as unknown as string).marker, "none");
  assertTrue(
    parsePeerStop(inboundFrame, [{ id: { open_id: selfOpenId } }], selfOpenId),
    "nested mention open_id must resolve",
  );

  assertEqual(safeDisplayName("<Alice>\r\nBob"), "AliceBob");
  assertEqual(safeDisplayName(""), "协作机器人");
  throws(() => checkTextRelaySize("body", "footer", -1));
  throws(() => checkTextRelaySize("body", "footer", Number.NaN));
  throws(() => checkTextRelaySize("body", "footer", 1.5));
  throws(() => formatRelayFooter(Number.NaN, 4, 1, "om_demo_message"));

  const truncated = truncatePlainRelayBody("x".repeat(4001), "", 0);
  assertEqual(truncated.truncated, true);
  assertEqual(truncated.body.length, 4000);

  const tagSplit = truncatePlainRelayBody("@_user_1 " + "x".repeat(4001), "", 0);
  assertTrue(!mentionResiduePresent(tagSplit.body), "truncated body has no trailing mention fragment");

  const downgrade = truncatePlainRelayBody("body", "", 4000);
  assertEqual(downgrade.downgradeToCardReport, true);
  assertEqual(downgrade.body, downgrade.fallbackBody);

  assertEqual(parseControlMarkers("reply\n[NEEDS_OWNER]").marker, "needs_owner");
  assertEqual(parseControlMarkers("reply\n[HANDOFF: next]").marker, "handoff");
}

void protocolContractTests;
