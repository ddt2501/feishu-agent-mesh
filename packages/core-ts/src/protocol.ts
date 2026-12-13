/**
 * TypeScript reference protocol helpers, behavior-aligned with `core-py`.
 *
 * This module deliberately contains no host runtime, transport, or external
 * dependency. It implements the pure rule surface shared by adapters:
 * `[PEER_STOP]` frame parsing, canonical relay footer codec, mention residue
 * cleanup, control markers, `/relay` self-mention validation, and the 4000
 * character plain-text relay guard.
 */

import type {
  ControlMarker,
  ProtocolMention,
} from "../../dsh-adapter-spec/types.js";

export const MAX_TEXT_RELAY_CHARS = 4000;
const MAX_FOOTER_MESSAGE_ID_CHARS = 128;

const AT_TAG_PATTERN = /<at\b/gi;
const AT_TAG_DETECT_RE = /<at\b/i;
const AT_CLOSED_RE = /<at\b[^>]*>.*?<\/at>\s*/gis;
const AT_RESIDUAL_RE = /<at\b[^>\n]*>?\s*/gi;
const USER_PLACEHOLDER_RE = /@_user_\d*(?![A-Za-z0-9_])\s*/gi;
const PEER_STOP_FRAME_RE =
  /^<at[ \t]+user_id="(ou_[A-Za-z0-9_-]+)">[^<\r\n]+<\/at>\n[ \t]*\[PEER_STOP\]$/;
const OPEN_ID_RE = /^ou_[A-Za-z0-9_-]+$/;
const RELAY_FOOTER_RE =
  /^——\s*接力\s+([^\s/]+)\s*\/\s*(\S+)\s*·\s*peer_turn=(\S+)\s*·\s*id=(.*)$/;
const DIGITS_RE = /^[0-9]{1,9}$/;
const FENCE_RE = /^(`{3,}|~{3,})/;
const DONE_LINE_RE = /^\s*\[DONE\]\s*$/i;
const NEEDS_OWNER_LINE_RE = /^\s*\[NEEDS_OWNER\]\s*$/i;
const HANDOFF_LINE_RE = /^\s*\[HANDOFF:\s*([^\]]+?)\s*\]\s*$/i;

/** Structured representation of the canonical mesh relay footer. */
export interface ParsedRelayFooter {
  turnIndex: number;
  maxTurns: number | null;
  peerTurn: number | null;
  messageId: string | null;
}

/** Result of parsing a standalone protocol control marker. */
export interface ControlMarkerResult {
  body: string;
  marker: ControlMarker;
  handoffTarget: string | null;
}

/** Size-guard verdict for one plain-text relay message. */
export interface RelaySizeGuardResult {
  allowed: boolean;
  totalLength: number;
  maxBodyLength: number;
  reason?: string;
}

function normalizeText(text: string): string {
  return text.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
}

function asRecord(value: unknown): Record<string, unknown> | null {
  if (value === null || typeof value !== "object") {
    return null;
  }
  return value as Record<string, unknown>;
}

function stringField(record: Record<string, unknown>, field: string): string | undefined {
  const value = record[field];
  return typeof value === "string" && value.length > 0 ? value : undefined;
}

function mentionOpenId(mention: ProtocolMention): string | undefined {
  const record = asRecord(mention);
  if (!record) {
    return undefined;
  }
  const direct = stringField(record, "openId") ?? stringField(record, "open_id");
  if (direct) {
    return direct;
  }
  const nested = asRecord(record.id);
  return nested ? stringField(nested, "open_id") ?? stringField(nested, "openId") : undefined;
}

function normalizeMentions(mentions: ProtocolMention[] | undefined): ProtocolMention[] {
  return Array.isArray(mentions) ? mentions : [];
}

function mentionsAuthorizePeerStop(
  mentions: ProtocolMention[] | undefined,
  selfOpenId: string | undefined,
): boolean {
  const items = normalizeMentions(mentions);
  const ids = items
    .map((item) => mentionOpenId(item))
    .filter((id): id is string => typeof id === "string" && id.length > 0);

  if (selfOpenId !== undefined) {
    if (!OPEN_ID_RE.test(selfOpenId)) {
      return false;
    }
    return ids.includes(selfOpenId);
  }

  return items.length === 1 && ids.length === 1 && OPEN_ID_RE.test(ids[0]);
}

/** Strip closed tags, residual/unclosed tag fragments, and mention placeholders. */
export function stripMentionResidue(text: string): string {
  if (typeof text !== "string") {
    return "";
  }
  let cleaned = text || "";
  if (/<\/at>/i.test(cleaned)) {
    cleaned = cleaned.replace(AT_CLOSED_RE, "");
  }
  cleaned = cleaned.replace(AT_RESIDUAL_RE, "");
  return cleaned.replace(USER_PLACEHOLDER_RE, "");
}

/** Strip mention residue and an optional self bot display name. */
export function cleanMentionText(text: string, selfBotName = ""): string {
  if (typeof text !== "string") {
    return "";
  }
  let cleaned = stripMentionResidue(text);
  if (typeof selfBotName === "string" && selfBotName) {
    const escaped = selfBotName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    cleaned = cleaned.replace(
      new RegExp(`(?:^|(?<=\\s))@${escaped}(?=\\s|$)`, "g"),
      "",
    );
  }
  return cleaned.trim();
}

/** True when the body still carries an `<at>` tag or `@_user_N` placeholder. */
export function mentionResiduePresent(body: string): boolean {
  if (typeof body !== "string") {
    return false;
  }
  return AT_TAG_DETECT_RE.test(body) || /@_user_\d*(?![A-Za-z0-9_])/i.test(body);
}

/**
 * Return true iff `text` is a well-formed `[PEER_STOP]` control frame.
 *
 * Accepts the outbound raw XML form and the Feishu inbound placeholder form.
 * The receiver MUST call this after authentication and dedup, before merge,
 * queueing, or any LLM call.
 */
export function parsePeerStop(
  text: string,
  mentions?: ProtocolMention[],
  selfOpenId?: string,
): boolean {
  if (typeof text !== "string") {
    return false;
  }

  const candidate = normalizeText(text).trim();
  if (!candidate) {
    return false;
  }

  const atTags = candidate.match(AT_TAG_PATTERN);
  if (atTags && atTags.length > 1) {
    return false;
  }

  const frame = PEER_STOP_FRAME_RE.exec(candidate);
  if (frame) {
    if (selfOpenId !== undefined && frame[1] !== selfOpenId) {
      return false;
    }
    return true;
  }
  if (atTags) {
    return false;
  }

  const lines = candidate.split("\n");
  if (lines[lines.length - 1].trim() !== "[PEER_STOP]") {
    return false;
  }

  const beforeMarker = lines.slice(0, -1).join("\n");
  if (stripMentionResidue(beforeMarker).trim() !== "") {
    return false;
  }

  return mentionsAuthorizePeerStop(mentions, selfOpenId);
}

function annotateFencedLines(text: string): Array<{ line: string; inFence: boolean }> {
  const annotated: Array<{ line: string; inFence: boolean }> = [];
  let inFence = false;
  let fenceChar = "";
  let fenceLen = 0;

  for (const line of normalizeText(text).split("\n")) {
    const stripped = line.trimStart();
    const fenceMatch = FENCE_RE.exec(stripped);
    if (fenceMatch) {
      const fenceToken = fenceMatch[1];
      const trailing = stripped.slice(fenceToken.length).trim();
      if (!inFence) {
        if (fenceToken[0] === "`" && trailing.includes("`")) {
          annotated.push({ line, inFence: false });
          continue;
        }
        inFence = true;
        fenceChar = fenceToken[0];
        fenceLen = fenceToken.length;
        annotated.push({ line, inFence: true });
        continue;
      }
      if (fenceToken[0] === fenceChar && fenceToken.length >= fenceLen && trailing === "") {
        inFence = false;
        fenceChar = "";
        fenceLen = 0;
        annotated.push({ line, inFence: true });
        continue;
      }
    }
    annotated.push({ line, inFence });
  }

  return annotated;
}

function footerPart(value: number | null | undefined): string {
  if (value === null || value === undefined) {
    return "?";
  }
  if (typeof value !== "number" || !Number.isFinite(value) || !Number.isInteger(value) || value < 0) {
    throw new Error(`footer turn value must be a finite non-negative integer, got ${String(value)}`);
  }
  return String(value);
}

/** Remove tag/newline characters from a peer display name and cap it for wire use. */
export function safeDisplayName(name: unknown): string {
  const raw = typeof name === "string" ? name : "";
  const cleaned = raw.replace(/[<>\r\n]/g, "").trim();
  return cleaned.slice(0, 48) || "协作机器人";
}

/** Render the ONE canonical relay footer shared by every mesh node. */
export function formatRelayFooter(
  turnIndex: number | null | undefined,
  maxTurns: number | null | undefined,
  peerTurn?: number | null,
  messageId?: string | null,
): string {
  const safeMessageId = (
    typeof messageId === "string" ? messageId : ""
  )
    .replace(/\r/g, "")
    .replace(/\n/g, "")
    .trim()
    .slice(0, MAX_FOOTER_MESSAGE_ID_CHARS);

  return (
    `—— 接力 ${footerPart(turnIndex)}/${footerPart(maxTurns)}` +
    ` · peer_turn=${footerPart(peerTurn)}` +
    ` · id=${safeMessageId || "?"}`
  );
}

/** Parse the bottom-most canonical relay footer outside fenced code blocks. */
export function parseRelayFooter(text: string): ParsedRelayFooter | null {
  if (typeof text !== "string" || text === "") {
    return null;
  }

  const annotated = annotateFencedLines(text);
  for (let index = annotated.length - 1; index >= 0; index -= 1) {
    const { line, inFence } = annotated[index];
    if (inFence) {
      continue;
    }
    const stripped = line.trim();
    if (!stripped) {
      continue;
    }

    const match = RELAY_FOOTER_RE.exec(stripped);
    if (!match) {
      continue;
    }

    const [, turnRaw, maxRaw, peerRaw, idRaw] = match;
    if (!DIGITS_RE.test(turnRaw)) {
      return null;
    }
    const turnIndex = Number(turnRaw);

    let maxTurns: number | null;
    if (maxRaw === "?") {
      maxTurns = null;
    } else if (DIGITS_RE.test(maxRaw)) {
      const parsedMax = Number(maxRaw);
      if (parsedMax < 1) {
        return null;
      }
      maxTurns = parsedMax;
    } else {
      return null;
    }

    let peerTurn: number | null;
    if (peerRaw === "?") {
      peerTurn = null;
    } else if (DIGITS_RE.test(peerRaw)) {
      peerTurn = Number(peerRaw);
    } else {
      return null;
    }

    const messageIdRaw = idRaw.trim();
    if (!messageIdRaw) {
      return null;
    }

    return {
      turnIndex,
      maxTurns,
      peerTurn,
      messageId: messageIdRaw === "?" ? null : messageIdRaw,
    };
  }

  return null;
}

/**
 * Parse the standalone protocol control marker from the last non-empty line
 * outside fenced code blocks.
 */
export function parseControlMarkers(replyText: string): ControlMarkerResult {
  if (typeof replyText !== "string" || !replyText) {
    return { body: "", marker: "none", handoffTarget: null };
  }

  const annotated = annotateFencedLines(replyText);
  let lastNonEmptyIndex: number | undefined;
  for (let index = annotated.length - 1; index >= 0; index -= 1) {
    if (annotated[index].line.trim()) {
      lastNonEmptyIndex = index;
      break;
    }
  }

  let marker: ControlMarker = "none";
  let handoffTarget: string | null = null;
  let dropIndex: number | undefined;

  if (lastNonEmptyIndex !== undefined && !annotated[lastNonEmptyIndex].inFence) {
    const candidate = annotated[lastNonEmptyIndex].line;
    if (DONE_LINE_RE.test(candidate)) {
      marker = "done";
      dropIndex = lastNonEmptyIndex;
    } else if (NEEDS_OWNER_LINE_RE.test(candidate)) {
      marker = "needs_owner";
      dropIndex = lastNonEmptyIndex;
    } else {
      const handoffMatch = HANDOFF_LINE_RE.exec(candidate);
      if (handoffMatch) {
        marker = "handoff";
        handoffTarget = handoffMatch[1].trim();
        dropIndex = lastNonEmptyIndex;
      }
    }
  }

  const keptLines = annotated
    .filter((_, index) => index !== dropIndex)
    .map((item) => item.line);
  const body = keptLines
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();

  return { body, marker, handoffTarget };
}

/**
 * Validate that a group `/relay` command actually mentions this node.
 *
 * A bare `/relay on` in a group MUST NOT enter the command path; the resolved
 * mention list must contain this node's `openId`. Another peer being mentioned
 * does not satisfy the check.
 */
export function isRelayCommandToSelf(
  text: string,
  mentions: ProtocolMention[] | undefined,
  selfOpenId: string,
): boolean {
  if (typeof text !== "string" || !OPEN_ID_RE.test(selfOpenId)) {
    return false;
  }
  const cleaned = cleanMentionText(text);
  if (!/^\/relay(\s|$)/i.test(cleaned)) {
    return false;
  }
  return normalizeMentions(mentions)
    .map((mention) => mentionOpenId(mention))
    .includes(selfOpenId);
}

/** Truncated plain-text body plus the guard verdict that produced it. */
export interface PlainRelayBodyResult {
  body: string;
  truncated: boolean;
  guard: RelaySizeGuardResult;
  fallbackBody: string;
  downgradeToCardReport: boolean;
}

const TRUNCATION_FALLBACK_BODY = "（内容超长已截断，完整内容请看 Git 仓库）";
const TRAILING_FRAGMENT_RE = /(?:<[^\s>]*|@_[^\s]*|@)$/;

function stripTrailingMentionFragment(text: string): string {
  let current = text;
  let previous = "";
  while (current !== previous) {
    previous = current;
    current = current.replace(TRAILING_FRAGMENT_RE, "");
  }
  return current;
}

/**
 * Check the plain-text relay size guard. `atTagOverhead` is the real `<at>`
 * prefix rendered by the adapter; the footer suffix is counted in full.
 */
export function checkTextRelaySize(
  body: string,
  footer: string,
  atTagOverhead = 0,
): RelaySizeGuardResult {
  if (typeof body !== "string") {
    throw new Error("body must be a string");
  }
  if (typeof footer !== "string") {
    throw new Error("footer must be a string");
  }
  if (
    typeof atTagOverhead !== "number" ||
    !Number.isInteger(atTagOverhead) ||
    atTagOverhead < 0
  ) {
    throw new Error("atTagOverhead must be a non-negative integer");
  }

  const footerSuffix = footer ? `\n\n${footer}` : "";
  const overhead = atTagOverhead + footerSuffix.length;
  const totalLength = body.length + overhead;
  const maxBodyLength = Math.max(0, MAX_TEXT_RELAY_CHARS - overhead);
  const allowed = totalLength <= MAX_TEXT_RELAY_CHARS;

  return {
    allowed,
    totalLength,
    maxBodyLength,
    reason: allowed
      ? undefined
      : `plain-text relay exceeds ${MAX_TEXT_RELAY_CHARS} characters; use card_report`,
  };
}

/** Return a body within the plain-text budget; callers should use card_report when truncation is required. */
export function truncatePlainRelayBody(
  body: string,
  footer: string,
  atTagOverhead = 0,
): PlainRelayBodyResult {
  const guard = checkTextRelaySize(body, footer, atTagOverhead);
  const footerSuffix = footer ? `\n\n${footer}` : "";
  const overhead = atTagOverhead + footerSuffix.length;
  const downgradeToCardReport =
    overhead >= MAX_TEXT_RELAY_CHARS ||
    overhead + TRUNCATION_FALLBACK_BODY.length > MAX_TEXT_RELAY_CHARS;

  if (guard.allowed) {
    return {
      body,
      truncated: false,
      guard,
      fallbackBody: TRUNCATION_FALLBACK_BODY,
      downgradeToCardReport: false,
    };
  }

  if (downgradeToCardReport) {
    return {
      body: TRUNCATION_FALLBACK_BODY,
      truncated: true,
      guard,
      fallbackBody: TRUNCATION_FALLBACK_BODY,
      downgradeToCardReport: true,
    };
  }

  let truncated = stripTrailingMentionFragment(
    cleanMentionText(body.slice(0, guard.maxBodyLength)),
  ).trimEnd();
  if (!truncated || mentionResiduePresent(truncated)) {
    truncated = TRUNCATION_FALLBACK_BODY;
  }

  return {
    body: truncated,
    truncated: true,
    guard,
    fallbackBody: TRUNCATION_FALLBACK_BODY,
    downgradeToCardReport: false,
  };
}
